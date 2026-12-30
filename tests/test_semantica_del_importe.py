"""El importe dice de qué base es (C1.1, ADR-032, D21).

`scraper/codice_parser.py` tomaba `cbc:TaxExclusiveAmount` y, si faltaba, caía a
`cbc:TotalAmount`. El primero es la base **sin** IVA; el segundo lo **incluye**.
La fila guardaba un número y **no guardaba cuál de los dos fue**.

No es un error de precisión sino de significado: `bajas` calcula
`(importe - adjudicado) / importe` sobre una población en la que unas filas
llevan IVA y otras no, así que una baja del 21 % puede ser exactamente el
impuesto. Y `cbc:EstimatedOverallContractAmount` —el número con el que la Ley
9/2017 determina el procedimiento— no se extraía en absoluto.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

from lxml import etree

from scraper.codice_parser import (
    NS,
    TIPO_CON_IVA,
    TIPO_SIN_IVA,
    _importes_del_proyecto,
)

_PROJECT_XP = "./cac:ProcurementProject"


def _proyecto(*, sin_iva: str | None, con_iva: str | None, estimado: str | None) -> etree._Element:
    """Un `ProcurementProject` con los importes que se le pidan."""
    partes = []
    if sin_iva is not None:
        partes.append(
            f'<cbc:TaxExclusiveAmount currencyID="EUR">{sin_iva}</cbc:TaxExclusiveAmount>'
        )
    if con_iva is not None:
        partes.append(f'<cbc:TotalAmount currencyID="EUR">{con_iva}</cbc:TotalAmount>')
    if estimado is not None:
        partes.append(
            f'<cbc:EstimatedOverallContractAmount currencyID="EUR">{estimado}'
            "</cbc:EstimatedOverallContractAmount>"
        )
    xmlns = " ".join(f'xmlns:{p}="{u}"' for p, u in NS.items())
    xml = (
        f"<root {xmlns}><cac:ProcurementProject><cac:BudgetAmount>"
        + "".join(partes)
        + "</cac:BudgetAmount></cac:ProcurementProject></root>"
    )
    return etree.fromstring(xml.encode("utf-8"))


class TestExtraccion:
    def test_los_tres_importes_por_separado(self) -> None:
        """El fixture del criterio de aceptación: los tres presentes."""
        entry = _proyecto(sin_iva="100000.00", con_iva="121000.00", estimado="200000.00")
        importes = _importes_del_proyecto(entry, _PROJECT_XP)

        assert importes.base_sin_iva == 100_000.0
        assert importes.con_iva == 121_000.0
        assert importes.valor_estimado == 200_000.0
        assert importes.tipo == TIPO_SIN_IVA
        # `importe` es el alias de la base sin IVA: los consumidores existentes
        # (frontend, exports, scoring, vistas materializadas) no cambian.
        assert importes.importe == 100_000.0

    def test_sin_base_sin_iva_cae_a_con_iva_y_lo_dice(self) -> None:
        """El fallback se conserva; lo que cambia es que deja de ser invisible.

        Una fila con importe con IVA es más útil que una sin importe. Lo que no
        puede es entrar en un cálculo de baja como si fuera comparable.
        """
        entry = _proyecto(sin_iva=None, con_iva="121000.00", estimado=None)
        importes = _importes_del_proyecto(entry, _PROJECT_XP)

        assert importes.base_sin_iva is None
        assert importes.con_iva == 121_000.0
        assert importes.importe == 121_000.0
        assert importes.tipo == TIPO_CON_IVA

    def test_sin_ningun_importe_no_hay_tipo(self) -> None:
        """`None` (la fuente no publicó importe) es distinto de `desconocido`."""
        entry = _proyecto(sin_iva=None, con_iva=None, estimado=None)
        importes = _importes_del_proyecto(entry, _PROJECT_XP)

        assert importes.importe is None
        assert importes.tipo is None

    def test_el_valor_estimado_se_extrae_aunque_falte_el_presupuesto(self) -> None:
        """Es el número que determina el procedimiento; no depende del otro."""
        entry = _proyecto(sin_iva=None, con_iva=None, estimado="500000.00")
        importes = _importes_del_proyecto(entry, _PROJECT_XP)

        assert importes.valor_estimado == 500_000.0
        assert importes.importe is None


class TestParidadDeBase:
    """Ningún cálculo de baja mezcla tipos (criterio de aceptación de C1.1).

    El mismo contrato son 100.000 sin IVA y 121.000 con él. Adjudicado en
    100.000, su baja es 0; medida contra el importe con IVA sale un 17,4 % que
    inventa el impuesto.
    """

    def test_que_bases_entran_en_cada_modo(self, tmp_db: tuple[ModuleType, Path]) -> None:
        """Por defecto cae lo que se sabe que no es la base; el estricto la pide declarada.

        `desconocido` y sin tipo siguen entrando por defecto: excluirlos hoy
        vaciaría el endpoint, y decirlo en `base` es más honesto. Un `sin_iva` sin la
        cifra de la base no: es el valor estimado o lo adjudicado (ADR-049).
        """
        from db.repositories.bajas import filas_bajas_agregadas
        from services.competitive.bajas import _filtro_de_base

        db_mod, _ = tmp_db
        with db_mod.connect() as c:
            for organo, tipo, importe, base in (
                ("Declarada", "sin_iva", 121.0, 100.0),
                ("Sin la cifra", "sin_iva", 100.0, None),
                ("Desconocido", "desconocido", 100.0, 100.0),
                ("Sin tipo", None, 100.0, None),
                ("Con IVA", "con_iva", 121.0, None),
            ):
                c.execute(
                    "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion, fuente, "
                    "organo_contratacion, importe, importe_base_sin_iva, importe_tipo) "
                    "VALUES (%s, 'Soporte TI', '2026-10-01', 'placsp', %s, %s, %s, %s)",
                    (organo, organo, importe, base, tipo),
                )
                c.execute(
                    "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
                    "fecha_adjudicacion, fecha_extraccion) "
                    "VALUES (%s, 'ALFA SA', 80.0, '2026-03-15', '2026-10-01')",
                    (organo,),
                )

        def bajas(*, estricto: bool) -> dict[str, float | None]:
            filas = filas_bajas_agregadas(
                group_by="organo",
                filtro_base=_filtro_de_base(estricto)[0],
                min_contratos=1,
                cpv_prefix=None,
                ccaa=None,
                limit=50,
                fecha_desde=None,
                fecha_hasta=None,
                importe_min=None,
            )
            return {f["grupo"]: f["baja_media_pct"] for f in filas}

        assert bajas(estricto=False) == {
            "Declarada": 20.0,
            "Desconocido": 20.0,
            "Sin tipo": 20.0,
        }
        assert bajas(estricto=True) == {"Declarada": 20.0}


class TestContrato:
    """Las respuestas comparativas declaran su base."""

    def test_el_modo_por_defecto_no_miente(self) -> None:
        """Por defecto la población es mixta, y el campo lo dice.

        Devolver `base: "sin_iva"` sobre una población que incluye el histórico
        `desconocido` sería la misma mentira que el ítem vino a quitar, con otra
        etiqueta.
        """
        from db.sql_fragments import BASE_MIXTA, BASE_SIN_IVA
        from services.competitive.bajas import _filtro_de_base

        _, base_defecto = _filtro_de_base(False)
        _, base_estricta = _filtro_de_base(True)
        assert base_defecto == BASE_MIXTA
        assert base_estricta == BASE_SIN_IVA


class TestModelo:
    def test_el_upsert_los_persiste(self) -> None:
        """Las columnas del INSERT salen de los campos del dataclass."""
        from db.upsert import _LIC_KEYS

        for campo in ("importe_base_sin_iva", "importe_con_iva", "valor_estimado", "importe_tipo"):
            assert campo in _LIC_KEYS
