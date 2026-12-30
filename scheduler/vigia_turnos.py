"""Vigía de turnos: la API, siempre encendida, relanza lo que GitHub descarta.

``rescate-turnos.yml`` es otro ``schedule``: del 2026-12-14 al 12-26 GitHub le
corrió 3 o 4 de sus 24 horas diarias, y ``scrape-daily`` siguió en unas 4 de sus
6 pasadas. Este hilo hace el mismo trabajo (:func:`scheduler.rescate_turnos.rescatar`,
con la misma lista :data:`~scheduler.rescate_turnos.TURNOS`) desde un proceso que
no depende del cron de GitHub.

No es otro plano de orquestación (ADR-012): no ejecuta ningún job ni abre la
ingesta, solo encola en Actions el turno que falta. Quien corre es siempre Actions,
y un workflow deshabilitado allí no se relanza.

- Lo arranca el lifespan de ``api/app.py`` si hay con qué entrar en GitHub: la App
  (``VIGIA_TURNOS_APP_ID`` y ``VIGIA_TURNOS_APP_PRIVATE_KEY``) o, sin ella, el token
  personal. Sin nada deja una línea de log y manda el rescate horario.
- Con la App cada ronda pide su token, que vale una hora. Si falla no se cae al
  personal en silencio: la ronda cuenta como fallida y el healthcheck lo dice.
- Dos procesos a la vez (un despliegue) no encolan dos veces: cada ronda toma el
  lock ``vigia_turnos`` y no lo suelta, así que vale por la ronda entera.
- Cada ronda deja su marca en ``registros_mantenimiento``, las fallidas aparte. El
  healthcheck avisa si la última buena se queda vieja (credencial retirada o
  caducada, GitHub inaccesible, la API parada) o si fallan todas desde el principio
  (credencial mal puesta).
"""

from __future__ import annotations

import os
import socket
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial

from db import registros_mantenimiento
from db.job_locks import acquire
from observability.logging import get_logger
from observability.ops_events import flush_events
from scheduler.rescate_turnos import rescatar, umbrales_del_vigia
from shared.github_actions import token_de_instalacion

log = get_logger(__name__)

LOCK = "vigia_turnos"

#: Rama cuyo YAML se lanza: la de producción, la misma que exige el rescate.
_REF = "master"

#: Edad de la marca a partir de la cual el healthcheck lo da por parado: varias
#: rondas seguidas sin poder leer GitHub, no un corte suelto.
PARADO_TRAS = timedelta(hours=2)

#: Lo que espera el apagado a una ronda en curso (una petición tiene 15 s).
_ESPERA_AL_PARAR_S = 5.0


class VigiaTurnos:
    """El bucle. :meth:`detener` lo despierta y espera a que acabe lo que hace."""

    def __init__(self, *, repo: str, pedir_token: Callable[[], str], minutos: int) -> None:
        self._repo = repo
        self._pedir_token = pedir_token
        self._segundos = minutos * 60
        self._holder = f"{socket.gethostname()}:{os.getpid()}"
        self._parar = threading.Event()
        self._hilo = threading.Thread(target=self._bucle, name="vigia-turnos", daemon=True)

    def arrancar(self) -> None:
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        self._hilo.join(timeout=_ESPERA_AL_PARAR_S)

    def ronda(self, ahora: datetime | None = None) -> bool:
        """Una ronda. ``False`` si la hace otro proceso o si GitHub no contestó."""
        # Algo menos que el intervalo, para que la propia ronda siguiente lo tome.
        if not acquire(LOCK, ttl_seconds=int(self._segundos * 0.8), holder=self._holder):
            return False
        momento = ahora or datetime.now(UTC)
        ok = rescatar(
            umbrales_del_vigia(momento),
            repo=self._repo,
            ref=_REF,
            token=self._pedir_token(),
            ahora=lambda: momento,
        )
        if not ok:
            log.warning("vigia_turnos_ronda_con_fallos")
        registros_mantenimiento.registrar(
            registros_mantenimiento.VIGIA,
            registros_mantenimiento.ULTIMA if ok else registros_mantenimiento.ULTIMO_FALLO,
            ok=ok,
        )
        # La API vive semanas: sin esto, `turno_relanzado` esperaría en memoria.
        flush_events()
        return ok

    def _bucle(self) -> None:
        # Se espera antes de la primera ronda: el arranque es de quien entra.
        while not self._parar.wait(self._segundos):
            try:
                self.ronda()
            except Exception as exc:
                # La BD caída: sin el lock no se sabe si otro ya encoló, y el
                # rescate horario sigue ahí. La marca vieja lo hará visible.
                log.warning("vigia_turnos_ronda_fallida", error=str(exc)[:200])


def arrancar_en_hilo() -> VigiaTurnos | None:
    """Arranca el vigía, o devuelve ``None`` diciendo por qué no."""
    from config import settings

    # Solo producción: un `.env` local con el token lanzaría workflows reales.
    if settings.ENV != "prod":
        return None
    if settings.VIGIA_TURNOS_MINUTOS <= 0:
        log.info("vigia_turnos_apagado")
        try:
            # Apagado a propósito no es parado: sin marca, el healthcheck no avisa.
            registros_mantenimiento.olvidar(registros_mantenimiento.VIGIA)
        except Exception as exc:
            log.warning("vigia_turnos_marca_sin_borrar", error=str(exc)[:200])
        return None
    repo = settings.VIGIA_TURNOS_REPO
    app_id = settings.VIGIA_TURNOS_APP_ID.strip()
    clave = settings.VIGIA_TURNOS_APP_PRIVATE_KEY.get_secret_value().strip()
    # Pegado con un salto de línea, `http.client` lo imprimiría entero en su error.
    token = settings.VIGIA_TURNOS_GITHUB_TOKEN.get_secret_value().strip()
    pedir_token: Callable[[], str]
    if app_id and clave:
        credencial = "app"
        pedir_token = partial(token_de_instalacion, repo, app_id=app_id, clave_pem=clave)
    elif token:
        credencial = "token"
        pedir_token = lambda: token  # noqa: E731 -- el mismo hueco que la App
    else:
        log.warning(
            "vigia_turnos_sin_token",
            falta="VIGIA_TURNOS_APP_ID y VIGIA_TURNOS_APP_PRIVATE_KEY",
            respaldo="rescate-turnos.yml",
        )
        return None
    vigia = VigiaTurnos(repo=repo, pedir_token=pedir_token, minutos=settings.VIGIA_TURNOS_MINUTOS)
    vigia.arrancar()
    log.info(
        "vigia_turnos_arrancado", cada_minutos=settings.VIGIA_TURNOS_MINUTOS, credencial=credencial
    )
    return vigia
