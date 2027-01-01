"""Recordatorios de plazo de pursuits, favoritos y Radar, sin base de datos.

Las lecturas se sustituyen por filas ya cargadas y el outbox por un registro en
memoria: lo que se comprueba es la lógica de ventanas y de destinatario. Contra
Postgres, ``test_deadline_reminders.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, tzinfo
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

import pytest

import services.deadline_reminders as mod
from shared.dates import hoy_peninsular
from shared.dto import CondicionesOficiales, IndicioPliego, PlazoRecursoEspecial

_FALLO = RuntimeError("roto a propósito")


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> Any:
    """``escritos`` son los payloads del outbox; ``ya`` y ``condiciones``, las dos lecturas."""
    escritos: list[dict[str, Any]] = []
    doble = SimpleNamespace(
        escritos=escritos, ya=Mock(return_value=set()), condiciones=Mock(return_value={})
    )
    monkeypatch.setattr(mod, "agregados_con_evento", doble.ya)
    monkeypatch.setattr(mod, "condiciones_oficiales_de", doble.condiciones)
    monkeypatch.setattr(mod, "append_domain_event", lambda *a, **_: escritos.append(a[3]))
    return doble


@pytest.fixture
def reloj(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    def _poner(ahora: str) -> None:
        class _Reloj(datetime):
            @classmethod
            def now(cls, tz: tzinfo | None = None) -> datetime:
                return datetime.fromisoformat(ahora)

        monkeypatch.setattr("shared.dates.datetime", _Reloj)
        # Por si el módulo vuelve a leer la hora por su cuenta.
        monkeypatch.setattr(mod, "datetime", _Reloj)

    return _poner


def _en(dias: int) -> str:
    return (hoy_peninsular() + timedelta(days=dias)).isoformat()


def _condiciones(*, vence: str | None, indicios: bool = True) -> CondicionesOficiales:
    indicio = IndicioPliego(
        codigo="juicio_de_valor_mayoritario",
        titulo="Más de la mitad de los puntos, por juicio de valor",
        detalle="60 % juicio de valor.",
        base_legal="Art. 146.2.a) LCSP",
    )
    return CondicionesOficiales(
        licitacion_id="LIC-1",
        indicios=[indicio] if indicios else [],
        plazo_recurso=PlazoRecursoEspecial(vence=vence, desde="2026-01-01", base_legal="Art. 50")
        if vence
        else None,
    )


def _pursuits(outbox: Any, *filas: dict[str, Any], **campos: Any) -> list[dict[str, Any]]:
    """Payloads de una pasada con una oportunidad de ``campos``, o una por cada ``filas``."""
    base = {
        "pursuit_id": 1,
        "organization_id": 7,
        "licitacion_id": "LIC-1",
        "responsible_user_id": 3,
        "responsible_email": "ana@example.com",
        "titulo": "Servicio TI",
        "fecha_limite": None,
        "fecha_publicacion": _en(-10),
        "next_action": None,
        "next_action_due": None,
    }
    filas_leidas = [base | fila for fila in filas or (campos,)]
    with patch.object(mod.PursuitRepository, "deadline_rows", return_value=filas_leidas):
        assert mod.check_pursuit_deadlines() == len(outbox.escritos)
    return outbox.escritos


def _favoritos(
    outbox: Any, favoritos: list[tuple[int, str, int | None]], **campos: str
) -> list[dict[str, Any]]:
    """Payloads de una pasada; las licitaciones de los favoritos comparten ``campos``."""
    lics = [{"id_externo": lic, "titulo": f"Título {lic}", **campos} for _, lic, _ in favoritos]
    privados = [(*favorito, False) for favorito in favoritos]
    with (
        patch.object(mod._repo_watchlist, "favoritos_con_organizacion", return_value=privados),
        patch.object(mod._repo_watchlist, "plazos_de_licitaciones", return_value=lics),
    ):
        total = mod._notificar_favoritos(sorted({f[0] for f in favoritos}), {})
    assert total == len(outbox.escritos)
    return outbox.escritos


def _avisos(escritos: list[dict[str, Any]]) -> list[str]:
    return sorted(e["aviso"] for e in escritos)


def _aviso(ventana: str, dias: int, organizacion: int = 7) -> str:
    """El ``aviso`` de algo que vence dentro de ``dias``: lleva la fecha y la organización."""
    return f"{ventana}:{_en(dias)}:o{organizacion}"


# ── Oportunidades ───────────────────────────────────────────────────────────


def test_plazo_a_cinco_dias_solo_avisa_en_la_ventana_de_7(outbox: Any) -> None:
    [escrito] = _pursuits(outbox, fecha_limite=_en(5))
    assert escrito["aviso"] == _aviso("deadline_7", 5)
    assert (escrito["licitacion_id"], escrito["organization_id"]) == ("LIC-1", 7)
    assert escrito["seguidores"] == [{"user_id": 3, "organization_id": 7}]
    assert "5 días" in escrito["aviso_titulo"]


def test_accion_para_hoy_solo_dispara_la_ventana_hoy(outbox: Any) -> None:
    [escrito] = _pursuits(outbox, next_action="Llamar al órgano", next_action_due=_en(0))
    assert escrito["aviso"] == _aviso("accion_0", 0)
    assert "hoy" in escrito["aviso_titulo"] and escrito["titulo"] == "Llamar al órgano"
    assert escrito["vence"] == _en(0)


def test_dos_lotes_no_se_pisan_y_no_se_avisa_tras_el_cierre(
    outbox: Any, reloj: Callable[[str], None]
) -> None:
    reloj("2026-07-14T23:30:00+00:00")
    escritos = _pursuits(
        outbox,
        {"pursuit_id": 1, "lote_numero": "1", "fecha_limite": "2026-07-15"},
        {"pursuit_id": 2, "lote_numero": "2", "fecha_limite": "2026-07-15T02:00:00+02:00"},
        {"pursuit_id": 3, "lote_numero": "3", "fecha_limite": "2026-07-15T01:00:00+02:00"},
    )
    assert len(escritos) == len(set(_avisos(escritos))) == 2
    assert sum("02:00 (hora peninsular)" in e["detalle"] for e in escritos) == 1


def test_la_misma_hora_en_otra_zona_no_repite_pero_otro_plazo_o_lote_si(outbox: Any) -> None:
    fecha = _en(1)
    escritos = _pursuits(
        outbox,
        {"fecha_limite": f"{fecha}T10:00:00Z", "next_action_due": fecha},
        {"fecha_limite": f"{fecha}T12:00:00+02:00", "next_action_due": _en(0)},
        {"fecha_limite": f"{fecha}T11:00:00Z"},
        {"pursuit_id": 2, "lote_numero": "2", "fecha_limite": f"{fecha}T11:00:00Z"},
    )
    assert len(escritos) == len(set(_avisos(escritos))) == 5


def test_reprogramar_la_proxima_accion_dentro_de_la_misma_ventana(outbox: Any) -> None:
    escritos = _pursuits(outbox, *({"next_action_due": _en(dias)} for dias in (4, 4, 6)))
    assert [e["aviso"] for e in escritos] == [_aviso("accion_7", 4), _aviso("accion_7", 6)]


def test_de_madrugada_el_dia_es_el_peninsular(outbox: Any, reloj: Callable[[str], None]) -> None:
    """Entre las 00:00 y las 02:00 el plazo de hoy salía como de mañana."""
    reloj("2026-07-14T23:30:00+00:00")
    # Vencido ayer en la península, aunque en UTC siga siendo su día.
    assert _pursuits(outbox, fecha_limite="2026-07-14") == []

    escritos = _pursuits(
        outbox, fecha_limite="2026-07-17", next_action="Llamar", next_action_due="2026-07-15"
    )
    assert [e["vence"] for e in escritos] == ["2026-07-17", "2026-07-15"]
    por_aviso = {e["aviso"]: e["aviso_titulo"] for e in escritos}
    assert por_aviso["deadline_7:2026-07-17:o7"] == "Plazo de presentación en 2 días"
    assert por_aviso["accion_0:2026-07-15:o7"] == "Próxima acción hoy"


@pytest.mark.parametrize(
    "campos",
    [
        pytest.param({"fecha_limite": _en(1), "responsible_email": None}, id="sin-email"),
        pytest.param({"fecha_limite": _en(1), "responsible_user_id": None}, id="sin-responsable"),
        pytest.param(
            {"fecha_limite": _en(-2), "next_action_due": "no-es-fecha"}, id="pasada-e-ilegible"
        ),
    ],
)
def test_sin_destinatario_o_sin_fecha_util_no_hay_aviso(
    outbox: Any, campos: dict[str, Any]
) -> None:
    assert _pursuits(outbox, **campos) == []


@pytest.mark.parametrize(
    "ilegible",
    [
        pytest.param({"fecha_limite": "9999-12-31T23:30:00+00:00"}, id="plazo-en-el-borde"),
        # Lo que no se sepa preparar por cualquier otro motivo tampoco.
        pytest.param({"organization_id": "no-es-un-id"}, id="fila-sin-preparar"),
    ],
)
def test_una_oportunidad_ilegible_no_tapa_a_las_demas(
    outbox: Any, ilegible: dict[str, Any]
) -> None:
    [escrito] = _pursuits(
        outbox, {"pursuit_id": 1} | ilegible, {"pursuit_id": 2, "fecha_limite": _en(1)}
    )
    assert escrito["aviso"] == _aviso("deadline_1", 1)


def test_un_plazo_en_el_borde_del_calendario_no_tapa_los_otros_del_usuario(outbox: Any) -> None:
    [escrito] = _favoritos(
        outbox, [(1, "A", 7)], fecha_limite="9999-12-31T23:30:00+00:00", fecha_fin=_en(1)
    )
    assert escrito["aviso"] == _aviso("renovacion_1", 1)


def test_lo_ya_emitido_no_se_vuelve_a_emitir(outbox: Any) -> None:
    outbox.ya.side_effect = lambda _tipo, _agregado, claves: set(claves)
    assert _pursuits(outbox, fecha_limite=_en(1)) == []


# ── Plazo de recurso ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("limite", "ventanas"), [(20, ["deadline_30"]), (-3, [])], ids=["abierta", "ya-cerrada"]
)
def test_plazo_de_recurso_con_indicios_avisa_solo_en_la_ventana_mas_cercana(
    outbox: Any, limite: int, ventanas: list[str]
) -> None:
    """No depende de ``fecha_limite``: también avisa con la presentación cerrada."""
    outbox.condiciones.return_value = {"LIC-1": _condiciones(vence=_en(1))}
    escritos = _pursuits(outbox, fecha_limite=_en(limite))
    deadlines = [_aviso(v, limite) for v in ventanas]
    assert _avisos(escritos) == [*deadlines, _aviso("recurso_1", 1)]
    [recurso] = [e for e in escritos if e["aviso"].startswith("recurso_")]
    assert _en(1) in recurso["detalle"]
    assert recurso["vence"] == _en(1)


@pytest.mark.parametrize(
    "condiciones",
    [
        pytest.param(_condiciones(vence=_en(1), indicios=False), id="sin-indicios"),
        pytest.param(_condiciones(vence=_en(-1)), id="vencido"),
        pytest.param(_condiciones(vence=_en(9)), id="fuera-de-ventana"),
        pytest.param(_condiciones(vence=None), id="sin-plazo"),
    ],
)
def test_plazo_de_recurso_sin_indicios_vencido_o_lejano_no_avisa(
    outbox: Any, condiciones: CondicionesOficiales
) -> None:
    outbox.condiciones.return_value = {"LIC-1": condiciones}
    assert _avisos(_pursuits(outbox, fecha_limite=_en(20))) == [_aviso("deadline_30", 20)]


def test_lo_publicado_antes_del_horizonte_no_lee_las_condiciones(outbox: Any) -> None:
    _pursuits(outbox, fecha_limite=_en(1), fecha_publicacion=_en(-41))
    outbox.condiciones.assert_not_called()


def test_la_consulta_pide_lo_publicado_dentro_del_horizonte_del_recurso() -> None:
    with patch.object(mod.PursuitRepository, "deadline_rows", return_value=[]) as consulta:
        mod.check_pursuit_deadlines()
    assert consulta.call_args.kwargs["publicadas_desde"] == _en(-40)


def test_un_fallo_al_leer_las_condiciones_no_tapa_el_plazo_de_presentacion(outbox: Any) -> None:
    outbox.condiciones.side_effect = _FALLO
    escritos = _pursuits(outbox, fecha_limite=_en(1))
    assert _avisos(escritos) == [_aviso("deadline_1", 1)]


# ── Favoritos ───────────────────────────────────────────────────────────────


def test_el_aviso_lleva_la_organizacion_del_favorito_y_salta_al_huerfano(outbox: Any) -> None:
    """La lectura devuelve también la licitación del huérfano: un ``None`` no llega a escribirse."""
    escritos = _favoritos(
        outbox, [(3, "EXP-A", 42), (3, "EXP-HUERFANO", None)], fecha_limite=_en(5)
    )
    assert _avisos(escritos) == [_aviso("deadline_7", 5, 42)]
    assert {(e["licitacion_id"], e["organization_id"]) for e in escritos} == {("EXP-A", 42)}


@pytest.mark.parametrize(
    ("ahora", "fecha_limite", "avisos"),
    [
        # Mañana es mañana, no «hoy» porque falten menos de 24 horas.
        ("2026-07-15T10:00:00+00:00", "2026-07-16", ["mañana"]),
        # El propio día del plazo todavía se puede presentar.
        ("2026-07-15T10:00:00+00:00", "2026-07-15", ["hoy"]),
        # A la 01:30 de la península ya es el 15.
        ("2026-07-14T23:30:00+00:00", "2026-07-17", ["en 2 días"]),
        ("2026-07-14T23:30:00+00:00", "2026-07-14", []),
        # Con hora publicada manda el instante, no el día.
        ("2026-07-14T23:30:00+00:00", "2026-07-14T23:45:00Z", ["hoy"]),
        ("2026-07-14T23:30:00+00:00", "2026-07-15T01:30:00+02:00", []),
    ],
)
def test_el_favorito_cuenta_dias_del_calendario_peninsular(
    outbox: Any, reloj: Callable[[str], None], ahora: str, fecha_limite: str, avisos: list[str]
) -> None:
    """Los mismos días que cuenta la oportunidad del mismo expediente."""
    reloj(ahora)
    escritos = _favoritos(outbox, [(3, "EXP-A", 42)], fecha_limite=fecha_limite)
    assert [e["aviso_titulo"] for e in escritos] == [f"Plazo de presentación {a}" for a in avisos]


def test_un_favorito_con_indicios_avisa_del_plazo_de_recurso_con_la_presentacion_cerrada(
    outbox: Any,
) -> None:
    outbox.condiciones.return_value = {"EXP-R": _condiciones(vence=_en(1))}
    escritos = _favoritos(
        outbox, [(3, "EXP-R", 42)], fecha_limite=_en(-3), fecha_publicacion=_en(-14)
    )
    assert _avisos(escritos) == [_aviso("recurso_1", 1, 42)]
    assert {e["organization_id"] for e in escritos} == {42}


# ── Un fallo no tapa lo demás ───────────────────────────────────────────────


@pytest.mark.parametrize(
    ("favoritos", "pursuits", "hitos", "radar", "total"),
    [(2, _FALLO, _FALLO, _FALLO, 2), (_FALLO, 3, 5, 1, 9)],
    ids=["solo-favoritos", "sin-favoritos"],
)
def test_check_all_users_suma_todas_las_pasadas_y_sobrevive_a_un_fallo(
    favoritos: Any, pursuits: Any, hitos: Any, radar: Any, total: int
) -> None:
    with (
        patch.object(mod._repo_watchlist, "usuarios_con_favoritos", return_value=[7, 8]),
        patch.object(mod, "_notificar_favoritos", side_effect=[favoritos]) as notificar,
        patch.object(mod, "check_pursuit_deadlines", side_effect=[pursuits]),
        patch.object(mod, "check_hitos_del_pliego", side_effect=[hitos]),
        patch.object(mod, "check_radar_postponements", side_effect=[radar]),
    ):
        assert mod.check_all_users_deadlines() == total
    # Todos los usuarios en una sola llamada: las lecturas son por lote.
    assert [c.args[0] for c in notificar.call_args_list] == [[7, 8]]


def test_un_fallo_en_los_avisos_de_un_usuario_no_tapa_los_de_otro(
    outbox: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La lectura es por lote, pero cada usuario se prepara por separado."""
    original = mod._candidatos_favoritos

    def _falla_para_7(user_id: int, *args: Any) -> list[Any]:
        if user_id == 7:
            raise _FALLO
        return original(user_id, *args)

    monkeypatch.setattr(mod, "_candidatos_favoritos", _falla_para_7)

    escritos = _favoritos(outbox, [(7, "LIC-1", 70), (8, "LIC-2", 80)], fecha_limite=_en(5))
    assert [e["organization_id"] for e in escritos] == [80]


def test_un_evento_que_la_base_rechaza_no_corta_el_lote(
    outbox: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Los avisos de todos van en una llamada a `_emitir`: cada escritura falla sola."""
    append = Mock(side_effect=[_FALLO, None])
    monkeypatch.setattr(mod, "append_domain_event", append)
    tipo = "plazo.recordatorio"

    assert mod._emitir([(tipo, "a:LIC-1:7:70", {}, 70), (tipo, "a:LIC-2:8:80", {}, 80)]) == 1
    assert [c.args[1] for c in append.call_args_list] == ["a:LIC-1:7:70", "a:LIC-2:8:80"]


# ── Radar ───────────────────────────────────────────────────────────────────


def test_el_recordatorio_del_radar_nombra_al_seguidor_por_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fila = {
        "id_externo": "EXP-1",
        "hasta": "2026-11-22T08:00:00+00:00",
        "organization_id": 7,
        "user_id": 5,
    }
    monkeypatch.setattr("db.radar_dismissals.pospuestos_vencidos", lambda **_k: [fila])
    emitir = Mock(return_value=0)
    monkeypatch.setattr(mod, "_emitir", emitir)

    mod.check_radar_postponements()

    ((tipo, clave, payload, organization_id),) = emitir.call_args.args[0]
    assert (tipo, organization_id) == ("plazo.recordatorio", 7)
    assert clave == "radar_recordatorio:2026-11-22T08:00:00+00:00:o7:EXP-1:5:7"
    # Sale cuando el aplazamiento ya terminó, y tarde sigue sirviendo.
    assert payload["vence"] is None
    assert payload["seguidores"] == [{"user_id": 5, "organization_id": 7}]


def test_posponer_dos_veces_el_mismo_dia_renueva_el_aviso(
    outbox: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = {"id_externo": "EXP-1", "organization_id": 7, "user_id": 5}
    # Las dos primeras son el mismo instante.
    horas = ("08:00:00+00:00", "09:00:00+01:00", "10:00:00+01:00")
    filas = [{**base, "hasta": f"2026-11-22T{hora}"} for hora in horas]
    monkeypatch.setattr("db.radar_dismissals.pospuestos_vencidos", lambda **_k: filas)

    assert mod.check_radar_postponements() == len(set(_avisos(outbox.escritos))) == 2


def test_sin_poder_leer_los_aplazamientos_no_hay_recordatorios(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("db.radar_dismissals.pospuestos_vencidos", Mock(side_effect=_FALLO))

    assert mod.check_radar_postponements() == 0
