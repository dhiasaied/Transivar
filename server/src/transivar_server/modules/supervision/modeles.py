"""Mesures du serveur, gardées un mois."""

from datetime import datetime

from sqlalchemy import Integer, String
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from transivar_server.noyau.modeles import Base


class MesureRequetes(Base):
    """Requêtes reçues en une minute par une copie de l'API."""

    __tablename__ = "mesure_requetes"

    minute: Mapped[datetime] = mapped_column(primary_key=True)
    instance: Mapped[str] = mapped_column(String(80), primary_key=True)
    nombre: Mapped[int]
    erreurs: Mapped[int]
    # Nombre de requêtes par tranche de durée, dans l'ordre de ``mesures.TRANCHES``.
    durees: Mapped[list[int]] = mapped_column(ARRAY(Integer))
