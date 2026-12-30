"""v182: los ``UNIQUE`` por ``user_key`` pasan a parciales ``WHERE user_id IS NULL``.

Quien registra el correo que otra cuenta dejó puede seguir lo mismo que ella
—antes chocaba con su fila (500/503)— y las filas sin ``user_id`` siguen siendo
únicas por clave.
"""

from __future__ import annotations

import pytest


def test_un_correo_reutilizado_puede_seguir_lo_mismo_que_su_antiguo_dueno(tmp_db) -> None:
    from db import watchlist_empresas as vigilancia
    from db.repositories.organizations import OrganizationRepository
    from db.repositories.watchlist import WatchlistRepository
    from db.users import create_user

    db_mod, _ = tmp_db

    def _usuario(correo: str) -> tuple[int, int]:
        uid = create_user(email=correo, password_hash="x")  # pragma: allowlist secret
        return uid, int(OrganizationRepository().ensure_personal_organization(uid)["id"])

    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) VALUES (%s, %s, %s)",
            ("EXP-REUSO", "Servicio SAP", "2026-11-01T00:00:00+00:00"),
        )
        empresa_id = int(
            c.execute(
                "INSERT INTO empresas (nombre_canonico, created_at, updated_at) "
                "VALUES (%s, %s, %s) RETURNING empresa_id",
                ("ACME SL", "2026-11-01T00:00:00+00:00", "2026-11-01T00:00:00+00:00"),
            ).fetchone()[0]
        )

    antigua, org_antigua = _usuario("reusado@example.test")
    WatchlistRepository().add_item(antigua, "EXP-REUSO", org_antigua)
    vigilancia.add_entry(
        vigilancia.WatchlistEmpresaEntry(
            user_id=antigua, empresa_id=empresa_id, organization_id=org_antigua
        )
    )
    with db_mod.connect() as c:
        c.execute("UPDATE users SET email = %s WHERE id = %s", ("otro@example.test", antigua))

    # La cuenta nueva hereda la clave del correo y sigue lo mismo.
    nueva, org_nueva = _usuario("reusado@example.test")
    favorito = WatchlistRepository().add_item(nueva, "EXP-REUSO", org_nueva)
    assert favorito["user_id"] == nueva
    assert (
        vigilancia.add_entry(
            vigilancia.WatchlistEmpresaEntry(
                user_id=nueva, empresa_id=empresa_id, organization_id=org_nueva
            )
        )
        is not None
    )
    with db_mod.connect_read() as c:
        seguidores = c.execute(
            "SELECT user_id FROM follows WHERE target_type = 'licitacion' "
            "AND target_id = 'EXP-REUSO' ORDER BY user_id"
        ).fetchall()
    assert [int(f[0]) for f in seguidores] == sorted([antigua, nueva])


def test_las_filas_sin_id_siguen_siendo_unicas_por_clave(tmp_db) -> None:
    import psycopg

    db_mod, _ = tmp_db
    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) VALUES (%s, %s, %s)",
            ("EXP-SIN-ID", "Servicio SAP", "2026-11-01T00:00:00+00:00"),
        )
        c.execute(
            "INSERT INTO watchlist_items (user_key, id_externo) VALUES ('clave-vieja', 'EXP-SIN-ID')"
        )
    with pytest.raises(psycopg.errors.UniqueViolation), db_mod.connect() as c:
        c.execute(
            "INSERT INTO watchlist_items (user_key, id_externo) VALUES ('clave-vieja', 'EXP-SIN-ID')"
        )
