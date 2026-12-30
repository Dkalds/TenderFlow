"""El listado de reglas dice cuáles están compartidas con la organización."""

from __future__ import annotations

from unittest.mock import patch

from api.routes import watchlist_rules as ruta
from scheduler.watchlist_rules_alerts import _row_to_rule
from services import watchlist_rules as reglas


def _fila(rule_id: int, visibility: str) -> dict[str, object]:
    return {
        "id": rule_id,
        "nombre": f"Regla {rule_id}",
        "frequency": "daily",
        "active": 1,
        "organization_id": 7,
        "visibility": visibility,
        "email": None,
    }


def test_una_regla_compartida_no_se_lista_como_privada() -> None:
    """La ruta reconstruía la regla sin estos dos campos y servía los defaults."""
    filas = [_fila(1, "organization"), _fila(2, "private")]
    filas[0].update(email="otra@example.test", propia=False, suscrita=True)
    filas[1].update(email="yo@example.test", propia=True)

    with (
        patch.object(ruta, "list_rules_rows", return_value=filas),
        patch.object(ruta, "count_matches_bounded", return_value=[0, 0]),
    ):
        reglas = ruta._rules_with_counts(user_id=3, organization_id=7)

    assert [r.visibility for r in reglas] == ["organization", "private"]
    assert [r.organization_id for r in reglas] == [7, 7]
    assert [r.email for r in reglas] == [None, "yo@example.test"]
    assert reglas[0].equipo is not None and reglas[0].equipo.suscrita
    assert reglas[1].equipo is None


def test_el_feed_agenda_y_job_no_comparten_perfil_entre_ambitos() -> None:
    filas = [_fila(1, "private"), _fila(2, "organization")]
    for fila in filas:
        fila.update(banda_min="Tibia", user_id=3)
    with patch.object(reglas, "filas_de_reglas", return_value=filas):
        privada, equipo = reglas.list_rules(3, 7)
    assert reglas.clave_predicado_regla(privada) != reglas.clave_predicado_regla(equipo)
    assert "user_id" not in privada.model_dump()
    with (
        patch.object(reglas, "ids_que_casan", return_value=["EXP"]),
        patch("services.analytics.scoring.get_scoring") as scorer,
    ):
        for regla in (privada, equipo, *map(_row_to_rule, filas)):
            reglas.predicado_de_regla(regla)
    assert [c.kwargs for c in scorer.call_args_list] == [
        {"organization_id": 7, "user_id": 3},
        {"organization_id": 7, "user_id": None},
    ] * 2
