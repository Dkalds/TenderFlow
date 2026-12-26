"""Cierra o vuelve a poner en cola las entradas agotadas de la DLQ, sin una persona.

Una entrada agotada ya no se reintenta (``scheduler.dlq_retry``). Aquí se decide
qué hacer con cada una, por este orden:

1. **El dato ya entró por otra vía**: se cierra.

   - Fallo de una pasada: una pasada posterior de la misma fuente fue bien. El
     cursor no avanza en una fallida, así que la siguiente releyó ese tramo.
   - Fallo de un aviso (``parse``, ``adjudicacion``): su expediente se reescribió
     después y el fallo no se ha repetido.

2. **Pasaron ``DLQ_DESCARTE_DIAS`` días** desde el primer fallo: se descarta.
3. **La causa era pasajera**: vuelve a la cola con sus reintentos a cero. Un error
   de esquema, cuando la BD ya tiene la revisión del código; uno de red o de BD,
   un día después de agotarse; un tramo saltado del feed, también al día.

El resto espera: necesita código, y ya avisó al agotarse.

shortcut: un aviso suelto de una fuente incremental no se relee, espera a que su
expediente se vuelva a publicar. Releer su mes entero son hasta 60 min por un aviso.
Con más de unos pocos al mes (ninguno de julio a diciembre de 2026), releer solo ese
aviso del ZIP, como ``scraper/reproceso_ted.py``.

Cada decisión queda en ``audit_log`` (``dlq.discarded`` o ``dlq.requeued``) con
actor ``auto:<regla>``. Solo se cierra el registro del fallo: no se toca ningún
dato. Si el mismo fallo vuelve, ``record_failure`` abre una entrada nueva.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from config import settings
from db.dlq import AgotadaPorCerrar, agotadas_por_cerrar, discard, requeue, ultimas_extracciones
from db.repositories.source_health import SourceHealthRepository
from db.schema_revision import diagnosticar
from observability.alerts import AlertLevel, notify
from observability.logging import get_logger
from scheduler.dlq_retry import (
    AMBITOS_DE_AVISO,
    ERRORES_DE_ESQUEMA,
    ERRORES_PASAJEROS,
    clave_de_pasada,
)
from scraper.connectors.watched_company_awards import AMBITO_HUECO
from services.auditoria_automatica import EventoAutomatico, registrar
from shared.audit_events import DLQ_DISCARDED, DLQ_REQUEUED
from shared.dates import instante_utc
from shared.identidad_placsp import PREFIJOS_ACOTADOS_POR_ORGANO

log = get_logger(__name__)

#: Entradas por pasada. shortcut: con más de 500 agotadas que esperan, las nuevas
#: no se miran hasta que las viejas cumplan el plazo; paginar si se llega ahí.
_TOPE = 500
PRESUPUESTO_S = 45.0
_ESPERA_PASAJEROS = timedelta(days=1)


def _expediente(fila: AgotadaPorCerrar) -> str | None:
    """``id_externo`` del aviso que falló, si ``payload_ref`` lo da."""
    ref = str(fila.get("payload_ref") or "")
    if fila.get("scope") == "adjudicacion":
        # licitacion_id:nif:importe (db.upsert)
        partes = ref.rsplit(":", 2)
        return partes[0] if len(partes) == 3 else None
    if fila.get("scope") == "parse" and ref:
        # PLACSP deja la clave entera (``clave_de_aviso`` del conector), o el
        # ``<updated>`` o el fichero si no la pudo leer: esos no casan con ninguna
        # fila y la entrada espera al plazo. PSCP y TED dejan el id sin prefijo.
        es_clave = ref.split(":", 1)[0] in PREFIJOS_ACOTADOS_POR_ORGANO
        return ref if es_clave else f"{fila['fuente']}:{ref}"
    return None


def _regla(
    fila: AgotadaPorCerrar,
    *,
    ahora: datetime,
    exitos: Mapping[str, datetime | None],
    extracciones: Mapping[str, str],
    esquema_al_dia: bool,
) -> str | None:
    """La regla que decide esta entrada, o ``None`` si le toca esperar."""
    creada = instante_utc(fila["created_at"]) or ahora
    fallo = instante_utc(fila.get("last_attempt_at")) or creada
    scope = str(fila.get("scope") or "")
    es_hueco = scope.startswith(AMBITO_HUECO)

    if scope in AMBITOS_DE_AVISO:
        escrita = instante_utc(extracciones.get(_expediente(fila) or ""))
        if escrita is not None and escrita > fallo and not fila["repetida"]:
            return "expediente_presente"
    elif not es_hueco:
        exito = exitos.get(clave_de_pasada(fila["fuente"]))
        if exito is not None and exito > fallo:
            return "pasada_posterior"

    if ahora - creada >= timedelta(days=settings.DLQ_DESCARTE_DIAS):
        return "irrecuperable"

    if fila.get("error_type") in ERRORES_DE_ESQUEMA:
        return "esquema_al_dia" if esquema_al_dia else None
    agotada = instante_utc(fila["exhausted_at"]) or ahora
    if (es_hueco or fila.get("error_type") in ERRORES_PASAJEROS) and (
        ahora - agotada >= _ESPERA_PASAJEROS
    ):
        return "causa_pasajera"
    return None


def _evento(tipo: str, regla: str, fila: AgotadaPorCerrar) -> EventoAutomatico:
    return EventoAutomatico(
        event_type=tipo,
        regla=regla,
        resource=f"failed_extraction:{fila['id']}",
        detail=(
            f"{_MOTIVOS[regla]} fuente={fila['fuente']} scope={fila.get('scope')} "
            f"error={fila.get('error_type')}"
        ),
    )


_MOTIVOS = {
    "expediente_presente": "su expediente se volvió a escribir después del fallo.",
    "pasada_posterior": "una pasada posterior de la fuente fue bien.",
    "irrecuperable": "agotó el plazo sin que conste que el dato entrara.",
    "esquema_al_dia": "la BD ya tiene la revisión del código.",
    "causa_pasajera": "error de red o de BD, o tramo saltado: se vuelve a intentar.",
    "duplicada": "ya hay otra entrada abierta para el mismo fallo.",
}


def atender_agotadas() -> dict[str, int]:
    """Aplica las reglas a las agotadas. Devuelve cuántas entradas decidió cada una."""
    inicio = time.monotonic()
    filas = agotadas_por_cerrar(_TOPE)
    if not filas:
        return {}
    ahora = datetime.now(UTC)
    exitos = {
        str(f["source"]): instante_utc(f.get("last_success_at"))
        for f in SourceHealthRepository().list_health()
    }
    extracciones = ultimas_extracciones({e for f in filas if (e := _expediente(f))})
    esquema_al_dia = (
        any(f.get("error_type") in ERRORES_DE_ESQUEMA for f in filas)
        and diagnosticar().resultado == "ok"
    )

    hechas: Counter[str] = Counter()
    descartadas: list[AgotadaPorCerrar] = []
    rastro: list[EventoAutomatico] = []
    try:
        for fila in filas:
            if time.monotonic() - inicio >= PRESUPUESTO_S:
                break
            regla = _regla(
                fila,
                ahora=ahora,
                exitos=exitos,
                extracciones=extracciones,
                esquema_al_dia=esquema_al_dia,
            )
            if regla is None:
                hechas["en_espera"] += 1
                continue
            if regla in ("esquema_al_dia", "causa_pasajera"):
                estado = requeue(fila["id"])
                if estado == "agotada":
                    rastro.append(_evento(DLQ_REQUEUED, regla, fila))
                    hechas[regla] += 1
                if estado != "duplicada":
                    continue
                regla = "duplicada"
            if discard(fila["id"]) in ("agotada", "abierta"):
                rastro.append(_evento(DLQ_DISCARDED, regla, fila))
                hechas[regla] += 1
                if regla == "irrecuperable":
                    descartadas.append(fila)
    finally:
        # También si una entrada falla: las anteriores ya están decididas.
        registrar(rastro)

    if descartadas:
        por_causa = Counter(
            (f["fuente"], str(f.get("scope") or ""), str(f.get("error_type") or ""))
            for f in descartadas
        )
        notify(
            AlertLevel.WARN,
            "DLQ: entradas descartadas sin recuperar el dato",
            (
                f"{len(descartadas)} entrada(s) llevaban {settings.DLQ_DESCARTE_DIAS} días o "
                "más sin que conste que el dato entrara por otra vía. Se descartan solas:\n"
                + "\n".join(
                    f"- {fuente} · {scope} · {error}: {n}"
                    for (fuente, scope, error), n in por_causa.most_common(20)
                )
                + "\nCómo mirar si falta algo, en docs/runbooks/dlq-replay.md."
            ),
        )
    log.info("dlq_agotadas", agotadas=len(filas), **hechas)
    return dict(hechas)
