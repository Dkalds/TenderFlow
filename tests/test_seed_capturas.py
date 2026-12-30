"""La escena de las capturas enseña el Radar entero, y solo se siembra en local."""

from __future__ import annotations

import pytest

from scripts import seed_capturas, seed_dev


@pytest.mark.parametrize(
    ("entorno", "dsn"),
    [
        ("prod", "postgresql://u@localhost:5432/tf"),
        ("dev", ""),
        ("dev", "postgresql://u@db.example.com:5432/tf"),
        ("dev", "postgresql://u@localhost:5432/tf?host=db.example.com"),
        ("dev", "postgresql://u@localhost:5432/tf?hostaddr=203.0.113.7"),
        ("dev", "postgresql://u@localhost,db.example.com/tf"),
        ("dev", "postgresql://u@localhost:5432/tf?service=otra"),
    ],
)
def test_se_niega_fuera_del_postgres_local_de_desarrollo(entorno, dsn):
    with pytest.raises(SystemExit, match="solo se siembra"):
        seed_capturas.comprobar_base_local(entorno, dsn)


def test_se_niega_si_el_entorno_desvia_la_conexion(monkeypatch):
    monkeypatch.setenv("PGHOSTADDR", "203.0.113.7")
    with pytest.raises(SystemExit, match="solo se siembra"):
        seed_capturas.comprobar_base_local("dev", "postgresql://u@localhost:5432/tf")


def test_admite_el_postgres_local(monkeypatch):
    monkeypatch.delenv("PGHOSTADDR", raising=False)
    seed_capturas.comprobar_base_local("dev", "postgresql://u@localhost:5432/tf")


def test_la_escena_deja_el_radar_sin_avisos_y_con_la_rampa_de_bandas(tmp_db):
    """Lo que la portada enseña, contra el scoring de verdad y sembrado dos veces."""
    from db.repositories.organizations import OrganizationRepository
    from services.analytics.scoring import ScoringFilters, get_scoring
    from services.analytics.scoring_signals import clear_scoring_signals_cache

    seed_dev.step_licitaciones()
    seed_dev.step_adjudicaciones()
    usuario, _ = seed_dev.step_usuario_demo()
    seed_dev.step_predicciones([str(d["id_externo"]) for d in seed_dev._SAMPLE_LICITACIONES])
    abiertas = seed_capturas.sembrar()
    assert seed_capturas.sembrar() == abiertas

    clear_scoring_signals_cache()
    organizacion = OrganizationRepository().ensure_personal_organization(usuario)
    radar = get_scoring(ScoringFilters(limit=24), organizacion["id"], user_id=usuario)

    assert radar.total_scored == abiertas
    assert radar.signals is not None
    assert radar.signals.competencia == radar.signals.margen == "ok"
    assert radar.signals.percentiles_fuente == "universo_vivo"
    assert radar.signals.afinidad_origen == "perfil"
    assert [o.id_externo for o in radar.opportunities if o.risk_flags] == []

    primera = radar.opportunities[0]
    assert primera.titulo == seed_capturas._DESTACADAS[0][0]
    assert primera.pesos == {
        "importe": 20,
        "plazo": 15,
        "competencia": 20,
        "margen": 20,
        "afinidad": 15,
        "senal_tecnica": 10,
    }
    # Las filas que caben en la captura: de más a menos, y no todas buenas.
    bandas = [o.band for o in radar.opportunities[:10]]
    assert 2 <= bandas.count("Caliente") <= 3
    assert bandas.count("Atractiva") >= 2
    assert bandas[-1] == "Tibia"
