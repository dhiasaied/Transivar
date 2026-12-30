"""Lecture des documents et valeurs proposées

Révision : 0009
Précédente : 0008
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

# Données officielles du dossier : la lecture automatique n'y écrit jamais.
PROTEGEES = (
    "document",
    "dossier",
    "expedition",
    "conteneur",
    "marchandise",
    "conteneur_marchandise",
    "declaration",
    "tiers",
    "echeance",
)


def upgrade() -> None:
    op.create_table(
        "reglage_extraction",
        sa.Column("automatique", sa.Boolean(), nullable=False),
        sa.Column("ia_active", sa.Boolean(), nullable=False),
        sa.Column("modele", sa.String(length=40), nullable=False),
        sa.Column("cle", sa.LargeBinary(), nullable=True),
        sa.Column("plafond", sa.Integer(), nullable=False),
        sa.Column("transfert_autorise", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "id = '00000000-0000-0000-0000-000000000008'",
            name=op.f("ck_reglage_extraction_unique"),
        ),
        sa.CheckConstraint(
            "NOT ia_active OR (transfert_autorise AND cle IS NOT NULL)",
            name=op.f("ck_reglage_extraction_ia_autorisee"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reglage_extraction")),
    )
    op.create_table(
        "analyse_document",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("statut", sa.String(length=40), nullable=False),
        sa.Column("moteur", sa.String(length=60), nullable=True),
        sa.Column("message", sa.String(), nullable=True),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("demandee_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("prise_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tentatives", sa.Integer(), nullable=False),
        sa.Column("envoyee_le", sa.DateTime(timezone=True), nullable=True),
        sa.Column("jetons_entree", sa.Integer(), nullable=False),
        sa.Column("jetons_sortie", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"], ["document.id"], name=op.f("fk_analyse_document_document_id_document")
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["document_version.id"],
            name=op.f("fk_analyse_document_version_id_document_version"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analyse_document")),
    )
    op.create_index(
        "uq_analyse_document_courante",
        "analyse_document",
        ["document_id"],
        unique=True,
        postgresql_where=sa.text("statut <> 'remplacee'"),
    )
    op.create_index("ix_analyse_document_statut", "analyse_document", ["statut", "demandee_le"])
    op.create_index(op.f("ix_analyse_document_document_id"), "analyse_document", ["document_id"])
    op.create_index(op.f("ix_analyse_document_envoyee_le"), "analyse_document", ["envoyee_le"])
    op.create_table(
        "champ_propose",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("analyse_id", sa.Uuid(), nullable=False),
        sa.Column("cible", sa.String(length=40), nullable=False),
        sa.Column("rang", sa.Integer(), nullable=False),
        sa.Column("champ", sa.String(length=40), nullable=False),
        sa.Column("ordre", sa.Integer(), nullable=False),
        sa.Column("valeur", sa.String(length=500), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("controles", JSONB(), nullable=False),
        sa.Column("extrait", sa.String(), nullable=True),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("decision", sa.String(length=40), nullable=False),
        sa.Column("valeur_retenue", sa.String(length=500), nullable=True),
        sa.Column("valide_par", sa.Uuid(), nullable=True),
        sa.Column("valide_le", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("score BETWEEN 0 AND 100", name=op.f("ck_champ_propose_score")),
        sa.CheckConstraint(
            "(decision = 'attente') = (valide_par IS NULL)"
            " AND (valide_par IS NULL) = (valide_le IS NULL)"
            " AND (decision IN ('acceptee', 'corrigee')) = (valeur_retenue IS NOT NULL)",
            name=op.f("ck_champ_propose_decision_humaine"),
        ),
        sa.ForeignKeyConstraint(
            ["analyse_id"],
            ["analyse_document.id"],
            name=op.f("fk_champ_propose_analyse_id_analyse_document"),
        ),
        sa.ForeignKeyConstraint(
            ["valide_par"], ["utilisateur.id"], name=op.f("fk_champ_propose_valide_par_utilisateur")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_champ_propose")),
        sa.UniqueConstraint(
            "analyse_id",
            "cible",
            "rang",
            "champ",
            name=op.f("uq_champ_propose_analyse_id_cible_rang_champ"),
        ),
    )
    # Une valeur arrive toujours sans décision ; une décision prise ne change plus, et ce
    # que la lecture a proposé ne peut pas être réécrit après coup.
    op.execute(
        """
        CREATE FUNCTION champ_propose_decision() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.decision <> 'attente' THEN
                    RAISE EXCEPTION 'Une valeur lue doit attendre une décision';
                END IF;
            ELSIF OLD.decision <> 'attente' THEN
                RAISE EXCEPTION 'Cette décision ne peut plus changer';
            ELSIF (OLD.analyse_id, OLD.cible, OLD.rang, OLD.champ, OLD.valeur, OLD.score,
                   OLD.controles, OLD.extrait, OLD.page)
                IS DISTINCT FROM
                  (NEW.analyse_id, NEW.cible, NEW.rang, NEW.champ, NEW.valeur, NEW.score,
                   NEW.controles, NEW.extrait, NEW.page) THEN
                RAISE EXCEPTION 'La valeur lue ne peut pas être modifiée';
            ELSIF current_setting('transivar.extraction', true) = '1' THEN
                RAISE EXCEPTION 'La lecture automatique ne peut pas décider';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER champ_propose_decision BEFORE INSERT OR UPDATE ON champ_propose "
        "FOR EACH ROW EXECUTE FUNCTION champ_propose_decision()"
    )
    # Les transactions de la lecture automatique portent ce repère : la base y refuse
    # toute écriture dans les données officielles.
    op.execute(
        """
        CREATE FUNCTION extraction_sans_ecriture() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF current_setting('transivar.extraction', true) = '1' THEN
                RAISE EXCEPTION 'La lecture automatique ne peut pas écrire dans %', TG_TABLE_NAME;
            END IF;
            RETURN NULL;
        END $$
        """
    )
    for table in PROTEGEES:
        op.execute(
            f"CREATE TRIGGER extraction_sans_ecriture BEFORE INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION extraction_sans_ecriture()"
        )


def downgrade() -> None:
    for table in PROTEGEES:
        op.execute(f"DROP TRIGGER extraction_sans_ecriture ON {table}")
    op.execute("DROP FUNCTION extraction_sans_ecriture()")
    op.drop_table("champ_propose")
    op.execute("DROP FUNCTION champ_propose_decision()")
    op.drop_table("analyse_document")
    op.drop_table("reglage_extraction")
