"""Reprocesa lo ya guardado cuando mejora la regla o el lector que lo escribió.

Cada regla de :data:`REPROCESOS` lleva una ``version``. Subirla hace que la
pasada nocturna (``.github/workflows/reprocesos.yml``) la aplique otra vez a lo
guardado, por trozos y desde el cursor de la noche anterior, hasta terminar. La
``huella`` del código de la regla va junto a la versión:
``tests/test_unit_reprocesos.py`` falla si una cambia sin la otra.

Estado: la fila ``reproceso_<nombre>`` de ``ingestion_cursors``, con las
columnas reutilizadas (como ``scheduler/respaldo_zip_placsp.py``):

- ``last_modified``: última versión completada.
- ``etag``: versión en curso, o ``NULL``.
- ``last_entry_id``: cursor de la que está en curso.
- ``updated_at``: cuándo avanzó por última vez.

Sin fila, la versión ``hecha_al_estrenar`` cuenta como completada: ya se había
corrido a mano en producción. Una versión guardada mayor que la del código
tampoco reprocesa, que es lo que toca cuando corre un commit anterior (ADR-041).

Una vez terminada, ``--rehacer <nombre>`` la vuelve a pasar sin subir versión.

**Se quedan a mano** (``operaciones-datos.yml``, ``scrape-bulk.yml``):

- ``purga-pscp`` borra filas.
- ``partir-adjudicatarios``, ``backfill-fechas-ts``, ``backfill-adj-normalizado``,
  ``historico-agregadas`` y ``alertas-por-defecto`` son de una sola vez: lo nuevo
  ya entra bien.
- ``reingesta-pscp`` relee la fuente entera, no lo guardado. El dataset trae una
  fila por fase y cortarla a mitad deja fases viejas y el cursor de la fuente
  atrás; entera tarda más de dos horas.
- El bulk de PLACSP reescribe meses con el ZIP, que puede ser más viejo que lo
  que trajo el ATOM.
- Activar y repuntuar modelos es de ``ml-entrenar.yml`` y ``ml-scoring.yml``.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import inspect
import os
import re
import sys
import textwrap
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from db.database import get_cursor, set_cursor
from observability.alerts import AlertLevel, notify
from observability.logging import configure_logging, get_logger
from shared.dates import instante_utc
from shared.github_actions import runs_sin_terminar

log = get_logger(__name__)

#: Los que comparten el grupo de concurrency ``scrape`` con este workflow. En un
#: grupo, el que llega reemplaza al que espera: ``reprocesos.yml`` no entra si hay
#: uno en curso o en cola, y suelta el turno cuando aparece.
#: ``tests/test_unit_reprocesos.py`` compara la lista con los YAML.
WORKFLOWS_DE_INGESTA = (
    "scrape-daily.yml",
    "scrape-bulk.yml",
    "operaciones-datos.yml",
    "rekey-placsp.yml",
)
_CADA_CUANTO_MIRA_S = 60.0

#: Primer mes con adjudicaciones multilote guardadas sin lote.
_PRIMER_MES_LOTES = "2025-01"
#: Meses de ZIP hacia atrás en los que se busca el expediente de un aviso TED
#: vigente: PLACSP lo publica antes que TED, pero no medio año antes.
_MESES_TED = 6
#: Días entre dos pasadas de un reproceso que se repite por datos (``repetir_si``).
_DIAS_ENTRE_REPETICIONES = 7


@dataclass(frozen=True)
class Avance:
    """Lo que dejó un trozo: dónde sigue, si terminó y cuánto tocó."""

    cursor: str
    terminado: bool
    contadores: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Reproceso:
    nombre: str
    #: Se sube cuando cambia lo que la regla escribe.
    version: int
    #: Versión que producción ya tenía aplicada al registrarlo aquí.
    hecha_al_estrenar: int
    #: Procesa un trozo desde el cursor (``""`` = principio). Idempotente.
    trozo: Callable[[str], Avance]
    #: ``modulo:objeto`` del código y las constantes que deciden qué se escribe.
    regla: tuple[str, ...]
    #: :func:`huella_de` de ``regla`` con esta versión. No es un secreto: el
    #: ``pragma`` de su línea es para detect-secrets, que ve hexadecimal.
    huella: str
    #: Además de por versión, se repite (como mucho cada semana) si devuelve True.
    repetir_si: Callable[[], bool] | None = None


# ── Un trozo de cada reproceso ───────────────────────────────────────────────


def _criterio_precio(cursor: str) -> Avance:
    from db.criterios_precio import recalcular_lote
    from scraper.reglas_guardadas import recalcular

    lote = recalcular_lote(cursor, 500, recalcular, escribir=True)
    return Avance(
        cursor=lote.hasta or cursor,
        terminado=lote.hasta is None,
        contadores={
            "licitaciones": lote.licitaciones,
            "criterios": lote.criterios_reescritos,
            "pesos": lote.pesos_reescritos,
        },
    )


def _universo_negativos(cursor: str) -> Avance:
    from db.semillas import declarar_universo_negativos

    licitaciones, predicciones = declarar_universo_negativos(escribir=True)
    return Avance(cursor, True, {"licitaciones": licitaciones, "predicciones": predicciones})


def _reetiquetar_sap(cursor: str) -> Avance:
    from db.etiquetas_sap import candidatas_sap
    from db.upsert import upsert_licitaciones
    from scraper.reglas_guardadas import reetiquetada

    cambios = [nueva for lic in candidatas_sap() if (nueva := reetiquetada(lic)) is not None]
    upsert_licitaciones(cambios)
    return Avance(cursor, True, {"licitaciones": len(cambios)})


def _reencolar_documentos(cursor: str) -> Avance:
    from db.repositories.documentos import DocumentosRepository
    from scraper.document_fetcher import supported_content_types

    repo = DocumentosRepository()
    filas = repo.reencolar_formatos_soportados(sorted(supported_content_types()), aplicar=True)
    return Avance(
        cursor,
        True,
        {
            "formatos": sum(int(f["total"]) for f in filas),
            "fallos_pypdf": repo.reencolar_fallos_de_pypdf(aplicar=True),
            "rechazos": repo.reencolar_rechazos_del_cortafuegos(aplicar=True),
        },
    )


def _importe_tipo_pscp(cursor: str) -> Avance:
    from db.importe_tipo import aplicar_lote

    corregidas = aplicar_lote(2000)
    return Avance(cursor, corregidas == 0, {"licitaciones": corregidas})


def _empresas(cursor: str) -> Avance:
    """Resuelve las adjudicaciones sin empresa desde el principio de la tabla.

    El avance fino lo guarda ``services.entity_resolution`` en su propio cursor;
    aquí solo se apunta que ya se rebobinó.
    """
    from services.entity_resolution import reset_resolution_cursor, resolve_all_unlinked

    if not cursor:
        reset_resolution_cursor()
    stats = resolve_all_unlinked(resume=True, time_budget_s=0)  # exactamente un lote
    return Avance("rebobinado", stats.fetched == 0, stats.as_dict())


def _mes_mas(mes: str, n: int) -> str:
    total = int(mes[:4]) * 12 + int(mes[5:7]) - 1 + n
    return f"{total // 12}-{total % 12 + 1:02d}"


def _mes_actual() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


def _lotes(cursor: str) -> Avance:
    """Un ZIP mensual por trozo, del más viejo al más nuevo."""
    from scraper.reproceso_lotes import reprocesar

    mes = _mes_mas(cursor, 1) if cursor else _PRIMER_MES_LOTES
    if mes > _mes_actual():
        return Avance(cursor, True)
    resumen = reprocesar(mes, mes, aplicar=True)
    return Avance(
        mes,
        resumen.objetivo == 0 or mes == _mes_actual(),
        {"meses": resumen.meses, "adjudicaciones": resumen.filas_actualizadas},
    )


def _ted(cursor: str) -> Avance:
    """Un ZIP mensual por trozo, del más nuevo al más viejo: así pide el módulo."""
    from scraper.reproceso_ted import reprocesar

    mes = _mes_mas(cursor, -1) if cursor else _mes_actual()
    resumen = reprocesar(mes, mes, aplicar=True)
    return Avance(
        mes,
        resumen.objetivo == 0 or mes <= _mes_mas(_mes_actual(), -_MESES_TED),
        {"meses": resumen.meses, "nuevas": resumen.nuevas, "emparejadas": resumen.emparejadas},
    )


def _hay_ted_sin_expediente() -> bool:
    """El aviso del healthcheck: convocatorias TED vigentes cuyo expediente no llegó."""
    from db.repositories.dedupe import ted_esperando_placsp
    from scheduler.healthcheck import TED_ESPERA_PLACSP_HORAS

    antes_de = datetime.now(UTC) - timedelta(hours=TED_ESPERA_PLACSP_HORAS)
    return any(not fila["en_bd"] for fila in ted_esperando_placsp(antes_de.isoformat()))


REPROCESOS: tuple[Reproceso, ...] = (
    Reproceso(
        nombre="criterio-precio",
        version=1,
        hecha_al_estrenar=1,
        trozo=_criterio_precio,
        regla=(
            "scraper.reglas_guardadas:recalcular",
            "scraper.codice_parser:criterio_es_precio",
            "scraper.codice_parser:_codigos_normalizados",
            "scraper.codice_parser:_TIPOS_CRITERIO_PRECIO",
            "scraper.codice_parser:_MENCION_NEGADA_PRECIO",
            "scraper.codice_parser:_PRECIO_EXPLICITO",
            "scraper.codice_parser:_TOKENS_CRITERIO_PRECIO",
            "scraper.codice_parser:peso_publicado",
            "scraper.codice_parser:_REMITE_AL_PLIEGO",
            "scraper.codice_parser:peso_precio_de_criterios",
            "scraper.codice_parser:_PESO_TOTAL_PORCENTAJE",
            "scraper.codice_parser:_PESO_TOTAL_FRACCION",
        ),
        huella="a298f6912318b00f",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="universo-negativos",
        version=1,
        hecha_al_estrenar=1,
        trozo=_universo_negativos,
        regla=(
            "db.semillas:_NEGATIVO_SIN_UNIVERSO_SQL",
            "db.semillas:UNIVERSO_NEGATIVOS_SEMBRADOS",
        ),
        huella="f1da02596915e806",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="reetiquetar-sap",
        version=1,
        hecha_al_estrenar=1,
        trozo=_reetiquetar_sap,
        regla=(
            "scraper.reglas_guardadas:reetiquetada",
            "scraper.puerta_tecnologica:tiene_cpv_ti",
            "config.keywords:etiquetas_con_senal_firme",
            "config.keywords:_FIRMES_CON_CPV_TI",
            "db.etiquetas_sap:candidatas_sap",
        ),
        huella="0a27606e6b1b58e8",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="reencolar-documentos",
        version=1,
        hecha_al_estrenar=1,
        trozo=_reencolar_documentos,
        regla=(
            "scraper._document_extractors:_SUPPORTED_CONTENT_TYPES",
            "db.repositories.documentos:_FALLOS_DE_PYPDF",
        ),
        huella="fe75fbea3a083082",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="importe-tipo-pscp",
        version=1,
        # No se había corrido en producción: 26.452 filas pendientes el 2026-12-26.
        # Cuenta como hecha porque la primera reparación masiva la lanza el
        # propietario, una vez, con `rehacer` (docs/runbooks/reprocesos.md).
        hecha_al_estrenar=1,
        trozo=_importe_tipo_pscp,
        regla=("db.importe_tipo:_SQL_APLICAR",),
        huella="615c47694b21d0a2",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="empresas",
        version=1,
        hecha_al_estrenar=1,
        trozo=_empresas,
        regla=(
            "services.entity_resolution:resolve_unlinked_adjudicaciones",
            "services.entity_resolution:_resolve_simple",
            "services.entity_resolution:_resolve_ute",
            "services.entity_resolution:_fuzzy_candidate",
            "services.entity_resolution:FUZZY_THRESHOLD",
            "shared.normalization:normalize_company",
            "shared.normalization:normalize_nif",
            "shared.normalization:nif_de_relleno",
            "shared.normalization:nif_espanol_malformado",
            "shared.normalization:parse_ute_members",
        ),
        huella="18f3d157f86baf83",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="reproceso-lotes",
        version=1,
        hecha_al_estrenar=1,
        trozo=_lotes,
        regla=(
            "scraper.reproceso_lotes:asignaciones_de_entry",
            "scraper.codice_parser:_lote_del_resultado",
            "scraper.codice_parser:_XPATHS_LOTE_RESULTADO",
        ),
        huella="fba4ba068a08ddbe",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="reproceso-ted",
        version=1,
        hecha_al_estrenar=1,
        trozo=_ted,
        regla=(
            "scraper.reproceso_ted:BulkEsperadasPorTed",
            "scraper.reproceso_ted:id_evls_esperados",
            "services.dedupe:id_evl_de_url",
        ),
        huella="0d03e61014b955db",  # pragma: allowlist secret
        repetir_si=_hay_ted_sin_expediente,
    ),
)


# ── Huella ───────────────────────────────────────────────────────────────────


def _texto_de(referencia: str) -> str:
    modulo, _, nombre = referencia.partition(":")
    objeto: object = getattr(importlib.import_module(modulo), nombre)
    if inspect.isfunction(objeto) or inspect.isclass(objeto):
        # Por el árbol y sin docstrings: ni un comentario ni el formato mueven la huella.
        arbol = ast.parse(textwrap.dedent(inspect.getsource(objeto)))
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.FunctionDef | ast.ClassDef) and ast.get_docstring(nodo):
                nodo.body = nodo.body[1:] or [ast.Pass()]
        return ast.unparse(arbol)
    if isinstance(objeto, re.Pattern):
        return f"{objeto.pattern!r} {objeto.flags}"
    if isinstance(objeto, frozenset | set | dict):
        return repr(sorted(objeto.items() if isinstance(objeto, dict) else objeto))
    return repr(objeto)


def huella_de(reproceso: Reproceso) -> str:
    """Resumen del código y las constantes de la regla."""
    texto = "\n".join(f"{ref}\n{_texto_de(ref)}" for ref in reproceso.regla)
    return hashlib.sha256(texto.encode()).hexdigest()[:16]


# ── Estado ───────────────────────────────────────────────────────────────────


def _fila(nombre: str) -> str:
    return f"reproceso_{nombre}"


def _pendiente(reproceso: Reproceso) -> str | None:
    """El cursor desde el que hay que seguir, o ``None`` si no hay nada que hacer."""
    fila = get_cursor(_fila(reproceso.nombre))
    if fila is None:
        _guardar(reproceso.nombre, completada=reproceso.hecha_al_estrenar)
        fila = {"last_modified": reproceso.hecha_al_estrenar}
    if str(fila.get("etag") or "") == str(reproceso.version):
        return str(fila.get("last_entry_id") or "")
    if int(fila.get("last_modified") or 0) < reproceso.version:
        return ""
    if reproceso.repetir_si is not None:
        ultima = instante_utc(fila.get("updated_at"))
        vieja = ultima is None or datetime.now(UTC) - ultima >= timedelta(
            days=_DIAS_ENTRE_REPETICIONES
        )
        if vieja and reproceso.repetir_si():
            return ""
    return None


def _guardar(
    nombre: str, *, completada: int, en_curso: int | None = None, cursor: str = ""
) -> None:
    set_cursor(
        _fila(nombre),
        last_entry_id=cursor or None,
        etag=str(en_curso) if en_curso is not None else None,
        last_modified=str(completada),
    )


def _completada(reproceso: Reproceso) -> int:
    return int((get_cursor(_fila(reproceso.nombre)) or {}).get("last_modified") or 0)


# ── Pasada ───────────────────────────────────────────────────────────────────


def ingesta_a_la_espera() -> bool:
    """¿Hay otro workflow del grupo ``scrape`` en curso o en cola? Sin saberlo, sí."""
    repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")
    return any(runs_sin_terminar(repo, wf, token=token) != 0 for wf in WORKFLOWS_DE_INGESTA)


def correr(
    *,
    presupuesto_s: float,
    rehacer: str = "",
    ceder: Callable[[], bool] = ingesta_a_la_espera,
    registro: tuple[Reproceso, ...] = REPROCESOS,
    reloj: Callable[[], float] = time.monotonic,
) -> bool:
    """Avanza los reprocesos pendientes hasta terminar, agotar el tiempo o ceder el turno.

    Devuelve ``False`` si alguno lanzó. Ese se queda donde estaba, no frena a
    los demás y la noche siguiente se vuelve a intentar.
    """
    inicio = reloj()
    mirado = inicio
    for reproceso in registro:
        if reproceso.nombre == rehacer:
            _guardar(rehacer, completada=reproceso.version - 1, en_curso=reproceso.version)
    if ceder():
        log.info("reprocesos_cede_a_la_ingesta", reproceso=None)
        return True
    ok = True
    for reproceso in registro:
        cursor = _pendiente(reproceso)
        if cursor is None:
            continue
        completada = _completada(reproceso)
        totales: dict[str, int] = {}
        try:
            while True:
                if reloj() - inicio >= presupuesto_s:
                    log.info("reprocesos_presupuesto_agotado", reproceso=reproceso.nombre)
                    return ok
                if reloj() - mirado >= _CADA_CUANTO_MIRA_S:
                    mirado = reloj()
                    if ceder():
                        log.info("reprocesos_cede_a_la_ingesta", reproceso=reproceso.nombre)
                        return ok
                avance = reproceso.trozo(cursor)
                cursor = avance.cursor
                for clave, n in avance.contadores.items():
                    totales[clave] = totales.get(clave, 0) + n
                if avance.terminado:
                    _guardar(reproceso.nombre, completada=reproceso.version)
                    break
                _guardar(
                    reproceso.nombre,
                    completada=completada,
                    en_curso=reproceso.version,
                    cursor=cursor,
                )
        except Exception as exc:
            ok = False
            log.exception("reproceso_fallido", reproceso=reproceso.nombre, cursor=cursor)
            notify(
                AlertLevel.ERROR,
                "Reproceso automático interrumpido",
                f"«{reproceso.nombre}» (versión {reproceso.version}) falló: "
                f"{type(exc).__name__}: {exc}\nLo ya escrito queda hecho y la próxima noche "
                "sigue desde el mismo punto. Si se repite, necesita código: "
                "docs/runbooks/reprocesos.md.",
                reproceso=reproceso.nombre,
            )
            continue
        log.info(
            "reproceso_completado",
            reproceso=reproceso.nombre,
            version=reproceso.version,
            totales=totales,
        )
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reprocesa lo guardado con reglas anteriores")
    parser.add_argument("--presupuesto", type=float, default=3000.0, help="segundos")
    parser.add_argument(
        "--rehacer",
        default="",
        choices=["", *(r.nombre for r in REPROCESOS)],
        help="vuelve a pasar este reproceso sin subir su versión",
    )
    parser.add_argument("--huellas", action="store_true", help="imprime las huellas y sale")
    args = parser.parse_args(argv)
    if args.huellas:
        for reproceso in REPROCESOS:
            sys.stdout.write(f"{reproceso.nombre}: {huella_de(reproceso)}\n")
        return 0
    configure_logging()
    return 0 if correr(presupuesto_s=args.presupuesto, rehacer=args.rehacer) else 1


if __name__ == "__main__":
    raise SystemExit(main())
