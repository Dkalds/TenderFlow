"""La ficha propone el cierre por NIF con la organización que mira: propone, no cierra.

Sin Postgres: se sustituyen los repositorios que lee ``_adjudicacion_detectada``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock, patch

import pytest

import services.pursuit_awards as awards
import services.pursuits as mod

_NIF_PROPIO = "B12345678"  # pragma: allowlist secret
_NIF_AJENO = "A87654321"  # pragma: allowlist secret

_ORGANIZACION = 7


def _adjudicada(
    nif: str | None,
    importe: float = 100_000.0,
    lote: str | None = None,
    nombre: str = "Adjudicataria SL",
) -> dict[str, Any]:
    return {
        "nombre": nombre,
        "nif": nif,
        "importe_adjudicado": importe,
        "fecha_adjudicacion": "2026-08-20T00:00:00",
        "n_ofertas_recibidas": 3,
        "lote_id": None if lote is None else 100 + int(lote),
        "lote_numero": lote,
    }


def _detectar(
    filas: list[dict[str, Any]],
    *,
    nifs: Mock | None = None,
    organization_id: int | None = _ORGANIZACION,
    **pursuit: Any,
) -> Any:
    """La adjudicación detectada; ``nifs`` sustituye la lectura de ``organization_nifs``."""
    fila = {
        "id": 5,
        "organization_id": _ORGANIZACION,
        "licitacion_id": "LIC-1",
        "status": "submitted",
        **pursuit,
    }
    with (
        patch.object(mod._adj_repo, "list_for_licitacion", return_value=filas),
        patch.object(mod._lic_repo, "get_by_id", return_value={"estado": "ADJ"}),
        patch.object(mod._repo, "es_anticipada", return_value=False),
        patch.object(mod, "_puntuaciones", return_value=None),
        patch.object(awards._nif_repo, "nifs", nifs or Mock(return_value=[_NIF_PROPIO])),
        patch.object(awards._nif_repo, "empresa_ids", return_value=[]),
    ):
        return mod._adjudicacion_detectada(fila, organization_id=organization_id)


@pytest.mark.parametrize(
    ("nif_publicado", "declarados", "esperado"),
    [
        (_NIF_PROPIO, [_NIF_PROPIO], "won"),
        (_NIF_AJENO, [_NIF_PROPIO], "lost"),
        (None, [_NIF_PROPIO], None),
        # Sin NIF declarado, `None` es «no lo sé», no «no ganó».
        (_NIF_AJENO, [], None),
    ],
    ids=["propio", "ajeno", "sin_nif_publicado", "sin_nifs_declarados"],
)
def test_la_ficha_propone_el_resultado_calculado_por_nif(
    nif_publicado: str | None, declarados: list[str], esperado: str | None
) -> None:
    detectada = _detectar([_adjudicada(nif_publicado)], nifs=Mock(return_value=declarados))
    assert detectada.resultado_sugerido == esperado


@pytest.mark.parametrize("status", ["preparing", "submitted", "won"])
@pytest.mark.parametrize("sda_vivo", [True, False])
def test_las_admitidas_en_un_sda_vivo_no_son_un_resultado(status: str, sda_vivo: bool) -> None:
    detectada = _detectar([_adjudicada(_NIF_AJENO)], status=status, admite_empresas=sda_vivo)
    assert (detectada is None) is sda_vivo


def test_sin_organizacion_resuelta_no_se_consulta_la_identidad() -> None:
    lector = Mock(return_value=[_NIF_PROPIO])
    detectada = _detectar([_adjudicada(_NIF_PROPIO)], nifs=lector, organization_id=None)

    assert detectada.resultado_sugerido is None
    lector.assert_not_called()


@pytest.mark.parametrize(("status", "pendiente"), [("submitted", True), ("won", False)])
def test_proponer_no_es_cerrar(status: str, pendiente: bool) -> None:
    detectada = _detectar([_adjudicada(_NIF_PROPIO)], status=status)

    assert detectada.resultado_sugerido == "won"
    assert detectada.cierre_pendiente is pendiente


def test_un_fallo_leyendo_los_nifs_no_tumba_la_ficha() -> None:
    detectada = _detectar(
        [_adjudicada(_NIF_PROPIO)], nifs=Mock(side_effect=RuntimeError("BD caída"))
    )

    assert detectada.resultado_sugerido is None
    assert detectada.importe_total == 100_000.0


def test_un_fallo_leyendo_el_acta_no_tumba_la_ficha() -> None:
    fila = {"id": 5, "licitacion_id": "LIC-1"}
    with patch.object(
        mod, "puntuaciones_de_pursuit", side_effect=RuntimeError("BD caída")
    ) as lectura:
        assert mod._puntuaciones(fila, None) is None
        lectura.assert_not_called()  # sin organización resuelta no se lee
        assert mod._puntuaciones(fila, _ORGANIZACION) is None
        lectura.assert_called_once()


# ── Con varios lotes, solo cuenta el que se persigue ────────────────────────

_DOS_LOTES = [_adjudicada(_NIF_AJENO, 90_000.0, "1"), _adjudicada(_NIF_PROPIO, 490_000.0, "2")]


@pytest.mark.parametrize(
    ("lote", "resultado", "importe"), [("1", "lost", 90_000.0), ("2", "won", 490_000.0)]
)
def test_el_cierre_de_un_lote_no_lo_decide_otro(lote: str, resultado: str, importe: float) -> None:
    detectada = _detectar(_DOS_LOTES, lote_numero=lote)

    assert detectada.resultado_sugerido == resultado
    assert detectada.importe_total == importe
    assert len(detectada.adjudicatarios) == 1


@pytest.mark.parametrize("ajena", ["2", None])
def test_un_lote_sin_adjudicacion_propia_no_propone_cierre(ajena: str | None) -> None:
    """Ni la de otro lote ni la que no dice de cuál es: la regla de la agenda."""
    assert _detectar([_adjudicada(_NIF_PROPIO, 490_000.0, ajena)], lote_numero="1") is None


def test_el_expediente_entero_propone_el_importe_de_lo_que_ganamos() -> None:
    """Sin lote perseguido, el lote que ganó otro no es importe nuestro."""
    detectada = _detectar(_DOS_LOTES)

    assert detectada.resultado_sugerido == "won"
    assert detectada.importe_total == 580_000.0
    assert detectada.importe_sugerido == 490_000.0


def test_sin_reconocernos_entre_varias_adjudicaciones_no_se_propone_importe() -> None:
    filas = [_adjudicada(_NIF_AJENO, 90_000.0, "1"), _adjudicada("", 490_000.0, "2")]

    assert _detectar(filas).importe_sugerido is None
    # Con una sola adjudicación no hay duda de cuál sería la nuestra.
    assert _detectar(filas[:1]).importe_sugerido == 90_000.0


@pytest.mark.parametrize("lote", [None, "2"])
def test_una_ute_no_suma_su_importe_una_vez_por_miembro(lote: str | None) -> None:
    """La fuente repite el importe íntegro en la fila de cada miembro."""
    ute = [
        _adjudicada(_NIF_PROPIO, 490_000.0, lote, "Nosotros SL"),
        _adjudicada(_NIF_AJENO, 490_000.0, lote, "Socia SA"),
    ]
    detectada = _detectar(ute, lote_numero=lote)

    assert detectada.importe_total == 490_000.0
    assert detectada.importe_sugerido == 490_000.0
    assert [a.nombre for a in detectada.adjudicatarios] == ["Nosotros SL", "Socia SA"]


def test_el_detalle_pasa_la_organizacion_ya_resuelta() -> None:
    """El ámbito validado, no el ``organization_id`` de la fila."""
    fila: dict[str, Any] = {
        "id": 5,
        "organization_id": 99,
        "licitacion_id": "LIC-1",
        "status": "submitted",
        "decision": "go",
        "outcome": "pending",
        "identified_at": "2026-07-30T10:00:00Z",
        "created_at": "2026-07-30T10:00:00Z",
        "updated_at": "2026-07-30T10:00:00Z",
        "version": 4,
    }
    with (
        patch.object(mod._repo, "list_events", return_value=[]),
        patch.object(mod, "_adjudicacion_detectada", return_value=None) as detectada,
    ):
        mod._detalle(fila, _ORGANIZACION, 5)

    assert detectada.call_args.kwargs["organization_id"] == _ORGANIZACION
