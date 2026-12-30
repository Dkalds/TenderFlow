"""``pliegos.yml`` propaga lo que necesita la pre-generación del resumen IA.

Sin ``RESUMEN_PREGEN_ENABLED`` la fase se queda en ``disabled``, y sin ``REDIS_URL`` se
salta por falta de caché compartida: en los dos casos el cron no genera nada, y no falla.
"""

from __future__ import annotations

from typing import Any

from tests.workflows_comun import leer, pasos


def _step(nombre: str) -> dict[str, Any]:
    return next(s for s in pasos(leer("pliegos.yml")) if s.get("name") == nombre)


def test_el_batch_recibe_redis_de_los_secrets() -> None:
    env = _step("Run pliegos batch (fetch + chunk + embed)")["env"]
    assert env["REDIS_URL"] == "${{ secrets.REDIS_URL }}"
    assert env["REDIS_PASSWORD"] == "${{ secrets.REDIS_PASSWORD }}"


def test_resumen_pregen_solo_se_exporta_si_la_variable_existe() -> None:
    """Sin la variable de repo no se exporta nada: manda el default del código (apagado)."""
    step = _step("Exportar overrides de repositorio definidos")
    assert step["env"]["IN_RESUMEN_PREGEN_ENABLED"] == "${{ vars.RESUMEN_PREGEN_ENABLED }}"
    assert 'if [ -n "${IN_RESUMEN_PREGEN_ENABLED:-}" ]; then' in step["run"]
    assert (
        'echo "RESUMEN_PREGEN_ENABLED=$IN_RESUMEN_PREGEN_ENABLED" >> "$GITHUB_ENV"' in step["run"]
    )
