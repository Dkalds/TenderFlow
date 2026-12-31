"""Altas por fuente y día: qué día es flojo de verdad y qué enseña la consola."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

import pytest

from db.repositories.source_health import SourceHealthRepository
from services import altas as servicio
from services.altas import evaluar_altas
from shared.dates import hoy_peninsular
from tests.claves import clave_de_prueba, dueno_de_prueba
from tests.escenarios import sembrar_licitacion

RUTA = "/api/v1/admin/altas"

#: Las altas de PLACSP en producción del 16 de noviembre al 30 de diciembre de 2026;
#: los días que faltan son ceros.
_NOVIEMBRE = {16: 6, 18: 47, 19: 41, 21: 26, 23: 2, 24: 18}
_DICIEMBRE = {1: 92, 2: 4, 12: 151, 14: 19, 23: 289, 24: 123, 25: 21, 26: 2, 27: 1, 29: 119, 30: 43}
_PLACSP = {
    **{date(2026, 11, dia): n for dia, n in _NOVIEMBRE.items()},
    **{date(2026, 12, dia): n for dia, n in _DICIEMBRE.items()},
}


def _por_debajo(altas: dict[date, int], hoy: date, *, con_volumen: bool = True) -> list[int]:
    dias = evaluar_altas(altas, hoy=hoy, con_volumen=con_volumen)
    return [d.dia.day for d in dias if d.por_debajo]


def test_el_paron_de_placsp_de_diciembre_salta_todos_sus_dias() -> None:
    """Del 15 al 22 no entró nada. El 17 y el 18 los tres anteriores también eran cero:
    contra su mediana, a mitad del parón parecerían normales."""
    assert _por_debajo(_PLACSP, date(2026, 12, 22)) == [15, 16, 17, 18, 19, 20, 21]
    assert _por_debajo(_PLACSP, date(2026, 12, 23)) == [16, 17, 18, 19, 20, 21, 22]


def test_recuperada_la_fuente_no_queda_ningun_dia_marcado() -> None:
    assert _por_debajo(_PLACSP, date(2026, 12, 31)) == []


def test_una_fuente_pequena_no_se_marca_nunca() -> None:
    assert _por_debajo(_PLACSP, date(2026, 12, 23), con_volumen=False) == []


def test_hoy_sale_de_momento_y_no_por_debajo() -> None:
    hoy = date(2026, 12, 15)
    # Los cuatro martes de antes dieron 40, 92, 18 y 0.
    *_, ultimo = evaluar_altas({**_PLACSP, date(2026, 12, 8): 40}, hoy=hoy, con_volumen=True)

    assert (ultimo.dia, ultimo.altas, ultimo.en_curso, ultimo.por_debajo) == (hoy, 0, True, False)
    assert ultimo.normal == 29


@pytest.fixture()
def admin(client) -> dict[str, str]:
    servicio._altas.clear()
    clave = clave_de_prueba("ops", scopes="*", user_id=dueno_de_prueba("admin", admin=True))
    return {"X-API-Key": clave}


def _alta(id_externo: str, fuente: str, dia: date, hora: time) -> None:
    momento = datetime.combine(dia, hora, UTC).isoformat()
    sembrar_licitacion(
        id_externo,
        "Contrato",
        fuente=fuente,
        fecha_extraccion_ts=momento,
        primera_extraccion_ts=momento,
    )


def test_la_consola_cuenta_las_altas_del_dia_de_madrid(client, admin) -> None:
    ayer = hoy_peninsular() - timedelta(days=1)
    for semana in range(1, 5):
        for i in range(4):
            _alta(f"P-{semana}-{i}", "placsp", ayer - timedelta(weeks=semana), time(12))
    _alta("P-AYER", "placsp", ayer, time(12))
    # Las 23:30 UTC ya son de hoy en Madrid, en verano y en invierno.
    _alta("P-HOY", "placsp", ayer, time(23, 30))
    repo = SourceHealthRepository()
    for fuente, estado in (("placsp", "success"), ("ted", "disabled")):
        repo.mark_completed(
            source=fuente,
            status=estado,
            fetched=0,
            parsed=0,
            discarded=0,
            errors=0,
            cursor_value=None,
        )

    resp = client.get(RUTA, headers=admin)

    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    fuentes = {f["fuente"]: f for f in cuerpo["fuentes"]}
    de_ayer, de_hoy = fuentes["placsp"]["dias"][-2:]
    assert (de_ayer["altas"], de_ayer["normal"], de_ayer["por_debajo"]) == (1, 4, True)
    assert (de_hoy["altas"], de_hoy["en_curso"]) == (1, True)
    assert cuerpo["dias"] == [d["dia"] for d in fuentes["placsp"]["dias"]]
    # Apagada a propósito o sin rastro: sin días, no a cero.
    assert (fuentes["ted"]["estado"], fuentes["ted"]["dias"]) == ("apagada", [])
    assert (fuentes["pscp"]["estado"], fuentes["pscp"]["dias"]) == ("sin_registro", [])


def test_un_lote_mensual_cuenta_con_su_fuente(tmp_db) -> None:
    """El upsert reescribe ``fuente``: sin esto, relanzar el lote le quita altas a PLACSP."""
    ayer = hoy_peninsular() - timedelta(days=1)
    vigiladas = "placsp_watched_company_awards"
    for fuente in ("placsp", "bulk_202612", f"{vigiladas}_bulk_202612", "ted"):
        _alta(fuente, fuente, ayer, time(12))

    desde = datetime.combine(ayer, time.min, UTC)
    assert sorted(SourceHealthRepository().altas_por_dia(desde)) == [
        ("placsp", ayer, 2),
        (vigiladas, ayer, 1),
        ("ted", ayer, 1),
    ]


def test_quien_no_es_admin_no_ve_las_altas(client) -> None:
    resp = client.get(RUTA, headers={"X-API-Key": clave_de_prueba("curioso", scopes="*")})
    assert resp.status_code == 403
