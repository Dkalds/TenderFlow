"""Oportunidades por lote contra Postgres: apertura, ICS, métricas y propuesta de pesos."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar
from tests.usuarios import (
    autenticado_como,
    crear_usuario,
    crear_usuario_con_organizacion,
    principal_de_sesion,
)

_LICITACION = "LIC-S3-LOTES"


def _sembrar_lote(licitacion_id: str, numero: str, titulo: str | None = None) -> int:
    from db.database import connect

    with connect() as conn:
        fila = conn.execute(
            "INSERT INTO lotes (licitacion_id, numero, titulo, fecha_extraccion) "
            "VALUES (%s, %s, %s, '2026-09-01T10:00:00+00:00') RETURNING id",
            (licitacion_id, numero, titulo),
        ).fetchone()
    return int(fila[0])


@dataclass(frozen=True)
class _Equipo:
    """Una sesión con su organización y un expediente con tres lotes."""

    client: TestClient
    user_id: int
    organization_id: int
    lotes: dict[str, int]

    def abrir(self, lote_id: int | None = None) -> Any:
        """``POST /pursuits``; sin lote, el cuerpo no lo menciona."""
        cuerpo = {"licitacion_id": _LICITACION, "organization_id": self.organization_id}
        if lote_id is not None:
            cuerpo["lote_id"] = lote_id
        return self.client.post("/api/v1/pursuits", json=cuerpo)

    def abierta(self, numero: str | None = None) -> dict[str, Any]:
        respuesta = self.abrir(self.lotes[numero] if numero else None)
        assert respuesta.status_code == 201, respuesta.text
        return respuesta.json()

    def get(self, ruta: str) -> dict[str, Any]:
        respuesta = self.client.get(
            f"/api/v1/{ruta}", params={"organization_id": self.organization_id}
        )
        assert respuesta.status_code == 200, respuesta.text
        return respuesta.json()

    def aplicar_pesos(self) -> Any:
        return self.client.post(
            "/api/v1/pursuits/weights-proposal/apply",
            params={"organization_id": self.organization_id},
        )


@pytest.fixture
def equipo(client: TestClient) -> Iterator[_Equipo]:
    user_id, organization_id = crear_usuario_con_organizacion("s3-lotes@example.test")
    sembrar_licitacion(
        _LICITACION,
        "Servicios SAP multilote",
        importe=1_000_000,
        fecha_limite="2026-11-01T10:00:00+00:00",
    )
    lotes = {
        numero: _sembrar_lote(_LICITACION, numero, titulo)
        for numero, titulo in (("1", "Soporte"), ("2", "Migración"), ("3", "Formación"))
    }
    with autenticado_como(principal_de_sesion(user_id)):
        yield _Equipo(client, user_id, organization_id, lotes)


def test_dos_lotes_del_mismo_expediente_son_dos_oportunidades(equipo) -> None:
    primera, segunda = equipo.abierta("1"), equipo.abierta("2")

    assert primera["id"] != segunda["id"]
    assert primera["lote_numero"] == "1"
    assert segunda["lote_numero"] == "2"
    assert segunda["lote_titulo"] == "Migración"
    assert segunda["lote_id"] == equipo.lotes["2"]


def test_el_mismo_lote_dos_veces_es_idempotente(equipo) -> None:
    assert equipo.abierta("3")["id"] == equipo.abierta("3")["id"]


def test_sin_lote_sigue_funcionando_y_convive_con_los_lotes(equipo) -> None:
    """``NULL`` es «el expediente completo» y conserva su unicidad propia.

    Es lo que garantiza que las filas anteriores a ``v110`` —todas sin lote ni
    desglose sellado— no cambien de significado ni pierdan la protección de v61.
    """
    from db.database import connect_read

    entero = equipo.abierta()

    assert entero["lote_numero"] is None
    assert entero["lote_id"] is None
    assert equipo.abierta()["id"] == entero["id"]
    assert equipo.abierta("1")["id"] != entero["id"]
    with connect_read() as conn:
        fila = conn.execute(
            "SELECT lote_numero, desglose_al_abrir FROM pursuits WHERE id = %s", (entero["id"],)
        ).fetchone()
    assert tuple(fila) == (None, None)


def test_un_lote_de_otro_expediente_no_se_puede_abrir(equipo) -> None:
    sembrar_licitacion("LIC-S3-OTRO", "Otro expediente")

    assert equipo.abrir(_sembrar_lote("LIC-S3-OTRO", "1")).status_code == 422


def test_el_ics_lleva_el_lote_en_el_titulo(equipo) -> None:
    """Dos lotes con el mismo plazo se verían como el mismo evento repetido."""
    from api.routes._exports_calendario import _eventos_calendario

    equipo.abierta("2")

    eventos = _eventos_calendario(equipo.user_id, equipo.organization_id)
    resumenes = [str(evento["summary"]) for evento in eventos]
    assert any("Lote 2" in resumen for resumen in resumenes), resumenes


def test_las_metricas_cuentan_por_oportunidad_y_lo_dicen(equipo) -> None:
    for numero in ("1", "2", None):
        equipo.abierta(numero)

    metricas = equipo.get("pursuits/metrics")

    assert metricas["pursuits_identified"] == 3
    assert metricas["unidad_de_conteo"] == "oportunidad"


def test_el_importe_de_una_fase_es_el_de_los_lotes_y_no_el_expediente_repetido(equipo) -> None:
    """Un expediente de 1 M€ con dos lotes abiertos no son 2 M€ en licitación."""
    from db.database import connect
    from db.repositories.pursuit_tasks import PursuitTasksRepository
    from db.repositories.pursuits import PursuitRepository

    with connect() as conn:
        conn.execute(
            "UPDATE licitaciones SET importe_base_sin_iva = importe, importe_tipo = 'sin_iva'"
        )
        conn.execute(
            "UPDATE lotes SET importe = 300000, importe_tipo = 'sin_iva' WHERE id = %s",
            (equipo.lotes["1"],),
        )
    con_importe, sin_importe = equipo.abierta("1")["id"], equipo.abierta("2")["id"]
    esperado = {con_importe: 300_000, sin_importe: None}

    por_estado = equipo.get("pursuits/metrics")["oportunidades_por_estado"]
    fase = next(e for e in por_estado if e["estado"] == "identified")
    # El lote 2 no publica importe: se declara, no se rellena con el total.
    assert (fase["n"], fase["importe_eur"], fase["sin_importe"]) == (2, 300_000, 1)

    # La agenda (oportunidades y tareas) y el CSV cuentan lo mismo que el tablero.
    organization_id = equipo.organization_id
    repo, tareas = PursuitRepository(), PursuitTasksRepository()
    agenda, _ = repo.agenda_rows(organization_id)
    assert {f["pursuit_id"]: f["importe_eur"] for f in agenda} == esperado
    assert {f["pursuit_id"]: str(f["titulo"])[-1] for f in agenda} == {
        con_importe: "1",
        sin_importe: "2",
    }
    exportadas = repo.export_rows(organization_id)
    assert {f["id"]: f["tender_importe"] for f in exportadas} == esperado
    tareas.create(pursuit_id=con_importe, organization_id=organization_id, titulo="Pedir el aval")
    [tarea], _ = tareas.agenda_rows(organization_id)
    assert tarea["importe_eur"] == 300_000


def test_el_export_del_tablero_aplica_sus_filtros(equipo) -> None:
    """El fichero trae lo que el usuario está viendo, no el tablero entero."""
    from db.repositories.pursuits import PursuitRepository

    ana, luis = equipo.user_id, crear_usuario("s3-luis@example.test")
    ahora = "2026-09-01T10:00:00+00:00"
    for expediente, responsable, status in (
        ("EXP-ANA-VIVA", ana, "identified"),
        ("EXP-ANA-PERDIDA", ana, "lost"),
        ("EXP-LUIS-PERDIDA", luis, "lost"),
    ):
        sembrar_licitacion(expediente, expediente)
        insertar(
            "pursuits",
            organization_id=equipo.organization_id,
            licitacion_id=expediente,
            responsible_user_id=responsable,
            status=status,
            identified_at=ahora,
            created_at=ahora,
            updated_at=ahora,
        )

    def _exportados(**filtros: Any) -> set[str]:
        filas = PursuitRepository().export_rows(equipo.organization_id, **filtros)
        return {fila["licitacion_id"] for fila in filas}

    assert _exportados(status="lost") == {"EXP-ANA-PERDIDA", "EXP-LUIS-PERDIDA"}
    assert _exportados(responsible_user_id=ana) == {"EXP-ANA-VIVA", "EXP-ANA-PERDIDA"}
    assert _exportados(responsible_user_id=luis) == {"EXP-LUIS-PERDIDA"}
    assert _exportados(status="lost", responsible_user_id=ana) == {"EXP-ANA-PERDIDA"}


def _sellar_cierres(organization_id: int, ganadas: int, perdidas: int) -> None:
    """Inserta cierres con desglose sellado saltándose el workflow, ya probado en test_pursuits_rules.py."""
    from db.database import connect, now_utc_iso

    ahora = now_utc_iso()
    filas = [("won", {"margen": 20.0, "importe": 10.0})] * ganadas
    filas += [("lost", {"margen": 5.0, "importe": 10.0})] * perdidas
    for indice, (outcome, desglose) in enumerate(filas):
        licitacion_id = f"LIC-S3-CIERRE-{indice}"
        sembrar_licitacion(licitacion_id, f"Cierre {indice}")
        with connect() as conn:
            conn.execute(
                "INSERT INTO pursuits "
                "(organization_id, licitacion_id, status, outcome, banda_al_abrir, "
                " desglose_al_abrir, identified_at, submitted_at, closed_at, created_at, "
                " updated_at) VALUES (%s, %s, %s, %s, 'Caliente', %s, %s, %s, %s, %s, %s)",
                (organization_id, licitacion_id, outcome, outcome, json.dumps(desglose))
                + (ahora,) * 5,
            )


def test_la_calidad_del_radar_viaja_en_las_metricas(equipo) -> None:
    _sellar_cierres(equipo.organization_id, ganadas=8, perdidas=4)

    calidad = equipo.get("pursuits/metrics")["radar_quality"]

    caliente = next(b for b in calidad["bandas"] if b["banda"] == "Caliente")
    assert (caliente["ganadas"], caliente["resueltas"]) == (8, 12)
    assert caliente["suficiente"] is True
    assert calidad["ventana_desde"] is not None


def test_aplicar_la_propuesta_de_pesos_queda_en_audit_log(equipo) -> None:
    from db.database import connect_read

    _sellar_cierres(equipo.organization_id, ganadas=12, perdidas=10)

    propuesta = equipo.get("pursuits/weights-proposal")
    assert propuesta["estado"] == "propuesta"
    assert propuesta["pesos_propuestos"]["margen"] > propuesta["pesos_actuales"]["margen"]

    aplicado = equipo.aplicar_pesos()
    assert aplicado.status_code == 200
    assert aplicado.json()["pesos"] == propuesta["pesos_propuestos"]

    with connect_read() as conn:
        registro = conn.execute(
            "SELECT detail FROM audit_log WHERE action = 'pursuit.weights_proposal_applied' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert registro is not None
    assert "pesos_aplicados" in str(registro[0])
    assert equipo.get("me/profile")["weights"] == propuesta["pesos_propuestos"]


def test_una_retirada_por_no_encajar_pasa_al_lado_de_las_descartadas(equipo) -> None:
    """CU-17: la causa decide el lado; sin causa, o con otra, sigue como abierta."""
    from db import radar_dismissals
    from db.database import connect

    causas = ["no_encaja", "sin_rentabilidad", "rival_instalado"]
    causas += ["sin_capacidad", "no_presentada", None]
    _sellar_cierres(equipo.organization_id, ganadas=len(causas), perdidas=0)
    with connect() as conn:
        for indice, causa in enumerate(causas):
            conn.execute(
                "UPDATE pursuits SET status = 'withdrawn', outcome = 'cancelled', "
                "outcome_reason_code = %s WHERE licitacion_id = %s",
                (causa, f"LIC-S3-CIERRE-{indice}"),
            )

    # Retirada y además descartada en el Radar: es la misma licitación, una vez.
    radar_dismissals.add(
        "LIC-S3-CIERRE-0",
        user_id=equipo.user_id,
        organization_id=equipo.organization_id,
        desglose={"margen": 5.0},
    )

    propuesta = equipo.get("pursuits/weights-proposal")

    assert (propuesta["n_abiertas"], propuesta["n_descartadas"]) == (3, 3)
    assert propuesta["n_retiradas"] == 3


def test_sin_cierres_suficientes_la_propuesta_no_se_puede_aplicar(equipo) -> None:
    propuesta = equipo.get("pursuits/weights-proposal")

    assert propuesta["estado"] == "insuficiente"
    assert propuesta["pesos_propuestos"] is None
    assert equipo.aplicar_pesos().status_code == 422
