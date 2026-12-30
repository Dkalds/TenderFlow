"""v225: el descarte pertenece a una persona en una organización o al equipo.

Desplegar junto con la API: cambia el árbitro de los upserts. Como en v203,
el downgrade aborta antes de perder decisiones que la clave vieja no representa.
"""

from alembic import op

revision = "v225_radar_equipo"
down_revision = "v224_control_oferta"
branch_labels = None
depends_on = None
ENTREGA_AUTOMATICA = False


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("SET LOCAL lock_timeout = '30s'")
    op.execute("DROP INDEX uq_radar_dismissals_user_key")
    op.execute("ALTER TABLE radar_dismissals DROP CONSTRAINT pk_radar_dismissals")
    op.execute(
        "ALTER TABLE radar_dismissals ALTER COLUMN user_id DROP NOT NULL, "
        "ADD COLUMN id BIGSERIAL PRIMARY KEY, "
        "ADD COLUMN autor_id INTEGER REFERENCES users(id) ON DELETE SET NULL, "
        "ADD COLUMN restaurado_por INTEGER REFERENCES users(id) ON DELETE SET NULL, "
        "ADD COLUMN restaurado_at TIMESTAMPTZ, ADD COLUMN motivo TEXT, "
        "ADD COLUMN revisar_si TEXT, ADD COLUMN foto JSONB, "
        "ADD COLUMN equipo_id INTEGER GENERATED ALWAYS AS "
        "(CASE WHEN user_id IS NULL THEN organization_id END) STORED "
        "REFERENCES organizations(id) ON DELETE CASCADE, "
        "ADD CHECK (user_id IS NOT NULL OR (organization_id IS NOT NULL "
        "AND NULLIF(btrim(motivo), '') IS NOT NULL AND hasta IS NULL AND accion IS NULL))"
    )
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT USAGE ON SEQUENCE radar_dismissals_id_seq TO tenderflow_app; END IF; END $$"
    )
    op.execute("UPDATE radar_dismissals SET autor_id = user_id")
    # El endpoint genérico admitía visibility sin justificar. No es una
    # decisión del equipo ni puede ocultar señales a terceros tras el cambio.
    op.execute(
        "UPDATE follows SET visibility = 'private' WHERE kind = 'descartar' "
        "AND target_type = 'licitacion' AND visibility <> 'private'"
    )
    # Nunca se comparte ni se adjudica al primer equipo un descarte sin ámbito.
    for tabla, filtro in (
        ("radar_dismissals", ""),
        ("follows", "AND d.kind = 'descartar' AND d.target_type = 'licitacion'"),
    ):
        op.execute(
            f"UPDATE {tabla} d SET organization_id = o.id FROM organizations o "
            "WHERE d.organization_id IS NULL AND o.is_personal "
            f"AND o.personal_owner_user_id = d.user_id {filtro}"
        )
    op.execute(
        "CREATE UNIQUE INDEX uq_radar_activo ON radar_dismissals "
        "(user_id, organization_id, id_externo) NULLS NOT DISTINCT WHERE restaurado_at IS NULL"
    )
    op.execute("CREATE INDEX idx_radar_org ON radar_dismissals (organization_id, created_at DESC)")
    # Favoritos, empresas y demás seguimientos conservan su identidad anterior.
    op.execute("DROP INDEX uq_follows_user_id")
    op.execute(
        "CREATE UNIQUE INDEX uq_follows_user_id ON follows "
        "(user_id, target_type, target_id, kind) WHERE user_id IS NOT NULL "
        "AND NOT (target_type = 'licitacion' AND kind = 'descartar')"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_follows_descarte ON follows "
        "(user_id, organization_id, target_id) NULLS NOT DISTINCT "
        "WHERE target_type = 'licitacion' AND kind = 'descartar' "
        "AND (user_id IS NOT NULL OR visibility = 'organization')"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("SET LOCAL lock_timeout = '30s'")
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM radar_dismissals WHERE user_id IS NULL "
        "OR restaurado_at IS NOT NULL OR motivo IS NOT NULL OR revisar_si IS NOT NULL) THEN "
        "RAISE EXCEPTION 'Hay decisiones de Radar incompatibles con v224'; END IF; END $$"
    )
    op.execute("DROP INDEX uq_follows_descarte")
    op.execute("DROP INDEX uq_follows_user_id")
    op.execute(
        "CREATE UNIQUE INDEX uq_follows_user_id ON follows "
        "(user_id, target_type, target_id, kind) WHERE user_id IS NOT NULL"
    )
    op.execute("DROP INDEX uq_radar_activo")
    op.execute("DROP INDEX idx_radar_org")
    op.execute(
        "ALTER TABLE radar_dismissals DROP COLUMN equipo_id, DROP COLUMN id, "
        "DROP COLUMN autor_id, DROP COLUMN restaurado_por, DROP COLUMN restaurado_at, "
        "DROP COLUMN motivo, DROP COLUMN revisar_si, DROP COLUMN foto"
    )
    op.execute(
        "ALTER TABLE radar_dismissals ADD CONSTRAINT pk_radar_dismissals "
        "PRIMARY KEY (user_id, id_externo)"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_radar_dismissals_user_key ON radar_dismissals (user_key, id_externo)"
    )
