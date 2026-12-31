"""El hilo de comentarios de una oportunidad: contrato HTTP y RGPD."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from db.database import connect_read
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_comments import PursuitCommentRepository
from scheduler.jobs.event_dispatch import dispatch_pending
from services.gdpr import anonymize_user_data, export_collaboration_data
from tests.escenarios import sembrar_licitacion
from tests.recorridos import exigir
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion


class Equipo:
    """Owner, member y viewer de una organización, y un forastero, ante una oportunidad."""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.ids = {
            rol: crear_usuario(f"{rol}@example.test")
            for rol in ("owner", "member", "viewer", "outsider")
        }
        repo = OrganizationRepository()
        self.oid = int(repo.create_organization("Equipo Bid", self.ids["owner"])["id"])
        repo.add_membership(self.oid, self.ids["member"], "member")
        repo.add_membership(self.oid, self.ids["viewer"], "viewer")
        self.quien = "owner"

    def principal(self) -> dict[str, Any]:
        return principal_de_sesion(self.ids[self.quien])

    def pedir(self, quien: str, metodo: str, ruta: str, codigo: int = 200, **kwargs: Any) -> Any:
        self.quien = quien
        kwargs["params"] = {"organization_id": self.oid, **kwargs.get("params", {})}
        return exigir(self.client.request(metodo, f"/api/v1/pursuits{ruta}", **kwargs), codigo)

    def abrir(self, licitacion_id: str) -> str:
        """La ruta del hilo de una oportunidad nueva."""
        sembrar_licitacion(licitacion_id, "Migración SAP")
        cuerpo = {"licitacion_id": licitacion_id, "organization_id": self.oid}
        return f"/{self.pedir('owner', 'POST', '', 201, json=cuerpo)['id']}/comments"

    def comentar(self, quien: str, hilo: str, texto: str, **kwargs: Any) -> Any:
        return self.pedir(quien, "POST", hilo, 201, json={"body": texto}, **kwargs)


@pytest.fixture
def equipo(client: TestClient) -> Iterator[Equipo]:
    equipo = Equipo(client)
    with autenticado_como(equipo.principal):
        yield equipo


@pytest.fixture
def hilo(equipo: Equipo) -> str:
    return equipo.abrir("LIC-COMMENTS")


def test_the_team_reads_the_thread_in_order_with_author_and_permissions(
    equipo: Equipo, hilo: str
) -> None:
    primero = equipo.comentar("member", hilo, "  ¿Vamos a por ella?  ")
    assert primero["body"] == "¿Vamos a por ella?"
    assert (primero["author_user_id"], primero["author_name"]) == (equipo.ids["member"], "member")
    assert primero["can_delete"] is True
    equipo.comentar("owner", hilo, "Sí, prepara el GO.")

    leido = equipo.pedir("viewer", "GET", hilo)
    assert leido["total"] == 2
    assert f"/{leido['pursuit_id']}/comments" == hilo
    assert leido["organization_id"] == equipo.oid
    assert [item["body"] for item in leido["items"]] == ["¿Vamos a por ella?", "Sí, prepara el GO."]
    # Un viewer no borra nada; el owner modera también lo ajeno.
    assert [item["can_delete"] for item in leido["items"]] == [False, False]
    como_owner = equipo.pedir("owner", "GET", hilo)
    assert [item["can_delete"] for item in como_owner["items"]] == [True, True]

    # El contador viaja en la ficha y en el tablero.
    assert equipo.pedir("owner", "GET", f"/{leido['pursuit_id']}")["comments_count"] == 2
    assert equipo.pedir("owner", "GET", "")["items"][0]["comments_count"] == 2


def test_the_thread_is_paginated_from_the_most_recent_comment(equipo: Equipo, hilo: str) -> None:
    for texto in ("uno", "dos", "tres"):
        equipo.comentar("owner", hilo, texto)

    ultimos = equipo.pedir("owner", "GET", hilo, params={"limit": 2})
    anteriores = equipo.pedir("owner", "GET", hilo, params={"limit": 2, "offset": 2})

    assert ultimos["total"] == 3
    assert [item["body"] for item in ultimos["items"]] == ["dos", "tres"]
    assert [item["body"] for item in anteriores["items"]] == ["uno"]


def test_a_viewer_cannot_write_and_an_outsider_is_denied_the_whole_thread(
    equipo: Equipo, hilo: str
) -> None:
    comentario = equipo.comentar("owner", hilo, "interno")

    denegado = equipo.pedir("viewer", "POST", hilo, 403, json={"body": "hola"})
    assert "viewer" in denegado["detail"]

    equipo.pedir("outsider", "GET", hilo, 403)
    equipo.pedir("outsider", "POST", hilo, 403, json={"body": "x"})
    equipo.pedir("outsider", "DELETE", f"{hilo}/{comentario['id']}", 403)
    assert equipo.pedir("owner", "GET", hilo)["total"] == 1


def test_an_unknown_pursuit_is_404(client: TestClient) -> None:
    hilo = "/api/v1/pursuits/424242/comments"
    with autenticado_como(principal_de_sesion(crear_usuario("comments-404@example.test"))):
        assert client.get(hilo).status_code == 404
        assert client.post(hilo, json={"body": "x"}).status_code == 404
        assert client.delete(f"{hilo}/1").status_code == 404


def test_an_empty_or_oversized_comment_is_422(equipo: Equipo, hilo: str) -> None:
    for cuerpo in ({"body": "   "}, {"body": "x" * 4001}, {}):
        equipo.pedir("owner", "POST", hilo, 422, json=cuerpo)
    assert equipo.pedir("owner", "GET", hilo)["total"] == 0


def test_a_retried_post_with_the_same_idempotency_key_does_not_duplicate(
    equipo: Equipo, hilo: str
) -> None:
    clave = {"X-Idempotency-Key": "comment-1"}
    primero = equipo.comentar("owner", hilo, "una vez", headers=clave)
    reintento = equipo.comentar("owner", hilo, "una vez", headers=clave)

    assert primero["id"] == reintento["id"]
    assert equipo.pedir("owner", "GET", hilo)["total"] == 1


def test_only_the_author_or_a_moderator_can_delete(equipo: Equipo, hilo: str) -> None:
    propio, moderado = (
        f"{hilo}/{equipo.comentar('member', hilo, texto)['id']}" for texto in ("mío 1", "mío 2")
    )
    del_owner = equipo.comentar("owner", hilo, "del owner")["id"]

    equipo.pedir("member", "DELETE", f"{hilo}/{del_owner}", 403)
    equipo.pedir("member", "DELETE", propio, 204)
    equipo.pedir("member", "DELETE", propio, 404)
    equipo.pedir("viewer", "DELETE", f"{hilo}/{del_owner}", 403)
    equipo.pedir("owner", "DELETE", moderado, 204)

    quedan = equipo.pedir("owner", "GET", hilo)
    assert [item["id"] for item in quedan["items"]] == [del_owner]
    assert equipo.pedir("owner", "GET", f"/{quedan['pursuit_id']}")["comments_count"] == 1


@pytest.mark.parametrize("ya_repartido", [True, False])
def test_deleting_a_comment_removes_its_text_from_the_notices(
    equipo: Equipo, hilo: str, ya_repartido: bool
) -> None:
    """Quien fue mencionado conserva el aviso, no lo que decía un comentario borrado."""

    def avisos() -> list[tuple[Any, ...]]:
        with connect_read() as c:
            return c.execute(
                "SELECT user_id, body FROM user_notifications ORDER BY type"
            ).fetchall()

    borrado, vigente = (
        equipo.comentar("owner", hilo, f"@member {texto}")["id"] for texto in ("uno", "dos")
    )
    if ya_repartido:
        dispatch_pending()
        assert [tuple(fila)[1] for fila in avisos()] == ["@member uno", "@member dos"]

    equipo.pedir("owner", "DELETE", f"{hilo}/{borrado}", 204)
    dispatch_pending()

    assert vigente > borrado
    member = equipo.ids["member"]
    assert [tuple(f) for f in avisos()] == [(member, "LIC-COMMENTS"), (member, "@member dos")]


def test_a_comment_cannot_be_deleted_through_another_pursuit(equipo: Equipo, hilo: str) -> None:
    comentario = equipo.comentar("owner", hilo, "de A")
    equipo.pedir("owner", "DELETE", f"{equipo.abrir('LIC-COMMENTS-B')}/{comentario['id']}", 404)
    assert equipo.pedir("owner", "GET", hilo)["total"] == 1


def test_export_returns_only_the_requesters_comments_and_anonymize_unlinks_them(
    equipo: Equipo, hilo: str
) -> None:
    member = equipo.ids["member"]
    propio = equipo.comentar("member", hilo, "lo escribí yo")
    equipo.comentar("owner", hilo, "lo escribió el owner")

    exportado = export_collaboration_data(member)["pursuit_comments"]
    assert [fila["body"] for fila in exportado] == ["lo escribí yo"]

    anonymize_user_data("gdpr-member-key", user_id=member)

    # El texto sigue siendo trabajo del equipo; el vínculo personal desaparece.
    leido = equipo.pedir("owner", "GET", hilo)
    fila = PursuitCommentRepository().get(equipo.oid, leido["pursuit_id"], propio["id"])
    assert fila is not None
    assert (fila["author_user_id"], fila["body"]) == (None, "lo escribí yo")

    assert leido["total"] == 2
    huerfano = next(item for item in leido["items"] if item["id"] == propio["id"])
    assert (huerfano["author_user_id"], huerfano["author_name"]) == (None, None)
    # Sin autor, solo un moderador puede borrarlo; el owner lo es.
    assert huerfano["can_delete"] is True
