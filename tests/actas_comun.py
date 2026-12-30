"""El acta real del expediente 1611/2026 de Astillero y lo que un modelo leería de ella.

El fixture guarda las páginas 2-4: la 2 y la 3 traen la tabla de cada lote; la 4, ninguna.
Las citas son subcadenas literales de su página.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures"
MAXIMOS_LOTE_1 = {"Informe técnico": "30", "Tiempo de respuesta": "5", "Oferta económica": "65"}
CITA_ADELANTE = "ADELANTE SERVICIOS \nINFORMÁTICOS S.L. 28 5 44,54 77,54"
CITA_ASAP = "ASAP GLOBAL SOLUTION S.L. 30 5 65 100"


def paginas() -> list[dict[str, Any]]:
    texto = (FIXTURES / "actas" / "astillero_1611_2026.json").read_text(encoding="utf-8")
    leidas: list[dict[str, Any]] = json.loads(texto)
    return leidas


def fila_del_modelo(
    licitador: str,
    cita: str,
    puntos: list[str],
    total: str,
    *,
    maximos: dict[str, str] = MAXIMOS_LOTE_1,
    pagina: int = 2,
    excluida: bool = False,
) -> dict[str, Any]:
    """Una fila del JSON que devuelve el modelo; ``puntos``, en el orden de ``maximos``."""
    return {
        "licitador": licitador,
        "criterios": [
            {"nombre": nombre, "puntos": p, "maximo": maximo}
            for (nombre, maximo), p in zip(maximos.items(), puntos, strict=True)
        ],
        "total": total,
        "excluida": excluida,
        "cita": cita,
        "pagina": pagina,
        "documento_id": 1,
    }


def adelante_y_asap() -> list[dict[str, Any]]:
    """Dos de los licitadores del lote 1."""
    return [
        fila_del_modelo(
            "ADELANTE SERVICIOS INFORMÁTICOS S.L.", CITA_ADELANTE, ["28", "5", "44,54"], "77,54"
        ),
        fila_del_modelo("ASAP GLOBAL SOLUTION S.L.", CITA_ASAP, ["30", "5", "65"], "100"),
    ]
