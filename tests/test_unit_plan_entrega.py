"""Qué decide la entrega automática antes de tocar producción (ADR-042).

Sin red ni base de datos: GitHub, la API y ``alembic_version`` son dobles.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from scheduler import reprocesos
from scripts import avisar_entrega, esperar_plano_de_datos, plan_entrega, smoke_prod
from scripts.clasificar_migracion import Veredicto

_REPO = Path(__file__).resolve().parents[1]
_NUEVO = "a" * 40
_SERVIDO = "b" * 40

_BUENA = Veredicto("v2_columna", ())
_MALA = Veredicto("v3_borrado", ("borra: drop table t",))


def _decidir(**cambios: Any) -> plan_entrega.Plan:
    caso: dict[str, Any] = {
        "commit": _NUEVO,
        "servido": _SERVIDO,
        "cambiados": ["api/main.py"],
        "pendientes": frozenset(),
        "veredictos": [],
    }
    return plan_entrega.decidir(**(caso | cambios))


# ── La decisión ──────────────────────────────────────────────────────────────


def test_un_cambio_de_codigo_se_despliega_sin_tocar_la_bd() -> None:
    plan = _decidir()
    assert (plan.accion, plan.modo_bd, plan.anterior) == ("entregar", "", _SERVIDO)


def test_lo_ya_servido_no_se_vuelve_a_desplegar() -> None:
    assert _decidir(servido=_NUEVO).accion == "nada"


@pytest.mark.parametrize(
    "rutas",
    [["docs/README.md"], ["web/src/app/page.tsx", "tests/test_x.py"], ["AGENTS.md"], []],
)
def test_un_push_que_no_llega_a_la_imagen_no_despliega(rutas: list[str]) -> None:
    assert _decidir(cambiados=rutas).accion == "nada"


@pytest.mark.parametrize("ruta", ["requirements-api.txt", "services/x/README.md", "docker/a.md"])
def test_ante_la_duda_se_despliega(ruta: str) -> None:
    assert _decidir(cambiados=["docs/a.md", ruta]).accion == "entregar"


def test_una_migracion_aditiva_se_aplica() -> None:
    plan = _decidir(pendientes=frozenset({"v2_columna"}), veredictos=[_BUENA])
    assert (plan.accion, plan.modo_bd, plan.anterior) == ("entregar", "apply", _SERVIDO)


def test_una_sola_migracion_no_aditiva_lo_para_todo() -> None:
    plan = _decidir(pendientes=frozenset({"v2_columna", "v3_borrado"}), veredictos=[_BUENA, _MALA])
    assert plan.accion == "parar"
    assert "v3_borrado (borra: drop table t)" in plan.motivo


def test_una_migracion_pendiente_no_se_salta_por_un_push_de_docs() -> None:
    """El push anterior no llegó a entregarse: el de docs hereda su migración."""
    plan = _decidir(
        cambiados=["docs/a.md"], pendientes=frozenset({"v3_borrado"}), veredictos=[_MALA]
    )
    assert plan.accion == "parar"


def test_no_se_vuelve_a_un_codigo_que_no_aguanta_el_esquema() -> None:
    """La no aditiva ya se aplicó a mano: se despliega, pero sin red."""
    plan = _decidir(veredictos=[_MALA])
    assert (plan.accion, plan.anterior) == ("entregar", "")


def test_si_no_se_sabe_que_cambio_se_entrega_sin_vuelta_atras() -> None:
    plan = _decidir(servido=None, cambiados=None)
    assert (plan.accion, plan.anterior) == ("entregar", "")


def test_una_bd_con_migraciones_desconocidas_para() -> None:
    assert _decidir(pendientes=None).accion == "parar"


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


def test_los_permisos_del_mcp_se_reaplican_aunque_no_haya_migracion() -> None:
    assert _decidir(cambiados=[plan_entrega.GRANTS_MCP]).modo_bd == "grants-mcp"


def test_lo_que_se_da_por_fuera_de_la_imagen_lo_excluye_dockerignore() -> None:
    excluido = (_REPO / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert set(plan_entrega.FUERA_DE_LA_IMAGEN) <= set(excluido)
    assert "*.md" in excluido


# ── El CLI ───────────────────────────────────────────────────────────────────


def _salida(capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    return dict(linea.split("=", 1) for linea in capsys.readouterr().out.splitlines())


@pytest.mark.parametrize(("punta", "checkout"), [(_SERVIDO, _NUEVO), (_NUEVO, _SERVIDO)])
def test_un_commit_superado_no_se_entrega(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], punta: str, checkout: str
) -> None:
    monkeypatch.setattr(plan_entrega, "punta_de_master", lambda: punta)
    monkeypatch.setattr(plan_entrega, "commit_del_checkout", lambda: checkout)
    monkeypatch.setattr(plan_entrega, "sin_configurar", lambda _e: [])
    monkeypatch.setenv("SMOKE_BASE_URL", "https://api.example.com")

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


def test_parar_sale_en_rojo_con_los_comandos(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    plan = plan_entrega.Plan("parar", "migración que no\npuede aplicarse sola")
    monkeypatch.setattr(plan_entrega, "sin_configurar", lambda _e: [])
    monkeypatch.setattr(plan_entrega, "planificar", lambda _c, _b: (plan, [_MALA]))
    monkeypatch.setenv("SMOKE_BASE_URL", "https://api.example.com")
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


# ── Esperar un hueco del plano de datos ──────────────────────────────────────


def _esperar(respuestas: list[Any], minutos: float, superada: list[bool] | None = None) -> str:
    ahora = [0.0]
    superadas = superada or []

    def listar() -> list[str]:
        r = respuestas.pop(0) if len(respuestas) > 1 else respuestas[0]
        if isinstance(r, Exception):
            raise r
        return list(r)

    def dormir(segundos: float) -> None:
        ahora[0] += segundos

    return esperar_plano_de_datos.esperar(
        minutos,
        listar=listar,
        superada=lambda: superadas.pop(0) if superadas else False,
        dormir=dormir,
        reloj=lambda: ahora[0],
    )


def test_a_mano_no_espera() -> None:
    assert _esperar([["scrape (in_progress)"], []], 0) == "ocupada"
    assert _esperar([[]], 0) == "libre"


def test_en_la_entrega_espera_el_hueco_y_se_rinde_al_vencer() -> None:
    assert _esperar([["x"], ["x"], []], 10) == "libre"
    assert _esperar([["x"]], 10) == "ocupada"


def test_se_retira_si_llega_un_commit_mas_nuevo() -> None:
    assert _esperar([["x"]], 10, superada=[False, True]) == "superada"


def test_un_fallo_de_github_no_da_el_hueco_por_libre() -> None:
    fallo = subprocess.CalledProcessError(1, "gh")
    assert _esperar([fallo], 0) == "ocupada"
    assert _esperar([fallo, []], 10) == "libre"


def test_una_pasada_retenida_por_concurrency_cuenta(monkeypatch: pytest.MonkeyPatch) -> None:
    """Está en ``pending``, que un filtro ``queued``/``in_progress`` no devuelve."""
    monkeypatch.setattr(
        esperar_plano_de_datos,
        "salida",
        lambda *_o: (
            '{"workflow_runs": [{"name": "p", "status": "pending", "html_url": "u"},'
            ' {"name": "p", "status": "completed", "html_url": "v"}]}'
        ),
    )
    assert set(esperar_plano_de_datos.pasadas_en_curso("o/r")) == {"p (pending): u"}


def test_el_plano_de_datos_vigilado_existe() -> None:
    for workflow in esperar_plano_de_datos.PLANO_DE_DATOS:
        assert (_REPO / ".github" / "workflows" / workflow).is_file()
    ingesta = {*reprocesos.WORKFLOWS_DE_INGESTA, "reprocesos.yml"}
    assert ingesta <= set(esperar_plano_de_datos.PLANO_DE_DATOS)


# ── El aviso ─────────────────────────────────────────────────────────────────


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


# ── El smoke de una vuelta atrás ─────────────────────────────────────────────


def test_el_smoke_solo_tolera_ahead_en_una_vuelta_atras(monkeypatch: pytest.MonkeyPatch) -> None:
    ahead = {"status": "degraded", "schema_revision": "ahead (v2 > v1)"}
    behind = {"status": "degraded", "schema_revision": "behind (v1 < v2)"}

    monkeypatch.delenv("SMOKE_ESQUEMA_ADELANTADO", raising=False)
    assert smoke_prod._status_ok(ahead) is not None
    monkeypatch.setenv("SMOKE_ESQUEMA_ADELANTADO", "false")
    assert smoke_prod._status_ok(ahead) is not None
    monkeypatch.setenv("SMOKE_ESQUEMA_ADELANTADO", "true")
    assert smoke_prod._status_ok(ahead) is None
    assert smoke_prod._status_ok(behind) is not None
