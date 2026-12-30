"""Bajas de documentos que la fuente ya no lista (``retirado_at``), sobre el planificador puro."""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.documentos import _planificar_documentos
from db.upsert import DocumentoReferencia


def _fila(id_: int, huella: str, *, origen: str | None = "pscp", retirado: bool = False) -> Any:
    return {
        "id": id_,
        "licitacion_id": "pscp:1",
        "tipo": "legal",
        "uri": f"https://contractaciopublica.cat/portal-api/descarrega-document/{id_}/{huella}",
        "filename": None,
        "source_hash": huella,
        "status": "extracted",
        "error_detail": None,
        "origen": origen,
        "retirado": retirado,
    }


def _ref(id_: int, huella: str) -> DocumentoReferencia:
    return DocumentoReferencia(tipo="legal", uri=_fila(id_, huella)["uri"], source_hash=huella)


def _plan(refs, filas, origen="pscp", **kwargs) -> Any:
    ahora = "2026-12-01T00:00:00Z"
    kwargs = {"lista_completa": True} | kwargs
    return _planificar_documentos("pscp:1", refs, filas, ahora, origen, **kwargs)


NUEVA, VIEJA = _ref(2, "NUEVA123"), _fila(1, "VIEJA123")


def test_con_la_lista_entera_se_retira_la_version_que_la_fuente_ya_no_lista() -> None:
    plan = _plan([NUEVA], [VIEJA, _fila(2, "NUEVA123")])
    assert (plan.retirar, plan.reactivar) == ([1], [])


def test_sin_decir_que_la_lista_es_entera_no_se_retira_nada() -> None:
    plan = _planificar_documentos("pscp:1", [NUEVA], [VIEJA], "2026-12-01T00:00:00Z", "pscp")
    assert plan.retirar == []


@pytest.mark.parametrize(
    ("refs", "filas", "origen"),
    [
        ([], [VIEJA], "pscp"),
        # Un pliego del ATOM o de origen desconocido no es de la pasada de la PSCP.
        ([NUEVA], [_fila(1, "DELATOM1", origen="placsp"), _fila(3, "X", origen=None)], "pscp"),
        ([NUEVA], [_fila(1, "VIEJA123", origen=None)], None),
    ],
    ids=["lista_vacia", "de_otra_pasada", "sin_origen"],
)
def test_ni_con_la_lista_entera_se_retira(refs, filas, origen) -> None:
    assert _plan(refs, filas, origen).retirar == []


def test_lo_que_vuelve_a_listarse_se_reactiva_y_lo_ya_retirado_no_se_vuelve_a_retirar() -> None:
    plan = _plan(
        [_ref(1, "VUELVE12")],
        [_fila(1, "VUELVE12", retirado=True), _fila(2, "YAFUERA1", retirado=True)],
    )
    assert (plan.retirar, plan.reactivar) == ([], [1])


def test_la_misma_uri_con_otro_hash_no_se_da_de_baja() -> None:
    """La referencia no se escribe, pero la fuente sigue listando ese enlace: la fila no
    puede quedarse sin pliego."""
    referencia = DocumentoReferencia(tipo="legal", uri=VIEJA["uri"], source_hash="DESPUES1")
    plan = _plan([referencia], [VIEJA])
    assert (plan.retirar, plan.inserts) == ([], [])
