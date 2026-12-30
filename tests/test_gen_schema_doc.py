"""El generador de ``docs/database-schema.md`` (``scripts/gen_schema_doc.py``), sin BD.

Agrupación por familia, render y comparación de ``--check`` sobre filas simuladas
de ``information_schema``. La lectura del catálogo real corre en el job
``static-analysis`` de CI, que tiene un Postgres migrado.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

import scripts.gen_schema_doc as gen
from scripts.gen_schema_doc import (
    _MARKER,
    _OTRAS,
    _SIN_BD,
    Columna,
    Esquema,
    Indice,
    Restriccion,
    agrupar,
    diferencias,
    familia,
    main,
    render,
    sin_fecha,
)

_ESQUEMA = Esquema(
    revision="v102_mv_canonicas_clave_inmutable",
    columnas=(
        Columna("licitaciones", "id_externo", "text", nullable=False),
        Columna("licitaciones", "importe", "double precision", nullable=True),
        Columna("pursuits", "id", "integer", nullable=False),
        Columna("pursuits", "banda_al_abrir", "text", nullable=True),
        # La tabla de control de Alembic llega del catálogo y no se publica.
        Columna("alembic_version", "version_num", "character varying", nullable=False),
    ),
    restricciones=(
        Restriccion("licitaciones", "PRIMARY KEY (id_externo)"),
        Restriccion("pursuits", "UNIQUE (organization_id, licitacion_id)"),
        Restriccion("pursuits", "PRIMARY KEY (id)"),
        Restriccion("alembic_version", "PRIMARY KEY (version_num)"),
    ),
    indices=(
        Indice("licitaciones", "idx_fecha_pub", unico=False),
        Indice("licitaciones", "idx_lic_clave_canonica_v101", unico=True),
        Indice("licitaciones_canonicas", "uq_licitaciones_canonicas_id_externo", unico=True),
    ),
    matviews=("licitaciones_canonicas",),
    vistas=("licitaciones_history_2026",),
)
_DOC = render(_ESQUEMA, hoy="2026-09-06")


@pytest.mark.parametrize(
    ("tabla", "esperada"),
    [
        ("licitaciones", "Licitaciones y fuente"),
        ("licitaciones_history", "Licitaciones y fuente"),
        ("documento_chunks", "Documentos y pliegos"),
        ("tender_fact_sheets", "Documentos y pliegos"),
        ("acta_puntuaciones", "Documentos y pliegos"),
        ("empresa_aliases", "Empresas y mercado"),
        ("pursuit_events", "Organizaciones y oportunidades"),
        ("organization_memberships", "Organizaciones y oportunidades"),
        ("api_keys", "Identidad, acceso y auditoría"),
        ("totp_secrets", "Identidad, acceso y auditoría"),
        ("watchlist_rules", "Seguimiento y notificaciones"),
        ("webhook_deliveries", "Seguimiento y notificaciones"),
        ("predicciones_baja", "ML y predicciones"),
        # El prefijo es ``licitaciones_`` (plural) para no llevarse estas dos.
        ("licitacion_tecnologia_score", "ML y predicciones"),
        ("licitacion_tecnologia_pliego", "ML y predicciones"),
        ("domain_events", "Operación y observabilidad"),
        # Una tabla nueva sin familia no rompe el render.
        ("tabla_que_nadie_clasifico", _OTRAS),
    ],
)
def test_familia_clasifica_por_nombre_y_prefijo(tabla: str, esperada: str) -> None:
    assert familia(tabla) == esperada


def test_agrupar_ordena_por_familia_y_alfabeticamente_con_otras_al_final() -> None:
    assert agrupar(["tabla_rara", "pursuits", "licitaciones", "adjudicaciones"]) == [
        ("Licitaciones y fuente", ["adjudicaciones", "licitaciones"]),
        ("Organizaciones y oportunidades", ["pursuits"]),
        (_OTRAS, ["tabla_rara"]),
    ]


@pytest.mark.parametrize(
    "fragmento",
    [
        _MARKER,
        "Generado: 2026-09-06",
        "Revisión Alembic aplicada: `v102_mv_canonicas_clave_inmutable`.",
        "| `id_externo` | `text` | no |",
        "| `importe` | `double precision` | sí |",
        # La clave primaria, antes que las únicas.
        "Claves: `PRIMARY KEY (id)` · `UNIQUE (organization_id, licitacion_id)`",
        "Índices: `idx_fecha_pub`, `idx_lic_clave_canonica_v101` (único)",
        "**Total** | **2**",
        "## Vistas materializadas",
        "| `licitaciones_canonicas` | `uq_licitaciones_canonicas_id_externo` (único) |",
        "| `licitaciones_history_2026` | — |",
    ],
)
def test_render_incluye(fragmento: str) -> None:
    assert fragmento in _DOC


def test_render_excluye_la_tabla_de_control_de_alembic() -> None:
    assert "alembic_version" not in _DOC


def test_render_solo_nombra_el_motor_retirado_en_la_nota_historica() -> None:
    (linea,) = [ln for ln in _DOC.splitlines() if "SQLite" in ln or "FTS5" in ln]
    assert linea.startswith("> Nota histórica:")


def test_render_omite_las_secciones_de_vistas_si_no_hay() -> None:
    doc = render(Esquema(revision="v1", columnas=(Columna("t", "c", "text", nullable=True),)))
    assert "## Vistas" not in doc


def test_check_ignora_solo_la_fecha() -> None:
    ayer = render(_ESQUEMA, hoy="2026-09-05")
    assert ayer != _DOC
    assert sin_fecha(ayer) == sin_fecha(_DOC)
    assert diferencias(ayer, _DOC) == []


def test_diferencias_detecta_una_columna_nueva() -> None:
    nueva = Columna("pursuits", "lote_id", "integer", nullable=True)
    doc = render(replace(_ESQUEMA, columnas=(*_ESQUEMA.columnas, nueva)), hoy="2026-09-06")
    assert any("lote_id" in linea for linea in diferencias(_DOC, doc))


def test_sin_test_database_url_sale_con_codigo_propio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """«El documento está desfasado» (1) y «aquí no hay con qué generarlo» son
    problemas distintos, y quien lee el log de CI necesita distinguirlos."""
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.setattr(gen, "_ROOT", tmp_path)  # sin `.env` del que leerla

    assert main(["--check"]) == _SIN_BD != 1
    assert "TEST_DATABASE_URL" in capsys.readouterr().err
