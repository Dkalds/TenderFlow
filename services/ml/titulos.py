"""Parecido entre títulos de contratos: reconoce dos ediciones del mismo objeto.

Lo usan la retención (qué contrato sucede a cuál) y la baja (cuál fue la edición
anterior), cada una con su umbral.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from math import fsum, log1p, sqrt

from shared.normalization import fold_text


class Titulos:
    """Parecido entre títulos: coseno TF-IDF por palabras, sin tildes ni mayúsculas.

    El peso de cada palabra sale del propio histórico: cuanto menos se repite,
    más distingue un contrato de otro. Un título vacío no se parece a nada.
    """

    def __init__(self, titulos: Iterable[str | None]) -> None:
        # Sin sklearn: se comparan unos pocos títulos cada vez, y para eso sus
        # matrices dispersas salen más lentas que intersecar conjuntos.
        self._palabras = {
            titulo: frozenset(re.findall(r"\w+", fold_text(titulo)))
            for titulo in {t or "" for t in titulos}
        }
        n = len(self._palabras)
        apariciones = Counter(p for palabras in self._palabras.values() for p in palabras)
        # El cuadrado del IDF suavizado: el coseno solo usa productos de pesos.
        self._peso = {p: (log1p(n) - log1p(veces) + 1) ** 2 for p, veces in apariciones.items()}
        self._norma = {t: self._suma(palabras) for t, palabras in self._palabras.items()}

    def _suma(self, palabras: frozenset[str]) -> float:
        return fsum(self._peso[p] for p in palabras)

    def parecido(self, uno: str | None, otro: str | None) -> float:
        """Coseno entre dos títulos del histórico, de 0 a 1."""
        a, b = uno or "", otro or ""
        comunes = self._palabras[a] & self._palabras[b]
        return self._suma(comunes) / sqrt(self._norma[a] * self._norma[b]) if comunes else 0.0
