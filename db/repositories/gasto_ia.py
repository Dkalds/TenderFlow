"""Cuánto ha gastado la IA cada día y de quién es cada contador.

Lo que ha gastado la plataforma consta en ``gasto_ia_diario``, que ven la API y los
trabajos de GitHub Actions. Quién lo gastó solo está en Redis (``llm/budget.py``), y
sus claves solo llevan el id.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

from db.database import connect, connect_read


def apuntar_y_sumar(gastos: Mapping[date, float], hoy: date) -> tuple[float, float]:
    """Suma ``{día UTC: USD}`` a lo apuntado y devuelve ``(lo de hoy, lo de su mes)``.

    Cada proceso suma su parte a la fila del día: la API y varios trabajos a la vez no
    se pisan. Con ``gastos`` vacío solo lee.
    """
    with connect() if gastos else connect_read() as c:
        if gastos:
            # Por orden de día: dos procesos bloquean las filas en el mismo orden.
            dias = sorted(gastos)
            c.execute(
                "INSERT INTO gasto_ia_diario (dia, usd) "
                "SELECT * FROM unnest(%s::date[], %s::numeric[]) "
                "ON CONFLICT (dia) DO UPDATE SET usd = gasto_ia_diario.usd + EXCLUDED.usd",
                (dias, [gastos[d] for d in dias]),
            )
        del_dia, del_mes = c.execute(
            "SELECT COALESCE(SUM(usd) FILTER (WHERE dia = %s::date), 0), COALESCE(SUM(usd), 0) "
            "FROM gasto_ia_diario WHERE dia >= date_trunc('month', %s::date) "
            "AND dia < date_trunc('month', %s::date) + interval '1 month'",
            (hoy, hoy, hoy),
        ).fetchone()
    return float(del_dia), float(del_mes)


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
