"""Analyses des documents, valeurs proposées et réglages."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from transivar_shared.extraction import Cible, Decision, ModeleIA, StatutAnalyse

from transivar_server.modules.documents.modeles import Document, VersionDocument
from transivar_server.noyau.modeles import Base, EntiteSynchronisee, colonne_enum, maintenant
from transivar_server.noyau.securite import TexteChiffre

REGLAGE_ID = UUID(int=8)


class ReglageExtraction(EntiteSynchronisee, Base):
    """Une seule ligne : les réglages de toute l'entreprise."""

    __tablename__ = "reglage_extraction"
    __table_args__ = (
        CheckConstraint(f"id = '{REGLAGE_ID}'", name="unique"),
        CheckConstraint(
            "NOT ia_active OR (transfert_autorise AND cle IS NOT NULL)", name="ia_autorisee"
        ),
    )

    automatique: Mapped[bool]
    ia_active: Mapped[bool]
    modele: Mapped[ModeleIA] = mapped_column(colonne_enum(ModeleIA))
    cle: Mapped[str | None] = mapped_column(TexteChiffre("reglage_extraction.cle"))
    plafond: Mapped[int]
    transfert_autorise: Mapped[bool]

    @property
    def cle_presente(self) -> bool:
        return self.cle is not None


class Analyse(Base):
    """Lecture d'une version de document. Rien n'en sort sans validation."""

    __tablename__ = "analyse_document"
    __table_args__ = (
        Index(
            "uq_analyse_document_courante",
            "document_id",
            unique=True,
            postgresql_where=text("statut <> 'remplacee'"),
        ),
        Index("ix_analyse_document_statut", "statut", "demandee_le"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(ForeignKey("document.id"), index=True)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("document_version.id"))
    statut: Mapped[StatutAnalyse] = mapped_column(
        colonne_enum(StatutAnalyse), default=StatutAnalyse.ATTENTE
    )
    moteur: Mapped[str | None] = mapped_column(String(60))
    message: Mapped[str | None]
    pages: Mapped[int] = mapped_column(default=0)
    demandee_le: Mapped[datetime] = mapped_column(default=maintenant)
    prise_le: Mapped[datetime | None]
    tentatives: Mapped[int] = mapped_column(default=0)
    # Date d'envoi du document au service d'IA, s'il y a été envoyé.
    envoyee_le: Mapped[datetime | None] = mapped_column(index=True)
    jetons_entree: Mapped[int] = mapped_column(default=0)
    jetons_sortie: Mapped[int] = mapped_column(default=0)

    document: Mapped[Document] = relationship()
    fichier: Mapped[VersionDocument] = relationship()
    champs: Mapped[list["ChampPropose"]] = relationship(
        order_by="(ChampPropose.cible, ChampPropose.rang, ChampPropose.ordre)", lazy="selectin"
    )


class ChampPropose(Base):
    """Valeur lue, en attente d'une décision humaine."""

    __tablename__ = "champ_propose"
    __table_args__ = (
        UniqueConstraint("analyse_id", "cible", "rang", "champ"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score"),
        # Aucune décision sans son auteur et sa date ; aucune valeur retenue sans décision.
        CheckConstraint(
            "(decision = 'attente') = (valide_par IS NULL)"
            " AND (valide_par IS NULL) = (valide_le IS NULL)"
            " AND (decision IN ('acceptee', 'corrigee')) = (valeur_retenue IS NOT NULL)",
            name="decision_humaine",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    analyse_id: Mapped[UUID] = mapped_column(ForeignKey("analyse_document.id"))
    cible: Mapped[Cible] = mapped_column(colonne_enum(Cible))
    rang: Mapped[int]
    champ: Mapped[str] = mapped_column(String(40))
    ordre: Mapped[int]
    valeur: Mapped[str] = mapped_column(String(500))
    score: Mapped[int]
    controles: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    extrait: Mapped[str | None]
    page: Mapped[int | None]
    decision: Mapped[Decision] = mapped_column(colonne_enum(Decision), default=Decision.ATTENTE)
    valeur_retenue: Mapped[str | None] = mapped_column(String(500))
    valide_par: Mapped[UUID | None] = mapped_column(ForeignKey("utilisateur.id"))
    valide_le: Mapped[datetime | None]
