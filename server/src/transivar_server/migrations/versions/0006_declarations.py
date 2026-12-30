"""Déclarations, calculs, tarif et étapes

Révision : 0006
Précédente : 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tarif_ngp",
        sa.Column("code", sa.String(length=11), nullable=False),
        sa.Column("libelle", sa.String(length=160), nullable=False),
        sa.Column("origine", sa.String(length=2), nullable=True),
        sa.Column("taux_dd", sa.Numeric(precision=8, scale=4), nullable=False),
        sa.Column("taux_dc", sa.Numeric(precision=8, scale=4), nullable=False),
        sa.Column("taux_tva", sa.Numeric(precision=8, scale=4), nullable=False),
        sa.Column("fodec", sa.Boolean(), nullable=False),
        sa.Column("avance", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recherche", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tarif_ngp")),
    )
    op.create_index(
        "uq_tarif_ngp_code_origine",
        "tarif_ngp",
        ["code", "origine"],
        unique=True,
        postgresql_where=sa.text("supprime_le IS NULL"),
        postgresql_nulls_not_distinct=True,
    )
    op.create_table(
        "declaration",
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.String(40), nullable=False),
        sa.Column("regime", sa.String(length=30), nullable=False),
        sa.Column("bureau", sa.String(length=160), nullable=True),
        sa.Column("numero", sa.String(length=60), nullable=True),
        sa.Column("couloir", sa.String(40), nullable=True),
        sa.Column("statut", sa.String(40), nullable=False),
        sa.Column("date_reference", sa.Date(), nullable=False),
        sa.Column("taux_change", sa.Numeric(precision=14, scale=6), nullable=False),
        sa.Column("fret", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("assurance", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("autres_frais", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("observations", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["dossier_id"], ["dossier.id"], name=op.f("fk_declaration_dossier_id_dossier")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_declaration")),
    )
    op.create_index(op.f("ix_declaration_dossier_id"), "declaration", ["dossier_id"], unique=False)
    op.create_index(op.f("ix_declaration_numero"), "declaration", ["numero"], unique=False)
    op.create_index(op.f("ix_declaration_statut"), "declaration", ["statut"], unique=False)
    op.create_table(
        "dossier_etape",
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=30), nullable=False),
        sa.Column("fait_le", sa.Date(), nullable=False),
        sa.Column("auteur", sa.String(length=160), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["dossier_id"], ["dossier.id"], name=op.f("fk_dossier_etape_dossier_id_dossier")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dossier_etape")),
    )
    op.create_index(
        "uq_dossier_etape_code",
        "dossier_etape",
        ["dossier_id", "code"],
        unique=True,
        postgresql_where=sa.text("supprime_le IS NULL"),
    )
    op.create_table(
        "calcul_droits",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("declaration_id", sa.Uuid(), nullable=False),
        sa.Column("numero", sa.Integer(), nullable=False),
        sa.Column("calcule_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("auteur", sa.String(length=160), nullable=False),
        sa.Column("regles_id", sa.Uuid(), nullable=False),
        sa.Column("regles_numero", sa.Integer(), nullable=False),
        sa.Column("empreinte", sa.String(length=64), nullable=False),
        sa.Column("resultat", JSONB(), nullable=False),
        sa.Column("valide_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valide_par", sa.String(length=160), nullable=True),
        sa.ForeignKeyConstraint(
            ["declaration_id"],
            ["declaration.id"],
            name=op.f("fk_calcul_droits_declaration_id_declaration"),
        ),
        sa.ForeignKeyConstraint(
            ["regles_id"], ["jeu_regles.id"], name=op.f("fk_calcul_droits_regles_id_jeu_regles")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_calcul_droits")),
        sa.UniqueConstraint(
            "declaration_id", "numero", name=op.f("uq_calcul_droits_declaration_id_numero")
        ),
    )
    op.create_table(
        "declaration_historique",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("declaration_id", sa.Uuid(), nullable=False),
        sa.Column("statut", sa.String(40), nullable=False),
        sa.Column("date_effet", sa.Date(), nullable=False),
        sa.Column("auteur", sa.String(length=160), nullable=False),
        sa.Column("motif", sa.String(), nullable=True),
        sa.Column("enregistre_le", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["declaration_id"],
            ["declaration.id"],
            name=op.f("fk_declaration_historique_declaration_id_declaration"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_declaration_historique")),
    )
    op.create_index(
        op.f("ix_declaration_historique_declaration_id"),
        "declaration_historique",
        ["declaration_id"],
        unique=False,
    )
    op.create_table(
        "declaration_ligne",
        sa.Column("declaration_id", sa.Uuid(), nullable=False),
        sa.Column("marchandise_id", sa.Uuid(), nullable=False),
        sa.Column("rang", sa.Integer(), nullable=False),
        sa.Column("designation", sa.String(length=160), nullable=False),
        sa.Column("code_ngp", sa.String(length=11), nullable=True),
        sa.Column("origine", sa.String(length=2), nullable=True),
        sa.Column("quantite", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("unite", sa.String(length=60), nullable=False),
        sa.Column("poids_net", sa.Numeric(precision=14, scale=3), nullable=True),
        sa.Column("valeur", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("taux_dd", sa.Numeric(precision=8, scale=4), nullable=True),
        sa.Column("taux_dc", sa.Numeric(precision=8, scale=4), nullable=False),
        sa.Column("taux_tva", sa.Numeric(precision=8, scale=4), nullable=True),
        sa.Column("fodec", sa.Boolean(), nullable=False),
        sa.Column("avance", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["declaration_id"],
            ["declaration.id"],
            name=op.f("fk_declaration_ligne_declaration_id_declaration"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_declaration_ligne")),
    )
    op.create_index(
        op.f("ix_declaration_ligne_declaration_id"),
        "declaration_ligne",
        ["declaration_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_declaration_ligne_declaration_id"), table_name="declaration_ligne")
    op.drop_table("declaration_ligne")
    op.drop_index(
        op.f("ix_declaration_historique_declaration_id"), table_name="declaration_historique"
    )
    op.drop_table("declaration_historique")
    op.drop_table("calcul_droits")
    op.drop_index(
        "uq_dossier_etape_code",
        table_name="dossier_etape",
        postgresql_where=sa.text("supprime_le IS NULL"),
    )
    op.drop_table("dossier_etape")
    op.drop_index(op.f("ix_declaration_statut"), table_name="declaration")
    op.drop_index(op.f("ix_declaration_numero"), table_name="declaration")
    op.drop_index(op.f("ix_declaration_dossier_id"), table_name="declaration")
    op.drop_table("declaration")
    op.drop_index(
        "uq_tarif_ngp_code_origine",
        table_name="tarif_ngp",
        postgresql_where=sa.text("supprime_le IS NULL"),
        postgresql_nulls_not_distinct=True,
    )
    op.drop_table("tarif_ngp")
