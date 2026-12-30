#!/usr/bin/env python3
"""Simulacro de restauración: copia producción a un Postgres efímero y lo sirve.

Lo corre ``mantenimiento-mensual.yml`` una vez al mes. Contesta a dos preguntas
que antes solo se afirmaban en ``docs/runbooks/disaster-recovery.md``: si los
datos se pueden restaurar y servir, y cuánto se tarda.

1. Lee del origen la estructura y cuenta las filas de lo que va a copiar.
2. ``pg_dump`` del esquema ``public`` entero, con los datos de las tablas de
   mercado (:func:`tablas_con_datos`). De usuarios, organizaciones, credenciales y
   lo que los usuarios revisan o anotan solo viaja la definición. Los nombres y NIF
   de adjudicatarios sí viajan: los publican las fuentes oficiales, y algunos son
   de personas físicas.
3. ``pg_restore`` en el destino.
4. Compara revisión de Alembic, recuentos y último dato; refresca las vistas
   materializadas.
5. Arranca la API contra esa base y le pasa ``scripts/smoke_prod.py``.
6. Guarda fecha, duración por fase y resultado en ``registros_mantenimiento``:
   de ahí leen el healthcheck (avisa a los 45 días sin uno bueno) y el informe.

**Qué no prueba**: la copia de Supabase. Eso lo mira aparte, y solo si existe y es
reciente, :func:`copias_del_proveedor`, con ``SUPABASE_ACCESS_TOKEN``.

El repositorio es público y sus logs también: nada de lo que se imprime lleva
filas, y los errores de ``pg_restore`` salen sin su detalle.

Uso::

    DATABASE_URL=<origen> SIMULACRO_DATABASE_URL=postgresql://…@localhost:5432/simulacro \
        python scripts/simulacro_restauracion.py
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict, make_conninfo

_RAIZ = Path(__file__).resolve().parents[1]
if str(_RAIZ) not in sys.path:
    sys.path.insert(0, str(_RAIZ))

from db import registros_mantenimiento as registros  # noqa: E402
from db import simulacro as sql  # noqa: E402
from mcp_server.catalogo import CATALOGO, Visibilidad  # noqa: E402
from shared.outbound_http import pinned_https_request  # noqa: E402

ESQUEMA = "public"

#: Dominios del catálogo cuyos datos se copian. Los demás llevan datos de personas
#: o de clientes, o son operación. Una tabla sin clasificar no se copia.
_DOMINIOS_DE_MERCADO = frozenset(
    {
        "Licitaciones y fuente",
        "Documentos y pliegos",
        "Empresas y mercado",
        "ML y predicciones",
    }
)

#: Derivadas y pesadas: 9,1 de los 12,6 GB de la base (2026-12-26). Se rehacen
#: desde los documentos y las licitaciones (runbook de recuperación, §3).
_DERIVADAS_PESADAS = frozenset(
    {"documento_chunks", "documento_pages", "documento_vectores", "licitacion_tecnologia_score"}
)

#: Tablas de mercado que apuntan quién hizo algo: correos, ``user_id`` y notas de
#: usuarios. Ninguna comprobación las necesita.
_CON_RASTRO_DE_USUARIOS = frozenset({"ml_feedback", "empresa_review_queue", "organo_review_queue"})

#: La ingesta puede escribir entre el recuento del origen y la copia.
_TOLERANCIA = 0.02
_TOLERANCIA_FILAS = 200

_HOSTS_LOCALES = frozenset({"localhost", "127.0.0.1", "::1"})
_PUERTO_API = 8765
_COPIA_RECIENTE = timedelta(hours=48)


class FalloDeFase(Exception):
    """Un fallo cuyo mensaje se puede publicar: no lleva datos."""


def tablas_con_datos(estructura: sql.Estructura) -> frozenset[str]:
    """Tablas de las que se copian las filas: solo datos de mercado.

    Una tabla que referencia a otra sin datos tampoco puede llevarlos: su clave
    foránea no se restauraría. Se propaga hasta que no queda ninguna.
    """
    copiables = {
        e.tabla
        for e in CATALOGO.values()
        if e.visibilidad is Visibilidad.VISIBLE and e.dominio in _DOMINIOS_DE_MERCADO
    }
    elegidas = set(estructura.tablas) & (copiables | {"alembic_version"})
    elegidas -= _DERIVADAS_PESADAS | _CON_RASTRO_DE_USUARIOS
    while huerfanas := {
        a for a, b in estructura.claves_foraneas if a in elegidas and b not in elegidas
    }:
        elegidas -= huerfanas
    return frozenset(elegidas)


def comprobar_destino(origen: str, destino: str) -> None:
    """El destino se sobrescribe: tiene que ser local y no ser el origen."""
    partes, partes_origen = conninfo_to_dict(destino), conninfo_to_dict(origen)
    if partes.get("host") not in _HOSTS_LOCALES:
        raise SystemExit("SIMULACRO_DATABASE_URL tiene que apuntar a un Postgres local y efímero.")
    claves = ("host", "port", "dbname")
    if [partes.get(k) for k in claves] == [partes_origen.get(k) for k in claves]:
        raise SystemExit("SIMULACRO_DATABASE_URL es la misma base que DATABASE_URL.")
    if str(partes_origen.get("port")) == "6543":
        raise SystemExit("El puerto 6543 es el pooler de transacción: pg_dump necesita una sesión.")


def _entorno_pg(dsn: str) -> dict[str, str]:
    """La conexión como variables ``PG*``: el DSN no se ve en la lista de procesos."""
    nombres = {
        "host": "PGHOST",
        "port": "PGPORT",
        "user": "PGUSER",
        "password": "PGPASSWORD",  # pragma: allowlist secret
        "dbname": "PGDATABASE",
        "sslmode": "PGSSLMODE",
        "sslrootcert": "PGSSLROOTCERT",
    }
    partes = conninfo_to_dict(dsn)
    entorno = {variable: str(partes[k]) for k, variable in nombres.items() if partes.get(k)}
    return {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp")} | entorno  # noqa: S108


def _sin_datos(stderr: str) -> str:
    """Las líneas de error que nombran objetos, sin las que citan valores."""
    utiles = [
        re.sub(r"\(.*", "(…)", linea.split("Command was:")[0])
        for linea in stderr.splitlines()
        if linea.startswith(("pg_dump: ", "pg_restore: "))
    ]
    return "\n".join(utiles[:30])


def _correr(orden: list[str], entorno: Mapping[str, str], *, minutos: int) -> str:
    try:
        r = subprocess.run(
            orden,
            env=dict(entorno),
            capture_output=True,
            text=True,
            timeout=minutos * 60,
            check=False,
        )
    except FileNotFoundError:
        raise FalloDeFase(f"{orden[0]} no está instalado") from None
    except subprocess.TimeoutExpired:
        raise FalloDeFase(f"{orden[0]} pasó de {minutos} min") from None
    if r.returncode != 0:
        print(_sin_datos(r.stderr), file=sys.stderr)
        raise FalloDeFase(f"{orden[0]} terminó con código {r.returncode}")
    return r.stdout


def copiar(
    origen: str, estructura: sql.Estructura, con_datos: frozenset[str], fichero: Path
) -> None:
    """``pg_dump`` de solo lectura, en una transacción ``REPEATABLE READ``.

    ``--lock-wait-timeout``: si hay una migración en curso, falla en vez de
    ponerse en su cola y bloquear a los que vengan detrás. ``--enable-row-security``
    deja correr al rol de la app si no hay credencial del dueño.
    """
    sin_datos = sorted(set(estructura.tablas) - con_datos)
    _correr(
        [
            "pg_dump",
            f"--schema={ESQUEMA}",
            "--format=custom",
            "--compress=zstd:3",
            "--no-owner",
            "--no-privileges",
            "--enable-row-security",
            "--lock-wait-timeout=30s",
            f"--file={fichero}",
            *(f'--exclude-table-data={ESQUEMA}."{t}"' for t in sin_datos),
        ],
        _entorno_pg(origen),
        minutos=30,
    )


def restaurar(destino: str, fichero: Path) -> None:
    entorno = _entorno_pg(destino)
    indice = _correr(["pg_restore", "--list", str(fichero)], entorno, minutos=2)
    # `public` ya existe en el destino, con las extensiones dentro.
    propias = [li for li in indice.splitlines() if not re.search(r" SCHEMA - public( |$)", li)]
    lista = fichero.with_suffix(".lista")
    lista.write_text("\n".join(propias) + "\n", encoding="utf-8")
    _correr(
        [
            "pg_restore",
            "--no-owner",
            "--no-privileges",
            "--jobs=4",
            f"--use-list={lista}",
            f"--dbname={entorno['PGDATABASE']}",
            str(fichero),
        ],
        entorno,
        minutos=45,
    )


def comparar(origen: sql.Foto, restaurada: sql.Foto) -> list[str]:
    """Qué no cuadra entre lo que había y lo que se restauró."""
    fallos = []
    if origen.revision != restaurada.revision:
        fallos.append(f"revisión de Alembic {restaurada.revision}, no {origen.revision}")
    for tabla, habia in origen.filas.items():
        hay = restaurada.filas.get(tabla, 0)
        if abs(hay - habia) > max(_TOLERANCIA_FILAS, habia * _TOLERANCIA) or (habia and not hay):
            fallos.append(f"{tabla}: {hay} filas de {habia}")
    if (restaurada.ultima_extraccion or "") < (origen.ultima_extraccion or ""):
        fallos.append("la última extracción restaurada es anterior a la del origen")
    return fallos


def entorno_local(destino: str, raiz: Path = _RAIZ) -> dict[str, str]:
    """Lo único que hereda un proceso que corre contra el destino: nada del origen."""
    return {
        "PATH": os.environ["PATH"],
        "HOME": os.environ.get("HOME", "/tmp"),  # noqa: S108
        "PYTHONPATH": str(raiz),
        "ENV": "dev",
        "APP_PROFILE": "api",
        "DATABASE_URL": destino,
    }


def servir_y_probar(
    destino: str,
    raiz: Path = _RAIZ,
    python: str = sys.executable,
    smoke_env: Mapping[str, str] | None = None,
) -> None:
    """Arranca la API contra lo restaurado y le pasa el smoke de producción.

    Sin credenciales las rutas privadas se omiten: el simulacro no copia usuarios.
    ``raiz`` y ``python`` son el código y el intérprete con los que se sirve.
    """
    base = f"http://127.0.0.1:{_PUERTO_API}"
    entorno = entorno_local(destino, raiz)
    with tempfile.TemporaryDirectory() as vacio:  # sin el `.env` de quien lo lance
        api = subprocess.Popen(
            [
                python,
                "-m",
                "uvicorn",
                "api.app:app",
                "--host=127.0.0.1",
                f"--port={_PUERTO_API}",
            ],
            cwd=vacio,
            env=entorno,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            _esperar_api(api, f"{base}/api/v1/health/ready")
            smoke = subprocess.run(
                [python, str(raiz / "scripts" / "smoke_prod.py")],
                env=entorno | {"SMOKE_BASE_URL": base} | dict(smoke_env or {}),
                timeout=300,
                check=False,
            )
        finally:
            api.terminate()
            try:
                api.wait(timeout=30)
            except subprocess.TimeoutExpired:
                api.kill()
    if smoke.returncode != 0:
        raise FalloDeFase("la API arrancó pero el smoke no pasa")


def _esperar_api(api: subprocess.Popen[bytes], url: str) -> None:
    limite = time.monotonic() + 120
    while time.monotonic() < limite:
        if api.poll() is not None:
            raise FalloDeFase(f"la API no arrancó (código {api.returncode})")
        try:
            # URL local fija.
            with urllib.request.urlopen(url, timeout=10):  # noqa: S310  # nosemgrep: dynamic-urllib-use-detected
                return
        except OSError:
            time.sleep(1)
    raise FalloDeFase("la API no respondió en 120 s")


def _ref_de_supabase(dsn: str) -> str | None:
    """``postgres.<ref>@…pooler…`` o ``db.<ref>.supabase.co``."""
    partes = conninfo_to_dict(dsn)
    for patron, valor in (
        (r"[^.]+\.([a-z0-9]{20})", partes.get("user")),
        (r"db\.([a-z0-9]{20})\.supabase\.co", partes.get("host")),
    ):
        if m := re.fullmatch(patron, str(valor or "")):
            return m.group(1)
    return None


def copias_del_proveedor(origen: str, token: str, ahora: datetime) -> dict[str, object]:
    """Qué copias dice tener Supabase (Management API, ``database/backups``).

    ``estado``: ``recientes``, ``viejas``, ``ninguna`` o ``sin_medir`` con su motivo.
    """
    ref = _ref_de_supabase(origen)
    if not token or not ref:
        motivo = "falta SUPABASE_ACCESS_TOKEN" if not token else "el origen no es Supabase"
        return {"estado": "sin_medir", "motivo": motivo}
    try:
        with pinned_https_request(
            "GET",
            f"https://api.supabase.com/v1/projects/{ref}/database/backups",
            headers={"Authorization": f"Bearer {token}", "User-Agent": "tenderflow"},
            timeout_seconds=20,
            allowed_hosts=frozenset({"api.supabase.com"}),
        ) as respuesta:
            respuesta.raise_for_status()
            cuerpo = json.loads(b"".join(respuesta.iter_content()))
        fechas = [
            datetime.fromisoformat(b["inserted_at"]).replace(tzinfo=UTC)
            for b in cuerpo.get("backups") or []
            if b.get("status") == "COMPLETED"
        ]
        fisica = (cuerpo.get("physical_backup_data") or {}).get("latest_physical_backup_date_unix")
        if fisica:
            fechas.append(datetime.fromtimestamp(int(fisica), tz=UTC))
        pitr = bool(cuerpo.get("pitr_enabled"))
    except Exception as exc:
        return {"estado": "sin_medir", "motivo": f"la API no contestó ({type(exc).__name__})"}
    if not fechas:
        return {"estado": "ninguna", "pitr": pitr}
    ultima = max(fechas)
    estado = "recientes" if ahora - ultima <= _COPIA_RECIENTE else "viejas"
    return {"estado": estado, "ultima": ultima.isoformat(), "copias": len(fechas), "pitr": pitr}


def simular(origen: str, destino: str) -> tuple[list[str], dict[str, object]]:
    """Corre todas las fases. Devuelve ``(fallos, cifras)``; no lanza."""
    fallos: list[str] = []
    fases: dict[str, float] = {}
    datos: dict[str, object] = {"fases_s": fases}

    @contextmanager
    def fase(nombre: str) -> Iterator[None]:
        print(f"→ {nombre}", flush=True)
        inicio = time.monotonic()
        try:
            yield
        except FalloDeFase as exc:
            raise FalloDeFase(f"{nombre}: {exc}") from None
        except Exception as exc:
            # Solo el tipo: el mensaje de psycopg puede citar valores de una fila.
            raise FalloDeFase(f"{nombre}: {type(exc).__name__}") from None
        finally:
            fases[nombre] = round(time.monotonic() - inicio, 1)
            print(f"  {fases[nombre]} s", flush=True)

    with tempfile.TemporaryDirectory(prefix="simulacro-") as carpeta:
        fichero = Path(carpeta) / "produccion.dump"
        try:
            with fase("leer_origen"):
                estructura = sql.en_origen(sql.leer_estructura)
                con_datos = tablas_con_datos(estructura)
                vistas = sql.en_origen(sql.vistas_con_filas)
                antes = sql.en_origen(lambda c: sql.fotografiar(c, sorted(con_datos)))
                datos |= {
                    "revision": antes.revision,
                    "tablas_con_datos": len(con_datos),
                    "tablas_solo_esquema": len(estructura.tablas) - len(con_datos),
                    "filas": sum(antes.filas.values()),
                }
            with fase("copiar"):
                copiar(origen, estructura, con_datos, fichero)
                datos["copia_mb"] = round(fichero.stat().st_size / 1_048_576, 1)
            with fase("restaurar"):
                with sql.conectar_destino(destino) as c:
                    sql.preparar_destino(c, estructura)
                restaurar(destino, fichero)
            with fase("comprobar"), sql.conectar_destino(destino) as c:
                fallos += comparar(antes, sql.fotografiar(c, sorted(con_datos)))
            with fase("refrescar_vistas"), sql.conectar_destino(destino) as c:
                datos["vistas_s"] = sql.refrescar_vistas(c)
                vacias = vistas - sql.vistas_con_filas(c)
                fallos += [f"la vista {v} queda vacía" for v in sorted(vacias)]
            with fase("servir"):
                servir_y_probar(destino)
        except FalloDeFase as exc:
            fallos.append(str(exc))
    return fallos, datos


def main() -> int:
    from config import settings

    origen = settings.DATABASE_URL.get_secret_value()
    destino = os.environ.get("SIMULACRO_DATABASE_URL", "")
    if not origen or not destino:
        raise SystemExit("Hacen falta DATABASE_URL (origen) y SIMULACRO_DATABASE_URL (destino).")
    comprobar_destino(origen, destino)
    if settings.DATABASE_SSL_ROOT_CERT:
        # Es una ruta y no va en la URL: sin ella, `verify-full` no conecta.
        origen = make_conninfo(origen, sslrootcert=settings.DATABASE_SSL_ROOT_CERT)

    # Sin la tabla no se podría anotar el resultado: que falle antes de copiar nada.
    registros.ultimo(registros.SIMULACRO)

    empezo = datetime.now(UTC)
    inicio = time.monotonic()
    fallos, datos = simular(origen, destino)
    duracion = round(time.monotonic() - inicio, 1)

    copias = copias_del_proveedor(origen, settings.SUPABASE_ACCESS_TOKEN.get_secret_value(), empezo)
    datos["copias_supabase"] = copias
    if copias["estado"] in ("viejas", "ninguna"):
        fallos.append(f"copias de Supabase: {copias['estado']}")
    datos["fallos"] = fallos

    registros.registrar(
        registros.SIMULACRO,
        empezo.isoformat(timespec="seconds"),
        ok=not fallos,
        duracion_s=duracion,
        datos=datos,
    )
    print(json.dumps({"ok": not fallos, "duracion_s": duracion} | datos, indent=2))
    for fallo in fallos:
        print(f"::error title=Simulacro de restauración::{fallo}")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
