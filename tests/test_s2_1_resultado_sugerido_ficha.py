"""S2.1 — la propuesta de cierre por NIF llega de verdad a la ficha.

`services/pursuit_awards.sugerir_resultado` existía y estaba probada desde
#274, pero ningún llamador de producción la usaba: `PursuitAdjudicacionDetectada`
se construía sin `resultado_sugerido` y el campo salía `null` siempre. Estos
tests fijan el cableado —que la ficha lo calcule con la organización que mira—
y el límite del cableado: propone, no cierra.

No tocan Postgres: se sustituye el repositorio de `organization_nifs`, que es
lo único que baja a la BD en esta cadena.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

import pytest

import services.pursuit_awards as awards
import services.pursuits as mod

# NIFs con el formato fiscal español. Constantes y no en línea por lo mismo que
# en `tests/test_s2_pursuit_awards_nif.py`: detect-secrets los lee como cadenas
# de alta entropía y el pragma tiene que quedar pegado al literal.
_NIF_PROPIO = "B12345678"  # pragma: allowlist secret
_NIF_AJENO = "A87654321"  # pragma: allowlist secret

_ORGANIZACION = 7


@contextmanager
def _identidad_declarada(*, nifs: list[str], empresa_ids: list[int] | None = None) -> Iterator[Any]:
    """Sustituye la lectura de ``organization_nifs`` por una identidad fija."""
    with (
        patch.object(awards._nif_repo, "nifs", return_value=list(nifs)) as lector,
        patch.object(awards._nif_repo, "empresa_ids", return_value=list(empresa_ids or [])),
    ):
        yield lector


def _fila(**extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": 5,
        "organization_id": _ORGANIZACION,
        "licitacion_id": "LIC-1",
        "status": "submitted",
    }
    base.update(extra)
    return base


def _adjudicaciones(nif: str | None) -> list[dict[str, Any]]:
    return [
        {
            "nombre": "Adjudicataria SL",
            "nif": nif,
            "importe_adjudicado": 100_000.0,
            "fecha_adjudicacion": "2026-08-20T00:00:00",
            "n_ofertas_recibidas": 3,
            "lote_id": None,
        }
    ]


@contextmanager
def _adjudicacion_publicada(nif: str | None) -> Iterator[None]:
    with (
        patch.object(mod._adj_repo, "list_for_licitacion", return_value=_adjudicaciones(nif)),
        patch.object(mod._lic_repo, "get_by_id", return_value={"estado": "ADJ"}),
    ):
        yield


@pytest.mark.parametrize(
    ("nif_publicado", "esperado"),
    [(_NIF_PROPIO, "won"), (_NIF_AJENO, "lost"), (None, None)],
)
def test_la_ficha_propone_el_resultado_calculado_por_nif(
    nif_publicado: str | None, esperado: str | None
) -> None:
    """El caso que el DTO declaraba y el backend nunca rellenaba."""
    with _adjudicacion_publicada(nif_publicado), _identidad_declarada(nifs=[_NIF_PROPIO]):
        detectada = mod._adjudicacion_detectada(_fila(), organization_id=_ORGANIZACION)

    assert detectada is not None
    assert detectada.resultado_sugerido == esperado


def test_una_organizacion_sin_nifs_declarados_no_recibe_propuesta() -> None:
    """`None` es «no lo sé», no «no ganó»: es el comportamiento previo a S2.1."""
    with _adjudicacion_publicada(_NIF_AJENO), _identidad_declarada(nifs=[]):
        detectada = mod._adjudicacion_detectada(_fila(), organization_id=_ORGANIZACION)

    assert detectada is not None and detectada.resultado_sugerido is None


def test_sin_organizacion_resuelta_no_se_consulta_la_identidad() -> None:
    """El ámbito lo pone quien llama; sin él no se inventa una organización."""
    with _adjudicacion_publicada(_NIF_PROPIO), _identidad_declarada(nifs=[_NIF_PROPIO]) as lector:
        detectada = mod._adjudicacion_detectada(_fila())

    assert detectada is not None and detectada.resultado_sugerido is None
    lector.assert_not_called()


def test_proponer_no_es_cerrar() -> None:
    """La propuesta viaja junto al cierre pendiente: la persona sigue decidiendo."""
    with _adjudicacion_publicada(_NIF_PROPIO), _identidad_declarada(nifs=[_NIF_PROPIO]):
        abierta = mod._adjudicacion_detectada(_fila(), organization_id=_ORGANIZACION)
        cerrada = mod._adjudicacion_detectada(_fila(status="won"), organization_id=_ORGANIZACION)

    assert abierta is not None and cerrada is not None
    assert abierta.resultado_sugerido == "won" and abierta.cierre_pendiente is True
    # En una oportunidad ya cerrada la propuesta sigue siendo sólo contexto.
    assert cerrada.resultado_sugerido == "won" and cerrada.cierre_pendiente is False


def test_un_fallo_leyendo_los_nifs_no_tumba_la_ficha() -> None:
    """La propuesta es información añadida; la adjudicación ya se muestra sin ella."""
    with (
        _adjudicacion_publicada(_NIF_PROPIO),
        patch.object(awards._nif_repo, "nifs", side_effect=RuntimeError("BD caída")),
    ):
        detectada = mod._adjudicacion_detectada(_fila(), organization_id=_ORGANIZACION)

    assert detectada is not None
    assert detectada.resultado_sugerido is None
    assert detectada.importe_total == 100_000.0


# ── Con varios lotes, solo cuenta el que se persigue ────────────────────────


def _fila_adjudicada(
    nif: str, importe: float, lote: str | None, nombre: str = "Adjudicataria SL"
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


#: Lote 1 perdido por 90.000 y lote 2 ganado por 490.000.
_DOS_LOTES = [
    _fila_adjudicada(_NIF_AJENO, 90_000.0, "1"),
    _fila_adjudicada(_NIF_PROPIO, 490_000.0, "2"),
]


def _detectar(filas: list[dict[str, Any]], **pursuit: Any) -> Any:
    with (
        patch.object(mod._adj_repo, "list_for_licitacion", return_value=filas),
        patch.object(mod._lic_repo, "get_by_id", return_value={"estado": "ADJ"}),
        patch.object(mod, "_puntuaciones", return_value=None),
        _identidad_declarada(nifs=[_NIF_PROPIO]),
    ):
        return mod._adjudicacion_detectada(_fila(**pursuit), organization_id=_ORGANIZACION)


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
    filas = [_fila_adjudicada(_NIF_PROPIO, 490_000.0, ajena)]

    assert _detectar(filas, lote_numero="1") is None


def test_el_expediente_entero_propone_el_importe_de_lo_que_ganamos() -> None:
    """Sin lote perseguido, el lote que ganó otro no es importe nuestro."""
    detectada = _detectar(_DOS_LOTES)

    assert detectada.resultado_sugerido == "won"
    assert detectada.importe_total == 580_000.0
    assert detectada.importe_sugerido == 490_000.0


def test_sin_reconocernos_entre_varias_adjudicaciones_no_se_propone_importe() -> None:
    filas = [_fila_adjudicada(_NIF_AJENO, 90_000.0, "1"), _fila_adjudicada("", 490_000.0, "2")]

    assert _detectar(filas).importe_sugerido is None
    # Con una sola adjudicación no hay duda de cuál sería la nuestra.
    assert _detectar(filas[:1]).importe_sugerido == 90_000.0


@pytest.mark.parametrize("lote", [None, "2"])
def test_una_ute_no_suma_su_importe_una_vez_por_miembro(lote: str | None) -> None:
    """La fuente repite el importe íntegro en la fila de cada miembro."""
    ute = [
        _fila_adjudicada(_NIF_PROPIO, 490_000.0, lote, "Nosotros SL"),
        _fila_adjudicada(_NIF_AJENO, 490_000.0, lote, "Socia SA"),
    ]
    detectada = _detectar(ute, lote_numero=lote)

    assert detectada.importe_total == 490_000.0
    assert detectada.importe_sugerido == 490_000.0
    assert [a.nombre for a in detectada.adjudicatarios] == ["Nosotros SL", "Socia SA"]


def test_el_detalle_pasa_la_organizacion_ya_resuelta() -> None:
    """El cableado real: `_detalle` conoce el ámbito validado, la fila no.

    Se comprueba aquí porque es justo lo que faltaba en #274 — la función
    existía, nadie le pasaba la organización— y porque usar
    `row["organization_id"]` en vez del ámbito resuelto sería confiar en la
    fila para decidir contra qué identidad se cruza.
    """
    fila_detalle: dict[str, Any] = {
        "id": 5,
        "organization_id": _ORGANIZACION,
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
        mod._detalle(fila_detalle, _ORGANIZACION, 5)

    assert detectada.call_args.kwargs["organization_id"] == _ORGANIZACION
