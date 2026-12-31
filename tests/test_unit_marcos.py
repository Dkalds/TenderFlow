"""Los admitidos de un acuerdo marco, en su pieza pura (CU-36).

La fuente publica una fila por adjudicatario y lote; el marco se lee por
empresas. El recorrido por la API está en ``tests/test_escenario_marcos.py``.
"""

from __future__ import annotations

import pytest

from db.repositories.marcos import FilaAdmitido
from services.marcos import agrupar_admitidos, referencia_legible
from services.pursuit_awards import IdentidadFiscal

NIF_PROPIO = "B11223344"  # pragma: allowlist secret -- NIF de prueba
PROPIA = IdentidadFiscal(nifs=frozenset({NIF_PROPIO}), empresa_ids=frozenset({42}))


def _fila(
    nombre: str, nif: str | None, lote: str | None = None, empresa_id: int | None = None
) -> FilaAdmitido:
    return FilaAdmitido(nombre=nombre, nif=nif, empresa_id=empresa_id, lote_numero=lote)


ACME = _fila("Acme SL", "A28000001")
BETA = _fila("Beta SA", None, empresa_id=7)


def test_una_empresa_en_tres_lotes_cuenta_una_vez() -> None:
    admitidos, _ = agrupar_admitidos(
        [
            _fila("Acme SL", "A28000001", "1"),
            _fila("Acme SL", "a-28000001", "3"),
            _fila("ACME, S.L.", "A28000001", "2"),
            _fila("Beta SA", "A28000002", "1"),
        ],
        PROPIA,
    )

    assert [(a.nombre, a.lotes) for a in admitidos] == [
        ("Acme SL", ["1", "2", "3"]),
        ("Beta SA", ["1"]),
    ]


def test_la_misma_empresa_publicada_con_nif_y_sin_el_cuenta_una_vez() -> None:
    """El maestro la resolvió en las dos filas; la fuente solo dio el NIF en una."""
    admitidos, _ = agrupar_admitidos(
        [
            _fila("Acme SL", "A28000001", "1", empresa_id=7),
            _fila("ACME S.L.", None, "2", empresa_id=7),
        ],
        PROPIA,
    )

    assert [(a.nif, a.lotes) for a in admitidos] == [("A28000001", ["1", "2"])]


def test_la_organizacion_admitida_va_la_primera() -> None:
    admitidos, admitida = agrupar_admitidos([ACME, _fila("Zeta Mi Empresa SL", NIF_PROPIO)], PROPIA)

    assert admitida is True
    assert [(a.nombre, a.es_tu_organizacion) for a in admitidos] == [
        ("Zeta Mi Empresa SL", True),
        ("Acme SL", False),
    ]


@pytest.mark.parametrize(
    ("filas", "identidad", "admitida"),
    [
        ([ACME], IdentidadFiscal(), None),
        ([ACME, BETA], PROPIA, False),
        # Uno sin NIF ni empresa resuelta podría ser la organización: no se sabe.
        ([ACME, BETA, _fila("Empresa sin NIF publicado", None)], PROPIA, None),
        ([_fila("Mi Empresa SL", None, empresa_id=42)], PROPIA, True),
        ([], PROPIA, None),
    ],
    ids=["sin-nif-declarado", "todos-identificados", "uno-sin-identificar", "maestro", "vacio"],
)
def test_solo_se_afirma_lo_que_se_puede_saber(
    filas: list[FilaAdmitido], identidad: IdentidadFiscal, admitida: bool | None
) -> None:
    admitidos, respuesta = agrupar_admitidos(filas, identidad)

    assert respuesta is admitida
    assert len(admitidos) == len(filas)


def test_la_referencia_de_un_marco_que_no_esta_se_da_como_se_busca_en_su_fuente() -> None:
    assert referencia_legible("ted:649072-2024") == "TED 649072-2024"
    pscp = "pscp:a99ff7ce-d6e4-4908-b23e-5b56c64b29c8:1431-0003/2025"
    assert referencia_legible(pscp) == "PSCP 1431-0003/2025"
    assert referencia_legible("sin-prefijo") == "sin-prefijo"
