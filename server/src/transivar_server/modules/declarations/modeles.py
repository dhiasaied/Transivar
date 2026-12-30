"""Déclarations, calculs historisés, tarif et étapes."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, Index, Numeric, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from transivar_shared.declarations import Couloir, StatutDeclaration, TypeDeclaration

from transivar_server.modules.dossiers.modeles import MONTANT, POIDS
from transivar_server.noyau.depot import Recherchable
from transivar_server.noyau.modeles import Base, EntiteSynchronisee, colonne_enum, maintenant

TAUX = Numeric(8, 4)
ACTIF = text("supprime_le IS NULL")


class Tarif(EntiteSynchronisee, Recherchable, Base):
    __tablename__ = "tarif_ngp"
    __table_args__ = (
        Index(
            "uq_tarif_ngp_code_origine",
            "code",
            "origine",
            unique=True,
            postgresql_where=ACTIF,
            postgresql_nulls_not_distinct=True,
        ),
    )
    CHAMPS_RECHERCHE = ("code", "libelle")

    code: Mapped[str] = mapped_column(String(11))
    libelle: Mapped[str] = mapped_column(String(160))
    origine: Mapped[str | None] = mapped_column(String(2))
    taux_dd: Mapped[Decimal] = mapped_column(TAUX)
    taux_dc: Mapped[Decimal] = mapped_column(TAUX)
    taux_tva: Mapped[Decimal] = mapped_column(TAUX)
    fodec: Mapped[bool]
    avance: Mapped[bool]


class Ligne(EntiteSynchronisee, Base):
    """Copie d'une marchandise au moment de la déclaration, avec ses taux."""

    __tablename__ = "declaration_ligne"

    declaration_id: Mapped[UUID] = mapped_column(ForeignKey("declaration.id"), index=True)
    # Sans clé étrangère : la marchandise d'origine peut être supprimée du dossier.
    marchandise_id: Mapped[UUID]
    rang: Mapped[int]
    designation: Mapped[str] = mapped_column(String(160))
    code_ngp: Mapped[str | None] = mapped_column(String(11))
    origine: Mapped[str | None] = mapped_column(String(2))
    quantite: Mapped[Decimal] = mapped_column(MONTANT)
    unite: Mapped[str] = mapped_column(String(60))
    poids_net: Mapped[Decimal | None] = mapped_column(POIDS)
    valeur: Mapped[Decimal] = mapped_column(MONTANT)
    taux_dd: Mapped[Decimal | None] = mapped_column(TAUX)
    taux_dc: Mapped[Decimal] = mapped_column(TAUX)
    taux_tva: Mapped[Decimal | None] = mapped_column(TAUX)
    fodec: Mapped[bool]
    avance: Mapped[bool]


class Calcul(Base):
    """Résultat conservé tel quel, avec la version des règles utilisée."""

    __tablename__ = "calcul_droits"
    __table_args__ = (UniqueConstraint("declaration_id", "numero"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    declaration_id: Mapped[UUID] = mapped_column(ForeignKey("declaration.id"))
    numero: Mapped[int]
    calcule_le: Mapped[datetime] = mapped_column(default=maintenant)
    auteur: Mapped[str] = mapped_column(String(160))
    regles_id: Mapped[UUID] = mapped_column(ForeignKey("jeu_regles.id"))
    regles_numero: Mapped[int]
    # Résume toutes les données utilisées : si elle change, le calcul est périmé.
    empreinte: Mapped[str] = mapped_column(String(64))
    resultat: Mapped[dict[str, Any]] = mapped_column(JSONB)
    valide_le: Mapped[datetime | None]
    valide_par: Mapped[str | None] = mapped_column(String(160))


class Historique(Base):
    __tablename__ = "declaration_historique"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    declaration_id: Mapped[UUID] = mapped_column(ForeignKey("declaration.id"), index=True)
    statut: Mapped[StatutDeclaration] = mapped_column(colonne_enum(StatutDeclaration))
    date_effet: Mapped[date]
    auteur: Mapped[str] = mapped_column(String(160))
    motif: Mapped[str | None]
    enregistre_le: Mapped[datetime] = mapped_column(default=maintenant)


class Declaration(EntiteSynchronisee, Base):
    __tablename__ = "declaration"

    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"), index=True)
    type: Mapped[TypeDeclaration] = mapped_column(colonne_enum(TypeDeclaration))
    regime: Mapped[str] = mapped_column(String(30))
    bureau: Mapped[str | None] = mapped_column(String(160))
    numero: Mapped[str | None] = mapped_column(String(60), index=True)
    couloir: Mapped[Couloir | None] = mapped_column(colonne_enum(Couloir))
    statut: Mapped[StatutDeclaration] = mapped_column(
        colonne_enum(StatutDeclaration), default=StatutDeclaration.BROUILLON, index=True
    )
    date_reference: Mapped[date]
    taux_change: Mapped[Decimal] = mapped_column(Numeric(14, 6))
    fret: Mapped[Decimal] = mapped_column(MONTANT)
    assurance: Mapped[Decimal] = mapped_column(MONTANT)
    autres_frais: Mapped[Decimal] = mapped_column(MONTANT)
    observations: Mapped[str | None]

    lignes: Mapped[list[Ligne]] = relationship(
        primaryjoin="and_(Declaration.id == Ligne.declaration_id, Ligne.supprime_le.is_(None))",
        order_by=(Ligne.rang, Ligne.id),
        viewonly=True,
    )
    calculs: Mapped[list[Calcul]] = relationship(order_by=Calcul.numero.desc(), viewonly=True)
    historique: Mapped[list[Historique]] = relationship(
        order_by=(Historique.enregistre_le, Historique.id), viewonly=True
    )


class EtapeDossier(EntiteSynchronisee, Base):
    """Étape cochée à la main ; les autres se déduisent du dossier."""

    __tablename__ = "dossier_etape"
    __table_args__ = (
        Index("uq_dossier_etape_code", "dossier_id", "code", unique=True, postgresql_where=ACTIF),
    )

    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"))
    code: Mapped[str] = mapped_column(String(30))
    fait_le: Mapped[date]
    auteur: Mapped[str] = mapped_column(String(160))
