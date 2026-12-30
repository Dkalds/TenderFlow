"""Anti-fuga y emparejamiento del etiquetado de retención (``services/ml/retencion_labels.py``).

El sector público re-licita con antelación, así que la sucesora puede adjudicarse antes
del fin del contrato original. Lo que no puede es entrar en el histórico de las features
de su propio par: comparte órgano y CPV-4, y solo contaría cuando la ganó el incumbente,
es decir, cuando ``label == 1``. Se ve montando el mismo par dos veces, cambiando solo
quién gana la sucesora: si una feature se mueve, codifica el target.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

import services.ml.retencion_labels as rl
from tests.retencion_comun import adjudicacion, cerrar_ventanas, construir, por_fecha


@pytest.fixture(autouse=True)
def _ventanas_cerradas(monkeypatch):
    cerrar_ventanas(monkeypatch)


# ── Fuga: la sucesora anticipada no entra en sus propias features ────────────


@pytest.mark.parametrize(
    "fechas_sucesora",
    [["2024-08-15"], ["2024-08-01", "2024-08-15"]],
    ids=["un lote", "multilote"],
)
def test_sucesora_anticipada_no_cambia_las_features_segun_el_label(fechas_sucesora):
    """Con varios lotes el ancla corta en el elegido, pero otra fila del MISMO
    expediente es anterior: se excluye por ``licitacion_id`` y no solo por fecha."""

    def _par(ganadora: int) -> rl.ParRetencion:
        [par] = construir(
            [
                adjudicacion("OLD", 7, "2022-01-01"),
                adjudicacion("C1", 7, "2023-01-10", "2025-01-10"),
                *(adjudicacion("C1-SIG", ganadora, fecha) for fecha in fechas_sucesora),
            ]
        )
        return par

    retenido, perdido = _par(7), _par(99)

    assert (retenido.label, perdido.label) == (1, 0)
    for columna in ("contratos_previos_organo", "antiguedad_relacion_meses", "cuota_segmento"):
        assert retenido.features[columna] == perdido.features[columna], (
            f"{columna} depende del label: fuga de etiqueta"
        )
    # OLD y el propio C1, ambos anteriores al ancla.
    assert retenido.features["contratos_previos_organo"] == 2.0
    # Hasta el ancla, min(fin, adjudicación de la sucesora), y no hasta el vencimiento.
    assert retenido.features["antiguedad_relacion_meses"] == pytest.approx(957 / 30.0, abs=0.01)
    # La clave de segmento del baseline de scoring.
    assert (retenido.cpv4, retenido.organo) == ("7200", "Ayuntamiento de Madrid")


# ── Ventana asimétrica ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fecha", "margenes", "empareja"),
    [
        ("2024-01-05", {}, False),  # 12 meses antes no es una renovación, es otro contrato
        ("2024-01-05", {"anticipacion_meses": 18}, True),
        ("2026-05-01", {}, True),  # ~16 meses después
        ("2026-08-01", {}, False),  # ~19 meses después
    ],
)
def test_la_ventana_de_sucesion_es_de_6_meses_antes_a_18_despues(fecha, margenes, empareja):
    pares = construir(
        [adjudicacion("C1", 7, "2022-01-10", "2025-01-10"), adjudicacion("C2", 7, fecha)],
        **margenes,
    )
    assert [p.sucesor_id for p in pares] == (["C2"] if empareja else [])


# ── La sucesora se reconoce por el título ────────────────────────────────────

_GATEWAY = "Asistencia técnica para el mantenimiento de Gateway en entorno SAP"
_GATEWAY_BREVE = "Asistencia técnica de mantenimiento de Gateway en entorno SAP"
_ECC = "Asistencia técnica para el mantenimiento de ECC en entorno SAP"


def _c1(**campos: Any) -> dict[str, Any]:
    """El contrato que vence: el incumbente es la empresa 7."""
    return adjudicacion("C1", campos.pop("empresa_id", 7), "2020-01-10", "2022-01-10", **campos)


def _sucesoras(*filas: dict[str, Any]) -> list[tuple[str, str, int]]:
    """``(contrato, sucesora, label)``, con otros títulos de fondo.

    Los de fondo dan a cada palabra un peso parecido al real: «mantenimiento»
    está en todas partes y «Gateway» en ninguna.
    """
    fondo = [
        adjudicacion(
            f"F{i}",
            50 + i,
            "2019-01-01",
            organo=f"Otro {i}",
            titulo=f"Asistencia técnica para el mantenimiento de {cosa} en entorno SAP",
        )
        for i, cosa in enumerate(
            ("nóminas", "compras", "almacén", "contabilidad", "tesorería", "informes")
        )
    ]
    emparejados = rl._emparejar(por_fecha([*fondo, *filas]))
    return [(e.licitacion_id, e.sucesor_id, e.label) for e in emparejados]


@pytest.mark.parametrize(
    ("competidora", "renovacion", "sucesora", "label"),
    [
        pytest.param(
            adjudicacion("ECC", 99, "2022-01-15", titulo=_ECC),
            adjudicacion("C2", 7, "2022-04-01", titulo=_GATEWAY_BREVE.upper()),
            "C2",
            1,
            id="otro contrato más cercano no le quita el sitio",
        ),
        pytest.param(
            # Un contrato anual: la de título calcado es la del año siguiente.
            adjudicacion("C3", 7, "2023-01-20", titulo=_GATEWAY),
            adjudicacion("C2", 99, "2022-01-20", titulo=_GATEWAY_BREVE),
            "C2",
            0,
            id="la más cercana y no la de título idéntico",
        ),
        pytest.param(
            adjudicacion("BREVE", 7, "2022-02-01", titulo=_GATEWAY_BREVE),
            adjudicacion("IGUAL", 99, "2022-02-01", titulo=_GATEWAY),
            "IGUAL",
            0,
            id="a igual distancia, la de título más parecido",
        ),
    ],
)
def test_que_renovacion_gana(competidora, renovacion, sucesora, label):
    assert _sucesoras(_c1(titulo=_GATEWAY), competidora, renovacion) == [("C1", sucesora, label)]


@pytest.mark.parametrize(
    ("titulo", "empresa", "otro_titulo"),
    [(_GATEWAY, 99, _ECC), (_GATEWAY, 99, None), (_GATEWAY, 99, ""), (None, 7, "")],
    ids=["otro objeto", "sin título", "título vacío", "dos vacíos no se parecen"],
)
def test_un_vencimiento_sin_sucesora_clara_queda_fuera_y_no_cuenta_como_perdida(
    titulo, empresa, otro_titulo
):
    otra = adjudicacion("C2", empresa, "2022-01-15", titulo=otro_titulo)
    assert _sucesoras(_c1(titulo=titulo), otra) == []


@pytest.mark.parametrize("segundo_lote", ["2022-02-01", "2022-02-03"])
def test_en_una_renovacion_por_lotes_conserva_quien_repite_en_alguno(segundo_lote):
    assert _sucesoras(
        _c1(), adjudicacion("C2", 99, "2022-02-01"), adjudicacion("C2", 7, segundo_lote)
    ) == [("C1", "C2", 1)]


def test_un_ganador_sin_identificar_no_cuenta_como_perdida():
    """Puede ser el propio incumbente con otra grafía, pendiente de revisar."""
    sin_identificar = adjudicacion("C2", None, "2022-02-01")
    assert _sucesoras(_c1(), sin_identificar) == []
    # Tampoco lo reintenta otro lote del contrato: entraría solo si retiene.
    otro_lote = _c1(empresa_id=8)
    repite = adjudicacion("C2", 8, "2022-02-01")
    assert _sucesoras(_c1(), otro_lote, sin_identificar, repite) == []
    # Si el incumbente está en otro lote de la sucesora, no hay duda.
    assert _sucesoras(_c1(), sin_identificar, {**repite, "empresa_id": 7}) == [("C1", "C2", 1)]


def test_los_contratos_paralelos_con_el_mismo_titulo_no_se_emparejan():
    """Un lote por provincia: la sucesora de uno valdría igual para el otro."""
    sucesora = adjudicacion("C2", 99, "2022-02-01")
    assert _sucesoras(_c1(), sucesora) == [("C1", "C2", 0)]

    a_la_vez = adjudicacion("OTRA-PROVINCIA", 8, "2020-03-01")
    assert _sucesoras(_c1(), a_la_vez, sucesora) == []
    # El segundo lote del mismo expediente no es otro contrato.
    assert _sucesoras(_c1(), {**a_la_vez, "licitacion_id": "C1"}, sucesora) == [("C1", "C2", 0)]


@pytest.mark.parametrize(
    ("titulo", "se_empareja"),
    [
        ("SDA Suministro material informático", False),
        ("Sistema dinámico de adquisición de material informático", False),
        ("Contrato basado nº 2 de suministro de material informático", False),
        ("Pedido 44: Acuerdo Marco para el suministro de microinformática", False),
        # «basadas en» una tecnología no es un contrato basado.
        ("Mantenimiento de sistemas basados en tecnología ORACLE", True),
    ],
)
def test_un_contrato_basado_no_tiene_sucesora(titulo, se_empareja):
    pares = _sucesoras(_c1(titulo=titulo), adjudicacion("C2", 7, "2022-02-01", titulo=titulo))
    assert pares == ([("C1", "C2", 1)] if se_empareja else [])


@pytest.mark.parametrize("otros", [rl.MAX_CANDIDATAS - 1, rl.MAX_CANDIDATAS])
def test_en_una_central_de_compras_no_se_empareja(otros):
    pares = _sucesoras(
        _c1(),
        adjudicacion("C2", 7, "2022-02-01"),
        *(adjudicacion(f"X{i}", 9, "2022-03-01", titulo=f"Compra {i}") for i in range(otros)),
    )
    assert pares == ([("C1", "C2", 1)] if otros < rl.MAX_CANDIDATAS else [])


def test_descarta_las_adjudicaciones_con_fecha_imposible():
    """El módulo reparsea ``fecha_adjudicacion`` con el parser estricto en cuatro
    sitios: una sola fila basura tumba el batch si no se filtra en la carga."""
    filas = [
        {"licitacion_id": "a", "fecha_adjudicacion": "0019-12-10"},
        {"licitacion_id": "b", "fecha_adjudicacion": "2026-05-01"},
    ]
    with patch.object(rl._adj_repo, "load_para_retencion", return_value=filas):
        assert [f["licitacion_id"] for f in rl._cargar_adjudicaciones()] == ["b"]
