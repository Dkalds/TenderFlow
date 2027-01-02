"""Lectura de las puntuaciones del acta (``services/puntuaciones_acta``), sin BD.

La ficha de la oportunidad, lo que ``services/pursuits.py`` hace con ella (el PATCH de punta
a punta está en ``test_pursuits_fila_acta.py``) y el perfil de un competidor por criterio.
Las cifras son las del acta real del expediente 1611/2026 de Astillero.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

import services.pursuits as pursuits_mod
from db.repositories.puntuaciones_acta import PresentacionRow, PuntuacionDeLicitador
from db.repositories.pursuits import PursuitConcurrencyError
from services.normalization import normalize_company
from services.puntuaciones_acta import (
    EXTRACTION_VERSION,
    MIN_ACTAS_PERFIL,
    perdidas,
    puntuaciones_de_licitacion,
    puntuaciones_de_pursuit,
    resumir_por_criterio,
    validar_fila_acta,
)
from services.pursuit_awards import IdentidadFiscal
from shared.dto import FilaActaRef, PuntuacionesActa, PursuitUpdate
from tests.dobles_tenencia import alcance_fijo

_LEIDA = {"status": "ok", "extraction_version": EXTRACTION_VERSION, "error_detail": None}
_ANTERIOR = {**_LEIDA, "extraction_version": "acta-puntuaciones-v0"}

_LIC = "EXP-1611"
_ORG = 7
_PURSUIT = 11

_ADELANTE = "ADELANTE SERVICIOS INFORMÁTICOS S.L."
_ASAP = "ASAP GLOBAL SOLUTION S.L."
_ADELANTE_N = "ADELANTE SERVICIOS INFORMATICOS"
_ASAP_N = "ASAP GLOBAL SOLUTION"
_TECNICO, _TIEMPO, _PRECIO = "Informe técnico", "Tiempo de respuesta", "Oferta económica"


def _filas(
    lote: str | None,
    licitador: str,
    criterios: list[tuple[str, float | None, float | None, bool | None]],
    total: float | None,
    *,
    excluida: bool = False,
    pagina: int = 2,
    oferta: float | None = None,
) -> list[dict[str, Any]]:
    """Las filas de BD de un licitador: una por criterio y la del total (``criterio`` ``None``)."""
    return [
        {
            "lote_numero": lote,
            "licitador_nombre": licitador,
            "licitador_normalizado": normalize_company(licitador),
            "excluida": excluida,
            "documento_id": 1,
            "pagina": pagina,
            "criterio": nombre,
            "puntos": puntos,
            "puntos_max": maximo,
            "es_precio": es_precio,
            "oferta": oferta if nombre is None else None,
            "cita": f"{licitador} {nombre}",
        }
        for nombre, puntos, maximo, es_precio in [*criterios, (None, total, None, None)]
    ]


def _adelante(lote: str | None = "1") -> list[dict[str, Any]]:
    criterios = [(_TECNICO, 28, 30, False), (_TIEMPO, 5, 5, False), (_PRECIO, 44.54, 65, True)]
    return _filas(lote, _ADELANTE, criterios, 77.54)


def _asap(lote: str | None = "1", *, pagina: int = 2) -> list[dict[str, Any]]:
    criterios = [(_TECNICO, 30, 30, False), (_TIEMPO, 5, 5, False), (_PRECIO, 65, 65, True)]
    return _filas(lote, _ASAP, criterios, 100, pagina=pagina)


def _evento(payload: str | dict[str, str]) -> dict[str, Any]:
    if isinstance(payload, dict):
        payload = json.dumps(payload)
    return {"actor_user_id": 1, "payload_json": payload, "created_at": "2026-11-02T10:00:00+00:00"}


def _confirma(lote: str, licitador: str) -> dict[str, Any]:
    return _evento({"lote_numero": lote, "licitador_normalizado": licitador})


def _adjudicado(lote: str | None, nombre: str) -> dict[str, Any]:
    return {"lote_numero": lote, "nombre": nombre, "nif": None}


@pytest.fixture
def repo() -> Iterator[MagicMock]:
    """Los dos repositorios en uno: un acta leída, sin adjudicatarios, nombres ni eventos."""
    with (
        patch("services.puntuaciones_acta.PuntuacionesActaRepository") as clase,
        patch("services.puntuaciones_acta.PursuitRepository", clase),
    ):
        falso = clase.return_value
        falso.get_extraccion.return_value = _LEIDA
        falso.list_puntuaciones.return_value = [*_adelante(), *_asap()]
        falso.adjudicatarios_por_lote.return_value = []
        falso.nombres_de_organizacion.return_value = []
        falso.fila_acta_events.return_value = []
        yield falso


def _leer(lote_pursuit: str | None = None) -> PuntuacionesActa | None:
    return puntuaciones_de_pursuit(
        licitacion_id=_LIC, organization_id=_ORG, pursuit_id=_PURSUIT, lote_pursuit=lote_pursuit
    )


def _lotes(lote_pursuit: str | None = None) -> list[Any]:
    resultado = _leer(lote_pursuit)
    assert resultado is not None and resultado.estado == "ok"
    return resultado.lotes


# Aunque queden filas de una lectura anterior, solo un `ok` de la versión vigente trae lotes.
@pytest.mark.parametrize(
    ("extraccion", "tiene_actas", "estado"),
    [
        (None, False, None),
        (None, True, "pendiente"),
        ({"status": "sin_acta"}, True, "sin_acta"),
        ({"status": "sin_tabla"}, True, "sin_tabla"),
        ({"status": "error"}, True, "error"),
        (_ANTERIOR, True, "pendiente"),
        ({**_ANTERIOR, "error_detail": "proveedor caído"}, True, "error"),
    ],
)
def test_sin_una_lectura_buena_solo_hay_estado(
    repo: MagicMock, extraccion: dict[str, Any] | None, tiene_actas: bool, estado: Any
) -> None:
    repo.get_extraccion.return_value = extraccion
    repo.tiene_actas.return_value = tiene_actas

    assert _leer() == (PuntuacionesActa(estado=estado, lotes=[]) if estado else None)


def test_ok_agrupa_por_lote_ordena_excluidas_al_final(repo: MagicMock) -> None:
    repo.list_puntuaciones.return_value = [
        *_filas("1", "CONSTRUCCIONES EXCLUIDAS S.A.", [], None, excluida=True),
        *_adelante(),
        *_filas("1", "OFERTA SIN TOTAL S.L.", [(_TECNICO, 10, 30, False)], None),
        *_asap(),
        *_asap("2", pagina=3),
    ]

    lote1, lote2 = _lotes()

    assert (lote1.lote_numero, lote2.lote_numero) == ("1", "2")
    assert [(f.licitador_normalizado, f.total, f.excluida) for f in lote1.filas] == [
        (_ASAP_N, 100, False),
        (_ADELANTE_N, 77.54, False),
        ("OFERTA SIN TOTAL", None, False),
        ("CONSTRUCCIONES EXCLUIDAS", None, True),
    ]
    assert [f.licitador for f in lote2.filas] == [_ASAP]
    assert lote2.filas[0].criterios[0].pagina == 3

    asap = lote1.filas[0]
    assert [c.nombre for c in asap.criterios] == [_TECNICO, _TIEMPO, _PRECIO]
    assert asap.criterios[2].model_dump() == {
        "nombre": _PRECIO,
        "puntos": 65,
        "maximo": 65,
        "es_precio": True,
        "documento_id": 1,
        "pagina": 2,
        "cita": f"{_ASAP} {_PRECIO}",
    }


def test_sin_oportunidad_se_ve_quien_se_presento_y_a_que_precio(repo: MagicMock) -> None:
    """La ficha de un expediente que nadie sigue: todos los lotes y ninguna fila propia."""
    repo.list_puntuaciones.return_value = [
        *_filas("1", _ADELANTE, [], None, oferta=23_500.0, pagina=4),
        *_asap("1"),
        *_asap("2"),
    ]
    repo.adjudicatarios_por_lote.return_value = [_adjudicado("1", _ASAP)]
    repo.nombres_de_organizacion.return_value = [_ADELANTE]

    resultado = puntuaciones_de_licitacion(_LIC)

    assert resultado is not None
    lote1, lote2 = resultado.lotes
    assert [(f.licitador, f.oferta, f.pagina) for f in lote1.filas] == [
        (_ASAP, None, 2),
        (_ADELANTE, 23_500.0, 4),
    ]
    assert (lote1.fila_ganadora, lote1.ganadora_es_mayor_puntuacion) == (0, False)
    assert lote1.fila_propia is None and lote1.diferencia == []
    assert lote2.lote_numero == "2"


# Por lote, la fila ganadora y si se eligió por ser la de más puntos (la de ASAP).
@pytest.mark.parametrize(
    ("lotes", "adjudicatarios", "ganadoras"),
    [
        pytest.param(
            ["1"],
            [_adjudicado(None, "Adelante Servicios Informáticos SL")],
            [(_ADELANTE_N, False)],
            id="manda_el_publicado",
        ),
        pytest.param(
            ["1"], [_adjudicado(None, "OTRA EMPRESA SL")], [(_ASAP_N, True)], id="ninguno_casa"
        ),
        pytest.param(
            ["1", "2"],
            [_adjudicado("Lote 1", _ADELANTE), _adjudicado("2", _ASAP)],
            [(_ADELANTE_N, False), (_ASAP_N, False)],
            id="cada_uno_en_su_lote",
        ),
        pytest.param(
            ["1", "2"],
            [_adjudicado("1", _ADELANTE)],
            [(_ADELANTE_N, False), (_ASAP_N, True)],
            id="el_del_1_no_casa_en_el_2",
        ),
        pytest.param(
            ["1", "2"],
            [_adjudicado(None, _ADELANTE)],
            [(_ADELANTE_N, False), (_ADELANTE_N, False)],
            id="sin_lote_vale_para_todos",
        ),
        # El acta no distingue lotes: puede ser el adjudicatario de cualquiera.
        pytest.param(
            [None], [_adjudicado("2", _ADELANTE)], [(_ADELANTE_N, False)], id="acta_sin_lotes"
        ),
    ],
)
def test_fila_ganadora_de_cada_lote(
    repo: MagicMock,
    lotes: list[str | None],
    adjudicatarios: list[dict[str, Any]],
    ganadoras: list[tuple[str, bool]],
) -> None:
    repo.list_puntuaciones.return_value = [f for n in lotes for f in (*_asap(n), *_adelante(n))]
    repo.adjudicatarios_por_lote.return_value = adjudicatarios

    # Un acta sin lotes se enseña aunque la oportunidad tenga el suyo.
    leidos = _lotes("2" if lotes == [None] else None)

    assert [lote.lote_numero for lote in leidos] == lotes
    assert [
        (lote.filas[lote.fila_ganadora].licitador_normalizado, lote.ganadora_es_mayor_puntuacion)
        for lote in leidos
    ] == ganadoras


@pytest.mark.parametrize(
    ("nombres_org", "eventos", "propia", "confirmada"),
    [
        pytest.param(
            ["Adelante Servicios Informáticos, S.L.", "Otro Nombre"],
            [],
            _ADELANTE_N,
            False,
            id="propuesta",
        ),
        # El último evento de su lote manda sobre la propuesta y sobre los anteriores.
        pytest.param(
            [_ADELANTE],
            [_confirma("1", _ADELANTE_N), _confirma("1", _ASAP_N), _confirma("2", _ADELANTE_N)],
            _ASAP_N,
            True,
            id="confirmada",
        ),
        pytest.param(
            [], [_confirma("1", _ADELANTE_N)], _ADELANTE_N, True, id="confirmada_sin_propuesta"
        ),
        # Una fila que la nueva lectura ya no trae no deja la ficha sin fila propia.
        pytest.param(
            [_ADELANTE],
            [_confirma("1", "EMPRESA QUE YA NO ESTA")],
            _ADELANTE_N,
            False,
            id="confirmacion_huerfana",
        ),
        pytest.param(
            [],
            [_evento("no es json"), _evento({"otra": "cosa"}), _confirma("1", _ASAP_N)],
            _ASAP_N,
            True,
            id="evento_ilegible",
        ),
        pytest.param([_ASAP], [], _ASAP_N, False, id="es_la_ganadora"),
        pytest.param(["Una Empresa Distinta"], [], None, False, id="no_esta"),
        pytest.param(["", ".,-"], [], None, False, id="nombres_que_no_normalizan"),
    ],
)
def test_fila_propia_y_si_se_compara_con_la_ganadora(
    repo: MagicMock,
    nombres_org: list[str],
    eventos: list[dict[str, Any]],
    propia: str | None,
    confirmada: bool,
) -> None:
    repo.nombres_de_organizacion.return_value = nombres_org
    repo.fila_acta_events.return_value = eventos

    (lote,) = _lotes()

    indice = lote.fila_propia
    assert (None if indice is None else lote.filas[indice].licitador_normalizado) == propia
    assert lote.fila_propia_confirmada is confirmada
    # Gana ASAP: sin fila propia, o si es ella, no hay diferencia ni motivo que dar.
    assert bool(lote.diferencia) is (propia == _ADELANTE_N)
    assert lote.motivo_sugerido == ("precio" if propia == _ADELANTE_N else None)


def test_la_diferencia_enlaza_a_la_pagina_de_la_ganadora(repo: MagicMock) -> None:
    repo.list_puntuaciones.return_value = [*_adelante(), *_asap(pagina=5)]
    repo.nombres_de_organizacion.return_value = [_ADELANTE]

    (lote,) = _lotes()

    assert [tuple(d.model_dump().values()) for d in lote.diferencia] == [
        (_TECNICO, -2, 30, False, 1, 5),
        (_TIEMPO, 0, 5, False, 1, 5),
        (_PRECIO, -20.46, 65, True, 1, 5),
        (None, -22.46, None, None, 1, 5),
    ]


@pytest.mark.parametrize(
    ("lote_pursuit", "enseñados"),
    [
        ("2", ["2"]),
        ("Lote nº 2: Servicio de limpieza", ["2"]),
        (None, ["1", "2", "3"]),
        # No está en el acta: se enseña todo, no nada.
        ("9", ["1", "2", "3"]),
    ],
)
def test_se_enseña_el_lote_de_la_oportunidad(
    repo: MagicMock, lote_pursuit: str | None, enseñados: list[str]
) -> None:
    repo.list_puntuaciones.return_value = [*_asap("1"), *_adelante("1"), *_asap("2"), *_asap("3")]
    assert [lote.lote_numero for lote in _lotes(lote_pursuit)] == enseñados


@pytest.mark.parametrize(
    ("lote", "licitador", "valida"),
    [
        ("1", _ADELANTE_N, True),
        ("2", _ASAP_N, True),
        ("2", _ADELANTE_N, False),  # existe, pero en otro lote
        ("1", "NADIE", False),
        (None, _ADELANTE_N, False),  # solo vale si el acta no distingue lotes
    ],
)
def test_validar_fila_acta(repo: MagicMock, lote: str | None, licitador: str, valida: bool) -> None:
    ref = FilaActaRef(lote_numero=lote, licitador_normalizado=licitador)
    repo.list_puntuaciones.return_value = [*_adelante("1"), *_asap("2")]
    assert validar_fila_acta(_LIC, ref) is valida
    # Una fila que la ficha no enseña no se puede confirmar.
    repo.get_extraccion.return_value = _ANTERIOR
    assert validar_fila_acta(_LIC, ref) is False
    repo.get_extraccion.return_value = _LEIDA
    repo.list_puntuaciones.return_value = []
    assert validar_fila_acta(_LIC, ref) is False


# ── La ficha y el PATCH (services/pursuits.py) ───────────────────────────────

_ACTUAL: dict[str, Any] = {
    "id": _PURSUIT,
    "organization_id": _ORG,
    "licitacion_id": _LIC,
    "lote_numero": "2",
    "version": 3,
    "status": "identified",
    "decision": "pending",
    "outcome": "pending",
    "next_action": None,
    "submitted_at": None,
    "closed_at": None,
}
_FILA = FilaActaRef(lote_numero="1", licitador_normalizado=_ADELANTE_N)


@pytest.fixture
def pursuits(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El repositorio de oportunidades; ``.validar`` es el doble de ``validar_fila_acta``."""
    falso = MagicMock()
    falso.get.return_value = dict(_ACTUAL)
    falso.update.return_value = {**_ACTUAL, "version": 4, "next_action": "Llamar"}
    monkeypatch.setattr(pursuits_mod, "_repo", falso)
    monkeypatch.setattr(pursuits_mod, "alcance_resuelto", alcance_fijo(_ORG))
    monkeypatch.setattr(pursuits_mod, "_detalle", MagicMock())
    monkeypatch.setattr(pursuits_mod, "validar_fila_acta", falso.validar)
    return falso


def _parchear(fila: FilaActaRef | None) -> None:
    cambios = PursuitUpdate(fila_acta=fila, next_action="Llamar", expected_version=3)
    pursuits_mod.update_pursuit(5, _PURSUIT, cambios, organization_id=_ORG)


def test_patch_con_fila_que_no_esta_en_el_acta_no_escribe(pursuits: MagicMock) -> None:
    pursuits.validar.return_value = False
    mensaje = re.escape("Esa fila no está en el acta leída de este expediente.")

    with pytest.raises(pursuits_mod.PursuitValidationError, match=mensaje):
        _parchear(_FILA)

    pursuits.update.assert_not_called()
    pursuits.append_fila_acta_event.assert_not_called()


def test_patch_con_fila_y_otro_cambio_no_la_mete_en_las_columnas(pursuits: MagicMock) -> None:
    _parchear(_FILA)

    pursuits.validar.assert_called_once_with(_LIC, _FILA)
    kwargs = pursuits.update.call_args.kwargs
    assert kwargs["changes"] == {"next_action": "Llamar"}
    assert "fila_acta" not in json.dumps(kwargs["event_payload"])
    pursuits.append_fila_acta_event.assert_called_once()


def test_patch_con_conflicto_de_version_no_confirma_la_fila(pursuits: MagicMock) -> None:
    pursuits.update.side_effect = PursuitConcurrencyError("la versión cambió")

    with pytest.raises(pursuits_mod.PursuitConflictError):
        _parchear(_FILA)

    pursuits.append_fila_acta_event.assert_not_called()


def test_patch_sin_fila_acta_ni_la_valida_ni_la_anota(pursuits: MagicMock) -> None:
    _parchear(None)

    pursuits.validar.assert_not_called()
    pursuits.append_fila_acta_event.assert_not_called()
    pursuits.update.assert_called_once()


def test_la_ficha_lleva_las_puntuaciones_de_su_lote_en_la_adjudicacion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    esperado = PuntuacionesActa(estado="pendiente", lotes=[])
    adjudicaciones, licitaciones = MagicMock(), MagicMock()
    adjudicaciones.list_for_licitacion.return_value = [_adjudicado("2", _ASAP)]
    licitaciones.get_by_id.return_value = {"estado": "ADJ"}
    puntuaciones = MagicMock(return_value=esperado)
    monkeypatch.setattr(pursuits_mod, "_adj_repo", adjudicaciones)
    monkeypatch.setattr(pursuits_mod, "_lic_repo", licitaciones)
    monkeypatch.setattr(pursuits_mod._repo, "es_anticipada", lambda _pursuit_id: False)
    monkeypatch.setattr(
        pursuits_mod, "identidad_fiscal_o_vacia", lambda *_a, **_k: IdentidadFiscal()
    )
    monkeypatch.setattr(pursuits_mod, "puntuaciones_de_pursuit", puntuaciones)

    fila: Any = _ACTUAL
    adjudicacion = pursuits_mod._adjudicacion_detectada(fila, organization_id=_ORG)

    assert adjudicacion is not None and adjudicacion.puntuaciones == esperado
    puntuaciones.assert_called_once_with(
        licitacion_id=_LIC, organization_id=_ORG, pursuit_id=_PURSUIT, lote_pursuit="2"
    )


def test_puntuaciones_de_la_ficha_son_fail_open(monkeypatch: pytest.MonkeyPatch) -> None:
    puntuaciones = MagicMock(side_effect=RuntimeError("BD caída"))
    monkeypatch.setattr(pursuits_mod, "puntuaciones_de_pursuit", puntuaciones)
    fila: Any = _ACTUAL

    assert pursuits_mod._puntuaciones(fila, _ORG) is None
    # Sin organización resuelta ni se intenta.
    assert pursuits_mod._puntuaciones(fila, None) is None
    puntuaciones.assert_called_once()


def test_importar_services_pursuits_no_arrastra_rag_ni_llm() -> None:
    """La API no carga el cliente del modelo al arrancar por leer las puntuaciones."""
    codigo = (
        "import sys, services.pursuits;"
        "print({'services.rag.fact_sheet', 'services.puntuaciones_acta_reglas', 'llm.client'}"
        " & sys.modules.keys())"
    )
    resultado = subprocess.run(  # intérprete propio y código constante
        [sys.executable, "-c", codigo],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert resultado.stdout.strip().endswith("set()"), resultado.stderr[-500:] + resultado.stdout


# ── Perfil de un competidor por criterio ─────────────────────────────────────


def _acta(
    licitacion: str,
    precio: tuple[float, float],
    tecnica: tuple[float, float],
    **campos: Any,
) -> list[PuntuacionDeLicitador]:
    """Las filas (puntos, máximo) de precio y técnica de un licitador en un acta."""
    comunes: Any = {"licitacion_id": licitacion, "lote_numero": None, "excluida": False, **campos}
    return [
        {**comunes, "puntos": puntos, "puntos_max": maximo, "es_precio": es_precio}
        for (puntos, maximo), es_precio in ((precio, True), (tecnica, False))
    ]


def test_sin_filas_no_hay_perfil() -> None:
    assert resumir_por_criterio([]) is None


_SIN_CLASIFICAR: Any = {
    "licitacion_id": "B",
    "lote_numero": None,
    "puntos": 99,
    "puntos_max": 100,
    "es_precio": None,
    "excluida": False,
}


@pytest.mark.parametrize(
    ("filas", "actas", "excluida", "precio", "tecnica"),
    [
        # Media de porcentajes por acta: 1.000 puntos no tapan a dos actas de 100.
        pytest.param(
            [
                *_acta("A", (1000, 1000), (0, 1000)),
                *_acta("B", (0, 100), (100, 100)),
                *_acta("C", (50, 100), (50, 100)),
            ],
            3,
            0,
            (3, 50.0),
            (3, 50.0),
            id="cada_acta_pesa_lo_mismo",
        ),
        pytest.param(
            [*_acta("A", (55, 55), (20, 45)), *_acta("B", (50, 55), (30, 45))],
            2,
            0,
            (2, None),
            (2, None),
            id="por_debajo_del_minimo_no_hay_media",
        ),
        pytest.param(
            [
                *_acta("A", (55, 55), (45, 45)),
                *_acta("B", (55, 55), (45, 45)),
                *_acta("C", (55, 55), (45, 45)),
                *_acta("D", (0, 55), (0, 45), excluida=True),
            ],
            4,
            1,
            (3, 100.0),
            (3, 100.0),
            id="la_excluida_se_cuenta_y_no_puntua",
        ),
        pytest.param(
            [
                *_acta("A", (10, 20), (5, 10), lote_numero="1"),
                *_acta("A", (20, 20), (10, 10), lote_numero="2"),
                *_acta("B", (15, 20), (5, 10)),
                # Sin clasificar, y sin máximo: fuera de las medias.
                _SIN_CLASIFICAR,
                {**_SIN_CLASIFICAR, "puntos": 7, "puntos_max": None, "es_precio": True},
            ],
            3,
            0,
            (3, 75.0),
            (3, 66.7),
            id="cada_lote_es_un_acta",
        ),
    ],
)
def test_perfil_por_criterio(
    filas: list[PuntuacionDeLicitador],
    actas: int,
    excluida: int,
    precio: tuple[int, float | None],
    tecnica: tuple[int, float | None],
) -> None:
    perfil = resumir_por_criterio(filas)

    assert perfil is not None
    assert (perfil.actas, perfil.excluida, perfil.min_actas) == (actas, excluida, MIN_ACTAS_PERFIL)
    assert (perfil.precio.actas, perfil.precio.pct_medio) == precio
    assert (perfil.tecnica.actas, perfil.tecnica.pct_medio) == tecnica


def _presentacion(adjudicaciones: list[tuple[str | None, str]], *tambien: str) -> PresentacionRow:
    return cast(
        "PresentacionRow",
        {
            "licitacion_id": _LIC,
            "titulo": "Soporte",
            "organo": "Ayuntamiento",
            "lote_numero": "1",
            "oferta": 900.0,
            "excluida": False,
            "presentados": [_ADELANTE_N, _ASAP_N, *tambien],
            "adjudicaciones": [
                {"lote_numero": lote, "nombre": nombre, "importe": 800.0, "fecha": "2026-11-20"}
                for lote, nombre in adjudicaciones
            ],
        },
    )


@pytest.mark.parametrize(
    ("adjudicaciones", "ganadoras"),
    [
        pytest.param([("1", _ADELANTE)], [_ADELANTE], id="gana_otra_del_acta"),
        pytest.param([("LOTE 01", _ADELANTE)], [_ADELANTE], id="el_lote_escrito_de_otra_forma"),
        pytest.param([(None, _ADELANTE)], [_ADELANTE], id="adjudicacion_sin_lote"),
        pytest.param([("2", _ADELANTE)], None, id="gano_otro_lote"),
        pytest.param([("1", _ASAP)], None, id="la_gano_ella"),
        pytest.param(
            [("1", _ADELANTE), ("1", _ASAP)], None, id="adjudicada_a_las_dos_no_es_perdida"
        ),
        # Puede ser la misma empresa con otro nombre, o una UTE en la que va.
        pytest.param([("1", "UTE ASAP-ADELANTE")], None, id="la_ganadora_no_esta_en_el_acta"),
        pytest.param(
            [("1", _ADELANTE), ("1", "UTE ASAP-BETA")], None, id="una_de_las_dos_no_esta_en_el_acta"
        ),
        pytest.param([], None, id="sin_adjudicatario_publicado"),
    ],
)
def test_solo_se_da_por_perdida_la_que_gano_otra_del_acta(
    adjudicaciones: list[tuple[str | None, str]],
    ganadoras: list[str] | None,
) -> None:
    resultado = perdidas([_presentacion(adjudicaciones)] * 2, {_ASAP_N})

    assert [p.ganadoras for p in resultado] == ([ganadoras] if ganadoras else [])


def test_con_varias_ganadoras_no_se_suma_ni_se_elige_un_importe() -> None:
    (perdida,) = perdidas(
        [_presentacion([("1", _ADELANTE), ("1", "Tercera SL")], "TERCERA")],
        {_ASAP_N},
    )

    assert perdida.ganadoras == [_ADELANTE, "Tercera SL"]
    assert (perdida.importe_adjudicado, perdida.oferta) == (None, 900.0)
