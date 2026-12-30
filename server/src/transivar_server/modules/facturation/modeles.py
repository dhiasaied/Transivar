"""Frais, factures, avoirs et paiements.

Une facture ou un avoir n'existe qu'une fois émis : la base refuse ensuite toute modification.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from transivar_shared.facturation import Categorie, GenrePiece, ModePaiement

from transivar_server.modules.dossiers.modeles import MONTANT, Dossier
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.depot import Recherchable
from transivar_server.noyau.modeles import (
    Base,
    EntiteSynchronisee,
    PieceComptable,
    colonne_enum,
)
from transivar_server.noyau.securite import TexteChiffre

TAUX = Numeric(5, 2)


class ReglageFacturation(EntiteSynchronisee, Base):
    """Une seule ligne : la société qui facture."""

    __tablename__ = "reglage_facturation"

    raison_sociale: Mapped[str] = mapped_column(String(160))
    matricule_fiscal: Mapped[str] = mapped_column(TexteChiffre("facturation.matricule"))
    adresse: Mapped[str] = mapped_column(String(160))
    code_postal: Mapped[str | None] = mapped_column(String(60))
    ville: Mapped[str] = mapped_column(String(160))
    telephone: Mapped[str | None] = mapped_column(String(60))
    email: Mapped[str | None] = mapped_column(String(160))
    banque: Mapped[str | None] = mapped_column(String(160))
    rib: Mapped[str | None] = mapped_column(TexteChiffre("facturation.rib"))
    timbre: Mapped[Decimal] = mapped_column(MONTANT)
    taux_defaut: Mapped[Decimal] = mapped_column(TAUX)
    delai_paiement: Mapped[int]
    pied: Mapped[str | None]


class Frais(PieceComptable, EntiteSynchronisee, Base):
    __tablename__ = "frais"
    __table_args__ = (
        CheckConstraint("montant_ht > 0", name="montant"),
        CheckConstraint("categorie <> 'debours' OR taux_tva = 0", name="debours_sans_tva"),
    )

    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"), index=True)
    categorie: Mapped[Categorie] = mapped_column(colonne_enum(Categorie))
    libelle: Mapped[str] = mapped_column(String(160))
    date_frais: Mapped[date]
    quantite: Mapped[Decimal] = mapped_column(MONTANT)
    prix_unitaire: Mapped[Decimal] = mapped_column(MONTANT)
    taux_tva: Mapped[Decimal] = mapped_column(TAUX)
    montant_ht: Mapped[Decimal] = mapped_column(MONTANT)
    fournisseur_id: Mapped[UUID | None] = mapped_column(ForeignKey("tiers.id"), index=True)
    reference: Mapped[str | None] = mapped_column(String(60))

    fournisseur: Mapped[Tiers | None] = relationship(lazy="selectin")


class LigneFacturee(PieceComptable, Base):
    """Copie du frais au jour de l'émission ; dans un avoir, montant repris."""

    __tablename__ = "facture_ligne"
    __table_args__ = (
        UniqueConstraint("facture_id", "rang"),
        CheckConstraint("montant_ht > 0", name="montant"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    facture_id: Mapped[UUID] = mapped_column(ForeignKey("facture.id"))
    rang: Mapped[int]
    frais_id: Mapped[UUID] = mapped_column(ForeignKey("frais.id"), index=True)
    # Dans un avoir : ligne de la facture corrigée.
    origine_id: Mapped[UUID | None] = mapped_column(ForeignKey("facture_ligne.id"), index=True)
    categorie: Mapped[Categorie] = mapped_column(colonne_enum(Categorie))
    libelle: Mapped[str] = mapped_column(String(160))
    reference: Mapped[str | None] = mapped_column(String(60))
    quantite: Mapped[Decimal] = mapped_column(MONTANT)
    prix_unitaire: Mapped[Decimal] = mapped_column(MONTANT)
    taux_tva: Mapped[Decimal] = mapped_column(TAUX)
    montant_ht: Mapped[Decimal] = mapped_column(MONTANT)


class Facture(PieceComptable, EntiteSynchronisee, Recherchable, Base):
    __tablename__ = "facture"
    __table_args__ = (
        UniqueConstraint("numero"),
        UniqueConstraint("serie", "rang"),
        CheckConstraint("total = debours + honoraires + tva + timbre", name="total"),
        CheckConstraint(
            "(genre = 'avoir') = (origine_id IS NOT NULL)"
            " AND (genre = 'avoir') = (motif IS NOT NULL)"
            " AND (genre = 'facture') = (echeance IS NOT NULL)",
            name="genre",
        ),
        Index("ix_facture_date_emission", "date_emission"),
    )
    CHAMPS_RECHERCHE = ("numero", "client_nom")

    numero: Mapped[str] = mapped_column(String(40))
    serie: Mapped[str] = mapped_column(String(30))
    rang: Mapped[int]
    genre: Mapped[GenrePiece] = mapped_column(colonne_enum(GenrePiece))
    origine_id: Mapped[UUID | None] = mapped_column(ForeignKey("facture.id"), index=True)
    agence_id: Mapped[UUID] = mapped_column(ForeignKey("agence.id"), index=True)
    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"), index=True)
    client_id: Mapped[UUID] = mapped_column(ForeignKey("tiers.id"), index=True)
    client_nom: Mapped[str] = mapped_column(String(160))
    date_emission: Mapped[date]
    echeance: Mapped[date | None]
    debours: Mapped[Decimal] = mapped_column(MONTANT)
    honoraires: Mapped[Decimal] = mapped_column(MONTANT)
    tva: Mapped[Decimal] = mapped_column(MONTANT)
    timbre: Mapped[Decimal] = mapped_column(MONTANT)
    total: Mapped[Decimal] = mapped_column(MONTANT)
    taxes: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # Émetteur et client du jour de l'émission, avec matricules et RIB : chiffré.
    parties: Mapped[str] = mapped_column(TexteChiffre("facture.parties"))
    mention: Mapped[str | None]
    motif: Mapped[str | None]
    auteur: Mapped[str] = mapped_column(String(160))

    dossier: Mapped[Dossier] = relationship(viewonly=True)
    origine: Mapped["Facture | None"] = relationship(viewonly=True, remote_side="Facture.id")
    lignes: Mapped[list[LigneFacturee]] = relationship(order_by=LigneFacturee.rang)


class Paiement(PieceComptable, EntiteSynchronisee, Base):
    """Ne se modifie pas : une erreur s'annule avec un motif, puis se saisit de nouveau."""

    __tablename__ = "paiement"
    __table_args__ = (
        CheckConstraint("montant > 0", name="montant"),
        CheckConstraint(
            "(annule_le IS NULL) = (annule_par IS NULL)"
            " AND (annule_le IS NULL) = (motif_annulation IS NULL)",
            name="annulation",
        ),
    )

    facture_id: Mapped[UUID] = mapped_column(ForeignKey("facture.id"), index=True)
    montant: Mapped[Decimal] = mapped_column(MONTANT)
    date_paiement: Mapped[date] = mapped_column(index=True)
    mode: Mapped[ModePaiement] = mapped_column(colonne_enum(ModePaiement))
    reference: Mapped[str | None] = mapped_column(String(60))
    remboursement: Mapped[bool]
    auteur: Mapped[str] = mapped_column(String(160))
    annule_le: Mapped[datetime | None]
    annule_par: Mapped[str | None] = mapped_column(String(160))
    motif_annulation: Mapped[str | None]
