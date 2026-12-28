"""Resolución incremental de órganos en la pipeline (ADR-032 §C)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, timedelta
from functools import partial
from types import SimpleNamespace

import pytest

from db.database import connect, connect_read
from db.repositories import organos as repo
from scheduler.pipeline_pasos_impl import _run_organos_resolve
from scheduler.pipeline_runs import CANONICAL_STEPS
from services.analytics.quality import get_quality
from services.organos import decidir_revision, normalizar, resolver, resolver_pendientes
from tests.escenarios import sembrar_licitacion

_pasada = partial(resolver_pendientes, max_grafias=50, presupuesto_s=60)

#: Se parecen a 0,91 (10 de 11 palabras): sospecha, no fusión.
_DIRECCION = "Dirección General de Economía y Hacienda del Mando de Apoyo Logístico"
_DIRECCION_LARGA = f"{_DIRECCION} Militar"


def _hace(dias: int) -> str:
    return (date.today() - timedelta(days=dias)).isoformat()


def _sembrar(id_externo: str, organo: str, **campos: object) -> None:
    """Reciente: la cobertura de /analytics/quality mira los últimos 90 días."""
    fechas = {"fecha_publicacion": _hace(30), "fecha_extraccion": _hace(30)}
    sembrar_licitacion(id_externo, id_externo, organo_contratacion=organo, **{**fechas, **campos})


def _crear_organo(nombre: str) -> int:
    return repo.crear(nombre_canonico=nombre, nombre_normalizado=str(normalizar(nombre)))


@pytest.fixture()
def corpus(tmp_db):
    _sembrar("L-1", "Ayuntamiento de Madrid")
    _sembrar("L-2", "AYUNTAMIENTO DE MADRID")
    _sembrar("L-3", "Excmo. Ayuntamiento de Madrid")
    _sembrar("L-4", "Diputación Provincial de Sevilla")
    return tmp_db


def _organo_ids() -> dict[str, int | None]:
    with connect_read() as c:
        return dict(c.execute("SELECT id_externo, organo_id FROM licitaciones").fetchall())


def test_pasada_crea_el_maestro_y_asigna_las_grafias(corpus) -> None:
    resumen = _pasada()

    assert resumen.grafias_vistas == 4
    assert resumen.creadas == 2  # Madrid y Sevilla
    assert resumen.por_nombre == 2  # las dos variantes de Madrid colapsan
    assert resumen.filas_actualizadas == 4
    assert not resumen.agotado_por_tiempo
    ids = _organo_ids()
    assert None not in ids.values()
    assert ids["L-1"] == ids["L-2"] == ids["L-3"] != ids["L-4"]

    segunda = _pasada()
    assert (segunda.grafias_vistas, segunda.filas_actualizadas) == (0, 0)


def test_respeta_la_cuenta_y_deja_el_resto_para_la_siguiente(corpus) -> None:
    assert _pasada(max_grafias=1).grafias_vistas == 1
    # Cada grafía asigna solo sus filas: las otras tres quedan para la siguiente.
    assert list(_organo_ids().values()).count(None) == 3


def test_la_grafia_se_asigna_por_lotes_hasta_agotarla(corpus) -> None:
    for i in range(4):
        _sembrar(f"M-{i}", "Ayuntamiento de Madrid")
    assert _pasada(max_grafias=1, batch=2).filas_actualizadas == 5  # L-1 y las cuatro nuevas
    ids = _organo_ids()
    assert ids["L-1"] is not None
    assert ids["L-2"] is None  # otra caja: es otra grafía y la resuelve su propia fila


def test_la_asignacion_de_la_pasada_usa_el_indice_del_organo(
    corpus, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Igualar por ``lower(btrim(...))`` recorría la tabla entera en cada grafía."""
    asignaciones: list[tuple[str, tuple[object, ...]]] = []

    @contextmanager
    def _connect():
        with connect() as c:

            def _execute(sql, params=()):
                if sql.startswith("UPDATE licitaciones"):
                    asignaciones.append((sql, params))
                return c.execute(sql, params)

            yield SimpleNamespace(execute=_execute)

    monkeypatch.setattr(repo, "connect", _connect)
    _pasada()

    sql, params = asignaciones[0]
    with connect() as c:
        c.execute("SET LOCAL enable_seqscan = off")
        plan = "\n".join(str(f[0]) for f in c.execute(f"EXPLAIN {sql}", params).fetchall())
    # Sin recorridos secuenciales, un predicado sin índice saldría como `Filter`.
    assert "Index Cond: (organo_contratacion = " in plan


def test_lo_que_espera_revision_no_vuelve_a_salir(corpus) -> None:
    _sembrar("D-1", _DIRECCION)
    _pasada()
    # Dos formas de escribir la misma grafía dudosa.
    _sembrar("D-2", _DIRECCION_LARGA)
    _sembrar("D-3", _DIRECCION_LARGA.upper())

    assert _pasada().encoladas_revision == 2
    assert repo.revision_pendiente_count() == 1
    assert _pasada().grafias_vistas == 0

    # Al decidir se asignan las dos, y lo que llegue después resuelve solo.
    [pendiente] = repo.listar_pendientes()
    decision = decidir_revision(pendiente["id"], aceptar=True)
    assert decision is not None and decision.filas_asignadas == 2
    _sembrar("D-4", _DIRECCION_LARGA)
    assert _pasada().por_nombre == 1


def test_una_revision_hermana_no_retiene_lo_ya_decidido(tmp_db) -> None:
    """La cola guarda una fila por candidato: decidir una deja las demás pendientes."""
    alias = str(normalizar(_DIRECCION_LARGA))
    sin_tildes = "Direccion General de Economia y Hacienda del Mando de Apoyo Logistico Militar"
    assert normalizar(sin_tildes) == alias
    candidatos = [_crear_organo(nombre) for nombre in (_DIRECCION, "Otro órgano")]
    for candidato, grafia in zip(candidatos, (_DIRECCION_LARGA, sin_tildes), strict=True):
        repo.encolar_revision(
            nombre_original=grafia,
            alias_normalizado=alias,
            dir3=None,
            candidato_organo_id=candidato,
            score=0.9,
        )
    _sembrar("H-1", _DIRECCION_LARGA)
    _sembrar("H-2", sin_tildes)
    assert _pasada().grafias_vistas == 0

    [primera] = [p for p in repo.listar_pendientes() if p["candidato_organo_id"] == candidatos[0]]
    decidir_revision(primera["id"], aceptar=True)

    assert repo.revision_pendiente_count() == 1
    assert _pasada().por_nombre == 1
    assert _organo_ids() == {"H-1": candidatos[0], "H-2": candidatos[0]}


def test_el_gemelo_entra_entre_los_candidatos_aunque_haya_cientos(tmp_db) -> None:
    """Sin orden, el ``LIMIT`` dejaba fuera al gemelo y se creaba un duplicado."""
    for i in range(80):
        _crear_organo(f"Dirección General número {i}")
    gemelo = _crear_organo(_DIRECCION)

    resolucion = resolver(_DIRECCION_LARGA)

    assert resolucion is not None
    assert (resolucion.via, resolucion.candidato_id) == ("revision", gemelo)


def test_presupuesto_agotado_se_declara(corpus) -> None:
    resumen = _pasada(presupuesto_s=-1)
    assert resumen.agotado_por_tiempo
    assert resumen.grafias_vistas == 0


def test_dry_run_cuenta_sin_escribir(corpus) -> None:
    resumen = _pasada(aplicar=False)
    assert (resumen.grafias_vistas, resumen.filas_actualizadas) == (4, 0)
    assert set(_organo_ids().values()) == {None}


def test_el_paso_canonico_va_antes_del_precalculo() -> None:
    """Su tier lo fija ``test_s2_step_tiers.py``."""
    assert CANONICAL_STEPS.index("organos_resolve") < CANONICAL_STEPS.index("kpi_precompute")


def test_el_paso_corre_y_quality_publica_cobertura_y_cola(corpus) -> None:
    antes = get_quality()
    assert (antes.organos_cobertura_pct, antes.organos_revision_pendiente) == (0.0, 0)

    assert _run_organos_resolve() == "ok"
    assert _run_organos_resolve() == "skipped"

    despues = get_quality()
    assert (despues.organos_cobertura_pct, despues.organos_revision_pendiente) == (100.0, 0)


def test_la_cobertura_usa_la_extraccion_cuando_falta_la_publicacion(tmp_db) -> None:
    """Sin fecha de publicación cuenta por la de extracción; con ella, solo por ella."""
    _sembrar("reciente", "A")
    _sembrar("extraida-hace-poco", "B", fecha_publicacion=None)
    _sembrar("extraida-hace-un-anio", "C", fecha_publicacion=None, fecha_extraccion=_hace(365))
    _sembrar("publicada-hace-un-anio", "D", fecha_publicacion=_hace(365))

    assert repo.cobertura(desde=_hace(90)) == {"total": 2, "resueltos": 0, "sin_resolver": 2}
