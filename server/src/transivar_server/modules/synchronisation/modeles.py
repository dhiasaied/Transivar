"""Suivi des changements à transmettre et des envois déjà reçus."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, Sequence, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from transivar_server.noyau.modeles import Base, maintenant

NUMERO = Sequence("changement_numero", metadata=Base.metadata)


class Changement(Base):
    """Dernier changement de chaque dossier et de chaque tiers, dans l'ordre des validations."""

    __tablename__ = "changement"

    objet: Mapped[str] = mapped_column(String(20), primary_key=True)
    objet_id: Mapped[UUID] = mapped_column(primary_key=True)
    # Vide pour un tiers, commun à toutes les agences.
    agence_id: Mapped[UUID | None]
    numero: Mapped[int] = mapped_column(BigInteger, unique=True)
    date: Mapped[datetime]


class OperationRecue(Base):
    """Envoi déjà enregistré : le même envoi, répété, ne sera pas appliqué deux fois."""

    __tablename__ = "operation_sync"

    cle: Mapped[UUID] = mapped_column(primary_key=True)
    utilisateur_id: Mapped[UUID] = mapped_column(ForeignKey("utilisateur.id"))
    recue_le: Mapped[datetime] = mapped_column(default=maintenant)
    # Vide seulement pendant la transaction qui l'applique. Ne contient aucune donnée saisie.
    resultat: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
