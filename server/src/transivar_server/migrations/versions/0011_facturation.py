"""facturation

Révision : 0011
Précédente : 0010
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

# Le programme de lecture des documents ne peut pas y écrire.
TABLES = ("reglage_facturation", "frais", "facture", "facture_ligne", "paiement")


def upgrade() -> None:
    op.create_table(
        "reglage_facturation",
        sa.Column("raison_sociale", sa.String(length=160), nullable=False),
        sa.Column("matricule_fiscal", sa.LargeBinary(), nullable=False),
        sa.Column("adresse", sa.String(length=160), nullable=False),
        sa.Column("code_postal", sa.String(length=60), nullable=True),
        sa.Column("ville", sa.String(length=160), nullable=False),
        sa.Column("telephone", sa.String(length=60), nullable=True),
        sa.Column("email", sa.String(length=160), nullable=True),
        sa.Column("banque", sa.String(length=160), nullable=True),
        sa.Column("rib", sa.LargeBinary(), nullable=True),
        sa.Column("timbre", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("taux_defaut", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("delai_paiement", sa.Integer(), nullable=False),
        sa.Column("pied", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reglage_facturation")),
    )
    op.create_table(
        "facture",
        sa.Column("numero", sa.String(length=40), nullable=False),
        sa.Column("serie", sa.String(length=30), nullable=False),
        sa.Column("rang", sa.Integer(), nullable=False),
        sa.Column("genre", sa.String(40), nullable=False),
        sa.Column("origine_id", sa.Uuid(), nullable=True),
        sa.Column("agence_id", sa.Uuid(), nullable=False),
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("client_nom", sa.String(length=160), nullable=False),
        sa.Column("date_emission", sa.Date(), nullable=False),
        sa.Column("echeance", sa.Date(), nullable=True),
        sa.Column("debours", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("honoraires", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("tva", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("timbre", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("total", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("taxes", JSONB(), nullable=False),
        sa.Column("parties", sa.LargeBinary(), nullable=False),
        sa.Column("mention", sa.String(), nullable=True),
        sa.Column("motif", sa.String(), nullable=True),
        sa.Column("auteur", sa.String(length=160), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recherche", sa.String(), nullable=False),
        sa.CheckConstraint(
            "(genre = 'avoir') = (origine_id IS NOT NULL) AND (genre = 'avoir') = (motif IS NOT NULL) AND (genre = 'facture') = (echeance IS NOT NULL)",
            name=op.f("ck_facture_genre"),
        ),
        sa.CheckConstraint(
            "total = debours + honoraires + tva + timbre", name=op.f("ck_facture_total")
        ),
        sa.ForeignKeyConstraint(
            ["agence_id"], ["agence.id"], name=op.f("fk_facture_agence_id_agence")
        ),
        sa.ForeignKeyConstraint(
            ["client_id"], ["tiers.id"], name=op.f("fk_facture_client_id_tiers")
        ),
        sa.ForeignKeyConstraint(
            ["dossier_id"], ["dossier.id"], name=op.f("fk_facture_dossier_id_dossier")
        ),
        sa.ForeignKeyConstraint(
            ["origine_id"], ["facture.id"], name=op.f("fk_facture_origine_id_facture")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_facture")),
        sa.UniqueConstraint("numero", name=op.f("uq_facture_numero")),
        sa.UniqueConstraint("serie", "rang", name=op.f("uq_facture_serie_rang")),
    )
    op.create_index(op.f("ix_facture_agence_id"), "facture", ["agence_id"], unique=False)
    op.create_index(op.f("ix_facture_client_id"), "facture", ["client_id"], unique=False)
    op.create_index("ix_facture_date_emission", "facture", ["date_emission"], unique=False)
    op.create_index(op.f("ix_facture_dossier_id"), "facture", ["dossier_id"], unique=False)
    op.create_index(op.f("ix_facture_origine_id"), "facture", ["origine_id"], unique=False)
    op.create_table(
        "frais",
        sa.Column("dossier_id", sa.Uuid(), nullable=False),
        sa.Column("categorie", sa.String(40), nullable=False),
        sa.Column("libelle", sa.String(length=160), nullable=False),
        sa.Column("date_frais", sa.Date(), nullable=False),
        sa.Column("quantite", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("prix_unitaire", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("taux_tva", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("montant_ht", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("fournisseur_id", sa.Uuid(), nullable=True),
        sa.Column("reference", sa.String(length=60), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "categorie <> 'debours' OR taux_tva = 0", name=op.f("ck_frais_debours_sans_tva")
        ),
        sa.CheckConstraint("montant_ht > 0", name=op.f("ck_frais_montant")),
        sa.ForeignKeyConstraint(
            ["dossier_id"], ["dossier.id"], name=op.f("fk_frais_dossier_id_dossier")
        ),
        sa.ForeignKeyConstraint(
            ["fournisseur_id"], ["tiers.id"], name=op.f("fk_frais_fournisseur_id_tiers")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_frais")),
    )
    op.create_index(op.f("ix_frais_dossier_id"), "frais", ["dossier_id"], unique=False)
    op.create_index(op.f("ix_frais_fournisseur_id"), "frais", ["fournisseur_id"], unique=False)
    op.create_table(
        "facture_ligne",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("facture_id", sa.Uuid(), nullable=False),
        sa.Column("rang", sa.Integer(), nullable=False),
        sa.Column("frais_id", sa.Uuid(), nullable=False),
        sa.Column("origine_id", sa.Uuid(), nullable=True),
        sa.Column("categorie", sa.String(40), nullable=False),
        sa.Column("libelle", sa.String(length=160), nullable=False),
        sa.Column("reference", sa.String(length=60), nullable=True),
        sa.Column("quantite", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("prix_unitaire", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("taux_tva", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("montant_ht", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.CheckConstraint("montant_ht > 0", name=op.f("ck_facture_ligne_montant")),
        sa.ForeignKeyConstraint(
            ["facture_id"], ["facture.id"], name=op.f("fk_facture_ligne_facture_id_facture")
        ),
        sa.ForeignKeyConstraint(
            ["frais_id"], ["frais.id"], name=op.f("fk_facture_ligne_frais_id_frais")
        ),
        sa.ForeignKeyConstraint(
            ["origine_id"],
            ["facture_ligne.id"],
            name=op.f("fk_facture_ligne_origine_id_facture_ligne"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_facture_ligne")),
        sa.UniqueConstraint("facture_id", "rang", name=op.f("uq_facture_ligne_facture_id_rang")),
    )
    op.create_index(op.f("ix_facture_ligne_frais_id"), "facture_ligne", ["frais_id"], unique=False)
    op.create_index(
        op.f("ix_facture_ligne_origine_id"), "facture_ligne", ["origine_id"], unique=False
    )
    op.create_table(
        "paiement",
        sa.Column("facture_id", sa.Uuid(), nullable=False),
        sa.Column("montant", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("date_paiement", sa.Date(), nullable=False),
        sa.Column("mode", sa.String(40), nullable=False),
        sa.Column("reference", sa.String(length=60), nullable=True),
        sa.Column("remboursement", sa.Boolean(), nullable=False),
        sa.Column("auteur", sa.String(length=160), nullable=False),
        sa.Column("annule_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column("annule_par", sa.String(length=160), nullable=True),
        sa.Column("motif_annulation", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(annule_le IS NULL) = (annule_par IS NULL) AND (annule_le IS NULL) = (motif_annulation IS NULL)",
            name=op.f("ck_paiement_annulation"),
        ),
        sa.CheckConstraint("montant > 0", name=op.f("ck_paiement_montant")),
        sa.ForeignKeyConstraint(
            ["facture_id"], ["facture.id"], name=op.f("fk_paiement_facture_id_facture")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paiement")),
    )
    op.create_index(op.f("ix_paiement_date_paiement"), "paiement", ["date_paiement"], unique=False)
    op.create_index(op.f("ix_paiement_facture_id"), "paiement", ["facture_id"], unique=False)

    # Une pièce émise ne change plus ; d'un paiement, seule l'annulation s'ajoute.
    op.execute("REVOKE UPDATE ON facture, facture_ligne, paiement FROM transivar_app")
    op.execute(
        "GRANT UPDATE (version, modifie_le, annule_le, annule_par, motif_annulation) "
        "ON paiement TO transivar_app"
    )
    op.execute(
        """
        CREATE FUNCTION facture_continue() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE precedente date;
        BEGIN
            IF NEW.rang > 1 THEN
                SELECT date_emission INTO precedente FROM facture
                WHERE serie = NEW.serie AND rang = NEW.rang - 1;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'numéro % manquant dans la série %', NEW.rang - 1, NEW.serie
                        USING ERRCODE = 'check_violation';
                END IF;
                IF precedente > NEW.date_emission THEN
                    RAISE EXCEPTION 'la date précède celle du numéro %', NEW.rang - 1
                        USING ERRCODE = 'check_violation';
                END IF;
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER facture_continue BEFORE INSERT ON facture "
        "FOR EACH ROW EXECUTE FUNCTION facture_continue()"
    )
    # Contrôlé à la validation : aucune ligne ne peut s'ajouter à une pièce déjà émise.
    op.execute(
        """
        CREATE FUNCTION facture_equilibree() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF (SELECT debours + honoraires FROM facture WHERE id = NEW.facture_id) IS DISTINCT FROM
               (SELECT sum(montant_ht) FROM facture_ligne WHERE facture_id = NEW.facture_id) THEN
                RAISE EXCEPTION 'les lignes ne correspondent pas au total de la facture'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NULL;
        END $$
        """
    )
    op.execute(
        "CREATE CONSTRAINT TRIGGER facture_equilibree AFTER INSERT ON facture_ligne "
        "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION facture_equilibree()"
    )
    for table in TABLES:
        op.execute(
            f"CREATE TRIGGER extraction_sans_ecriture BEFORE INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION extraction_sans_ecriture()"
        )


def downgrade() -> None:
    op.drop_index(op.f("ix_paiement_facture_id"), table_name="paiement")
    op.drop_index(op.f("ix_paiement_date_paiement"), table_name="paiement")
    op.drop_table("paiement")
    op.drop_index(op.f("ix_facture_ligne_origine_id"), table_name="facture_ligne")
    op.drop_index(op.f("ix_facture_ligne_frais_id"), table_name="facture_ligne")
    op.drop_table("facture_ligne")
    op.drop_index(op.f("ix_frais_fournisseur_id"), table_name="frais")
    op.drop_index(op.f("ix_frais_dossier_id"), table_name="frais")
    op.drop_table("frais")
    op.drop_index(op.f("ix_facture_origine_id"), table_name="facture")
    op.drop_index(op.f("ix_facture_dossier_id"), table_name="facture")
    op.drop_index("ix_facture_date_emission", table_name="facture")
    op.drop_index(op.f("ix_facture_client_id"), table_name="facture")
    op.drop_index(op.f("ix_facture_agence_id"), table_name="facture")
    op.drop_table("facture")
    op.execute("DROP FUNCTION facture_equilibree()")
    op.execute("DROP FUNCTION facture_continue()")
    op.drop_table("reglage_facturation")
