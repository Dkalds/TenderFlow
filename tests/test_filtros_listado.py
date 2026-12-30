"""F1.1 — los ocho filtros que faltaban en el listado.

Dos clases de test, y la segunda es la que importa:

- :class:`TestClausulas` comprueba, sin BD, que los filtros vacíos no cambian
  el WHERE. Lo que hace cada filtro se ve abajo, con filas.
- :class:`TestParidad` compara **listado por offset, cursor y rama FTS** con
  los mismos filtros, y con las filas que cada uno tiene que traer. Es el
  criterio de aceptación del plan y el que protege
  contra la avería real: `list_cursor` tenía sus propias cláusulas y comparaba
  `tecnologia` por igualdad cuando la columna guarda un CSV, así que el
  endpoint «recomendado para datasets grandes» enseñaba un universo distinto
  del que decía sustituir. Necesita Postgres.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import and_, select

from db.models import compile_query, licitaciones
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.licitaciones.filtros import _codigo_en, _normaliza_codigo
from shared.dto import FiltrosLicitacion

_repo = LicitacionRepository()


def _sql(**filtros: Any) -> str:
    """El WHERE que produce `_base_filters`, como texto, para poder afirmar."""
    clauses = _repo._base_filters(FiltrosLicitacion(**filtros))
    stmt = select(licitaciones.c.id_externo).where(and_(*clauses))
    sql, _params = compile_query(stmt)
    return sql


class TestNormalizacionDeCodigos:
    def test_quita_ceros_a_la_izquierda(self) -> None:
        assert _normaliza_codigo("01") == "1"
        assert _normaliza_codigo(" 009 ") == "9"

    def test_deja_los_no_numericos_como_estan(self) -> None:
        assert _normaliza_codigo("ABC") == "ABC"

    def test_el_cero_sobrevive(self) -> None:
        """`ltrim('0','0')` deja cadena vacía, que no es ningún código."""
        assert _normaliza_codigo("0") == "0"
        assert _normaliza_codigo("000") == "0"

    def test_lista_vacia_no_filtra_nada(self) -> None:
        """Un multi-valor con sólo espacios no puede vaciar el listado."""
        sql, _ = compile_query(
            select(licitaciones.c.id_externo).where(
                _codigo_en(licitaciones.c.procedimiento, ["", "  "])
            )
        )
        assert "1=1" in sql


class TestClausulas:
    def test_sin_filtros_nuevos_el_where_no_cambia(self) -> None:
        """Todos son aditivos: el listado de siempre sigue igual."""
        antes = _sql()
        despues = _sql(
            importe_min=None,
            importe_max=None,
            cpv=None,
            organo=None,
            provincia=None,
            procedimiento=None,
            tramitacion=None,
            tipo_contrato=None,
            dias_restantes_max=None,
        )
        assert antes == despues


@pytest.mark.usefixtures("tmp_db")
class TestParidad:
    """El mismo filtro devuelve el mismo universo en las tres rutas."""

    @staticmethod
    def _sembrar(conn: Any) -> None:
        base = datetime.now(UTC)
        filas = [
            # (id, titulo, importe, cpv, organo, provincia, proc, tram, tipo, dias)
            (
                "E1",
                "Mantenimiento SAP",
                250_000.0,
                "72220000",
                "Ayuntamiento de Alcalá",
                "Madrid",
                "1",
                "1",
                "2",
                10,
            ),
            (
                "E2",
                "Licencias SAP y soporte",
                900_000.0,
                "48000000",
                "Diputación de Cádiz",
                "Cádiz",
                "9",
                "2",
                # Como lo escribe la PSCP: el texto, no el código «2».
                "Serveis",
                40,
            ),
            (
                "E3",
                "Obra menor",
                50_000.0,
                "45000000",
                "Ayuntamiento de Alcalá",
                "Madrid",
                "01",
                "1",
                "3",
                90,
            ),
        ]
        for id_ext, titulo, importe, cpv, organo, prov, proc, tram, tipo, dias in filas:
            conn.execute(
                # `fecha_extraccion` es NOT NULL desde el baseline y no tiene
                # DEFAULT: sin ella el INSERT revienta y los casos de esta
                # clase mueren en el setup, no en el assert.
                "INSERT INTO licitaciones (id_externo, titulo, importe, cpv, "
                "organo_contratacion, provincia, procedimiento, tramitacion, "
                "tipo_contrato, tecnologia, estado, fecha_publicacion, fecha_limite, "
                "fecha_extraccion) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    id_ext,
                    titulo,
                    importe,
                    cpv,
                    organo,
                    prov,
                    proc,
                    tram,
                    tipo,
                    "SAP",
                    "PUB",
                    (base - timedelta(days=5)).date().isoformat(),
                    (base + timedelta(days=dias)).date().isoformat(),
                    base.isoformat(),
                ),
            )

    @pytest.fixture(autouse=True)
    def _datos(self, tmp_db: tuple[ModuleType, Path]) -> None:
        from db.database import connect

        with connect() as c:
            self._sembrar(c)

    @staticmethod
    def _ids_offset(**filtros: Any) -> set[str]:
        items, _total = _repo.list_paginated(FiltrosLicitacion(**filtros), limit=200)
        return {str(i["id_externo"]) for i in items}

    @staticmethod
    def _ids_cursor(**filtros: Any) -> set[str]:
        return {
            str(i["id_externo"]) for i in _repo.list_cursor(FiltrosLicitacion(**filtros), limit=200)
        }

    def test_offset_y_cursor_devuelven_lo_mismo(self) -> None:
        """Las dos rutas comparten `_base_filters`: compararlas solo entre sí
        no vería un filtro que dejase de aplicarse en ambas."""
        casos: list[tuple[dict[str, Any], set[str]]] = [
            ({}, {"E1", "E2", "E3"}),
            ({"importe_min": 100_000}, {"E1", "E2"}),
            ({"importe_max": 100_000}, {"E3"}),
            ({"importe_min": 100_000, "importe_max": 500_000}, {"E1"}),
            ({"cpv": "72"}, {"E1"}),
            ({"cpv": "72,48"}, {"E1", "E2"}),
            # Los acentos se pliegan en los dos lados, lo guardado y lo pedido.
            ({"organo": "alcala"}, {"E1", "E3"}),
            ({"organo": "ALCALÁ"}, {"E1", "E3"}),
            ({"provincia": "Madrid"}, {"E1", "E3"}),
            ({"procedimiento": "1"}, {"E1", "E3"}),
            ({"tramitacion": "2"}, {"E2"}),
            ({"tipo_contrato": "2"}, {"E1", "E2"}),
            ({"dias_restantes_max": 30}, {"E1"}),
            ({"cpv": "72", "importe_min": 100_000, "procedimiento": "1"}, {"E1"}),
        ]
        for filtros, esperado in casos:
            assert self._ids_offset(**filtros) == esperado, filtros
            assert self._ids_cursor(**filtros) == esperado, filtros

    def test_dias_restantes_no_trae_lo_ya_vencido(self) -> None:
        """«Vence en 30 días» no puede incluir lo que venció ayer."""
        from db.database import connect

        ayer = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
        with connect() as c:
            c.execute("UPDATE licitaciones SET fecha_limite = %s WHERE id_externo = 'E3'", (ayer,))
        assert self._ids_offset(dias_restantes_max=30) == {"E1"}
        assert self._ids_cursor(dias_restantes_max=30) == {"E1"}

    def test_el_texto_libre_no_descarta_los_filtros(self) -> None:
        """La rama FTS reescribe el WHERE en SQL crudo: si se queda atrás,
        escribir en la caja de búsqueda anula los filtros en silencio."""
        con_texto = self._ids_offset(q="SAP", importe_min=500_000)
        assert con_texto == {"E2"}

    def test_el_prefijo_de_cpv_no_es_igualdad(self) -> None:
        assert self._ids_offset(cpv="722") == {"E1"}

    def test_el_codigo_con_cero_a_la_izquierda_casa(self) -> None:
        """E3 está guardado como `01`; pedir `1` tiene que traerlo."""
        assert "E3" in self._ids_offset(procedimiento="1")

    def test_el_tipo_de_contrato_casa_con_el_texto_de_la_fuente(self) -> None:
        """E2 dice «Serveis» y E1 «2»: los dos son servicios, en las tres rutas."""
        assert self._ids_offset(tipo_contrato="2") == {"E1", "E2"}
        assert self._ids_cursor(tipo_contrato="2") == {"E1", "E2"}
        con_texto, _ = _repo.list_paginated(
            FiltrosLicitacion(q="SAP", tipo_contrato="2"), limit=200
        )
        assert {str(i["id_externo"]) for i in con_texto} == {"E1", "E2"}
        assert self._ids_offset(tipo_contrato="3") == {"E3"}

    def test_importe_nulo_queda_fuera_del_rango(self) -> None:
        from db.database import connect

        with connect() as c:
            c.execute(
                # Mismo motivo que en `_sembrar`: `fecha_extraccion` es NOT NULL.
                "INSERT INTO licitaciones (id_externo, titulo, tecnologia, estado, "
                "fecha_publicacion, fecha_extraccion) VALUES (%s, %s, %s, %s, %s, %s)",
                ("E4", "Sin importe", "SAP", "PUB", "2026-09-01", "2026-09-01"),
            )
        assert "E4" not in self._ids_offset(importe_min=0)
        assert "E4" in self._ids_offset()

    def test_dias_restantes_no_trae_los_terminales(self) -> None:
        from db.database import connect

        with connect() as c:
            c.execute("UPDATE licitaciones SET estado = 'ADJ' WHERE id_externo = 'E1'")
        assert "E1" not in self._ids_offset(dias_restantes_max=30)
