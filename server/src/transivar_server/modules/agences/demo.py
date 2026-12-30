"""Agences fictives de démonstration."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from transivar_server.modules.agences.modeles import Agence

AGENCES = (
    ("TUN", "Agence de Tunis (démo)", "Tunis"),
    ("RAD", "Agence de Radès (démo)", "Radès"),
    ("SFX", "Agence de Sfax (démo)", "Sfax"),
)


def creer_agences(session: Session) -> int:
    """Ajoute les agences absentes et renvoie leur nombre."""
    presentes = set(session.scalars(select(Agence.code).where(Agence.supprime_le.is_(None))))
    nouvelles = [
        Agence(code=code, nom=nom, ville=ville)
        for code, nom, ville in AGENCES
        if code not in presentes
    ]
    session.add_all(nouvelles)
    return len(nouvelles)
