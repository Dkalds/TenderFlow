"""El listado de expedientes filtra por etiqueta de la organización, en servidor.

- el listado por offset, el cursor y la rama de texto libre devuelven el mismo
  universo con la etiqueta puesta (la rama FTS reescribe el `WHERE` a mano, y
  así es como un filtro se queda atrás sin que nadie lo note);
- la etiqueta es de la organización de quien pregunta: la de otra no trae nada,
  y pedir la organización ajena es un 403;
- sin `etiqueta`, `organization_id` no cambia el listado.
"""

from __future__ import annotations

import pytest

from db.repositories.licitaciones import LicitacionRepository
from shared.dto import FiltrosLicitacion
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import exigir


@pytest.fixture
def ana(client) -> Sesion:
    # `tecnologia` puesta: el listado solo enseña expedientes clasificados.
    sembrar_licitacion("EXP-ET-1", "Soporte SAP de nóminas", tecnologia="SAP")
    sembrar_licitacion("EXP-ET-2", "Licencias SAP para hacienda", tecnologia="SAP")
    sembrar_licitacion("EXP-ET-3", "Migración de Oracle a la nube", tecnologia="ORACLE")
    return abrir_sesion("ana.etiquetas@example.com", client)


def _etiquetar(sesion: Sesion, *ids: str, tipo: str = "favorito") -> int:
    org = {"organization_id": sesion.organization_id}
    creada = sesion.post("/etiquetas", params=org, json={"nombre": "Q4", "color": "#2563eb"})
    etiqueta_id = int(exigir(creada, 201)["id"])
    for objeto_id in ids:
        cuerpo = {"etiqueta_id": etiqueta_id, "objeto_tipo": tipo, "objeto_id": objeto_id}
        exigir(sesion.post("/etiquetas/aplicar", params=org, json=cuerpo))
    return etiqueta_id


def _ids(sesion: Sesion, ruta: str = "/licitaciones/cursor", **params: object) -> set[str]:
    return {item["id_externo"] for item in exigir(sesion.get(ruta, params=params))["items"]}


def test_cursor_offset_y_texto_libre_filtran_igual_por_etiqueta(ana) -> None:
    filtro = {
        "etiqueta": _etiquetar(ana, "EXP-ET-1", "EXP-ET-3"),
        "organization_id": ana.organization_id,
    }

    for ruta in ("/licitaciones/cursor", "/licitaciones"):
        assert _ids(ana, ruta, **filtro) == {"EXP-ET-1", "EXP-ET-3"}, ruta
        # Texto libre + etiqueta: la rama FTS también acota por la etiqueta.
        assert _ids(ana, ruta, **filtro, q="SAP") == {"EXP-ET-1"}, ruta
    # El total es el del conjunto etiquetado, no el del corpus: es lo que el pie
    # de Detalle pinta como «de N».
    cursor = ana.get("/licitaciones/cursor", params={**filtro, "with_total": "true"})
    assert exigir(cursor)["total"] == 2


def test_solo_cuentan_las_etiquetas_puestas_a_expedientes(ana) -> None:
    """Una oportunidad con el mismo texto de id no es un expediente etiquetado."""
    q4 = _etiquetar(ana, "EXP-ET-2", tipo="oportunidad")

    assert _ids(ana, etiqueta=q4, organization_id=ana.organization_id) == set()


def test_la_etiqueta_de_otra_organizacion_no_trae_nada(ana) -> None:
    q4 = _etiquetar(ana, "EXP-ET-1")
    bea = abrir_sesion("bea.aislada@example.com")

    # Con su propia organización, la etiqueta de Ana no casa con nada suyo.
    assert _ids(bea, etiqueta=q4, organization_id=bea.organization_id) == set()
    # Pedir la organización de Ana es pedir datos de otro cliente.
    ajena = {"etiqueta": q4, "organization_id": ana.organization_id}
    exigir(bea.get("/licitaciones/cursor", params=ajena), 403)


def test_sin_etiqueta_la_organizacion_no_cambia_el_listado(ana) -> None:
    todos = {"EXP-ET-1", "EXP-ET-2", "EXP-ET-3"}
    assert _ids(ana) == _ids(ana, organization_id=ana.organization_id) == todos


def test_una_etiqueta_sin_organizacion_no_llega_a_filtrar() -> None:
    """El repositorio no filtra por un id de etiqueta a secas: los ids son globales."""
    with pytest.raises(ValueError, match="organización"):
        LicitacionRepository._base_filters(FiltrosLicitacion(etiqueta_id=3))
