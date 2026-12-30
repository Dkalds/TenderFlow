"""La watchlist sin BD: qué casa, qué evento emite, el correo inmediato y el feed Atom."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import nullcontext
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.repositories.watchlist import WatchlistRepository
from db.watchlist import matches_licitacion
from scheduler import watchlist_alerts
from services.watchlist import generate_atom_feed, store_pending_digest
from services.watchlist_rules import WatchlistRule
from shared.user_key import user_key


@pytest.mark.parametrize(
    ("entrada", "casa", "no_casa"),
    [
        ({}, {"cpv": "72267100-0"}, {"cpv": "48700000-0"}),
        ({"keyword": "SAP"}, {"titulo": "Mantenimiento del sistema sap"}, {"titulo": "oracle"}),
        ({"min_importe": 100000.0}, {"importe": 200000}, {"importe": 50000}),
        ({"ccaa": "Cataluña"}, {"ccaa": "Cataluña"}, {"ccaa": "Madrid"}),
    ],
    ids=["cpv", "keyword", "importe", "ccaa"],
)
def test_matches_licitacion(
    entrada: dict[str, Any], casa: dict[str, Any], no_casa: dict[str, Any]
) -> None:
    entrada = {"cpv_prefix": "72", **entrada}
    assert matches_licitacion(entrada, {"cpv": "72000000", **casa})
    assert not matches_licitacion(entrada, {"cpv": "72000000", **no_casa})


@pytest.mark.parametrize(
    ("password", "semilla"), [("test_secret", b"test_secret"), ("", b"MYHOST")]
)
def test_la_clave_de_instancia_sale_de_la_configuracion(
    monkeypatch: pytest.MonkeyPatch, password: str, semilla: bytes
) -> None:
    monkeypatch.setenv("DASHBOARD_PASSWORD", password)
    monkeypatch.setenv("COMPUTERNAME", "MYHOST")
    assert user_key() == hashlib.sha256(semilla).hexdigest()[:16]


def test_el_cuerpo_del_correo_dice_los_filtros_y_recorta_a_diez() -> None:
    entrada = {"cpv_prefix": "48", "keyword": "SAP", "min_importe": 50000.0, "ccaa": "AND"}
    lics = [
        {"titulo": f"Lic {i}", "organo_contratacion": "Junta", "importe": 100000.0}
        for i in range(15)
    ]
    lics[0]["importe"] = None

    cuerpo = watchlist_alerts._build_body([(entrada, lics)])

    assert "Se han encontrado 15 licitación(es)" in cuerpo
    assert "keyword: SAP" in cuerpo
    assert "50.000" in cuerpo
    assert "CCAA: AND" in cuerpo
    assert "Junta | —" in cuerpo
    assert "5 más" in cuerpo


@pytest.fixture
def instancia() -> Iterator[MagicMock]:
    """Lo que ``watchlist_alerts`` lee, escribe o envía, en un solo doble; ``candidatas``
    es la consulta del repositorio."""
    doble = MagicMock()
    nombres = ("list_entries_por_clave", "update_last_notified", "append_domain_event", "notify")
    dobles = {n: getattr(doble, n) for n in nombres}
    with patch.multiple(watchlist_alerts, query_licitaciones_batch=doble.candidatas, **dobles):
        yield doble


def _entrada(entry_id: int, **campos: Any) -> dict[str, Any]:
    return {"id": entry_id, "cpv_prefix": "48", "email": "test@example.com", **campos}


_LIC = {"id_externo": "LIC-001", "titulo": "Sistema SAP", "cpv": "48000000"}


@pytest.mark.parametrize(
    ("entradas", "candidatas", "marcadas"),
    [
        ([], {}, []),
        # Aunque tenga coincidencias: sin correo no hay a quién avisar.
        ([_entrada(1, email=None)], {1: [_LIC]}, [1]),
        ([_entrada(3)], {}, [3]),
    ],
    ids=["watchlist_vacia", "sin_correo", "sin_coincidencias"],
)
def test_sin_a_quien_o_sin_que_avisar_no_hay_evento(
    instancia: MagicMock,
    entradas: list[dict[str, Any]],
    candidatas: dict[int, list[dict[str, Any]]],
    marcadas: list[int],
) -> None:
    instancia.list_entries_por_clave.return_value = entradas
    instancia.candidatas.return_value = candidatas

    assert watchlist_alerts.check_and_notify() == 0

    instancia.append_domain_event.assert_not_called()
    instancia.notify.assert_not_called()
    assert [c.args[0] for c in instancia.update_last_notified.call_args_list] == marcadas


def test_check_and_notify_with_matches_emite_el_evento(instancia: MagicMock) -> None:
    """El correo y el webhook los reparte el despachador; aquí sale el evento."""
    entrada = _entrada(2, keyword="SAP", frequency="immediate")
    instancia.list_entries_por_clave.return_value = [entrada]
    instancia.candidatas.return_value = {2: [_LIC]}

    assert watchlist_alerts.check_and_notify() == 1

    assert instancia.candidatas.call_args.args[0] == [entrada]
    instancia.notify.assert_not_called()
    instancia.update_last_notified.assert_called_once()
    evento = instancia.append_domain_event.call_args
    assert evento.args[0] == "watchlist_match"
    assert evento.kwargs.get("organization_id") is None
    # Entero: el correo no queda en `domain_events`, lo lee el despachador al repartir.
    assert evento.args[3] == {
        "total_matches": 1,
        "entries": [{"entry_id": 2, "cpv_prefix": "48", "keyword": "SAP", "matches": ["LIC-001"]}],
    }


def test_inmediatas_y_digest_van_en_eventos_separados_y_un_fallo_no_frena_al_otro(
    instancia: MagicMock,
) -> None:
    """El webhook sale solo con lo inmediato, así que cada modo es su evento.

    Si escribir uno falla, su ventana no se mueve y el otro sale igual.
    """
    instancia.list_entries_por_clave.return_value = [
        _entrada(1, frequency="immediate"),
        _entrada(2, frequency="daily"),
    ]
    instancia.candidatas.return_value = {1: [_LIC], 2: [_LIC]}
    instancia.append_domain_event.side_effect = [RuntimeError("outbox no disponible"), 1]

    assert watchlist_alerts.check_and_notify() == 1

    emitidos = [c.args[3]["entries"] for c in instancia.append_domain_event.call_args_list]
    assert [[e["entry_id"] for e in entradas] for entradas in emitidos] == [[1], [2]]
    assert [c.args[0] for c in instancia.update_last_notified.call_args_list] == [2]


def test_send_pending_digests_invalid_frequency() -> None:
    with pytest.raises(ValueError, match="hourly"):
        watchlist_alerts.send_pending_digests("hourly")


@pytest.mark.parametrize(("ids", "conexiones"), [(["L1", "L2"], 1), ([], 0)])
def test_store_pending_digests_usa_una_sola_conexion(ids: list[str], conexiones: int) -> None:
    """El job de reglas encola todas las coincidencias de una regla de una vez."""
    with patch("db.repositories.watchlist.connect") as connect:
        assert WatchlistRepository().store_pending_digests(
            user_key="k",
            recipient="a@example.test",
            entry_id=7,
            licitacion_ids=ids,
            frequency="daily",
            matched_at="2026-01-01",
        )

    assert connect.call_count == conexiones
    escrituras = connect.return_value.__enter__.return_value.executemany.call_args_list
    assert [[fila[4] for fila in c.args[1]] for c in escrituras] == [ids] * conexiones


def test_store_pending_digest_lleva_cada_dato_a_su_columna_y_dice_si_falla() -> None:
    """La fachada que usa el despachador: con dos datos cruzados, el resumen va a otro buzón."""
    datos = ("uk", "a@example.test", 7, "L1", "daily", "2026-01-01")
    with patch("db.repositories.watchlist.connect") as connect:
        assert store_pending_digest(*datos, user_id=3) is True
        (escritura,) = connect.return_value.__enter__.return_value.executemany.call_args_list
        connect.side_effect = RuntimeError("sin BD")
        assert store_pending_digest(*datos) is False

    assert escritura.args[1] == [("uk", 3, "a@example.test", 7, "L1", "daily", "2026-01-01")]


def test_generate_atom_feed_empty_watchlist_returns_valid_xml() -> None:
    with patch("services.watchlist_rules.list_rules", return_value=[]):
        xml = generate_atom_feed(7)

    assert '<?xml version="1.0"' in xml
    assert "<feed" in xml
    assert "<id>urn:watchlist:7</id>" in xml
    assert "<entry>" not in xml
    assert "sin alertas activas" in xml


def test_generate_atom_feed_with_licitaciones_returns_entries() -> None:
    """Lista lo que casa cada regla activa, sin repetir expedientes."""
    lic = {**_LIC, "titulo": "SAP S/4HANA", "url": "https://example.com/lic-001"}
    reglas = [
        WatchlistRule(id=1, cpv="7221"),
        WatchlistRule(id=2, cpv="72"),
        WatchlistRule(id=3, cpv="45", active=False),
    ]
    with (
        patch("services.watchlist_rules.list_rules", return_value=reglas),
        patch("services.watchlist_rules.list_matches", return_value=[lic]) as consulta,
        patch("db.connection.lecturas_agrupadas", nullcontext),
    ):
        xml = generate_atom_feed(7)

    assert xml.count("<entry>") == 1, "dos reglas que casan lo mismo no lo duplican"
    assert "LIC-001" in xml
    assert "SAP S/4HANA" in xml
    assert '<link href="https://example.com/lic-001"/>' in xml
    consultadas = [c.args[0].id for c in consulta.call_args_list]
    assert consultadas == [1, 2], "una regla pausada no alimenta el feed"
