"""Una organización no se queda sin propietario, tampoco con dos operaciones a la vez.

Contra Postgres y con dos conexiones: la principal deja una operación a medias
(sin confirmar) y un hilo lanza la otra, que espera en la fila bloqueada. El
servicio ya mira los roles antes de escribir; aquí se comprueba lo que pasa
cuando cambian entre esa lectura y la escritura.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from typing import NamedTuple

import pytest

from db.connection import _PgConnAdapter
from db.database import connect
from db.repositories.organizations import OrganizationRepository
from db.users import deactivate_user
from services.organizations import OrganizationMemberNotFoundError, transferir_propiedad
from tests.usuarios import crear_usuario


class Equipo(NamedTuple):
    repo: OrganizationRepository
    org: int
    propietaria: int
    socio: int


@pytest.fixture()
def equipo(tmp_db) -> Equipo:
    repo = OrganizationRepository()
    propietaria = crear_usuario("propietaria@example.test")
    socio = crear_usuario("socio@example.test")
    org = int(repo.create_organization("Equipo con carrera", propietaria)["id"])
    repo.add_membership(org, socio, "admin")
    return Equipo(repo, org, propietaria, socio)


def _propietarios(e: Equipo) -> set[int]:
    with connect() as c:
        filas = c.execute(
            "SELECT user_id FROM organization_memberships "
            "WHERE organization_id = %s AND role = 'owner' AND status = 'active'",
            (e.org,),
        ).fetchall()
    return {int(f[0]) for f in filas}


def _esperar_bloqueo(pid: int, futuro: Future[bool]) -> None:
    """Hasta que otra conexión espere a ``pid`` (o termine sin haber esperado)."""
    limite = time.monotonic() + 10
    while time.monotonic() < limite and not futuro.done():
        with connect() as c:
            fila = c.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))",
                (pid,),
            ).fetchone()
        if fila[0]:
            return
        time.sleep(0.02)


def _a_medias(antes: Callable[[_PgConnAdapter], object], despues: Callable[[], bool]) -> bool:
    """``antes`` sin confirmar, ``despues`` en otra conexión, y entonces se confirma."""
    with ThreadPoolExecutor(1) as hilos:
        with connect() as c:
            pid = int(c.execute("SELECT pg_backend_pid()").fetchone()[0])
            antes(c)
            futuro = hilos.submit(despues)
            _esperar_bloqueo(pid, futuro)
        return futuro.result(timeout=20)


def test_no_se_traspasa_a_quien_esta_saliendo(equipo: Equipo) -> None:
    def sale(c: _PgConnAdapter) -> None:
        c.execute(
            "UPDATE organization_memberships SET status = 'revoked' "
            "WHERE organization_id = %s AND user_id = %s",
            (equipo.org, equipo.socio),
        )

    traspasada = _a_medias(
        sale,
        lambda: equipo.repo.traspasar_propiedad(
            equipo.org, de_user_id=equipo.propietaria, a_user_id=equipo.socio
        ),
    )

    assert traspasada is False
    assert _propietarios(equipo) == {equipo.propietaria}


def test_quien_acaba_de_recibir_la_propiedad_no_sale(equipo: Equipo) -> None:
    def recibe(c: _PgConnAdapter) -> None:
        for user_id, rol in ((equipo.socio, "owner"), (equipo.propietaria, "admin")):
            c.execute(
                "UPDATE organization_memberships SET role = %s "
                "WHERE organization_id = %s AND user_id = %s",
                (rol, equipo.org, user_id),
            )

    salio = _a_medias(recibe, lambda: equipo.repo.salir(equipo.org, equipo.socio))

    assert salio is False
    assert _propietarios(equipo) == {equipo.socio}


def test_dos_traspasos_cruzados_bloquean_en_el_mismo_orden(equipo: Equipo) -> None:
    """Con dos propietarias, A→B y B→A tomaban cada uno su fila y esperaban la otra."""
    equipo.repo.add_membership(equipo.org, equipo.socio, "owner")
    primera, segunda = sorted((equipo.propietaria, equipo.socio))
    fila = (
        "SELECT 1 FROM organization_memberships "
        "WHERE organization_id = %s AND user_id = %s FOR UPDATE NOWAIT"
    )

    with ThreadPoolExecutor(1) as hilos:
        with connect() as c:
            pid = int(c.execute("SELECT pg_backend_pid()").fetchone()[0])
            c.execute(fila, (equipo.org, primera))
            futuro = hilos.submit(
                equipo.repo.traspasar_propiedad,
                equipo.org,
                de_user_id=segunda,
                a_user_id=primera,
            )
            _esperar_bloqueo(pid, futuro)
            # El traspaso espera en la primera fila sin haber tomado la segunda.
            c.execute(fila, (equipo.org, segunda))
        assert futuro.result(timeout=20) is True

    assert _propietarios(equipo) == {primera}


def test_un_traspaso_que_falla_a_medias_no_deja_dos_propietarios(
    equipo: Equipo, monkeypatch: pytest.MonkeyPatch
) -> None:
    aperturas: list[_PgConnAdapter] = []

    class _FallaAlDegradar:
        def execute(self, sql: str, params: tuple[object, ...]) -> object:
            if "role = 'admin'" in sql:
                raise RuntimeError("conexión perdida")
            return aperturas[-1].execute(sql, params)

    @contextmanager
    def abrir() -> Iterator[_FallaAlDegradar]:
        with connect() as c:
            aperturas.append(c)
            yield _FallaAlDegradar()

    monkeypatch.setattr("db.repositories.organizations.connect", abrir)
    with pytest.raises(RuntimeError, match="conexión perdida"):
        equipo.repo.traspasar_propiedad(
            equipo.org, de_user_id=equipo.propietaria, a_user_id=equipo.socio
        )

    assert _propietarios(equipo) == {equipo.propietaria}
    # El `FOR UPDATE` solo protege las escrituras que van en su misma transacción.
    assert len(aperturas) == 1


def test_quien_ya_traspaso_no_traspasa_otra_vez(equipo: Equipo) -> None:
    tercera = crear_usuario("tercera@example.test")
    equipo.repo.add_membership(equipo.org, tercera, "admin")
    assert equipo.repo.traspasar_propiedad(
        equipo.org, de_user_id=equipo.propietaria, a_user_id=equipo.socio
    )

    assert not equipo.repo.traspasar_propiedad(
        equipo.org, de_user_id=equipo.propietaria, a_user_id=tercera
    )
    assert _propietarios(equipo) == {equipo.socio}


def test_la_propiedad_no_se_traspasa_a_una_cuenta_desactivada(equipo: Equipo) -> None:
    """Desactivar la cuenta deja la membresía activa: se mira también la cuenta."""
    deactivate_user(equipo.socio)

    with pytest.raises(OrganizationMemberNotFoundError):
        transferir_propiedad(
            organization_id=equipo.org,
            actor_user_id=equipo.propietaria,
            nuevo_owner_user_id=equipo.socio,
        )
    assert _propietarios(equipo) == {equipo.propietaria}


@pytest.mark.parametrize(("rol", "estado"), [("member", "active"), ("owner", "revoked")])
def test_el_alta_no_degrada_a_un_propietario(equipo: Equipo, rol: str, estado: str) -> None:
    assert equipo.repo.add_membership(equipo.org, equipo.propietaria, rol, status=estado) is None
    assert _propietarios(equipo) == {equipo.propietaria}


def test_un_antiguo_propietario_ya_retirado_se_puede_volver_a_anadir(equipo: Equipo) -> None:
    with connect() as c:
        c.execute(
            "UPDATE organization_memberships SET role = 'owner', status = 'revoked' "
            "WHERE organization_id = %s AND user_id = %s",
            (equipo.org, equipo.socio),
        )

    fila = equipo.repo.add_membership(equipo.org, equipo.socio, "member")

    assert fila is not None and (fila["role"], fila["status"]) == ("member", "active")
