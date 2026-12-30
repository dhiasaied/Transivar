"""Utilisateurs, sessions et journal d'audit

Révision : 0002
Précédente : 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audit",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("auteur_id", sa.Uuid(), nullable=True),
        sa.Column("auteur", sa.String(length=160), nullable=False),
        sa.Column("poste", sa.String(length=80), nullable=True),
        sa.Column("suivi", sa.String(length=20), nullable=True),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("objet_type", sa.String(length=40), nullable=False),
        sa.Column("objet_id", sa.Uuid(), nullable=True),
        sa.Column("avant", JSONB(), nullable=True),
        sa.Column("apres", JSONB(), nullable=True),
        sa.Column("empreinte", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit")),
    )
    op.create_index(op.f("ix_audit_auteur_id"), "audit", ["auteur_id"], unique=False)
    op.create_index(op.f("ix_audit_date"), "audit", ["date"], unique=False)
    op.create_index(op.f("ix_audit_objet_id"), "audit", ["objet_id"], unique=False)
    op.create_table(
        "utilisateur",
        sa.Column("email", sa.String(length=160), nullable=False),
        sa.Column("nom", sa.String(length=160), nullable=False),
        sa.Column("role", sa.String(40), nullable=False),
        sa.Column("actif", sa.Boolean(), nullable=False),
        sa.Column("mot_de_passe", sa.String(length=200), nullable=False),
        sa.Column("doit_changer_mot_de_passe", sa.Boolean(), nullable=False),
        sa.Column("echecs", sa.Integer(), nullable=False),
        sa.Column("bloque_jusqua", sa.DateTime(timezone=True), nullable=True),
        sa.Column("derniere_connexion", sa.DateTime(timezone=True), nullable=True),
        sa.Column("totp_secret", sa.LargeBinary(), nullable=True),
        sa.Column("totp_actif", sa.Boolean(), nullable=False),
        sa.Column("totp_dernier_pas", sa.Integer(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modifie_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("supprime_le", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_utilisateur")),
    )
    op.create_index("uq_utilisateur_email", "utilisateur", ["email"], unique=True)
    op.create_table(
        "session_utilisateur",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("utilisateur_id", sa.Uuid(), nullable=False),
        sa.Column("acces", sa.String(length=64), nullable=False),
        sa.Column("acces_expire_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("renouvellement", sa.String(length=64), nullable=False),
        sa.Column("renouvellement_precedent", sa.String(length=64), nullable=True),
        sa.Column("ouverte_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expire_le", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoquee_le", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["utilisateur_id"],
            ["utilisateur.id"],
            name=op.f("fk_session_utilisateur_utilisateur_id_utilisateur"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_session_utilisateur")),
        sa.UniqueConstraint("acces", name=op.f("uq_session_utilisateur_acces")),
        sa.UniqueConstraint("renouvellement", name=op.f("uq_session_utilisateur_renouvellement")),
    )
    op.create_index(
        op.f("ix_session_utilisateur_renouvellement_precedent"),
        "session_utilisateur",
        ["renouvellement_precedent"],
        unique=False,
    )
    op.create_index(
        op.f("ix_session_utilisateur_utilisateur_id"),
        "session_utilisateur",
        ["utilisateur_id"],
        unique=False,
    )
    op.create_table(
        "utilisateur_agence",
        sa.Column("utilisateur_id", sa.Uuid(), nullable=False),
        sa.Column("agence_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["agence_id"], ["agence.id"], name=op.f("fk_utilisateur_agence_agence_id_agence")
        ),
        sa.ForeignKeyConstraint(
            ["utilisateur_id"],
            ["utilisateur.id"],
            name=op.f("fk_utilisateur_agence_utilisateur_id_utilisateur"),
        ),
        sa.PrimaryKeyConstraint("utilisateur_id", "agence_id", name=op.f("pk_utilisateur_agence")),
    )
    # Une liaison retirée doit pouvoir être effacée ; l'audit garde la trace du changement.
    op.execute("GRANT DELETE ON utilisateur_agence TO transivar_app")
    # Le journal n'accepte que des ajouts, même de la part du propriétaire de la base.
    op.execute("REVOKE UPDATE ON audit FROM transivar_app")
    op.execute(
        """
        CREATE FUNCTION audit_ajout_seul() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Le journal d''audit ne peut pas être modifié';
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER audit_ajout_seul BEFORE UPDATE OR DELETE ON audit "
        "FOR EACH STATEMENT EXECUTE FUNCTION audit_ajout_seul()"
    )


def downgrade() -> None:
    op.drop_table("utilisateur_agence")
    op.drop_index(op.f("ix_session_utilisateur_utilisateur_id"), table_name="session_utilisateur")
    op.drop_index(
        op.f("ix_session_utilisateur_renouvellement_precedent"), table_name="session_utilisateur"
    )
    op.drop_table("session_utilisateur")
    op.drop_index("uq_utilisateur_email", table_name="utilisateur")
    op.drop_table("utilisateur")
    op.drop_index(op.f("ix_audit_objet_id"), table_name="audit")
    op.drop_index(op.f("ix_audit_date"), table_name="audit")
    op.drop_index(op.f("ix_audit_auteur_id"), table_name="audit")
    op.drop_table("audit")
    op.execute("DROP FUNCTION audit_ajout_seul()")
