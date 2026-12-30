"""El ensayo de una migración (ADR-047): qué se ensaya, qué lo para y qué se publica."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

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
    with pytest.raises(FalloDeFase, match=r"pierden filas al migrar: t$"):
        ensayo.ensayar(_DESTINO, ["v2_b"], None)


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
