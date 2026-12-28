"""Lectura desde `follows` detrás de `FOLLOWS_LECTURA` (ADR-031 §B fase 2).

Sin BD: se espía el SQL que cada lectura manda a la conexión con el flag apagado
y encendido. Que las dos lecturas devuelvan lo mismo, claves incluidas, está en
``tests/test_follows_lectura_integration.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import MagicMock

import pytest

import db.radar_dismissals as radar_dismissals
import db.repositories.follows as follows
import db.repositories.watchlist as watchlist
import db.watchlist_empresas as watchlist_empresas
from config import settings
from config.settings import Settings

_Leer = Callable[[bool], list[str]]


@pytest.fixture()
def leer(monkeypatch: pytest.MonkeyPatch) -> _Leer:
    """``leer(flag)``: el SQL de favoritos, empresas, detalle e ids de descartes."""
    conexion = MagicMock()
    ejecutar = conexion.__enter__.return_value.execute
    ejecutar.return_value = MagicMock(description=[("x",)], fetchall=list)
    for modulo in (follows, radar_dismissals, watchlist):
        monkeypatch.setattr(modulo, "connect_read", lambda: conexion)
    monkeypatch.setattr(watchlist_empresas, "connect", lambda: conexion)

    def _leer(flag: bool) -> list[str]:
        monkeypatch.setattr(settings, "FOLLOWS_LECTURA", flag, raising=False)
        ejecutar.reset_mock()
        watchlist.WatchlistRepository().list_items(3, 7)
        watchlist_empresas.list_entries(3, 7)
        radar_dismissals.list_detalle(user_id=3)
        radar_dismissals.list_ids(user_id=3)
        return [llamada.args[0] for llamada in ejecutar.call_args_list]

    return _leer


def test_el_flag_nace_apagado() -> None:
    assert Settings.model_fields["FOLLOWS_LECTURA"].default is False


def test_apagado_cada_pantalla_lee_de_su_tabla(leer: _Leer) -> None:
    """Apagarlo después de encendido vuelve al origen sin reiniciar el proceso."""
    leer(True)
    favoritos, empresas, detalle, ids = sentencias = leer(False)
    assert "FROM watchlist_items wi" in favoritos
    assert "FROM watchlist_empresas w" in empresas
    assert "FROM radar_dismissals" in detalle
    assert "FROM radar_dismissals" in ids
    assert not any("follows" in s for s in sentencias)


def test_encendido_la_pertenencia_sale_de_follows(leer: _Leer) -> None:
    favoritos, empresas, detalle, ids = sentencias = leer(True)
    for sql in sentencias:
        assert "FROM follows f" in sql
        # La identidad dual, sobre la fila de `follows`: la clave legada la
        # calcula la base desde el id, nadie la pasa.
        assert "f.user_id = %s OR (f.user_id IS NULL AND f.user_key = clave_legada" in sql

    assert "f.target_type = 'licitacion' AND f.kind = 'seguir'" in favoritos
    assert "LEFT JOIN watchlist_items wi" in favoritos
    assert "f.organization_id = %s AND (f.visibility = 'organization'" in favoritos

    assert "f.target_type = 'empresa' AND f.kind = 'seguir'" in empresas
    assert "LEFT JOIN watchlist_empresas w" in empresas
    assert "f.organization_id = %s" in empresas

    for sql in (detalle, ids):
        assert "f.kind = 'descartar'" in sql
        # La vigencia la decide `follows.hasta`, no la tabla de origen.
        assert "(f.hasta IS NULL OR f.hasta > now())" in sql
        assert "LEFT JOIN LATERAL" in sql
