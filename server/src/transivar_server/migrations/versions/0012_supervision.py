"""supervision

Révision : 0012
Précédente : 0011
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mesure_requetes",
        sa.Column("minute", sa.DateTime(timezone=True), nullable=False),
        sa.Column("instance", sa.String(length=80), nullable=False),
        sa.Column("nombre", sa.Integer(), nullable=False),
        sa.Column("erreurs", sa.Integer(), nullable=False),
        sa.Column("durees", sa.ARRAY(sa.Integer()), nullable=False),
        sa.PrimaryKeyConstraint("minute", "instance", name=op.f("pk_mesure_requetes")),
    )
    op.create_table(
        "sauvegarde",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("nature", sa.String(40), nullable=False),
        sa.Column("statut", sa.String(40), nullable=False),
        sa.Column("nom", sa.String(length=40), nullable=False),
        sa.Column("debut", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fin", sa.DateTime(timezone=True), nullable=True),
        sa.Column("taille", sa.BigInteger(), nullable=False),
        sa.Column("message", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sauvegarde")),
    )
    op.create_index(op.f("ix_sauvegarde_debut"), "sauvegarde", ["debut"], unique=False)
    op.create_table(
        "service_sauvegarde",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("vu_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column("protege_jusqua", sa.DateTime(timezone=True), nullable=True),
        sa.Column("place_libre", sa.BigInteger(), nullable=False),
        sa.Column("place_totale", sa.BigInteger(), nullable=False),
        sa.Column("probleme", sa.String(), nullable=True),
        sa.Column("copie_demandee_le", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("id = 1", name=op.f("ck_service_sauvegarde_unique")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_service_sauvegarde")),
    )
    op.execute("INSERT INTO service_sauvegarde (id, place_libre, place_totale) VALUES (1, 0, 0)")
    # Les mesures anciennes sont effacées ; elles ne décrivent que le serveur.
    op.execute("GRANT DELETE ON mesure_requetes TO transivar_app")


def downgrade() -> None:
    op.drop_table("service_sauvegarde")
    op.drop_index(op.f("ix_sauvegarde_debut"), table_name="sauvegarde")
    op.drop_table("sauvegarde")
    op.drop_table("mesure_requetes")
