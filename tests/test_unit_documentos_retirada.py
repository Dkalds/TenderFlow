"""Bajas de documentos que la fuente ya no lista (``retirado_at``, v193).

Lo que se fija, sobre el planificador puro de ``upsert_meta``: solo se da de
baja con la lista entera, de la misma pasada y nunca con una lista vacía; lo
que la fuente vuelve a listar se reactiva; y una fila que sigue listada por su
URI —aunque con otro hash— no se pierde.
"""

from __future__ import annotations

from typing import Any

from db.repositories.documentos import _planificar_documentos
from db.upsert import DocumentoReferencia

_AHORA = "2026-12-01T00:00:00Z"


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
    return DocumentoReferencia(
        tipo="legal",
        uri=f"https://contractaciopublica.cat/portal-api/descarrega-document/{id_}/{huella}",
        source_hash=huella,
    )


def test_con_la_lista_entera_se_retira_la_version_que_la_fuente_ya_no_lista() -> None:
    plan = _planificar_documentos(
        "pscp:1",
        [_ref(2, "NUEVA123")],
        [_fila(1, "VIEJA123"), _fila(2, "NUEVA123")],
        _AHORA,
        "pscp",
        lista_completa=True,
    )
    assert (plan.retirar, plan.reactivar) == ([1], [])


def test_sin_lista_entera_no_se_retira_nada() -> None:
    plan = _planificar_documentos(
        "pscp:1", [_ref(2, "NUEVA123")], [_fila(1, "VIEJA123")], _AHORA, "pscp"
    )
    assert plan.retirar == []


def test_una_lista_vacia_no_retira_aunque_se_diga_entera() -> None:
    plan = _planificar_documentos(
        "pscp:1", [], [_fila(1, "VIEJA123")], _AHORA, "pscp", lista_completa=True
    )
    assert plan.retirar == []


def test_solo_se_retira_lo_de_la_misma_pasada() -> None:
    """Un pliego del ATOM o de origen desconocido no es de la pasada de la PSCP."""
    plan = _planificar_documentos(
        "pscp:1",
        [_ref(3, "NUEVA123")],
        [_fila(1, "DELATOM1", origen="placsp"), _fila(2, "SINORIG1", origen=None)],
        _AHORA,
        "pscp",
        lista_completa=True,
    )
    assert plan.retirar == []


def test_sin_origen_no_se_retira_nada() -> None:
    plan = _planificar_documentos(
        "pscp:1",
        [_ref(2, "NUEVA123")],
        [_fila(1, "VIEJA123", origen=None)],
        _AHORA,
        None,
        lista_completa=True,
    )
    assert plan.retirar == []


def test_lo_que_vuelve_a_listarse_se_reactiva_y_lo_ya_retirado_no_se_vuelve_a_retirar() -> None:
    plan = _planificar_documentos(
        "pscp:1",
        [_ref(1, "VUELVE12")],
        [_fila(1, "VUELVE12", retirado=True), _fila(2, "YAFUERA1", retirado=True)],
        _AHORA,
        "pscp",
        lista_completa=True,
    )
    assert (plan.retirar, plan.reactivar) == ([], [1])


def test_la_misma_uri_con_otro_hash_no_se_da_de_baja() -> None:
    """El contenido cambió bajo un enlace estable: la referencia no se escribe, pero la
    fuente sigue listando ese enlace, así que la fila no puede quedarse sin pliego."""
    fila = _fila(1, "ANTES123")
    referencia = DocumentoReferencia(tipo="legal", uri=fila["uri"], source_hash="DESPUES1")

    plan = _planificar_documentos(
        "pscp:1", [referencia], [fila], _AHORA, "pscp", lista_completa=True
    )

    assert (plan.retirar, plan.inserts) == ([], [])
