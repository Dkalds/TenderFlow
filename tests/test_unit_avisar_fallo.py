"""El correo de un workflow programado en rojo sale con su nivel, su texto y el enlace al run."""

from __future__ import annotations

import pytest

from scripts import avisar_fallo


def test_avisa_con_el_enlace_al_run(monkeypatch: pytest.MonkeyPatch) -> None:
    enviados: list[tuple[tuple[str, ...], dict[str, str]]] = []
    monkeypatch.setattr(avisar_fallo, "notify", lambda *a, **kw: enviados.append((a, kw)))
    monkeypatch.setenv("RUN_URL", "https://example.test/run/1")

    assert avisar_fallo.main(["warn", "Título", "Cuerpo"]) == 0

    url = "https://example.test/run/1"
    assert enviados == [
        (("warn", "Título"), {"body": f"Cuerpo\n\nRun: {url}", "run_url": url}),
    ]
