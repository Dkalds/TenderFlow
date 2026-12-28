"""Tests unitarios sin BD ni red para los fixes y descomposiciones de db/services.

Cubre:
- ``services.contract_events.derive_new_events`` con cadena ``PUB -> ADJ -> RES``
  partida en dos lotes (sin perder el estado intermedio ``ADJ``).
- ``services.memoria_organizacion.marcar_agotado`` cuando el adjunto ya pasó a
  ``ready``/``indexed``: no sobrescribe a ``error`` ni borra fragmentos.
- ``services.contract_events._classify`` descompuesto (estado, importe, duración).
- ``services.pursuits_reglas._normalize_and_validate_update`` (normalización,
  transiciones de estado y validaciones de cierre).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

import pytest

from db.contrato_eventos import EventoContratoPendiente
from db.repositories.pursuit_attachments import PursuitAttachmentsRepository
from services import contract_events, jobs
from services import memoria_organizacion as memoria
from services import pursuits_reglas as pursuits_svc

# ── 1. derive_new_events: cadena PUB -> ADJ -> RES en dos lotes ─────────────


class _FakeConn:
    """Conexión mínima para ``en_transaccion`` sin Postgres."""


def test_derive_new_events_cadena_pub_adj_res_en_dos_lotes_no_pierde_adj(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Partir ``PUB -> ADJ -> RES`` en dos lotes emite ``adjudicacion`` y ``formalizacion``."""
    historial = [
        {
            "id": 101,
            "id_externo": "EXP-CADENA",
            "captured_at": "2026-11-01T10:00:00+00:00",
            "snapshot_json": json.dumps({"estado": "PUB", "titulo": "Servicio SAP"}),
            "changed_fields": "estado",
        },
        {
            "id": 102,
            "id_externo": "EXP-CADENA",
            "captured_at": "2026-11-02T12:00:00+00:00",
            "snapshot_json": json.dumps({"estado": "ADJ", "titulo": "Servicio SAP"}),
            "changed_fields": "estado",
        },
    ]
    estado_actual_bd = {"EXP-CADENA": {"estado": "RES", "titulo": "Servicio SAP"}}

    cursor_actual: dict[str, str] = {"last_entry_id": "0"}
    eventos_guardados: list[EventoContratoPendiente] = []
    llamadas_post_lote: list[dict[str, int]] = []
    llamadas_actuales: list[list[str]] = []

    @contextmanager
    def _fake_connect() -> Iterator[_FakeConn]:
        yield _FakeConn()

    def _fake_historial(_conn: object, after_id: int, limit: int) -> list[dict[str, Any]]:
        pendientes = [fila for fila in historial if int(fila["id"]) > after_id]
        return pendientes[:limit]

    def _fake_post_lote(_conn: object, ultimos: dict[str, int]) -> dict[str, dict[str, object]]:
        llamadas_post_lote.append(dict(ultimos))
        resultado: dict[str, dict[str, object]] = {}
        for ext_id, max_id in ultimos.items():
            siguientes = [
                fila
                for fila in historial
                if fila["id_externo"] == ext_id and int(fila["id"]) > max_id
            ]
            if siguientes:
                resultado[ext_id] = json.loads(str(siguientes[0]["snapshot_json"]))
        return resultado

    def _fake_estados_actuales(_conn: object, ids: list[str]) -> dict[str, dict[str, object]]:
        llamadas_actuales.append(list(ids))
        return {i: estado_actual_bd[i] for i in ids if i in estado_actual_bd}

    monkeypatch.setattr("db.contrato_eventos.connect", _fake_connect)
    monkeypatch.setattr(contract_events, "get_cursor", lambda _source: dict(cursor_actual))
    monkeypatch.setattr(
        contract_events,
        "set_cursor",
        lambda _source, *, last_entry_id: cursor_actual.update({"last_entry_id": last_entry_id}),
    )
    monkeypatch.setattr(contract_events, "seguidores_de_licitaciones", lambda _ids: {})
    monkeypatch.setattr(
        contract_events,
        "contar_historial_pendiente",
        lambda after_id: sum(int(fila["id"]) > after_id for fila in historial),
    )
    monkeypatch.setattr(contract_events, "historial_pendiente", _fake_historial)
    monkeypatch.setattr(contract_events, "siguientes_snapshots_post_lote", _fake_post_lote)
    monkeypatch.setattr(contract_events, "estados_actuales", _fake_estados_actuales)
    monkeypatch.setattr(
        contract_events,
        "insertar_eventos",
        lambda _conn, eventos: eventos_guardados.extend(eventos),
    )

    # Lote 1: procesa solo id=101 (PUB -> ADJ) usando el snapshot post-lote id=102.
    assert contract_events.derive_new_events(batch_size=1, presupuesto_s=0) == 1
    assert cursor_actual["last_entry_id"] == "101"
    assert llamadas_post_lote == [{"EXP-CADENA": 101}]
    assert llamadas_actuales == []

    # Lote 2: procesa id=102 (ADJ -> RES) cayendo al estado actual.
    assert contract_events.derive_new_events(batch_size=1) == 1
    assert cursor_actual["last_entry_id"] == "102"
    assert llamadas_post_lote == [{"EXP-CADENA": 101}, {"EXP-CADENA": 102}]
    assert llamadas_actuales == [["EXP-CADENA"]]

    # Lote 3: sin filas pendientes, no inserta ni altera el cursor.
    assert contract_events.derive_new_events(batch_size=1) == 0
    assert cursor_actual["last_entry_id"] == "102"

    assert [
        (ev["history_id"], ev["tipo"], ev["valor_antes"], ev["valor_despues"])
        for ev in eventos_guardados
    ] == [
        (101, "adjudicacion", "PUB", "ADJ"),
        (102, "formalizacion", "ADJ", "RES"),
    ]


# ── 2. marcar_agotado: protección frente a ready / indexed ──────────────────


class _FakeResult:
    def __init__(self, row: tuple[Any, ...] | None = None) -> None:
        self._row = row

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._row


class _FakeAttachmentsConn:
    """Simula la tabla ``pursuit_attachments`` y ``pursuit_attachment_chunks`` en memoria."""

    def __init__(self, *, index_status: str, indexable: bool = True) -> None:
        self.row: dict[str, Any] = {
            "id": 11,
            "organization_id": 7,
            "indexable": indexable,
            "deleted_at": None,
            "index_status": index_status,
            "index_error": None,
        }
        self.chunks: list[tuple[int, str]] = [(0, "Fragmento 1"), (1, "Fragmento 2")]
        self.sql_log: list[str] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _FakeResult:
        self.sql_log.append(sql)
        if "UPDATE pursuit_attachments" in sql and "index_status = 'pending'" in sql:
            estado, error, att_id, org_id, solo_si_pendiente = params
            if (
                self.row["id"] == att_id
                and self.row["organization_id"] == org_id
                and self.row["indexable"]
                and self.row["deleted_at"] is None
                and (not solo_si_pendiente or self.row["index_status"] == "pending")
            ):
                self.row["index_status"] = estado
                self.row["index_error"] = error
                return _FakeResult((att_id,))
            return _FakeResult(None)
        if "DELETE FROM pursuit_attachment_chunks" in sql:
            self.chunks.clear()
            return _FakeResult(None)
        raise AssertionError(f"SQL inesperado en test unitario: {sql}")


@pytest.mark.parametrize("estado_final", ["ready", "indexed"])
def test_marcar_agotado_no_sobrescribe_ni_borra_fragmentos_si_ya_esta_listo(
    monkeypatch: pytest.MonkeyPatch, estado_final: str
) -> None:
    """Con el repositorio real y conexión falsa, la guarda atómica respeta ``ready``/``indexed``."""
    fake_conn = _FakeAttachmentsConn(index_status=estado_final)

    @contextmanager
    def _fake_connect() -> Iterator[_FakeAttachmentsConn]:
        yield fake_conn

    monkeypatch.setattr("db.repositories.pursuit_attachments.connect", _fake_connect)
    monkeypatch.setattr(jobs, "job_activo", lambda *_a, **_kw: None)
    monkeypatch.setattr(memoria, "_repo", lambda: PursuitAttachmentsRepository())

    marcado = memoria.marcar_agotado(11, 7)

    assert marcado is False
    assert fake_conn.row["index_status"] == estado_final
    assert fake_conn.row["index_error"] is None
    assert len(fake_conn.chunks) == 2
    assert all("DELETE FROM pursuit_attachment_chunks" not in sql for sql in fake_conn.sql_log)


def test_marcar_agotado_si_marca_error_y_borra_fragmentos_cuando_sigue_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Control positivo: en ``pending`` sí transiciona a ``error`` y limpia fragmentos."""
    fake_conn = _FakeAttachmentsConn(index_status="pending")

    @contextmanager
    def _fake_connect() -> Iterator[_FakeAttachmentsConn]:
        yield fake_conn

    monkeypatch.setattr("db.repositories.pursuit_attachments.connect", _fake_connect)
    monkeypatch.setattr(jobs, "job_activo", lambda *_a, **_kw: None)
    monkeypatch.setattr(memoria, "_repo", lambda: PursuitAttachmentsRepository())

    marcado = memoria.marcar_agotado(11, 7)

    assert marcado is True
    assert fake_conn.row["index_status"] == "error"
    assert fake_conn.row["index_error"] is not None
    assert fake_conn.chunks == []


def test_marcar_agotado_doble_ligero_en_ready_no_invoca_marcar_sin_texto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``marcar_agotado`` delega con ``solo_si_pendiente=True`` y respeta ``False`` en ``ready``."""

    class _RepoLigero:
        def __init__(self) -> None:
            self.llamadas: list[tuple[str, str, bool]] = []

        def marcar_sin_texto(
            self,
            attachment_id: int,
            *,
            organization_id: int,
            estado: str,
            error: str,
            solo_si_pendiente: bool = False,
        ) -> bool:
            self.llamadas.append((estado, error, solo_si_pendiente))
            return False

    repo = _RepoLigero()
    monkeypatch.setattr(jobs, "job_activo", lambda *_a, **_kw: None)
    monkeypatch.setattr(memoria, "_repo", lambda: repo)

    assert memoria.marcar_agotado(11, 7) is False
    assert len(repo.llamadas) == 1
    assert repo.llamadas[0][0] == "error"
    assert repo.llamadas[0][2] is True


# ── 3. _classify en services/contract_events.py ─────────────────────────────


class TestClassifyContractEvents:
    @pytest.mark.parametrize(
        ("antes", "despues", "tipo_esperado"),
        [
            ("PUB", "ADJ", "adjudicacion"),
            ("PUB", "ADJUDICADA", "adjudicacion"),
            ("ADJ", "RES", "formalizacion"),
            ("PUB", "ANUL", "anulacion"),
            ("PUB", "EV", "cambio_estado"),
        ],
    )
    def test_estado_clasifica_cada_codigo(
        self, antes: str, despues: str, tipo_esperado: str
    ) -> None:
        res = contract_events._classify("estado", antes, despues)

        assert res is not None
        tipo, delta, detalle = res
        assert tipo == tipo_esperado
        assert delta is None
        assert f"{antes} → {despues}" in detalle

    def test_estado_igual_no_genera_evento(self) -> None:
        assert contract_events._classify("estado", "ADJ", "ADJ") is None

    def test_importe_calcula_delta_positivo_y_negativo(self) -> None:
        subida = contract_events._classify("importe", 100_000.0, 125_000.0)
        bajada = contract_events._classify("importe", 100_000.0, 85_000.0)

        assert subida == ("modificacion", 25_000.0, "importe 100000.0 → 125000.0")
        assert bajada == ("modificacion", -15_000.0, "importe 100000.0 → 85000.0")

    @pytest.mark.parametrize(
        ("antes", "despues"),
        [
            (100_000.0, 100_000.001),  # ruido float4 bajo FLOAT_REL_TOL_HISTORIAL
            (None, 50_000.0),
            (50_000.0, None),
            ("no-numero", 50_000.0),
            (True, 2.0),
        ],
    )
    def test_importe_descarta_ruido_y_valores_no_numericos(
        self, antes: object, despues: object
    ) -> None:
        assert contract_events._classify("importe", antes, despues) is None

    def test_fecha_fin_distingue_prorroga_modificacion_y_alta_inicial(self) -> None:
        assert contract_events._classify("fecha_fin", None, "2027-06-30") is None
        assert contract_events._classify("fecha_fin", "2026-12-31", "") is None

        prorroga = contract_events._classify("fecha_fin", "2026-12-31", "2027-06-30")
        recorte = contract_events._classify("fecha_fin", "2027-06-30", "2026-12-31")

        assert prorroga is not None and prorroga[0] == "prorroga"
        assert recorte is not None and recorte[0] == "modificacion"

    def test_duracion_compara_unidades_equivalentes_y_extensiones(self) -> None:
        # 12 meses → 1 año es la misma duración en distinta unidad: sin evento.
        equivalente = contract_events._classify(
            "duracion_valor",
            12,
            1,
            antes_estado={"duracion_valor": 12, "duracion_unidad": "MON"},
            despues_estado={"duracion_valor": 1, "duracion_unidad": "ANN"},
        )
        assert equivalente is None

        # 24 meses → 3 años: el número baja pero la duración sube (prórroga).
        prorroga = contract_events._classify(
            "duracion_valor",
            24,
            3,
            antes_estado={"duracion_valor": 24, "duracion_unidad": "MON"},
            despues_estado={"duracion_valor": 3, "duracion_unidad": "ANN"},
        )
        assert prorroga is not None and prorroga[0] == "prorroga"

        # 2 años → 12 meses: recorta la duración (modificación).
        recorte = contract_events._classify(
            "duracion_valor",
            2,
            12,
            antes_estado={"duracion_valor": 2, "duracion_unidad": "ANN"},
            despues_estado={"duracion_valor": 12, "duracion_unidad": "MON"},
        )
        assert recorte is not None and recorte[0] == "modificacion"

    def test_duracion_sin_unidad_cae_a_comparacion_numerica_y_campo_ajeno_es_none(self) -> None:
        prorroga = contract_events._classify("duracion_valor", 6, 12)
        recorte = contract_events._classify("duracion_valor", 12, 6)
        unidad = contract_events._classify("duracion_unidad", "DESCONOCIDA", "OTRA")

        assert prorroga is not None and prorroga[0] == "prorroga"
        assert recorte is not None and recorte[0] == "modificacion"
        assert unidad is not None and unidad[0] == "modificacion"
        assert contract_events._classify("titulo", "Antes", "Después") is None


# ── 4. _normalize_and_validate_update en services/pursuits_reglas.py ────────


def _pursuit(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "status": "identified",
        "decision": "pending",
        "decision_reason": None,
        "decision_at": None,
        "outcome": "pending",
        "outcome_reason": None,
        "outcome_reason_code": None,
        "awarded_amount_eur": None,
        "offer_price_eur": None,
        "submitted_at": None,
        "closed_at": None,
        "next_action": None,
        "next_action_due": None,
        "responsible_user_id": 1,
        "version": 1,
    }
    base.update(overrides)
    return base


class TestNormalizeAndValidateUpdate:
    def test_normaliza_nulos_espacios_y_fechas_e_ignora_no_ops(self) -> None:
        actual = _pursuit(next_action="Llamar", next_action_due="2026-12-01")

        # Nulos explícitos en columnas NOT NULL y valores iguales no generan cambios.
        assert (
            pursuits_svc._normalize_and_validate_update(
                actual,
                {
                    "status": None,
                    "decision": None,
                    "outcome": None,
                    "next_action": "  Llamar  ",
                    "next_action_due": date(2026, 12, 1),
                },
                organization_id=7,
            )
            == {}
        )

        # Espacios en blanco en next_action pasan a None y una fecha nueva se serializa.
        cambios = pursuits_svc._normalize_and_validate_update(
            actual,
            {"next_action": "   ", "next_action_due": date(2026, 12, 15)},
            organization_id=7,
        )
        assert cambios == {"next_action": None, "next_action_due": "2026-12-15"}

    def test_valida_miembro_activo_al_reasignar_responsable(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        comprobados: list[tuple[int, int]] = []
        monkeypatch.setattr(
            pursuits_svc,
            "require_active_member",
            lambda org_id, user_id: comprobados.append((org_id, user_id)),
        )

        cambios = pursuits_svc._normalize_and_validate_update(
            _pursuit(), {"responsible_user_id": 42}, organization_id=7
        )

        assert cambios == {"responsible_user_id": 42}
        assert comprobados == [(7, 42)]

    def test_transiciones_invalidas_y_atajo_go(self) -> None:
        # Salto inválido identified -> submitted.
        with pytest.raises(pursuits_svc.PursuitTransitionError, match="identified -> submitted"):
            pursuits_svc._normalize_and_validate_update(
                _pursuit(), {"status": "submitted"}, organization_id=7
            )

        # Atajo identified -> preparing sin GO falla como transición no permitida.
        with pytest.raises(pursuits_svc.PursuitTransitionError, match="identified -> preparing"):
            pursuits_svc._normalize_and_validate_update(
                _pursuit(), {"status": "preparing"}, organization_id=7
            )

        # Atajo identified -> preparing CON GO y motivo sí se acepta y sella decision_at.
        cambios = pursuits_svc._normalize_and_validate_update(
            _pursuit(),
            {"status": "preparing", "decision": "go", "decision_reason": "Encaja con cartera"},
            organization_id=7,
        )
        assert cambios["status"] == "preparing"
        assert cambios["decision"] == "go"
        assert cambios["decision_at"] is not None

        # Desde estado terminal no se puede volver a abrir.
        cerrada = _pursuit(
            status="won",
            decision="go",
            decision_reason="ok",
            outcome="won",
            awarded_amount_eur=100_000.0,
            submitted_at="2026-11-01T00:00:00+00:00",
            closed_at="2026-11-10T00:00:00+00:00",
        )
        with pytest.raises(pursuits_svc.PursuitTransitionError, match="won -> qualifying"):
            pursuits_svc._normalize_and_validate_update(
                cerrada, {"status": "qualifying"}, organization_id=7
            )

    def test_reglas_de_decision_go_y_no_go(self) -> None:
        # Decisión sin motivo.
        with pytest.raises(pursuits_svc.PursuitValidationError, match="exige motivo"):
            pursuits_svc._normalize_and_validate_update(
                _pursuit(status="qualifying"),
                {"status": "go_no_go", "decision": "go", "decision_reason": "   "},
                organization_id=7,
            )

        # Avanzar desde go_no_go a preparing sin decisión GO.
        with pytest.raises(pursuits_svc.PursuitValidationError, match="exige decisión go"):
            pursuits_svc._normalize_and_validate_update(
                _pursuit(status="go_no_go"),
                {"status": "preparing"},
                organization_id=7,
            )

        # No-go no puede coexistir con identified ni preparing.
        with pytest.raises(pursuits_svc.PursuitValidationError, match="no-go debe cerrar"):
            pursuits_svc._normalize_and_validate_update(
                _pursuit(status="identified"),
                {"decision": "no_go", "decision_reason": "Sin margen"},
                organization_id=7,
            )

        # Revertir decisión a pending limpia decision_at.
        cambios = pursuits_svc._normalize_and_validate_update(
            _pursuit(
                status="go_no_go",
                decision="go",
                decision_reason="Revisar",
                decision_at="2026-11-01T10:00:00+00:00",
            ),
            {"decision": "pending"},
            organization_id=7,
        )
        assert cambios == {"decision": "pending", "decision_at": None}

    def test_validaciones_de_cierre_won_lost_y_withdrawn(self) -> None:
        # Retirar sincroniza outcome="cancelled" y sella closed_at.
        retirada = pursuits_svc._normalize_and_validate_update(
            _pursuit(status="qualifying"),
            {"status": "withdrawn"},
            organization_id=7,
        )
        assert retirada["status"] == "withdrawn"
        assert retirada["outcome"] == "cancelled"
        assert retirada["closed_at"] is not None

        # Presentar sella submitted_at.
        presentada = pursuits_svc._normalize_and_validate_update(
            _pursuit(status="preparing", decision="go", decision_reason="OK"),
            {"status": "submitted"},
            organization_id=7,
        )
        assert presentada["submitted_at"] is not None

        en_submitted = _pursuit(
            status="submitted",
            decision="go",
            decision_reason="OK",
            submitted_at="2026-11-01T10:00:00+00:00",
        )

        # Ganar sin importe ni justificación falla.
        with pytest.raises(pursuits_svc.PursuitValidationError, match="importe adjudicado"):
            pursuits_svc._normalize_and_validate_update(
                en_submitted, {"status": "won"}, organization_id=7
            )

        # Ganar con importe 0.0 (falsy pero válido) funciona y deriva status/outcome + closed_at.
        ganada = pursuits_svc._normalize_and_validate_update(
            en_submitted,
            {"outcome": "won", "awarded_amount_eur": 0.0},
            organization_id=7,
        )
        assert ganada["status"] == "won"
        assert ganada["outcome"] == "won"
        assert ganada["closed_at"] is not None

        # Perder sin motivo codificado (D37) falla.
        with pytest.raises(pursuits_svc.PursuitValidationError, match="motivo codificado"):
            pursuits_svc._normalize_and_validate_update(
                en_submitted, {"status": "lost"}, organization_id=7
            )

        # Un motivo que solo es de retirada no explica una pérdida.
        with pytest.raises(pursuits_svc.PursuitValidationError, match="motivo codificado"):
            pursuits_svc._normalize_and_validate_update(
                en_submitted,
                {"status": "lost", "outcome_reason_code": "sin_capacidad"},
                organization_id=7,
            )

        # Perder con motivo codificado válido sella cierre; borrar el código luego falla.
        perdida = pursuits_svc._normalize_and_validate_update(
            en_submitted,
            {"status": "lost", "outcome_reason_code": "precio"},
            organization_id=7,
        )
        assert perdida["status"] == "lost"
        assert perdida["outcome"] == "lost"
        assert perdida["closed_at"] is not None

        en_lost = {**en_submitted, **perdida}
        with pytest.raises(pursuits_svc.PursuitValidationError, match="motivo codificado"):
            pursuits_svc._normalize_and_validate_update(
                en_lost, {"outcome_reason_code": None}, organization_id=7
            )

        # Estado terminal y outcome contradictorios fallan.
        with pytest.raises(pursuits_svc.PursuitValidationError, match="no coincide"):
            pursuits_svc._normalize_and_validate_update(
                en_submitted, {"status": "won", "outcome": "lost"}, organization_id=7
            )

        # Estado no terminal con outcome final falla.
        with pytest.raises(pursuits_svc.PursuitValidationError, match="Solo un estado terminal"):
            pursuits_svc._normalize_and_validate_update(
                _pursuit(status="identified"),
                {"status": "qualifying", "outcome": "won"},
                organization_id=7,
            )
