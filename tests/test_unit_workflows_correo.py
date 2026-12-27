"""El cierre de la pasada manda correos a personas desde GitHub Actions.

Sus enlaces de baja necesitan la misma clave con la que la API los verifica y el
origen del sitio. Los workflows no pasaban ninguno de los dos y los correos
salían sin enlace de baja y con el resto de enlaces a ``localhost``.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml

from services import app_urls, email_digest
from shared import signing

_WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _envs_de_los_cierres() -> dict[str, dict[str, Any]]:
    """``env`` de cada step que corre el cierre: todo ``run_update`` menos la ingesta."""
    envs: dict[str, dict[str, Any]] = {}
    for fichero in sorted(_WORKFLOWS.glob("*.yml")):
        for job in yaml.safe_load(fichero.read_text(encoding="utf-8"))["jobs"].values():
            for step in job.get("steps", []):
                orden = str(step.get("run", ""))
                if "-m scheduler.run_update" in orden and "--fase ingesta" not in orden:
                    envs[f"{fichero.name}: {step['name']}"] = step.get("env", {})
    return envs


_CIERRES = _envs_de_los_cierres()


@pytest.fixture()
def _claves_limpias() -> Iterator[None]:
    signing.reload_keys()
    yield
    signing.reload_keys()


def test_los_dos_carriles_con_cierre_estan_cubiertos() -> None:
    assert {c.split(":")[0] for c in _CIERRES} == {"scrape-daily.yml", "scrape-bulk.yml"}


@pytest.mark.parametrize("env", _CIERRES.values(), ids=_CIERRES.keys())
def test_el_cierre_recibe_las_claves_de_firma(env: dict[str, Any]) -> None:
    assert env.get("SIGNING_KEY") == "${{ secrets.SIGNING_KEY }}"
    assert env.get("SIGNING_KEYS_JSON") == "${{ secrets.SIGNING_KEYS_JSON }}"
    assert env.get("SIGNING_KEY_ACTIVE") == "${{ vars.SIGNING_KEY_ACTIVE }}"
    # Sin ella, un webhook se firmaría con SIGNING_KEY aunque la API use la suya.
    assert env.get("WEBHOOK_SIGNING_KEY") == "${{ secrets.WEBHOOK_SIGNING_KEY }}"


@pytest.mark.usefixtures("_claves_limpias")
@pytest.mark.parametrize("env", _CIERRES.values(), ids=_CIERRES.keys())
def test_el_enlace_de_baja_del_cierre_va_al_sitio_y_la_api_lo_acepta(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Un secreto sin crear llega como cadena vacía, igual que aquí los dos de rotación.
    monkeypatch.setenv("SIGNING_KEY", "k" * 40)
    monkeypatch.setenv("SIGNING_KEYS_JSON", "")
    monkeypatch.setenv("SIGNING_KEY_ACTIVE", "")
    monkeypatch.setattr(app_urls.settings, "ENV", "prod")
    monkeypatch.setattr(
        app_urls.settings, "CORS_ALLOWED_ORIGINS", env.get("CORS_ALLOWED_ORIGINS", "")
    )

    url = email_digest.url_de_baja_de_tipo(7, "informe_semanal", app_urls.frontend_base_url())

    assert url is not None
    partes = urlsplit(url)
    assert partes.scheme == "https"
    assert partes.hostname not in {"localhost", "127.0.0.1"}
    token = parse_qs(partes.query)["t"][0]
    assert email_digest.verificar_token_de_baja_de_tipo(7, "informe_semanal", token)
