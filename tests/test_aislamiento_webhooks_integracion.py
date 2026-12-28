"""Qué webhooks lee el despachador, contra Postgres.

La decisión, con dobles, está en ``tests/test_unit_webhooks_aislamiento_tenant.py``.
"""

from __future__ import annotations

from db.repositories.webhooks import WebhookRepository
from tests.usuarios import crear_usuario_con_organizacion


def test_los_suscriptores_de_un_evento_son_los_de_su_organizacion_y_los_globales(tmp_db):
    repo = WebhookRepository()
    _, org_a = crear_usuario_con_organizacion("aislamiento-wh-a@example.test")
    _, org_b = crear_usuario_con_organizacion("aislamiento-wh-b@example.test")

    def _crear(organization_id: int | None) -> int:
        webhook_id, _ = repo.create(
            name="w",
            url=f"https://hooks.example.com/{organization_id}",
            event_types=["*"],
            organization_id=organization_id,
        )
        return webhook_id

    def _suscriptores(organization_id: int | None) -> set[int]:
        return {w["id"] for w in repo.list_active_subscribers(organization_id=organization_id)}

    de_a, de_b, de_instancia = _crear(org_a), _crear(org_b), _crear(None)

    assert _suscriptores(org_a) == {de_a, de_instancia}
    assert _suscriptores(org_b) == {de_b, de_instancia}
    # Un evento sin organización no es de ninguna: solo la integración de instancia.
    assert _suscriptores(None) == {de_instancia}
