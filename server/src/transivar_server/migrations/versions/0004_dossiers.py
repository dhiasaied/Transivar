"""Dossiers, marchandises, expéditions et conteneurs

Révision : 0004
Précédente : 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "compteur",
        sa.Column("serie", sa.String(length=40), nullable=False),
        sa.Column("valeur", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("serie", name=op.f("pk_compteur")),
    )
    op.create_table(
        "dossier",
        sa.Column("numero", sa.String(length=40), nullable=False),
        sa.Column("agence_id", sa.Uuid(), nullable=False),
        sa.Column("sens", sa.String(40), nullable=False),
        sa.Column("mode", sa.String(40), nullable=False),
        sa.Column("statut", sa.String(40), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("correspondant_id", sa.Uuid(), nullable=True),
        sa.Column("incoterm", sa.String(40), nullable=True),
        sa.Column("devise", sa.String(length=3), nullable=False),
        sa.Column("reference_client", sa.String(length=60), nullable=True),
        sa.Column("observations", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recherche", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["agence_id"], ["agence.id"], name=op.f("fk_dossier_agence_id_agence")
        ),
        sa.ForeignKeyConstraint(
            ["client_id"], ["tiers.id"], name=op.f("fk_dossier_client_id_tiers")
        ),
        sa.ForeignKeyConstraint(
            ["correspondant_id"], ["tiers.id"], name=op.f("fk_dossier_correspondant_id_tiers")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dossier")),
        sa.UniqueConstraint("numero", name=op.f("uq_dossier_numero")),
    )
    op.create_index("ix_dossier_agence_date", "dossier", ["agence_id", "cree_le"], unique=False)
    op.create_index(op.f("ix_dossier_client_id"), "dossier", ["client_id"], unique=False)
    op.create_index(
        op.f("ix_dossier_correspondant_id"), "dossier", ["correspondant_id"], unique=False
    )
    op.create_index(op.f("ix_dossier_statut"), "dossier", ["statut"], unique=False)
    op.create_table(
        "dossier_evenement",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("auteur", sa.String(length=160), nullable=False),
        sa.Column("texte", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["dossier_id"], ["dossier.id"], name=op.f("fk_dossier_evenement_dossier_id_dossier")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dossier_evenement")),
    )
    op.create_index(
        op.f("ix_dossier_evenement_dossier_id"), "dossier_evenement", ["dossier_id"], unique=False
    )
    op.create_table(
        "expedition",
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(40), nullable=False),
        sa.Column("transporteur_id", sa.Uuid(), nullable=True),
        sa.Column("titre", sa.String(length=60), nullable=True),
        sa.Column("moyen", sa.String(length=160), nullable=True),
        sa.Column("voyage", sa.String(length=60), nullable=True),
        sa.Column("lieu_depart", sa.String(length=160), nullable=True),
        sa.Column("lieu_arrivee", sa.String(length=160), nullable=True),
        sa.Column("depart_prevu", sa.Date(), nullable=True),
        sa.Column("depart_reel", sa.Date(), nullable=True),
        sa.Column("arrivee_prevue", sa.Date(), nullable=True),
        sa.Column("arrivee_reelle", sa.Date(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["dossier_id"], ["dossier.id"], name=op.f("fk_expedition_dossier_id_dossier")
        ),
        sa.ForeignKeyConstraint(
            ["transporteur_id"], ["tiers.id"], name=op.f("fk_expedition_transporteur_id_tiers")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_expedition")),
    )
    op.create_index(op.f("ix_expedition_dossier_id"), "expedition", ["dossier_id"], unique=False)
    op.create_index(op.f("ix_expedition_titre"), "expedition", ["titre"], unique=False)
    op.create_index(
        op.f("ix_expedition_transporteur_id"), "expedition", ["transporteur_id"], unique=False
    )
    op.create_table(
        "marchandise",
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("designation", sa.String(length=160), nullable=False),
        sa.Column("code_ngp", sa.String(length=11), nullable=True),
        sa.Column("origine", sa.String(length=2), nullable=True),
        sa.Column("quantite", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("unite", sa.String(length=60), nullable=False),
        sa.Column("colis", sa.Integer(), nullable=True),
        sa.Column("poids_brut", sa.Numeric(precision=14, scale=3), nullable=True),
        sa.Column("poids_net", sa.Numeric(precision=14, scale=3), nullable=True),
        sa.Column("valeur", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("controle_technique", sa.Boolean(), nullable=False),
        sa.Column("autorisation_importation", sa.Boolean(), nullable=False),
        sa.Column("dangereuse", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["dossier_id"], ["dossier.id"], name=op.f("fk_marchandise_dossier_id_dossier")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_marchandise")),
    )
    op.create_index(op.f("ix_marchandise_dossier_id"), "marchandise", ["dossier_id"], unique=False)
    op.create_table(
        "conteneur",
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("numero", sa.String(length=11), nullable=False),
        sa.Column("type", sa.String(40), nullable=False),
        sa.Column("expedition_id", sa.Uuid(), nullable=True),
        sa.Column("plomb", sa.String(length=60), nullable=True),
        sa.Column("franchise_jours", sa.Integer(), nullable=True),
        sa.Column("dechargement", sa.Date(), nullable=True),
        sa.Column("sortie", sa.Date(), nullable=True),
        sa.Column("restitution", sa.Date(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["dossier_id"], ["dossier.id"], name=op.f("fk_conteneur_dossier_id_dossier")
        ),
        sa.ForeignKeyConstraint(
            ["expedition_id"], ["expedition.id"], name=op.f("fk_conteneur_expedition_id_expedition")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conteneur")),
    )
    op.create_index(
        op.f("ix_conteneur_expedition_id"), "conteneur", ["expedition_id"], unique=False
    )
    op.create_index("ix_conteneur_numero", "conteneur", ["numero"], unique=False)
    op.create_index(
        "uq_conteneur_dossier_numero",
        "conteneur",
        ["dossier_id", "numero"],
        unique=True,
        postgresql_where=sa.text("supprime_le IS NULL"),
    )
    op.create_table(
        "conteneur_marchandise",
        sa.Column("conteneur_id", sa.Uuid(), nullable=False),
        sa.Column("marchandise_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["conteneur_id"],
            ["conteneur.id"],
            name=op.f("fk_conteneur_marchandise_conteneur_id_conteneur"),
        ),
        sa.ForeignKeyConstraint(
            ["marchandise_id"],
            ["marchandise.id"],
            name=op.f("fk_conteneur_marchandise_marchandise_id_marchandise"),
        ),
        sa.PrimaryKeyConstraint(
            "conteneur_id", "marchandise_id", name=op.f("pk_conteneur_marchandise")
        ),
    )
    op.create_index(
        op.f("ix_conteneur_marchandise_marchandise_id"),
        "conteneur_marchandise",
        ["marchandise_id"],
        unique=False,
    )
    # Retirer une marchandise d'un conteneur efface seulement la liaison.
    op.execute("GRANT DELETE ON conteneur_marchandise TO transivar_app")


def downgrade() -> None:
    op.drop_index(
        op.f("ix_conteneur_marchandise_marchandise_id"), table_name="conteneur_marchandise"
    )
    op.drop_table("conteneur_marchandise")
    op.drop_index(
        "uq_conteneur_dossier_numero",
        table_name="conteneur",
        postgresql_where=sa.text("supprime_le IS NULL"),
    )
    op.drop_index("ix_conteneur_numero", table_name="conteneur")
    op.drop_index(op.f("ix_conteneur_expedition_id"), table_name="conteneur")
    op.drop_table("conteneur")
    op.drop_index(op.f("ix_marchandise_dossier_id"), table_name="marchandise")
    op.drop_table("marchandise")
    op.drop_index(op.f("ix_expedition_transporteur_id"), table_name="expedition")
    op.drop_index(op.f("ix_expedition_titre"), table_name="expedition")
    op.drop_index(op.f("ix_expedition_dossier_id"), table_name="expedition")
    op.drop_table("expedition")
    op.drop_index(op.f("ix_dossier_evenement_dossier_id"), table_name="dossier_evenement")
    op.drop_table("dossier_evenement")
    op.drop_index(op.f("ix_dossier_statut"), table_name="dossier")
    op.drop_index(op.f("ix_dossier_correspondant_id"), table_name="dossier")
    op.drop_index(op.f("ix_dossier_client_id"), table_name="dossier")
    op.drop_index("ix_dossier_agence_date", table_name="dossier")
    op.drop_table("dossier")
    op.drop_table("compteur")
