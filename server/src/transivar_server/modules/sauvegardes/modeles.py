"""Suivi des sauvegardes. Les copies elles-mêmes sont sur un autre disque."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column
from transivar_shared.supervision import NatureSauvegarde, StatutSauvegarde

from transivar_server.noyau.modeles import Base, colonne_enum, maintenant


class Sauvegarde(Base):
    __tablename__ = "sauvegarde"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    nature: Mapped[NatureSauvegarde] = mapped_column(colonne_enum(NatureSauvegarde))
    statut: Mapped[StatutSauvegarde] = mapped_column(
        colonne_enum(StatutSauvegarde), default=StatutSauvegarde.EN_COURS
    )
    nom: Mapped[str] = mapped_column(String(40))
    debut: Mapped[datetime] = mapped_column(default=maintenant, index=True)
    fin: Mapped[datetime | None]
    taille: Mapped[int] = mapped_column(BigInteger, default=0)
    message: Mapped[str | None]


class ServiceSauvegarde(Base):
    """Une seule ligne : ce que le service de sauvegarde sait de lui-même."""

    __tablename__ = "service_sauvegarde"
    __table_args__ = (CheckConstraint("id = 1", name="unique"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False, default=1)
    vu_le: Mapped[datetime | None]
    # Tout ce qui a été enregistré avant cet instant est en sécurité.
    protege_jusqua: Mapped[datetime | None]
    place_libre: Mapped[int] = mapped_column(BigInteger, default=0)
    place_totale: Mapped[int] = mapped_column(BigInteger, default=0)
    probleme: Mapped[str | None]
    copie_demandee_le: Mapped[datetime | None]
