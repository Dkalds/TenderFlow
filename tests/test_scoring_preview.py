"""Vista previa del Radar con un perfil sin guardar (``previsualizar``), sin BD.

Responde «¿qué cambia si muevo esto?»: se comparan el perfil de prueba y el
guardado sobre el mismo universo. Y dice qué conviene afinar en él.

Caso de uso: CU-17 (``docs/casos-de-uso.md``).
"""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import patch

import pytest

import services.analytics.scoring as sc_mod
from services.analytics.scoring import ScoringProfile
from services.perfil import vista_previa
from services.perfil.encaje import encaje_de
from shared.cache import reset_cache
from tests.test_analytics_scoring import (
    _fila,
    _patch_dismissals,
    _patch_signals,
    _repo_data,
    _rows,
)

#: Todo el peso en lo que distingue a las filas impares de `_rows`: su título
#: lleva «consultoría» y el de las pares no.
_PRUEBA = ScoringProfile(
    weights={"afinidad": 70, "importe": 30},
    afinidad_keywords=["consultoría"],
)
_PRUEBA_GUARDADA = {
    "weights": {"afinidad": 70, "importe": 30},
    "afinidad_keywords": ["consultoría"],
    "cpvs": None,
    "importe_min": None,
    "importe_max": None,
}


def _previa(
    perfil: ScoringProfile,
    *,
    guardado: dict | None = None,
    filas: int | list[dict] = 30,
    vistas: list[str] | None = None,
    con_alerta: set[str] | None = None,
    un_anio: Callable[[str], int | None] | None = None,
    **kwargs,
):
    comp, marg = _patch_signals()
    with (
        _repo_data(_rows(filas) if isinstance(filas, int) else filas),
        comp,
        marg,
        _patch_dismissals(kwargs.pop("descartadas", [])),
        patch.object(sc_mod, "_ambito_como_filtros", return_value=sc_mod.LicitacionesFilters()),
        patch("db.repositories.user_profiles.get_user_profile", return_value=guardado),
        patch("db.notifications.titulos_de_fichas_vistas", return_value=vistas or []),
        patch.object(vista_previa, "_palabras_con_alerta", return_value=con_alerta or set()),
        patch.object(vista_previa, "_salieron_en_un_anio", un_anio or (lambda _termino: 4)),
    ):
        return vista_previa.previsualizar(perfil, user_id=1, organization_id=4, **kwargs)


@pytest.mark.parametrize(
    ("perfil", "guardado"),
    [
        pytest.param(ScoringProfile(), None, id="los pesos globales"),
        pytest.param(_PRUEBA, _PRUEBA_GUARDADA, id="el perfil ya guardado"),
    ],
)
def test_probar_lo_que_ya_aplica_no_mueve_nada(perfil: ScoringProfile, guardado: dict | None):
    previa = _previa(perfil, guardado=guardado)

    assert previa.total_scored == 30
    assert previa.salen == []
    assert [o.posicion for o in previa.opportunities] == list(range(1, 11))
    assert all(o.posicion_actual == o.posicion for o in previa.opportunities)
    assert all(o.score_actual == o.score for o in previa.opportunities)


def test_el_perfil_de_prueba_reordena_y_dice_quien_sale():
    previa = _previa(_PRUEBA)

    impares = {f"L{i:03d}" for i in range(1, 30, 2)}
    assert {o.id_externo for o in previa.opportunities} <= impares
    assert [o.posicion for o in previa.opportunities] == list(range(1, 11))
    scores = [o.score for o in previa.opportunities]
    assert scores == sorted(scores, reverse=True)
    assert previa.afinidad_origen == "perfil"

    # Hoy (pesos globales, sin palabras clave) manda el importe, que crece con
    # el índice: entre las diez primeras hay pares, y esas son las que salen.
    assert previa.salen
    for desplazada in previa.salen:
        assert desplazada.id_externo not in impares
        assert desplazada.posicion_actual <= 10 < desplazada.posicion
    puestos_actuales = [o.posicion_actual for o in previa.salen]
    assert puestos_actuales == sorted(puestos_actuales)


def test_el_puesto_actual_es_el_del_ranking_que_sirve_el_radar():
    comp, marg = _patch_signals()
    with _repo_data(_rows(30)), comp, marg:
        radar = sc_mod.get_scoring(sc_mod.ScoringFilters(limit=500))
    en_radar = {o.id_externo: (n, o.score) for n, o in enumerate(radar.opportunities, start=1)}

    previa = _previa(_PRUEBA)

    for o in [*previa.opportunities, *previa.salen]:
        assert (o.posicion_actual, o.score_actual) == en_radar[o.id_externo]


def test_lo_descartado_en_el_radar_no_entra_en_la_vista_previa():
    descartadas = ["L029", "L027", "L025"]

    previa = _previa(_PRUEBA, descartadas=descartadas)

    assert previa.total_scored == 27
    assert not {o.id_externo for o in previa.opportunities} & set(descartadas)


def test_lo_que_ya_tiene_oportunidad_no_entra_en_la_vista_previa():
    """La Bandeja no lo enseña: la muestra prometería filas que no van a salir."""
    with patch(
        "db.repositories.pursuits.PursuitRepository.licitacion_ids", return_value={"L029", "L027"}
    ):
        previa = _previa(_PRUEBA)

    assert previa.total_scored == 28
    assert not {o.id_externo for o in previa.opportunities} & {"L029", "L027"}


def test_el_limite_acota_las_dos_listas():
    previa = _previa(_PRUEBA, limit=3)

    assert len(previa.opportunities) == 3
    assert len(previa.salen) <= 3


def test_fuera_de_rango_baja_el_score_de_la_prueba_y_no_el_actual():
    """El rango de importe solo existe en el perfil de prueba: resta ahí."""
    previa = _previa(ScoringProfile(importe_max=50_000.0), limit=25)

    por_id = {o.id_externo: o for o in [*previa.opportunities, *previa.salen]}
    # L029 vale 300.000 €: fuera del rango de la prueba, dentro de «sin rango».
    assert por_id["L029"].score < por_id["L029"].score_actual


def test_sin_universo_la_vista_previa_sale_vacia():
    previa = _previa(_PRUEBA, filas=0)

    assert (previa.opportunities, previa.salen, previa.total_scored) == ([], [], 0)


def _varias(titulo: str, n: int, desde: int = 0, **campos) -> list[dict]:
    return [
        _fila(f"{titulo[:3]}-{desde + i:03d}", titulo=titulo, ccaa="Madrid", **campos)
        for i in range(n)
    ]


def _hallazgos(previa) -> list[tuple[str, str, int]]:
    return [(h.codigo, h.termino, h.cuenta) for h in previa.chequeo]


def test_cuenta_lo_que_es_para_ti_y_de_donde_viene():
    perfil = ScoringProfile(
        afinidad_keywords=["SAP", "consultoría"], cpvs=["72260000"], excluidas=["hardware"]
    )
    filas = [
        _fila("P1", titulo="Soporte SAP", ccaa="Madrid", importe=200_000.0),
        _fila("P2", titulo="Consultoría SAP", ccaa="Aragón", importe=300_000.0),
        _fila("P3", titulo="Aplicaciones", ccaa=None, cpv="72262000"),
        _fila("P4", titulo="Hardware SAP", ccaa="Madrid"),
        _fila("P5", titulo="Jardinería", ccaa="Madrid"),
    ]

    previa = _previa(perfil, filas=filas)

    assert (previa.para_ti, previa.total_scored) == (3, 5)
    assert sum(previa.bandas.model_dump().values()) == 3
    assert [(p.termino, p.abiertas, p.solo) for p in previa.palabras] == [
        ("SAP", 3, 1),
        ("consultoría", 1, 0),
    ]
    assert [(c.codigo, c.abiertas) for c in previa.cpvs] == [("72260000", 1)]
    assert previa.cpvs[0].nombre
    assert [(e.termino, e.licitaciones) for e in previa.excluidas] == [("hardware", 1)]
    assert {c.ccaa: c.para_ti for c in previa.comunidades} == {"Madrid": 1, "Aragón": 1}
    assert previa.sin_comunidad == 1
    assert {p.id_externo: p.encaje for p in previa.puntos}["P4"] == "excluida"
    assert {o.id_externo for o in previa.primeras} == {"P1", "P2", "P3"}


def test_lo_que_lleva_una_palabra_apartada_sale_del_ranking_de_la_prueba():
    previa = _previa(ScoringProfile(excluidas=["consultoría"]), limit=25)

    impares = {f"L{i:03d}" for i in range(1, 30, 2)}
    assert not {o.id_externo for o in previa.opportunities} & impares
    assert {o.id_externo for o in previa.salen} == impares & {f"L{i:03d}" for i in range(5, 30)}


def test_las_primeras_dicen_su_puesto_con_el_perfil_guardado_o_que_son_nuevas():
    guardado = {**_PRUEBA_GUARDADA, "afinidad_keywords": ["SAP"]}
    filas = [
        _fila("A", titulo="SAP", importe=100_000.0),
        _fila("B", titulo="SAP y Oracle", importe=200_000.0),
        _fila("C", titulo="Oracle", importe=300_000.0),
    ]

    previa = _previa(ScoringProfile(afinidad_keywords=["Oracle"]), guardado=guardado, filas=filas)

    puestos = {o.id_externo: o.posicion_actual for o in previa.primeras}
    assert puestos == {"B": 1, "C": None}


def test_el_chequeo_dice_lo_que_sobra_lo_que_se_pierde_y_lo_que_no_trae_nada():
    perfil = ScoringProfile(
        afinidad_keywords=["mantenimiento", "SAP", "SuccessFactors"], importe_max=3_000_000
    )
    filas = [
        *_varias("Mantenimiento de equipos", 101, importe=50_000.0),
        *_varias("SAP S/4HANA", 3, importe=100_000.0),
        _fila("G1", titulo="SAP", importe=4_200_000.0, organo_contratacion="Renfe"),
        _fila("G2", titulo="SAP", importe=11_000_000.0, organo_contratacion="ENAIRE"),
    ]

    previa = _previa(perfil, filas=filas)

    assert _hallazgos(previa) == [
        ("palabra_amplia", "mantenimiento", 101),
        ("importe_max_corto", "SAP", 2),
        ("palabra_sin_abiertas", "SuccessFactors", 4),
    ]
    corto = previa.chequeo[1]
    assert corto.subir_a == 15_000_000
    assert [(e.organo_contratacion, e.importe) for e in corto.ejemplos] == [
        ("ENAIRE", 11_000_000.0),
        ("Renfe", 4_200_000.0),
    ]


def test_una_palabra_con_alerta_no_vuelve_a_pedir_que_la_avises():
    perfil = ScoringProfile(afinidad_keywords=["SAP", "SuccessFactors"])
    filas = _varias("SAP", 3)

    previa = _previa(perfil, filas=filas, con_alerta={"successfactors"})

    assert previa.chequeo == []
    assert [p.con_alerta for p in previa.palabras] == [False, True]


def test_si_no_se_puede_contar_el_ano_la_vista_previa_sale_sin_ese_dato():
    """Recorre un año de anuncios: puede cancelarla el techo de la sentencia."""
    perfil = ScoringProfile(afinidad_keywords=["SAP", "SuccessFactors"])
    # La cuenta se guarda un día, y otra prueba del mismo proceso puede haberla hecho.
    reset_cache("perfil")
    with patch(
        "db.repositories.watchlist_rules.contar_matches", side_effect=RuntimeError("cancelada")
    ):
        previa = _previa(perfil, filas=_varias("SAP", 3), un_anio=vista_previa._salieron_en_un_anio)

    assert previa.para_ti == 3
    assert previa.chequeo == []


def test_sugiere_palabras_de_lo_que_abres_y_aparta_las_de_lo_que_te_sale():
    perfil = ScoringProfile(afinidad_keywords=["SAP"], excluidas=["hardware"])
    filas = [
        *_varias("Consultoría SAP", 3),
        *_varias("Migración a Azure", 2),
        *_varias("Suministro de hardware SAP", 1),
    ]

    previa = _previa(
        perfil, filas=filas, vistas=["Migración a Azure", "Azure", "Oracle", "Hardware SAP"]
    )

    # Oracle no tiene ninguna abierta y «hardware» y «SAP» ya están en el perfil.
    assert [(s.termino, s.licitaciones) for s in previa.sugerencias.anadir] == [
        ("Azure", 2),
        ("migración", 2),
    ]
    assert [(s.termino, s.licitaciones) for s in previa.sugerencias.apartar] == [("consultoría", 3)]


@pytest.mark.parametrize(
    ("campos", "encaje", "arreglo"),
    [
        pytest.param({"titulo": "SAP"}, "para_ti", None, id="para_ti"),
        pytest.param(
            {"titulo": "SAP y hardware"}, "excluida", ("excluida", "hardware"), id="apartada"
        ),
        pytest.param(
            {"titulo": "Licencias de Oracle"},
            "sin_coincidencia",
            ("palabra", "Oracle"),
            id="anade_su_palabra",
        ),
        pytest.param(
            {"titulo": "Servicio de apoyo", "cpv": "72212000"},
            "sin_coincidencia",
            ("cpv", "72212000"),
            id="o_su_cpv",
        ),
        pytest.param(
            {"titulo": "SAP", "ccaa": "Galicia"}, "zona", ("ccaa", "Galicia"), id="su_comunidad"
        ),
        pytest.param(
            {"titulo": "SAP", "importe": 1_200_000.0},
            "importe_max",
            ("importe_max", 1_500_000.0),
            id="el_escalon_en_que_cabe",
        ),
        pytest.param(
            {"titulo": "SAP", "importe": 3e8},
            "importe_max",
            ("importe_max", None),
            id="sin_maximo",
        ),
        pytest.param(
            {"titulo": "SAP", "importe": 12_000.0},
            "importe_min",
            ("importe_min", 10_000.0),
            id="el_escalon_que_no_la_deja_fuera",
        ),
    ],
)
def test_por_que_una_licitacion_es_para_ti_y_que_la_haria_serlo(campos, encaje, arreglo):
    perfil = ScoringProfile(
        afinidad_keywords=["SAP"],
        ccaa=["Madrid"],
        excluidas=["hardware"],
        importe_min=50_000,
        importe_max=1_000_000,
    )
    comp, marg = _patch_signals()
    with (
        _repo_data([_fila("L1", **{"ccaa": "Madrid", **campos})]),
        comp,
        marg,
        patch("services.perfil.encaje.fuera_de_la_bandeja", return_value=None),
    ):
        resultado = encaje_de("L1", perfil, user_id=1, organization_id=4)
        assert encaje_de("OTRA", perfil, user_id=1, organization_id=4) is None

    assert resultado is not None
    assert resultado.encaje == encaje
    assert (resultado.arreglo and (resultado.arreglo.campo, resultado.arreglo.valor)) == arreglo
