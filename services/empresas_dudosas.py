"""Cuándo dos adjudicatarios parecidos son la misma empresa, decidido por reglas.

Hasta el 2026-12-26 cada duda esperaba en ``empresa_review_queue`` a que una
persona pulsara «Unir» o «Nueva»: 756 pendientes ese día, casi todas el mismo
nombre con NIF enmascarado. Ahora decide :func:`decidir`, en este orden:

1. Dos NIF españoles completos y distintos son dos empresas, salvo que solo
   cambie la letra SA/SL (una sociedad que se transformó).
2. Mismo nombre y NIF compatible —los dígitos que deja ver el enmascarado
   coinciden en su posición— es la misma. Exige el nombre: cuatro cifras sueltas
   coinciden por azar.
3. Mismo nombre, NIF que no casa y las dos son sociedades: la misma. Una sociedad
   no se enmascara y su nombre es único en el Registro Mercantil. Tiene que ser el
   nombre de la ficha: un alias que no se le parece pudo entrar por un NIF ajeno.
4. Mismo nombre y falta un NIF: la misma. Salvo que quien llega traiga el de una
   persona y la ficha no tenga ninguno: puede ser otra que se llama igual.
5. Todo lo demás, separadas. Separar de más se ve y se deshace; unir a dos
   personas que se llaman igual no se nota.

Por NIF que identifica se entiende el de ``shared.normalization.nif_identificador``.
Un ``ORG0002`` o un ``US`` cuentan como si no trajera NIF.

Una candidata cuya ficha ya mezcla nombres bajo un NIF enmascarado o de relleno no
sirve para comparar: la decisión espera a que ``services.empresas_mezcladas`` la
separe. Si no se pudo separar, la espera caduca y se queda con ficha propia
(``mezcla_sin_separar``).

La decisión se toma al entrar (``services.entity_resolution``) y, para lo que
quedó en la cola, en cada cierre (:func:`resolver_cola`). Queda registrada como
``auto:<regla>`` y se deshace desde la propia cola (``db.empresas.apply_review``).
"""

from __future__ import annotations

import difflib
import time
from collections.abc import Collection, Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from db.empresas import (
    AUTO,
    CandidataEmpresa,
    apply_review,
    cargar_candidatas,
    en_transaccion,
    list_reviews,
)
from observability.logging import get_logger
from shared.dates import instante_utc
from shared.normalization import (
    clasificar_nif,
    nif_de_relleno,
    nif_identificador,
    normalize_company,
    normalize_nif,
    tiene_forma_juridica,
)

log = get_logger(__name__)

#: Umbral de similitud (ratio difflib 0-1) a partir del cual dos nombres se
#: consideran variantes uno del otro. Al entrar, por encima se compara y por
#: debajo es una empresa nueva sin más.
FUZZY_THRESHOLD = 0.92

#: Con menos cifras a la vista, un NIF enmascarado no dice nada.
_MIN_CIFRAS_VISIBLES = 3
_MIN_VISIBLES = 4

Regla = Literal[
    "mismo_nif",
    "nif_compatible",
    "sin_nif",
    "misma_sociedad",
    "nif_distinto",
    "nif_incompatible",
    "nombre_distinto",
    "mezcla_sin_separar",
]

#: Entre varias fichas con el mismo nombre se une a la de mejor indicio.
_PREFERENCIA: tuple[Regla, ...] = ("mismo_nif", "nif_compatible", "misma_sociedad", "sin_nif")


@dataclass(frozen=True, slots=True)
class Decision:
    unir: bool
    regla: Regla


def _sin_prefijo_pais(nif: str) -> str:
    """``ESB12345674`` es el IVA intracomunitario de ``B12345674``: el mismo NIF."""
    resto = nif[2:]
    return resto if nif.startswith("ES") and _completo(resto) else nif


def _completo(nif: str) -> bool:
    return clasificar_nif(nif) in ("dni", "nie", "cif")


def _solo_cambia_la_forma(a: str, b: str) -> bool:
    """Un CIF ``A…`` y otro ``B…`` con los mismos dígitos: una SA que pasó a SL, o al revés."""
    return {a[0], b[0]} == {"A", "B"} and a[1:] == b[1:]


def nif_compatible(a: str, b: str) -> bool:
    """``True`` si dos NIF pueden ser el mismo: uno enmascarado que no contradice al otro.

    Con la misma longitud se compara posición a posición. Si no coincide, la
    máscara no dice qué posición enseña, así que contra un NIF completo no vale;
    entre dos máscaras cuenta que enseñen exactamente las mismas cifras.
    """
    if "*" not in a and "*" not in b:
        return a == b
    if len(a) != len(b):
        visibles = a.replace("*", "")
        return "*" in a and "*" in b and visibles == b.replace("*", "") and _bastan(visibles)
    comunes = [(x, y) for x, y in zip(a, b, strict=True) if x != "*" and y != "*"]
    return all(x == y for x, y in comunes) and _bastan("".join(x for x, _ in comunes))


def _bastan(visibles: str) -> bool:
    cifras = sum(c.isdigit() for c in visibles)
    return len(visibles) >= _MIN_VISIBLES and cifras >= _MIN_CIFRAS_VISIBLES


def _es_sociedad(nombre: str, nifs: Collection[str]) -> bool:
    """Forma jurídica en el nombre o CIF válido; un DNI o NIE lo desmiente."""
    tipos = {clasificar_nif(n) for n in nifs}
    if tipos & {"dni", "nie"}:
        return False
    return "cif" in tipos or tiene_forma_juridica(nombre)


def _puede_ser_persona(nombre: str, nif: str) -> bool:
    """DNI, NIE o NIF enmascarado sin forma jurídica en el nombre."""
    return clasificar_nif(nif) in ("dni", "nie") or (
        "*" in nif and not tiene_forma_juridica(nombre)
    )


def agrupar_nombres(nombres: Iterable[str]) -> list[set[str]]:
    """Agrupa nombres normalizados que son variantes de uno mismo.

    El criterio es el de la resolución (:data:`FUZZY_THRESHOLD`) más el orden de
    las palabras: «PEREZ LOPEZ ANA» y «ANA PEREZ LOPEZ» son la misma persona
    cuando además comparten NIF, que es como llegan aquí (693 fichas lo hacían el
    2026-12-26).
    """
    grupos: list[set[str]] = []
    for nombre in sorted(set(nombres)):
        parecidos = [g for g in grupos if any(_variante(nombre, otro) for otro in g)]
        for g in parecidos:
            grupos.remove(g)
        grupos.append({nombre}.union(*parecidos))
    return grupos


def _variante(a: str, b: str) -> bool:
    if sorted(a.split()) == sorted(b.split()):
        return True
    comparador = difflib.SequenceMatcher(None, a, b)
    return comparador.quick_ratio() >= FUZZY_THRESHOLD and comparador.ratio() >= FUZZY_THRESHOLD


def _nombre_propio(alias: str, canonico: str | None) -> bool:
    """El alias es el nombre de la ficha, entero o abreviado, y no uno que se coló con otro NIF.

    La fuente publica a veces el NIF de otra empresa, y su nombre queda de alias en
    una ficha ajena. El 2026-12-27, 3 de 44 uniones por el nombre salieron así.

    shortcut: basta con que un nombre contenga las palabras del otro, así que una
    filial pasa por la matriz; exigir más si aparecen uniones falsas por eso.
    """
    if not canonico:
        return False
    a, b = set(alias.split()), set(canonico.split())
    return a <= b or b <= a or _variante(alias, canonico)


def grupos_de_la_ficha(ficha: CandidataEmpresa, extra: Iterable[str] = ()) -> list[set[str]]:
    """Los nombres de una ficha, agrupados: más de un grupo es más de una empresa.

    Dos nombres que llegaron con el mismo NIF que sí identifica van juntos aunque
    no se parezcan: es un cambio de denominación.
    """
    nombres = {alias for alias, _ in ficha.variantes} | set(extra)
    canonico = normalize_company(ficha.nombre)
    if canonico:
        nombres.add(canonico)
    por_nif: dict[str, set[str]] = {}
    for alias, nif in ficha.variantes:
        clave = nif_identificador(nif)
        if clave:
            por_nif.setdefault(clave, set()).add(alias)
    grupos = agrupar_nombres(nombres)
    for juntos in por_nif.values():
        tocados = [g for g in grupos if g & juntos]
        for g in tocados:
            grupos.remove(g)
        grupos.append(set().union(*tocados))
    return grupos


def ficha_mezclada(ficha: CandidataEmpresa) -> bool:
    """La ficha se formó por un NIF que no identifica y junta nombres distintos."""
    return nif_de_relleno(ficha.nif_canonico) and len(grupos_de_la_ficha(ficha)) > 1


def decidir(
    nombre: str, alias: str, nif: str | None, candidata: CandidataEmpresa
) -> Decision | None:
    """¿Es ``nombre``/``nif`` la empresa de ``candidata``? ``None``: aún no se puede saber."""
    mezclada = ficha_mezclada(candidata)
    clave = nif_identificador(nif)
    if (
        clave
        and not mezclada
        and clave in {candidata.nif_canonico, *(n for _, n in candidata.variantes)}
    ):
        # Con cualquier nombre: alguien, o un cambio de denominación, ya lo puso ahí.
        return Decision(True, "mismo_nif")
    if alias != normalize_company(candidata.nombre) and alias not in {
        a for a, _ in candidata.variantes
    }:
        return Decision(False, "nombre_distinto")
    if mezclada:
        return None

    # Los NIF de la ficha que hablan de este nombre, enmascarados incluidos: tras
    # separar una ficha es lo único que queda de ella para comparar.
    conocidos = {n for a, n in candidata.variantes if a == alias and n}
    if candidata.nif_canonico:
        conocidos.add(candidata.nif_canonico)
    conocidos = {_sin_prefijo_pais(n) for n in conocidos if "*" in n or nif_identificador(n)}
    visto = normalize_nif(nif)
    if visto is None or ("*" not in visto and clave is None):
        return Decision(True, "sin_nif")
    if not conocidos:
        return Decision(not _puede_ser_persona(nombre, visto), "sin_nif")
    visto = _sin_prefijo_pais(visto)
    if visto in conocidos:
        return Decision(True, "mismo_nif")

    completos = {n for n in conocidos if _completo(n)}
    if _completo(visto) and completos:
        if any(_solo_cambia_la_forma(visto, n) for n in completos):
            return Decision(True, "nif_compatible")
        return Decision(False, "nif_distinto")
    if any(nif_compatible(visto, n) for n in completos or conocidos):
        return Decision(True, "nif_compatible")
    if (
        _es_sociedad(nombre, [visto])
        and _es_sociedad(candidata.nombre, conocidos)
        and _nombre_propio(alias, normalize_company(candidata.nombre))
    ):
        return Decision(True, "misma_sociedad")
    return Decision(False, "nif_incompatible")


class Fichas:
    """Fichas del maestro por nombre normalizado, para elegir entre homónimas."""

    def __init__(self, candidatas: Iterable[CandidataEmpresa] = ()) -> None:
        self._por_id: dict[int, CandidataEmpresa] = {}
        self._por_alias: dict[str, dict[int, CandidataEmpresa]] = {}
        for candidata in candidatas:
            self._por_id[candidata.empresa_id] = candidata
            for alias, _ in candidata.variantes:
                self._por_alias.setdefault(alias, {})[candidata.empresa_id] = candidata

    def anotar(self, empresa_id: int, nombre: str, alias: str, nif: str | None) -> None:
        """Registra que ``empresa_id`` tiene ese nombre con ese NIF (alta o enlace)."""
        ficha = self._por_id.setdefault(empresa_id, CandidataEmpresa(empresa_id, nombre))
        ficha.variantes.add((alias, nif))
        self._por_alias.setdefault(alias, {})[empresa_id] = ficha

    def elegir(
        self, nombre: str, alias: str, nif: str | None, *, respaldo: int | None = None
    ) -> tuple[int, Decision | None] | None:
        """La ficha con la que decidir y la decisión; ``None`` si no hay ninguna.

        Entre homónimas gana la que se une con mejor indicio y, a igual indicio, la
        que se llama así y no solo lo tiene de alias. Si ninguna se une
        pero alguna está mezclada, la decisión espera. ``respaldo`` se usa cuando
        ninguna ficha tiene ese nombre exacto.
        """
        homonimas = list(self._por_alias.get(alias, {}).values())
        if not homonimas:
            if respaldo is None or respaldo not in self._por_id:
                return None
            homonimas = [self._por_id[respaldo]]
        decididas = [(f, decidir(nombre, alias, nif, f)) for f in homonimas]
        ficha, decision = min(
            decididas,
            key=lambda par: (
                _orden(par[1]),
                not _nombre_propio(alias, normalize_company(par[0].nombre)),
                par[0].empresa_id,
            ),
        )
        return ficha.empresa_id, decision


def _orden(decision: Decision | None) -> int:
    if decision is None:
        return len(_PREFERENCIA)
    return _PREFERENCIA.index(decision.regla) if decision.unir else len(_PREFERENCIA) + 1


@dataclass
class ResumenCola:
    """Qué hizo una pasada de :func:`resolver_cola`."""

    pendientes: int = 0
    unidas: int = 0
    separadas: int = 0
    #: Su candidata mezcla empresas y espera a que se separe.
    en_espera: int = 0
    agotado_por_tiempo: bool = False

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def resolver_cola(
    *, presupuesto_s: float | None = 60.0, separar_tras: timedelta | None = None
) -> ResumenCola:
    """Aplica las reglas a lo que espera en la cola. Idempotente y reanudable.

    Con ``separar_tras``, lo que lleve más tiempo sin poder decidirse se separa.

    Cada fila es su propia transacción, así que cortar por reloj no pierde nada:
    la pasada siguiente sigue por lo que quede. ``apply_review`` vuelve a mirar
    que siga pendiente, y así una decisión humana simultánea gana.
    """
    inicio = time.monotonic()
    ahora = datetime.now(UTC)
    pendientes = list_reviews(limit=None)
    resumen = ResumenCola(pendientes=len(pendientes))
    if not pendientes:
        return resumen
    alias_pendientes = {r["alias_normalizado"] for r in pendientes}
    guardadas = {r["candidato_empresa_id"] for r in pendientes}
    fichas = Fichas(
        en_transaccion(
            lambda conn: cargar_candidatas(
                conn, alias=alias_pendientes, ids={i for i in guardadas if i is not None}
            )
        )
    )
    for revision in pendientes:
        if presupuesto_s is not None and time.monotonic() - inicio >= presupuesto_s:
            resumen.agotado_por_tiempo = True
            break
        nombre, alias, nif = (
            revision["nombre_original"],
            revision["alias_normalizado"],
            revision["nif"],
        )
        elegida = fichas.elegir(nombre, alias, nif, respaldo=revision["candidato_empresa_id"])
        ficha_id, decision = elegida or (None, Decision(False, "nombre_distinto"))
        if decision is None:
            encolada = instante_utc(revision["created_at"])
            if separar_tras is None or encolada is None or ahora - encolada < separar_tras:
                resumen.en_espera += 1
                continue
            decision = Decision(False, "mezcla_sin_separar")
        empresa_id = apply_review(
            revision["id"],
            accept=decision.unir,
            resolved_by=f"{AUTO}{decision.regla}",
            candidato_id=ficha_id,
        )
        if empresa_id is None:
            continue
        fichas.anotar(empresa_id, nombre, alias, nif)
        if decision.unir:
            resumen.unidas += 1
        else:
            resumen.separadas += 1
    log.info("empresas_dudosas_resueltas", **resumen.as_dict())
    return resumen
