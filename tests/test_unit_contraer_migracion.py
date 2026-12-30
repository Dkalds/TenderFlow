"""Ampliar y contraer (ADR-047): qué exige una migración que no es aditiva.

El fallo caro es dejar pasar una que quita algo que el código en servicio todavía
usa, así que lo que no se sabe (qué servía producción, qué hace el SQL) la rechaza.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
import yaml

from mcp_server.catalogo import CATALOGO
from scripts import clasificar_migracion as cm
from scripts import contraer_migracion as c
from scripts.clasificar_migracion import Veredicto

_GRAFO = {"v3": ("v2",), "v2": ("v1",), "v1": ()}
_CONTAR = 'COMPROBACION_PREVIA = {"nulos": "SELECT COUNT(*) FROM t WHERE nueva IS NULL"}'

Juez = Callable[..., list[str]]


@pytest.fixture
def juez(tmp_path: Path) -> Juez:
    """Juzga ``v3`` con ese cuerpo; ``v2`` es la que la preparó."""

    def juzgar(
        cuerpo: str,
        cabecera: str = 'PREPARADA_POR = "v2"',
        *,
        preparadora: str = "alter table t add nueva",
        commits: Sequence[str] | None = ("sirve",),
        la_traen: Sequence[str] = ("sirve",),
    ) -> list[str]:
        rutas = {rev: tmp_path / f"{rev}.py" for rev in _GRAFO}
        rutas["v1"].write_text("create_table('t')", encoding="utf-8")
        rutas["v2"].write_text(f'"""{preparadora}"""', encoding="utf-8")
        sangrado = "\n".join(f"    {linea}" for linea in cuerpo.splitlines())
        rutas["v3"].write_text(
            f"import sqlalchemy as sa\nfrom alembic import op\n{cabecera}\n\n"
            f"def upgrade() -> None:\n{sangrado}\n",
            encoding="utf-8",
        )
        return c.juzgar(
            "v3", _GRAFO, rutas, lambda _dias: commits, lambda commit, _ruta: commit in la_traen
        )

    return juzgar


def test_una_aditiva_no_declara_nada(juez: Juez) -> None:
    aditiva = 'op.add_column("t", sa.Column("x", sa.Text()))'
    assert juez(aditiva, "", commits=None) == []
    # Excluida de la entrega por su ventana, pero igual de aditiva.
    assert juez(aditiva, "ENTREGA_AUTOMATICA = False", commits=None) == []


def test_una_que_no_lo_es_dice_cual_la_preparo(juez: Juez) -> None:
    renombra = 'op.alter_column("t", "vieja", new_column_name="retirada_vieja")'
    assert juez(renombra) == []
    for cabecera in ("", 'PREPARADA_POR = "v9"', 'PREPARADA_POR = "v3"'):
        (fallo,) = juez(renombra, cabecera)
        assert "PREPARADA_POR" in fallo


@pytest.mark.parametrize(
    ("commits", "la_traen", "dice"),
    [
        (None, (), "no se sabe qué servía producción hace 7 días"),
        (("viejo",), (), "no lleva 7 días"),
        # Alguien volvió a mano, esta semana, a un commit que no la tenía.
        (("sirve", "vuelta"), ("sirve",), "no lleva 7 días"),
    ],
)
def test_la_preparadora_lleva_siete_dias_en_produccion(
    juez: Juez, commits: Sequence[str] | None, la_traen: Sequence[str], dice: str
) -> None:
    (fallo,) = juez(
        'op.alter_column("t", "x", type_=sa.Text())', commits=commits, la_traen=la_traen
    )
    assert dice in fallo


@pytest.mark.parametrize(
    "cuerpo",
    [
        "op.execute(\"UPDATE t SET x = 'a'\")",
        'op.execute("DELETE FROM t WHERE x IS NULL")',
        "op.execute(\"INSERT INTO t (x) VALUES ('a')\")",
        'op.execute("WITH b AS (DELETE FROM t RETURNING x) SELECT count(*) FROM b")',
    ],
)
def test_lo_que_cambia_filas_va_en_una_reparacion(juez: Juez, cuerpo: str) -> None:
    (fallo,) = juez(cuerpo)
    assert "reparación" in fallo


@pytest.mark.parametrize(
    "cuerpo",
    [
        'op.create_check_constraint("ck", "t", "nueva IS NOT NULL")',
        'op.alter_column("t", "nueva", nullable=False)',
        'op.execute("CREATE UNIQUE INDEX CONCURRENTLY uq ON t (nueva)")',
        'op.execute("DO $$ BEGIN ALTER TABLE t ADD CONSTRAINT fk FOREIGN KEY (a) '
        'REFERENCES t (b); END $$")',
    ],
)
def test_una_restriccion_nueva_trae_su_recuento(juez: Juez, cuerpo: str) -> None:
    (fallo,) = juez(cuerpo)
    assert "COMPROBACION_PREVIA" in fallo
    assert juez(cuerpo, f'PREPARADA_POR = "v2"\n{_CONTAR}') == []


@pytest.mark.parametrize(
    "cuerpo",
    [
        'op.alter_column("t", "nueva", nullable=False)\nop.create_unique_constraint("u", "t", ["x"])',
        'op.execute("ALTER TABLE t ALTER nueva SET NOT NULL, ADD CONSTRAINT u UNIQUE (x)")',
    ],
)
def test_cada_restriccion_trae_su_recuento(juez: Juez, cuerpo: str) -> None:
    (fallo,) = juez(cuerpo, f'PREPARADA_POR = "v2"\n{_CONTAR}')
    assert "faltan 1 consultas en COMPROBACION_PREVIA" in fallo


def test_anadir_sin_validar_y_validar_es_una_sola_restriccion(juez: Juez) -> None:
    cuerpo = (
        'op.execute("ALTER TABLE t ADD CONSTRAINT ck CHECK (nueva IS NOT NULL) NOT VALID")\n'
        'op.execute("ALTER TABLE t VALIDATE CONSTRAINT ck")'
    )
    assert juez(cuerpo, f'PREPARADA_POR = "v2"\n{_CONTAR}') == []
    assert "faltan 1" in juez(cuerpo)[0]


def test_el_indice_unico_de_una_vista_que_se_rehace_no_cuenta(juez: Juez) -> None:
    rehace = (
        'op.execute("DROP MATERIALIZED VIEW t")\n'
        'op.execute("CREATE MATERIALIZED VIEW t AS SELECT a FROM b")\n'
        'op.execute("CREATE UNIQUE INDEX uq ON t (a)")'
    )
    assert juez(rehace) == []


@pytest.mark.parametrize(
    "consulta",
    [
        "SELECT x FROM t",
        "DELETE FROM t",
        "SELECT COUNT(*) FROM t; DROP TABLE t",
        "SELECT COUNT(*) FROM t FOR UPDATE",
        "SELECT COUNT(pg_terminate_backend(1)) FROM t",
        "WITH b AS (DELETE FROM t RETURNING 1) SELECT COUNT(*) FROM b",
        "SELECT COUNT(*) FROM (DELETE FROM t RETURNING 1) b",
    ],
)
def test_la_comprobacion_previa_solo_cuenta(juez: Juez, consulta: str) -> None:
    cabecera = f'PREPARADA_POR = "v2"\nCOMPROBACION_PREVIA = {{"x": "{consulta}"}}'
    (fallo,) = juez('op.alter_column("t", "nueva", nullable=False)', cabecera)
    assert "una sola consulta que solo lea" in " ".join(fallo.split())


@pytest.mark.parametrize(
    "borra",
    [
        'op.drop_table("{}")',
        'op.drop_column("t", "{}")',
        'op.execute("ALTER TABLE t DROP {}")',
        'op.execute("DROP TABLE IF EXISTS public.{} CASCADE")',
    ],
)
def test_borrar_es_solo_de_lo_renombrado_hace_treinta_dias(juez: Juez, borra: str) -> None:
    (sin_renombrar,) = juez(borra.format("cosa"))
    assert "primero se renombra" in sin_renombrar

    renombro = "rename to retirada_cosa"
    assert juez(borra.format("retirada_cosa"), preparadora=renombro) == []
    (otra,) = juez(borra.format("retirada_cosa"))
    assert "no es la que renombró" in otra
    (pronto,) = juez(borra.format("retirada_cosa"), preparadora=renombro, la_traen=())
    assert "30 días" in pronto


@pytest.fixture
def clasificada(tmp_path: Path) -> Callable[..., Veredicto]:
    """El veredicto de ``v3``, que borra lo que ``v2`` retiró."""

    def clasificar(
        cuerpo: str, retira: str, *, cabecera: str = 'PREPARADA_POR = "v2"', entre: str = ""
    ) -> Veredicto:
        grafo = {"v3": ("v2b",), "v2b": ("v2",), "v2": ("v1",), "v1": ()}
        modulos = {"v1": "pass", "v2": retira, "v2b": entre or "pass", "v3": cuerpo}
        for rev, upgrade in modulos.items():
            sangrado = "\n".join(f"    {linea}" for linea in upgrade.splitlines())
            (tmp_path / f"{rev}.py").write_text(
                f"import sqlalchemy as sa\nfrom alembic import op\n"
                f"{cabecera if rev == 'v3' else ''}\n\ndef upgrade() -> None:\n{sangrado}\n",
                encoding="utf-8",
            )
        (veredicto,) = cm.clasificar_revisiones(
            ["v3"], grafo, {r: f"{r}.py" for r in grafo}, tmp_path
        )
        return veredicto

    return clasificar


_TABLA = 'op.rename_table("lotes", "retirada_lotes")'
_COLUMNA = 'op.alter_column("lotes", "vieja", new_column_name="retirada_vieja")'


@pytest.mark.parametrize(
    ("borra", "retira"),
    [
        ('op.drop_table("retirada_lotes")', _TABLA),
        ('op.execute("DROP TABLE IF EXISTS public.retirada_lotes RESTRICT")', _TABLA),
        ('op.drop_column("lotes", "retirada_vieja")', _COLUMNA),
        ('op.execute("ALTER TABLE lotes DROP retirada_vieja")', _COLUMNA),
    ],
)
def test_borrar_solo_lo_retirado_entra_en_la_clase_aprobada(
    clasificada: Callable[..., Veredicto], borra: str, retira: str
) -> None:
    veredicto = clasificada(borra, retira)
    assert (veredicto.sola, veredicto.aditiva) == (True, False)


@pytest.mark.parametrize(
    ("borra", "retira", "dice"),
    [
        ('op.execute("DROP TABLE retirada_lotes CASCADE")', _TABLA, "algo más"),
        ('op.drop_table("retirada_lotes")\nop.drop_table("lotes")', _TABLA, "algo más"),
        (
            'op.drop_table("retirada_lotes")\nop.add_column("x", sa.Column("y", sa.Text()))',
            _TABLA,
            "algo más",
        ),
        (
            'op.execute("ALTER TABLE lotes DROP retirada_vieja, DROP CONSTRAINT retirada_ck")',
            _COLUMNA,
            "algo más",
        ),
        ('op.drop_table("retirada_lotes")', "pass", "no se ve en v2"),
        ('op.drop_column("lotes", "retirada_vieja")', _TABLA, "no se ve en v2"),
        # Las excepciones del RFC, por la tabla y por una columna suya.
        (
            'op.drop_table("retirada_pursuits")',
            'op.rename_table("pursuits", "retirada_pursuits")',
            "pursuits",
        ),
        (
            'op.drop_column("audit_log", "retirada_ip")',
            'op.alter_column("audit_log", "ip", new_column_name="retirada_ip")',
            "audit_log",
        ),
        # Una que nadie ha apuntado como prescindible.
        (
            'op.drop_table("retirada_nueva")',
            'op.rename_table("nueva", "retirada_nueva")',
            "nueva",
        ),
    ],
)
def test_lo_demas_sigue_pidiendo_su_ok(
    clasificada: Callable[..., Veredicto], borra: str, retira: str, dice: str
) -> None:
    veredicto = clasificada(borra, retira)
    assert not veredicto.sola
    assert dice in veredicto.motivos[0]


def test_lo_retirado_dos_veces_o_excluido_a_mano_no_se_borra_solo(
    clasificada: Callable[..., Veredicto],
) -> None:
    borra = 'op.drop_table("retirada_lotes")'
    # Volvió a su nombre y se retiró otra vez: los 30 días de v2 no son los suyos.
    vuelta = 'op.rename_table("retirada_lotes", "lotes")'
    assert "v2b" in clasificada(borra, _TABLA, entre=vuelta).motivos[0]
    assert not clasificada(
        borra, _TABLA, cabecera='PREPARADA_POR = "v2"\nENTREGA_AUTOMATICA = False'
    ).sola
    assert not clasificada(borra, _TABLA, cabecera="").sola


def test_ninguna_tabla_de_personas_ni_de_registro_se_borra_sola() -> None:
    de_cliente = {e.tabla for e in CATALOGO.values() if e.de_cliente}
    assert not c.SIN_OK_PROPIO & (de_cliente | {"audit_log", "access_log", "diario_reparaciones"})


@pytest.mark.parametrize(
    "cuerpo",
    [
        "op.execute(\"DO $$ BEGIN EXECUTE 'DROP TABLE t'; END $$\")",
        "try:\n    op.drop_table('t')\nexcept Exception:\n    pass",
    ],
)
def test_lo_que_no_se_puede_leer_no_pasa(juez: Juez, cuerpo: str) -> None:
    (fallo,) = juez(cuerpo)
    assert "leer" in fallo


def test_el_codigo_del_pr_no_recibe_el_token() -> None:
    fichero = c._REPO_ROOT / ".github/workflows/pr-title.yml"
    job = yaml.safe_load(fichero.read_text(encoding="utf-8"))["jobs"]["reglas"]
    assert job["permissions"] == {"contents": "read", "actions": "read"}
    con_token = [p for p in job["steps"] if "github.token" in str(p.get("env", {}))]
    (paso,) = con_token
    assert 'git worktree add --detach "$RUNNER_TEMP/base" "origin/$BASE_REF"' in paso["run"]
    assert paso["run"].index('cd "$RUNNER_TEMP/base"') < paso["run"].index("python3 ")
    # Antes, nada del PR: solo la descarga, que no deja el token, y un `git diff`.
    descarga, detectar = job["steps"][: job["steps"].index(paso)]
    assert descarga["uses"].startswith("actions/checkout@")
    assert descarga["with"]["persist-credentials"] is False
    assert detectar["run"].count("git ") == 1 and "python" not in detectar["run"]


def test_el_historial_se_lee_solo_con_la_biblioteca_estandar(tmp_path: Path) -> None:
    gh = tmp_path / "gh"
    gh.write_text("#!/bin/sh\necho '{\"workflow_runs\": []}'\n", encoding="utf-8")
    gh.chmod(0o755)
    # `-S`: sin los paquetes instalados, como el paso que lleva el token.
    r = subprocess.run(
        [sys.executable, "-S", "scripts/contraer_migracion.py", "historial"],
        cwd=c._REPO_ROOT,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "GITHUB_REPOSITORY": "o/r"},
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout) == (0, '{"7": null, "30": null}\n'), r.stderr
