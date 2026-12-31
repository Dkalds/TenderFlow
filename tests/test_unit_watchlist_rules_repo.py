"""Las reglas de alerta sin BD: el ``UPDATE`` del repositorio y el listado de la ruta.

El ``UPDATE`` se arma con dos piezas que van en el mismo orden: el texto ``SET`` de
``_CAMPOS_SET`` y los valores de ``_valores_set``. Un criterio añadido a una sola escribe
cada valor en la columna de al lado, casi todas ``text``, sin error ninguno.
"""

from __future__ import annotations

from typing import get_type_hints
from unittest.mock import patch

from api.routes import watchlist_rules as ruta
from db.repositories.watchlist_rules import _CAMPOS_SET, _SETS_REGLA, ValoresRegla, _valores_set
from scheduler.watchlist_rules_alerts import _row_to_rule
from services import watchlist_rules


def test_los_valores_del_set_van_en_el_orden_de_sus_columnas() -> None:
    # Cada valor es el nombre de su propia clave: si el orden se cruza, no coinciden.
    valores = ValoresRegla(**{campo: campo for campo in _CAMPOS_SET})  # type: ignore[typeddict-item]  # valores centinela de tipo str a propósito
    assert _valores_set(valores) == _CAMPOS_SET


def test_el_set_cubre_exactamente_las_columnas_editables() -> None:
    assert sorted(_CAMPOS_SET) == sorted(get_type_hints(ValoresRegla))
    assert _SETS_REGLA.count("%s") == len(_CAMPOS_SET)


def _fila(visibility: str, **campos: object) -> dict[str, object]:
    comun = {"id": 1, "nombre": "R", "frequency": "daily", "active": 1, "organization_id": 7}
    return {**comun, "visibility": visibility, **campos}


def test_una_regla_compartida_no_se_lista_como_privada() -> None:
    """La ruta reconstruía la regla sin estos dos campos y servía los defaults."""
    filas = [
        _fila("organization", email="otra@example.test", propia=False, suscrita=True),
        _fila("private", email="yo@example.test", propia=True),
    ]

    with (
        patch.object(ruta, "list_rules_rows", return_value=filas),
        patch.object(ruta, "count_matches_bounded", return_value=[0, 0]),
    ):
        reglas = ruta._rules_with_counts(user_id=3, organization_id=7)

    assert [(r.visibility, r.organization_id) for r in reglas] == [
        ("organization", 7),
        ("private", 7),
    ]
    # El correo solo se devuelve al titular, y el estado de equipo solo en las compartidas.
    assert [r.email for r in reglas] == [None, "yo@example.test"]
    compartida, privada = reglas
    assert compartida.equipo is not None and compartida.equipo.suscrita
    assert privada.equipo is None


def test_dos_reglas_que_solo_difieren_en_una_lista_no_comparten_resultados() -> None:
    """Con la misma huella, la segunda enseñaba los expedientes de la primera."""
    regla, clave = watchlist_rules.WatchlistRule, watchlist_rules.clave_predicado_regla
    for lista in (
        "cpvs",
        "ccaas",
        "provincias",
        "tecnologias",
        "excluir_cpvs",
        "excluir_organos",
    ):
        assert clave(regla(**{lista: ["a", "b"]})) != clave(regla(**{lista: ["a", "c"]})), lista
    assert clave(regla(cpv="72")) == clave(regla(cpvs=["72"]))


def test_el_feed_agenda_y_job_no_comparten_perfil_entre_ambitos() -> None:
    filas = [_fila(v, banda_min="Tibia", user_id=3) for v in ("private", "organization")]
    with patch.object(watchlist_rules, "filas_de_reglas", return_value=filas):
        privada, equipo = watchlist_rules.list_rules(3, 7)
    clave = watchlist_rules.clave_predicado_regla
    assert clave(privada) != clave(equipo)
    assert "user_id" not in privada.model_dump()

    with (
        patch.object(watchlist_rules, "ids_que_casan", return_value=["EXP"]),
        patch("services.analytics.scoring.get_scoring") as scorer,
    ):
        for regla in (privada, equipo, *map(_row_to_rule, filas)):
            watchlist_rules.predicado_de_regla(regla)
    assert [c.kwargs for c in scorer.call_args_list] == [
        {"organization_id": 7, "user_id": 3},
        {"organization_id": 7, "user_id": None},
    ] * 2
