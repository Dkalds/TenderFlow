"""Qué queda al borrar una organización, contra Postgres.

``ON DELETE CASCADE`` se lleva casi todo. Las tablas con ``organization_id`` y sin
esa clave ajena las vacía ``OrganizationRepository.borrar`` una a una: la lista
tiene que estar completa, o el borrado deja dato del cliente sin dueño.
"""

from __future__ import annotations

from db.database import connect
from db.repositories.organizations import _TABLAS_SIN_CASCADA, OrganizationRepository
from db.repositories.watchlist import WatchlistRepository
from tests.recorridos import insertar
from tests.usuarios import crear_usuario

_AYER = "2026-09-01"


def _tablas_que_la_cascada_no_alcanza() -> set[str]:
    with connect() as c:
        filas = c.execute(
            "SELECT t.relname FROM pg_attribute a JOIN pg_class t ON t.oid = a.attrelid "
            "WHERE a.attname = 'organization_id' AND NOT a.attisdropped AND t.relkind IN ('r', 'p') "
            "AND t.relnamespace = current_schema()::regnamespace "
            "AND NOT EXISTS (SELECT 1 FROM pg_constraint f WHERE f.conrelid = t.oid "
            "  AND f.contype = 'f' AND f.confdeltype = 'c' AND a.attnum = ANY (f.conkey))"
        ).fetchall()
    return {str(fila[0]) for fila in filas}


def test_toda_tabla_sin_cascada_esta_en_la_lista_del_borrado(tmp_db):
    assert set(_TABLAS_SIN_CASCADA) == _tablas_que_la_cascada_no_alcanza(), (
        "Una tabla con organization_id lleva FK ON DELETE CASCADE a organizations o entra en "
        "_TABLAS_SIN_CASCADA (db/repositories/organizations.py)."
    )


def _sembrar(organization_id: int, user_id: int) -> int:
    """Una fila en cada tabla de la lista. Devuelve el resumen por correo que espera."""
    suyo = {"organization_id": organization_id, "created_at": _AYER}
    cuenta = insertar("cuentas_objetivo", nota="Bajamos al 18 %", **suyo)
    organo = {"organo_nombre": "Ayuntamiento", "organo_norm": "ayuntamiento"}
    insertar("cuenta_organos", cuenta_id=cuenta, **organo, **suyo)
    etiqueta = insertar("etiquetas", nombre="Q4", nombre_norm="q4", color="#2563eb", **suyo)
    aplicada = {"objeto_tipo": "cuenta", "objeto_id": str(cuenta)}
    insertar("etiquetas_aplicadas", etiqueta_id=etiqueta, **aplicada, **suyo)
    insertar(
        "contratos_cartera", pursuit_id=organization_id, licitacion_id="X", updated_at=_AYER, **suyo
    )
    insertar("plantillas_organizacion", tipo="tareas", nombre="P", contenido_json="{}", **suyo)
    insertar("webhooks", name="w", url="https://h.example.com", secret="s", event_types="*", **suyo)
    evento = insertar(
        "domain_events",
        event_type="pursuit.commented",
        aggregate_id="1",
        aggregate_type="pursuit",
        **suyo,
    )
    de_persona = {"organization_id": organization_id, "user_id": user_id}
    insertar("plantillas_aplicadas", aplicada_en=_AYER, **de_persona)
    insertar("radar_dismissals", id_externo="X", **de_persona)
    insertar(
        "notification_preferences",
        tipo="pursuit.commented",
        canal="email",
        frecuencia="daily",
        **de_persona,
    )
    return insertar(
        "pending_digests",
        user_key="u",
        user_id=user_id,
        recipient_email="borrado@example.test",
        entry_id=-(evento * 100 + 1),
        licitacion_id="X",
        matched_at=_AYER,
        frequency="daily",
        sent=0,
    )


def test_borrar_la_organizacion_no_deja_nada_suyo_ni_toca_lo_de_otra(tmp_db):
    repo = OrganizationRepository()
    duena = crear_usuario("borrado@example.test")
    borrada, otra = (int(repo.create_organization(n, duena)["id"]) for n in ("Una", "Otra"))
    resumenes = [_sembrar(organization_id, duena) for organization_id in (borrada, otra)]

    assert repo.borrar(borrada) is True

    with connect() as c:
        quedan = {
            tabla: [
                fila[0]
                for fila in c.execute(
                    f"SELECT organization_id FROM {tabla} WHERE organization_id = ANY(%s)",  # noqa: S608 -- nombres de la constante
                    ([borrada, otra],),
                ).fetchall()
            ]
            for tabla in _TABLAS_SIN_CASCADA
        }
    assert quedan == {tabla: [otra] for tabla in _TABLAS_SIN_CASCADA}
    # El resumen por correo saca su texto del evento: sin él saldría en blanco.
    assert [r["id"] for r in WatchlistRepository().load_pending_digests("daily")] == resumenes[1:]
