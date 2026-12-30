"""Qué decide la entrega automática antes de tocar producción (ADR-042).

Sin red ni base de datos: GitHub, la API y ``alembic_version`` son dobles.
"""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from scheduler import reprocesos
from scripts import (
    avisar_entrega,
    contraer_migracion,
    esperar_plano_de_datos,
    plan_entrega,
    simulacro_restauracion,
    smoke_prod,
)
from scripts.clasificar_migracion import Veredicto

_REPO = Path(__file__).resolve().parents[1]
_NUEVO = "a" * 40
_SERVIDO = "b" * 40

_BUENA = Veredicto("v2_columna", ())
_MALA = Veredicto("v3_borrado", ("borra: drop table t",))
_RETIRADA = Veredicto("v4_adios", ("borra: drop table retirada_t",), lo_retirado=True)


def _decidir(**cambios: Any) -> plan_entrega.Plan:
    caso: dict[str, Any] = {
        "commit": _NUEVO,
        "servido": _SERVIDO,
        "cambiados": ["api/main.py"],
        "pendientes": frozenset(),
        "veredictos": [],
    }
    return plan_entrega.decidir(**(caso | cambios))


# La decisión


@pytest.mark.parametrize(
    ("cambios", "modo_bd", "anterior"),
    [
        ({}, "", _SERVIDO),
        ({"pendientes": {"v2_columna"}, "veredictos": [_BUENA]}, "apply", _SERVIDO),
        # El código que sirve lleva 30 días sin eso y ha pasado el ensayo: se puede volver.
        ({"pendientes": {"v4_adios"}, "veredictos": [_RETIRADA]}, "apply", _SERVIDO),
        # La no aditiva ya se aplicó a mano: el código viejo no aguanta el esquema.
        ({"veredictos": [_MALA]}, "", ""),
        ({"servido": None, "cambiados": None}, "", ""),
        ({"cambiados": [plan_entrega.GRANTS_MCP]}, "grants-mcp", _SERVIDO),
        # Ante la duda de si llega a la imagen, se despliega.
        ({"cambiados": ["docs/a.md", "requirements-api.txt"]}, "", _SERVIDO),
        ({"cambiados": ["docs/a.md", "services/x/README.md"]}, "", _SERVIDO),
        ({"cambiados": ["docs/a.md", "docker/a.md"]}, "", _SERVIDO),
    ],
    ids=[
        "solo_codigo",
        "migracion_aditiva",
        "borrado_de_lo_retirado",
        "sin_vuelta_atras",
        "no_se_sabe_que_cambio",
        "permisos_del_mcp",
        "requirements",
        "readme_de_un_paquete",
        "md_de_docker",
    ],
)
def test_se_entrega(cambios: dict[str, Any], modo_bd: str, anterior: str) -> None:
    plan = _decidir(**cambios)
    assert (plan.accion, plan.modo_bd, plan.anterior) == ("entregar", modo_bd, anterior)


_HOY = datetime(2027, 3, 1, 9, tzinfo=UTC)


@pytest.mark.parametrize(
    ("caso", "dice"),
    [
        ({}, None),
        ({"copia": {"estado": "recientes", "ultima": "2027-02-28T23:00:00+00:00"}}, "2027-02-28"),
        ({"copia": {"estado": "sin_medir", "motivo": "falta el token"}}, "falta el token"),
        ({"copia": {"estado": "ninguna", "pitr": False}}, "ninguna"),
        ({"ensayo": "off"}, "ENSAYO_MIGRACIONES"),
        ({"juzgar": ["v2 no lleva 30 días"]}, "no lleva 30 días"),
        ({"juzgar": subprocess.CalledProcessError(1, "gh")}, "CalledProcessError"),
    ],
)
def test_lo_retirado_se_borra_solo_con_la_copia_de_hoy_y_el_ensayo_encendido(
    monkeypatch: pytest.MonkeyPatch, caso: dict[str, Any], dice: str | None
) -> None:
    copia = caso.get("copia", {"estado": "recientes", "ultima": "2027-03-01T03:00:00+00:00"})
    juicio = caso.get("juzgar", [])

    def juzgar(*_a: object) -> list[str]:
        if isinstance(juicio, Exception):
            raise juicio
        return juicio

    monkeypatch.setattr(simulacro_restauracion, "copias_del_proveedor", lambda *_a: copia)
    monkeypatch.setattr(contraer_migracion, "juzgar", juzgar)
    monkeypatch.setenv("ENSAYO_MIGRACIONES", caso.get("ensayo", ""))
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")

    comprobada = plan_entrega.comprobar_borrado(_RETIRADA, {}, {}, _HOY)
    assert comprobada.sola is (dice is None)
    if dice:
        plan = _decidir(pendientes={"v4_adios"}, veredictos=[comprobada])
        assert plan.accion == "parar"
        assert dice in plan.motivo


@pytest.mark.parametrize(
    "cambios",
    [
        {"servido": _NUEVO},
        {"cambiados": ["docs/README.md"]},
        {"cambiados": ["web/src/app/page.tsx", "tests/test_x.py"]},
        {"cambiados": ["AGENTS.md"]},
        {"cambiados": []},
    ],
    ids=str,
)
def test_lo_ya_servido_o_que_no_llega_a_la_imagen_no_despliega(cambios: dict[str, Any]) -> None:
    assert _decidir(**cambios).accion == "nada"


@pytest.mark.parametrize(
    ("cambios", "motivo"),
    [
        (
            {"pendientes": {"v2_columna", "v3_borrado"}, "veredictos": [_BUENA, _MALA]},
            "v3_borrado (borra: drop table t)",
        ),
        # El push anterior no llegó a entregarse: el de docs hereda su migración.
        (
            {"cambiados": ["docs/a.md"], "pendientes": {"v3_borrado"}, "veredictos": [_MALA]},
            "v3_borrado",
        ),
        ({"pendientes": None}, "no conoce"),
    ],
    ids=["una_no_aditiva", "heredada_por_docs", "bd_desconocida"],
)
def test_se_para(cambios: dict[str, Any], motivo: str) -> None:
    plan = _decidir(**cambios)
    assert plan.accion == "parar"
    assert motivo in plan.motivo


@pytest.mark.parametrize(
    ("caso", "web"),
    [
        ({"cambiados": ["web/src/app/page.tsx"]}, True),
        ({"servido": _NUEVO}, True),
        ({}, False),  # se despliega: la publica deploy.yml, ya verificado
        ({"pendientes": frozenset({"v3_borrado"}), "veredictos": [_MALA]}, False),
        # La API volvió atrás desde un commit cuya web aún la necesita.
        (
            {
                "retirado": plan_entrega.Intento("c" * 40, fallido=True),
                "desde_retirado": ["web/src/app/page.tsx"],
            },
            False,
        ),
    ],
)
def test_la_web_no_se_publica_antes_que_su_api(caso: dict[str, Any], web: bool) -> None:
    assert _decidir(**caso).web is web


def test_lo_que_se_da_por_fuera_de_la_imagen_lo_excluye_dockerignore() -> None:
    excluido = (_REPO / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert {*plan_entrega.FUERA_DE_LA_IMAGEN, "*.md"} <= set(excluido)


# El CLI


def _salida(capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    return dict(linea.split("=", 1) for linea in capsys.readouterr().out.splitlines())


@pytest.fixture
def configurada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(plan_entrega, "sin_configurar", lambda _e: [])
    monkeypatch.setenv("SMOKE_BASE_URL", "https://api.example.com")


@pytest.mark.usefixtures("configurada")
@pytest.mark.parametrize(("punta", "checkout"), [(_SERVIDO, _NUEVO), (_NUEVO, _SERVIDO)])
def test_un_commit_superado_no_se_entrega(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], punta: str, checkout: str
) -> None:
    monkeypatch.setattr(plan_entrega, "punta_de_master", lambda: punta)
    monkeypatch.setattr(plan_entrega, "commit_del_checkout", lambda: checkout)

    assert plan_entrega.main(["--commit", _NUEVO]) == 0
    salida = _salida(capsys)
    assert (salida["accion"], salida["web"]) == ("nada", "false")


def test_sin_configurar_no_hace_nada_ni_deja_master_en_rojo(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for nombre in ("DATABASE_URL", "SMOKE_BASE_URL", "TIENE_DEPLOY_HOOK"):
        monkeypatch.delenv(nombre, raising=False)

    assert plan_entrega.main(["--commit", _NUEVO]) == 0
    salida = _salida(capsys)
    # Sin saber qué sirve la API no se puede decir que la web tenga lo que necesita.
    assert (salida["accion"], salida["web"]) == ("nada", "false")
    assert "RENDER_DEPLOY_HOOK_URL" in salida["motivo"]


@pytest.mark.usefixtures("configurada")
def test_parar_sale_en_rojo_con_los_comandos(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    plan = plan_entrega.Plan("parar", "migración que no\npuede aplicarse sola")
    monkeypatch.setattr(plan_entrega, "planificar", lambda _c, _b: (plan, [_MALA]))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "resumen.md"))

    assert plan_entrega.main(["--commit", _NUEVO]) == 1
    captura = capsys.readouterr()
    # Una línea por campo: un salto en el motivo rompería $GITHUB_OUTPUT.
    assert captura.out.splitlines()[-1] == "motivo=migración que no puede aplicarse sola"
    assert "migrate.yml -f mode=apply" in captura.err
    resumen = (tmp_path / "resumen.md").read_text(encoding="utf-8")
    assert "v3_borrado" in resumen and "migrate.yml -f mode=apply" in resumen


def test_un_commit_que_no_esta_en_el_checkout_no_tiene_diff() -> None:
    assert plan_entrega.rutas_cambiadas("0" * 40, "HEAD") is None


# Esperar un hueco del plano de datos

_FALLO = subprocess.CalledProcessError(1, "gh")


@pytest.mark.parametrize(
    ("respuestas", "minutos", "superada", "esperado"),
    [
        # A mano (0 minutos) no espera.
        ([["scrape (in_progress)"], []], 0, [], "ocupada"),
        ([[]], 0, [], "libre"),
        ([["x"], ["x"], []], 10, [], "libre"),
        ([["x"]], 10, [], "ocupada"),
        # Llega un commit más nuevo.
        ([["x"]], 10, [False, True], "superada"),
        # Un fallo de GitHub no da el hueco por libre.
        ([_FALLO], 0, [], "ocupada"),
        ([_FALLO, []], 10, [], "libre"),
    ],
)
def test_espera_un_hueco_hasta_que_vence_el_plazo(
    respuestas: list[Any], minutos: float, superada: list[bool], esperado: str
) -> None:
    ahora = [0.0]
    pendientes, superadas = list(respuestas), list(superada)

    def listar() -> list[str]:
        r = pendientes.pop(0) if len(pendientes) > 1 else pendientes[0]
        if isinstance(r, Exception):
            raise r
        return list(r)

    def dormir(segundos: float) -> None:
        ahora[0] += segundos

    resultado = esperar_plano_de_datos.esperar(
        minutos,
        listar=listar,
        superada=lambda: superadas.pop(0) if superadas else False,
        dormir=dormir,
        reloj=lambda: ahora[0],
    )
    assert resultado == esperado


def test_una_pasada_retenida_por_concurrency_cuenta(monkeypatch: pytest.MonkeyPatch) -> None:
    """Está en ``pending``, que un filtro ``queued``/``in_progress`` no devuelve."""
    respuesta = (
        '{"workflow_runs": [{"name": "p", "status": "pending", "html_url": "u"},'
        ' {"name": "p", "status": "completed", "html_url": "v"}]}'
    )
    monkeypatch.setattr(esperar_plano_de_datos, "salida", lambda *_o: respuesta)
    assert set(esperar_plano_de_datos.pasadas_en_curso("o/r")) == {"p (pending): u"}


def test_el_plano_de_datos_vigilado_existe() -> None:
    vigilados = set(esperar_plano_de_datos.PLANO_DE_DATOS)
    assert vigilados <= {f.name for f in (_REPO / ".github" / "workflows").iterdir()}
    assert {*reprocesos.WORKFLOWS_DE_INGESTA, "reprocesos.yml"} <= vigilados


# El aviso


def _needs(
    *,
    servida: str = "false",
    retirada: str = "",
    api_verificada: str = "",
    migrada: str = "",
    **resultados: str,
) -> dict[str, Any]:
    base = {"plan": "success", "migrar": "skipped", "desplegar": "skipped", "volver": "skipped"}
    needs: dict[str, Any] = {
        k: {"result": v, "outputs": {}} for k, v in (base | resultados).items()
    }
    needs["plan"]["outputs"] = {"accion": "entregar", "anterior": _SERVIDO}
    needs["migrar"]["outputs"] = {"migrada": migrada}
    needs["desplegar"]["outputs"] = {"servida": servida, "api_verificada": api_verificada}
    needs["volver"]["outputs"] = {"retirada": retirada}
    return needs


@pytest.mark.parametrize(
    ("needs", "titulo"),
    [
        (_needs(migrar="failure"), "falló la migración"),
        # El upgrade quedó hecho y fallaron los permisos del MCP: se despliega igual.
        (
            _needs(migrar="failure", migrada="true", desplegar="success", api_verificada="true"),
            "después de migrar",
        ),
        (
            _needs(migrar="failure", migrada="true", desplegar="failure", volver="failure"),
            "URGENTE",
        ),
        (
            _needs(desplegar="failure", volver="success", servida="true"),
            "volvió al commit anterior",
        ),
        # La API nunca dejó de servir el anterior: comprobarlo no prueba que se volviera.
        (_needs(desplegar="failure", volver="success"), "no llegó a servir"),
        (_needs(desplegar="failure", volver="success", retirada="true"), "desplegó a mano"),
        (_needs(desplegar="failure", volver="failure"), "URGENTE"),
        (_needs(desplegar="failure"), "no se volvió atrás"),
        (_needs(desplegar="failure", api_verificada="true"), "la API está bien"),
        (_needs(web="failure"), "la API está bien"),
        (_needs(web="cancelled"), "la API está bien"),
    ],
)
def test_el_aviso_dice_en_que_estado_quedo_produccion(needs: dict[str, Any], titulo: str) -> None:
    assert titulo in avisar_entrega.redactar(needs)[0]


def test_el_aviso_de_parada_lleva_el_motivo_y_los_comandos() -> None:
    needs = _needs(plan="failure")
    needs["plan"]["outputs"] = {"accion": "parar", "motivo": "v3_borrado (borra)"}
    _, cuerpo = avisar_entrega.redactar(needs)
    assert "v3_borrado (borra)" in cuerpo
    assert "migrate.yml -f mode=apply" in cuerpo


# El smoke de una vuelta atrás


@pytest.mark.parametrize(
    ("adelantado", "revision", "tolerado"),
    [
        (None, "ahead (v2 > v1)", False),
        ("false", "ahead (v2 > v1)", False),
        ("true", "ahead (v2 > v1)", True),
        ("true", "behind (v1 < v2)", False),
    ],
)
def test_el_smoke_solo_tolera_ahead_en_una_vuelta_atras(
    monkeypatch: pytest.MonkeyPatch, adelantado: str | None, revision: str, tolerado: bool
) -> None:
    monkeypatch.delenv("SMOKE_ESQUEMA_ADELANTADO", raising=False)
    if adelantado:
        monkeypatch.setenv("SMOKE_ESQUEMA_ADELANTADO", adelantado)
    fallo = smoke_prod._status_ok({"status": "degraded", "schema_revision": revision})
    assert (fallo is None) is tolerado
