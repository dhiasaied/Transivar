"""Un compte fictif par rôle."""

from sqlalchemy import select
from sqlalchemy.orm import Session
from transivar_shared.acces import Role

from transivar_server.modules.acces.modeles import Utilisateur
from transivar_server.modules.agences.modeles import Agence
from transivar_server.noyau.securite import hacher

COMPTES = (
    ("admin@demo.tn", "Amira Demo", Role.ADMINISTRATEUR, ()),
    ("agent@demo.tn", "Hatem Demo", Role.AGENT, ("TUN", "RAD")),
    ("declarant@demo.tn", "Sonia Demo", Role.DECLARANT, ("TUN", "RAD")),
    ("comptable@demo.tn", "Nizar Demo", Role.COMPTABLE, ("TUN", "RAD", "SFX")),
    ("consultation@demo.tn", "Rim Demo", Role.CONSULTATION, ("SFX",)),
)


def creer_comptes(session: Session, mot_de_passe: str) -> int:
    presents = set(session.scalars(select(Utilisateur.email)))
    agences = {a.code: a for a in session.scalars(select(Agence))}
    nouveaux = [
        Utilisateur(
            email=email,
            nom=nom,
            role=role,
            mot_de_passe=hacher(mot_de_passe),
            liste_agences=[agences[c] for c in codes],
        )
        for email, nom, role, codes in COMPTES
        if email not in presents
    ]
    session.add_all(nouveaux)
    return len(nouveaux)
