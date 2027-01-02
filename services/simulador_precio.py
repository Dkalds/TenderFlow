"""F2.2 — cuántos puntos me da esta baja, y cuánto me falta contra un rival.

Los escenarios de precio y los criterios de adjudicación existían por separado
desde hace meses. Nadie los unía, así que la pregunta que se hace de verdad
quien fija el precio —«¿cuántos puntos me da bajar un 12 %?»— se respondía en
una hoja de cálculo aparte, con la fórmula copiada a mano del pliego.

La regla que gobierna este módulo
---------------------------------
**Sin fórmula extraída no se calcula.** Se dice «fórmula no encontrada en el
pliego» y se acaba. Lo mismo sin puntos que repartir. Un simulador que
aproxima con la fórmula más común acierta muchas veces y falla justo donde
importa —el pliego raro, el que nadie ha leído entero—, y quien lo use no
tiene forma de saber en cuál de los dos casos está.

Las formas que se calculan salen del catálogo de ``PriceFormulaType``:
proporcional a la baja (``proporcional_inversa``, nombre histórico), inversa
al precio, lineal por tramos y proporcional con umbral de temeridad. ``otra``
no se calcula, por lo mismo. Y de la ficha solo se usan las cifras que están en la
cita de la fórmula: sin los puntos vale el peso publicado, que lo declara.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from observability.logging import get_logger
from services.rag.valor_en_cita import escrito
from shared.tender_facts import PriceFormulaFact, WeightedCriterion

log = get_logger(__name__)

#: Por qué no se ha podido calcular. Cerrado, para que la UI pueda escribir un
#: texto distinto por caso en vez de un «no disponible» genérico.
MotivoSinCalculo = Literal[
    "sin_formula",
    "formula_no_calculable",
    "sin_puntos_de_precio",
]

#: Derivado del `Literal`, no repetido. Ver `services/avisos.py::SUBTIPOS`.
MOTIVOS_SIN_CALCULO: tuple[str, ...] = get_args(MotivoSinCalculo)


class EscenarioPuntos(BaseModel):
    """Los puntos de precio que da una baja concreta."""

    model_config = ConfigDict(extra="forbid")

    #: Baja en tanto por uno (0.12 = 12 %).
    baja: float = Field(ge=0, le=1)
    puntos: float = Field(ge=0)
    #: ``True`` si esta baja cae por debajo del umbral de temeridad publicado y
    #: por tanto obligaría a justificarla.
    temeraria: bool = False


class SimulacionPrecio(BaseModel):
    """Respuesta del simulador: puntos por escenario, o el motivo de no calcular."""

    model_config = ConfigDict(extra="forbid")

    licitacion_id: str
    #: `None` cuando no se ha podido calcular.
    formula_tipo: str | None = None
    #: Puntos que reparte el criterio de precio, y de dónde salió ese número.
    puntos_precio: float | None = None
    puntos_precio_origen: Literal["pliego", "peso_precio", "desconocido"] = "desconocido"
    peso_de_ted: bool = False
    escenarios: list[EscenarioPuntos] = Field(default_factory=list)
    #: ADITIVO. La baja de la mejor oferta con la que se reparten los puntos: la del rival o la
    #: mayor de las simuladas. ``None`` si la fórmula no depende de ella (por tramos).
    baja_mejor_oferta: float | None = None
    #: Puntos que le sacaría (o que le faltarían) a la baja de referencia. El
    #: signo es lo informativo: negativo = hay que compensar en juicio de valor.
    hueco_vs_referencia: float | None = None
    baja_referencia: float | None = None
    #: Baja por encima de la cual una oferta es temeraria, ya resuelta. `None` = el
    #: pliego no publica umbral, la cita no lo trae, o va sobre la media y no se conoce.
    umbral_temeridad: float | None = None
    #: ``True`` si el pliego mide la temeridad sobre la media de las ofertas
    #: (art. 85 RGLCAP): el umbral se mueve con ellas y pide ``baja_media``.
    temeridad_sobre_media: bool = False
    baja_media: float | None = None
    #: Umbral mínimo eliminatorio en criterios técnicos / juicio de valor
    #: (art. 146.3 LCSP), si la ficha del pliego lo recoge y su cita lo escribe.
    corte_tecnico_puntos: float | None = None
    corte_tecnico_pct: float | None = None
    #: Lote cuya fórmula se usó, cuando la simulación se acota a un lote.
    lote_numero: str | None = None
    #: ADITIVO. Las demás fórmulas de precio del pliego; con un lote pedido, las de ese lote.
    otras_formulas: int = 0
    #: `None` = se calculó. Con valor, `escenarios` va vacío.
    sin_calculo: MotivoSinCalculo | None = None


def _puntos_proporcional_inversa(baja: float, baja_mayor: float, maximo: float) -> float:
    """``max * (baja / baja_mayor)``: proporcional a la baja (``proporcional_inversa``).

    ``baja_mayor`` es la mejor oferta esperada, no la propia: es lo que hace
    que el simulador responda «cuántos puntos me da» y no «cuántos me daría si
    fuera el único». Con ``baja_mayor`` a cero —nadie baja— todas las ofertas
    empatan y se lleva el máximo.
    """
    if baja_mayor <= 0:
        return maximo
    return maximo * min(baja / baja_mayor, 1.0)


def _puntos_inversa_precio(baja: float, baja_mayor: float, maximo: float) -> float:
    """``max * (precio_mas_bajo / precio_ofertado)`` escrito en bajas.

    Con el presupuesto como unidad, el precio de una baja ``b`` es ``1 - b``:
    ``max * (1 - baja_mayor) / (1 - baja)``. Quien iguala o supera la mejor
    baja se lleva el máximo; también una baja del 100 %, que no tiene precio
    por el que dividir.
    """
    if baja >= 1 or baja >= baja_mayor:
        return maximo
    return maximo * (1 - baja_mayor) / (1 - baja)


def _tramos_numericos(params: dict[str, float]) -> dict[float, float]:
    """Los tramos cuya clave es un umbral de baja.

    ``params`` admite claves libres («umbral», «tramo_1»): las que no son un
    número no son un tramo, y convertirlas a ciegas tiraba la simulación.
    """
    tramos: dict[float, float] = {}
    for clave, puntos in params.items():
        try:
            tramos[float(clave)] = puntos
        except ValueError:
            continue
    return tramos


def _puntos_por_tramos(baja: float, tramos: dict[float, float], maximo: float) -> float:
    """Escalones: la clave es la baja mínima del tramo, el valor sus puntos.

    Se elige el tramo de mayor umbral que la baja alcanza. Fuera de todos los
    tramos (baja por debajo del primero) son cero puntos, que es lo que dice
    un pliego por tramos: por debajo del primer escalón no se puntúa.
    """
    aplicables = [puntos for umbral, puntos in tramos.items() if baja >= umbral]
    if not aplicables:
        return 0.0
    return min(max(aplicables), maximo)


def simular(
    licitacion_id: str,
    formulas: list[PriceFormulaFact],
    *,
    bajas: list[float],
    baja_referencia: float | None = None,
    baja_mayor_esperada: float | None = None,
    peso_precio_pct: float | None = None,
    baja_media: float | None = None,
) -> SimulacionPrecio:
    """Puntos de precio por cada baja de ``bajas``.

    ``baja_media`` es la baja media que se espera de las ofertas. Solo la usa
    un pliego que mide la temeridad sobre la media: sin ella ese umbral no se
    conoce y ninguna baja se marca, en vez de marcarla contra un número fijo
    que el pliego no publica.

    ``baja_mayor_esperada`` es la baja de la mejor oferta rival que se prevé. Sin ella se usa
    la mayor de las bajas simuladas y la del rival (``baja_referencia``), que
    es el supuesto conservador: presupone que alguien va a bajar tanto como el
    escenario más agresivo que se está considerando. El rival entra porque es
    una oferta más: si baja más que tú, la mejor es la suya.

    ``peso_precio_pct`` (v85) es el respaldo cuando el pliego no publica los
    puntos del criterio de precio. Se usa **declarándolo** en
    ``puntos_precio_origen``: no es lo mismo un 45 leído del pliego que un 45
    inferido del peso, y quien fije un precio con esto tiene que poder verlo.
    """
    formula = formulas[0] if formulas else None
    if formula is None:
        return SimulacionPrecio(licitacion_id=licitacion_id, sin_calculo="sin_formula")
    tramos = _tramos_numericos(formula.params)
    # Por tramos y sin ningún tramo legible no hay nada que calcular: decirlo
    # es mejor que dar cero puntos a todas las bajas.
    if formula.formula_type == "otra" or (
        formula.formula_type == "lineal_por_tramos" and not tramos
    ):
        return SimulacionPrecio(
            licitacion_id=licitacion_id,
            formula_tipo=formula.formula_type,
            sin_calculo="formula_no_calculable",
        )

    if formula.max_points is not None:
        maximo, origen = float(formula.max_points), "pliego"
    elif peso_precio_pct is not None:
        maximo, origen = float(peso_precio_pct), "peso_precio"
    else:
        return SimulacionPrecio(
            licitacion_id=licitacion_id,
            formula_tipo=formula.formula_type,
            sin_calculo="sin_puntos_de_precio",
        )

    candidatas = [b for b in bajas if 0 <= b <= 1]
    if baja_mayor_esperada is not None:
        mayor = baja_mayor_esperada
    else:
        rival = [baja_referencia] if baja_referencia is not None else []
        mayor = max([*candidatas, *rival], default=0.0)

    def _puntos(baja: float) -> float:
        if formula.formula_type == "lineal_por_tramos":
            return _puntos_por_tramos(baja, tramos, maximo)
        if formula.formula_type == "inversa_precio":
            return _puntos_inversa_precio(baja, mayor, maximo)
        # `con_umbral_temeridad` reparte igual que la proporcional a la baja; lo
        # que cambia es que marca las ofertas por debajo del umbral, porque el
        # órgano puede excluirlas. El simulador no las excluye por su cuenta:
        # una temeraria justificada se acepta, y decidir eso no le toca a él.
        return _puntos_proporcional_inversa(baja, mayor, maximo)

    # Un umbral de 0 marcaría temeraria cualquier baja: es el extractor
    # rellenando el campo, no un pliego.
    umbral = formula.umbral_temeridad or None
    sobre_media = umbral is not None and formula.umbral_temeridad_sobre == "media_ofertas"
    if sobre_media and umbral is not None:
        # Puntos porcentuales sobre la baja media (art. 85 RGLCAP).
        umbral = round(baja_media + umbral, 4) if baja_media is not None else None
    escenarios = [
        EscenarioPuntos(
            baja=baja,
            puntos=round(_puntos(baja), 2),
            # «Más de» X unidades (art. 85 RGLCAP): la baja justo en el umbral no lo es.
            temeraria=bool(umbral is not None and baja > umbral),
        )
        for baja in sorted(candidatas)
    ]

    hueco: float | None = None
    if baja_referencia is not None and escenarios:
        # Contra la mejor de las bajas simuladas: es la que el equipo está
        # considerando de verdad, no la primera de la lista.
        mejor_propia = max(e.puntos for e in escenarios)
        hueco = round(mejor_propia - _puntos(baja_referencia), 2)

    return SimulacionPrecio(
        licitacion_id=licitacion_id,
        formula_tipo=formula.formula_type,
        puntos_precio=maximo,
        puntos_precio_origen=origen,  # type: ignore[arg-type]  # los tres literales, uno por rama
        escenarios=escenarios,
        baja_mejor_oferta=None if formula.formula_type == "lineal_por_tramos" else mayor,
        hueco_vs_referencia=hueco,
        baja_referencia=baja_referencia,
        umbral_temeridad=umbral,
        temeridad_sobre_media=sobre_media,
        baja_media=baja_media,
    )


#: Escenarios que se simulan cuando el cliente no pide bajas concretas. Son los
#: mismos tramos que ya usan los escenarios de precio de la ficha, para que las
#: dos pantallas hablen de las mismas bajas.
BAJAS_POR_DEFECTO: tuple[float, ...] = (0.05, 0.10, 0.15, 0.20, 0.25)


def _normalizar_lote(valor: str | None) -> str | None:
    if not valor:
        return None
    limpio = re.sub(r"^(?:lotes?|lots?)\s*", "", valor.strip(), flags=re.IGNORECASE).strip()
    return re.sub(r"\b0+(?=\d)", "", limpio).casefold() or None


def _es_del_lote(rotulo: str | None, objetivo: str) -> bool:
    """¿Alcanza a ese lote? «Lote 1: Soporte», «2, 3 y 4», «1 a 5» y «Todos» nombran varios."""
    lotes = (_normalizar_lote(rotulo) or "").split(":")[0].strip()
    if objetivo == lotes or {objetivo, "todos"} & set(re.split(r"[\s,;/]+", lotes)):
        return True
    return objetivo.isdecimal() and any(
        int(desde) <= int(objetivo) <= int(hasta)
        for desde, hasta in re.findall(r"(\d+)\s*(?:al?|[-–])\s*(\d+)", lotes)  # noqa: RUF001
    )


def _elegir_formulas(
    formulas: list[PriceFormulaFact],
    lote_numero: str | None,
) -> list[PriceFormulaFact]:
    """Acota las fórmulas al lote pedido cuando existen fórmulas por lote."""
    if not formulas or not lote_numero:
        return formulas
    objetivo = _normalizar_lote(lote_numero)
    if objetivo is None:
        return formulas
    del_lote = [f for f in formulas if _es_del_lote(f.lot_number, objetivo)]
    if del_lote:
        return del_lote
    # La de otro lote no es la de este: antes que usarla, se dice que no consta.
    return [f for f in formulas if f.lot_number is None]


def _lo_citado(formula: PriceFormulaFact) -> PriceFormulaFact:
    """La fórmula sin las cifras que su cita no trae: con ellas se fija un precio."""

    def citado(campo: str, valor: float) -> bool:
        return escrito(campo, valor, formula.evidence)

    # En una tabla de tramos solo alguno de los puntos lleva escrito «puntos».
    tramos = _tramos_numericos(formula.params).items()
    con_cita = all(
        citado("umbral_temeridad", baja)
        and (citado("max_points", puntos) or citado("params", puntos))
        for baja, puntos in tramos
    )
    maximo, umbral = formula.max_points, formula.umbral_temeridad
    return formula.model_copy(
        update={
            "max_points": maximo if maximo and citado("max_points", maximo) else None,
            "umbral_temeridad": umbral if umbral and citado("umbral_temeridad", umbral) else None,
            "params": formula.params if con_cita else {},
        }
    )


def _corte_tecnico(criterios: list[WeightedCriterion]) -> tuple[float | None, float | None]:
    """``(puntos_minimos, pct_minimo)`` del corte técnico eliminatorio (art. 146.3 LCSP).

    Como en la fórmula, una cifra que la cita del criterio no trae no cuenta.
    """

    def citado(c: WeightedCriterion, campo: str, valor: float | None) -> float | None:
        return valor if valor is not None and escrito(campo, valor, c.evidence) else None

    tecnicos = [c for c in criterios if c.criterion_type in ("judgement", "quality")]
    puntos_vals: list[float] = []
    pct_vals: list[float] = []
    for c in tecnicos:
        puntos = citado(c, "minimum_threshold_points", c.minimum_threshold_points)
        pct = citado(c, "minimum_threshold_pct", c.minimum_threshold_pct)
        peso = citado(c, "weight_pct", c.weight_pct)
        if puntos is not None:
            puntos_vals.append(puntos)
        elif pct is not None and peso is not None:
            puntos_vals.append(round(peso * pct / 100, 2))
        if pct is not None:
            pct_vals.append(pct)
    return (max(puntos_vals) if puntos_vals else None, max(pct_vals) if pct_vals else None)


def simular_precio_de(
    licitacion_id: str,
    *,
    bajas: list[float] | None = None,
    baja_referencia: float | None = None,
    baja_media: float | None = None,
    lote_numero: str | None = None,
    exigir_formula_unica: bool = False,
) -> SimulacionPrecio:
    """Lee la ficha del pliego y simula. Es la entrada que usa la ruta.

    Vive aquí y no en la ruta porque decide **de dónde** sale cada dato —la
    fórmula de la ficha, el peso del precio de la tabla— y eso es dominio, no
    HTTP. La ruta sólo traduce parámetros.

    Una ficha que no existe todavía no es un error: es «no lo sabemos aún», y
    se responde con `sin_formula` igual que un pliego sin fórmula. Para quien
    fija un precio las dos situaciones piden lo mismo: leer el pliego a mano.
    """
    from db.repositories.licitaciones import LicitacionRepository
    from services.rag.fact_sheet import get_fact_sheet

    record = get_fact_sheet(licitacion_id)
    todas = list(record.facts.price_formula) if record and record.facts else []
    formulas = [_lo_citado(f) for f in _elegir_formulas(todas, lote_numero)]
    corte_pts, corte_pct = _corte_tecnico(
        list(getattr(record.facts, "award_criteria", ())) if record and record.facts else []
    )
    if exigir_formula_unica and len(formulas) > 1:
        return SimulacionPrecio(
            licitacion_id=licitacion_id,
            lote_numero=lote_numero,
            otras_formulas=len(formulas) - 1,
            corte_tecnico_puntos=corte_pts,
            corte_tecnico_pct=corte_pct,
            sin_calculo="formula_no_calculable",
        )

    peso_precio: float | None = None
    de_ted = False
    try:
        repo = LicitacionRepository()
        fila = repo.get_by_id(licitacion_id)
        if fila is not None and fila.get("peso_precio_pct") is not None:
            peso_precio = float(fila["peso_precio_pct"])
        elif fila and fila.get("id_externo") and formulas and formulas[0].max_points is None:
            peso_precio = repo.peso_precio_ted(licitacion_id)
            de_ted = peso_precio is not None
    except Exception as exc:
        log.warning("simulador_peso_precio_error", error=str(exc)[:200])

    resultado = simular(
        licitacion_id,
        formulas,
        bajas=list(bajas) if bajas else list(BAJAS_POR_DEFECTO),
        baja_referencia=baja_referencia,
        peso_precio_pct=peso_precio,
        baja_media=baja_media,
    )
    resultado.peso_de_ted = de_ted
    resultado.lote_numero = lote_numero or (formulas[0].lot_number if formulas else None)
    resultado.otras_formulas = max(len(formulas) - 1, 0)
    resultado.corte_tecnico_puntos = corte_pts
    resultado.corte_tecnico_pct = corte_pct
    return resultado


class SupuestoComite(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    baja_pct: float = Field(ge=0, le=100)
    rival_pct: float = Field(ge=0, le=100)
    tecnica_rival: float = Field(ge=0, le=1000)
    media_pct: float | None = Field(default=None, ge=0, le=100)


class EscenarioComite(BaseModel):
    supuesto: SupuestoComite
    precio_eur: float | None
    margen_eur: float | None
    puntos: SimulacionPrecio
    tecnica_para_empatar: float | None


def escenario_comite(
    lic: str,
    supuesto: SupuestoComite,
    presupuesto: float | None,
    coste: Decimal | None,
    *,
    lote_numero: str | None = None,
) -> EscenarioComite:
    simulacion = simular_precio_de(
        lic,
        bajas=[supuesto.baja_pct / 100],
        baja_referencia=supuesto.rival_pct / 100,
        baja_media=supuesto.media_pct / 100 if supuesto.media_pct is not None else None,
        lote_numero=lote_numero,
        exigir_formula_unica=True,
    )
    precio = None
    if presupuesto is not None:
        precio = (Decimal(str(presupuesto)) * (1 - Decimal(str(supuesto.baja_pct)) / 100)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    hueco = simulacion.hueco_vs_referencia
    tecnica_empatar: float | None = None
    if hueco is not None:
        necesaria = max(0.0, round(supuesto.tecnica_rival - hueco, 2))
        if simulacion.corte_tecnico_puntos is not None:
            necesaria = max(necesaria, simulacion.corte_tecnico_puntos)
        tecnica_empatar = necesaria
    return EscenarioComite(
        supuesto=supuesto,
        precio_eur=float(precio) if precio is not None else None,
        margen_eur=float(precio - coste) if precio is not None and coste is not None else None,
        puntos=simulacion,
        tecnica_para_empatar=tecnica_empatar,
    )
