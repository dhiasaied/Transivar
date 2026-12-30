"""synchronisation

Révision : 0008
Précédente : 0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.schema.CreateSequence(sa.Sequence("changement_numero")))
    op.create_table(
        "changement",
        sa.Column("objet", sa.String(length=20), nullable=False),
        sa.Column("objet_id", sa.Uuid(), nullable=False),
        sa.Column("agence_id", sa.Uuid(), nullable=True),
        sa.Column("numero", sa.BigInteger(), nullable=False),
        sa.Column("date", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("objet", "objet_id", name=op.f("pk_changement")),
        sa.UniqueConstraint("numero", name=op.f("uq_changement_numero")),
    )
    op.create_table(
        "operation_sync",
        sa.Column("cle", sa.Uuid(), nullable=False),
        sa.Column("utilisateur_id", sa.Uuid(), nullable=False),
        sa.Column("recue_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resultat", JSONB(), nullable=True),
        sa.ForeignKeyConstraint(
            ["utilisateur_id"],
            ["utilisateur.id"],
            name=op.f("fk_operation_sync_utilisateur_id_utilisateur"),
        ),
        sa.PrimaryKeyConstraint("cle", name=op.f("pk_operation_sync")),
    )
    # Ce qui existe déjà doit aussi arriver sur les postes : les tiers d'abord.
    op.execute(
        """
        INSERT INTO changement (objet, objet_id, agence_id, numero, date)
        SELECT 'tiers', id, NULL, nextval('changement_numero'), modifie_le
        FROM tiers WHERE supprime_le IS NULL
        """
    )
    op.execute(
        """
        INSERT INTO changement (objet, objet_id, agence_id, numero, date)
        SELECT 'dossier', id, agence_id, nextval('changement_numero'), modifie_le
        FROM dossier WHERE supprime_le IS NULL
        """
    )


def downgrade() -> None:
    op.drop_table("operation_sync")
    op.drop_table("changement")
    op.execute(sa.schema.DropSequence(sa.Sequence("changement_numero")))
