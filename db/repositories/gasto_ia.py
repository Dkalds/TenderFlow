"""De quién es cada contador de gasto de IA.

El gasto vive en Redis (``llm/budget.py``) y sus claves solo llevan el id.
"""

from __future__ import annotations

from db.database import connect_read


def nombres_de_cuentas() -> tuple[dict[int, str], dict[int, str]]:
    """Nombre de cada organización y correo de cada usuario, por id.

    Sin los espacios personales: lo que gasta uno ya sale con su dueño. Con las cuentas
    eliminadas: lo que gastaron hoy pasaría por un trabajo automático.

    shortcut: trae todas las cuentas, buscar en Redis quién gastó cuando pasen de unos miles.
    """
    organizaciones: dict[int, str] = {}
    usuarios: dict[int, str] = {}
    with connect_read() as c:
        for es_organizacion, id_, nombre in c.execute(
            "SELECT TRUE, id, name FROM organizations WHERE NOT is_personal "
            "UNION ALL SELECT FALSE, id, COALESCE(email, 'Cuenta eliminada') FROM users"
        ).fetchall():
            (organizaciones if es_organizacion else usuarios)[int(id_)] = str(nombre)
    return organizaciones, usuarios
