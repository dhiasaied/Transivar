"""Documents des dossiers et leurs versions."""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from transivar_server.noyau.modeles import Base, EntiteSynchronisee, maintenant


class VersionDocument(Base):
    """Un fichier déposé. Une version n'est jamais remplacée."""

    __tablename__ = "document_version"
    __table_args__ = (UniqueConstraint("document_id", "numero"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(ForeignKey("document.id"))
    numero: Mapped[int]
    nom_fichier: Mapped[str] = mapped_column(String(200))
    mime: Mapped[str] = mapped_column(String(120))
    taille: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    auteur: Mapped[str] = mapped_column(String(160))
    depose_le: Mapped[datetime] = mapped_column(default=maintenant)


class Document(EntiteSynchronisee, Base):
    __tablename__ = "document"

    dossier_id: Mapped[UUID] = mapped_column(ForeignKey("dossier.id"), index=True)
    type: Mapped[str] = mapped_column(String(30))
    libelle: Mapped[str] = mapped_column(String(160))
    reference: Mapped[str | None] = mapped_column(String(60))
    date_document: Mapped[date | None]
    expire_le: Mapped[date | None]
    remarque: Mapped[str | None]

    versions: Mapped[list[VersionDocument]] = relationship(
        order_by=VersionDocument.numero.desc(), lazy="selectin"
    )
