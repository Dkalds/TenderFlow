"""El segmento de una regla y los textos del aviso de sus vencimientos, sin BD."""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from scheduler.jobs import event_dispatch
from services.avisos import (
    ContratoQueVence,
    cuando_acaba,
    detalle_de_vencimientos,
    quien_lo_tiene,
    titular_de_vencimientos,
)
from services.email_digest import (
    asunto_digest,
    bloques_de_avisos,
    contar_avisos,
    contar_vencimientos,
    render_digest,
    render_evento,
)
from services.segmento_renovaciones import CRITERIOS_SIN_SEGMENTO, Segmento
from services.watchlist_rules import WatchlistRule
from shared.events import CATALOGO

# ── Segmento ─────────────────────────────────────────────────────────────────

#: Lo que de una regla no es un criterio.
_NO_CRITERIOS = {
    "id",
    "nombre",
    "frequency",
    "active",
    "organization_id",
    "user_id",
    "visibility",
    "webhook_id",
}
_UN_VALOR: dict[str, Any] = {
    "keyword": "sap",
    "cpv": "72",
    "cpvs": ["72"],
    "ccaa": "Madrid",
    "ccaas": ["Madrid"],
    "tecnologia": "SAP",
    "tecnologias": ["SAP"],
    "organo": "Ayuntamiento de Ávila",
    "procedimiento": "1",
    "tipo_contrato": "2",
    "provincia": "Ávila",
    "provincias": ["Ávila"],
    "min_importe": 1.0,
    "max_importe": 2.0,
}


def test_todo_criterio_de_una_regla_esta_en_el_segmento_o_se_descarta_a_proposito():
    """Un criterio nuevo que nadie decida aquí haría avisar de más, en silencio."""
    criterios = set(WatchlistRule.model_fields) - _NO_CRITERIOS
    assert criterios == set(_UN_VALOR) | CRITERIOS_SIN_SEGMENTO
    for campo, valor in _UN_VALOR.items():
        segmento = Segmento.de_regla(WatchlistRule.model_validate({campo: valor}))
        assert not segmento.vacio, campo
        assert segmento != Segmento(), campo


@pytest.mark.parametrize(
    "criterios",
    [{}, {"plazo_min_dias": 15}, {"banda_min": "Caliente"}, {"cierre_hasta": "2027-01-01"}],
)
def test_una_regla_sin_mercado_no_tiene_segmento(criterios):
    assert Segmento.de_regla(WatchlistRule.model_validate(criterios)).vacio


def test_cada_criterio_del_segmento_viaja_en_el_enlace():
    base = Segmento().ruta(meses=6)
    assert base == "/mercado?vista=renovaciones&meses=6"
    lleno = Segmento.de_regla(WatchlistRule.model_validate(_UN_VALOR))
    for campo in dataclasses.fields(Segmento):
        solo = dataclasses.replace(Segmento(), **{campo.name: getattr(lleno, campo.name)})
        assert solo.ruta(meses=6) != base, campo.name


def test_una_regla_sin_nombre_se_llama_por_su_segmento():
    regla = WatchlistRule(keyword="nóminas", ccaa="Galicia", cpv="48", min_importe=50_000)
    assert Segmento.de_regla(regla).describir() == "«nóminas» · CPV 48 · Galicia · desde 50.000 €"
    assert Segmento().describir() == "tu regla"


def test_regla_con_arrays_null_de_postgres_y_tecnologia_con_minusculas():
    regla = WatchlistRule.model_validate(
        {
            "tecnologia": "Oracle",
            "ccaas": None,
            "provincias": None,
            "cpvs": None,
            "tecnologias": None,
            "excluir_organos": None,
            "excluir_cpvs": None,
        }
    )
    assert regla.ccaas == []
    assert regla.tecnologias_efectivas == ("Oracle",)
    assert Segmento.de_regla(regla).tecnologias == ("Oracle",)


# ── Textos ───────────────────────────────────────────────────────────────────


def _contrato(**campos: Any) -> ContratoQueVence:
    contrato: Any = {
        "licitacion_id": "EXP-1",
        "titulo": "Soporte SAP",
        "organo": "Ayuntamiento de Pruebas",
        "adjudicatarias": [{"empresa": "Incumbente SA", "importe_adjudicado": 120_000.0}],
        "fecha_fin": "2027-06-01",
        "fecha_fin_origen": "real",
        "ventana_meses": 6,
        **campos,
    }
    return contrato


def test_lo_que_falta_se_dice_y_no_se_inventa():
    assert quien_lo_tiene(_contrato(adjudicatarias=[])) == "Adjudicataria sin dato"
    sin_nombre = [{"empresa": None, "importe_adjudicado": 5.0}]
    assert quien_lo_tiene(_contrato(adjudicatarias=sin_nombre)) == "Adjudicataria sin dato"
    sin_importe = [{"empresa": "Uno", "importe_adjudicado": None}]
    assert quien_lo_tiene(_contrato(adjudicatarias=sin_importe)) == (
        "Lo tiene Uno (importe sin dato)"
    )


@pytest.mark.parametrize(
    ("origen", "texto"),
    [
        ("real", "publicada"),
        ("estimada_inicio", "calculada: inicio más duración"),
        ("estimada_adjudicacion", "calculada: adjudicación más duración"),
        ("desconocida", "origen sin dato"),
    ],
)
def test_la_fecha_dice_siempre_de_donde_sale(origen, texto):
    assert cuando_acaba(_contrato(fecha_fin_origen=origen)) == f"Acaba el 01/06/2027 ({texto})"


def test_el_detalle_cabe_en_la_campana_con_los_textos_mas_largos():
    largo = _contrato(
        titulo="T" * 400,
        organo="O" * 400,
        adjudicatarias=[{"empresa": "E" * 400, "importe_adjudicado": 1e9}] * 5,
        fecha_fin_origen="estimada_adjudicacion",
    )
    detalle = detalle_de_vencimientos([largo] * 10, 999)
    # La bandeja corta a dos líneas: cuándo y quién, antes que un título largo.
    assert detalle.startswith(
        "Acaba el 01/06/2027 (calculada: adjudicación más duración). Lo tiene"
    )
    assert detalle.endswith("Y 996 más.")
    assert len(detalle) <= 1000


def test_el_titular_concuerda():
    assert titular_de_vencimientos(1) == "Un contrato por vencer"
    assert titular_de_vencimientos(4) == "4 contratos por vencer"


# ── Correo ───────────────────────────────────────────────────────────────────


def _fila(expedientes: range = range(1, 15), **payload: Any) -> dict[str, Any]:
    cuerpo = {
        "titulo": "SAP",
        "total": len(expedientes),
        "avisados": [[f"EXP-{n}", 6, "2027-06-01"] for n in expedientes],
        "contratos": [_contrato(), _contrato(licitacion_id="EXP-2", titulo="Otro <b>SAP</b>")],
        "enlace": "/mercado?vista=renovaciones&meses=6&tecnologia=SAP",
        **payload,
    }
    return {
        "evento_tipo": "renovacion.en_segmento",
        "evento_payload": json.dumps(cuerpo),
        "user_id": 7,
        "licitacion_id": "",
    }


def test_cada_regla_tiene_su_bloque_con_el_total_real():
    # EXP-14 casa con las dos reglas: sale en los dos bloques y cuenta una vez.
    bloques = bloques_de_avisos([_fila(), _fila(range(14, 17), titulo="ERP")], "https://c.test")
    assert [(b.etiqueta, b.total) for b in bloques] == [
        ("Vencen en «SAP»", 14),
        ("Vencen en «ERP»", 3),
    ]
    assert contar_vencimientos(bloques) == 16
    # No son novedades de lo que sigues ni avisos «sobre tu organización».
    assert contar_avisos(bloques) == (0, 0)

    texto, html = render_digest(
        bloques=bloques, frecuencia="daily", base_url="https://c.test", baja_url="https://c.test/b"
    )
    assert texto.startswith("16 contratos de tu segmento que vencen.")
    assert "== Vencen en «SAP» (14) ==" in texto
    assert "… y 12 más." in texto
    assert "Acaba el 01/06/2027 (publicada). Lo tiene Incumbente SA (120.000 € sin IVA)." in texto
    assert "https://c.test/mercado?vista=renovaciones&meses=6&tecnologia=SAP" in texto
    # El importe y el plazo de la licitación son de una convocatoria cerrada.
    assert "fecha límite" not in texto
    assert "base desconocida" not in html
    assert "Otro &lt;b&gt;SAP&lt;/b&gt;" in html
    assert "meses=6&amp;tecnologia=SAP" in html


@pytest.mark.parametrize(
    ("recuentos", "asunto"),
    [
        ({"vencimientos": 1}, "1 contrato de tu segmento que vence"),
        (
            {"avisos": 2, "otros_avisos": 1, "vencimientos": 3},
            "2 novedades en lo que sigues, 1 aviso sobre tu organización y "
            "3 contratos de tu segmento que vencen",
        ),
    ],
)
def test_el_asunto_sin_licitaciones_nuevas(recuentos, asunto):
    assert asunto_digest("daily", 0, **recuentos) == f"TenderFlow · {asunto}"


def test_el_asunto_con_licitaciones_nuevas_cuenta_aparte_los_vencimientos():
    assert asunto_digest("daily", 3, vencimientos=5) == (
        "TenderFlow · 3 licitaciones nuevas de hoy · 5 vencen en tu segmento"
    )


def test_el_correo_inmediato_enlaza_el_listado_y_respeta_las_lineas():
    texto, html = render_evento(
        titulo="2 contratos",
        cuerpo="Uno\nDos <i>",
        licitacion_id=None,
        base_url="https://c.test",
        ruta="/mercado?vista=renovaciones&meses=6",
    )
    assert "https://c.test/mercado?vista=renovaciones&meses=6" in texto
    assert "Uno<br>Dos &lt;i&gt;" in html


# ── Webhook ──────────────────────────────────────────────────────────────────


def test_el_webhook_no_lleva_destinatarios_ni_la_contabilidad(monkeypatch):
    entregas: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "db.repositories.webhooks.WebhookRepository.list_active_subscribers",
        lambda self, organization_id: [
            {"id": 1, "url": "https://x.test", "secret": "s", "event_types": ["renovacion.*"]}
        ],
    )
    monkeypatch.setattr(
        "db.webhooks.entregar_firmado", lambda **kw: entregas.append(json.loads(kw["body"])) or True
    )
    monkeypatch.setattr(event_dispatch, "entregas_registradas", lambda *_: set())
    monkeypatch.setattr(event_dispatch, "registrar_entrega", lambda *_: None)
    evento: Any = {
        "id": 9,
        "event_type": "renovacion.en_segmento",
        "organization_id": 3,
        "created_at": "2026-12-27T00:00:00+00:00",
        "payload": {
            "rule_id": 5,
            "contratos": [_contrato()],
            "avisados": [["EXP-1", 6, "2027-06-01"]],
            "seguidores": [{"user_id": 7, "organization_id": 3}],
        },
    }
    assert event_dispatch._canal_webhook(evento, CATALOGO["renovacion.en_segmento"]) == 1
    assert set(entregas[0]["data"]) == {"rule_id", "contratos"}
