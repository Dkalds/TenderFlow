"""Anti-fuga del etiquetado de retención (``services/ml/retencion_labels.py``).

El emparejamiento vencimiento→sucesora admite sucesoras adjudicadas **antes**
del fin del contrato original: el sector público re-licita con antelación. Lo
que no puede pasar es que esa sucesora entre en el histórico con el que se
calculan las features de su propio par — comparte órgano normalizado y CPV-4
por construcción, así que se cuela en ``contratos_previos_organo``,
``antiguedad_relacion_meses`` y ``cuota_segmento`` **solo cuando la ganó el
incumbente**, es decir, exactamente cuando ``label == 1``.

La forma de verlo sin depender de números concretos: montar el mismo par dos
veces, cambiando únicamente quién gana la sucesora, y exigir que las features
salgan idénticas. Si alguna se mueve, esa feature codifica el target.

Todo con datos inyectados (sin Postgres): la frontera con la BD la fija
``tests/test_retencion_labels_db_boundary.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

import services.ml.retencion_labels as rl
from services.dedupe import normalize_organo


@pytest.fixture(autouse=True)
def _ventanas_cerradas(monkeypatch):
    """Estos tests fijan el emparejamiento, no la censura: todas las ventanas
    cuentan como cerradas. La censura tiene sus tests en
    ``tests/test_ml_retencion_censura.py``."""
    from datetime import datetime

    monkeypatch.setattr(rl, "_corte_de_datos", lambda _adj: datetime(2100, 1, 1))


_ORGANO = "Ayuntamiento de Madrid"
_CPV = "72000000"


def _adj(
    lic_id: str,
    *,
    empresa_id: int,
    fecha_adj: str,
    fecha_fin: str | None = None,
    organo: str = _ORGANO,
    cpv: str = _CPV,
    importe: float = 100_000.0,
    adjudicado: float = 90_000.0,
    titulo: str | None = "Servicio de soporte",
) -> dict[str, Any]:
    """Fila tal y como la devuelve ``AdjudicacionRepository.load_para_retencion``."""
    return {
        "licitacion_id": lic_id,
        "empresa_id": empresa_id,
        "nombre": f"Empresa {empresa_id}",
        "fecha_adjudicacion": fecha_adj,
        "importe_adjudicado": adjudicado,
        "organo": organo,
        "cpv": cpv,
        "ccaa": "Madrid",
        "importe": importe,
        "titulo": titulo,
        "fecha_fin_efectiva": fecha_fin,
    }


def _par_con_sucesora_anticipada(empresa_sucesora: int) -> rl.ParRetencion:
    """Par cuya sucesora se adjudica ~5 meses ANTES del vencimiento.

    ``empresa_sucesora`` es lo único que cambia entre la versión con
    ``label = 1`` y la de ``label = 0``.
    """
    adjudicaciones = [
        # Relación previa del incumbente con el órgano.
        _adj("OLD", empresa_id=7, fecha_adj="2022-01-01"),
        # Contrato original: vence el 2025-01-10.
        _adj("C1", empresa_id=7, fecha_adj="2023-01-10", fecha_fin="2025-01-10"),
        # Sucesora adjudicada antes del vencimiento (re-licitación anticipada).
        _adj("C1-SIG", empresa_id=empresa_sucesora, fecha_adj="2024-08-15"),
    ]
    pares = _construir(adjudicaciones)
    assert len(pares) == 1
    return pares[0]


def _construir(adjudicaciones: list[dict[str, Any]], **kwargs: Any) -> list[rl.ParRetencion]:
    """``construir_pares`` con el histórico inyectado (sin tocar Postgres)."""
    with (
        patch.object(rl, "_cargar_adjudicaciones", return_value=adjudicaciones),
        patch.object(rl, "_eventos_por_licitacion", return_value={}),
    ):
        return rl.construir_pares(**kwargs)


# ---------------------------------------------------------------------------
# Fuga: la sucesora anticipada no puede entrar en sus propias features
# ---------------------------------------------------------------------------


def test_sucesora_anticipada_no_cambia_las_features_segun_el_label():
    """Mismo par, distinto ganador de la sucesora: features idénticas.

    Con el ancla en ``fin`` (comportamiento anterior) la sucesora del caso
    positivo cumplía ``fecha_adjudicacion < fin``, mismo órgano y mismo CPV-4:
    ``contratos_previos_organo`` valía 3 con ``label = 1`` y 2 con
    ``label = 0``. Una feature que vale +1 exactamente cuando el target vale 1
    no es una feature, es el target.
    """
    retenido = _par_con_sucesora_anticipada(empresa_sucesora=7)
    perdido = _par_con_sucesora_anticipada(empresa_sucesora=99)

    assert retenido.label == 1
    assert perdido.label == 0
    for columna in ("contratos_previos_organo", "antiguedad_relacion_meses", "cuota_segmento"):
        assert retenido.features[columna] == perdido.features[columna], (
            f"{columna} depende del label: fuga de etiqueta"
        )
    # Y el valor es el correcto: OLD y el propio C1, ambos anteriores al ancla.
    assert retenido.features["contratos_previos_organo"] == 2.0


def test_el_ancla_se_adelanta_a_la_adjudicacion_de_la_sucesora():
    """La antigüedad se mide hasta el ancla, no hasta el vencimiento.

    Ancla = ``min(fin, adjudicación de la sucesora)`` = 2024-08-15; el primer
    contrato de la relación es de 2022-01-01, así que son ~31.9 meses y no los
    ~36.8 que salían midiendo hasta el vencimiento (2025-01-10).
    """
    par = _par_con_sucesora_anticipada(empresa_sucesora=7)
    antiguedad = par.features["antiguedad_relacion_meses"]
    assert antiguedad == pytest.approx(957 / 30.0, abs=0.01)
    assert antiguedad is not None and antiguedad < 36.0


def test_la_sucesora_multilote_tampoco_entra_por_su_lote_mas_antiguo():
    """Defensa en profundidad: la exclusión es por id, no solo por fecha.

    Un expediente multi-lote tiene varias filas en ``adjudicaciones``. El ancla
    corta en la fila que se eligió como sucesora, pero otra fila del MISMO
    expediente puede tener fecha anterior y colarse igual. Se excluye por
    ``licitacion_id``.
    """

    def _pares(empresa_sucesora: int) -> rl.ParRetencion:
        adjudicaciones = [
            _adj("OLD", empresa_id=7, fecha_adj="2022-01-01"),
            _adj("C1", empresa_id=7, fecha_adj="2023-01-10", fecha_fin="2025-01-10"),
            # Dos lotes del mismo expediente sucesor, adjudicados en días
            # distintos: el ancla cae en el más cercano al vencimiento.
            _adj("C1-SIG", empresa_id=empresa_sucesora, fecha_adj="2024-08-01"),
            _adj("C1-SIG", empresa_id=empresa_sucesora, fecha_adj="2024-08-15"),
        ]
        pares = _construir(adjudicaciones)
        assert len(pares) == 1
        return pares[0]

    retenido = _pares(empresa_sucesora=7)
    perdido = _pares(empresa_sucesora=99)

    assert (retenido.label, perdido.label) == (1, 0)
    assert retenido.features["contratos_previos_organo"] == 2.0
    for columna in ("contratos_previos_organo", "antiguedad_relacion_meses", "cuota_segmento"):
        assert retenido.features[columna] == perdido.features[columna], (
            f"{columna} depende del label: fuga de etiqueta"
        )


# ---------------------------------------------------------------------------
# Ventana asimétrica
# ---------------------------------------------------------------------------


def test_una_adjudicacion_muy_anterior_al_fin_no_es_sucesora():
    """12 meses antes del vencimiento no es una renovación, es otro contrato.

    Con la ventana simétrica de ±18 meses cualquier adjudicación del segmento
    en el año anterior al vencimiento se etiquetaba como sucesora.
    """
    adjudicaciones = [
        _adj("C1", empresa_id=7, fecha_adj="2022-01-10", fecha_fin="2025-01-10"),
        _adj("PARALELO", empresa_id=7, fecha_adj="2024-01-05"),
    ]
    assert _construir(adjudicaciones) == []


def test_la_ventana_hacia_adelante_sigue_siendo_de_18_meses():
    adjudicaciones = [
        _adj("C1", empresa_id=7, fecha_adj="2022-01-10", fecha_fin="2025-01-10"),
        _adj("C1-SIG", empresa_id=7, fecha_adj="2026-05-01"),  # ~16 meses después
    ]
    pares = _construir(adjudicaciones)
    assert [p.sucesor_id for p in pares] == ["C1-SIG"]


def test_los_margenes_de_la_ventana_son_configurables():
    """El margen de anticipación es un parámetro, no un número mágico."""
    adjudicaciones = [
        _adj("C1", empresa_id=7, fecha_adj="2022-01-10", fecha_fin="2025-01-10"),
        _adj("PARALELO", empresa_id=7, fecha_adj="2024-01-05"),
    ]
    pares = _construir(adjudicaciones, anticipacion_meses=18)
    assert [p.sucesor_id for p in pares] == ["PARALELO"]


# ---------------------------------------------------------------------------
# La sucesora se reconoce por el título
# ---------------------------------------------------------------------------

_GATEWAY = "Asistencia técnica para el mantenimiento de Gateway en entorno SAP"
_GATEWAY_BREVE = "Asistencia técnica de mantenimiento de Gateway en entorno SAP"
_ECC = "Asistencia técnica para el mantenimiento de ECC en entorno SAP"


def _sucesoras(*filas: dict[str, Any]) -> list[tuple[str, str, int]]:
    """``(contrato, sucesora, label)``, con otros títulos de fondo.

    Los de fondo dan a cada palabra un peso parecido al real: «mantenimiento»
    está en todas partes y «Gateway» en ninguna.
    """
    fondo = [
        _adj(f"F{i}", empresa_id=50 + i, fecha_adj="2019-01-01", organo=f"Otro {i}", titulo=t)
        for i, t in enumerate(
            f"Asistencia técnica para el mantenimiento de {cosa} en entorno SAP"
            for cosa in ("nóminas", "compras", "almacén", "contabilidad", "tesorería", "informes")
        )
    ]
    adjudicaciones = sorted([*fondo, *filas], key=lambda a: str(a["fecha_adjudicacion"]))
    return [(e.licitacion_id, e.sucesor_id, e.label) for e in rl._emparejar(adjudicaciones)]


def test_otro_contrato_mas_cercano_no_le_quita_el_sitio_a_la_renovacion():
    """Sin mirar el título ganaba ECC, de otra empresa: una pérdida que no hubo."""
    assert _sucesoras(
        _adj("C1", empresa_id=7, fecha_adj="2020-01-10", fecha_fin="2022-01-10", titulo=_GATEWAY),
        _adj("ECC", empresa_id=99, fecha_adj="2022-01-15", titulo=_ECC),
        _adj("C2", empresa_id=7, fecha_adj="2022-04-01", titulo=_GATEWAY_BREVE.upper()),
    ) == [("C1", "C2", 1)]


@pytest.mark.parametrize("titulo", [_ECC, None, ""])
def test_un_vencimiento_sin_sucesora_clara_queda_fuera_y_no_cuenta_como_perdida(titulo):
    filas = (
        _adj("C1", empresa_id=7, fecha_adj="2020-01-10", fecha_fin="2022-01-10", titulo=_GATEWAY),
        _adj("C2", empresa_id=99, fecha_adj="2022-01-15", titulo=titulo),
    )
    assert _sucesoras(*filas) == []


def test_dos_titulos_vacios_no_se_parecen():
    assert (
        _sucesoras(
            _adj("C1", empresa_id=7, fecha_adj="2020-01-10", fecha_fin="2022-01-10", titulo=None),
            _adj("C2", empresa_id=7, fecha_adj="2022-01-15", titulo=""),
        )
        == []
    )


def test_gana_la_renovacion_mas_cercana_y_no_la_de_titulo_identico():
    """Un contrato anual: la de título calcado es la del año siguiente."""
    assert _sucesoras(
        _adj("C1", empresa_id=7, fecha_adj="2020-01-10", fecha_fin="2021-01-10", titulo=_GATEWAY),
        _adj("C2", empresa_id=99, fecha_adj="2021-01-20", titulo=_GATEWAY_BREVE),
        _adj("C3", empresa_id=7, fecha_adj="2022-01-20", titulo=_GATEWAY),
    ) == [("C1", "C2", 0)]


def test_a_igual_distancia_gana_el_titulo_mas_parecido():
    assert _sucesoras(
        _adj("C1", empresa_id=7, fecha_adj="2020-01-10", fecha_fin="2022-01-10", titulo=_GATEWAY),
        _adj("BREVE", empresa_id=7, fecha_adj="2022-02-01", titulo=_GATEWAY_BREVE),
        _adj("IGUAL", empresa_id=99, fecha_adj="2022-02-01", titulo=_GATEWAY),
    ) == [("C1", "IGUAL", 0)]


@pytest.mark.parametrize("segundo_lote", ["2022-02-01", "2022-02-03"])
def test_en_una_renovacion_por_lotes_conserva_quien_repite_en_alguno(segundo_lote):
    assert _sucesoras(
        _adj("C1", empresa_id=7, fecha_adj="2020-01-10", fecha_fin="2022-01-10"),
        _adj("C2", empresa_id=99, fecha_adj="2022-02-01"),
        _adj("C2", empresa_id=7, fecha_adj=segundo_lote),
    ) == [("C1", "C2", 1)]


def test_un_ganador_sin_identificar_no_cuenta_como_perdida():
    """Puede ser el propio incumbente con otra grafía, pendiente de revisar."""
    c1 = _adj("C1", empresa_id=7, fecha_adj="2020-01-10", fecha_fin="2022-01-10")
    sin_identificar = {**_adj("C2", empresa_id=0, fecha_adj="2022-02-01"), "empresa_id": None}
    assert _sucesoras(c1, sin_identificar) == []
    # Tampoco lo reintenta otro lote del contrato: entraría solo si retiene.
    otro_lote = _adj("C1", empresa_id=8, fecha_adj="2020-01-10", fecha_fin="2022-01-10")
    repite = _adj("C2", empresa_id=8, fecha_adj="2022-02-01")
    assert _sucesoras(c1, otro_lote, sin_identificar, repite) == []
    # Si el incumbente está en otro lote de la sucesora, no hay duda.
    assert _sucesoras(c1, sin_identificar, {**repite, "empresa_id": 7}) == [("C1", "C2", 1)]


def test_los_contratos_paralelos_con_el_mismo_titulo_no_se_emparejan():
    """Un lote por provincia: la sucesora de uno valdría igual para el otro."""
    c1 = _adj("C1", empresa_id=7, fecha_adj="2020-01-10", fecha_fin="2022-01-10")
    sucesora = _adj("C2", empresa_id=99, fecha_adj="2022-02-01")
    assert _sucesoras(c1, sucesora) == [("C1", "C2", 0)]

    a_la_vez = _adj("OTRA-PROVINCIA", empresa_id=8, fecha_adj="2020-03-01")
    assert _sucesoras(c1, a_la_vez, sucesora) == []
    # El segundo lote del mismo expediente no es otro contrato.
    assert _sucesoras(c1, {**a_la_vez, "licitacion_id": "C1"}, sucesora) == [("C1", "C2", 0)]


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
    pares = _sucesoras(
        _adj("C1", empresa_id=7, fecha_adj="2020-01-10", fecha_fin="2022-01-10", titulo=titulo),
        _adj("C2", empresa_id=7, fecha_adj="2022-02-01", titulo=titulo),
    )
    assert pares == ([("C1", "C2", 1)] if se_empareja else [])


@pytest.mark.parametrize("otros", [rl.MAX_CANDIDATAS - 1, rl.MAX_CANDIDATAS])
def test_en_una_central_de_compras_no_se_empareja(otros):
    pares = _sucesoras(
        _adj("C1", empresa_id=7, fecha_adj="2020-01-10", fecha_fin="2022-01-10"),
        _adj("C2", empresa_id=7, fecha_adj="2022-02-01"),
        *(
            _adj(f"X{i}", empresa_id=9, fecha_adj="2022-03-01", titulo=f"Compra {i}")
            for i in range(otros)
        ),
    )
    assert pares == ([("C1", "C2", 1)] if otros < rl.MAX_CANDIDATAS else [])


# ---------------------------------------------------------------------------
# CPV-4 en el par (clave de segmento del baseline de scoring)
# ---------------------------------------------------------------------------


def test_el_par_expone_el_cpv4_con_el_que_se_segmenta():
    par = _par_con_sucesora_anticipada(empresa_sucesora=7)
    assert par.cpv4 == "7200"
    assert normalize_organo(par.organo) == normalize_organo(_ORGANO)


# ---------------------------------------------------------------------------
# Fechas imposibles en el histórico de adjudicaciones
# ---------------------------------------------------------------------------


def test_descarta_las_adjudicaciones_con_fecha_imposible():
    """El módulo reparsea ``fecha_adjudicacion`` con ``_fecha_dt`` en cuatro
    sitios —antigüedad de la relación, los dos extremos de la ventana de
    sucesión y el ancla anti-fuga—, y una sola fila basura tumba el batch.

    Es la misma familia de datos que mató el carril de baja el 2026-09-01
    (`0019-12-10` en el expediente `19/002/5-2`): #262 la filtró en
    ``_fecha_opt``, pero aquí seguía habiendo llamadas directas a
    ``_fecha_dt`` sobre columnas TEXT.
    """
    filas = [
        {"licitacion_id": "a", "fecha_adjudicacion": "0019-12-10"},
        {"licitacion_id": "b", "fecha_adjudicacion": "2026-05-01"},
    ]
    with patch.object(rl._adj_repo, "load_para_retencion", return_value=filas):
        cargadas = rl._cargar_adjudicaciones()

    assert [f["licitacion_id"] for f in cargadas] == ["b"]
