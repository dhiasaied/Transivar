"""Échéances et tarifs des transporteurs."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from transivar_shared.dossiers import TypeConteneur
from transivar_shared.echeances import NatureFrais, Origine

from transivar_server.modules.acces.modeles import Utilisateur
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.modeles import Base, EntiteSynchronisee, colonne_enum


class Echeance(EntiteSynchronisee, Base):
    __tablename__ = "echeance"
    __table_args__ = (
        # Une échéance calculée garde sa ligne, donc son responsable, à chaque nouveau calcul.
        UniqueConstraint("dossier_id", "code", "cle"),
        Index("ix_echeance_ouverte", "date_limite", postgresql_where="faite_le IS NULL"),
    )

    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"), index=True)
    origine: Mapped[Origine] = mapped_column(colonne_enum(Origine))
    # Règle à l'origine du calcul ; vide pour une échéance saisie.
    code: Mapped[str | None] = mapped_column(String(30))
    # Conteneur ou document concerné, si la règle peut s'appliquer plusieurs fois.
    cle: Mapped[str] = mapped_column(String(36), default="")
    libelle: Mapped[str] = mapped_column(String(200))
    date_limite: Mapped[date]
    rappel: Mapped[int]
    faite_le: Mapped[date | None]
    source: Mapped[str | None] = mapped_column(String(160))
    a_verifier: Mapped[bool] = mapped_column(default=False)
    responsable_id: Mapped[UUID | None] = mapped_column(ForeignKey("utilisateur.id"), index=True)
    remarque: Mapped[str | None]

    dossier: Mapped[Dossier] = relationship(viewonly=True)
    responsable: Mapped[Utilisateur | None] = relationship(viewonly=True)

    @property
    def audite(self) -> bool:
        return self.origine is Origine.MANUELLE


class CalculEcheances(Base):
    """Date du dernier calcul de chaque dossier."""

    __tablename__ = "calcul_echeances"

    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"), primary_key=True)
    calcule_le: Mapped[datetime]


class TarifConteneur(EntiteSynchronisee, Base):
    __tablename__ = "tarif_transporteur"
    __table_args__ = (
        Index(
            "uq_tarif_transporteur",
            "transporteur_id",
            "nature",
            "type_conteneur",
            "debut",
            unique=True,
            postgresql_where="supprime_le IS NULL",
            postgresql_nulls_not_distinct=True,
        ),
    )

    transporteur_id: Mapped[UUID] = mapped_column(ForeignKey("tiers.id"))
    nature: Mapped[NatureFrais] = mapped_column(colonne_enum(NatureFrais))
    type_conteneur: Mapped[TypeConteneur | None] = mapped_column(colonne_enum(TypeConteneur))
    debut: Mapped[date]
    franchise: Mapped[int]
    premier_jour_compte: Mapped[bool]
    devise: Mapped[str] = mapped_column(String(3))
    tranches: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)

    transporteur: Mapped[Tiers] = relationship(lazy="selectin")
