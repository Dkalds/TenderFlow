"""Ninguna ruta lee ni cambia un objeto de otra organización por su identificador.

El recorrido de ``test_rls_tenant_scope_integration.py`` manda la organización de otro;
este manda la propia con el identificador de un objeto ajeno. Dos equipos con los mismos
objetos: B pide los de A en cada ruta, y después A pide los suyos con la misma petición,
que es lo que prueba que el rechazo era por el dueño y no por la forma.

La suite conecta como superusuario, que se salta la RLS: lo que se prueba es el filtro de
la aplicación, sin esa segunda barrera.

Una ruta nueva con un parámetro hace fallar ``_clasificar`` hasta que se le dé un valor aquí
o se excluya con su motivo. En el cuerpo y la query se detecta lo que ``_campos_con_id``
reconoce: un entero sin máximo o un nombre de identificador. Un texto con otro nombre, una
cabecera o un cuerpo que no es JSON no se detectan solos: hay que añadirlos a mano.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.scopes import required_scope_for_request
from db.database import connect
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    almacen,  # noqa: F401 -- fixture
    crear_equipo,
    declarar_nif,
    exigir,
    hecho,
    insertar,
    presentar,
    sembrar_documento,
    sembrar_ficha,
    subir_adjunto,
)
from tests.test_ficha_pdf import _texto
from tests.test_rls_tenant_scope_integration import _PETICION_VALIDA, _cuerpo

pytestmark = pytest.mark.usefixtures("kdf_barato", "almacen")

_ALTA = "2026-12-01T00:00:00+00:00"
_LEJOS = "2099-01-01"
_INT = 2**31 - 1

#: Rutas cuyo identificador no es de un cliente: los parámetros que admiten y el motivo.
#: Con otro parámetro, la ruta deja de estar excluida.
_FUERA: dict[str, tuple[set[str], str]] = {
    "/api/v1/licitaciones/": (
        {"id_externo", "licitacion_id", "documento_id", "page_number"},
        "dato público del mercado",
    ),
    "/api/v1/publico/": ({"ref"}, "dato público del mercado"),
    "/api/v1/empresas/": ({"empresa_id", "review_id"}, "dato público del mercado"),
    "/api/v1/competitive/empresas/": ({"empresa_id", "empresa_key"}, "dato público del mercado"),
    "/api/v1/analytics/": ({"organo"}, "dato público del mercado"),
    "/api/v1/models/": ({"name", "version"}, "versión de un modelo"),
    "/api/v1/auth/oauth/": ({"provider"}, "proveedor de identidad"),
    "/api/v1/webhooks/email/": ({"proveedor"}, "proveedor de correo, con firma propia"),
    "/api/v1/pursuits/compartido/": ({"token"}, "el enlace es la credencial"),
}

#: Campos de cuerpo o query que parecen un identificador de cliente y no lo son.
_NO_IDENTIFICAN: dict[str, str] = {
    **dict.fromkeys(
        ("licitacion_id", "lote_id", "id_externo", "ids_externos", "empresa_id", "empresa_ids"),
        "dato público del mercado",
    ),
    "organization_id": "lo cubre el recorrido de organizaciones",
    "expected_version": "versión de lo que ya va en la ruta",
    "expires_days": "días",
    "offset": "paginación",
    # El resto vale solo para su ruta: el mismo nombre en otra puede ser un objeto.
    "GET /api/v1/analytics/scoring ids": "licitaciones",
    "GET /api/v1/exports/calendario.ics u": "persona del enlace, con firma",
    "GET /api/v1/licitaciones/cursor ids": "licitaciones",
    "GET /api/v1/licitaciones/ids ids": "licitaciones",
    "GET /api/v1/licitaciones/{id_externo}/documentos/{documento_id}/paginas/{page_number} fin": (
        "posición en el texto"
    ),
    "GET /api/v1/licitaciones/{id_externo}/documentos/{documento_id}/paginas/{page_number} inicio": (
        "posición en el texto"
    ),
    "GET /api/v1/licitaciones/{licitacion_id}/escenarios-precio competencia_esperada": "cuántos",
    "GET /api/v1/notifications/baja u": "persona del enlace, con firma",
    "GET /api/v1/organizations/{organization_id}/documentos/{documento_id}/descargar exp": "fecha",
    "GET /api/v1/pursuits/adjuntos/{attachment_id}/descargar exp": "fecha",
    "POST /api/v1/empresas/reviews ids": "cola de revisión del mercado",
    "POST /api/v1/follows target_id": "lo que se sigue: dato público del mercado",
    "POST /api/v1/licitaciones/bulk-get ids": "licitaciones",
    "POST /api/v1/licitaciones/comparar ids": "licitaciones",
    "POST /api/v1/me/profile/encaje weights": "pesos",
    "POST /api/v1/me/profile/preview weights": "pesos",
    "POST /api/v1/notifications/baja u": "persona del enlace, con firma",
    "POST /api/v1/notifications/read ids": "licitaciones",
    "POST /api/v1/pursuits/historico n": "número de fila de la hoja",
    "POST /api/v1/pursuits/{pursuit_id}/enlaces-compartidos etiqueta": "texto del enlace",
    "POST /api/v1/pursuits/{pursuit_id}/kit clave": "papel del kit de la oportunidad de la ruta",
    "POST /api/v1/pursuits/{pursuit_id}/kit/responsable clave": (
        "papel del kit de la oportunidad de la ruta"
    ),
    "PUT /api/v1/me/profile weights": "pesos",
    "PUT /api/v1/organizations/{organization_id}/capabilities expediente_id": (
        "texto de una referencia propia"
    ),
    "PUT /api/v1/organizations/{organization_id}/settings objetivo_anio": "un año",
    "PUT /api/v1/organizations/{organization_id}/settings probabilidades_etapa": "porcentajes",
    "PUT /api/v1/pursuits/{pursuit_id}/kit/control revision": "versión del control",
    "PUT /api/v1/watchlist/rules/{rule_id}/equipo ultimo_aviso": (
        "se compara con el de la regla, que ya va en la ruta"
    ),
}

_PARECE_ID = re.compile(r"(_id|_ids|^ids|_externos?|^clave|etiqueta|evidencias|dependencias)$")

#: Lecturas de un expediente público que añaden datos de la organización que pregunta.
_MEZCLAN_LO_PROPIO = {
    "GET /api/v1/competitive/empresas/{empresa_key}/contra-mi",
    "GET /api/v1/licitaciones/{id_externo}/checklist",
    "GET /api/v1/licitaciones/{id_externo}/competencia-esperada",
    "GET /api/v1/licitaciones/{id_externo}/dossier.pdf",
    "GET /api/v1/licitaciones/{id_externo}/historial-propio",
    "GET /api/v1/licitaciones/{id_externo}/marco",
}

#: De ellas, las que a una clave sin leer oportunidades le sirven solo lo público
#: (``test_escenario_claves_de_organizacion.py`` comprueba qué callan).
_CALLAN_LO_PROPIO = {"GET /api/v1/licitaciones/{id_externo}/marco"}

#: Cuerpos que el esquema no basta para generar.
_CUERPOS: dict[str, Any] = {
    "PATCH /api/v1/pursuits/{pursuit_id}": {"decision_reason": "INTRUSO"},
    "PATCH /api/v1/pursuits/{pursuit_id}/tasks/{task_id}": {"titulo": "INTRUSO"},
    "PUT /api/v1/pursuits/{pursuit_id}/go-no-go": {"criterio": "encaje", "puntuacion": 3},
    "PATCH /api/v1/pursuits/cartera/{cartera_id}": {"fecha_fin": "2098-01-01"},
    "PATCH /api/v1/pursuits/cartera/{cartera_id}/obligaciones/{clave}": {
        "estado": "vigente",
        "proxima_revision": "2098-01-01",
    },
    "PATCH /api/v1/webhooks/{webhook_id}": {"name": "INTRUSO"},
    "PATCH /api/v1/organizations/{organization_id}/documentos/{documento_id}": {
        "titulo": "INTRUSO",
        "tipo": "otro",
        "vigente_hasta": None,
    },
}


@dataclass
class Equipo:
    """Un equipo con un objeto de cada clase. ``marca`` va en todo lo que escribe."""

    duena: Sesion
    companera: Sesion
    oid: int
    marca: str
    titulo: str
    ids: dict[str, Any]

    def asoma_en(self, respuesta: Any) -> bool:
        return self.marca in respuesta.text or self.titulo in respuesta.text


def _sembrar(quien: str, client: TestClient | None = None) -> Equipo:
    duena = abrir_sesion(f"duena.{quien}@example.com", client)
    companera = abrir_sesion(f"companera.{quien}@example.com")
    oid = crear_equipo(duena, f"Equipo {quien}", member=companera)
    exp, marca = f"EXP-{quien}", f"SECRETO-{quien}"
    en = {"organization_id": oid}

    def crear(ruta: str, **cuerpo: Any) -> Any:
        respuesta = duena.post(ruta, params=en, json=cuerpo)
        assert respuesta.is_success, (ruta, respuesta.text)
        return respuesta.json()

    titulo = f"Expediente de {quien}"
    sembrar_licitacion(exp, titulo, fecha_limite=_LEJOS)
    pliego = sembrar_documento(exp, status="extracted")
    sembrar_ficha(
        exp,
        required_documents=[hecho(pliego, "DEUC", name="DEUC", scope="sobre_a")],
        certifications=[hecho(pliego, "ISO 27001", name="ISO 27001", scope="company")],
    )
    pid = int(abrir_oportunidad(duena, exp, oid)["id"])
    presentar(duena, pid, oid=oid, motivo=marca, offer_price_eur=1000)
    ids: dict[str, Any] = {
        "pursuit_id": pid,
        "licitacion": exp,
        "documento_pliego": pliego,
        "persona": companera.user_id,
        "task_id": crear(f"/pursuits/{pid}/tasks", titulo=marca)["id"],
        "otra_tarea": crear(f"/pursuits/{pid}/tasks", titulo=marca)["id"],
        "comment_id": crear(f"/pursuits/{pid}/comments", body=marca)["id"],
        "link_id": crear(f"/pursuits/{pid}/enlaces-compartidos")["id"],
        "etiqueta_id": crear("/etiquetas", nombre=marca)["id"],
        "webhook_id": crear(
            "/webhooks", name=marca, url="https://example.com/h", event_types=["*"], **en
        )["id"],
        "key_id": crear(f"/organizations/{oid}/api-keys", name=marca, scopes=["data:read"])["id"],
        "clave_personal": exigir(duena.post("/me/keys", json={"name": marca}), 201)["id"],
    }
    regla = {"keyword": "x", **en}
    ids["rule_id"] = crear("/watchlist/rules", nombre=marca, visibility="organization", **regla)[
        "id"
    ]
    ids["regla_privada"] = crear("/watchlist/rules", nombre=marca, visibility="private", **regla)[
        "id"
    ]
    crear("/saved-filters", name=marca, filters_json="{}", **en)
    ids["cuenta_id"] = crear("/cuentas", nombre=marca, organos=[f"Órgano {quien}"])["id"]
    crear("/watchlist/items", id_externo=exp, **en)
    for tipo, objeto in (("oportunidad", str(pid)), ("favorito", exp)):
        crear(
            "/etiquetas/aplicar",
            etiqueta_id=ids["etiqueta_id"],
            objeto_tipo=tipo,
            objeto_id=objeto,
        )
    crear("/radar/dismissals", id_externo=exp, **en)
    crear("/follows", target_type="cpv", target_id=f"cpv-{quien}", **en)

    clave = crear(f"/pursuits/{pid}/preguntas", texto=marca)
    ids["pregunta"] = clave["clave"]
    adjunto = subir_adjunto(duena, pid, "a.txt", marca.encode(), oid=oid)
    ids["attachment_id"] = exigir(adjunto, 201)["id"]
    subida = duena.client.post(
        f"/api/v1/organizations/{oid}/documentos",
        params={"tipo": "certificado", "titulo": marca},
        content=f"documento {marca}".encode(),
        headers={**duena.cab, "Content-Type": "text/plain", "X-Filename": "d.txt"},
    )
    ids["documento_id"] = exigir(subida, 201)["id"]

    fechas = {"created_at": _ALTA, "updated_at": _ALTA}
    ids["cartera_id"] = insertar(
        "contratos_cartera",
        organization_id=oid,
        pursuit_id=pid,
        licitacion_id=exp,
        fecha_fin_efectiva=_LEJOS,
        **fechas,
    )
    obligaciones = f"/pursuits/cartera/{ids['cartera_id']}/obligaciones"
    ids["obligacion"] = crear(obligaciones, titulo=marca)["vigentes"][0]["clave"]
    revisada = crear(
        f"{obligaciones}/{ids['obligacion']}/revisiones", fecha="2026-12-01", cumple=True
    )
    ids["revision"] = revisada["vigentes"][0]["revisiones"][0]["id"]
    ids["delivery_id"] = insertar(
        "webhook_deliveries",
        webhook_id=ids["webhook_id"],
        event_type="x",
        created_at=_ALTA,
        payload_json="{}",
        estado="failed",
    )
    ids["job_id"] = insertar("jobs", tipo="export_pdf", payload_json="{}", organization_id=oid)
    for para in ("invitation_id", "invitacion_a_reenviar"):
        ids[para] = insertar(
            "organization_invitations",
            organization_id=oid,
            email=f"{para}.{quien}@example.com".lower(),
            role="member",
            token_hash=f"{para}-{quien}",
            invited_by_user_id=duena.user_id,
            created_at=_ALTA,
            expires_at=f"{_LEJOS}T00:00:00+00:00",
        )
    ids["aviso"] = insertar(
        "user_notifications",
        user_id=duena.user_id,
        user_key=str(duena.user_id),
        created_at=_ALTA,
        type="x",
        title=marca,
        organization_id=oid,
    )
    ids["familia_mcp"] = f"familia-{quien}"
    sesiones = exigir(duena.get("/me/sessions"))["items"]
    ids["session_id"] = next(s["id"] for s in sesiones if not s["actual"])
    with connect() as c:

        def uno(sql: str, *args: Any) -> Any:
            return c.execute(sql, args).fetchone()[0]

        ids["filter_id"] = uno("SELECT id FROM saved_filters WHERE organization_id = %s", oid)
        ids["cuenta_organo_id"] = uno(
            "SELECT id FROM cuenta_organos WHERE organization_id = %s", oid
        )
        ids["evento"] = uno("SELECT max(id) FROM pursuit_events WHERE organization_id = %s", oid)
        ids["empresa_id"] = uno(
            "INSERT INTO empresas (nombre_canonico, created_at, updated_at) "
            "VALUES (%s, %s, %s) RETURNING empresa_id",
            f"Empresa {quien}",
            _ALTA,
            _ALTA,
        )
        c.execute(
            "INSERT INTO mcp_oauth_clients (client_id, client_name, redirect_uris, datos) "
            "VALUES ('cliente', 'cliente', '[]', '{}') ON CONFLICT DO NOTHING"
        )
        c.execute(
            "INSERT INTO mcp_oauth_tokens "
            "(token_hash, kind, client_id, user_id, family_id, datos, expires_at) "
            "VALUES (%s, 'refresh', 'cliente', %s, %s, '{}', now() + interval '1 day')",
            (f"token-{quien}", duena.user_id, ids["familia_mcp"]),
        )
    crear("/competitive/watchlist", empresa_id=ids["empresa_id"], **en)
    return Equipo(duena, companera, oid, marca, titulo, ids)


class Filas:
    """Lo que la base guarda de un equipo y de sus dos personas, para ver si algo cambia."""

    def __init__(self, equipo: Equipo) -> None:
        self.equipo = equipo
        with connect() as c:
            self.tablas = {
                str(tabla): list(columnas)
                for tabla, columnas in c.execute(
                    "SELECT table_name, array_agg(column_name::text) "
                    "FROM information_schema.columns WHERE table_schema = current_schema() "
                    "AND column_name IN ('organization_id', 'user_id') GROUP BY 1"
                ).fetchall()
            }
        self.antes = self._leer()

    def _leer(self) -> dict[str, str]:
        personas = [self.equipo.duena.user_id, self.equipo.companera.user_id]
        dueno = {"organization_id": [self.equipo.oid], "user_id": personas}
        donde = {
            tabla: {columna: dueno[columna] for columna in columnas}
            for tabla, columnas in self.tablas.items()
        } | {
            "organizations": {"id": [self.equipo.oid]},
            "users": {"id": personas},
            "webhook_deliveries": {"webhook_id": [self.equipo.ids["webhook_id"]]},
        }
        with connect() as c:
            return {
                tabla: c.execute(
                    f"SELECT md5(string_agg(x::text, '|' ORDER BY x::text)) FROM {tabla} x "  # noqa: S608 -- nombres del catálogo
                    f"WHERE {' OR '.join(f'{columna} = ANY(%s)' for columna in filtro)}",
                    list(filtro.values()),
                ).fetchone()[0]
                for tabla, filtro in donde.items()
            }

    def cambiadas(self) -> list[str]:
        ahora = self._leer()
        distintas = [tabla for tabla in ahora if ahora[tabla] != self.antes[tabla]]
        self.antes = ahora
        return distintas


@dataclass
class Operacion:
    nombre: str
    metodo: str
    ruta: str
    parametros: list[str]
    esquema: dict[str, Any]


def _operaciones(client: TestClient) -> Iterator[Operacion]:
    for ruta, metodos in client.app.openapi()["paths"].items():
        parametros = [p for p in re.findall(r"\{(\w+)\}", ruta) if p != "organization_id"]
        for metodo, esquema in metodos.items():
            yield Operacion(f"{metodo.upper()} {ruta}", metodo, ruta, parametros, esquema)


def _excluida(op: Operacion) -> bool:
    return any(
        op.ruta.startswith(prefijo) and set(op.parametros) <= admitidos
        for prefijo, (admitidos, _) in _FUERA.items()
    )


def _clasificar(op: Operacion, equipo: Equipo) -> dict[str, Any]:
    """El objeto de ``equipo`` para cada parámetro de la ruta."""
    propios = {
        "member_user_id": "persona",
        "id_externo": "licitacion",
        "client_id": "familia_mcp",
        "clave": "obligacion" if "/obligaciones/" in op.ruta else "pregunta",
    }
    if "/me/keys/" in op.ruta:
        propios["key_id"] = "clave_personal"
    if op.ruta.endswith("/resend"):
        propios["invitation_id"] = "invitacion_a_reenviar"
    fijos = {
        "plantilla": "deuc",
        "target_type": "cpv",
        "target_id": f"cpv-{equipo.marca.removeprefix('SECRETO-')}",
    }
    valores = {}
    for parametro in op.parametros:
        valor = fijos.get(parametro, equipo.ids.get(propios.get(parametro, parametro)))
        assert valor is not None, (
            f"{op.nombre}: no se sabe qué objeto identifica `{parametro}`. Siémbralo en "
            "`_sembrar` o, si no es de un cliente, exclúyelo en `_FUERA` con su motivo."
        )
        valores[parametro] = valor
    return valores


def _pedir(sesion: Sesion, op: Operacion, valores: dict[str, Any], oid: int) -> Any:
    modelos = sesion.client.app.openapi()["components"]["schemas"]
    query = {
        p["name"]: _cuerpo(p["schema"], modelos, oid, p["name"])
        for p in op.esquema.get("parameters", [])
        if p["in"] == "query" and (p.get("required") or p["name"] == "organization_id")
    }
    contenido = op.esquema.get("requestBody", {}).get("content", {})
    peticion: dict[str, Any] = dict(_PETICION_VALIDA.get(op.nombre, {}))
    if op.nombre in _CUERPOS:
        peticion["json"] = _CUERPOS[op.nombre]
    elif "application/json" in contenido and "json" not in peticion:
        peticion["json"] = _cuerpo(contenido["application/json"]["schema"], modelos, oid)
    if "member_user_id" in valores:
        # El cuerpo repite a la persona de la ruta, y han de coincidir.
        peticion["json"] = {"user_id": valores["member_user_id"], "role": "viewer"}
    cabeceras = {**sesion.cab, **peticion.pop("headers", {})}
    ruta = re.sub(r"\{(\w+)\}", lambda m: str({**valores, "organization_id": oid}[m[1]]), op.ruta)
    return sesion.client.request(
        op.metodo, ruta, params=query | peticion.pop("params", {}), headers=cabeceras, **peticion
    )


def test_ninguna_ruta_abre_el_objeto_de_otra_organizacion(
    client: TestClient, api_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El identificador ajeno en la ruta, también colgado de un padre propio."""
    # La firma va antes que el dueño, y aquí se prueba el segundo.
    for modulo in ("services.biblioteca", "services.pursuit_attachments"):
        monkeypatch.setattr(f"{modulo}.verificar_descarga", lambda *_, **__: True)
    a, b = _sembrar("A", client), _sembrar("B")
    filas = Filas(a)
    fallos = []
    operaciones = []
    for op in _operaciones(client):
        if op.ruta.startswith("/api/v1/admin/"):
            # Administración ve todas las organizaciones: lo que cuenta es que B no entre.
            respuesta = _pedir(b.duena, op, dict.fromkeys(op.parametros, 1), b.oid)
            if respuesta.status_code != 403:
                fallos.append((op.nombre, respuesta.status_code, respuesta.text[:200]))
        elif op.parametros and not _excluida(op):
            operaciones.append(op)
    assert not fallos, fallos
    assert len(operaciones) > 70, "el recorrido ya no encuentra las rutas"

    def rechazada(caso: str, op: Operacion, respuesta: Any) -> None:
        cambiadas = filas.cambiadas()
        # 404 y no otra cosa: el objeto existe, y a quien no es suyo no se le dice.
        if respuesta.status_code != 404 or cambiadas or a.asoma_en(respuesta):
            fallos.append((caso, op.nombre, respuesta.status_code, cambiadas, respuesta.text[:200]))

    for op in operaciones:
        ajenos, propios = _clasificar(op, a), _clasificar(op, b)
        rechazada("ajeno", op, _pedir(b.duena, op, ajenos, b.oid))
        hijo = op.parametros[-1]
        if len(op.parametros) > 1 and ajenos[hijo] != propios[hijo]:
            respuesta = _pedir(b.duena, op, {**propios, hijo: ajenos[hijo]}, b.oid)
            rechazada("hijo ajeno de un padre propio", op, respuesta)
        # Lo personal tampoco lo abre alguien del mismo equipo.
        if op.ruta.startswith(
            tuple(
                f"/api/v1/{zona}/"
                for zona in (
                    "me",
                    "watchlist",
                    "saved-filters",
                    "follows",
                    "radar",
                    "competitive/watchlist",
                )
            )
        ):
            if "rule_id" in ajenos:
                ajenos["rule_id"] = a.ids["regla_privada"]
            rechazada("personal", op, _pedir(a.companera, op, ajenos, a.oid))
    assert not fallos, fallos

    # Un expediente es público, pero algunas lecturas le añaden lo propio. Cuando A declara
    # sus datos, cambia lo que A ve de él y no lo que ve B.
    lecturas = [
        op
        for op in _operaciones(client)
        if op.metodo == "get"
        and op.parametros
        and _excluida(op)
        and "organization_id" in str(op.esquema.get("parameters"))
    ]
    publicos = {
        "id_externo": a.ids["licitacion"],
        "licitacion_id": a.ids["licitacion"],
        "empresa_key": a.ids["empresa_id"],
    }

    def ver(equipo: Equipo) -> dict[str, tuple[int, str]]:
        vistas = {}
        for op in lecturas:
            respuesta = _pedir(equipo.duena, op, publicos, equipo.oid)
            # De un PDF, el texto sin la hora a la que se hizo, que también va en los bytes.
            es_pdf = respuesta.content.startswith(b"%PDF")
            texto = _texto(respuesta.content) if es_pdf else respuesta.text
            texto = re.sub(r"\d\d:\d\d\s+UTC", "", texto) if es_pdf else texto
            vistas[op.nombre] = (respuesta.status_code, texto)
        return vistas

    antes_a, antes_b = ver(a), ver(b)
    declarar_nif(a.duena, "B12345674", a.oid)
    capacidad = {"certificaciones": [{"nombre": "ISO 27001", "vigente_hasta": _LEJOS}]}
    exigir(a.duena.put(f"/organizations/{a.oid}/capabilities", json=capacidad))
    despues_a, despues_b = ver(a), ver(b)
    for nombre, de_b in despues_b.items():
        if de_b != antes_b[nombre] or a.marca in de_b[1]:
            fallos.append((nombre, antes_b[nombre], de_b))
    for nombre in _MEZCLAN_LO_PROPIO:
        # Sin esto, un rechazo o una lectura que ya no mezcla nada también cuadrarían.
        if despues_b[nombre][0] != 200 or despues_a[nombre] == antes_a[nombre]:
            fallos.append((nombre, "no prueba nada", despues_b[nombre]))
    for nombre in despues_a.keys() - _MEZCLAN_LO_PROPIO:
        if despues_a[nombre] != antes_a[nombre]:
            fallos.append((nombre, "mezcla lo propio y falta en la lista", despues_a[nombre]))
    assert not fallos, fallos

    # La misma petición de su dueña llega al objeto: puede chocar con su estado (409, 410,
    # 422), nunca con que no exista o no sea suyo. Los borrados al final, y los hijos antes.
    borrados = [op for op in operaciones if op.metodo == "delete"][::-1]
    for op in [op for op in operaciones if op.metodo != "delete"] + borrados:
        respuesta = _pedir(a.duena, op, _clasificar(op, a), a.oid)
        if respuesta.status_code in (401, 403, 404) or respuesta.status_code >= 500:
            fallos.append((op.nombre, respuesta.status_code, respuesta.text[:200]))
    assert not fallos, fallos


def test_lo_que_mezcla_lo_propio_pide_a_una_clave_leer_oportunidades() -> None:
    """El anuncio es público; lo que la organización tiene con él, no."""
    cerradas = _MEZCLAN_LO_PROPIO - _CALLAN_LO_PROPIO
    piden = {op: required_scope_for_request(*op.split(" ", 1)) for op in cerradas}
    assert piden == dict.fromkeys(cerradas, "pursuits:read")


# ── Identificadores en el cuerpo y en la query ───────────────────────────────


def _campos_con_id(op: Operacion, modelos: dict[str, Any]) -> set[str]:
    """Campos que pueden identificar un objeto: por el nombre, o enteros sin máximo."""
    campos = set()

    def mirar(nombre: str, esquema: dict[str, Any], vistos: tuple[str, ...] = ()) -> None:
        if "$ref" in esquema:
            modelo = esquema["$ref"].split("/")[-1]
            if modelo not in vistos:
                mirar(nombre, modelos[modelo], (*vistos, modelo))
            return
        for rama in ("anyOf", "oneOf", "allOf"):
            for opcion in esquema.get(rama, []):
                mirar(nombre, opcion, vistos)
        for anidado in ("items", "additionalProperties"):
            if isinstance(esquema.get(anidado), dict):
                mirar(nombre, esquema[anidado], vistos)
        for propiedad, valor in esquema.get("properties", {}).items():
            mirar(propiedad, valor, vistos)
        # El tope de un ``integer`` de Postgres no acota nada: también lo lleva un id.
        entero = esquema.get("type") == "integer" and esquema.get("maximum", _INT) >= _INT
        if entero or _PARECE_ID.search(nombre):
            campos.add(nombre)

    contenido = op.esquema.get("requestBody", {}).get("content", {})
    if "application/json" in contenido:
        mirar("", contenido["application/json"]["schema"])
    for parametro in op.esquema.get("parameters", []):
        if parametro["in"] == "query":
            mirar(parametro["name"], parametro["schema"])
    return {
        c
        for c in campos
        if c and c not in _NO_IDENTIFICAN and f"{op.nombre} {c}" not in _NO_IDENTIFICAN
    }


#: ``(yo, objeto) -> (query, cuerpo)``: ``yo`` son los objetos de quien pide, para lo que
#: acompaña al identificador; ``objeto``, los del equipo cuyo identificador se manda.
Armar = Callable[[dict[str, Any], dict[str, Any]], tuple[dict[str, Any], Any]]


@dataclass
class Campo:
    ruta: str
    nombres: tuple[str, ...]
    armar: Armar
    #: Lo que dice el rechazo. ``None``: contesta 200, sin nada ajeno.
    motivo: str | None = None
    #: Lo que dice un 200 con el objeto ajeno y con el propio. Sin ``propio``, un filtro
    #: trae algo de quien pide y lo demás cambia alguna fila suya.
    ajeno: str = ""
    propio: str = ""


_NO_ES_DEL_EQUIPO = "miembro activo de la organización"
_OBLIGACION = {"proxima_revision": "2098-01-01"}


def _responsable(ruta: str, **resto: Any) -> Campo:
    return Campo(
        ruta,
        ("responsable_user_id",),
        lambda yo, o: ({}, {"responsable_user_id": o["persona"], **resto}),
        _NO_ES_DEL_EQUIPO,
    )


def _control(campo: str, armar: Callable[[dict[str, Any], dict[str, Any]], Any]) -> Campo:
    return Campo(
        "PUT /api/v1/pursuits/{pursuit_id}/kit/control",
        (campo,),
        lambda yo, o: (
            {},
            {"revision": yo["control"], "huella": yo["huella"], campo: armar(yo, o)},
        ),
        "La oferta o sus adjuntos han cambiado",
    )


def _filtro(ruta: str, campo: str, objeto: str, **resto: Any) -> Campo:
    return Campo(ruta, (campo,), lambda yo, o: ({campo: o[objeto], **resto}, None))


def _etiqueta(
    accion: str, campo: str, armar: Callable[[dict[str, Any], dict[str, Any]], Any], **sale: str
) -> Campo:
    return Campo(
        f"POST /api/v1/etiquetas/{accion}", (campo,), lambda yo, o: ({}, armar(yo, o)), **sale
    )


def _webhook(ruta: str, motivo: str | None = "no pertenece a esta organización") -> Campo:
    regla = {"nombre": "n", "keyword": "x", "visibility": "organization"}
    return Campo(
        ruta,
        ("webhook_id",),
        lambda yo, o: (
            {},
            {**regla, "organization_id": yo["organizacion"], "webhook_id": o["webhook_id"]},
        ),
        motivo,
        propio="" if motivo else '"umbral_semanal"',
    )


_OBLIGACIONES = "/api/v1/pursuits/cartera/{cartera_id}/obligaciones"
_REVISIONES = f"POST {_OBLIGACIONES}/{{clave}}/revisiones"
_HECHA = {"fecha": "2026-12-02", "cumple": True}

_CAMPOS: list[Campo] = [
    Campo(
        "POST /api/v1/pursuits",
        ("responsible_user_id",),
        lambda yo, o: (
            {},
            {
                "licitacion_id": "EXP-NUEVO",
                "organization_id": yo["organizacion"],
                "responsible_user_id": o["persona"],
            },
        ),
        _NO_ES_DEL_EQUIPO,
    ),
    Campo(
        "PATCH /api/v1/pursuits/{pursuit_id}",
        ("responsible_user_id",),
        lambda yo, o: ({}, {"responsible_user_id": o["persona"]}),
        _NO_ES_DEL_EQUIPO,
    ),
    _filtro("GET /api/v1/pursuits", "etiqueta", "etiqueta_id"),
    _filtro("GET /api/v1/pursuits", "responsible_user_id", "duena"),
    _filtro("GET /api/v1/licitaciones", "etiqueta", "etiqueta_id"),
    _filtro("GET /api/v1/licitaciones/cursor", "etiqueta", "etiqueta_id"),
    Campo(
        "GET /api/v1/licitaciones/ids",
        ("etiqueta",),
        lambda yo, o: ({"etiqueta": o["etiqueta_id"]}, None),
        ajeno='"ids":[]',
        propio='"ids":["EXP-B"]',
    ),
    _filtro("GET /api/v1/exports/download", "responsible_user_id", "duena", recurso="pursuits"),
    _filtro("GET /api/v1/exports/crm", "responsible_user_id", "duena"),
    _filtro("GET /api/v1/pursuits/actividad", "usuario", "duena"),
    _filtro("GET /api/v1/pursuits/actividad", "antes_de_id", "evento"),
    Campo(
        "GET /api/v1/pursuits/direccion/carga",
        ("simular_persona",),
        lambda yo, o: (
            {"simular_persona": o["persona"], "simular_horas": 5, "simular_cierre": _LEJOS},
            None,
        ),
        "persona activa del equipo",
    ),
    Campo(
        "PUT /api/v1/pursuits/direccion/carga",
        ("user_id",),
        lambda yo, o: ({}, {"user_id": o["persona"], "horas_semanales": 10, "ausencias": []}),
        "persona activa del equipo",
    ),
    Campo(
        "PUT /api/v1/me/notification-preferences/entrega",
        ("relevo_user_id",),
        lambda yo, o: (
            {},
            {
                "pausa_hasta": (date.today() + timedelta(days=30)).isoformat(),
                "relevo_user_id": o["persona"],
            },
        ),
        "tiene que ser de tu equipo",
    ),
    _responsable("POST /api/v1/pursuits/{pursuit_id}/tasks", titulo="t"),
    _responsable("PATCH /api/v1/pursuits/{pursuit_id}/tasks/{task_id}"),
    Campo(
        "POST /api/v1/pursuits/{pursuit_id}/tasks",
        ("dependencias",),
        lambda yo, o: ({}, {"titulo": "t", "dependencias": [o["otra_tarea"]]}),
        "de esta misma oportunidad",
    ),
    Campo(
        "PATCH /api/v1/pursuits/{pursuit_id}/tasks/{task_id}",
        ("dependencias",),
        lambda yo, o: ({}, {"dependencias": [o["otra_tarea"]]}),
        "de esta misma oportunidad",
    ),
    Campo(
        "POST /api/v1/pursuits/{pursuit_id}/kit/responsable",
        ("responsable_user_id",),
        lambda yo, o: ({}, {"clave": yo["papel"], "responsable_user_id": o["persona"]}),
        _NO_ES_DEL_EQUIPO,
    ),
    _control("oferta_id", lambda yo, o: o["attachment_id"]),
    _control("justificante_id", lambda yo, o: o["attachment_id"]),
    _control("evidencias", lambda yo, o: {yo["requisito"]: o["attachment_id"]}),
    Campo(
        "POST /api/v1/pursuits/{pursuit_id}/adjuntos/desde-biblioteca",
        ("documento_id",),
        lambda yo, o: ({}, {"documento_id": o["documento_id"]}),
        "ya no está en la biblioteca",
    ),
    Campo(
        "PATCH /api/v1/pursuits/{pursuit_id}/preguntas/{clave}",
        ("documento_id",),
        lambda yo, o: (
            {},
            {
                "estado": "respondida",
                "enviada_el": "2026-12-01",
                "respondida_el": "2026-12-02",
                "respuesta": "r",
                "documento_id": o["documento_pliego"],
            },
        ),
        "no es de este expediente",
    ),
    _responsable(f"POST {_OBLIGACIONES}", titulo="t", **_OBLIGACION),
    _responsable(f"PATCH {_OBLIGACIONES}/{{clave}}", estado="vigente", **_OBLIGACION),
    _responsable(_REVISIONES, **_HECHA, **_OBLIGACION),
    Campo(
        _REVISIONES,
        ("corrige",),
        lambda yo, o: ({}, {**_HECHA, "corrige": o["revision"]}),
        "Esa revisión ya no es la última",
    ),
    _webhook("POST /api/v1/watchlist/rules"),
    _webhook("PUT /api/v1/watchlist/rules/{rule_id}"),
    # La vista previa comparte cuerpo con la regla, pero no guarda ni usa el webhook.
    _webhook("POST /api/v1/watchlist/rules/preview", None),
    Campo(
        "POST /api/v1/watchlist/rules/preview",
        ("comparar_regla_id",),
        lambda yo, o: (
            {"comparar_regla_id": o["rule_id"]},
            {"nombre": "n", "keyword": "x", "organization_id": yo["organizacion"]},
        ),
        "Regla no encontrada",
    ),
    # La etiqueta ajena sobre un objeto propio y sin etiquetar: ponerla enseñaría su nombre.
    _etiqueta(
        "aplicar",
        "etiqueta_id",
        lambda yo, o: {
            "etiqueta_id": o["etiqueta_id"],
            "objeto_tipo": "cuenta",
            "objeto_id": str(yo["cuenta_id"]),
        },
        ajeno='"cambiado":false',
        propio='"cambiado":true',
    ),
    # La propia sobre un objeto ajeno solo escribe una fila de quien la pone. Sobre el
    # suyo ya estaba puesta.
    _etiqueta(
        "aplicar",
        "objeto_id",
        lambda yo, o: {
            "etiqueta_id": yo["etiqueta_id"],
            "objeto_tipo": "oportunidad",
            "objeto_id": str(o["pursuit_id"]),
        },
        ajeno='"cambiado":true',
        propio='"cambiado":false',
    ),
    _etiqueta(
        "por-objeto",
        "objeto_ids",
        lambda yo, o: {"objeto_tipo": "oportunidad", "objeto_ids": [str(o["pursuit_id"])]},
        propio="SECRETO-B",
    ),
    *(
        _etiqueta(
            "quitar",
            campo,
            lambda yo, o, tipo=tipo, objeto=objeto: {
                "etiqueta_id": o["etiqueta_id"],
                "objeto_tipo": tipo,
                "objeto_id": str(o[objeto]),
            },
            ajeno='"cambiado":false',
            propio='"cambiado":true',
        )
        for campo, tipo, objeto in (
            ("etiqueta_id", "oportunidad", "pursuit_id"),
            ("objeto_id", "favorito", "licitacion"),
        )
    ),
    Campo(
        "GET /api/v1/organos/ficha",
        ("cuenta_id",),
        lambda yo, o: ({"cuenta_id": o["cuenta_id"]}, None),
        "Ningún órgano",
    ),
    Campo(
        "POST /api/v1/me/keys/rotate",
        ("key_id",),
        lambda yo, o: ({"key_id": o["clave_personal"]}, None),
        "API key no encontrada",
    ),
    Campo(
        "POST /api/v1/notifications/alerts/read",
        ("ids",),
        lambda yo, o: ({}, {"ids": [o["aviso"]], "organization_id": yo["organizacion"]}),
    ),
    Campo(
        "PUT /api/v1/organizations/{organization_id}/members/{member_user_id}",
        ("user_id",),
        lambda yo, o: ({}, {"user_id": o["persona"], "role": "admin"}),
        "no tiene membresía en esta organización",
    ),
    # Al irse alguien, sus ofertas no pueden pasar a quien no está en el equipo.
    Campo(
        "PUT /api/v1/organizations/{organization_id}/members/{member_user_id}",
        ("con_user_id",),
        lambda yo, o: (
            {},
            {
                "user_id": yo["persona"],
                "status": "revoked",
                "relevos": [{"pursuit_id": yo["pursuit_id"], "con_user_id": o["duena"]}],
            },
        ),
        "tiene que estar en el equipo",
    ),
    # Y a la vuelta no se lleva la oferta ni la tarea de otra organización, ni
    # nombrando a quien las lleva allí.
    Campo(
        "PUT /api/v1/organizations/{organization_id}/members/{member_user_id}",
        ("pursuit_id", "tarea_ids"),
        lambda yo, o: (
            {},
            {
                "user_id": yo["persona"],
                "relevos": [
                    {
                        "pursuit_id": o["pursuit_id"],
                        "con_user_id": o["duena"],
                        "tarea_ids": [o["task_id"]],
                    }
                ],
            },
        ),
    ),
    Campo(
        "POST /api/v1/organizations/{organization_id}/transfer-ownership",
        ("nuevo_owner_user_id",),
        lambda yo, o: ({}, {"nuevo_owner_user_id": o["persona"]}),
        "no es miembro activo",
    ),
]


def test_ningun_campo_admite_el_objeto_de_otra_organizacion(
    client: TestClient, api_db: Any
) -> None:
    """El identificador ajeno en el cuerpo o la query de una petición sobre lo propio."""
    a, b = _sembrar("A", client), _sembrar("B")
    sembrar_licitacion("EXP-NUEVO", "Otra", fecha_limite=_LEJOS)
    modelos = client.app.openapi()["components"]["schemas"]
    # Sin administración, donde B no entra, ni acceso, que no recibe objetos de cliente.
    operaciones = {
        op.nombre: op
        for op in _operaciones(client)
        if not op.ruta.startswith(("/api/v1/admin/", "/api/v1/auth/"))
    }
    con_id = {(n, c) for n, op in operaciones.items() for c in _campos_con_id(op, modelos)}
    probados = {(campo.ruta, nombre) for campo in _CAMPOS for nombre in campo.nombres}
    assert con_id == probados, (
        f"Sin probar: {sorted(con_id - probados)}; ya no existen: {sorted(probados - con_id)}. "
        "Un campo nuevo se añade a `_CAMPOS`, o a `_NO_IDENTIFICAN` con su motivo."
    )
    filas = Filas(a)

    def enviar(campo: Campo, objetos: Equipo) -> Any:
        op = operaciones[campo.ruta]
        yo = {**b.ids, "organizacion": b.oid}
        if "kit" in op.ruta:
            control = exigir(
                b.duena.get(
                    f"/pursuits/{yo['pursuit_id']}/kit/control", params={"organization_id": b.oid}
                )
            )
            yo |= {
                "control": control["revision"],
                "huella": control["huella"],
                "requisito": control["requisitos"][0]["clave"],
            }
            kit = exigir(
                b.duena.get(f"/pursuits/{yo['pursuit_id']}/kit", params={"organization_id": b.oid})
            )
            yo["papel"] = kit["items"][0]["clave"]
        query, cuerpo = campo.armar(yo, {**objetos.ids, "duena": objetos.duena.user_id})
        valores = {**_clasificar(op, b), "organization_id": b.oid}
        if "member_user_id" in valores:
            # La ruta repite a quién se cambia; si no cuadran, el 422 taparía el rechazo.
            valores["member_user_id"] = cuerpo["user_id"]
        return b.duena.client.request(
            op.metodo,
            re.sub(r"\{(\w+)\}", lambda m: str(valores[m[1]]), op.ruta),
            params={"organization_id": b.oid, **query},
            json=cuerpo,
            headers=b.duena.cab,
        )

    fallos = []
    for campo in _CAMPOS:
        respuesta = enviar(campo, a)
        cambiadas = filas.cambiadas()
        como_toca = (
            respuesta.status_code == 200 and campo.ajeno in respuesta.text
            if campo.motivo is None
            else respuesta.status_code in (403, 404, 409, 422) and campo.motivo in respuesta.text
        )
        if not como_toca or cambiadas or a.asoma_en(respuesta):
            fallos.append(
                (campo.ruta, campo.nombres, respuesta.status_code, cambiadas, respuesta.text[-300:])
            )
    assert not fallos, fallos

    # Con el objeto propio, la misma petición sale y se nota: los filtros, antes de cambiar
    # nada, traen lo suyo, y lo demás escribe.
    propias = Filas(b)
    for campo in sorted(_CAMPOS, key=lambda campo: not campo.ruta.startswith("GET")):
        respuesta = enviar(campo, b)
        cambiadas = propias.cambiadas()
        if campo.propio:
            se_nota = campo.propio in respuesta.text
        elif campo.motivo is None and campo.ruta.startswith("GET"):
            se_nota = b.asoma_en(respuesta)
        else:
            se_nota = bool(campo.motivo or cambiadas)
        if not respuesta.is_success or not se_nota:
            fallos.append((campo.ruta, campo.nombres, respuesta.status_code, respuesta.text[-300:]))
    assert not fallos, fallos
