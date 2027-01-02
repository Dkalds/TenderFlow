"""Lo que recibe el asistente cuando se le pregunta por los contratos de una ficha.

Sale de las mismas consultas que la lista del Investigador
(:mod:`db.repositories.investigador_ficha`): si el asistente buscara por palabras lo que la
pantalla filtró, daría otra cifra para la misma pregunta.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from datetime import date

from db.connection import techo_de_sentencia
from db.repositories import investigador_ficha as repo
from observability.logging import get_logger
from services.investigador.busqueda import documentos_por_id
from services.investigador.preguntas import FORMA, palabras_firmes
from shared.dto import AvisoInvestigador, ContratoEncontrado, Ficha
from shared.numeric import formatear_euros, formatear_numero
from shared.procedimientos import etiqueta_procedimiento

log = get_logger(__name__)

#: Cuánto se sigue calculando después de la lista: la respuesta espera a todo esto.
_PLAZO_CIFRAS_S = 4.0
_MAX_RANKING = 5

#: Cada filtro, sin su límite, y su unidad.
_FILTROS: dict[str, tuple[str, str]] = {
    "tecnologias": ("tecnología", ""),
    "texto": ("con estas palabras en el título o la descripción:", ""),
    "cpv": ("CPV que empieza por", ""),
    "organos": ("organismo comprador", ""),
    "organos_excluir": ("sin contar el organismo", ""),
    "ministerio": ("ministerio", ""),
    "sector": ("sector del comprador:", ""),
    "empresas": ("empresa adjudicataria", ""),
    "adjudicataria": ("la adjudicataria es una", ""),
    "ccaa": ("comunidad autónoma", ""),
    "provincia": ("provincia", ""),
    "procedimiento": ("procedimiento", ""),
    "situacion": ("situación:", ""),
    "presupuesto": ("presupuesto sin IVA", " €"),
    "adjudicado": ("importe adjudicado", " €"),
    "baja": ("baja", " %"),
    "tarifa": ("tarifa máxima por hora", " €"),
    "perfiles": ("perfil de la tarifa", ""),
    "ofertas": ("ofertas recibidas", ""),
    "peso_precio": ("peso del precio", " puntos"),
    "duracion": ("duración", " meses"),
    "publicada": ("publicados", ""),
    "adjudicada": ("adjudicados", ""),
    "cierra": ("con el plazo de presentación", ""),
    "vence": ("el contrato vence", ""),
}
_LIMITES = {"_min": " desde", "_desde": " desde", "_max": " hasta", "_hasta": " hasta"}

_CIFRAS = {
    "recuento": "Contratos que lo cumplen",
    "suma_adjudicado": "Suma de lo adjudicado",
    "suma_presupuesto": "Suma de los presupuestos sin IVA",
    "baja_media": "Baja media",
    "media_adjudicado": "Importe adjudicado medio por contrato",
    "media_ofertas": "Ofertas recibidas de media en cada lote",
}
_RANKINGS = {
    "ranking_empresas": "Empresas adjudicatarias",
    "ranking_organos": "Organismos compradores",
}

_AVISOS: dict[str, str] = {
    "organismos_sin_clasificar": "cumplen lo demás y su organismo está sin clasificar",
    "tecnologia_posible": "no se cuentan porque quizá no son de esa tecnología",
    "baja_no_calculable": "no publican lo necesario para calcular su baja",
    "baja_dudosa": "no se cuentan porque su baja es dudosa",
    "avisos_agregados": "no se cuentan porque agrupan contratos ya formalizados",
    "pliegos_leidos": "traen precio por hora entre los pliegos leídos",
    "posibles_repetidos": "pueden estar repetidos",
    "sin_fecha": "no tienen fecha y no salen en ningún año",
    "presupuesto_no_declarado": "no declaran su presupuesto sin IVA y no suman",
    "duracion_desconocida": "cumplen lo demás y no publican cuánto duran",
    "pyme_desconocida": "cumplen lo demás y no publican si su adjudicataria es una pyme",
    "desierta_desconocida": "cumplen lo demás y no consta si quedaron desiertos",
    "desierta_en_parte": "tienen algún lote desierto y otro adjudicado o sin resolver, y no se cuentan",
}


def contexto_de_ficha(
    ficha: Ficha, pregunta: str, *, hoy: date, top_k: int
) -> tuple[list[dict[str, object]], str]:
    """Los primeros ``top_k`` contratos, con su pliego, y las cifras de todos.

    shortcut: los primeros de la lista y no los que mejor respondan a ``pregunta``, subirlo si
    se pregunta por lo que hay más abajo.
    """
    firmes = palabras_firmes(ficha)
    lista = ficha.model_copy(update={"salida": "listado"})
    encontrado = repo.listado(lista, firmes, hoy=hoy, limite=top_k, desde=0)
    muestra, que_es = encontrado.contratos, "los primeros de la lista, en su orden"
    if encontrado.total == len(muestra):
        que_es = "todos los que lo cumplen"
    if not muestra:
        muestra, que_es = encontrado.dudosos[:top_k], "solo los que están en duda"
    if not muestra:
        muestra = repo.cercanos(ficha, firmes, hoy=hoy)[:top_k]
        que_es = "lo más parecido: ninguno lo cumple"

    lineas = [f"Criterio, el de la lista que la persona tiene en pantalla: {_criterio(ficha)}"]
    if ficha.salida == "listado":
        lineas += [
            f"- {_CIFRAS['recuento']}: {encontrado.total}",
            f"- En duda, fuera de esa cuenta: {encontrado.total_dudosos}",
        ]
        avisos = encontrado.avisos
    else:
        medidas, avisos = _medir(ficha, firmes, hoy)
        lineas += medidas
    avisos = [*avisos, *repo.casi_cumplen(ficha, firmes, hoy=hoy)]
    lineas += [f"- {_aviso(a, en_lista=ficha.salida == 'listado')}" for a in avisos]
    if sin_resolver := repo.nombres_sin_resolver(ficha):
        lineas.append(f"- No aparecen en ningún contrato: {', '.join(sin_resolver)}")
    if encontrado.total:
        lineas += _lo_demas(ficha, firmes, hoy)
    if muestra:
        lineas.append(f"- La muestra de expedientes son {que_es}")
    return _documentos(muestra, pregunta), "\n".join(lineas)


def _documentos(contratos: Sequence[ContratoEncontrado], pregunta: str) -> list[dict[str, object]]:
    """Con lo que enseña la lista: quién ganó, por cuánto y hasta cuándo."""
    por_id = {c.id_externo: c for c in contratos}
    docs = documentos_por_id(list(por_id), pregunta)
    for doc in docs:
        c = por_id[str(doc["id_externo"])]
        doc |= {
            "importe": c.presupuesto if c.presupuesto is not None else doc.get("importe"),
            "adjudicatarias": ", ".join(c.adjudicatarias),
            "adjudicado": c.adjudicado,
            "baja_pct": c.baja_pct,
            "vence": c.vence,
        }
    return docs


def _lo_demas(ficha: Ficha, firmes: repo.Firmes, hoy: date) -> list[str]:
    """Lo que se suele preguntar después de ver la lista, mientras haya tiempo."""
    limite = time.monotonic() + _PLAZO_CIFRAS_S
    en_lista = ficha.salida == "listado"
    lineas: list[str] = []
    try:
        if ficha.situacion is None:
            # Con la cuenta de la lista si es lo que se ha dicho antes: las cifras cuentan
            # también los posibles repetidos, y saldrían más abiertos que contratos.
            salida = "listado" if en_lista else "recuento"
            abiertos = ficha.model_copy(
                update={"situacion": "admite_ofertas", "salida": salida, "por_anio": False}
            )
            n = repo.contar(abiertos, firmes, hoy=hoy, plazo_ms=int(_PLAZO_CIFRAS_S * 1000))
            lineas += [f"- De ellos, admiten ofertas hoy: {n}"] if n is not None else []
        for salida in ("suma_adjudicado", *_RANKINGS):
            queda_ms = int((limite - time.monotonic()) * 1000)
            if salida == ficha.salida or queda_ms <= 0:
                continue
            otra = ficha.model_copy(update={"salida": salida, "por_anio": False})
            with techo_de_sentencia(queda_ms):
                medidas, avisos = _medir(otra, firmes, hoy, filas=_MAX_RANKING)
            lineas += medidas
            if en_lista and salida == "suma_adjudicado":
                lineas += [
                    f"- En esa suma y en los rankings, {_aviso(a, en_lista=False)}"
                    for a in avisos
                    if a.tipo in ("posibles_repetidos", "avisos_agregados")
                ]
    except Exception:
        # Suman, no sostienen: sin ellas quedan la cuenta y la muestra.
        log.warning("investigador.cifras_de_ficha_failed", exc_info=True)
    return lineas


def _medir(
    ficha: Ficha, firmes: repo.Firmes, hoy: date, *, filas: int | None = None
) -> tuple[list[str], list[AvisoInvestigador]]:
    """Un ranking o una cifra, en palabras."""
    if ficha.salida in _RANKINGS:
        ranking, _, avisos = repo.ranking(ficha, firmes, hoy=hoy)
        orden = "importe adjudicado" if ficha.medida == "importe" else "número de contratos"
        nombres = ", ".join(
            f"{f.nombre}: {f.contratos} ({formatear_euros(f.importe)})" for f in ranking[:filas]
        )
        return [f"- {_RANKINGS[ficha.salida]}, por {orden}: {nombres or 'ninguna'}"], avisos
    cifras, avisos = repo.cifras(ficha, firmes, hoy=hoy)
    lineas = []
    for c in cifras:
        cuando = f" en {c.anio}" if c.anio else ""
        de = "" if ficha.salida == "recuento" else f" ({c.contratos} contratos)"
        lineas.append(f"- {_CIFRAS[ficha.salida]}{cuando}: {_valor(ficha.salida, c.valor)}{de}")
    return lineas, avisos


def _aviso(aviso: AvisoInvestigador, *, en_lista: bool) -> str:
    dicho = f"{aviso.n} {_AVISOS[aviso.tipo]}"
    if aviso.tipo == "posibles_repetidos":
        # La lista los aparta; las cifras y los rankings, no.
        dicho += " y no se cuentan" if en_lista else " y sí se cuentan"
    return dicho


def _valor(salida: str, valor: float | None) -> str:
    if valor is None:
        return "sin datos"
    if salida == "recuento":
        return str(int(valor))
    if salida in ("baja_media", "media_ofertas"):
        return formatear_numero(valor, decimales=1) + (" %" if salida == "baja_media" else "")
    return formatear_euros(valor)


def _criterio(ficha: Ficha) -> str:
    partes = []
    for campo, valor in ficha.model_dump(mode="json", exclude_defaults=True).items():
        if campo in FORMA:
            continue
        sufijo = next((s for s in _LIMITES if campo.endswith(s)), "")
        rotulo, unidad = _FILTROS[campo.removesuffix(sufijo)]
        valores = valor if isinstance(valor, list) else [valor]
        dicho = " o ".join(_dicho(campo, v) + unidad for v in valores)
        partes.append(f"{rotulo}{_LIMITES.get(sufijo, '')} {dicho}")
    return "; ".join(partes) or "todos los contratos"


def _dicho(campo: str, valor: object) -> str:
    if isinstance(valor, int | float):
        return formatear_numero(valor, decimales=0 if valor == int(valor) else 2)
    if campo == "procedimiento":
        return etiqueta_procedimiento(str(valor))
    # Los de lista cerrada son códigos: «admite_ofertas», «medio_ambiente».
    return str(valor).replace("_", " ") if campo in ("sector", "situacion") else str(valor)
