"""Aplica una reparación masiva de datos de noche, sin que nadie la apruebe antes.

Envuelve una operación por lotes de ids en un ``trozo`` de ``scheduler.reprocesos``.
En lugar del OK previo (ADR-043):

1. La primera noche **ensaya** con el 1 %. Si falla más de una de cada diez, deshace
   el ensayo desde el diario (``db.diario_reparaciones``) y lo repite la noche
   siguiente; al segundo queda **descartada**, avisa y no vuelve a tocar nada.
2. Cada lote se **comprueba** antes de confirmarlo. Si no pasa, no queda nada escrito
   y se repite id a id: solo se **aparta** el culpable, que tiene otra oportunidad
   cuando acaben los demás.
3. Hay un **tope** por noche, así que un defecto que se vea al día siguiente alcanza
   a unos miles de filas y no a todas.

El estado vive en ``registros_mantenimiento`` (tipo ``reparacion``) y lo enseña el
informe mensual.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

import psycopg

from db.diario_reparaciones import Cambio, Deshecho, activar, anotados, cambios, deshacer
from db.empresas import en_transaccion
from db.registros_mantenimiento import REPARACION, leer, registrar
from observability.alerts import AlertLevel, notify
from observability.logging import get_logger
from scheduler.reprocesos import Avance

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

log = get_logger(__name__)

_FRACCION_ENSAYO: Final = 0.01
_MAX_FALLOS_ENSAYO: Final = 0.10
_MAX_ENSAYOS: Final = 2
_MAX_INTENTOS: Final = 2
#: ``correr`` guarda el cursor vacío como «desde el principio»; aquí solo dice si empezó.
_EN_CURSO: Final = "en curso"


class ComprobacionFallida(RuntimeError):
    """Un lote no pasó su comprobación: se deshace entero."""


class DiarioCaducado(RuntimeError):
    """El diario ya purgó parte de lo que la reparación cambió: deshacer lo dejaría a medias."""


@dataclass
class Estado:
    contadas: int
    hechas: int = 0
    ensayada: bool = False
    ensayos_fallidos: int = 0
    descartada: bool = False
    #: AAAA-MM-DD en UTC de ``procesadas_hoy``.
    dia: str = ""
    procesadas_hoy: int = 0
    #: El día en que ya no toca más.
    pausada: str = ""
    #: Ya solo quedan las apartadas, en su segundo intento.
    reintento: bool = False
    #: id → intentos fallidos.
    apartadas: dict[str, int] = field(default_factory=dict)
    #: Sube con cada ensayo deshecho y con cada ``rehacer``: cada una tiene su corrida
    #: en el diario, y deshacer un ensayo no se lleva lo que hizo bien la anterior.
    pasada: int = 1
    #: Cambios en el diario, de todas sus pasadas, desde el último :meth:`Protegida.deshacer`.
    anotados: int = 0

    @property
    def sin_arreglar(self) -> int:
        """Las que ya no se van a volver a intentar."""
        if self.descartada:
            return self.contadas
        return sum(n >= _MAX_INTENTOS for n in self.apartadas.values())


@dataclass(frozen=True)
class Protegida[C: (int, str)]:
    nombre: str
    version: int
    #: Los ids que quedan por reparar; uno reparado ya no sale.
    pendientes: Callable[[], list[C]]
    #: Repara esos ids en la transacción que recibe y dice cuánto tocó.
    aplicar: Callable[[_PgConnAdapter, list[C]], dict[str, int]]
    #: Por qué no se puede confirmar el lote; vacío si está bien.
    comprobar: Callable[[_PgConnAdapter, list[C], list[Cambio]], list[str]]
    lote: int = 100
    tope_noche: int = 3000

    @property
    def clave(self) -> str:
        return f"{self.nombre}:v{self.version}"

    def estado(self) -> Estado | None:
        """Cómo va; ``None`` si no ha empezado."""
        return _leer(self.clave)

    def _corrida(self, pasada: int) -> str:
        return self.clave if pasada == 1 else f"{self.clave}:{pasada}"

    def trozo(self, cursor: str) -> Avance:
        """Un lote, o el paso de una fase a otra."""
        estado = self.estado()
        if not cursor or estado is None:
            nuevo = Estado(
                contadas=len(self.pendientes()),
                pasada=estado.pasada + 1 if estado else 1,
                anotados=estado.anotados if estado else 0,
            )
            _guardar(self.clave, nuevo)
            return Avance(_EN_CURSO, terminado=nuevo.contadas == 0)
        if estado.descartada:
            return Avance(cursor, terminado=True)
        hoy = _hoy()
        if estado.pausada == hoy:
            return Avance(cursor, terminado=False, pausa=True)
        if estado.dia != hoy:
            estado.dia, estado.procesadas_hoy = hoy, 0

        vivos = self.pendientes()
        nuevas = [i for i in vivos if str(i) not in estado.apartadas]
        a_medias = [i for i in vivos if 0 < estado.apartadas.get(str(i), 0) < _MAX_INTENTOS]
        if not estado.ensayada:
            probadas = estado.hechas + len(estado.apartadas)
            faltan = math.ceil(estado.contadas * _FRACCION_ENSAYO) - probadas
            if faltan <= 0 or not nuevas:
                return self._cerrar_ensayo(estado)
            # Repartidas por toda la lista: las más antiguas no representan al resto.
            ids = nuevas[:: max(1, len(nuevas) // faltan)][: min(faltan, self.lote)]
        else:
            faltan = self.tope_noche - estado.procesadas_hoy
            cola = nuevas or (a_medias if estado.reintento else [])
            if not cola and (estado.reintento or not a_medias):
                return Avance(cursor, terminado=True)
            if not cola or faltan <= 0:
                estado.reintento = estado.reintento or not cola
                return self._pausar(estado)
            ids = cola[: min(faltan, self.lote)]
        contadores = self._procesar(ids, estado)
        _guardar(self.clave, estado)
        return Avance(cursor, terminado=False, contadores=contadores)

    def _procesar(self, ids: list[C], estado: Estado) -> dict[str, int]:
        """Aplica el lote; si falla, id a id, y aparta a los que fallen solos."""
        corrida = self._corrida(estado.pasada)
        contadores: dict[str, int] = {}
        tandas = [ids]
        while tandas:
            tanda = tandas.pop(0)
            try:
                parcial, escritos = self._confirmar(tanda, corrida)
            except Exception as exc:
                if _es_un_corte(exc):
                    raise
                # Sin el texto de un error de Postgres: puede llevar el NIF de la fila.
                motivo = str(exc) if isinstance(exc, ComprobacionFallida) else ""
                log.warning(
                    "reparacion_lote_fallido",
                    reparacion=self.clave,
                    ids=len(tanda),
                    primero=tanda[0],
                    error=type(exc).__name__,
                    motivo=motivo,
                )
                if len(tanda) > 1:
                    tandas = [[i] for i in tanda]
                    continue
                clave = str(tanda[0])
                estado.apartadas[clave] = estado.apartadas.get(clave, 0) + 1
            else:
                estado.hechas += len(tanda)
                estado.anotados += escritos
                for i in tanda:
                    estado.apartadas.pop(str(i), None)
                for clave, n in parcial.items():
                    contadores[clave] = contadores.get(clave, 0) + n
            estado.procesadas_hoy += len(tanda)
        return contadores

    def _confirmar(self, ids: list[C], corrida: str) -> tuple[dict[str, int], int]:
        def lote(conn: _PgConnAdapter) -> tuple[dict[str, int], int]:
            activar(conn, corrida)
            contadores = self.aplicar(conn, ids)
            hechos = cambios(conn)
            motivos = self.comprobar(conn, ids, hechos)
            if motivos:
                raise ComprobacionFallida("; ".join(motivos[:5]))
            return contadores, len(hechos)

        return en_transaccion(lote)

    def _cerrar_ensayo(self, estado: Estado) -> Avance:
        probadas = estado.hechas + len(estado.apartadas)
        if len(estado.apartadas) <= probadas * _MAX_FALLOS_ENSAYO:
            estado.ensayada = True
            return self._pausar(estado)
        deshecho = deshacer(self._corrida(estado.pasada))
        log.warning(
            "reparacion_ensayo_deshecho",
            reparacion=self.clave,
            probadas=probadas,
            fallidas=len(estado.apartadas),
            conservadas=deshecho.conservadas,
        )
        fallidos = estado.ensayos_fallidos + 1
        siguiente = Estado(
            contadas=estado.contadas,
            ensayos_fallidos=fallidos,
            descartada=fallidos >= _MAX_ENSAYOS,
            pasada=estado.pasada + 1,
            # Lo del ensayo ya está deshecho, y lo deshecho caduca siempre.
            anotados=max(0, estado.anotados - anotados(self._corrida(estado.pasada))),
        )
        if not siguiente.descartada:
            return self._pausar(siguiente)
        # La que acaba de fallar era la última: no hay otra corrida que numerar.
        siguiente.pasada = estado.pasada
        _guardar(self.clave, siguiente)
        notify(
            AlertLevel.WARN,
            "Reparación de datos descartada",
            f"«{self.clave}» falló dos ensayos ({len(estado.apartadas)} de {probadas} en el "
            "último). Lo que escribieron está deshecho y no se vuelve a intentar hasta que "
            "suba su versión: necesita código (docs/runbooks/reprocesos.md).",
            reparacion=self.clave,
        )
        return Avance(_EN_CURSO, terminado=True)

    def _pausar(self, estado: Estado) -> Avance:
        estado.pausada = _hoy()
        _guardar(self.clave, estado)
        return Avance(_EN_CURSO, terminado=False, pausa=True)

    def deshacer(self) -> Deshecho:
        """Deshace todas sus versiones y pasadas, y descarta la que esté en curso.

        O todo o nada: si el diario ya purgó algo, lanza :class:`DiarioCaducado` sin
        tocar nada.
        """
        claves = [f"{self.nombre}:v{n}" for n in range(1, self.version + 1)]
        estados = {clave: e for clave in claves if (e := _leer(clave))}
        quedan = anotados(self.nombre)
        escritos = sum(e.anotados for e in estados.values())
        # Las que corrieron antes de que el estado contara lo anotado solo dicen si hicieron algo.
        if quedan < escritos or (not quedan and any(e.hechas for e in estados.values())):
            raise DiarioCaducado(
                f"«{self.nombre}» escribió {escritos or 'más'} cambios y el diario guarda "
                f"{quedan}: lo que falta ya caducó"
            )
        # Antes de deshacer. Si se corta a mitad, la noche siguiente no sigue reparando, y
        # la purga, que se lleva lo ya deshecho, no impide repetirlo para acabar.
        for clave, e in estados.items():
            e.anotados = e.hechas = 0
            e.descartada = e.descartada or clave == self.clave
            _guardar(clave, e)
        return deshacer(self.nombre)


def _hoy() -> str:
    return datetime.now(UTC).date().isoformat()


def _es_un_corte(exc: Exception) -> bool:
    """La base o la red, no la fila. Una sentencia que no cabe en su tiempo sí es la fila."""
    return isinstance(exc, psycopg.OperationalError | psycopg.InterfaceError) and not isinstance(
        exc, psycopg.errors.QueryCanceled
    )


def _leer(clave: str) -> Estado | None:
    registro = leer(REPARACION, clave)
    return Estado(**registro.datos) if registro else None


def _guardar(clave: str, estado: Estado) -> None:
    registrar(REPARACION, clave, ok=not estado.descartada, datos=asdict(estado))
