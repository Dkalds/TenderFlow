"""El cierre de la pasada manda correos a personas desde GitHub Actions.

Sus enlaces de baja necesitan la misma clave con la que la API los verifica y el
origen del sitio: sin ellos salen sin baja y el resto apunta a ``localhost``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from services import app_urls, email_digest
from shared import signing
from tests.workflows_comun import pasos, todos

#: ``env`` de cada paso que corre el cierre: todo ``run_update`` menos la ingesta.
_CIERRES: dict[str, dict[str, Any]] = {
    f"{fichero}: {paso['name']}": paso.get("env", {})
    for fichero, doc in todos().items()
    for paso in pasos(doc)
    if "-m scheduler.run_update" in paso.get("run", "") and "--fase ingesta" not in paso["run"]
}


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


@pytest.mark.parametrize("env", _CIERRES.values(), ids=_CIERRES.keys())
def test_el_cierre_recibe_la_lista_de_destinos_de_los_webhooks(env: dict[str, Any]) -> None:
    """Sin ella el cierre no envía ninguno: esperan en la cola hasta caducar."""
    assert env.get("WEBHOOK_ALLOWED_HOSTS") == "${{ vars.WEBHOOK_ALLOWED_HOSTS }}"


def test_el_examen_de_modelos_puede_avisar_por_correo_de_un_relevo() -> None:
    (env,) = (
        paso["env"]
        for paso in pasos(todos()["modelos-ia.yml"])
        if "-m scheduler.jobs.modelos_ia" in paso.get("run", "")
    )
    for clave in ("ALERT_EMAIL_TO", "ALERT_SMTP_USER", "ALERT_SMTP_PASSWORD"):
        assert env.get(clave) == f"${{{{ secrets.{clave} }}}}"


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
