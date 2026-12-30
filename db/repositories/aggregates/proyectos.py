"""Módulos SAP y listas controladas."""

from __future__ import annotations

from types import MappingProxyType
from typing import Final

from db.database import connect_read
from db.repositories.aggregates.filtros import (
    LicitacionesFilters,
    _build_where,
)
from db.repositories.base import rows_to_dicts
from db.sql_fragments import tecnologia_en_csv_sql


class ProyectosMixin:
    """Módulos SAP y listas controladas."""

    # ── Módulos SAP (detección regex en el motor) ────────────────────────

    def modulos_sap(
        self, filters: LicitacionesFilters, *, module_patterns: dict[str, str]
    ) -> dict[str, tuple[int, float, float | None]]:
        """``{módulo: (licitaciones, importe, importe medio)}`` entre lo etiquetado como SAP.

        Los patrones llegan como regex POSIX y ``~*`` los evalúa en el motor
        sobre ``titulo``. Se buscan solo en las filas SAP: «financiero» es
        keyword de SAP FI y casaba con cualquier asesoramiento financiero. Una
        licitación con dos módulos cuenta en los dos; los que no aparecen no
        salen. El medio es ``AVG``: no cuenta las que no publican importe, y es
        ``None`` si no lo publica ninguna.
        """
        where, params = _build_where(filters)
        selects: list[str] = []
        run_params: list[object] = []
        for pattern in module_patterns.values():
            selects.append("COUNT(*) FILTER (WHERE titulo ~* %s)")
            selects.append("COALESCE(SUM(importe) FILTER (WHERE titulo ~* %s), 0)")
            selects.append("AVG(importe) FILTER (WHERE titulo ~* %s)")
            run_params.extend([pattern] * 3)
        sql = (
            "SELECT " + ", ".join(selects) + " FROM licitaciones "
            f"WHERE {where} AND {tecnologia_en_csv_sql('tecnologia', n=1)}"
        )
        with connect_read() as c:
            row = c.execute(sql, [*run_params, *params, "SAP"]).fetchone()
        if row is None:
            return {}
        return {
            mod: (int(n), float(importe), None if medio is None else float(medio))
            for mod, n, importe, medio in zip(
                module_patterns, row[::3], row[1::3], row[2::3], strict=True
            )
            if n
        }

    # Columnas de lista controlada CODICE. La familia (la clave) es la que
    # entiende `shared/procedimientos.py`; el valor, la columna que la guarda.
    _CODELIST_COLS: Final = MappingProxyType(
        {
            "procedimiento": "procedimiento",
            "tramitacion": "tramitacion",
            "tipo_contrato": "tipo_contrato",
        }
    )

    def codigos_codelist(self) -> dict[str, dict[str, int]]:
        """``{familia: {código crudo: nº de expedientes}}`` para las tres
        columnas de lista controlada.

        Devuelve los códigos **sin juzgarlos**: qué códigos existen es un hecho
        de la tabla y por tanto de `db/`; cuáles de ellos tienen etiqueta es
        una regla de dominio y vive en `services/analytics/quality.py` con el
        catálogo delante. Partirlo así evita que el SQL tenga que incrustar la
        lista de códigos conocidos y quedarse desincronizado del catálogo.

        Se normaliza en SQL lo mismo que normaliza el catálogo (trim y ceros a
        la izquierda) para que ``01`` y ``1`` no se cuenten como dos códigos.
        """
        resultado: dict[str, dict[str, int]] = {}
        with connect_read() as c:
            for familia, col in self._CODELIST_COLS.items():
                # `ltrim(x, '0')` deja '' para un '0' o '000' literales, que no
                # es ningún código; `NULLIF` + `COALESCE` lo devuelve a '0'.
                normalizado = f"COALESCE(NULLIF(ltrim(trim({col}), '0'), ''), '0')"
                sql = (
                    f"SELECT {normalizado} AS codigo, COUNT(*) AS n "
                    "FROM licitaciones "
                    f"WHERE {col} IS NOT NULL AND trim({col}) != '' "
                    "GROUP BY 1 ORDER BY n DESC"
                )
                resultado[familia] = {
                    str(fila["codigo"]): int(fila["n"]) for fila in rows_to_dicts(c.execute(sql))
                }
        return resultado
