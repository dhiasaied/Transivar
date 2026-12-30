"""Clients, fournisseurs et transporteurs

Révision : 0003
Précédente : 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tiers",
        sa.Column("raison_sociale", sa.String(length=160), nullable=False),
        sa.Column("est_client", sa.Boolean(), nullable=False),
        sa.Column("est_fournisseur", sa.Boolean(), nullable=False),
        sa.Column("est_transporteur", sa.Boolean(), nullable=False),
        sa.Column("pays", sa.String(length=2), nullable=False),
        sa.Column("matricule_fiscal", sa.LargeBinary(), nullable=True),
        sa.Column("matricule_empreinte", sa.String(length=64), nullable=True),
        sa.Column("assujetti_tva", sa.Boolean(), nullable=False),
        sa.Column("code_douane", sa.String(length=60), nullable=True),
        sa.Column("rib", sa.LargeBinary(), nullable=True),
        sa.Column("adresse", sa.String(length=160), nullable=True),
        sa.Column("code_postal", sa.String(length=60), nullable=True),
        sa.Column("ville", sa.String(length=160), nullable=True),
        sa.Column("telephone", sa.String(length=60), nullable=True),
        sa.Column("email", sa.String(length=160), nullable=True),
        sa.Column("contact_nom", sa.String(length=160), nullable=True),
        sa.Column("contact_telephone", sa.String(length=60), nullable=True),
        sa.Column("contact_email", sa.String(length=160), nullable=True),
        sa.Column("notes", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recherche", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tiers")),
    )
    op.create_index("ix_tiers_raison_sociale", "tiers", ["raison_sociale"], unique=False)
    op.create_index(
        "uq_tiers_matricule",
        "tiers",
        ["matricule_empreinte"],
        unique=True,
        postgresql_where=sa.text("supprime_le IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_tiers_matricule", table_name="tiers", postgresql_where=sa.text("supprime_le IS NULL")
    )
    op.drop_index("ix_tiers_raison_sociale", table_name="tiers")
    op.drop_table("tiers")
