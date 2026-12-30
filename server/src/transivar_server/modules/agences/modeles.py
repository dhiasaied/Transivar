"""Agences de la société de transit."""

from sqlalchemy import CheckConstraint, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from transivar_server.noyau.modeles import Base, EntiteSynchronisee


class Agence(EntiteSynchronisee, Base):
    __tablename__ = "agence"
    __table_args__ = (
        CheckConstraint("code ~ '^[A-Z0-9]{2,10}$'", name="code_format"),
        # Le code d'une agence supprimée peut être réutilisé.
        Index(
            "uq_agence_code_active",
            "code",
            unique=True,
            postgresql_where=text("supprime_le IS NULL"),
        ),
    )

    code: Mapped[str] = mapped_column(String(10))
    nom: Mapped[str] = mapped_column(String(120))
    ville: Mapped[str] = mapped_column(String(80))
