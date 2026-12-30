"""risques

Révision : 0010
Précédente : 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "evaluation_risque",
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("score BETWEEN 0 AND 100", name=op.f("ck_evaluation_risque_score")),
        sa.ForeignKeyConstraint(
            ["dossier_id"], ["dossier.id"], name=op.f("fk_evaluation_risque_dossier_id_dossier")
        ),
        sa.PrimaryKeyConstraint("dossier_id", name=op.f("pk_evaluation_risque")),
    )
    op.create_index(
        "ix_evaluation_risque_score",
        "evaluation_risque",
        ["score"],
        unique=False,
        postgresql_where="score > 0",
    )
    op.create_table(
        "facteur_risque",
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("poids", sa.Integer(), nullable=False),
        sa.Column("cause", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.CheckConstraint("poids BETWEEN 1 AND 100", name=op.f("ck_facteur_risque_poids")),
        sa.CheckConstraint(
            "btrim(cause) <> '' AND btrim(action) <> ''", name=op.f("ck_facteur_risque_explique")
        ),
        sa.ForeignKeyConstraint(
            ["dossier_id"],
            ["evaluation_risque.dossier_id"],
            name=op.f("fk_facteur_risque_dossier_id_evaluation_risque"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("dossier_id", "code", name=op.f("pk_facteur_risque")),
    )
    # Un facteur disparu est effacé : tout se recalcule, rien n'est saisi ici.
    op.execute("GRANT DELETE ON facteur_risque TO transivar_app")
    # Les dossiers déjà ouverts seront évalués au prochain passage du calcul en arrière-plan.
    op.execute("DELETE FROM calcul_echeances")


def downgrade() -> None:
    op.drop_table("facteur_risque")
    op.drop_index(
        "ix_evaluation_risque_score",
        table_name="evaluation_risque",
        postgresql_where="score > 0",
    )
    op.drop_table("evaluation_risque")
