"""El modelo «es TI» se examina, se entrena, se activa y se retira solo (ADR-045).

Cada noche (``.github/workflows/nivel1.yml``), en este orden::

    python -m scheduler.jobs.nivel1 examen [--max-minutos 60]
    python -m scheduler.jobs.nivel1 tecnologias [--max-minutos 15]
    python -m scheduler.jobs.nivel1 entrenar
    python -m scheduler.jobs.nivel1 revisar

``examen`` gasta la cuota de NVIDIA: los dos lectores leen pliegos de la reserva.
``tecnologias`` también: siguen con la muestra semanal de etiquetas, que es otra medida
y comparte aquí los lectores, su control y el presupuesto.
``entrenar`` solo entrena si toca, y registra sin activar. El workflow sube entonces
el artefacto a la Release, y ``revisar`` puntúa en sombra, mide a la versión servida,
activa o retira y deja ``ml_proba`` con lo que diga la que quede.

Que hoy no haya dos lectores aptos, o que el gate suspenda, no es un fallo: queda en
el registro y se sigue sirviendo lo mismo. Sale con error solo si hace falta que
alguien lo mire; también si lleva dos semanas sin poder entrenar por lo mismo.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from dataclasses import asdict
from typing import Final

from config import settings
from db.database import init_db
from db.model_registry import list_versions
from db.repositories import examen_nivel1 as repo
from llm.budget import get_budget_guard
from llm.client import provider_key_available
from observability.logging import configure_logging, get_logger
from observability.ops_events import flush_events, record_event
from services import muestra_tecnologias
from services.examen_nivel1 import Pasada, ampliar
from services.ml import nivel1_ciclo
from services.ml.senal_clasificador import MODEL_NAME

log = get_logger(__name__)

EVENTO: Final = "nivel1_examen"
EVENTO_ENTRENAR: Final = "nivel1_entrenar"
EVENTO_TECNOLOGIAS: Final = "muestra_tecnologias"
#: Dos semanas: más de lo que tarda el etiquetado diario en ponerse al día con el examen.
PASADAS_PARA_AVISAR: Final = 14
#: Con esta parte del presupuesto del día o del mes gastada se deja de leer: el resto es
#: del asistente y de las fichas.
_PARTE_DEL_PRESUPUESTO: Final = 0.5


def _presupuesto_gastado() -> bool:
    guarda = get_budget_guard()
    return any(
        tope > 0 and guarda.spent(ventana) >= tope * _PARTE_DEL_PRESUPUESTO
        for ventana, tope in (
            ("daily", settings.LLM_BUDGET_USD_DAILY),
            ("monthly", settings.LLM_BUDGET_USD_MONTHLY),
        )
    )


def examen(max_segundos: float = 3600.0) -> Pasada:
    """Lee los pliegos de esta noche."""
    fin = time.monotonic() + max_segundos

    def _seguir() -> bool:
        return time.monotonic() < fin and not _presupuesto_gastado()

    if provider_key_available("nvidia"):
        pasada = ampliar(seguir=_seguir)
    else:
        pasada = Pasada(corte="falta NVIDIA_API_KEY", avisar=True)
    record_event(
        EVENTO, value=float(pasada.leidos), detail=json.dumps(asdict(pasada), ensure_ascii=False)
    )
    flush_events()
    log.info("nivel1_examen", **asdict(pasada))
    return pasada


def tecnologias(max_segundos: float = 900.0) -> muestra_tecnologias.Pasada | None:
    """Sigue con la muestra semanal de etiquetas; ``None`` sin clave, que ya lo dijo el examen."""
    if not provider_key_available("nvidia"):
        return None
    fin = time.monotonic() + max_segundos
    pasada = muestra_tecnologias.ampliar(
        seguir=lambda: time.monotonic() < fin and not _presupuesto_gastado()
    )
    record_event(
        EVENTO_TECNOLOGIAS,
        value=float(pasada.casos),
        detail=json.dumps(asdict(pasada), ensure_ascii=False),
    )
    flush_events()
    log.info("muestra_tecnologias", **asdict(pasada))
    return pasada


def entrenar() -> tuple[nivel1_ciclo.Entrenamiento, bool]:
    """Entrena si toca. ``True`` si lleva ya muchas noches parado por la misma causa."""
    hecho = nivel1_ciclo.entrenar()
    antes = [json.loads(d) for d in repo.ultimos_detalles(EVENTO_ENTRENAR, PASADAS_PARA_AVISAR - 1)]
    # Un aviso reciente corta la racha: se repite cada tantas pasadas, no cada noche.
    avisar = (
        len(antes) == PASADAS_PARA_AVISAR - 1
        and not any(a["avisar"] for a in antes)
        and bool(set(hecho.bloqueos).intersection(*(a["bloqueos"] for a in antes)))
    )
    detalle = {
        "detalle": hecho.detalle,
        "version": hecho.version,
        "bloqueos": hecho.bloqueos,
        "avisar": avisar,
    }
    record_event(EVENTO_ENTRENAR, detail=json.dumps(detalle, ensure_ascii=False))
    flush_events()
    log.info("nivel1_entrenar", **detalle)
    return hecho, avisar


def revisar() -> dict[str, object]:
    """Sombra, medida, activación o retirada, y ``ml_proba`` al día.

    ``fallos`` es lo que alguien tiene que mirar: sin ello, una versión que no se puede
    servir dejaría el ciclo parado en verde.
    """
    from scheduler.jobs.ml_vigilancia import revisar_modelos

    sombra = nivel1_ciclo.puntuar_sombra()
    resultado: dict[str, object] = {
        "sombra": sombra,
        "medida": nivel1_ciclo.medir(),
        # Con ``ML_PRED_AUTO_ACTIVATE=false`` no cambia nada; lo demás se sigue midiendo.
        "revision": revisar_modelos((MODEL_NAME,)),
    }
    resultado["ml_proba"] = ml_proba = nivel1_ciclo.sincronizar_ml_proba()
    fallos = [f"sombra de la v{v}: {r}" for v, r in sombra.items() if r.startswith("error")]
    # Después de activar: la que acaba de entrar en servicio no espera a nada.
    if motivo := nivel1_ciclo.atasco(list_versions(MODEL_NAME, limit=200)):
        fallos.append(motivo)
    if averia := ml_proba.get("averia"):
        fallos.append(str(averia))
    revision = resultado["revision"]
    if isinstance(revision, dict) and revision.get("status") == "error":
        fallos.append("la revisión de versiones falló")
    resultado["fallos"] = fallos
    log.info("nivel1_revision", **resultado)
    return resultado


def _escribir(variable: str, texto: str) -> None:
    if destino := os.environ.get(variable):
        with open(destino, "a", encoding="utf-8") as fh:
            fh.write(texto + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="paso", required=True)
    sub.add_parser("examen").add_argument("--max-minutos", type=float, default=60.0)
    sub.add_parser("tecnologias").add_argument("--max-minutos", type=float, default=15.0)
    sub.add_parser("entrenar")
    sub.add_parser("revisar")
    args = parser.parse_args(argv)
    configure_logging()
    init_db()

    if args.paso == "examen":
        pasada = examen(args.max_minutos * 60)
        _escribir("GITHUB_STEP_SUMMARY", f"## Examen\n\n{pasada}")
        return int(pasada.avisar)
    if args.paso == "tecnologias":
        semana = tecnologias(args.max_minutos * 60)
        _escribir("GITHUB_STEP_SUMMARY", f"## Etiquetas de tecnología\n\n{semana}")
        return int(semana is not None and semana.avisar)
    if args.paso == "entrenar":
        hecho, avisar = entrenar()
        aviso = f"\n\nLleva {PASADAS_PARA_AVISAR} pasadas sin poder entrenar por lo mismo."
        _escribir(
            "GITHUB_STEP_SUMMARY", f"## Entrenamiento\n\n{hecho.detalle}{aviso if avisar else ''}"
        )
        _escribir("GITHUB_OUTPUT", f"artefactos={' '.join(map(str, hecho.artefactos))}")
        return int(avisar)
    resultado = revisar()
    _escribir("GITHUB_STEP_SUMMARY", f"## Revisión\n\n{resultado}")
    return int(bool(resultado["fallos"]))


if __name__ == "__main__":
    raise SystemExit(main())
