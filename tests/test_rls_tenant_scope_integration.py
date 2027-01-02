"""RLS por tenant (``v128``) y ámbito de organización (ADR-034), contra Postgres.

El rol de la suite es superusuario y bypassa la RLS aunque la tabla tenga ``FORCE``: sin
más, el primer rol en ejercer las políticas sería ``tenderflow_app`` en producción. El
fixture ``rol_runtime`` crea uno sin ``BYPASSRLS`` con la misma política ``USING (true)``
que ``scripts/setup_pg_roles.sql`` da a ``tenderflow_app``: si la de ``v128`` fuera solo
permisiva, ``true OR predicado`` la anularía y estos tests lo dirían.

El predicado de ``v128`` deja pasar todo con el GUC vacío (así escribe el scraper), o sea
que una petición sin ámbito falla abierto y en silencio. Por eso las rutas se prueban
mirando el ámbito con el que consultan, y no solo las filas que devuelven.
"""

from __future__ import annotations

import importlib
import os
import re
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

import anyio
import psycopg
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from psycopg.pq import TransactionStatus

from shared.tenant_context import current_organization, tenant_scope
from tests.rol_sonda import pools_como_rol
from tests.usuarios import autenticado_como, crear_usuario_con_organizacion

#: Tablas con ``organization_id`` que **no** llevan políticas por tenant, con el motivo.
#: Una entrada nueva es una decisión: hay que poder explicar por qué esa tabla debe
#: leerse a través de organizaciones.
TABLAS_EXCLUIDAS: dict[str, str] = {
    "organization_memberships": (
        "resolver la membresía de una petición exige ver todas las "
        "organizaciones del usuario antes de tener ámbito"
    ),
    "organization_invitations": (
        "las invitaciones se aceptan y listan por correo, a través de organizaciones"
    ),
    "domain_events": "outbox (ADR-027): el dispatcher lo consume sin ámbito",
    "jobs": "cola de trabajo (ADR-028): el worker la consume sin ámbito",
    "pursuit_share_links": (
        "los enlaces compartidos de comité se resuelven por hash de token antes "
        "de conocer la organización; las lecturas posteriores abren tenant_scope"
    ),
}

#: Cada migración protege las tablas corporativas que crea, y se añade aquí: v128 no se
#: vuelve a ejecutar, así que ampliar su lista no protegería nada.
_REVISIONES_CON_TABLAS: tuple[str, ...] = (
    "v128_rls_tenant_policies",
    "v130_follows",
    "v132_informes_programados",
    "v145_cuenta_organos",
    "v179_memoria_organizacion",
    "v218_costes_y_biblioteca",
    "v223_alertas_equipo",
    "v224_control_oferta",
    "v226_capacidad",
    "v259_previstos_mensuales",
)


@pytest.fixture()
def rol_runtime(db: ModuleType) -> Iterator[None]:
    """Hace que ambos pools conecten como un rol no-superusuario con acceso total.

    El nombre es único por test: los roles son globales al clúster y la suite corre en
    paralelo.
    """
    rol = f"tf_rls_probe_{os.getpid()}_{secrets.token_hex(4)}"
    with db.connect() as c:
        schema = str(c.execute("SELECT current_schema()").fetchone()[0])
        c.execute(f'CREATE ROLE "{rol}" NOLOGIN NOBYPASSRLS')
        c.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO "{rol}"')
        c.execute(
            f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "{schema}" TO "{rol}"'
        )
        c.execute(f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA "{schema}" TO "{rol}"')
        tablas = c.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = %s", (schema,)
        ).fetchall()
        for (tabla,) in tablas:
            # Réplica de `tenderflow_app_full_access` (scripts/setup_pg_roles.sql §3).
            c.execute(
                f'CREATE POLICY tf_probe_full_access ON "{schema}"."{tabla}" '
                f'FOR ALL TO "{rol}" USING (true) WITH CHECK (true)'
            )
    with pools_como_rol(rol):
        yield
    with db.connect() as c:
        c.execute(f'DROP OWNED BY "{rol}"')
        c.execute(f'DROP ROLE "{rol}"')
    db.close_pool()


def _licitacion(c: Any, id_externo: str) -> None:
    c.execute(
        "INSERT INTO licitaciones (id_externo, titulo, fecha_limite, fecha_extraccion) "
        "VALUES (%s, 'Expediente', '2026-11-01T10:00:00+00:00', '2026-09-01T00:00:00+00:00')",
        (id_externo,),
    )


def _favorito(c: Any, clave: str, user_id: int, id_externo: str, org: int | None) -> None:
    c.execute(
        "INSERT INTO watchlist_items (user_key, user_id, id_externo, organization_id, visibility) "
        "VALUES (%s, %s, %s, %s, 'private')",
        (clave, user_id, id_externo, org),
    )


def _sembrar(db: Any) -> dict[str, int]:
    """Dos usuarios, sus organizaciones personales, un pursuit y un favorito en cada una."""
    from db.repositories.pursuits import PursuitRepository

    user_a, org_a = crear_usuario_con_organizacion("rls-a@example.test")
    user_b, org_b = crear_usuario_con_organizacion("rls-b@example.test")
    with db.connect() as c:
        _licitacion(c, "LIC-RLS-A")
        _licitacion(c, "LIC-RLS-B")
        _favorito(c, "rls-a", user_a, "LIC-RLS-A", org_a)
        _favorito(c, "rls-b", user_b, "LIC-RLS-B", org_b)
        # Fila legada sin organización: visible desde cualquier ámbito.
        _favorito(c, "rls-legacy", user_a, "LIC-RLS-B", None)
    for org, user, licitacion in ((org_a, user_a, "LIC-RLS-A"), (org_b, user_b, "LIC-RLS-B")):
        PursuitRepository().create(
            organization_id=org,
            licitacion_id=licitacion,
            responsible_user_id=None,
            actor_user_id=user,
        )
    return {"user_a": user_a, "user_b": user_b, "org_a": org_a, "org_b": org_b}


@pytest.fixture()
def s(rol_runtime: None, db: ModuleType) -> dict[str, int]:
    """La semilla, escrita ya con el rol sonda y sin ámbito, como lo haría el scraper."""
    return _sembrar(db)


@pytest.fixture()
def ambitos(s: dict[str, int], monkeypatch: pytest.MonkeyPatch) -> list[int | None]:
    """El ámbito que vio la conexión al abrir cada transacción, ya en el hilo del pool."""
    import db.connection as conn_mod

    vistos: list[int | None] = []

    def _espia() -> int | None:
        vistos.append(current_organization())
        return vistos[-1]

    monkeypatch.setattr(conn_mod, "current_organization", _espia)
    return vistos


def _sesion(user_id: int) -> dict[str, Any]:
    return {"user_id": user_id, "auth_method": "session", "user_key": "rls-a"}


def _organizaciones_visibles(db: Any, tabla: str) -> list[int | None]:
    with db.connect_read() as c:
        # `tabla` es un literal de este archivo, nunca entrada externa.
        cur = c.execute(f"SELECT organization_id FROM {tabla}")  # noqa: S608
        return [r[0] for r in cur.fetchall()]


@contextmanager
def _la_rls_lo_rechaza(db: Any) -> Iterator[Any]:
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"),
        db.connect() as c,
    ):
        yield c


def test_lectura_con_ambito_solo_ve_su_organizacion(s: dict[str, int], db: ModuleType) -> None:
    with tenant_scope(s["org_a"]):
        assert _organizaciones_visibles(db, "pursuits") == [s["org_a"]]
        assert _organizaciones_visibles(db, "pursuit_events") == [s["org_a"]]
        favoritos = _organizaciones_visibles(db, "watchlist_items")
        assert len(favoritos) == 2 and set(favoritos) == {s["org_a"], None}
        # La lectura acotada corre en una transacción explícita: es lo que hace que el
        # SET LOCAL tenga efecto en una conexión en autocommit.
        with db.connect_read() as c:
            c.execute("SELECT 1")
            assert c._conn.info.transaction_status == TransactionStatus.INTRANS


def test_escribir_para_otra_organizacion_dentro_del_ambito_falla(
    s: dict[str, int], db: ModuleType
) -> None:
    with tenant_scope(s["org_a"]):
        with _la_rls_lo_rechaza(db) as c:
            _favorito(c, "rls-intruso", s["user_a"], "LIC-RLS-B2", s["org_b"])
        # Control positivo: la propia organización sí puede escribir.
        with db.connect() as c:
            _favorito(c, "rls-a-bis", s["user_a"], "LIC-RLS-A2", s["org_a"])
        # Mover una fila a otra organización tampoco: WITH CHECK cubre UPDATE.
        with _la_rls_lo_rechaza(db) as c:
            c.execute(
                "UPDATE watchlist_items SET organization_id = %s WHERE organization_id = %s",
                (s["org_b"], s["org_a"]),
            )

    with db.connect_read() as c:
        filas = c.execute("SELECT user_key, organization_id FROM watchlist_items").fetchall()
    assert {tuple(f) for f in filas} == {
        ("rls-a", s["org_a"]),
        ("rls-a-bis", s["org_a"]),
        ("rls-b", s["org_b"]),
        ("rls-legacy", None),
    }


def test_sin_ambito_se_ve_todo_incluso_tras_una_transaccion_acotada(
    s: dict[str, int], db: ModuleType
) -> None:
    """El GUC vuelve a ``''`` (no a NULL) tras un ``SET LOCAL``: sigue siendo paso franco."""
    with tenant_scope(s["org_a"]), db.connect_read() as c:
        pid_acotado = c.execute("SELECT pg_backend_pid()").fetchone()[0]

    pids = set()
    for _ in range(3):
        with db.connect_read() as c:
            pids.add(c.execute("SELECT pg_backend_pid()").fetchone()[0])
            guc = c.execute("SELECT current_setting('app.organization_id', true)").fetchone()[0]
            assert guc in (None, "")
            vistas = {r[0] for r in c.execute("SELECT organization_id FROM pursuits").fetchall()}
            # Sin ámbito no se abre transacción: la lectura sigue costando un viaje.
            assert c._conn.info.transaction_status == TransactionStatus.IDLE
        assert vistas == {s["org_a"], s["org_b"]}
    # El pool de lectura reutilizó la conexión que ya pasó por el SET LOCAL.
    assert pid_acotado in pids

    with db.connect() as c:
        vistas = {r[0] for r in c.execute("SELECT organization_id FROM pursuits").fetchall()}
    assert vistas == {s["org_a"], s["org_b"]}


def test_run_db_acota_la_transaccion_que_abre_en_el_hilo(s: dict[str, int], db: ModuleType) -> None:
    from api.concurrency import run_db

    async def _main() -> Any:
        with tenant_scope(s["org_a"]):
            return await run_db(
                lambda: (current_organization(), set(_organizaciones_visibles(db, "pursuits")))
            )

    assert anyio.run(_main) == (s["org_a"], {s["org_a"]})


def test_ruta_acotada_fija_el_ambito_y_no_filtra_otra_organizacion(
    client: TestClient, s: dict[str, int], db: ModuleType, ambitos: list[int | None]
) -> None:
    """``GET /watchlist/items``, el caso canónico de ``require_organization()``.

    La organización activa es una **compartida**: la ruta ejecuta ``claim_legacy_scope``
    dentro de la petición, y ese backfill escribe en la personal. Si corriera con el
    ámbito de la activa, el ``WITH CHECK`` lo rechazaría y la petición daría 500.
    """
    from db.repositories.organizations import OrganizationRepository

    org_equipo = int(OrganizationRepository().create_organization("Equipo A", s["user_a"])["id"])
    with db.connect() as c:
        _licitacion(c, "LIC-RLS-S")
        _favorito(c, "rls-a", s["user_a"], "LIC-RLS-S", org_equipo)
    ambitos.clear()

    with autenticado_como(_sesion(s["user_a"])):
        propia = client.get("/api/v1/watchlist/items", params={"organization_id": org_equipo})
        ajena = client.get("/api/v1/watchlist/items", params={"organization_id": s["org_b"]})

    assert propia.status_code == 200, propia.text
    assert {item["id_externo"] for item in propia.json()["items"]} == {"LIC-RLS-S"}
    assert ajena.status_code == 403
    assert org_equipo in ambitos
    assert s["org_b"] not in ambitos
    # El backfill adjudicó la fila legada a la organización personal.
    with db.connect_read() as c:
        legada = c.execute(
            "SELECT organization_id FROM watchlist_items WHERE user_key = 'rls-legacy'"
        ).fetchone()
    assert legada[0] == s["org_a"]


@pytest.mark.parametrize("ruta", ["/api/v1/pursuits", "/api/v1/pursuits/direccion"])
def test_la_vertical_de_pursuits_tambien_acota_la_peticion(
    client: TestClient, s: dict[str, int], ambitos: list[int | None], ruta: str
) -> None:
    """Estas rutas no usan ``require_organization()``: acota el servicio, con ``alcance_resuelto``.

    El ``with`` tiene que seguir abierto donde están las consultas: ``exigir_direccion``
    resolvía dentro de uno y devolvía el id, y dirección corría sin ámbito.
    """
    with autenticado_como(_sesion(s["user_a"])):
        resp = client.get(ruta)

    assert resp.status_code == 200, resp.text
    if ruta == "/api/v1/pursuits":
        assert {item["licitacion_id"] for item in resp.json()["items"]} == {"LIC-RLS-A"}
    assert s["org_a"] in ambitos, f"La petición corrió sin ámbito: {ambitos}"
    assert s["org_b"] not in ambitos


# Las políticas de `pursuit_attachment_chunks` (v179, ADR-040) y `organization_documents`
# van **sin** el paso franco de v128: sin ámbito no se ve ni se escribe nada. Por eso
# hasta la semilla entra con `tenant_scope`, que es lo que hace el worker al indexar.


def test_la_biblioteca_se_cuenta_y_se_purga_con_la_rls_puesta(
    s: dict[str, int], db: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin fijar el ámbito, el aviso de borrado diría «0 documentos» y los currículos se
    quedarían en el bucket después de borrar la organización."""
    from db.repositories.organization_documents import OrganizationDocumentsRepository
    from services import biblioteca
    from services.organizations import resumen_de_borrado
    from services.pursuit_attachments import purgar_organizacion
    from shared.object_store import get_object_store, reset_object_store_cache

    monkeypatch.setenv("DOCUMENT_BLOB_DIR", str(tmp_path / "almacen"))
    reset_object_store_cache()
    almacen = get_object_store()
    repo = OrganizationDocumentsRepository()
    claves = {}
    for org, user in ((s["org_a"], s["user_a"]), (s["org_b"], s["user_b"])):
        claves[org] = f"adjuntos/{org}/biblioteca/prueba"
        almacen.put(claves[org], b"curriculo", content_type="text/plain")
        with tenant_scope(org):
            repo.create(
                organization_id=org,
                tipo="curriculum",
                titulo="Currículum de la jefa de proyecto",
                vigente_hasta=None,
                blob_key=claves[org],
                filename="cv.txt",
                content_type="text/plain",
                size_bytes=9,
                sha256="a" * 64,
                uploaded_by_user_id=user,
            )

    # Sin ámbito no se ve nada; con el de A, solo lo de A aunque se pida lo de B.
    assert _organizaciones_visibles(db, "organization_documents") == []
    with tenant_scope(s["org_a"]):
        assert _organizaciones_visibles(db, "organization_documents") == [s["org_a"]]
        assert repo.list_for_organization(s["org_b"], tipo=None) == []

    resumen = resumen_de_borrado(organization_id=s["org_a"], actor_user_id=s["user_a"])
    assert resumen["documentos"] == 1
    assert purgar_organizacion(s["org_a"]) == 1
    assert almacen.get(claves[s["org_a"]]) is None
    assert almacen.get(claves[s["org_b"]]) == b"curriculo"

    # B es la personal de su dueño: al borrar la cuenta se purga también, con la copia
    # adjunta a una oportunidad y su texto indexado.
    copia = _adjunto_indexado(db, s["org_b"], s["user_b"], "currículo")
    with db.connect() as c:
        c.execute("UPDATE pursuit_attachments SET sha256 = %s WHERE id = %s", ("a" * 64, copia))
    assert len(biblioteca.exportar_personal(s["user_b"])) == 1
    assert biblioteca.purgar_personal(s["user_b"]) == 0
    assert almacen.get(claves[s["org_b"]]) is None
    with tenant_scope(s["org_b"]):
        assert repo.list_for_organization(s["org_b"], tipo=None) == []
        assert _organizaciones_visibles(db, "pursuit_attachments") == []
        assert _organizaciones_visibles(db, "pursuit_attachment_chunks") == []
    reset_object_store_cache()


def _adjunto_indexado(db: Any, organization_id: int, user_id: int, texto: str) -> int:
    """Un adjunto indexable con un fragmento, escrito como lo escribe el indexado."""
    from db.repositories.pursuit_attachments import PursuitAttachmentsRepository

    repo = PursuitAttachmentsRepository()
    huella = f"{organization_id:064d}"
    with tenant_scope(organization_id):
        with db.connect_read() as c:
            (pursuit_id,) = c.execute(
                "SELECT id FROM pursuits WHERE organization_id = %s", (organization_id,)
            ).fetchone()
        fila = repo.create(
            pursuit_id=pursuit_id,
            organization_id=organization_id,
            blob_key=f"adjuntos/{organization_id}/{pursuit_id}/{huella}",
            filename="propuesta.txt",
            content_type="text/plain",
            size_bytes=len(texto),
            sha256=huella,
            uploaded_by_user_id=user_id,
        )
        assert fila is not None
        attachment_id = int(fila["id"])
        repo.set_indexable(attachment_id, organization_id=organization_id, indexable=True)
        guardados = repo.reemplazar_fragmentos(
            attachment_id, organization_id=organization_id, fragmentos=[texto], paginas=[1]
        )
        assert guardados == 1
    return attachment_id


def test_el_texto_indexado_no_se_ve_sin_ambito_ni_desde_otra_organizacion(
    s: dict[str, int], db: ModuleType
) -> None:
    from db.repositories.pursuit_attachments import PursuitAttachmentsRepository

    de_a = _adjunto_indexado(db, s["org_a"], s["user_a"], "Migramos el ERP a SAP en un año.")
    _adjunto_indexado(db, s["org_b"], s["user_b"], "Migramos el ERP a Oracle en dos años.")
    repo = PursuitAttachmentsRepository()

    assert _organizaciones_visibles(db, "pursuit_attachment_chunks") == []
    assert repo.buscar_por_palabras_lote(s["org_a"], [["migramos", "erp"]]) == [[]]

    with tenant_scope(s["org_a"]):
        assert _organizaciones_visibles(db, "pursuit_attachment_chunks") == [s["org_a"]]
        ((propio,),) = repo.buscar_por_palabras_lote(s["org_a"], [["migramos", "erp"]])
        assert propio["attachment_id"] == de_a
        assert propio["licitacion_id"] == "LIC-RLS-A"
        assert "SAP" in propio["extracto"]

    with tenant_scope(s["org_b"]):
        assert _organizaciones_visibles(db, "pursuit_attachment_chunks") == [s["org_b"]]
        # Lo que la RLS respalda: una consulta que filtre por la organización equivocada.
        assert repo.buscar_por_palabras_lote(s["org_a"], [["migramos", "erp"]]) == [[]]
        assert repo.textos_de_fragmentos(de_a, organization_id=s["org_a"]) == []


def test_un_fragmento_no_se_escribe_sin_ambito_ni_para_otra_organizacion(
    s: dict[str, int], db: ModuleType
) -> None:
    de_a = _adjunto_indexado(db, s["org_a"], s["user_a"], "Texto de A.")
    de_b = _adjunto_indexado(db, s["org_b"], s["user_b"], "Texto de B.")
    insertar = (
        "INSERT INTO pursuit_attachment_chunks "
        "(attachment_id, organization_id, chunk_index, texto) VALUES (%s, %s, 99, 'colado')"
    )

    # Sin ámbito, ni siquiera lo propio.
    with _la_rls_lo_rechaza(db) as c:
        c.execute(insertar, (de_a, s["org_a"]))

    with tenant_scope(s["org_a"]):
        # Con la organización de otro: lo para la política.
        with _la_rls_lo_rechaza(db) as c:
            c.execute(insertar, (de_b, s["org_b"]))
        # Con la propia pero colgado del adjunto de otro: lo para la FK compuesta.
        with pytest.raises(psycopg.errors.ForeignKeyViolation), db.connect() as c:
            c.execute(insertar, (de_b, s["org_a"]))
        # Control positivo.
        with db.connect() as c:
            c.execute(insertar, (de_a, s["org_a"]))
        assert len(_organizaciones_visibles(db, "pursuit_attachment_chunks")) == 2


def test_retirar_el_permiso_borra_el_texto_y_la_busqueda_por_significado_no_cruza(
    db: ModuleType,
) -> None:
    """Sin rol sonda: aquí se prueba el SQL del repositorio, no la política."""
    from db.repositories.pursuit_attachments import PursuitAttachmentsRepository

    s = _sembrar(db)
    de_a = _adjunto_indexado(db, s["org_a"], s["user_a"], "Texto de A.")
    de_b = _adjunto_indexado(db, s["org_b"], s["user_b"], "Texto de B.")
    repo = PursuitAttachmentsRepository()
    vector = [1.0] + [0.0] * 383

    # Los dos se indexaron sin vectores: los dos esperan al relleno.
    assert repo.pendientes_de_embedding("v1", limit=10) == [
        {"id": de_a, "organization_id": s["org_a"]},
        {"id": de_b, "organization_id": s["org_b"]},
    ]
    for attachment_id, org in ((de_a, s["org_a"]), (de_b, s["org_b"])):
        assert repo.guardar_embeddings(
            attachment_id,
            organization_id=org,
            indices=[0],
            embeddings=[vector],
            embedding_model="modelo-de-prueba",
            embedding_version="v1",
        )
    assert repo.pendientes_de_embedding("v1", limit=10) == []

    # Los dos fragmentos tienen el mismo vector; cada organización ve el suyo.
    ((cerca,),) = repo.buscar_por_significado_lote(s["org_a"], [vector], embedding_version="v1")
    assert cerca["attachment_id"] == de_a
    assert float(cerca["score"]) == pytest.approx(1.0)
    assert repo.buscar_por_significado_lote(s["org_a"], [vector], embedding_version="v2") == [[]]

    # El permiso de otra organización no se toca desde la propia...
    assert repo.set_indexable(de_b, organization_id=s["org_a"], indexable=False) is None
    colado = repo.reemplazar_fragmentos(
        de_b, organization_id=s["org_a"], fragmentos=["colado"], paginas=[1]
    )
    assert colado is None
    assert _organizaciones_visibles(db, "pursuit_attachment_chunks").count(s["org_b"]) == 1

    # ...y retirar el propio borra su texto en la misma operación.
    retirado = repo.set_indexable(de_a, organization_id=s["org_a"], indexable=False)
    assert retirado is not None
    assert retirado["index_status"] is None
    assert _organizaciones_visibles(db, "pursuit_attachment_chunks") == [s["org_b"]]
    assert repo.buscar_por_significado_lote(s["org_a"], [vector], embedding_version="v1") == [[]]
    # Sin permiso, un indexado que llegara tarde no escribe nada.
    tarde = repo.reemplazar_fragmentos(
        de_a, organization_id=s["org_a"], fragmentos=["tarde"], paginas=[1]
    )
    assert tarde is None

    # Retirar el adjunto hace lo mismo.
    assert repo.delete(de_b, organization_id=s["org_b"]) is not None
    assert _organizaciones_visibles(db, "pursuit_attachment_chunks") == []


def test_toda_tabla_con_organization_id_tiene_decision_rls(db: ModuleType) -> None:
    """Ninguna tabla con ``organization_id`` queda sin decidir: políticas o exclusión."""
    corporativas: set[str] = set()
    for revision in _REVISIONES_CON_TABLAS:
        modulo = importlib.import_module(f"db.alembic.versions.{revision}")
        corporativas |= set(modulo.TABLAS_CORPORATIVAS)
    excluidas = set(TABLAS_EXCLUIDAS)
    assert not corporativas & excluidas

    with db.connect_read() as c:
        con_columna = {
            str(r[0])
            for r in c.execute(
                "SELECT table_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND column_name = 'organization_id'"
            ).fetchall()
        }
        forzadas = {
            str(r[0])
            for r in c.execute(
                "SELECT c.relname FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = current_schema() AND c.relkind = 'r' AND c.relforcerowsecurity"
            ).fetchall()
        }
        politicas = {
            (str(r[0]), str(r[1]), str(r[2]))
            for r in c.execute(
                "SELECT tablename, policyname, permissive FROM pg_policies "
                "WHERE schemaname = current_schema() "
                "AND (policyname LIKE 'tenant_scope_%' OR policyname LIKE 'tenant_guard_%')"
            ).fetchall()
        }

    sin_decision = con_columna - corporativas - excluidas
    assert not sin_decision, (
        f"Tablas con organization_id sin decisión RLS: {sorted(sin_decision)}. "
        "O su migración añade FORCE ROW LEVEL SECURITY y las políticas "
        "tenant_scope_/tenant_guard_ (patrón de v128), o se declara en "
        "TABLAS_EXCLUIDAS con el motivo."
    )
    assert corporativas <= con_columna, sorted(corporativas - con_columna)
    assert excluidas <= con_columna, sorted(excluidas - con_columna)
    assert corporativas <= forzadas, f"Sin FORCE: {sorted(corporativas - forzadas)}"
    assert not excluidas & forzadas, f"Excluidas pero con FORCE: {sorted(excluidas & forzadas)}"

    esperadas = {
        (tabla, f"{politica}_{tabla}", tipo)
        for tabla in corporativas
        for politica, tipo in (("tenant_scope", "PERMISSIVE"), ("tenant_guard", "RESTRICTIVE"))
    }
    assert esperadas <= politicas, sorted(esperadas - politicas)
    assert not {p for p in politicas if p[0] in excluidas}


#: Contestan 200 a quien no es miembro porque solo usan la organización con estos
#: parámetros, y con ellos sí la comprueban. Vacío: solo toca datos de quien pregunta.
_NO_LEEN_LA_ORGANIZACION: dict[str, list[dict[str, Any]]] = {
    "GET /api/v1/licitaciones": [{"etiqueta": 1}],
    "GET /api/v1/licitaciones/cursor": [{"etiqueta": 1}],
    "GET /api/v1/licitaciones/ids": [{"etiqueta": 1}],
    "GET /api/v1/exports/download": [
        {"recurso": "pursuits"},
        {"format": "pdf", "limit": 50_000},
    ],
    "GET /api/v1/me/notification-preferences": [],
    "PUT /api/v1/me/notification-preferences": [],
}

_FICHERO = {"content": b"%PDF-1.4", "headers": {"X-Filename": "a.pdf"}}

#: Lo que el esquema no dice y la ruta exige antes de mirar la organización.
_PETICION_VALIDA: dict[str, dict[str, Any]] = {
    "POST /api/v1/organizations/{organization_id}/transfer-ownership": {
        "json": {"nuevo_owner_user_id": 999}
    },
    "POST /api/v1/organizations/{organization_id}/delete": {"json": {"confirmacion": "BORRAR"}},
    "POST /api/v1/organizations/{organization_id}/documentos": _FICHERO,
    "POST /api/v1/pursuits/{pursuit_id}/adjuntos": _FICHERO,
    "PUT /api/v1/pursuits/{pursuit_id}/kit/control": {"json": {"revision": 1, "huella": "a" * 64}},
    "POST /api/v1/pursuits/{pursuit_id}/preguntas": {"json": {"texto": "¿Hay visita?"}},
    "PATCH /api/v1/pursuits/{pursuit_id}/preguntas/{clave}": {"json": {"texto": "¿Hay visita?"}},
    "PUT /api/v1/pursuits/{pursuit_id}/costes": {"json": {"lineas": [], "expected_version": 1}},
    "POST /api/v1/cuentas": {"json": {"organo": "x"}},
    "PATCH /api/v1/cuentas/{cuenta_id}": {"json": {"nombre": "x"}},
    "GET /api/v1/organos/ficha": {"params": {"organo": "x"}},
}

#: No contestan 403, con el motivo. Una ruta nueva no entra aquí: se le da una petición válida.
_OTRA_RESPUESTA: dict[str, str] = {
    "POST /api/v1/organizations/{organization_id}/leave": "404: no es miembro",
    "GET /api/v1/watchlist/feed.xml": "401: pide una clave de API, no la sesión",
}


def _cuerpo(esquema: dict[str, Any], modelos: dict[str, Any], ajena: int, campo: str = "") -> Any:
    """Un valor que cumple el esquema, con ``ajena`` en cada ``organization_id``."""
    if campo == "organization_id":
        return ajena
    if "$ref" in esquema:
        return _cuerpo(modelos[esquema["$ref"].split("/")[-1]], modelos, ajena, campo)
    if "const" in esquema:
        return esquema["const"]
    if "enum" in esquema:
        return esquema["enum"][0]
    for combinado in ("anyOf", "oneOf", "allOf"):
        if combinado in esquema:
            return _cuerpo(esquema[combinado][0], modelos, ajena, campo)
    tipo, formato = esquema.get("type"), esquema.get("format")
    if tipo == "object":
        propiedades = esquema.get("properties", {})
        exigidas = set(esquema.get("required", [])) | ({"organization_id"} & set(propiedades))
        return {n: _cuerpo(propiedades[n], modelos, ajena, n) for n in exigidas}
    if tipo == "array":
        return [_cuerpo(esquema["items"], modelos, ajena)] * max(1, esquema.get("minItems", 0))
    if tipo in ("integer", "number"):
        return max(1, esquema.get("minimum", 1))
    if tipo == "boolean":
        return True
    if formato in ("date", "date-time"):
        return "2026-12-31" + ("T00:00:00Z" if formato == "date-time" else "")
    if campo == "filters_json":
        return "{}"
    if campo == "target_type":
        return "licitacion"
    if "email" in campo:
        return "x@example.com"
    if "url" in campo:
        return "https://example.com/h"
    return "x" * min(max(8, esquema.get("minLength", 1)), esquema.get("maxLength", 8))


def _rechaza_por_pertenencia(respuesta: Response) -> bool:
    """403 por no ser de la organización, y no por la firma, el CSRF u otro control previo."""
    return respuesta.status_code == 403 and any(
        motivo in respuesta.text for motivo in ("No perteneces a esta", "Solo el propietario")
    )


def test_ninguna_ruta_acepta_la_organizacion_de_otro(
    client: TestClient, db: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El id de otra organización en cada ruta que lo admite: query, path o cuerpo.

    El id de un objeto ajeno lo cubre ``test_aislamiento_objetos_integracion.py``.
    """
    # La firma va antes que la pertenencia, y aquí se prueba la segunda.
    for modulo in ("services.biblioteca", "services.pursuit_attachments"):
        monkeypatch.setattr(f"{modulo}.verificar_descarga", lambda *_, **__: True)
    intruso, _ = crear_usuario_con_organizacion("rls-intruso@example.test")
    _, ajena = crear_usuario_con_organizacion("rls-victima@example.test")
    esquema = client.app.openapi()
    modelos = esquema["components"]["schemas"]
    abiertas: set[str] = set()
    otras: dict[str, str] = {}
    probadas = 0
    with autenticado_como(_sesion(intruso) | {"authenticated_at": "2999-01-01T00:00:00+00:00"}):
        for ruta, operaciones in esquema["paths"].items():
            for metodo, operacion in operaciones.items():
                parametros = {p["name"]: p for p in operacion.get("parameters", [])}
                contenido = operacion.get("requestBody", {}).get("content", {})
                cuerpo = None
                if "application/json" in contenido:
                    cuerpo = _cuerpo(contenido["application/json"]["schema"], modelos, ajena)
                if "organization_id" not in parametros and "organization_id" not in str(cuerpo):
                    continue
                nombre_op = f"{metodo.upper()} {ruta}"
                valores = {
                    n: _cuerpo(p["schema"], modelos, ajena, n) for n, p in parametros.items()
                }
                query = {
                    n: valores[n]
                    for n, p in parametros.items()
                    if p["in"] == "query" and (p.get("required") or n == "organization_id")
                }
                peticion = {"json": cuerpo} | _PETICION_VALIDA.get(nombre_op, {})
                if "content" in peticion:
                    del peticion["json"]
                respuesta = client.request(
                    metodo,
                    re.sub(r"\{(\w+)\}", lambda m, v=valores: str(v[m[1]]), ruta),
                    **peticion | {"params": query | peticion.get("params", {})},
                )
                probadas += 1
                if respuesta.is_success:
                    abiertas.add(nombre_op)
                elif not _rechaza_por_pertenencia(respuesta):
                    otras[nombre_op] = f"{respuesta.status_code} {respuesta.text[:300]}"
        for nombre_op, variantes in _NO_LEEN_LA_ORGANIZACION.items():
            for variante in variantes:
                respuesta = client.get(
                    nombre_op.removeprefix("GET "), params=variante | {"organization_id": ajena}
                )
                assert _rechaza_por_pertenencia(respuesta), (nombre_op, variante, respuesta.text)

    assert probadas > 100, "el recorrido ya no encuentra las rutas"
    assert abiertas == set(_NO_LEEN_LA_ORGANIZACION)
    assert set(otras) == set(_OTRA_RESPUESTA), otras
