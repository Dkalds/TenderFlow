"""El ensayo de una migración (ADR-047): qué se ensaya, qué lo para y qué se publica."""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

import pytest

from db import simulacro as sql
from db.connection import connect
from scripts import ensayo_migracion as ensayo
from scripts import simulacro_restauracion as simulacro
from scripts.simulacro_restauracion import FalloDeFase

#: De la cabeza a la base, como lo devuelve ``walk_revisions``.
_GRAFO = {"v3_c": ("v2_b",), "v2_b": ("v1_a",), "v1_a": ()}
_DESTINO = "postgresql://localhost/x"


def test_se_ensaya_lo_que_falta_y_en_el_orden_en_que_se_aplica() -> None:
    assert ensayo.a_ensayar({"v1_a"}, _GRAFO, "head") == ["v2_b", "v3_c"]
    assert ensayo.a_ensayar({"v1_a"}, _GRAFO, "v2") == ["v2_b"]
    assert ensayo.a_ensayar({"v3_c"}, _GRAFO, "head") == []


@pytest.mark.parametrize(
    ("aplicadas", "hasta"),
    [(set(), "head"), ({"v9_otra"}, "head"), ({"v1_a"}, "+1"), ({"v1_a"}, "v9")],
)
def test_lo_que_no_se_entiende_no_pasa_por_ensayado(aplicadas: set[str], hasta: str) -> None:
    with pytest.raises(FalloDeFase):
        ensayo.a_ensayar(aplicadas, _GRAFO, hasta)


def _migracion(tmp_path: Path) -> Mapping[str, Path]:
    ruta = tmp_path / "v2.py"
    ruta.write_text(
        'COMPROBACION_PREVIA = {"sin ccaa": "SELECT COUNT(*) FROM t"}', encoding="utf-8"
    )
    return {"v2_b": ruta}


def test_la_restriccion_que_produccion_incumple_espera_a_su_reparacion(tmp_path: Path) -> None:
    rutas = _migracion(tmp_path)
    assert ensayo.comprobar_previas(rutas, lambda _: 0) == []
    (fallo,) = ensayo.comprobar_previas(rutas, lambda _: 7)
    assert "7 filas incumplen «sin ccaa»" in fallo


def test_un_error_de_la_comprobacion_no_publica_su_mensaje(tmp_path: Path) -> None:
    def falla(_: str) -> int:
        raise ValueError("Key (email)=(alguien@example.com)")

    (fallo,) = ensayo.comprobar_previas(_migracion(tmp_path), falla)
    assert "ValueError" in fallo
    assert "alguien" not in fallo


#: Lo que puede identificar a alguien, por cómo se llaman las columnas del esquema.
_DE_PERSONAS = re.compile(
    r"nif|nombre|licitador|adjudicatari|empresa|mail|telefono|contacto|persona|usuari|user"
    r"|actor|autor|json|texto|cita$|(?:_by|_por)$"
)


def _columnas_de_personas(conn: Any, tablas: Collection[str]) -> set[str]:
    filas = conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = ANY (%s)",
        (sorted(tablas),),
    ).fetchall()
    return {f"{t}.{col}" for t, col in filas if _DE_PERSONAS.search(col)}


def test_ninguna_tabla_con_datos_de_personas_entra_en_la_copia(tmp_db) -> None:
    with connect() as adaptador:
        conn = adaptador._conn
        estructura = sql.leer_estructura(conn)
        copiadas = ensayo.tablas_con_datos(estructura, aditivas=False)
        # Nombres de órganos de contratación, que no son personas. Si aparece otra
        # columna aquí, su tabla sale de `_CON_DATOS`.
        assert _columnas_de_personas(conn, copiadas) == {
            "organo_adscripcion.nombre",
            "organos.nombre_canonico",
            "organos.nombre_normalizado",
        }
        assert copiadas == ensayo._CON_DATOS  # existen, y ninguna depende de una que falta
        # El filtro ve las que motivaron la regla.
        fuera = {"adjudicaciones", "empresas", "empresa_aliases", "acta_puntuaciones"}
        vistas = {c.split(".")[0] for c in _columnas_de_personas(conn, fuera)}
        assert vistas == fuera
        assert not copiadas & fuera
        # El simulacro mensual sigue copiando los adjudicatarios.
        assert fuera <= simulacro.tablas_con_datos(estructura)


def test_si_todo_es_aditivo_no_se_descarga_ninguna_fila() -> None:
    estructura = sql.Estructura(("licitaciones", "organos"), (), (), ())
    assert ensayo.tablas_con_datos(estructura, aditivas=True) == {"alembic_version"}
    assert "licitaciones" in ensayo.tablas_con_datos(estructura, aditivas=False)


def test_sin_saber_que_sirve_la_api_no_hay_ensayo(monkeypatch: pytest.MonkeyPatch) -> None:
    respuestas: list[str | None] = [None, None, "abc"]
    monkeypatch.setattr(ensayo, "commit_servido", lambda _: respuestas.pop(0))
    pausas: list[float] = []
    # Dormida al principio: se reintenta.
    assert ensayo.esperar_commit_servido("https://api", pausas.append) == "abc"
    assert len(pausas) == 2

    monkeypatch.setattr(ensayo, "commit_servido", lambda _: None)
    with pytest.raises(FalloDeFase, match="qué commit sirve"):
        ensayo.esperar_commit_servido("https://api", pausas.append)
    assert sum(pausas[2:]) >= 120
    with pytest.raises(FalloDeFase, match="SMOKE_BASE_URL"):
        ensayo.esperar_commit_servido("")


def _sin_bd(monkeypatch: pytest.MonkeyPatch, filas: list[dict[str, int]]) -> None:
    monkeypatch.setattr(ensayo, "preparar_codigo", lambda *_: (Path("/servido"), "py"))
    monkeypatch.setattr(ensayo, "sembrar", lambda *_: "clave")
    monkeypatch.setattr(ensayo, "rellenar", lambda *_: None)
    monkeypatch.setattr(ensayo, "migrar", lambda *_: 1.5)
    monkeypatch.setattr(ensayo, "_filas", lambda *_: filas.pop(0))


def test_el_smoke_corre_antes_y_despues_con_el_codigo_que_sirve_hoy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _sin_bd(monkeypatch, [{"t": 4}, {"t": 4}])
    con: list[tuple[object, ...]] = []
    monkeypatch.setattr(simulacro, "servir_y_probar", lambda *a: con.append(a))

    assert ensayo.ensayar(_DESTINO, ["v2_b", "v3_c"], "abc") == {"v2_b": 1.5, "v3_c": 1.5}
    entorno = {
        "SMOKE_API_KEY": "clave",  # pragma: allowlist secret
        "SMOKE_ESQUEMA_ADELANTADO": "true",
    }
    assert con == [(_DESTINO, Path("/servido"), "py", entorno)] * 2


@pytest.mark.parametrize(
    ("falla_en", "motivo"), [(1, "no es la migración"), (2, "no funciona con el esquema nuevo")]
)
def test_dice_si_el_fallo_es_de_la_migracion_o_venia_de_antes(
    monkeypatch: pytest.MonkeyPatch, falla_en: int, motivo: str
) -> None:
    _sin_bd(monkeypatch, [{"t": 4}, {"t": 4}])
    veces: list[int] = []

    def servir(*_: object) -> None:
        veces.append(1)
        if len(veces) == falla_en:
            raise FalloDeFase("HTTP 500")

    monkeypatch.setattr(simulacro, "servir_y_probar", servir)
    with pytest.raises(FalloDeFase, match=motivo):
        ensayo.ensayar(_DESTINO, ["v2_b"], "abc")


def test_una_migracion_que_pierde_filas_no_pasa(monkeypatch: pytest.MonkeyPatch) -> None:
    # `vieja` ya no está: borrarla es asunto de la clasificación, no del recuento.
    _sin_bd(monkeypatch, [{"t": 4, "vieja": 2}, {"t": 3}])
    monkeypatch.setattr(simulacro, "servir_y_probar", lambda *_: None)
    with pytest.raises(FalloDeFase, match=r"pierden filas al migrar: t$"):
        ensayo.ensayar(_DESTINO, ["v2_b"], "abc")


def test_lo_que_el_codigo_lee_como_json_no_se_rellena_con_texto(tmp_db) -> None:
    """Una fila así tiraría el smoke previo por algo ajeno a la migración."""
    with connect() as adaptador:
        conn = adaptador._conn
        tablas = set(sql.leer_estructura(conn).tablas) - {"alembic_version"}
        sql.rellenar_con_sinteticos(conn, sorted(tablas))
        columnas = conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND data_type = 'text' "
            "AND column_name ~ '_json$|^matched_terms$' "
            "AND table_name = ANY (%s)",
            (sorted(tablas),),
        ).fetchall()
        valores = [
            v
            for t, c in columnas
            for (v,) in conn.execute(f'SELECT "{c}" FROM "{t}"').fetchall()  # noqa: S608 - nombres del catálogo
        ]
    assert valores
    for valor in valores:
        assert valor is None or json.loads(valor) == {}


@pytest.mark.schema_propio  # crea tablas propias
def test_las_copias_no_repiten_lo_que_las_distingue(tmp_db) -> None:
    with connect() as adaptador:
        conn = adaptador._conn
        conn.execute(
            "CREATE TABLE en_lic (id text PRIMARY KEY, titulo text, cpv text, "
            "largo integer GENERATED ALWAYS AS (length(titulo)) STORED)"
        )
        conn.execute("INSERT INTO en_lic VALUES ('a', 'uno', '72')")
        sql.triplicar(conn, "en_lic", ("id", "titulo"))
        fila = conn.execute(
            "SELECT count(*), count(DISTINCT titulo), count(DISTINCT cpv) FROM en_lic"
        ).fetchone()
        assert fila == (3, 3, 1)


@pytest.mark.schema_propio  # crea tablas propias
def test_las_filas_inventadas_entran_por_tipo_clave_foranea_y_check(tmp_db) -> None:
    with connect() as adaptador:
        conn = adaptador._conn  # la de psycopg, con el schema del test
        conn.execute("CREATE TABLE en_padre (id bigint PRIMARY KEY, nota text)")
        conn.execute(
            "CREATE TABLE en_hija (id bigint GENERATED ALWAYS AS IDENTITY, "
            "padre_id bigint NOT NULL REFERENCES en_padre(id), "
            "estado text NOT NULL CHECK (estado IN ('abierto', 'cerrado')), "
            "creado_at text NOT NULL, opcional integer)"
        )
        conn.execute("CREATE TABLE en_imposible (x text NOT NULL CHECK (length(x) = 99))")
        # La hija va antes que la madre: tiene que volver a intentarlo.
        rellenas, vacias = sql.rellenar_con_sinteticos(
            conn, ["en_hija", "en_imposible", "en_padre"]
        )
        assert (rellenas, vacias) == (["en_hija", "en_padre"], ["en_imposible"])
        total = sql.contar(conn, "SELECT COUNT(*) FROM en_hija")
        nulas = sql.contar(conn, "SELECT COUNT(*) FROM en_hija WHERE opcional IS NULL")
        # Lo que hace visible un SET NOT NULL sin relleno.
        assert 0 < nulas < total


def test_un_fallo_al_migrar_publica_solo_la_clase_del_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Proceso:
        returncode = 1
        stderr = (
            "sqlalchemy.exc.IntegrityError: (psycopg.errors.NotNullViolation) null value\n"
            "DETAIL:  Failing row contains (alguien@example.com)."
        )

    monkeypatch.setattr(ensayo.subprocess, "run", lambda *_a, **_k: _Proceso())
    with pytest.raises(FalloDeFase) as exc:
        ensayo.migrar(_DESTINO, "v2_b")
    assert str(exc.value) == "v2_b no se aplica: psycopg.errors.NotNullViolation"
