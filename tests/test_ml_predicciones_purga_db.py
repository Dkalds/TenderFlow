"""Qué filas de ``predicciones_baja`` borran las purgas nocturnas, contra Postgres.

``test_unit_ml_predicciones_cli.py`` prueba el paso del job con el repositorio
mockeado; aquí se ejecuta el ``DELETE``. Un criterio equivocado se llevaría en
silencio predicciones vivas o pares de calibración ya resueltos.
"""

from __future__ import annotations

import pytest

from db.repositories.predicciones import PrediccionesRepository

_CORTE = "2026-06-01"


@pytest.fixture()
def db(tmp_db):
    db_mod, _ = tmp_db
    return db_mod


def _seed(
    c,
    lic_id: str,
    *,
    estado: str | None,
    publicada: str | None = "2025-01-01",
    limite: str | None = None,
    adjudicada: tuple[str, ...] = (),
    lote: str | None = None,
) -> None:
    """Licitación con su predicción agregada (y otra de ``lote`` si se pide)."""
    c.execute(
        "INSERT INTO licitaciones (id_externo, titulo, estado, fecha_publicacion, fecha_limite, "
        " fuente, fecha_extraccion) "
        "VALUES (%s, 'Lic', %s, %s, %s, 'placsp', CURRENT_TIMESTAMP)",
        (lic_id, estado, publicada, limite),
    )
    for i, fecha in enumerate(adjudicada):
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            " fecha_adjudicacion, fecha_extraccion) "
            "VALUES (%s, %s, 1000, %s, CURRENT_TIMESTAMP)",
            (lic_id, f"E{i}", fecha),
        )
    for lote_numero in {None, lote}:
        c.execute(
            "INSERT INTO predicciones_baja (licitacion_id, lote_numero, p10, p50, p90, "
            " computed_at) VALUES (%s, %s, 0.1, 0.2, 0.3, CURRENT_TIMESTAMP)",
            (lic_id, lote_numero),
        )


def _quedan(db) -> set[str]:
    with db.connect() as c:
        filas = c.execute("SELECT licitacion_id FROM predicciones_baja").fetchall()
    return {fila[0] for fila in filas}


def test_purgar_cerradas_borra_solo_lo_cerrado_antes_del_corte(db):
    with db.connect() as c:
        # El plazo posterior al corte no la salva: manda la adjudicación.
        _seed(c, "ADJ-VIEJA", estado="ADJ", limite="2026-12-01", adjudicada=("2026-05-31",))
        _seed(c, "ANUL-VIEJA", estado="ANUL", limite="2026-05-31")
        _seed(c, "ADJ-DOS", estado="ADJ", adjudicada=("2025-02-01", "2026-06-15"))
        _seed(c, "ADJ-EN-EL-CORTE", estado="ADJ", adjudicada=(_CORTE,))
        _seed(c, "ABIERTA-VIEJA", estado="PUB", limite="2025-02-01")

    assert PrediccionesRepository().purgar_cerradas(antes_de=_CORTE) == 2
    assert _quedan(db) == {"ADJ-DOS", "ADJ-EN-EL-CORTE", "ABIERTA-VIEJA"}


def test_purgar_sin_adjudicar_borra_solo_las_muertas(db):
    with db.connect() as c:
        _seed(c, "MUERTA", estado=None, lote="1")
        _seed(c, "ADJUDICADA", estado=None, adjudicada=("2025-02-01",))
        # Publicada hace tiempo, pero con el plazo aún por vencer en el corte.
        _seed(c, "VIVA", estado="PUB", limite=_CORTE)
        _seed(c, "SIN-FECHAS", estado="PUB", publicada=None)
        # Los estados terminales son de la otra purga, que les da su margen.
        _seed(c, "CERRADA", estado="ANUL")

    assert PrediccionesRepository().purgar_sin_adjudicar(antes_de=_CORTE) == 2
    assert _quedan(db) == {"ADJUDICADA", "VIVA", "SIN-FECHAS", "CERRADA"}


def test_purgar_cerradas_rechaza_otra_tabla():
    with pytest.raises(ValueError, match="predicciones_retencion"):
        PrediccionesRepository().purgar_cerradas(antes_de=_CORTE, tabla="predicciones_retencion")
