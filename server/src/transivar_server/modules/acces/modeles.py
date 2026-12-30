"""Utilisateurs et sessions."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Column, ForeignKey, Index, String, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship
from transivar_shared.acces import Role

from transivar_server.modules.agences.modeles import Agence
from transivar_server.noyau.modeles import Base, EntiteSynchronisee, colonne_enum, maintenant
from transivar_server.noyau.securite import TexteChiffre

utilisateur_agence = Table(
    "utilisateur_agence",
    Base.metadata,
    Column("utilisateur_id", ForeignKey("utilisateur.id"), primary_key=True),
    Column("agence_id", ForeignKey("agence.id"), primary_key=True),
)


class Utilisateur(EntiteSynchronisee, Base):
    __tablename__ = "utilisateur"
    __table_args__ = (Index("uq_utilisateur_email", "email", unique=True),)

    email: Mapped[str] = mapped_column(String(160))
    nom: Mapped[str] = mapped_column(String(160))
    role: Mapped[Role] = mapped_column(colonne_enum(Role))
    actif: Mapped[bool] = mapped_column(default=True)
    mot_de_passe: Mapped[str] = mapped_column(String(200), info={"secret": True})
    doit_changer_mot_de_passe: Mapped[bool] = mapped_column(default=False)
    echecs: Mapped[int] = mapped_column(default=0)
    bloque_jusqua: Mapped[datetime | None]
    derniere_connexion: Mapped[datetime | None]
    totp_secret: Mapped[str | None] = mapped_column(TexteChiffre("utilisateur.totp"))
    totp_actif: Mapped[bool] = mapped_column(default=False)
    totp_dernier_pas: Mapped[int | None]
    liste_agences: Mapped[list[Agence]] = relationship(
        secondary=utilisateur_agence, lazy="selectin", order_by=Agence.code
    )

    @property
    def agences(self) -> list[UUID]:
        return [a.id for a in self.liste_agences]

    @property
    def double_authentification(self) -> bool:
        return self.totp_actif


class SessionUtilisateur(Base):
    __tablename__ = "session_utilisateur"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    utilisateur_id: Mapped[UUID] = mapped_column(ForeignKey("utilisateur.id"), index=True)
    acces: Mapped[str] = mapped_column(String(64), unique=True)
    acces_expire_le: Mapped[datetime]
    renouvellement: Mapped[str] = mapped_column(String(64), unique=True)
    # Reconnaît un jeton déjà utilisé, signe possible d'un vol.
    renouvellement_precedent: Mapped[str | None] = mapped_column(String(64), index=True)
    ouverte_le: Mapped[datetime] = mapped_column(default=maintenant)
    expire_le: Mapped[datetime]
    revoquee_le: Mapped[datetime | None]
    utilisateur: Mapped[Utilisateur] = relationship(lazy="joined")
