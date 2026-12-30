"""La política de los productores de avisos del outbox, sin BD.

A quién va cada aviso, cuántos eventos salen, hasta dónde avanza el cursor y qué no se
repite. El SQL y el reparto real están en ``test_avisos_outbox_integracion.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from services import avisos_outbox
from shared.events import validar_payload

_Filas = list[dict[str, Any]]


@pytest.fixture(autouse=True)
def eventos(monkeypatch: pytest.MonkeyPatch) -> _Filas:
    """Captura lo que se escribiría en el outbox, validado contra el catálogo."""
    escritos: _Filas = []

    def _append(
        tipo: str,
        aggregate_id: str,
        _aggregate_type: str,
        payload: dict[str, Any],
        *,
        organization_id: int,
    ) -> int:
        validar_payload(tipo, payload)
        escritos.append(
            {
                "tipo": tipo,
                "aggregate_id": aggregate_id,
                "payload": payload,
                "organization_id": organization_id,
            }
        )
        return len(escritos)

    monkeypatch.setattr(avisos_outbox, "append_domain_event", _append)
    return escritos


@pytest.fixture(autouse=True)
def cursores(monkeypatch: pytest.MonkeyPatch) -> dict[str, dict[str, Any]]:
    """``ingestion_cursors`` en memoria."""
    filas: dict[str, dict[str, Any]] = {}
    monkeypatch.setattr(avisos_outbox, "get_cursor", filas.get)
    monkeypatch.setattr(
        avisos_outbox, "set_cursor", lambda fuente, **campos: filas.update({fuente: campos})
    )
    return filas


_SEGUIDORES = {
    "EXP-1": [
        {"organization_id": 1, "user_id": 10},
        {"organization_id": 1, "user_id": 11},
        {"organization_id": 2, "user_id": 20},
        {"organization_id": None, "user_id": 30},
        # Favorito legado cuya clave no es de nadie: sin id no hay a quién avisar, y su
        # organización no recibe el evento ni el webhook.
        {"organization_id": 3, "user_id": None},
    ],
    "EXP-2": [],
}


@pytest.fixture(autouse=True)
def consultas_de_seguidores(monkeypatch: pytest.MonkeyPatch) -> list[set[str]]:
    """Los lotes pedidos. Como la consulta real, omite el expediente que no sigue nadie."""
    consultas: list[set[str]] = []

    def _seguidores(ids: set[str]) -> dict[str, Any]:
        consultas.append(set(ids))
        return {i: _SEGUIDORES[i] for i in ids if _SEGUIDORES[i]}

    monkeypatch.setattr(avisos_outbox, "seguidores_de_licitaciones", _seguidores)
    return consultas


class _Avisos:
    """``AvisosSeguidosRepository`` sobre las filas que pone cada test."""

    def __init__(self) -> None:
        self.documentos: _Filas = []
        self.recursos: _Filas = []
        self.vinculadas: _Filas = []
        self.leidas: _Filas = []

    def max_documento_id(self) -> int:
        return max((d["documento_id"] for d in self.documentos), default=0)

    def documentos_nuevos_seguidos(self, *, desde_id: int, hasta_id: int, limit: int) -> _Filas:
        return [d for d in self.documentos if desde_id < d["documento_id"] <= hasta_id][:limit]

    def max_resolucion_id(self) -> int:
        return max((r["resolucion_id"] for r in self.recursos), default=0)

    def recursos_seguidos(self, *, desde_id: int, hasta_id: int, limit: int) -> _Filas:
        return [r for r in self.recursos if desde_id < r["resolucion_id"] <= hasta_id][:limit]

    def recursos_vinculados_tarde(self, *, limit: int, **desde: object) -> _Filas:
        self.leidas.append(desde)
        return self.vinculadas[:limit]


@pytest.fixture()
def avisos(monkeypatch: pytest.MonkeyPatch) -> _Avisos:
    repo = _Avisos()
    monkeypatch.setattr(avisos_outbox, "_avisos", repo)
    return repo


def _documento(documento_id: int, licitacion_id: str, tipo: str = "legal") -> dict[str, Any]:
    return {"documento_id": documento_id, "licitacion_id": licitacion_id, "tipo": tipo}


def test_la_primera_pasada_fija_el_cursor_y_no_mira_atras(
    avisos: _Avisos, cursores: dict[str, Any], eventos: _Filas
) -> None:
    """Encender los avisos no puede convertir el histórico entero en avisos."""
    avisos.documentos = [_documento(5, "EXP-1")]

    assert avisos_outbox.emitir_documentos_nuevos() == 0
    assert cursores[avisos_outbox.CURSOR_DOCUMENTOS]["last_entry_id"] == "5"

    # La siguiente, sin nada nuevo, tampoco emite.
    assert avisos_outbox.emitir_documentos_nuevos() == 0
    assert eventos == []


def test_un_documento_nuevo_avisa_una_vez_por_organizacion_seguidora(
    avisos: _Avisos, cursores: dict[str, Any], eventos: _Filas
) -> None:
    avisos.documentos = [_documento(6, "EXP-1", "technical"), _documento(7, "EXP-2")]
    cursores[avisos_outbox.CURSOR_DOCUMENTOS] = {"last_entry_id": "5"}

    assert avisos_outbox.emitir_documentos_nuevos() == 2

    assert {e["organization_id"] for e in eventos} == {1, 2}
    de_org1 = next(e for e in eventos if e["organization_id"] == 1)
    assert de_org1["tipo"] == "licitacion.documento_nuevo"
    assert de_org1["payload"]["documento_id"] == 6
    assert de_org1["payload"]["subtipo"] == "documento_nuevo"
    assert de_org1["payload"]["aviso_titulo"] == "Documento nuevo: Pliego técnico (PPT)"
    # Cada organización sólo ve a sus seguidores, y nadie sin organización.
    assert {s["user_id"] for s in de_org1["payload"]["seguidores"]} == {10, 11}
    # El expediente sin seguidores no emite, pero el cursor sí lo deja atrás.
    assert cursores[avisos_outbox.CURSOR_DOCUMENTOS]["last_entry_id"] == "7"


def test_los_seguidores_se_piden_una_vez_por_lote(
    avisos: _Avisos, cursores: dict[str, Any], consultas_de_seguidores: list[set[str]]
) -> None:
    """Varios documentos y resoluciones de varios expedientes, una consulta por productor."""
    avisos.documentos = [_documento(6, "EXP-1"), _documento(7, "EXP-1"), _documento(8, "EXP-2")]
    avisos.recursos = [
        {"resolucion_id": 3, "licitacion_id": "EXP-1", "sentido": "estimado"},
        {"resolucion_id": 4, "licitacion_id": "EXP-2", "sentido": "estimado"},
    ]
    cursores[avisos_outbox.CURSOR_DOCUMENTOS] = {"last_entry_id": "5"}
    cursores[avisos_outbox.CURSOR_RECURSOS] = {"last_entry_id": "2"}

    avisos_outbox.emitir_documentos_nuevos()
    avisos_outbox.emitir_recursos()

    assert consultas_de_seguidores == [{"EXP-1", "EXP-2"}] * 2


def test_con_el_lote_lleno_el_cursor_avanza_solo_hasta_lo_leido(
    monkeypatch: pytest.MonkeyPatch, avisos: _Avisos, cursores: dict[str, Any]
) -> None:
    monkeypatch.setattr(avisos_outbox, "LOTE_DOCUMENTOS", 2)
    avisos.documentos = [_documento(i, "EXP-2") for i in range(1, 6)]
    cursores[avisos_outbox.CURSOR_DOCUMENTOS] = {"last_entry_id": "0"}

    avisos_outbox.emitir_documentos_nuevos()

    assert cursores[avisos_outbox.CURSOR_DOCUMENTOS]["last_entry_id"] == "2"


@pytest.mark.parametrize(
    ("sentido", "titular"),
    [
        ("estimado", "Recurso estimado"),
        ("desestimado", "Recurso desestimado"),
        ("inadmitido", "Recurso inadmitido"),
        (None, "Resolución de recurso publicada"),
    ],
)
def test_el_recurso_avisa_con_su_sentido(
    avisos: _Avisos,
    cursores: dict[str, Any],
    eventos: _Filas,
    sentido: str | None,
    titular: str,
) -> None:
    avisos.recursos = [{"resolucion_id": 3, "licitacion_id": "EXP-1", "sentido": sentido}]
    cursores[avisos_outbox.CURSOR_RECURSOS] = {"last_entry_id": "2"}

    assert avisos_outbox.emitir_recursos() == 2  # dos organizaciones siguen EXP-1

    payload = eventos[0]["payload"]
    assert eventos[0]["tipo"] == "licitacion.recurso"
    assert payload["sentido"] == sentido
    assert payload["subtipo"] == "recurso"
    assert payload["aviso_titulo"] == titular


def _vinculada(cursores: dict[str, Any], avisos: _Avisos, last_entry_id: str) -> None:
    """La resolución 7 enlazada tarde, en hora de Madrid como puede darla la sesión."""
    vinculada = datetime(2026, 11, 20, 11, 0, tzinfo=timezone(timedelta(hours=1)))
    avisos.vinculadas = [{"resolucion_id": 7, "licitacion_id": "EXP-1", "vinculada_en": vinculada}]
    cursores[avisos_outbox.CURSOR_RECURSOS_VINCULADOS] = {
        "last_seen_updated": "2026-11-20T09:00:00+00:00",
        "last_entry_id": last_entry_id,
    }


def test_un_lote_lleno_de_vinculadas_avanza_hasta_la_ultima_leida(
    monkeypatch: pytest.MonkeyPatch, avisos: _Avisos, cursores: dict[str, Any]
) -> None:
    """Varias se enlazan con el mismo ``now()``: el cursor guarda también el id, y en UTC."""
    monkeypatch.setattr(avisos_outbox, "LOTE_RECURSOS", 1)
    monkeypatch.setattr(avisos_outbox, "get_events", lambda *_a, **_k: [])
    _vinculada(cursores, avisos, last_entry_id="3")

    assert avisos_outbox.emitir_recursos_vinculados_tarde() == 2  # dos organizaciones
    (leida,) = avisos.leidas
    assert (leida["desde"], leida["desde_id"]) == ("2026-11-20T09:00:00+00:00", 3)
    assert cursores[avisos_outbox.CURSOR_RECURSOS_VINCULADOS] == {
        "last_seen_updated": "2026-11-20T10:00:00+00:00",
        "last_entry_id": "7",
    }


@pytest.mark.parametrize(
    ("cursor_por_id", "previos"),
    [
        # Esa vía la avisará después sin mirar los eventos previos: aquí se repetiría.
        pytest.param({"last_entry_id": "5"}, [], id="el-cursor-por-id-aun-no-la-leyo"),
        pytest.param(None, [{"payload": {"resolucion_id": 7}}], id="ya-aviso"),
    ],
)
def test_una_vinculada_que_avisa_la_otra_via_no_sale_aqui(
    monkeypatch: pytest.MonkeyPatch,
    avisos: _Avisos,
    cursores: dict[str, Any],
    eventos: _Filas,
    cursor_por_id: dict[str, str] | None,
    previos: _Filas,
) -> None:
    monkeypatch.setattr(avisos_outbox, "get_events", lambda *_a, **_k: previos)
    _vinculada(cursores, avisos, last_entry_id="0")
    if cursor_por_id:
        cursores[avisos_outbox.CURSOR_RECURSOS] = cursor_por_id

    assert avisos_outbox.emitir_recursos_vinculados_tarde() == 0
    assert eventos == []


class _Cuentas:
    """``CuentasRepository`` sobre las filas que pone cada test; apunta lo que se le pide."""

    def __init__(self) -> None:
        self.publicaciones: _Filas = []
        self.vencimientos: _Filas = []
        self.consultas_miembros: list[int] = []
        self.franja: tuple[int, int] | None = None
        self.hasta: str | None = None

    def publicaciones_nuevas(self, *, desde_iso: str, hasta_iso: str, limit: int) -> _Filas:
        self.hasta = hasta_iso
        return self.publicaciones[:limit]

    def vencimientos_entrando(self, *, dias_desde: int, dias_hasta: int, limit: int) -> _Filas:
        self.franja = (dias_desde, dias_hasta)
        return self.vencimientos[:limit]

    def miembros_activos(self, organization_id: int) -> list[int]:
        self.consultas_miembros.append(organization_id)
        return {1: [10, 11], 2: [20]}[organization_id]


@pytest.fixture()
def previos(monkeypatch: pytest.MonkeyPatch) -> dict[str, _Filas]:
    """Los eventos ya escritos, por agregado."""
    escritos: dict[str, _Filas] = {}
    monkeypatch.setattr(avisos_outbox, "eventos_de_agregados", lambda *_a: escritos)
    return escritos


@pytest.fixture()
def cuentas(monkeypatch: pytest.MonkeyPatch, previos: dict[str, _Filas]) -> _Cuentas:
    repo = _Cuentas()
    monkeypatch.setattr(avisos_outbox, "_cuentas", repo)
    return repo


def _publicacion(org: int, id_externo: str) -> dict[str, Any]:
    return {
        "organization_id": org,
        "cuenta_id": 100 + org,
        "organo_nombre": "Ayuntamiento de Alcalá",
        "id_externo": id_externo,
        "titulo": f"Expediente {id_externo}",
        "primera_extraccion": "2026-09-19T08:00:00+00:00",
    }


_AHORA = datetime(2026, 9, 19, 12, 0, tzinfo=UTC)
_AYER = "2026-09-18T00:00:00+00:00"
_CON_MARGEN = (_AHORA - avisos_outbox.MARGEN_COMMIT_CUENTAS).isoformat()
_DENTRO_DEL_MARGEN = "2026-09-19T11:57:00+00:00"


@pytest.mark.parametrize(
    ("previo", "emitidos", "leido_hasta", "cursor"),
    [
        pytest.param(None, 0, None, _CON_MARGEN, id="la-primera-no-mira-atras"),
        # ``primera_extraccion`` se fija antes del COMMIT de la ingesta: leer hasta ahora
        # dejaría bajo el cursor las filas que commitean tras la pasada.
        pytest.param(_AYER, 1, _CON_MARGEN, _CON_MARGEN, id="lee-hasta-el-margen"),
        pytest.param(_DENTRO_DEL_MARGEN, 0, None, _DENTRO_DEL_MARGEN, id="no-retrocede"),
    ],
)
def test_el_cursor_de_cuentas_se_queda_a_un_margen_de_ahora(
    cuentas: _Cuentas,
    cursores: dict[str, Any],
    eventos: _Filas,
    previo: str | None,
    emitidos: int,
    leido_hasta: str | None,
    cursor: str,
) -> None:
    cuentas.publicaciones = [_publicacion(1, "A")]
    if previo:
        cursores[avisos_outbox.CURSOR_CUENTAS] = {"last_seen_updated": previo}

    assert avisos_outbox.emitir_avisos_de_cuentas(_AHORA) == len(eventos) == emitidos
    assert cuentas.hasta == leido_hasta
    assert cursores[avisos_outbox.CURSOR_CUENTAS]["last_seen_updated"] == cursor


def test_publicacion_nueva_de_una_cuenta_avisa_a_los_miembros_de_cada_organizacion(
    cuentas: _Cuentas, cursores: dict[str, Any], eventos: _Filas
) -> None:
    cuentas.publicaciones = [_publicacion(1, "A"), _publicacion(1, "B"), _publicacion(2, "A")]
    cursores[avisos_outbox.CURSOR_CUENTAS] = {"last_seen_updated": _AYER}

    assert avisos_outbox.emitir_avisos_de_cuentas() == 3

    assert [e["tipo"] for e in eventos] == ["cuenta.publicacion_nueva"] * 3
    primero = eventos[0]["payload"]
    assert primero["organo"] == "Ayuntamiento de Alcalá"
    assert primero["aviso_titulo"] == "Publicación nueva de Ayuntamiento de Alcalá"
    assert [s["user_id"] for s in primero["seguidores"]] == [10, 11]
    assert [s["user_id"] for s in eventos[2]["payload"]["seguidores"]] == [20]
    # Una consulta de miembros por organización, no una por publicación.
    assert cuentas.consultas_miembros == [1, 2]


def _vence(fecha_fin: str) -> _Filas:
    return [
        {
            "organization_id": 1,
            "cuenta_id": 101,
            "organo_nombre": "Diputación",
            "id_externo": "C-1",
            "fecha_fin": fecha_fin,
        }
    ]


def test_vencimiento_mira_la_franja_del_borde_de_los_seis_meses(
    cuentas: _Cuentas, eventos: _Filas
) -> None:
    cuentas.vencimientos = _vence("2027-03-20")

    assert avisos_outbox.emitir_vencimientos_de_cuentas() == 1

    assert cuentas.franja == (176, 183)
    (evento,) = eventos
    assert evento["tipo"] == "cuenta.vencimiento_proximo"
    assert evento["aggregate_id"] == "101:C-1"
    assert evento["payload"]["fecha_fin"] == "2027-03-20"
    assert evento["payload"]["aviso_titulo"] == "Vence en seis meses un contrato de Diputación"


@pytest.mark.parametrize(
    ("fecha_fin", "emitidos"),
    [("2027-03-20", 0), ("2027-09-20", 1)],
    ids=["la-misma-fecha-no-repite", "una-prorroga-vuelve-a-avisar"],
)
def test_un_vencimiento_ya_avisado(
    cuentas: _Cuentas,
    previos: dict[str, _Filas],
    eventos: _Filas,
    fecha_fin: str,
    emitidos: int,
) -> None:
    cuentas.vencimientos = _vence(fecha_fin)
    previos["101:C-1"] = [{"payload": {"fecha_fin": "2027-03-20"}}]

    assert avisos_outbox.emitir_vencimientos_de_cuentas() == len(eventos) == emitidos


def test_un_productor_roto_no_para_a_los_demas(monkeypatch: pytest.MonkeyPatch) -> None:
    def _roto() -> int:
        raise RuntimeError("tabla sin migrar")

    monkeypatch.setattr(avisos_outbox, "emitir_documentos_nuevos", _roto)
    monkeypatch.setattr(avisos_outbox, "emitir_recursos", lambda: 2)
    monkeypatch.setattr(avisos_outbox, "emitir_recursos_vinculados_tarde", lambda: 1)
    monkeypatch.setattr(avisos_outbox, "emitir_avisos_de_cuentas", lambda: 1)
    monkeypatch.setattr(avisos_outbox, "emitir_vencimientos_de_cuentas", lambda: 0)

    resumen = avisos_outbox.emitir_avisos()

    assert (resumen.documentos, resumen.recursos, resumen.publicaciones) == (0, 2, 1)
    assert resumen.recursos_tarde == 1
    assert resumen.total == 4
