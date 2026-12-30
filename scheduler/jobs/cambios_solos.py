"""Enciende y apaga solo lo que antes esperaba a que alguien mirase una medición.

**Los tres cambios de lectura** (:data:`CAMBIOS`, ``db/lecturas.py``), una vez al día,
en el cierre de la pasada: mide cuánto se apartan las columnas nuevas de las antiguas,
lo deja en ``ops_events`` y decide con la serie. :data:`DIAS_LIMPIOS` días seguidos a
cero y sus índices válidos encienden; una diferencia apaga y vuelve a contar. La serie
de ``follows`` la deja ``follows_paridad``. Mide y no repara: si lo hiciera, el número
sería siempre cero. Las sombras del núcleo las corrige ``scheduler/reprocesos.py``.

**La búsqueda por significado**, una vez por semana, con el resultado de
``tests/eval/test_eval_semantica.py`` (``.github/workflows/busqueda-semantica.yml``)::

    python -m scheduler.jobs.cambios_solos --semantica resultado.json

**Lo que puso una persona no se toca.** Se nota porque el valor no es el último que
dejó este proceso, y vuelve a decidir él cuando alguien lo pone como lo dejó. Una que
él ya tiene apagada se deja apagada a propósito poniéndola activa al 0 %.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from db import cambios_solos as sql
from db import fechas_ts, nucleo_tipado
from db import registros_mantenimiento as registros
from db.audit import log_event
from db.feature_flags import FLAG_BUSQUEDA_SEMANTICA
from observability.alerts import AlertLevel, notify
from observability.logging import configure_logging, get_logger
from observability.ops_events import flush_events, record_event
from scheduler.jobs.follows_paridad import TIPO_EVENTO as EVENTO_FOLLOWS
from shared.audit_events import FEATURE_FLAG_SET

log = get_logger(__name__)

EVENTO_FECHAS = "fechas_ts_divergencias"
EVENTO_NUCLEO = "nucleo_tipado_divergencias"

DIAS_LIMPIOS = 14
#: Entre dos mediciones seguidas: un día sin pasada no rompe la racha.
_HUECO_MAX_DIAS = 2
_FILAS_POR_LOTE = 5000


@dataclass(frozen=True)
class Cambio:
    flag: str
    #: ``ops_events`` con cuántas filas no coinciden.
    evento: str
    #: Sin ellos, la lectura nueva sale bien pero lenta.
    indices: tuple[str, ...] = ()


CAMBIOS: tuple[Cambio, ...] = (
    Cambio("follows_lectura", EVENTO_FOLLOWS),
    Cambio("fechas_ts_lectura", EVENTO_FECHAS, ("idx_lic_fecha_extraccion_ts",)),
    Cambio(
        "nucleo_tipado_lectura",
        EVENTO_NUCLEO,
        ("idx_lic_cursor_ts", "idx_lic_fecha_publicacion_ts", "idx_lic_fecha_limite_ts"),
    ),
)

#: Las flags que lleva este proceso, para el informe mensual.
FLAGS: tuple[str, ...] = (*(c.flag for c in CAMBIOS), FLAG_BUSQUEDA_SEMANTICA)


def _divergencias_fechas() -> int:
    total = 0
    for tabla in fechas_ts.TABLAS:
        desde: str | int | None = fechas_ts.cursor_inicial(tabla)
        while desde is not None:
            lote = fechas_ts.verificar_lote(tabla.nombre, desde, _FILAS_POR_LOTE)
            total += lote.afectadas
            desde = lote.hasta
    return total


def _divergencias_nucleo() -> int:
    total = 0
    desde: str | int | None = ""
    while desde is not None:
        lote = nucleo_tipado.verificar_lote(desde, _FILAS_POR_LOTE)
        total += lote.afectadas
        desde = lote.hasta
    return total


_MEDICIONES: tuple[tuple[str, Callable[[], int]], ...] = (
    (EVENTO_FECHAS, _divergencias_fechas),
    (EVENTO_NUCLEO, _divergencias_nucleo),
)


def decidir(serie: Sequence[tuple[date, float]], hoy: date) -> bool | None:
    """Encender, apagar o, con ``None``, dejarlo como está. La serie, de nueva a vieja."""
    if serie and serie[0][1] > 0:
        return False
    limpios, siguiente = 0, hoy
    for dia, diferencias in serie:
        if diferencias > 0 or (siguiente - dia).days > _HUECO_MAX_DIAS:
            break
        limpios, siguiente = limpios + 1, dia
    return True if limpios >= DIAS_LIMPIOS else None


def _poner(flag: str, encendida: bool, motivo: str, *, de_serie: bool) -> None:
    """Deja la flag así, si nadie la cambió a mano. ``de_serie``: cómo estaba al estrenar esto."""
    ultimo = registros.leer(registros.CAMBIO, flag)
    dejada = bool(ultimo.datos["encendida"]) if ultimo else de_serie
    ahora = sql.vigente(flag)
    if ahora is not dejada:
        log.info("cambio_solo_lo_lleva_una_persona", flag=flag, encendida=ahora)
        return
    if ahora is encendida:
        return
    sql.poner(flag, encendida=encendida, motivo=motivo)
    log_event(
        event_type=FEATURE_FLAG_SET,
        actor="system",
        resource=f"feature_flag:{flag}",
        detail=f"enabled={encendida} {motivo}",
    )
    log.info("cambio_solo", flag=flag, encendida=encendida, motivo=motivo)
    if not encendida:
        notify(
            AlertLevel.WARN,
            "Función apagada sola",
            f"«{flag}» se apagó: {motivo}. Se vuelve a encender sola cuando la medición "
            "lo permita. Para llevarla a mano, Administración → Feature flags: activa al "
            "100 % la enciende ya y no se vuelve a apagar sola; activa al 0 % la deja "
            "apagada hasta que la cambies.",
        )


def run() -> None:
    """La pasada diaria. Lanza al final si algo no se pudo medir, para que se vea."""
    sin_medir = []
    for evento, medir in _MEDICIONES:
        try:
            record_event(evento, value=float(medir()))
        except Exception:
            log.warning("cambio_solo_medicion_fallida", evento=evento, exc_info=True)
            sin_medir.append(evento)
    flush_events()

    hoy = datetime.now(UTC).date()
    for cambio in CAMBIOS:
        serie = sql.serie_diaria(cambio.evento)
        reciente = bool(serie) and (hoy - serie[0][0]).days <= _HUECO_MAX_DIAS
        if not reciente and cambio.evento not in sin_medir:
            sin_medir.append(cambio.evento)
        encendida = decidir(serie, hoy)
        if encendida is None:
            continue
        if encendida:
            faltan = sql.indices_sin_servir(cambio.indices)
            if not sql.sesion_en_utc():
                faltan.append("sesión en UTC")
            if faltan:
                log.warning("cambio_solo_espera", flag=cambio.flag, faltan=faltan)
                continue
            motivo = f"{DIAS_LIMPIOS} días seguidos sin diferencias"
        else:
            motivo = f"{serie[0][1]:.0f} filas no coinciden (medido el {serie[0][0]})"
        _poner(cambio.flag, encendida, motivo, de_serie=False)

    if sin_medir:
        raise RuntimeError(f"Sin medir: {', '.join(sin_medir)}")


def aplicar_semantica(resultado: Path) -> None:
    """Apaga la búsqueda por significado si completa peor que el texto solo, y al revés."""
    medida = json.loads(resultado.read_text(encoding="utf-8"))
    texto, significado = medida["texto"], medida["significado"]
    no_empeora = all(significado[m] >= texto[m] for m in ("mrr", "recall"))
    _poner(
        FLAG_BUSQUEDA_SEMANTICA,
        no_empeora,
        f"con significado, MRR {significado['mrr']:.3f} y recall {significado['recall']:.3f}; "
        f"solo con texto, {texto['mrr']:.3f} y {texto['recall']:.3f}",
        de_serie=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--semantica", type=Path, required=True, metavar="RESULTADO.json")
    args = parser.parse_args(argv)
    configure_logging()
    aplicar_semantica(args.semantica)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
