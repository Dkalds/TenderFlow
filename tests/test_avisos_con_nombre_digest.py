"""Avisos con nombre, sin BD: en el payload del evento, en el digest y en el evento de competidor."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from scheduler import competitor_alerts
from services import contract_events
from services.email_digest import (
    BloqueDigest,
    asunto_digest,
    bloques_de_avisos,
    clave_de_aviso,
    contar_avisos,
    render_digest,
)
from shared.dates import hoy_peninsular
from shared.events import especificacion, suscripciones_validas, validar_payload


@pytest.mark.parametrize(
    ("tipo", "va_al_digest"),
    [
        ("licitacion.cambiada", True),
        ("licitacion.documento_nuevo", True),
        # El correo de competidores ya sale agrupado por su camino; las cuentas avisan
        # a toda la organización, y un correo por publicación sería spam.
        ("competidor.adjudicacion_en_mi_segmento", False),
        ("cuenta.publicacion_nueva", False),
        ("cuenta.vencimiento_proximo", False),
    ],
)
def test_canales_y_suscripcion_de_cada_evento(tipo: str, va_al_digest: bool) -> None:
    assert {tipo, f"{tipo.split('.', 1)[0]}.*"} <= set(suscripciones_validas())
    spec = especificacion(tipo)
    assert {"in_app", "webhook"} <= set(spec.canales)
    assert ("digest" in spec.canales) is va_al_digest
    if va_al_digest:
        assert spec.preferencia_email


def _emitir_cambio(
    antes: dict[str, Any], despues: dict[str, Any], changed: list[str]
) -> dict[str, Any] | None:
    """El payload del ``licitacion.cambiada`` que emite el cambio; ``None`` si no avisa."""
    with patch.object(contract_events, "append_domain_event") as append:
        emitido = contract_events._emitir_cambio_seguido(
            None,
            id_externo="EXP-9",
            history_id=77,
            antes=antes,
            despues=despues,
            changed=changed,
            seguidores=[{"organization_id": 1, "user_id": 5, "privado": False}],
            admite_empresas=False,
        )
    assert emitido is append.called
    return append.call_args.args[3] if emitido else None


def test_licitacion_cambiada_sale_con_subtipo_y_titular() -> None:
    payload = _emitir_cambio(
        {"fecha_limite": "2026-10-01", "estado": "PUB"},
        {"fecha_limite": "2026-10-12", "estado": "PUB", "titulo": "SAP"},
        ["fecha_limite"],
    )

    assert payload is not None
    assert payload["subtipo"] == "plazo_ampliado"
    assert payload["aviso_titulo"] == "Plazo ampliado al 12/10/2026"
    assert payload["aviso_detalle"] == "Antes cerraba el 01/10/2026."
    assert payload["changed_fields"] == ["fecha_limite"]
    assert payload["history_id"] == 77


def test_cambiar_solo_el_offset_sin_mover_el_cierre_no_emite() -> None:
    antes = {"fecha_limite": "2026-09-30T22:30:00Z"}
    despues = {"fecha_limite": "2026-10-01T00:30:00+02:00"}
    assert _emitir_cambio(antes, despues, ["fecha_limite"]) is None


def test_una_duracion_que_no_teniamos_no_avisa_a_quien_sigue() -> None:
    changed = ["duracion_valor", "duracion_unidad", "descripcion"]
    con_dato = {"duracion_valor": 12.0, "duracion_unidad": "MON", "descripcion": "Serveis"}

    assert _emitir_cambio(dict.fromkeys(changed), con_dato, changed) is None
    payload = _emitir_cambio(con_dato, {**con_dato, "duracion_valor": 24.0}, changed)
    assert payload is not None and payload["changed_fields"] == ["duracion_valor"]


def test_un_plazo_que_aparece_solo_es_noticia_si_no_lo_trae_una_relectura_de_ted() -> None:
    """Un aviso de TED no se edita: la fecha estaba, y el conector no la leía."""
    con_plazo = {"fecha_limite": "2026-10-12"}
    de_ted, de_placsp = (
        {"id_externo": id_externo, "fecha_limite": None}
        for id_externo in ("ted:850531-2026", "placsp:1:EXP-9")
    )
    assert _emitir_cambio(de_ted, con_plazo, ["fecha_limite"]) is None
    assert _emitir_cambio(de_placsp, con_plazo, ["fecha_limite"]) is not None
    # Con plazo ya leído, que cambie sí lo es.
    assert (
        _emitir_cambio({**de_ted, "fecha_limite": "2026-10-01"}, con_plazo, ["fecha_limite"])
        is not None
    )


def test_una_anulacion_gana_el_titular_aunque_cambie_el_importe() -> None:
    payload = _emitir_cambio(
        {"estado": "PUB", "importe": 1000.0},
        {"estado": "ANUL", "importe": 1200.0},
        ["estado", "importe"],
    )
    assert payload is not None and payload["subtipo"] == "anulado"


def test_clave_de_aviso_usa_el_subtipo_y_si_no_el_catalogo() -> None:
    assert clave_de_aviso("licitacion.cambiada", {"subtipo": "plazo_ampliado"}) == (
        "plazo_ampliado",
        "Plazo ampliado",
    )
    assert clave_de_aviso("pursuit.commented", {}) == (
        "pursuit.commented",
        "Comentario en una oportunidad",
    )
    # Un subtipo desconocido no se pinta en crudo: cae al título del evento.
    assert clave_de_aviso("licitacion.cambiada", {"subtipo": "inventado"})[1] == (
        "Cambio en un expediente que sigues"
    )


def _fila(evento_tipo: str, licitacion_id: str = "A", **payload: Any) -> dict[str, Any]:
    return {
        "licitacion_id": licitacion_id,
        "titulo": f"Expediente {licitacion_id}",
        "evento_tipo": evento_tipo,
        "evento_payload": json.dumps(payload),
    }


def _render(
    bloques: list[BloqueDigest], base_url: str | None = None, baja_url: str | None = None
) -> tuple[str, str]:
    return render_digest(bloques=bloques, frecuencia="daily", base_url=base_url, baja_url=baja_url)


_CAMBIADA = "licitacion.cambiada"
_DOCUMENTO = _fila("licitacion.documento_nuevo", subtipo="documento_nuevo")
_CADUCA = _fila("organizacion.documento_caduca", "DOC-1", aviso_titulo="Caduca en 30 días")
_REGLA = BloqueDigest(etiqueta="Regla SAP", licitaciones=[{"id_externo": "N1", "titulo": "X"}])


def test_el_digest_agrupa_por_subtipo_con_lo_terminal_primero() -> None:
    bloques = bloques_de_avisos(
        [
            _fila(_CAMBIADA, "A", subtipo="plazo_ampliado", aviso_titulo="Plazo al 12/10/2026"),
            _fila("licitacion.documento_nuevo", "B", subtipo="documento_nuevo"),
            _fila(_CAMBIADA, "C", subtipo="anulado", aviso_titulo="Anulado"),
            _fila(_CAMBIADA, "D", subtipo="plazo_ampliado", aviso_titulo="Plazo al 20/10/2026"),
            _fila("pursuit.commented", "E"),
        ]
    )

    assert [b.etiqueta for b in bloques] == [
        "Expediente anulado",
        "Plazo ampliado",
        "Documento nuevo",
        "Comentario en una oportunidad",
    ]
    assert all(b.es_aviso for b in bloques)
    plazos = bloques[1].licitaciones
    assert [lic["id_externo"] for lic in plazos] == ["A", "D"]
    assert plazos[0]["aviso"] == "Plazo al 12/10/2026"


def test_el_digest_con_avisos_no_los_cuenta_como_licitaciones_nuevas() -> None:
    aviso = _fila(
        _CAMBIADA,
        subtipo="plazo_ampliado",
        aviso_titulo="Plazo ampliado al 12/10/2026",
        aviso_detalle="Antes cerraba el 01/10/2026.",
    )

    texto, html = _render([_REGLA, *bloques_de_avisos([aviso])])

    primera = texto.splitlines()[0]
    assert primera.startswith("1 licitación nueva de hoy")
    assert "1 novedad en los expedientes que sigues" in primera
    assert "Plazo ampliado al 12/10/2026 — Antes cerraba el 01/10/2026." in texto
    assert "== Plazo ampliado (1) ==" in texto
    assert "Plazo ampliado al 12/10/2026" in html


@pytest.mark.parametrize(
    ("subtipo", "anuncia_el_plazo"),
    [("anulado", False), ("desierto", False), ("adjudicado", False), ("plazo_ampliado", True)],
)
def test_un_expediente_terminado_no_anuncia_su_plazo(subtipo: str, anuncia_el_plazo: bool) -> None:
    """«Cierra en 3 días» en rojo sobre un expediente anulado manda correr para nada."""
    manana = (hoy_peninsular() + timedelta(days=1)).isoformat()
    aviso = {**_fila(_CAMBIADA, subtipo=subtipo, aviso_titulo="Aviso"), "fecha_limite": manana}

    texto, html = _render(bloques_de_avisos([aviso]))

    assert ("cierra en 1 día" in texto) is anuncia_el_plazo
    assert ("Cierra en 1 día" in html) is anuncia_el_plazo


def test_cada_aviso_del_digest_trae_su_propia_baja() -> None:
    """El enlace del pie pausa las reglas y no apaga ningún aviso."""
    base = "https://app.example"
    avisos = bloques_de_avisos([{**_DOCUMENTO, "user_id": 7}], base)
    pie = f"{base}/api/v1/watchlist/rules/baja?k=u&t=firma"

    solo_avisos, html = _render(avisos, base, pie)
    assert f"{base}/api/v1/notifications/baja?u=7&tipo=licitacion.documento_nuevo&t=" in solo_avisos
    assert "Dejar de recibir este aviso por correo</a>" in html
    assert f"{base}/mi-perfil?vista=avisos" in solo_avisos
    assert pie not in solo_avisos

    con_regla, _ = _render([_REGLA, *avisos], base, pie)
    assert pie in con_regla


@pytest.mark.parametrize(
    ("filas", "contados", "primera"),
    [
        ([_DOCUMENTO], (1, 0), "1 novedad en los expedientes que sigues."),
        ([_CADUCA], (0, 1), "1 aviso sobre tu organización."),
        (
            [_DOCUMENTO, _fila("pursuit.commented", "B"), _CADUCA],
            (2, 1),
            "2 novedades en los expedientes que sigues y 1 aviso sobre tu organización.",
        ),
    ],
    ids=["seguido", "organizacion", "mixto"],
)
def test_sin_reglas_cuenta_aparte_lo_seguido_y_lo_de_la_organizacion(
    filas: list[dict[str, Any]], contados: tuple[int, int], primera: str
) -> None:
    bloques = bloques_de_avisos(filas)
    texto, _ = _render(bloques)

    assert contar_avisos(bloques) == contados
    assert texto.splitlines()[0] == primera
    # Un digest solo de la organización no habla de «lo que sigues» en ninguna línea.
    assert ("que sigues" in texto) is (contados[0] > 0)


def test_la_cartera_que_vence_no_cuenta_como_expediente_seguido() -> None:
    assert contar_avisos(bloques_de_avisos([_fila("pursuit.cartera_vence")])) == (0, 1)


@pytest.mark.parametrize(
    ("total", "avisos", "otros", "esperado"),
    [
        (3, 0, 0, "3 licitaciones nuevas de hoy"),
        (0, 2, 0, "2 novedades en lo que sigues"),
        (1, 1, 0, "1 licitación nueva de hoy y 1 novedad"),
        (0, 0, 1, "1 aviso sobre tu organización"),
        (0, 2, 1, "2 novedades en lo que sigues y 1 aviso sobre tu organización"),
    ],
)
def test_asunto_del_digest_separa_novedades(
    total: int, avisos: int, otros: int, esperado: str
) -> None:
    asunto = asunto_digest("daily", total, avisos=avisos, otros_avisos=otros)
    assert asunto == f"Outvey · {esperado}"


def test_un_documento_que_caduca_no_se_pinta_como_tarjeta_de_licitacion() -> None:
    # Como llega de `load_pending_digests`: sin licitación y con el título en el payload.
    fila = _fila(
        "organizacion.documento_caduca",
        "",
        titulo="ISO 27001",
        aviso_titulo="Caduca en 30 días",
        aviso_detalle="x",
    )
    bloques = bloques_de_avisos([{**fila, "titulo": None}])

    texto, html = _render(bloques, "https://outvey.example")

    assert "* ISO 27001" in texto
    assert "Caduca en 30 días — x" in texto
    for impostor in ("Órgano no publicado", "base desconocida", "fecha límite"):
        assert impostor not in texto + html


@pytest.fixture()
def append(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """La escritura en el outbox, con el payload validado contra el catálogo."""
    doble = MagicMock(side_effect=lambda tipo, _agg, _t, datos, **_: validar_payload(tipo, datos))
    monkeypatch.setattr("db.events.append_domain_event", doble)
    # El mismo expediente ya avisado a otra organización: no cuenta para esta.
    ajeno = {"payload": {"organization_id": 4, "empresa_id": 7}}
    monkeypatch.setattr("db.events.get_events", lambda *_a, **_k: [ajeno])
    return doble


_VIGILADA = {
    "empresa_id": 7,
    "nombre_canonico": "Rival SA",
    "organization_id": 3,
    "visibility": "organization",
}


def _en_segmento(licitacion_id: str) -> dict[str, Any]:
    return {
        "licitacion_id": licitacion_id,
        "titulo": "SAP S/4",
        "organo_contratacion": "Ayuntamiento de Alcalá",
        "_motivo_segmento": {"motivo": "cuenta", "referencia": "Ayuntamiento de Alcalá"},
    }


def test_competidor_en_mi_segmento_un_evento_por_organizacion_con_sus_vigilantes(
    append: MagicMock,
) -> None:
    adj_fuera = {"licitacion_id": "EXP-2", "titulo": "Otra cosa"}
    acumulado: dict[tuple[int, int, str], dict[str, Any]] = {}
    # La entrada legada sin user_id no añade destinatario pero no rompe.
    for user_id in (10, 11, None):
        competitor_alerts._acumular_en_segmento(
            acumulado, {**_VIGILADA, "user_id": user_id}, [_en_segmento("EXP-1"), adj_fuera]
        )

    assert competitor_alerts._emitir_en_segmento(acumulado) == 1

    append.assert_called_once()
    tipo, _, _, payload = append.call_args.args
    assert tipo == "competidor.adjudicacion_en_mi_segmento"
    assert append.call_args.kwargs["organization_id"] == 3
    assert payload["empresa_id"] == 7
    assert payload["motivo"] == "cuenta"
    assert payload["aviso_titulo"] == "Rival SA gana en tu terreno"
    assert "que sigues" in payload["aviso_detalle"]
    assert [s["user_id"] for s in payload["seguidores"]] == [10, 11]


def test_el_motivo_de_una_oportunidad_abierta_la_nombra() -> None:
    motivo = competitor_alerts._motivo_legible(
        {"motivo": "oportunidad_abierta", "referencia": "SAP"}
    )
    assert motivo == "mismo CPV que «SAP», que tienes abierta"


def test_competidor_sin_organizacion_no_emite() -> None:
    acumulado: dict[tuple[int, int, str], dict[str, Any]] = {}
    competitor_alerts._acumular_en_segmento(
        acumulado, {**_VIGILADA, "organization_id": None, "user_id": 10}, [_en_segmento("X")]
    )
    assert acumulado == {}


def test_un_fallo_al_escribir_un_evento_no_para_los_demas(append: MagicMock) -> None:
    append.side_effect = [RuntimeError("bd caída"), 1]
    acumulado: dict[tuple[int, int, str], dict[str, Any]] = {}
    competitor_alerts._acumular_en_segmento(
        acumulado, {**_VIGILADA, "user_id": 10}, [_en_segmento("EXP-1"), _en_segmento("EXP-2")]
    )

    assert competitor_alerts._emitir_en_segmento(acumulado) == 1
    assert [c.args[1] for c in append.call_args_list] == ["EXP-1", "EXP-2"]
