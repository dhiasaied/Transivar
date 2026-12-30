"""Jeux de règles douanières."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from transivar_server.noyau.modeles import Base, EntiteSynchronisee


class JeuRegles(EntiteSynchronisee, Base):
    """Le contenu est enregistré d'un bloc : une version publiée reste telle quelle."""

    __tablename__ = "jeu_regles"
    __table_args__ = (UniqueConstraint("pays", "numero"),)

    pays: Mapped[str] = mapped_column(String(2))
    numero: Mapped[int]
    libelle: Mapped[str] = mapped_column(String(160))
    debut: Mapped[date]
    publie_le: Mapped[datetime | None]
    contenu: Mapped[dict[str, Any]] = mapped_column(JSONB)
