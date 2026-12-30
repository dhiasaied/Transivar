"""Socle : droits du compte applicatif et agences

Révision : 0001
Précédente : aucune
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Pas de DELETE : l'application marque les suppressions, elle n'efface rien.
    op.execute("GRANT USAGE ON SCHEMA public TO transivar_app")
    op.execute("GRANT SELECT ON alembic_version TO transivar_app")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        "GRANT SELECT, INSERT, UPDATE ON TABLES TO transivar_app"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE ON SEQUENCES TO transivar_app"
    )

    op.create_table(
        "agence",
        sa.Column("code", sa.String(10), nullable=False),
        sa.Column("nom", sa.String(120), nullable=False),
        sa.Column("ville", sa.String(80), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agence")),
        sa.CheckConstraint("code ~ '^[A-Z0-9]{2,10}$'", name=op.f("ck_agence_code_format")),
    )
    op.create_index(
        "uq_agence_code_active",
        "agence",
        ["code"],
        unique=True,
        postgresql_where=sa.text("supprime_le IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("agence")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE USAGE ON SEQUENCES FROM transivar_app"
    )
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        "REVOKE SELECT, INSERT, UPDATE ON TABLES FROM transivar_app"
    )
    op.execute("REVOKE SELECT ON alembic_version FROM transivar_app")
    op.execute("REVOKE USAGE ON SCHEMA public FROM transivar_app")
