"""La política de retención es configuración publicada, no literales (C9.3).

Antes de este ítem los plazos vivían en tres sitios que podían divergir sin que
nada fallara: los argumentos por defecto de `run_retention`, los `--*-days` del
CLI y el job programado. Ninguno de los tres aparecía en `docs/SECURITY.md`.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from config.settings import Settings, settings
from scheduler import retention
from scheduler.retention import COLUMNA_FECHA, POLITICA_RETENCION, ReglaRetencion

ROOT = Path(__file__).resolve().parent.parent

# `30` es el factor meses→días de `ReglaRetencion`; el resto, índices y
# centinelas. Cualquier otro entero es sospechoso de ser un plazo escondido.
_ENTEROS_PERMITIDOS = frozenset({0, 1, -1, 2, 30})


def test_sin_plazos_literales_en_retention() -> None:
    arbol = ast.parse((ROOT / "scheduler" / "retention.py").read_text(encoding="utf-8"))
    enteros = {
        nodo.value
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Constant) and type(nodo.value) is int
    }
    sospechosos = enteros - _ENTEROS_PERMITIDOS
    assert not sospechosos, (
        f"scheduler/retention.py contiene enteros que parecen plazos: {sorted(sospechosos)}. "
        "Los plazos van en RETENTION_* (config/settings.py) y se declaran en POLITICA_RETENCION."
    )


def test_toda_tabla_purgada_tiene_politica() -> None:
    """`COLUMNA_FECHA` y `POLITICA_RETENCION` describen el mismo conjunto.

    Una tabla que se purga sin fila en la política se purgaría sin aparecer en
    `docs/SECURITY.md`; una fila sin tabla publicaría un plazo que nadie aplica.
    """
    # Se purgan por camino propio: DLQ resueltos, ventanas expiradas, altas sin
    # verificar y binarios del almacén de objetos.
    solo_camino_propio = {"failed_extractions", "rate_limits", "users", "documentos"}

    assert not solo_camino_propio & COLUMNA_FECHA.keys()
    assert {r.tabla for r in POLITICA_RETENCION} == COLUMNA_FECHA.keys() | solo_camino_propio


def test_licitaciones_history_se_purga_por_su_fecha_de_captura() -> None:
    assert COLUMNA_FECHA["licitaciones_history"] == "captured_at"


@pytest.mark.parametrize("regla", POLITICA_RETENCION, ids=lambda r: r.tabla)
def test_cada_regla_apunta_a_un_ajuste_real(regla: ReglaRetencion) -> None:
    assert regla.ajuste.startswith("RETENTION_"), f"{regla.ajuste} no es un ajuste de retención"
    assert hasattr(settings, regla.ajuste), f"{regla.ajuste} no existe en config/settings.py"
    assert regla.dias >= 0


def test_documento_de_retencion_al_dia() -> None:
    """`docs/SECURITY.md` publica exactamente lo que el código aplica."""
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "gen_retention_doc.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, (
        "docs/SECURITY.md tiene la política de retención desfasada. "
        f"Regenerá con `python scripts/gen_retention_doc.py`.\n{proc.stderr}"
    )


def test_env_example_documenta_los_plazos() -> None:
    texto = (ROOT / ".env.example").read_text(encoding="utf-8")
    faltan = [
        nombre
        for nombre in type(settings).model_fields
        if nombre.startswith("RETENTION_") and nombre not in texto
    ]
    assert not faltan, f"RETENTION_* sin documentar en .env.example: {faltan}"


def test_plazo_negativo_se_rechaza() -> None:
    """Un typo en una variable de entorno no puede abrir un `DELETE` sin cota."""
    with pytest.raises(ValueError, match="retenci"):
        Settings(RETENTION_AUDIT_LOG_DAYS=-1)  # type: ignore[call-arg]


def test_plazo_cero_de_altas_sin_verificar_no_borra_cuentas(monkeypatch) -> None:
    def _no_debe_llamarse(*_args: object, **_kwargs: object) -> int:
        raise AssertionError("con plazo 0 no se purgan las altas sin verificar")

    monkeypatch.setattr(settings, "RETENTION_UNVERIFIED_SIGNUP_DAYS", 0)
    monkeypatch.setattr(retention, "purgar_por_fecha", lambda *_a, **_k: {})
    monkeypatch.setattr("db.email_verification.delete_stale_unverified", _no_debe_llamarse)

    assert retention.run_retention(apply=True) == {"users": 0}
