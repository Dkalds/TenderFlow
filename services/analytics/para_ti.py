"""Qué licitaciones son para ti, según tu perfil. Puro: sin BD.

Es otra pregunta que el score. El score ordena por lo bien que pinta cada una; esto
dice si es de lo tuyo: lleva una de tus palabras o cae en uno de tus CPV, es de donde
trabajas, cabe en tu importe y no lleva nada que no quieras ver.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
import numpy.typing as npt
import pandas as pd

from config.keywords import patron_de_keyword, patron_de_keywords
from services.analytics._scoring_core import ScoringProfile
from services.analytics.affinity import _cpv_similarity, build_portfolio

#: En orden: la primera que se cumple es la que se cuenta. ``para_ti`` es que no se
#: cumple ninguna de las otras.
Estado = Literal["excluida", "sin_coincidencia", "zona", "importe_max", "importe_min", "para_ti"]

Matriz = npt.NDArray[np.bool_]


@dataclass(frozen=True)
class Encaje:
    """Cómo queda cada fila con un perfil, y qué parte del perfil la trae o la quita."""

    estados: list[Estado]
    palabras: tuple[str, ...]
    cpvs: tuple[str, ...]
    excluidas: tuple[str, ...]
    #: Una fila por licitación y una columna por término, en el orden de arriba.
    con_palabra: Matriz
    con_cpv: Matriz
    con_excluida: Matriz

    @property
    def para_ti(self) -> npt.NDArray[np.bool_]:
        return np.array([estado == "para_ti" for estado in self.estados], dtype=bool)


def textos(df: pd.DataFrame) -> list[str]:
    """Título y descripción, que es donde la afinidad busca las palabras."""
    columnas = [
        df[nombre].fillna("").astype(str).tolist() if nombre in df.columns else [""] * len(df)
        for nombre in ("titulo", "descripcion")
    ]
    return [" ".join(partes) for partes in zip(*columnas, strict=True)]


def con_terminos(textos: Sequence[str], terminos: Sequence[str]) -> Matriz:
    """Qué textos llevan cada término, con los límites de palabra del catálogo."""
    matriz = np.zeros((len(textos), len(terminos)), dtype=bool)
    if not terminos or not textos:
        return matriz
    alguno = patron_de_keywords(terminos)
    patrones = [patron_de_keyword(termino) for termino in terminos]
    for i, texto in enumerate(textos):
        # La alternancia descarta de una pasada la mayoría, que no lleva ninguno.
        if alguno.search(texto):
            matriz[i] = [patron.search(texto) is not None for patron in patrones]
    return matriz


def con_cpvs(df: pd.DataFrame, cpvs: Sequence[str]) -> Matriz:
    """Qué filas cubre cada CPV, con la regla de la afinidad (``_cpv_similarity``)."""
    codigos = df["cpv"].tolist()
    return np.array(
        [[_cpv_similarity(codigo, (cpv,)) > 0 for cpv in cpvs] for codigo in codigos], dtype=bool
    ).reshape(len(codigos), len(cpvs))


def _comunidad(valor: object) -> str:
    return str(valor).strip() if isinstance(valor, str) else ""


def clasificar(df: pd.DataFrame, perfil: ScoringProfile) -> Encaje:
    """El estado de cada fila de ``df`` con ``perfil``.

    Una licitación sin comunidad o sin importe no se descarta por ellos: no se sabe.
    Un importe de cero es «no informado» (ADR-032).
    """
    portfolio = build_portfolio(keywords=perfil.afinidad_keywords, cpvs=perfil.cpvs)
    excluidas = build_portfolio(keywords=perfil.excluidas).keywords
    de_cada_una = textos(df)
    con_palabra = con_terminos(de_cada_una, portfolio.keywords)
    con_cpv = con_cpvs(df, portfolio.cpvs)
    con_excluida = con_terminos(de_cada_una, excluidas)

    zonas = {z.strip() for z in perfil.ccaa or [] if z.strip()}
    comunidades = [_comunidad(v) for v in df["ccaa"].tolist()] if "ccaa" in df else [""] * len(df)
    importes = pd.to_numeric(df["importe"], errors="coerce").tolist()
    coincide = np.asarray(con_palabra.any(axis=1) | con_cpv.any(axis=1))
    apartada = np.asarray(con_excluida.any(axis=1))
    minimo, maximo = perfil.importe_min, perfil.importe_max

    estados: list[Estado] = []
    for i, (comunidad, importe) in enumerate(zip(comunidades, importes, strict=True)):
        if apartada[i]:
            estados.append("excluida")
        elif not coincide[i]:
            estados.append("sin_coincidencia")
        elif zonas and comunidad and comunidad not in zonas:
            estados.append("zona")
        elif maximo is not None and importe > 0 and importe > maximo:
            estados.append("importe_max")
        elif minimo is not None and importe > 0 and importe < minimo:
            estados.append("importe_min")
        else:
            estados.append("para_ti")
    return Encaje(
        estados=estados,
        palabras=portfolio.keywords,
        cpvs=portfolio.cpvs,
        excluidas=excluidas,
        con_palabra=con_palabra,
        con_cpv=con_cpv,
        con_excluida=con_excluida,
    )


def sin_excluidas(df: pd.DataFrame, perfil: ScoringProfile | None) -> pd.DataFrame:
    """``df`` sin lo que lleva alguna palabra que la persona no quiere ver."""
    if perfil is None or not perfil.excluidas or df.empty:
        return df
    palabras = build_portfolio(keywords=perfil.excluidas).keywords
    return df[~con_terminos(textos(df), palabras).any(axis=1)]


def orden_para_ti(
    score: npt.NDArray[np.int_], importes: Sequence[float], filas: npt.NDArray[np.intp]
) -> npt.NDArray[np.intp]:
    """Las filas de mayor a menor score y, a igual score, la de más importe."""
    importe = np.nan_to_num(np.asarray(importes, dtype=float), nan=0.0)
    return filas[np.lexsort((-importe[filas], -score[filas]))]
