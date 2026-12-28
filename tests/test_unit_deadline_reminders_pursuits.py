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


def _pursuits(outbox: Any, **campos: Any) -> list[dict[str, Any]]:
    """Payloads de una pasada con una sola oportunidad."""
    fila = {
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
        **campos,
    }
    with patch.object(mod.PursuitRepository, "deadline_rows", return_value=[fila]):
        assert mod.check_pursuit_deadlines() == len(outbox.escritos)
    return outbox.escritos


def _favoritos(
    outbox: Any, favoritos: list[tuple[int, str, int | None]], **campos: str
) -> list[dict[str, Any]]:
    """Payloads de una pasada; las licitaciones de los favoritos comparten ``campos``."""
    lics = [{"id_externo": lic, "titulo": f"Título {lic}", **campos} for _, lic, _ in favoritos]
    with (
        patch.object(mod._repo_watchlist, "favoritos_con_organizacion", return_value=favoritos),
        patch.object(mod._repo_watchlist, "plazos_de_licitaciones", return_value=lics),
    ):
        total = mod._notificar_favoritos(sorted({f[0] for f in favoritos}), {})
    assert total == len(outbox.escritos)
    return outbox.escritos


def _avisos(escritos: list[dict[str, Any]]) -> list[str]:
    return sorted(e["aviso"] for e in escritos)


# ── Oportunidades ───────────────────────────────────────────────────────────


def test_plazo_a_cinco_dias_cae_en_las_ventanas_de_30_y_7_pero_no_en_la_de_1(outbox: Any) -> None:
    escritos = _pursuits(outbox, fecha_limite=_en(5))
    assert _avisos(escritos) == ["deadline_30", "deadline_7"]
    for e in escritos:
        assert (e["licitacion_id"], e["organization_id"]) == ("LIC-1", 7)
        assert e["seguidores"] == [{"user_id": 3, "organization_id": 7}]
        assert "5 dia(s)" in e["aviso_titulo"]


def test_accion_para_hoy_dispara_las_tres_ventanas_con_el_texto_hoy(outbox: Any) -> None:
    escritos = _pursuits(outbox, next_action="Llamar al órgano", next_action_due=_en(0))
    assert _avisos(escritos) == ["accion_0", "accion_1", "accion_7"]
    assert all("hoy" in e["aviso_titulo"] and e["titulo"] == "Llamar al órgano" for e in escritos)


def test_de_madrugada_el_dia_es_el_peninsular(outbox: Any, reloj: Callable[[str], None]) -> None:
    """Entre las 00:00 y las 02:00 el plazo de hoy salía como de mañana."""
    reloj("2026-07-14T23:30:00+00:00")
    # Vencido ayer en la península, aunque en UTC siga siendo su día.
    assert _pursuits(outbox, fecha_limite="2026-07-14") == []

    escritos = _pursuits(
        outbox, fecha_limite="2026-07-17", next_action="Llamar", next_action_due="2026-07-15"
    )
    por_aviso = {e["aviso"]: e["aviso_titulo"] for e in escritos}
    assert por_aviso["deadline_7"] == "Plazo de presentacion en 2 dia(s)"
    assert por_aviso["accion_0"] == "Proxima accion hoy"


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


def test_lo_ya_emitido_no_se_vuelve_a_emitir(outbox: Any) -> None:
    outbox.ya.side_effect = lambda _tipo, _agregado, claves: set(claves)
    assert _pursuits(outbox, fecha_limite=_en(1)) == []


# ── Plazo de recurso ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("limite", "deadlines"), [(20, ["deadline_30"]), (-3, [])], ids=["abierta", "ya-cerrada"]
)
def test_plazo_de_recurso_con_indicios_avisa_a_cinco_y_a_un_dia(
    outbox: Any, limite: int, deadlines: list[str]
) -> None:
    """No depende de ``fecha_limite``: también avisa con la presentación cerrada."""
    outbox.condiciones.return_value = {"LIC-1": _condiciones(vence=_en(1))}
    escritos = _pursuits(outbox, fecha_limite=_en(limite))
    assert _avisos(escritos) == [*deadlines, "recurso_1", "recurso_5"]
    assert all(_en(1) in e["detalle"] for e in escritos if e["aviso"].startswith("recurso_"))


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
    assert _avisos(_pursuits(outbox, fecha_limite=_en(20))) == ["deadline_30"]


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
    assert _avisos(escritos) == ["deadline_1", "deadline_30", "deadline_7"]


# ── Favoritos ───────────────────────────────────────────────────────────────


def test_el_aviso_lleva_la_organizacion_del_favorito_y_salta_al_huerfano(outbox: Any) -> None:
    """La lectura devuelve también la licitación del huérfano: un ``None`` no llega a escribirse."""
    escritos = _favoritos(
        outbox, [(3, "EXP-A", 42), (3, "EXP-HUERFANO", None)], fecha_limite=_en(5)
    )
    assert _avisos(escritos) == ["deadline_30", "deadline_7"]
    assert {(e["licitacion_id"], e["organization_id"]) for e in escritos} == {("EXP-A", 42)}


@pytest.mark.parametrize(
    ("ahora", "fecha_limite", "dias"),
    [
        # Mañana es mañana, no «0 dias» porque falten menos de 24 horas.
        ("2026-07-15T10:00:00+00:00", "2026-07-16", 1),
        # El propio día del plazo todavía se puede presentar.
        ("2026-07-15T10:00:00+00:00", "2026-07-15", 0),
        # A la 01:30 de la península ya es el 15.
        ("2026-07-14T23:30:00+00:00", "2026-07-17", 2),
        ("2026-07-14T23:30:00+00:00", "2026-07-14", None),
    ],
)
def test_el_favorito_cuenta_dias_del_calendario_peninsular(
    outbox: Any, reloj: Callable[[str], None], ahora: str, fecha_limite: str, dias: int | None
) -> None:
    """Los mismos días que cuenta la oportunidad del mismo expediente."""
    reloj(ahora)
    escritos = _favoritos(outbox, [(3, "EXP-A", 42)], fecha_limite=fecha_limite)
    esperado = set() if dias is None else {f"Plazo de presentacion en {dias} dia(s)"}
    assert {e["aviso_titulo"] for e in escritos} == esperado


def test_un_favorito_con_indicios_avisa_del_plazo_de_recurso_con_la_presentacion_cerrada(
    outbox: Any,
) -> None:
    outbox.condiciones.return_value = {"EXP-R": _condiciones(vence=_en(1))}
    escritos = _favoritos(
        outbox, [(3, "EXP-R", 42)], fecha_limite=_en(-3), fecha_publicacion=_en(-14)
    )
    assert _avisos(escritos) == ["recurso_1", "recurso_5"]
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
    assert [e["organization_id"] for e in escritos] == [80, 80]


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
    assert clave == "radar_recordatorio_2026-11-22:EXP-1:5:7"
    assert payload["seguidores"] == [{"user_id": 5, "organization_id": 7}]


def test_sin_poder_leer_los_aplazamientos_no_hay_recordatorios(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("db.radar_dismissals.pospuestos_vencidos", Mock(side_effect=_FALLO))

    assert mod.check_radar_postponements() == 0
