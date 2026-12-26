"""La edad de los secretos se mide sola, avisa a tiempo y no guarda ningún valor."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml

from db.repositories.secretos_huellas import EdadSecreto
from services import secretos_edad
from services.secretos_edad import NO_MEDIBLES, NO_ROTAN, VIGILADOS, avisar, medir, viejos

_RAIZ = Path(__file__).resolve().parents[1]
_SECURITY = (_RAIZ / "docs" / "SECURITY.md").read_text(encoding="utf-8")
_AHORA = datetime(2026, 12, 26, tzinfo=UTC)

# ── La tabla, el código y los secretos reales dicen lo mismo ─────────────────


def _tabla(titulo: str) -> set[str]:
    seccion = _SECURITY.split(f"### {titulo}\n", 1)[1].split("\n#", 1)[0]
    return set(re.findall(r"^\| `([A-Z0-9_]+)`", seccion, re.MULTILINE))


def test_la_tabla_de_security_y_el_codigo_llevan_los_mismos_secretos() -> None:
    assert _tabla("Rotan cada 90 días") == set(VIGILADOS) | set(NO_MEDIBLES)
    assert _tabla("No rotan por calendario") == set(NO_ROTAN)


def test_ningun_secreto_esta_en_dos_listas() -> None:
    listas = [set(VIGILADOS), set(NO_MEDIBLES), set(NO_ROTAN)]
    assert sum(map(len, listas)) == len(set().union(*listas))


#: ``sync: false`` de ``render.yaml`` que son configuración de cada instalación
#: (direcciones, listas, tamaños), no una credencial.
_CONFIGURACION = {
    "ALERT_MIN_LEVEL",
    "ALERT_SMTP_HOST",
    "ALERT_SMTP_PORT",
    "CORS_ALLOWED_ORIGINS",
    "DB_READ_POOL_SIZE",
    "EMAIL_FROM",
    "EMAIL_REPLY_TO",
    "FORWARDED_ALLOW_IPS",
    "FRONTEND_URL",
    "GF_SERVER_ROOT_URL",
    "JOBS_CONSUMIDOR_EN_API",
    "MCP_GOOGLE_REDIRECT_URI",
    "MCP_PUBLIC_URL",
    "OAUTH_ADMIN_EMAILS",
    "OAUTH_ALLOWED_DOMAINS",
    "OAUTH_ALLOWED_EMAILS",
    "OAUTH_REDIRECT_URI",
    "WEBHOOK_ALLOWED_HOSTS",
}


def test_ningun_secreto_de_actions_ni_de_render_queda_sin_clasificar() -> None:
    """El que añada un secreto decide si rota: no puede olvidársele a nadie."""
    de_actions: set[str] = set()
    for fichero in (_RAIZ / ".github" / "workflows").glob("*.yml"):
        de_actions |= set(re.findall(r"secrets\.([A-Z0-9_]+)", fichero.read_text(encoding="utf-8")))
    render = yaml.safe_load((_RAIZ / "render.yaml").read_text(encoding="utf-8"))
    de_render = {
        e["key"] for s in render["services"] for e in s.get("envVars", []) if e.get("sync") is False
    }
    # Los que el código sabe leer aunque hoy nadie los tenga puestos.
    codigo = "\n".join(f.read_text(encoding="utf-8") for f in (_RAIZ / "config").glob("*.py"))
    de_config = set(re.findall(r"^\s+([A-Z0-9_]+): SecretStr\b", codigo, re.MULTILINE))
    de_config |= {
        nombre
        for nombre in re.findall(r"environ(?:\.get\(|\[)\s*\"([A-Z0-9_]+)\"", codigo)
        if re.search(r"(SECRET|PASSWORD|TOKEN|KEY)$", nombre)
    }
    assert {"OAUTH_MICROSOFT_CLIENT_SECRET", "DOCUMENT_BLOB_SUPABASE_KEY"} <= de_config
    declarados = set(VIGILADOS) | set(NO_MEDIBLES) | set(NO_ROTAN)
    assert de_actions - declarados == set()
    assert de_render - declarados - _CONFIGURACION == set()
    assert de_config - declarados == set()


def test_el_rol_con_ddl_solo_lo_ven_los_workflows_que_lo_usan() -> None:
    con_admin = {
        f.name
        for f in (_RAIZ / ".github" / "workflows").glob("*.yml")
        if "secrets.DATABASE_ADMIN_URL" in f.read_text(encoding="utf-8")
    }
    assert con_admin == {"migrate.yml", "entrega.yml", "mantenimiento-mensual.yml"}


def test_el_workflow_mide_todo_lo_vigilado_que_vive_en_actions() -> None:
    usados: set[str] = set()
    for fichero in (_RAIZ / ".github" / "workflows").glob("*.yml"):
        if fichero.name != "secretos.yml":
            usados |= set(re.findall(r"secrets\.([A-Z0-9_]+)", fichero.read_text(encoding="utf-8")))
    doc: dict[Any, Any] = yaml.safe_load(
        (_RAIZ / ".github" / "workflows" / "secretos.yml").read_text(encoding="utf-8")
    )
    (paso,) = [s for s in doc["jobs"]["edad"]["steps"] if "secretos_edad" in str(s.get("run"))]
    assert set(VIGILADOS) & usados == set(VIGILADOS) & set(paso["env"])
    # Con todos los secretos a mano, nada que pueda lanzar un tercero.
    assert set(doc[True]) == {"schedule", "workflow_dispatch"}


def _ancla(titulo: str) -> str:
    """El ``id`` que GitHub da a un encabezado."""
    texto = unicodedata.normalize("NFC", titulo.strip().lower())
    return re.sub(r"[^\w\- ]", "", texto).replace(" ", "-")


@pytest.mark.parametrize("nombre", sorted(VIGILADOS))
def test_el_enlace_del_aviso_lleva_a_un_procedimiento_que_existe(nombre: str) -> None:
    fichero, ancla = VIGILADOS[nombre].split("#")
    texto = (_RAIZ / "docs" / fichero).read_text(encoding="utf-8")
    assert ancla in {_ancla(t) for t in re.findall(r"^#+ (.+)$", texto, re.MULTILINE)}


# ── Cuándo se avisa ─────────────────────────────────────────────────────────


def _fila(
    dias: int, *, nombre: str = "DATABASE_URL", estrenada: bool = False, hace: int = 0
) -> EdadSecreto:
    return EdadSecreto(
        plano="actions",
        nombre=nombre,
        vista_desde=_AHORA - timedelta(days=dias),
        estrenada=estrenada,
        comprobada_en=_AHORA - timedelta(days=hace),
    )


@pytest.mark.parametrize(("dias", "tramo"), [(79, None), (80, "pronto"), (89, "pronto")])
def test_avisa_a_los_80(dias: int, tramo: str | None) -> None:
    assert [s.tramo for s in viejos([_fila(dias)], _AHORA)] == ([tramo] if tramo else [])


def test_vence_a_los_90_y_el_mas_viejo_va_primero() -> None:
    lista = viejos([_fila(80), _fila(90, nombre="SMOKE_API_KEY")], _AHORA)
    assert [(s.nombre, s.tramo) for s in lista] == [
        ("SMOKE_API_KEY", "vencido"),
        ("DATABASE_URL", "pronto"),
    ]


def test_no_reclama_lo_que_ya_no_se_comprueba_ni_lo_que_no_rota() -> None:
    assert viejos([_fila(200, hace=31), _fila(200, nombre="AUDIT_HMAC_KEY")], _AHORA) == []


def test_el_correo_dice_nombre_plano_edad_y_enlace_y_el_log_no() -> None:
    with (
        patch.object(secretos_edad.secretos_huellas, "edades", return_value=[_fila(91)]),
        patch("observability.alerts._send_smtp", return_value=True) as correo,
        patch("observability.alerts.log") as log,
    ):
        avisar(_AHORA)
    titulo, cuerpo = correo.call_args.args[1:3]
    assert "1" in titulo
    assert "- DATABASE_URL (actions): 91 días, pasó los 90. https://" in cuerpo
    assert "SECURITY.md#postgres--supabase-database_url" in cuerpo
    assert "al menos" not in cuerpo
    # De los que nadie puede medir, que se acuerde este correo.
    assert all(nombre in cuerpo for nombre in NO_MEDIBLES)
    # Los logs de Actions son públicos.
    assert "91 días" not in str(log.mock_calls)


def test_un_secreto_estrenado_dice_que_su_edad_real_es_mayor() -> None:
    with (
        patch.object(
            secretos_edad.secretos_huellas, "edades", return_value=[_fila(80, estrenada=True)]
        ),
        patch("observability.alerts._send_smtp", return_value=True) as correo,
    ):
        avisar(_AHORA)
    cuerpo = correo.call_args.args[2]
    assert "al menos 80 días, cumple 90 en 10" in cuerpo
    assert "la real es mayor" in cuerpo


@pytest.mark.usefixtures("tmp_db")
def test_recuerda_cada_semana_y_no_cada_dia_pero_la_escalada_sale_ya() -> None:
    from db import job_locks
    from db.database import connect

    assert job_locks  # registra las ventanas
    filas = [_fila(80)]
    with (
        patch.object(secretos_edad.secretos_huellas, "edades", side_effect=lambda: filas),
        patch("observability.alerts._send_smtp", return_value=True) as correo,
    ):
        avisar(_AHORA)
        avisar(_AHORA)
        assert correo.call_count == 1
        filas[:] = [_fila(90)]
        avisar(_AHORA)
        assert correo.call_count == 2
        with connect() as c:
            ventanas = c.execute(
                "SELECT DISTINCT expires_at::timestamptz - acquired_at::timestamptz FROM job_locks"
            ).fetchall()
            c.execute("UPDATE job_locks SET expires_at = acquired_at")
        assert [v[0] for v in ventanas] == [timedelta(days=7)]
        avisar(_AHORA)
        assert correo.call_count == 3


@pytest.mark.usefixtures("tmp_db")
def test_rotar_uno_cada_dia_no_manda_un_correo_cada_dia(capfd: pytest.CaptureFixture[str]) -> None:
    """La lista encoge porque el propietario está haciendo lo que se le pidió."""
    nombres = sorted(VIGILADOS)[:6]
    filas = [_fila(80, nombre=n) for n in nombres]
    with (
        patch.object(secretos_edad.secretos_huellas, "edades", side_effect=lambda: filas),
        patch("observability.alerts._send_smtp", return_value=True) as correo,
    ):
        while filas:
            avisar(_AHORA)
            filas.pop()
        assert correo.call_count == 1

        # Uno nuevo sale ya, y renueva los demás: no llega otro correo por separado.
        filas[:] = [_fila(80, nombre=nombres[0]), _fila(80, nombre="SMOKE_API_KEY")]
        avisar(_AHORA)
        avisar(_AHORA)
        assert correo.call_count == 2
    # El nombre del lock va a un log público.
    salida = "".join(capfd.readouterr())
    assert not any(nombre in salida for nombre in nombres)


@pytest.mark.usefixtures("tmp_db")
def test_un_correo_que_no_salio_no_gasta_la_ventana_de_ningun_secreto() -> None:
    filas = [_fila(80), _fila(90, nombre="SMOKE_API_KEY")]
    with (
        patch.object(secretos_edad.secretos_huellas, "edades", return_value=filas),
        patch("observability.alerts._send_smtp", side_effect=[False, True]) as correo,
    ):
        for _ in range(3):
            avisar(_AHORA)
    assert correo.call_count == 2


# ── La medición, contra Postgres ─────────────────────────────────────────────

_VALOR = "valor-sintetico-" + "a" * 20
_OTRO = "valor-sintetico-" + "b" * 20


def _filas() -> dict[str, dict[str, Any]]:
    from db.database import connect

    with connect() as c:
        filas = c.execute(
            "SELECT nombre, huella, vista_desde, estrenada, comprobada_en FROM secretos_huellas"
        ).fetchall()
    return {
        str(f[0]): {"huella": f[1], "desde": f[2], "estrenada": f[3], "comprobada": f[4]}
        for f in filas
    }


def _envejecer(dias: int) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "UPDATE secretos_huellas SET vista_desde = vista_desde - make_interval(days => %s), "
            "comprobada_en = comprobada_en - make_interval(days => 1)",
            (dias,),
        )


@pytest.mark.usefixtures("tmp_db")
def test_el_mismo_valor_no_reinicia_la_edad_y_uno_nuevo_si() -> None:
    entorno = {"SMOKE_API_KEY": _VALOR, "NVIDIA_API_KEY": "  ", "AUDIT_HMAC_KEY": _VALOR}
    assert medir("actions", entorno) == {"comprobados": 1, "nuevos": 1, "cambiados": 0}
    _envejecer(50)
    antes = _filas()["SMOKE_API_KEY"]

    assert medir("actions", entorno) == {"comprobados": 1, "nuevos": 0, "cambiados": 0}
    igual = _filas()["SMOKE_API_KEY"]
    assert igual["desde"] == antes["desde"]
    assert igual["estrenada"] is True
    assert igual["comprobada"] > antes["comprobada"]

    assert medir("actions", {"SMOKE_API_KEY": _OTRO})["cambiados"] == 1
    nueva = _filas()["SMOKE_API_KEY"]
    assert datetime.now(UTC) - nueva["desde"] < timedelta(minutes=5)
    # Ya se conoce la edad real: se le ha visto nacer.
    assert nueva["estrenada"] is False


@pytest.mark.usefixtures("tmp_db")
def test_cada_plano_lleva_su_cuenta() -> None:
    from db.repositories import secretos_huellas

    medir("actions", {"NVIDIA_API_KEY": _VALOR})
    medir("api", {"NVIDIA_API_KEY": _VALOR})
    assert [(e["plano"], e["nombre"]) for e in secretos_huellas.edades()] == [
        ("actions", "NVIDIA_API_KEY"),
        ("api", "NVIDIA_API_KEY"),
    ]


@pytest.mark.usefixtures("tmp_db")
def test_de_una_url_solo_cuenta_la_contrasena() -> None:
    def dsn(clave: str, resto: str) -> dict[str, str]:
        return {"DATABASE_URL": f"postgresql://usuario:{clave}@{resto}"}

    medir("api", dsn(_VALOR, "uno.example:5432/bd"))
    assert medir("api", dsn(_VALOR, "dos.example:6543/bd?sslmode=verify-full"))["cambiados"] == 0
    assert medir("api", dsn(_OTRO, "uno.example:5432/bd"))["cambiados"] == 1
    assert medir("api", {"REDIS_URL": "redis://redis.example:6379/0"})["comprobados"] == 0


@pytest.mark.usefixtures("tmp_db")
def test_ni_la_tabla_ni_el_log_llevan_nada_del_valor(capfd: pytest.CaptureFixture[str]) -> None:
    from db.database import connect

    medir("api", {"SMOKE_API_KEY": _VALOR})
    with connect() as c:
        volcado = str(c.execute("SELECT to_jsonb(s) FROM secretos_huellas s").fetchall())
    salida = "".join(capfd.readouterr())
    for texto in (volcado, salida):
        assert _VALOR not in texto
        assert _VALOR[:8] not in texto
    assert "$argon2id$" in volcado


@pytest.mark.usefixtures("tmp_db")
def test_la_tabla_nace_cerrada_a_los_roles_publicos_de_supabase() -> None:
    from db.database import connect

    with connect() as c:
        fila = c.execute(
            "SELECT relrowsecurity FROM pg_class WHERE oid = 'secretos_huellas'::regclass"
        ).fetchone()
    assert fila is not None and fila[0] is True


def test_el_mcp_no_ve_la_tabla() -> None:
    from mcp_server.catalogo import sentencias_grants

    assert not any("secretos_huellas" in s for s in sentencias_grants())


# ── El job de Actions ───────────────────────────────────────────────────────


def test_sin_la_migracion_no_mide_ni_falla() -> None:
    from db.schema_revision import Diagnostico
    from scheduler.jobs import secretos_edad as job

    with (
        patch.object(job, "diagnosticar", return_value=Diagnostico("behind (v1 < v2)")),
        patch.object(job, "medir") as medida,
    ):
        assert job.main() == 0
    medida.assert_not_called()


def test_se_apaga_con_su_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    from scheduler.jobs import secretos_edad as job

    monkeypatch.setattr(job.settings, "SECRETOS_EDAD_ENABLED", False)
    with patch.object(job, "medir") as medida:
        assert job.main() == 0
    medida.assert_not_called()


@pytest.mark.usefixtures("tmp_db")
def test_el_run_publico_solo_dice_recuentos(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    from scheduler.jobs import secretos_edad as job

    for nombre in VIGILADOS:
        monkeypatch.delenv(nombre, raising=False)
    monkeypatch.setenv("SMOKE_API_KEY", _VALOR)
    medir("actions", {"SMOKE_API_KEY": _VALOR})
    _envejecer(95)
    capfd.readouterr()
    with (
        patch.object(job, "diagnosticar") as schema,
        patch("observability.alerts._send_smtp", return_value=True) as correo,
    ):
        schema.return_value.resultado = "ok"
        assert job.main() == 0
    salida = "".join(capfd.readouterr())
    assert "::warning" in salida and "1 pasan de 80 días" in salida
    assert "SMOKE_API_KEY" not in salida
    assert "SMOKE_API_KEY (actions)" in correo.call_args.args[2]
