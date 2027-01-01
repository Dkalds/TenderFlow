"""F4.4 — cuándo se adjudicará esto, con el margen de error delante.

El lead-time del órgano —la mediana de días entre publicar y adjudicar— se
calcula desde hace meses y se pinta en la ficha del órgano. Nadie lo usaba para
lo único que un comercial pregunta delante de una oportunidad abierta: *¿cuándo
sabré si la gano?* Sin esa fecha no se puede planificar un equipo, y el hueco se
rellenaba a ojo.

Lo que este módulo **no** hace
------------------------------
No predice. Suma a la fecha límite la mediana histórica del órgano y publica
el intervalo p25-p75 junto con la ``n`` que lo sostiene, porque una fecha sola
se lee como un compromiso y esto es una estimación con dispersión conocida. Si
el órgano no llega al mínimo de expedientes, **no hay estimación**: la UI dice
«sin estimación» y no una fecha con un asterisco. Es la misma regla que el
resto del producto — ADR-014, y el mismo criterio que ``n`` mínimo aplica en
los cortes de competencia.

``metodo`` admite ``hito`` (la fecha publicada del procedimiento), pero hoy nadie
lo emite: leer los hitos se descartó (D32, 2026-09) porque ninguna entrada de
PLACSP de la muestra los traía.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from db.repositories.adjudicaciones import LeadTimeOrgano
from shared.dates import fecha_de_plazo
from shared.dto import ExpectedAward

# `ExpectedAward` vive en `shared/dto/` porque es contrato API↔web
# (invariante 5) y `shared` no puede importar de `services`. Aquí sólo
# está la regla que decide si se publica y con qué números.
__all__ = ["estimar_adjudicacion"]


def estimar_adjudicacion(
    fecha_limite: Any,
    stats: LeadTimeOrgano | None,
) -> ExpectedAward | None:
    """Fecha prevista de adjudicación, o ``None`` si no hay base para darla.

    ``stats`` es la entrada de :func:`db.repositories.adjudicaciones.
    lead_time_por_organo` para el órgano de la oportunidad, que ya filtra por
    la ``n`` mínima — de ahí que aquí baste con comprobar que existe.

    Devuelve ``None`` sin fecha límite: el lead-time se cuenta desde la
    publicación, pero lo que el usuario tiene delante es el cierre, y sumar la
    mediana a la fecha de publicación de algo cuyo plazo aún no ha vencido
    daría fechas ya pasadas. Sumarla al cierre sobreestima un poco —el
    lead-time incluye el plazo de presentación— y ese sesgo es conocido,
    conservador y va en la dirección segura: dice «más tarde», nunca «antes».
    """
    limite = fecha_de_plazo(fecha_limite)
    if limite is None or not stats:
        return None
    try:
        n = int(stats["n"])
        p25, p50, p75 = float(stats["p25"]), float(stats["p50"]), float(stats["p75"])
    except (KeyError, TypeError, ValueError):
        return None
    if n <= 0:
        return None

    try:
        return ExpectedAward(
            fecha=limite + timedelta(days=round(p50)),
            p25=limite + timedelta(days=round(p25)),
            p75=limite + timedelta(days=round(p75)),
            n=n,
            metodo="estimacion",
        )
    except OverflowError:
        # Un cierre en el borde del calendario no tiene fecha posterior que dar.
        return None
