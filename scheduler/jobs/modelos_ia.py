"""Prueba los modelos de NVIDIA y releva a los que caen, sin que nadie mire (ADR-044).

Una vez al día (``.github/workflows/modelos-ia.yml``):

1. Pregunta al titular de cada tarea si sigue ahí. Si lo han retirado, entra el
   mejor de los que ya estaban medidos, sin esperar a nada más. Si no contesta, se
   le repite hoy el examen.
2. Prueba los modelos del catálogo que tocan: los nuevos, los que llevan
   :data:`_VALIDEZ` sin medirse y, si una tarea no tiene ninguno apto, todos.
3. Vuelve a elegir con lo medido.
4. Si hay una pregunta nueva para las fichas, la examina con los mismos casos: solo
   entra si no acierta menos que la vigente (ADR-046).

Si una tarea acaba con otro modelo, manda un correo a ``ALERT_EMAIL_TO``.

Sale con error, y deja una issue, solo si la clave no vale, si faltan casos de
prueba o si una tarea sigue sin ningún modelo apto y hoy no se estrenó ninguno. Lo
demás sigue al día siguiente::

    python -m scheduler.jobs.modelos_ia [--max-minutos 70]
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Final, TypedDict

import requests

from config import settings
from db import registros_mantenimiento as registros
from db.repositories import modelos_llm as repo
from db.repositories.modelos_llm import Evaluacion, Tarea
from llm.budget import IAApagada, LLMBudgetExceeded, get_budget_guard
from llm.catalogo import candidatos, es_candidato
from llm.client import AVAILABLE_MODELS, provider_for, provider_key_available
from llm.disponibilidad import sondear
from llm.providers import LLMAuthError
from observability.alerts import AlertLevel, notify
from observability.logging import configure_logging, get_logger
from observability.ops_events import flush_events, record_event
from scheduler.jobs.llm_models_canary import leer_catalogo
from services import modelos_llm
from services.bateria_modelos import (
    Caso,
    ModeloMudoError,
    casos_de,
    evaluar,
    examinar_pregunta,
)
from services.rag import fact_sheet

log = get_logger(__name__)

EVENTO: Final = "modelos_ia"

_VALIDEZ: Final = timedelta(days=7)
#: Con una tarea sin nadie apto se repite cada día: pudo ser una mala noche de NVIDIA.
_VALIDEZ_SIN_APTOS: Final = timedelta(hours=20)
#: Con esta parte del presupuesto diario gastada se deja de probar: el resto es del
#: asistente y de las fichas del día.
_PARTE_DEL_PRESUPUESTO: Final = 0.5
#: Entre el silencio de un modelo que valía y volver a preguntarle: la cuota de NVIDIA
#: es por minuto.
_PAUSA_SEGUNDOS: Final = 300

#: Cada tarea y el ajuste con el modelo que usaba antes de tener titular.
_TAREAS: Final[tuple[tuple[Tarea, str], ...]] = (
    ("etiquetado", "LLM_TECH_LABELING_MODEL"),
    ("fichas", "PLIEGO_FACTS_MODEL"),
)

#: Cómo se llama cada tarea en el correo.
_NOMBRES: Final[dict[Tarea, str]] = {
    "etiquetado": "etiquetado de tecnología",
    "fichas": "fichas de los pliegos",
}


class Resumen(TypedDict):
    #: ``modelo · tarea`` de lo probado hoy, con lo que salió.
    probados: dict[str, str]
    #: Tarea y modelo de cada titular nuevo.
    relevos: dict[str, str]
    #: Tareas cuyo titular acierta claramente menos que el que tuvieron.
    degradadas: list[str]
    #: Tareas sin titular apto.
    sin_titular: list[str]
    #: Qué quedó sin hacer, y por qué.
    corte: str | None
    #: Si hace falta que alguien lo mire.
    avisar: bool


class _Corte(Exception):
    """No tiene sentido seguir hoy. ``avisar``: tampoco mañana, si nadie hace algo."""

    def __init__(self, motivo: str, *, avisar: bool = False) -> None:
        super().__init__(motivo)
        self.avisar = avisar


def _descartado(modelo: str, tarea: Tarea, motivo: str) -> Evaluacion:
    return Evaluacion(modelo, tarea, "descartado", None, 0, None, motivo[:300])


def _nvidia_contesta(modelo: str) -> bool:
    """¿Contesta algún otro modelo conocido? Entonces el problema es de ``modelo``."""
    conocidos = [m for m in AVAILABLE_MODELS if provider_for(m) == "nvidia"]
    conocidos += [f.modelo for f in repo.listar() if f.estado != "descartado"]
    # Con el primero basta, y «ya no existe» también es contestar. Solo dos: con NVIDIA
    # colgada cada uno son minutos.
    otros = [m for m in dict.fromkeys(conocidos) if m != modelo][:2]
    return any(sondear(m) in ("ok", "unserved") for m in otros)


def _tocan(tarea: Tarea, configurado: str, catalogo: set[str], callados: set[str]) -> list[str]:
    """A quién probar hoy: primero el que se usa si no tiene nota, luego lo más viejo."""
    filas = repo.listar()
    propias = {f.modelo: f for f in filas if f.tarea == tarea}
    aptos = {m for m, f in propias.items() if f.estado == "apto"}
    # Uno apto que desaparece del catálogo se prueba también: así consta que cayó.
    modelos = {*candidatos(catalogo), *filter(es_candidato, aptos)}
    if tarea == "fichas":
        legibles = {f.modelo for f in filas if f.tarea == "etiquetado" and f.estado != "descartado"}
        modelos &= legibles | aptos
    limite = datetime.now(UTC) - (_VALIDEZ if aptos - callados else _VALIDEZ_SIN_APTOS)
    # Lo puntuado de otra manera se repite, aunque sea de ayer.
    limite = max(limite, modelos_llm.PUNTUA_DESDE[tarea])
    nunca = datetime.min.replace(tzinfo=UTC)
    vistos = {m: propias[m].evaluado_at if m in propias else nunca for m in modelos}
    return sorted(
        (m for m, visto in vistos.items() if visto <= limite or m in callados),
        key=lambda m: (vistos[m], m != configurado, m),
    )


class _Pasada:
    def __init__(self, max_segundos: float) -> None:
        self.probados: dict[str, str] = {}
        self.relevos: dict[str, str] = {}
        #: Lo que no se pudo probar y no es culpa de ningún modelo.
        self.pendiente: str | None = None
        #: Exámenes a modelos que nunca se habían probado en su tarea.
        self.estrenos = 0
        self._fin = time.monotonic() + max_segundos
        self._callados: set[str] = set()

    def _seguir(self) -> bool:
        tope = settings.LLM_BUDGET_USD_DAILY * _PARTE_DEL_PRESUPUESTO
        gastado = tope > 0 and get_budget_guard().spent("daily") >= tope
        return time.monotonic() < self._fin and not gastado

    def relevar(self) -> None:
        for tarea, _ in _TAREAS:

            def _sirve(modelo: str, tarea: Tarea = tarea) -> bool:
                """Solo un «ya no existe» quita a un modelo: una caída pasajera, no."""
                sondeo = sondear(modelo)
                if sondeo == "unserved":
                    repo.guardar(_descartado(modelo, tarea, "NVIDIA ya no lo sirve"))
                if sondeo in ("inconclusive", "auth"):
                    self._callados.add(modelo)
                return sondeo != "unserved"

            if nuevo := modelos_llm.relevar(tarea, sirve=_sirve):
                self.relevos[tarea] = nuevo

    def probar(self) -> None:
        try:
            catalogo = leer_catalogo()
        except (requests.RequestException, ValueError) as exc:
            log.warning("modelos_ia_sin_catalogo", error=str(exc)[:200])
            self.pendiente = "NVIDIA no dio su catálogo: solo se probaron los conocidos"
            catalogo = set(AVAILABLE_MODELS)
        for tarea, ajuste in _TAREAS:
            modelos = _tocan(tarea, getattr(settings, ajuste), catalogo, self._callados)
            casos = casos_de(tarea) if modelos else []
            if modelos and not casos:
                raise _Corte(f"no hay casos de prueba para «{tarea}»", avisar=True)
            filas = {f.modelo: f.estado for f in repo.listar() if f.tarea == tarea}
            repetir: list[str] = []
            for modelo in modelos:
                evaluacion = self._examinar(modelo, tarea, casos)
                if evaluacion.medida is None and filas.get(modelo) == "apto":
                    repetir.append(modelo)
                    continue
                self._anotar(evaluacion)
                self.estrenos += modelo not in filas
            if repetir:
                # A uno que valía no lo quita un mal minuto: se le pregunta otra vez.
                time.sleep(_PAUSA_SEGUNDOS)
            for modelo in repetir:
                self._anotar(self._examinar(modelo, tarea, casos))

    def examinar_pregunta(self) -> None:
        """La pregunta nueva de las fichas, una vez: entra sola si no acierta menos."""
        candidata = fact_sheet.PREGUNTA_CANDIDATA
        if candidata is None or registros.leer(registros.PREGUNTA_FICHAS, candidata.version):
            return
        titular = next((f for f in repo.listar() if f.tarea == "fichas" and f.titular_desde), None)
        if titular is None or titular.estado != "apto":
            return
        try:
            if examinar_pregunta(candidata, titular.modelo, seguir=self._seguir) is None:
                raise _Corte("la pregunta nueva de las fichas se examina otro día")
        except ModeloMudoError as exc:
            raise _Corte("NVIDIA no contesta") from exc

    def _examinar(self, modelo: str, tarea: Tarea, casos: list[Caso]) -> Evaluacion:
        try:
            evaluacion = evaluar(modelo, tarea, casos, seguir=self._seguir)
        except (ModeloMudoError, LLMAuthError) as exc:
            if _nvidia_contesta(modelo):
                return _descartado(modelo, tarea, str(exc))
            if isinstance(exc, LLMAuthError):
                raise _Corte("NVIDIA rechaza la clave", avisar=True) from exc
            raise _Corte("NVIDIA no contesta") from exc
        if evaluacion is None:
            raise _Corte("sin tiempo o con medio presupuesto del día gastado")
        return evaluacion

    def _anotar(self, e: Evaluacion) -> None:
        repo.guardar(e)
        medida = "—" if e.medida is None else f"{e.medida:.2f}"
        self.probados[f"{e.modelo} · {e.tarea}"] = f"{e.estado} ({medida})"
        log.info(
            "modelo_evaluado",
            modelo=e.modelo,
            tarea=e.tarea,
            estado=e.estado,
            medida=e.medida,
            latencia_s=e.latencia_s,
            motivo=e.motivo,
        )


def run(*, max_segundos: float = 4200.0) -> Resumen:
    """Una pasada. Nunca lanza por lo que responda NVIDIA: queda en ``corte``."""
    pasada = _Pasada(max_segundos)
    corte: str | None = None
    avisar = apagada = False
    if not provider_key_available("nvidia"):
        corte, avisar = "falta NVIDIA_API_KEY", True
    else:
        # El segundo relevo va siempre: lo medido hasta el corte ya cuenta.
        for paso in (pasada.relevar, pasada.probar, pasada.relevar, pasada.examinar_pregunta):
            try:
                paso()
            except _Corte as exc:
                corte, avisar = corte or str(exc), avisar or exc.avisar
            except LLMBudgetExceeded as exc:
                corte, apagada = corte or exc.motivo, isinstance(exc, IAApagada)

    titulares = {f.tarea: f for f in repo.listar() if f.titular_desde and f.estado == "apto"}
    sin_titular: list[str] = [tarea for tarea, _ in _TAREAS if tarea not in titulares]
    # Un corte sigue mañana mientras queden modelos por estrenar; si no, está atascada.
    # Con la IA apagada a propósito no hay nada que mirar.
    atascada = bool(sin_titular) and not apagada and (corte is None or not pasada.estrenos)
    resumen: Resumen = {
        "probados": pasada.probados,
        "relevos": pasada.relevos,
        "degradadas": sorted(t for t, f in titulares.items() if modelos_llm.degradado(f)),
        "sin_titular": sin_titular,
        "corte": corte or pasada.pendiente,
        "avisar": avisar or atascada,
    }
    record_event(
        EVENTO, value=float(len(sin_titular)), detail=json.dumps(resumen, ensure_ascii=False)
    )
    flush_events()
    log.info("modelos_ia_pasada", **resumen)
    return resumen


def _en_uso() -> dict[Tarea, str | None]:
    """El modelo aprobado que hace cada tarea; ``None`` si no hay ninguno."""
    filas = repo.listar()
    mejores = {t: modelos_llm.aprobados(f for f in filas if f.tarea == t) for t, _ in _TAREAS}
    return {t: aptos[0].modelo if aptos else None for t, aptos in mejores.items()}


def _guardar_avisado(modelos: dict[Tarea, str | None]) -> None:
    datos: dict[str, object] = {tarea: modelo for tarea, modelo in modelos.items()}
    registros.registrar(registros.MODELOS_AVISADOS, registros.ULTIMA, ok=True, datos=datos)


def _avisar_de_cambios() -> None:
    """Un correo al operador si una tarea ya no la hace el modelo del último aviso.

    Se compara con lo avisado y no con cómo empezó la pasada: lo que hoy no llegue a
    salir, porque falla el correo o la pasada se rompe, sale en la siguiente.
    """
    ahora = _en_uso()
    avisado = registros.leer(registros.MODELOS_AVISADOS, registros.ULTIMA)
    if avisado is None:
        # La primera vez no hay con qué comparar: se cuenta desde lo que hay.
        _guardar_avisado(ahora)
        return
    cambian = [t for t in ahora if ahora[t] != avisado.datos.get(t)]
    if not cambian:
        return
    filas = {(f.tarea, f.modelo): f for f in repo.listar()}

    def _linea(tarea: Tarea) -> str:
        antes, nuevo = (
            f"{modelo} ({f.motivo or f'{f.estado}, nota del {f.medida or 0:.0%}'})"
            if (f := filas.get((tarea, modelo or "")))
            else modelo
            for modelo in (avisado.datos.get(tarea), ahora[tarea])
        )
        return (
            f"{_NOMBRES[tarea].capitalize()}: antes, {antes or 'ninguno aprobado'}; ahora, "
            f"{nuevo or 'ninguno aprueba y sigue el configurado o el siguiente que conteste'}."
        )

    resultado = notify(
        AlertLevel.WARN,  # Por debajo, el umbral de las alertas no lo deja salir.
        f"Cambia el modelo de IA: {' y '.join(_NOMBRES[t] for t in cambian)}",
        "\n".join(map(_linea, cambian)),
    )
    if resultado == "enviada":
        _guardar_avisado(ahora)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--max-minutos", type=float, default=70.0)
    args = parser.parse_args(argv)
    configure_logging()
    # Fija desde dónde contar la primera vez; después, avisa de lo que ayer no salió.
    _avisar_de_cambios()
    avisar = run(max_segundos=args.max_minutos * 60)["avisar"]
    _avisar_de_cambios()
    return int(avisar)


if __name__ == "__main__":
    raise SystemExit(main())
