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

Las que reparten o borran filas guardadas van por ``scheduler.reparacion_protegida``
(:func:`protegidas`): ensayan, comprueban cada lote y ``--deshacer <nombre>`` las
revierte. Las que vuelven a leer la fuente, por ``scheduler.relecturas``.

No caben todas en la misma hora, así que cada una va en un ``carril``: ``noche`` (lo
normal), ``mes`` (la hora de la cola de fallos, ``scheduler/dlq_retry.py``) o ``sabado``
(``.github/workflows/relectura-pscp.yml``).

**Se quedan a mano** (``operaciones-datos.yml``, ``scrape-bulk.yml``):

- ``historico-agregadas`` es de una sola vez: lo nuevo ya entra bien.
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
from collections.abc import Callable, Mapping, Set
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Literal, get_args

from db.database import get_cursor, set_cursor
from observability.alerts import AlertLevel, notify
from observability.logging import configure_logging, get_logger
from scraper.bulk_downloader import descargas_hasta
from scraper.resilience import PlazoAgotadoError
from shared.dates import instante_utc
from shared.github_actions import runs_sin_terminar

if TYPE_CHECKING:
    from scheduler.reparacion_protegida import Protegida

log = get_logger(__name__)

#: Los que comparten el grupo de concurrency ``scrape`` con este workflow. En un
#: grupo, el que llega reemplaza al que espera: ``reprocesos.yml`` no entra si hay
#: uno en curso o en cola, y suelta el turno cuando aparece.
#: ``tests/test_unit_reprocesos.py`` compara la lista con los YAML.
WORKFLOWS_DE_INGESTA = (
    "scrape-daily.yml",
    "scrape-bulk.yml",
    "operaciones-datos.yml",
    "relectura-pscp.yml",
)
_CADA_CUANTO_MIRA_S = 60.0

#: Primer mes con adjudicaciones multilote guardadas sin lote.
_PRIMER_MES_LOTES = "2025-01"
#: Primer mes de PLACSP que hay en el corpus: antes no hay organismos que buscar.
_PRIMER_MES_ADSCRIPCION = "2025-01"
#: Meses de ZIP hacia atrás en los que se busca el expediente de un aviso TED
#: vigente: PLACSP lo publica antes que TED, pero no medio año antes.
_MESES_TED = 6
#: Días entre dos pasadas de un reproceso que se repite por datos (``repetir_si``).
_DIAS_ENTRE_REPETICIONES = 7
#: Con el último avance más viejo que esto, un ZIP cortado avisa. Cuentan también las
#: noches que no corrió.
_DIAS_SIN_AVANZAR = 3


@dataclass(frozen=True)
class Avance:
    """Lo que dejó un trozo: dónde sigue, si terminó y cuánto tocó."""

    cursor: str
    terminado: bool
    contadores: dict[str, int] = field(default_factory=dict)
    #: Por esta noche ya está, aunque sobre tiempo: sigue la siguiente.
    pausa: bool = False


Carril = Literal["noche", "mes", "sabado"]


@dataclass(frozen=True)
class Reproceso:
    nombre: str
    #: Se sube cuando cambia lo que la regla escribe.
    version: int
    #: Versión que producción ya tenía aplicada al registrarlo aquí.
    hecha_al_estrenar: int
    #: Procesa un trozo desde el cursor (``""`` = principio). Idempotente.
    trozo: Callable[[str], Avance]
    #: ``modulo:objeto`` por donde se entra a la regla. Lo que usan esos objetos se
    #: sigue solo (:func:`piezas_de`).
    regla: tuple[str, ...]
    #: :func:`huella_de` de ``regla`` con esta versión. No es un secreto: el
    #: ``pragma`` de su línea es para detect-secrets, que ve hexadecimal.
    huella: str
    #: Además de por versión, se repite (como mucho cada semana) si devuelve True.
    repetir_si: Callable[[], bool] | None = None
    #: No corre mientras el que nombra siga pendiente. Va después en la lista.
    despues_de: str = ""
    #: Qué pasada lo corre.
    carril: Carril = "noche"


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
    from scraper._document_extractors import supported_content_types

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


def protegidas() -> dict[str, Protegida[int] | Protegida[str]]:
    """Las reparaciones con ensayo y diario, con la versión de su reproceso."""
    from db.reparaciones_datos import eventos_de_primer_plazo, por_retirar
    from db.sql_fragments import (
        UNIVERSO_AVISO_MODIFICACION,
        UNIVERSO_FICHA_RETIRADA,
        UNIVERSO_OTRO_SECTOR,
    )
    from scheduler.reparacion_protegida import Protegida
    from scraper.reglas_guardadas import de_otro_sector
    from services import empresas_mezcladas, reparaciones_datos

    versiones = {r.nombre: r.version for r in REPROCESOS}

    def fuera_del_radar(
        nombre: str, universo: str, pendientes: Callable[[], list[str]] | None = None
    ) -> Protegida[str]:
        return Protegida(
            nombre=nombre,
            version=versiones[nombre],
            pendientes=pendientes or partial(por_retirar, universo),
            aplicar=partial(reparaciones_datos.sacar_del_radar, universo=universo),
            comprobar=reparaciones_datos.comprobar_fuera_del_radar,
        )

    todas: tuple[Protegida[int] | Protegida[str], ...] = (
        Protegida(
            nombre="separar-empresas",
            version=versiones["separar-empresas"],
            pendientes=empresas_mezcladas.pendientes,
            aplicar=empresas_mezcladas.separar_lote,
            comprobar=empresas_mezcladas.comprobar_lote,
        ),
        fuera_del_radar("otro-sector", UNIVERSO_OTRO_SECTOR, de_otro_sector),
        Protegida(
            nombre="historial-importe",
            version=versiones["historial-importe"],
            pendientes=reparaciones_datos.historial_de_ruido,
            aplicar=reparaciones_datos.borrar_historial,
            comprobar=reparaciones_datos.comprobar_historial,
            # Buscar las pendientes recorre el historial entero en cada lote.
            lote=500,
        ),
        Protegida(
            nombre="eventos-plazo",
            version=versiones["eventos-plazo"],
            pendientes=eventos_de_primer_plazo,
            aplicar=reparaciones_datos.borrar_eventos_de_plazo,
            comprobar=reparaciones_datos.comprobar_eventos_de_plazo,
        ),
        fuera_del_radar("pscp-huerfanas", UNIVERSO_FICHA_RETIRADA),
        fuera_del_radar("avisos-modificacion", UNIVERSO_AVISO_MODIFICACION),
    )
    return {p.nombre: p for p in todas}


def _protegida(nombre: str) -> Callable[[str], Avance]:
    return lambda cursor: protegidas()[nombre].trozo(cursor)


def _fechas_ts(cursor: str) -> Avance:
    """5.000 filas de una tabla por trozo; el cursor es ``tabla:última clave``."""
    from db.fechas_ts import TABLAS, cursor_de_texto, rellenar_lote

    tablas = [t for t in TABLAS if t.backfill]
    nombre, _, clave = cursor.partition(":")
    i = next((n for n, t in enumerate(tablas) if t.nombre == nombre), 0)
    lote = rellenar_lote(tablas[i].nombre, cursor_de_texto(tablas[i], clave), 5000)
    if lote.hasta is not None:
        return Avance(f"{tablas[i].nombre}:{lote.hasta}", False, {"filas": lote.afectadas})
    if i + 1 == len(tablas):
        return Avance(cursor, True)
    return Avance(f"{tablas[i + 1].nombre}:", False)


def _fechas_no_coinciden() -> bool:
    from scheduler.jobs.cambios_solos import EVENTO_FECHAS

    return _midio_diferencias(EVENTO_FECHAS)


def _nombres_normalizados(cursor: str) -> Avance:
    from db.empresas import normalizar_lote

    escritas, ultimo = normalizar_lote(desde_id=int(cursor or 0), lote=5000, solo_vacias=False)
    hasta = cursor if ultimo is None else str(ultimo)
    return Avance(hasta, ultimo is None, {"adjudicaciones": escritas})


def _relectura_placsp(cursor: str) -> Avance:
    from scheduler.relecturas import releer_placsp

    return releer_placsp(cursor)


def _umbral_superado(nombre: str) -> bool:
    """La auditoría dio por mal lo que arregla ``nombre`` después de su última pasada.

    Una por violación: si releer no lo arregla, lo que falta no está en la fuente.
    """
    from services.recalibracion_verdad import falla_desde

    desde = falla_desde(nombre)
    ultima = instante_utc((get_cursor(_fila(nombre)) or {}).get("updated_at"))
    return desde is not None and (ultima is None or ultima.date() <= desde)


def _relectura_ted(cursor: str) -> Avance:
    from scheduler.relecturas import releer_ted

    return releer_ted(cursor)


def _relectura_pscp(cursor: str) -> Avance:
    from scheduler.relecturas import releer_pscp

    return releer_pscp(cursor)


def _buscar_actas(cursor: str) -> Avance:
    """Las fichas pendientes salen de la base: el cursor solo apunta qué portales no van hoy."""
    from scraper.actas_plataforma import buscar_actas_atrasadas

    hoy = datetime.now(UTC).date().isoformat()
    dia, *caidos = cursor.split() or [""]
    terminado, pausa, leidas, caidos = buscar_actas_atrasadas(caidos=caidos if dia == hoy else [])
    return Avance(" ".join([hoy, *caidos]), terminado, leidas, pausa=pausa)


def _etiquetas_galicia(cursor: str) -> Avance:
    from db.etiquetas_galicia import corregir

    return Avance(cursor, True, {"licitaciones": corregir()})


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


def mes_mas(mes: str, n: int) -> str:
    total = int(mes[:4]) * 12 + int(mes[5:7]) - 1 + n
    return f"{total // 12}-{total % 12 + 1:02d}"


def mes_actual() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


def _lotes(cursor: str) -> Avance:
    """Un ZIP mensual por trozo, del más viejo al más nuevo."""
    from scraper.reproceso_lotes import reprocesar

    mes = mes_mas(cursor, 1) if cursor else _PRIMER_MES_LOTES
    if mes > mes_actual():
        return Avance(cursor, True)
    resumen = reprocesar(mes, mes, aplicar=True)
    return Avance(
        mes,
        resumen.objetivo == 0 or mes == mes_actual(),
        {"meses": resumen.meses, "adjudicaciones": resumen.filas_actualizadas},
    )


def _ted(cursor: str) -> Avance:
    """Un ZIP mensual por trozo, del más nuevo al más viejo: así pide el módulo."""
    from scraper.reproceso_ted import reprocesar

    mes = mes_mas(cursor, -1) if cursor else mes_actual()
    resumen = reprocesar(mes, mes, aplicar=True)
    return Avance(
        mes,
        resumen.objetivo == 0 or mes <= mes_mas(mes_actual(), -_MESES_TED),
        {"meses": resumen.meses, "nuevas": resumen.nuevas, "emparejadas": resumen.emparejadas},
    )


def _rectificaciones_ted(cursor: str) -> Avance:
    """300 convocatorias por trozo: tres peticiones por su BT-04 y otras tres por sus versiones."""
    from db.repositories.dedupe import convocatorias_ted_desde
    from scraper.connectors.ted import TedConnector

    ids = convocatorias_ted_desde(cursor, 300)
    if not ids:
        return Avance(cursor, True)
    resumen = TedConnector().emparejar_rectificaciones_de(ids)
    return Avance(ids[-1], False, {"evaluadas": len(ids), "escondidas": resumen.confirmados})


def _nucleo_tipado(cursor: str) -> Avance:
    """Solo escribe las columnas nuevas, nunca las de texto de las que salen."""
    from db.nucleo_tipado import rellenar_lote

    lote = rellenar_lote(cursor, 5000)
    return Avance(str(lote.hasta or cursor), lote.hasta is None, {"licitaciones": lote.afectadas})


def _midio_diferencias(evento: str) -> bool:
    from db.cambios_solos import serie_diaria

    serie = serie_diaria(evento)
    return bool(serie) and serie[0][1] > 0


def _nucleo_no_coincide() -> bool:
    from scheduler.jobs.cambios_solos import EVENTO_NUCLEO

    return _midio_diferencias(EVENTO_NUCLEO)


def _adscripcion(cursor: str) -> Avance:
    """Primero lo que no pide ZIP; después, un mes por trozo del más nuevo al más viejo."""
    from scraper.reproceso_adscripcion import completar_mes, completar_pscp, recalcular

    if not cursor:
        return Avance(
            mes_mas(mes_actual(), 1),
            False,
            {"recalculadas": recalcular(), "pscp": completar_pscp()},
        )
    mes = mes_mas(cursor, -1)
    resumen = completar_mes(mes)
    return Avance(
        mes,
        resumen.pendientes == 0 or mes <= _PRIMER_MES_ADSCRIPCION,
        {"organismos": resumen.escritas},
    )


def _pago_administraciones(cursor: str) -> Avance:
    from scraper.pago_administraciones import MESES_A_LEER, cargar

    meses = [mes_mas(mes_actual(), -n) for n in range(1, MESES_A_LEER + 1)]
    return Avance(cursor, True, {"entidades": cargar(meses)})


def _hay_ted_sin_expediente() -> bool:
    """El aviso del healthcheck: convocatorias TED vigentes cuyo expediente no llegó."""
    from db.repositories.dedupe import ted_esperando_placsp
    from scheduler.healthcheck import TED_ESPERA_PLACSP_HORAS

    antes_de = datetime.now(UTC) - timedelta(hours=TED_ESPERA_PLACSP_HORAS)
    return any(not fila["en_bd"] for fila in ted_esperando_placsp(antes_de.isoformat()))


#: :func:`huella_de` una regla vacía.
_SIN_REGLA = "e3b0c44298fc1c14"  # pragma: allowlist secret

REPROCESOS: tuple[Reproceso, ...] = (
    Reproceso(
        nombre="criterio-precio",
        version=1,
        hecha_al_estrenar=1,
        trozo=_criterio_precio,
        regla=("scraper.reglas_guardadas:recalcular",),
        huella="ad1a6ae7bdcd3723",  # pragma: allowlist secret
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
        huella="56edf3314275f0de",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="reetiquetar-sap",
        version=1,
        hecha_al_estrenar=1,
        trozo=_reetiquetar_sap,
        regla=(
            "scraper.reglas_guardadas:reetiquetada",
            "db.etiquetas_sap:candidatas_sap",
        ),
        huella="a71ebbc432af4d23",  # pragma: allowlist secret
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
        huella="994f3364d7ab38e5",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="importe-tipo-pscp",
        version=1,
        # La primera reparación masiva se lanzó a mano, con `rehacer`, el 2026-12-30.
        hecha_al_estrenar=1,
        trozo=_importe_tipo_pscp,
        regla=("db.importe_tipo:_SQL_APLICAR",),
        huella="615c47694b21d0a2",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="separar-empresas",
        version=1,
        hecha_al_estrenar=0,
        trozo=_protegida("separar-empresas"),
        regla=("services.empresas_mezcladas:separar_lote",),
        huella="5b9c69e7ae7af652",  # pragma: allowlist secret
    ),
    # Delante de las de varias noches: mientras no corra, Mercado cuenta aviones como TI.
    Reproceso(
        nombre="otro-sector",
        version=1,
        hecha_al_estrenar=0,
        trozo=_protegida("otro-sector"),
        regla=(
            "scraper.reglas_guardadas:de_otro_sector",
            "db.reparaciones_datos:avisos_con_cpv_principal",
            "db.repositories.dedupe:tapan_un_aviso_del_radar",
            "db.repositories.dedupe:tapadas_por_un_aviso_del_radar",
            "db.events:casaron_con_una_alerta",
        ),
        huella="7a4457c80f70aab6",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="etiquetas-galicia",
        version=1,
        hecha_al_estrenar=0,
        trozo=_etiquetas_galicia,
        regla=("db.etiquetas_galicia:_SQL_CORREGIR",),
        huella="b836365736e4a5f3",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="nucleo-tipado",
        version=1,
        hecha_al_estrenar=0,
        trozo=_nucleo_tipado,
        regla=(
            "db.nucleo_tipado:_sql_rellenar",
            "db.nucleo_tipado:_divergencias_sql",
            "db.nucleo_tipado:importe_num_sql",
            "db.nucleo_tipado:duracion_num_sql",
        ),
        huella="932c6160711a91ae",  # pragma: allowlist secret
        repetir_si=_nucleo_no_coincide,
    ),
    Reproceso(
        nombre="empresas",
        # La 2 consta como completada en producción sin haberse corrido: esperaba
        # a que alguien separase antes las fichas. La 3 es la misma regla.
        version=3,
        hecha_al_estrenar=2,
        trozo=_empresas,
        regla=("services.entity_resolution:resolve_unlinked_adjudicaciones",),
        huella="dab0295e5405ee57",  # pragma: allowlist secret
        despues_de="separar-empresas",
    ),
    Reproceso(
        nombre="reproceso-lotes",
        version=1,
        hecha_al_estrenar=1,
        trozo=_lotes,
        regla=("scraper.reproceso_lotes:asignaciones_de_entry",),
        huella="9f25b172a074fab5",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="reproceso-ted",
        version=1,
        hecha_al_estrenar=1,
        trozo=_ted,
        regla=(
            "scraper.reproceso_ted:BulkEsperadasPorTed",
            "scraper.reproceso_ted:id_evls_esperados",
        ),
        huella="41ce7d0a2eb40555",  # pragma: allowlist secret
        repetir_si=_hay_ted_sin_expediente,
    ),
    Reproceso(
        nombre="rectificaciones-ted",
        version=1,
        hecha_al_estrenar=0,
        trozo=_rectificaciones_ted,
        regla=("services.dedupe:emparejar_rectificaciones_ted",),
        huella="a8dfe09b3bc14e5f",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="adscripcion-organos",
        version=2,
        hecha_al_estrenar=0,
        trozo=_adscripcion,
        regla=(
            "services.organos_adscripcion:ministerio_de",
            "services.organos_adscripcion:sector_de",
        ),
        huella="69ad00e7e30d7f73",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="pago-administraciones",
        version=1,
        hecha_al_estrenar=0,
        trozo=_pago_administraciones,
        regla=("scraper.pago_administraciones:leer_libro",),
        huella="c6d60cbdbcc398d6",  # pragma: allowlist secret
        # No arregla lo guardado: trae lo que Hacienda publica o corrige cada mes.
        repetir_si=lambda: True,
    ),
    Reproceso(
        nombre="fechas-ts",
        version=1,
        hecha_al_estrenar=0,
        trozo=_fechas_ts,
        regla=("db.fechas_ts:TABLAS", "db.fechas_ts:sql_rellenar", "db.nucleo_tipado:ts_sql"),
        huella="12824d273cc6a684",  # pragma: allowlist secret
        repetir_si=_fechas_no_coinciden,
    ),
    Reproceso(
        nombre="nombres-normalizados",
        version=1,
        hecha_al_estrenar=0,
        trozo=_nombres_normalizados,
        regla=(
            "shared.normalization:normalize_company",
            "shared.normalization:normalize_nif",
        ),
        huella="38690fa97eb8a649",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="historial-importe",
        version=1,
        hecha_al_estrenar=0,
        trozo=_protegida("historial-importe"),
        regla=("services.reparaciones_datos:es_ruido", "db.historial_ruido:_CANDIDATOS_SQL"),
        huella="229e702ffd1d226f",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="eventos-plazo",
        version=1,
        hecha_al_estrenar=0,
        trozo=_protegida("eventos-plazo"),
        regla=("db.reparaciones_datos:_EVENTO_DE_PRIMER_PLAZO",),
        huella="4dcae48f91aac068",  # pragma: allowlist secret
    ),
    Reproceso(
        nombre="pscp-huerfanas",
        version=1,
        hecha_al_estrenar=0,
        trozo=_protegida("pscp-huerfanas"),
        regla=("db.reparaciones_datos:_FICHA_SIN_FUENTE",),
        huella="ff47161aaa94e26b",  # pragma: allowlist secret
    ),
    # Las relecturas no tienen regla que vigilar: qué cambio del lector merece volver a
    # leer años de anuncios lo decide quien lo hace, y entonces sube la versión.
    # Versión 3: lo que se cerró sin adjudicar, que hasta entonces no se guardaba.
    Reproceso(
        nombre="relectura-ted",
        version=3,
        hecha_al_estrenar=0,
        trozo=_relectura_ted,
        regla=(),
        huella=_SIN_REGLA,
    ),
    Reproceso(
        nombre="avisos-modificacion",
        version=1,
        hecha_al_estrenar=0,
        trozo=_protegida("avisos-modificacion"),
        regla=("db.reparaciones_datos:_AVISO_DE_MODIFICACION",),
        huella="41e0b9c23eb46094",  # pragma: allowlist secret
        # Qué filas son avisos de modificación lo dice la tabla que llena esa relectura.
        despues_de="relectura-ted",
    ),
    # Va el último de la noche: son horas de portales, a una petición por segundo.
    Reproceso(
        nombre="buscar-actas",
        version=1,
        hecha_al_estrenar=0,
        trozo=_buscar_actas,
        regla=(),
        huella=_SIN_REGLA,
    ),
    Reproceso(
        nombre="relectura-placsp",
        version=3,
        hecha_al_estrenar=0,
        trozo=_relectura_placsp,
        regla=(),
        huella=_SIN_REGLA,
        repetir_si=partial(_umbral_superado, "relectura-placsp"),
        carril="mes",
    ),
    Reproceso(
        nombre="relectura-pscp",
        version=3,
        hecha_al_estrenar=0,
        trozo=_relectura_pscp,
        regla=(),
        huella=_SIN_REGLA,
        repetir_si=partial(_umbral_superado, "relectura-pscp"),
        carril="sabado",
    ),
)


# ── Huella ───────────────────────────────────────────────────────────────────


#: Paquetes cuyas funciones y constantes se siguen desde la regla. ``db`` no: leer
#: y escribir no es la regla; el SQL que sí decide va escrito en ``regla``.
_PAQUETES_DE_REGLA = frozenset({"config", "scraper", "services", "shared"})
#: Donde se deja de seguir. El lector de PLACSP entero no decide a quién busca el
#: reproceso de TED, y con él dentro cada arreglo del parser movería su huella.
_FUERA_DE_LA_HUELLA = frozenset({"scraper.connectors.placsp:PlacspBulkConnector"})


def _objeto(referencia: str) -> object:
    modulo, _, nombre = referencia.partition(":")
    objeto: object = getattr(importlib.import_module(modulo), nombre)
    # `unwrap`: una función con `lru_cache` no es una función para `inspect`.
    return inspect.unwrap(objeto) if callable(objeto) else objeto


def _arbol(objeto: object) -> ast.Module | None:
    """El código de una función o clase, sin docstrings; ``None`` para lo demás.

    Por el árbol: ni un comentario ni el formato mueven la huella.
    """
    if not (inspect.isfunction(objeto) or inspect.isclass(objeto)):
        return None
    arbol = ast.parse(textwrap.dedent(inspect.getsource(objeto)))
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.FunctionDef | ast.ClassDef) and ast.get_docstring(nodo):
            nodo.body = nodo.body[1:] or [ast.Pass()]
    return arbol


def _valor(objeto: object) -> str:
    """``repr`` que no depende del orden de un conjunto ni recorta una regex larga."""
    if isinstance(objeto, re.Pattern):
        return f"{objeto.pattern!r} {objeto.flags}"
    if isinstance(objeto, Mapping):
        return f"{{{', '.join(sorted(f'{_valor(k)}: {_valor(v)}' for k, v in objeto.items()))}}}"
    if isinstance(objeto, Set):
        return f"{{{', '.join(sorted(_valor(x) for x in objeto))}}}"
    if isinstance(objeto, list | tuple):
        return f"[{', '.join(_valor(x) for x in objeto)}]"
    return repr(objeto)


def _texto_de(referencia: str) -> str:
    objeto = _objeto(referencia)
    arbol = _arbol(objeto)
    return ast.unparse(arbol) if arbol is not None else _valor(objeto)


def _usa(referencia: str) -> set[str]:
    """Funciones, clases y CONSTANTES del repo que nombra el código de ``referencia``."""
    objeto = _objeto(referencia)
    arbol = _arbol(objeto)
    if arbol is None:
        return set()
    propio = inspect.getmodule(objeto)
    nombrados: set[tuple[str, str]] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.ImportFrom) and nodo.module:
            nombrados |= {(nodo.module, alias.name) for alias in nodo.names}
        elif isinstance(nodo, ast.Name):
            nombrados.add((propio.__name__ if propio else "", nodo.id))
        elif isinstance(nodo, ast.Attribute) and isinstance(nodo.value, ast.Name):
            modulo = getattr(propio, nodo.value.id, None)
            if inspect.ismodule(modulo):
                nombrados.add((modulo.__name__, nodo.attr))
    usadas: set[str] = set()
    for modulo_, nombre in nombrados:
        if modulo_.partition(".")[0] not in _PAQUETES_DE_REGLA:
            continue
        if not hasattr(importlib.import_module(modulo_), nombre):
            continue  # un parámetro o una variable local
        pieza = _objeto(f"{modulo_}:{nombre}")
        if inspect.isfunction(pieza) or inspect.isclass(pieza):
            # Por donde se define y no por donde se importa.
            if pieza.__module__.partition(".")[0] in _PAQUETES_DE_REGLA:
                usadas.add(f"{pieza.__module__}:{pieza.__qualname__}")
        elif nombre.isupper() and isinstance(
            pieza, str | int | float | tuple | list | Mapping | Set | re.Pattern
        ):
            usadas.add(f"{modulo_}:{nombre}")
    return usadas - _FUERA_DE_LA_HUELLA


def piezas_de(reproceso: Reproceso) -> set[str]:
    """Todo lo que decide la regla: sus entradas y lo que estas usan, hasta el final."""
    piezas: set[str] = set()
    pendientes = set(reproceso.regla)
    while pendientes:
        pieza = pendientes.pop()
        piezas.add(pieza)
        pendientes |= _usa(pieza) - piezas
    return piezas


def huella_de(reproceso: Reproceso) -> str:
    """Resumen del código y las constantes de la regla."""
    texto = "\n".join(f"{ref}\n{_texto_de(ref)}" for ref in sorted(piezas_de(reproceso)))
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


def _sin_avanzar(reproceso: Reproceso, completada: int) -> bool:
    """¿Hace días de su último avance? Entonces el corte ya no es una mala noche."""
    fila = get_cursor(_fila(reproceso.nombre)) or {}
    if str(fila.get("etag") or "") != str(reproceso.version):
        # Se cortó en el primer trozo: la cuenta empieza ahora.
        _guardar(reproceso.nombre, completada=completada, en_curso=reproceso.version)
        return False
    ultima = instante_utc(fila.get("updated_at"))
    return ultima is not None and datetime.now(UTC) - ultima >= timedelta(days=_DIAS_SIN_AVANZAR)


def terminado(nombre: str, registro: tuple[Reproceso, ...] = REPROCESOS) -> bool:
    """¿Se completó su versión actual? Sin fila de estado, no."""
    (reproceso,) = (r for r in registro if r.nombre == nombre)
    return _completada(reproceso) >= reproceso.version


# ── Pasada ───────────────────────────────────────────────────────────────────


def ingesta_a_la_espera() -> bool:
    """¿Hay otro workflow del grupo ``scrape`` en curso o en cola? Sin saberlo, sí."""
    repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")
    # `relectura-pscp.yml` está en la lista y corre esto mismo: no se cede a sí mismo.
    este = os.environ.get("GITHUB_WORKFLOW_REF", "")
    return any(
        runs_sin_terminar(repo, wf, token=token) != 0
        for wf in WORKFLOWS_DE_INGESTA
        if f"/{wf}@" not in este
    )


def correr(
    *,
    presupuesto_s: float,
    rehacer: str = "",
    ceder: Callable[[], bool] = ingesta_a_la_espera,
    registro: tuple[Reproceso, ...] = REPROCESOS,
    carril: Carril = "noche",
    reloj: Callable[[], float] = time.monotonic,
) -> bool:
    """Avanza los reprocesos pendientes hasta terminar, agotar el tiempo o ceder el turno.

    Solo los de ``carril``; ``rehacer`` marca el que nombre, sea del que sea.

    Devuelve ``False`` si alguno lanzó. Ese se queda donde estaba, no frena a
    los demás y la noche siguiente se vuelve a intentar.
    """
    limite = time.monotonic() + presupuesto_s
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
        if reproceso.carril != carril:
            continue
        cursor = _pendiente(reproceso)
        if cursor is None:
            continue
        if reproceso.despues_de and not terminado(reproceso.despues_de, registro):
            log.info("reproceso_espera", reproceso=reproceso.nombre, a=reproceso.despues_de)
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
                with descargas_hasta(limite):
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
                if avance.pausa:
                    break
        except Exception as exc:
            if isinstance(exc, PlazoAgotadoError) and not _sin_avanzar(reproceso, completada):
                log.info(
                    "reprocesos_presupuesto_agotado", reproceso=reproceso.nombre, motivo=str(exc)
                )
                return ok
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
            "reproceso_completado" if avance.terminado else "reproceso_en_pausa",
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
    parser.add_argument(
        "--deshacer",
        default="",
        choices=["", *protegidas()],
        help="revierte lo que hizo esta reparación en los últimos 30 días, y sale",
    )
    parser.add_argument("--carril", default="noche", choices=get_args(Carril))
    parser.add_argument("--huellas", action="store_true", help="imprime las huellas y sale")
    args = parser.parse_args(argv)
    if args.huellas:
        for reproceso in REPROCESOS:
            sys.stdout.write(f"{reproceso.nombre}: {huella_de(reproceso)}\n")
        return 0
    configure_logging()
    if args.deshacer:
        from scheduler.reparacion_protegida import DiarioCaducado

        try:
            hecho = protegidas()[args.deshacer].deshacer()
        except DiarioCaducado as exc:
            log.error("reparacion_caducada", reparacion=args.deshacer, motivo=str(exc))
            return 1
        if not hecho.revertidas and not hecho.conservadas:
            log.error("reparacion_nada_que_deshacer", reparacion=args.deshacer)
            return 1
        log.info(
            "reparacion_deshecha",
            reparacion=args.deshacer,
            revertidas=hecho.revertidas,
            conservadas=hecho.conservadas,
        )
        return 0
    ok = correr(presupuesto_s=args.presupuesto, rehacer=args.rehacer, carril=args.carril)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
