"""Un lote de eventos de contrato corre en una sola transacción, abierta en ``db/``.

Con un ``connect`` falso se comprueba que la misma conexión llega a la lectura y a
la escritura, y que el cursor solo avanza si la transacción terminó bien.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

import pytest

from services import contract_events

if TYPE_CHECKING:
    from collections.abc import Iterator

_FILA = {
    "id": 11,
    "id_externo": "EXP-1",
    "captured_at": "2026-11-01T10:00:00",
    "snapshot_json": json.dumps({"importe": 100.0}),
    "changed_fields": "importe",
    "admite_empresas": False,
}


class _Lote:
    """``connect`` falso y las funciones de ``db/`` del lote, anotando con qué conexión se llaman."""

    def __init__(self) -> None:
        self.conexiones: list[object] = []
        self.salidas: list[BaseException | None] = []
        self.usadas: list[tuple[str, object]] = []
        self.cursores: list[str] = []

    @contextmanager
    def connect(self) -> Iterator[object]:
        conn = object()
        self.conexiones.append(conn)
        try:
            yield conn
        except BaseException as exc:
            self.salidas.append(exc)
            raise
        self.salidas.append(None)


@pytest.fixture()
def lote(monkeypatch: pytest.MonkeyPatch) -> _Lote:
    falso = _Lote()
    monkeypatch.setattr("db.connection.connect", falso.connect)
    monkeypatch.setattr(contract_events, "get_cursor", lambda _source: {"last_entry_id": "10"})
    monkeypatch.setattr(
        contract_events,
        "set_cursor",
        lambda _source, *, last_entry_id: falso.cursores.append(last_entry_id),
    )
    monkeypatch.setattr(contract_events, "seguidores_de_licitaciones", lambda _ids: {})

    def _historial(conn: object, after_id: int, limit: int) -> list[dict[str, Any]]:
        falso.usadas.append(("historial", conn))
        return [_FILA] if after_id == 10 else []

    def _post_lote(conn: object, _ultimos: dict[str, int]) -> dict[str, dict[str, Any]]:
        falso.usadas.append(("post_lote", conn))
        return {}

    def _estados(conn: object, ids: list[str]) -> dict[str, dict[str, Any]]:
        falso.usadas.append(("estado", conn))
        return {i: {"importe": 150.0} for i in ids}

    monkeypatch.setattr(contract_events, "historial_pendiente", _historial)
    monkeypatch.setattr(contract_events, "siguientes_snapshots_post_lote", _post_lote)
    monkeypatch.setattr(contract_events, "estados_actuales", _estados)
    return falso


def test_el_lote_usa_una_transaccion_y_avanza_el_cursor_al_final(
    lote: _Lote, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        contract_events,
        "insertar_eventos",
        lambda conn, eventos: lote.usadas.extend((ev["tipo"], conn) for ev in eventos),
    )

    assert contract_events.derive_new_events() == 1

    assert len(lote.conexiones) == 1
    assert lote.salidas == [None]
    assert [nombre for nombre, _ in lote.usadas] == [
        "historial",
        "post_lote",
        "estado",
        "modificacion",
    ]
    assert {conn for _, conn in lote.usadas} == {lote.conexiones[0]}
    assert lote.cursores == ["11"]


def test_un_fallo_a_mitad_revierte_y_no_mueve_el_cursor(
    lote: _Lote, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _falla(_conn: object, _eventos: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(contract_events, "insertar_eventos", _falla)

    with pytest.raises(RuntimeError, match="boom"):
        contract_events.derive_new_events()

    assert len(lote.salidas) == 1
    assert isinstance(lote.salidas[0], RuntimeError)
    assert lote.cursores == []


@pytest.mark.parametrize("pieza", ["values_equal", "clasificar_cambio", "_classify"])
def test_un_expediente_que_no_se_puede_clasificar_no_atasca_el_lote(
    lote: _Lote, monkeypatch: pytest.MonkeyPatch, pieza: str
) -> None:
    """Quien lo sigue recibe el aviso genérico y los demás expedientes, el suyo."""
    filas = [
        _FILA | {"id": 11, "id_externo": "ILEGIBLE", "snapshot_json": '{"importe": 666.0}'},
        _FILA | {"id": 12, "id_externo": "SANO"},
    ]
    monkeypatch.setattr(
        contract_events, "historial_pendiente", lambda _c, tras, _n: filas if tras == 10 else []
    )
    monkeypatch.setattr(
        contract_events,
        "seguidores_de_licitaciones",
        lambda ids: {
            i: [{"organization_id": n, "user_id": n, "privado": False}]
            for n, i in enumerate(sorted(ids), 1)
        },
    )
    avisos: dict[str, dict[str, Any]] = {}
    monkeypatch.setattr(
        contract_events,
        "append_domain_event",
        lambda _tipo, lic, _agregado, payload, **_: avisos.update({lic: payload}),
    )
    derivados: list[str] = []
    monkeypatch.setattr(
        contract_events,
        "insertar_eventos",
        lambda _conn, eventos: derivados.extend(ev["licitacion_id"] for ev in eventos),
    )
    original = getattr(contract_events, pieza)

    def _falla_con_uno(*args: Any, **kwargs: Any) -> Any:
        if 666.0 in args or {"importe": 666.0} in args:
            raise RuntimeError("no se sabe leer")
        return original(*args, **kwargs)

    monkeypatch.setattr(contract_events, pieza, _falla_con_uno)

    contract_events.derive_new_events()

    assert lote.cursores == ["12"]
    assert avisos.keys() == {"ILEGIBLE", "SANO"}
    assert avisos["ILEGIBLE"]["changed_fields"] == ["importe"]
    assert avisos["SANO"]["subtipo"] == "importe_corregido"
    if pieza == "clasificar_cambio":
        generico = avisos["ILEGIBLE"]
        assert (generico["subtipo"], generico["aviso_detalle"]) == ("cambio", "importe")
        assert derivados == ["ILEGIBLE", "SANO"]
    else:
        assert derivados == ["SANO"]


def test_un_aviso_que_la_base_rechaza_revierte_el_lote(
    lote: _Lote, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Seguir con la transacción rota perdería los avisos de los demás sin decirlo."""
    monkeypatch.setattr(
        contract_events,
        "seguidores_de_licitaciones",
        lambda ids: {i: [{"organization_id": 1, "user_id": 1, "privado": False}] for i in ids},
    )

    def _rechaza(*_: object, **__: object) -> None:
        raise RuntimeError("la base lo rechaza")

    monkeypatch.setattr(contract_events, "append_domain_event", _rechaza)

    with pytest.raises(RuntimeError, match="la base lo rechaza"):
        contract_events.derive_new_events()

    assert lote.cursores == []


def test_sin_historial_pendiente_no_toca_el_cursor(
    lote: _Lote, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(contract_events, "get_cursor", lambda _source: {"last_entry_id": "99"})

    assert contract_events.derive_new_events() == 0
    assert lote.cursores == []
