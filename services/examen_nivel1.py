"""El examen de «¿es TI?», que se construye solo leyendo pliegos (ADR-045).

Dos modelos de familias distintas leen por separado el pliego técnico de un
expediente reservado, sin ver su CPV, su anuncio, su órgano ni lo que dijo el
clasificador (``services/lectura_pliego.py``). Vale lo que dicen los dos; lo demás
queda fuera y se cuenta.

Antes de creerles se les pone un control: pliegos cuyo CPV no deja duda. Una pareja
que no llega a :data:`COTA_MINIMA` en las dos clases no cuenta, ni lo que haya leído, y
se prueba con la siguiente.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from itertools import chain, zip_longest
from typing import Final, get_args

from db.repositories import examen_nivel1 as repo
from db.repositories import modelos_llm as repo_modelos
from db.repositories.documentos import DocumentosRepository
from db.repositories.examen_nivel1 import Clase, Estrato, Lectura
from llm.budget import LLMBudgetExceeded
from llm.providers import LLMAuthError, LLMModelUnavailableError
from observability.logging import get_logger
from services import lectura_pliego, modelos_llm
from services.bateria_modelos import CASOS_POR_CLASE
from services.consenso_llm import COTA_MINIMA
from services.direccion import intervalo_wilson

log = get_logger(__name__)

#: Controles por clase. Se leen todos antes de juzgar: parar en cuanto salga bien
#: aprobaría a parejas que solo tuvieron suerte al principio.
CONTROLES_POR_CLASE: Final = 40
#: Cuántos expedientes se miran para reunirlos: algunos no tienen texto legible.
_CONTROLES_MIRADOS: Final = 120
#: Lecturas de examen por noche. La zona difícil lleva la mitad porque es donde se
#: juega la activación.
CUOTAS: Final[dict[Estrato, int]] = {"dificil": 30, "con_keyword": 18, "resto": 12}
#: Pliegos seguidos sin respuesta con los que se deja de preguntar.
_MUDOS_SEGUIDOS: Final = 3
_TECNICO: Final = frozenset({"technical"})


def consenso(a: bool | None, b: bool | None) -> bool | None:
    """Lo que dicen los dos lectores, o ``None`` si discrepan o alguno no decide."""
    return a if a is b else None


@dataclass(frozen=True)
class Control:
    """Cómo lee una pareja los pliegos de una clase cuya respuesta se sabe."""

    leidos: int
    con_consenso: int
    aciertos: int

    @property
    def cota(self) -> float:
        return intervalo_wilson(self.aciertos, self.con_consenso)[0]


def controles_por_pareja(filas: Iterable[Lectura]) -> dict[str, dict[Clase, Control]]:
    """El control de cada pareja y clase. Pura."""
    cuentas: dict[tuple[str, Clase], Counter[str]] = {}
    parejas: set[str] = set()
    for f in filas:
        clase = f["clase"]
        if clase is None:
            continue
        parejas.add(f["lectores"])
        cuenta = cuentas.setdefault((f["lectores"], clase), Counter())
        cuenta["leidos"] += 1
        dicho = consenso(f["lectura_a"], f["lectura_b"])
        if dicho is not None:
            cuenta["con_consenso"] += 1
            cuenta["aciertos"] += dicho is (clase == "ti")
    vacio: Counter[str] = Counter()
    return {
        pareja: {
            clase: Control(c["leidos"], c["con_consenso"], c["aciertos"])
            for clase in get_args(Clase)
            for c in [cuentas.get((pareja, clase), vacio)]
        }
        for pareja in parejas
    }


def aprueba(controles: Iterable[Control]) -> bool:
    """Si se les puede creer: bastantes lecturas y la cota del acuerdo en cada clase. Pura."""
    return all(
        c.leidos >= CONTROLES_POR_CLASE and c.con_consenso and c.cota >= COTA_MINIMA
        for c in controles
    )


def parejas_aptas(filas: Iterable[Lectura]) -> list[str]:
    """Las parejas cuyas lecturas cuentan: aprobaron el control en las dos clases. Pura."""
    return sorted(p for p, c in controles_por_pareja(filas).items() if aprueba(c.values()))


class Corte(Exception):
    """No tiene sentido seguir hoy. ``avisar``: tampoco mañana, si nadie hace algo."""

    def __init__(self, motivo: str, *, avisar: bool = False) -> None:
        super().__init__(motivo)
        self.avisar = avisar


@dataclass
class Pasada:
    """Qué se leyó hoy, y qué paró la lectura."""

    lectores: str | None = None
    controles: int = 0
    leidos: int = 0
    con_consenso: int = 0
    sin_respuesta: int = 0
    #: Si la pareja de hoy tiene aprobado el control.
    aptos: bool = False
    #: Las parejas que han suspendido el control esta noche.
    suspenden: list[str] = field(default_factory=list)
    corte: str | None = None
    avisar: bool = False


@dataclass
class Lector:
    pareja: tuple[str, str]
    seguir: Callable[[], bool]
    pasada: Pasada
    documentos: DocumentosRepository = field(default_factory=DocumentosRepository)
    _mudos: int = 0

    @property
    def clave(self) -> str:
        return "|".join(self.pareja)

    def comprobar(self) -> None:
        """Lanza :class:`Corte` si no toca preguntar nada más hoy."""
        if not self.seguir():
            raise Corte("sin tiempo o con su parte del presupuesto gastada")
        if self._mudos >= _MUDOS_SEGUIDOS:
            raise Corte("NVIDIA no contesta")

    def preguntar[T](
        self, licitacion_id: str, texto: str, lee: Callable[[str, str], T]
    ) -> tuple[T, T] | None:
        """``lee(texto, modelo)`` con cada lector, o ``None`` si alguno no contestó."""
        try:
            if texto:
                a, b = (lee(texto, m) for m in self.pareja)
                self._mudos = 0
                return a, b
        except LLMBudgetExceeded as exc:
            raise Corte(f"presupuesto {exc.window} agotado") from exc
        except LLMAuthError as exc:
            raise Corte("NVIDIA rechaza la clave", avisar=True) from exc
        except LLMModelUnavailableError as exc:
            # Mañana lo habrá relevado `modelos-ia.yml`.
            raise Corte(f"un lector ya no está: {str(exc)[:200]}") from exc
        except Exception as exc:
            log.info("examen_sin_respuesta", id=licitacion_id, error=f"{type(exc).__name__}: {exc}")
        # Un pliego sin texto no dice nada de NVIDIA.
        self._mudos += bool(texto)
        return None

    def leer(self, licitacion_id: str, clase: Clase | None = None) -> bool:
        """Lee un pliego con los dos y lo guarda. ``False`` si alguno no contestó."""
        self.comprobar()
        texto = lectura_pliego.texto_del_pliego(
            self.documentos.list_pages_by_licitacion(licitacion_id, tipos=_TECNICO)
        )
        lecturas = self.preguntar(
            licitacion_id, texto, lambda t, m: lectura_pliego.leer(t, model=m)
        )
        repo.guardar_lectura(licitacion_id, self.clave, clase=clase, lecturas=lecturas)
        if lecturas is not None:
            if clase is None:
                self.pasada.leidos += 1
                self.pasada.con_consenso += consenso(*lecturas) is not None
            else:
                self.pasada.controles += 1
            return True
        self.pasada.sin_respuesta += 1
        self.comprobar()
        return False

    def control(self, hechos: dict[Clase, Control]) -> None:
        """Completa los controles que falten, con las dos clases a la vez."""
        colas = [self._controles(clase, hechos.get(clase)) for clase in get_args(Clase)]
        for _ in chain.from_iterable(zip_longest(*colas)):
            pass

    def _controles(self, clase: Clase, hecho: Control | None) -> Iterator[bool]:
        faltan = CONTROLES_POR_CLASE - (hecho.leidos if hecho else 0)
        if faltan <= 0:
            return
        # Sin los casos con los que la batería eligió a los lectores (ADR-044).
        ids = repo_modelos.casos_lectura(
            es_ti=clase == "ti", limite=_CONTROLES_MIRADOS, desde=CASOS_POR_CLASE
        )
        cerrados = repo.cerradas(ids, self.clave)
        for licitacion_id in ids:
            if faltan <= 0:
                return
            if licitacion_id not in cerrados:
                leido = self.leer(licitacion_id, clase)
                faltan -= leido
                yield leido
        if faltan > 0:
            raise Corte(f"faltan {faltan} pliegos de control de la clase «{clase}»", avisar=True)


def _suspensas(filas: Iterable[Lectura]) -> set[str]:
    """Las que leyeron todos los controles y no aprobaron: no se les vuelve a preguntar."""
    return {
        pareja
        for pareja, c in controles_por_pareja(filas).items()
        if not aprueba(c.values()) and all(x.leidos >= CONTROLES_POR_CLASE for x in c.values())
    }


def ampliar(*, seguir: Callable[[], bool]) -> Pasada:
    """Una noche de lecturas: primero el control de la pareja, después el examen.

    Si la pareja suspende el control se prueba la siguiente. Sin dos lectores aptos no
    lee nada y lo ya leído sigue valiendo.
    """
    pasada = Pasada()
    try:
        lector = pareja_controlada(seguir, pasada)
        _leer_examen(lector, parejas_aptas(repo.controles()))
    except Corte as exc:
        pasada.corte, pasada.avisar = str(exc), exc.avisar
    # Aunque lea otra pareja: que una apta suspenda dice algo de la batería que la eligió.
    pasada.avisar = pasada.avisar or bool(pasada.suspenden)
    return pasada


def pareja_controlada(
    seguir: Callable[[], bool], pasada: Pasada, *, salvo: Collection[str] = ()
) -> Lector:
    """Los lectores de hoy, con el control aprobado; completa el que falte.

    ``salvo``: las parejas que suspenden otro control, el de quien llama.
    """
    while True:
        controles = repo.controles()
        suspensas = _suspensas(controles).union(salvo)
        pareja = modelos_llm.lectores(salvo={frozenset(p.split("|")) for p in suspensas})
        if pareja is None:
            if modelos_llm.lectores() is None:
                raise Corte("no hay dos lectores aptos de familias distintas")
            raise Corte("ninguna pareja aprueba el control de CPV inequívoco", avisar=True)
        a, b = sorted(pareja)
        lector = Lector((a, b), seguir, pasada)
        pasada.lectores = lector.clave
        lector.control(controles_por_pareja(controles).get(lector.clave, {}))
        pasada.aptos = lector.clave in parejas_aptas(repo.controles())
        if pasada.aptos:
            return lector
        pasada.suspenden.append(lector.clave)


def _leer_examen(lector: Lector, aptas: Sequence[str]) -> None:
    for licitacion_id in repo.pendientes(lector.clave, aptas, CUOTAS):
        lector.leer(licitacion_id)
