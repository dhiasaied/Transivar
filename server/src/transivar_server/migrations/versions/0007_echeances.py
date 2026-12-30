"""echeances

Révision : 0007
Précédente : 0006
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tarif_transporteur",
        sa.Column("transporteur_id", sa.Uuid(), nullable=False),
        sa.Column("nature", sa.String(40), nullable=False),
        sa.Column("type_conteneur", sa.String(40), nullable=True),
        sa.Column("debut", sa.Date(), nullable=False),
        sa.Column("franchise", sa.Integer(), nullable=False),
        sa.Column("premier_jour_compte", sa.Boolean(), nullable=False),
        sa.Column("devise", sa.String(length=3), nullable=False),
        sa.Column("tranches", JSONB(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["transporteur_id"],
            ["tiers.id"],
            name=op.f("fk_tarif_transporteur_transporteur_id_tiers"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tarif_transporteur")),
    )
    op.create_index(
        "uq_tarif_transporteur",
        "tarif_transporteur",
        ["transporteur_id", "nature", "type_conteneur", "debut"],
        unique=True,
        postgresql_where="supprime_le IS NULL",
        postgresql_nulls_not_distinct=True,
    )
    op.create_table(
        "calcul_echeances",
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("calcule_le", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["dossier_id"], ["dossier.id"], name=op.f("fk_calcul_echeances_dossier_id_dossier")
        ),
        sa.PrimaryKeyConstraint("dossier_id", name=op.f("pk_calcul_echeances")),
    )
    op.create_table(
        "echeance",
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("origine", sa.String(40), nullable=False),
        sa.Column("code", sa.String(length=30), nullable=True),
        sa.Column("cle", sa.String(length=36), nullable=False),
        sa.Column("libelle", sa.String(length=200), nullable=False),
        sa.Column("date_limite", sa.Date(), nullable=False),
        sa.Column("rappel", sa.Integer(), nullable=False),
        sa.Column("faite_le", sa.Date(), nullable=True),
        sa.Column("source", sa.String(length=160), nullable=True),
        sa.Column("a_verifier", sa.Boolean(), nullable=False),
        sa.Column("responsable_id", sa.Uuid(), nullable=True),
        sa.Column("remarque", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["dossier_id"], ["dossier.id"], name=op.f("fk_echeance_dossier_id_dossier")
        ),
        sa.ForeignKeyConstraint(
            ["responsable_id"],
            ["utilisateur.id"],
            name=op.f("fk_echeance_responsable_id_utilisateur"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_echeance")),
        sa.UniqueConstraint(
            "dossier_id", "code", "cle", name=op.f("uq_echeance_dossier_id_code_cle")
        ),
    )
    op.create_index(op.f("ix_echeance_dossier_id"), "echeance", ["dossier_id"], unique=False)
    op.create_index(
        "ix_echeance_ouverte",
        "echeance",
        ["date_limite"],
        unique=False,
        postgresql_where="faite_le IS NULL",
    )
    op.create_index(
        op.f("ix_echeance_responsable_id"), "echeance", ["responsable_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_echeance_responsable_id"), table_name="echeance")
    op.drop_index("ix_echeance_ouverte", table_name="echeance", postgresql_where="faite_le IS NULL")
    op.drop_index(op.f("ix_echeance_dossier_id"), table_name="echeance")
    op.drop_table("echeance")
    op.drop_table("calcul_echeances")
    op.drop_index(
        "uq_tarif_transporteur",
        table_name="tarif_transporteur",
        postgresql_where="supprime_le IS NULL",
        postgresql_nulls_not_distinct=True,
    )
    op.drop_table("tarif_transporteur")
