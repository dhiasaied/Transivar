"""Tiers fictifs."""

from sqlalchemy import select
from sqlalchemy.orm import Session
from transivar_shared.tiers import TiersSaisie

from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.modules.tiers.service import enregistrer

TIERS = (
    {
        "raison_sociale": "Textiles du Golfe (démo)",
        "est_client": True,
        "adresse": "12 rue de la Démo",
        "ville": "Sfax",
        "matricule_fiscal": "1000001A/A/M/000",
        "contact_nom": "Leïla Démo",
    },
    {
        "raison_sociale": "Mécanique Atlas (démo)",
        "est_client": True,
        "adresse": "4 avenue des Essais",
        "ville": "Ben Arous",
        "matricule_fiscal": "1000002B/A/M/000",
    },
    {
        "raison_sociale": "Association Horizon (démo)",
        "est_client": True,
        "adresse": "3 place de l'Exemple",
        "ville": "Tunis",
        "assujetti_tva": False,
    },
    {
        "raison_sociale": "Oliveraies Zitouna (démo)",
        "est_client": True,
        "adresse": "8 rue du Modèle",
        "ville": "Sousse",
        "matricule_fiscal": "1000003C/A/M/000",
    },
    {
        "raison_sociale": "Officine Lombarde (démo)",
        "est_fournisseur": True,
        "pays": "IT",
        "ville": "Milano",
    },
    {
        "raison_sociale": "Ningbo Textile Demo Co.",
        "est_fournisseur": True,
        "pays": "CN",
        "ville": "Ningbo",
    },
    {
        "raison_sociale": "Épicerie Rhône (démo)",
        "est_fournisseur": True,
        "pays": "FR",
        "ville": "Lyon",
    },
    {
        "raison_sociale": "Compagnie Maritime Démo",
        "est_transporteur": True,
        "pays": "FR",
        "ville": "Marseille",
    },
    {"raison_sociale": "Fret Aérien Démo", "est_transporteur": True, "ville": "Tunis"},
    {"raison_sociale": "Transports Routiers Démo", "est_transporteur": True, "ville": "Radès"},
)


def creer_tiers(session: Session) -> int:
    presents = set(session.scalars(select(Tiers.raison_sociale)))
    nouveaux = [t for t in TIERS if t["raison_sociale"] not in presents]
    for tiers in nouveaux:
        enregistrer(session, Tiers(), TiersSaisie.model_validate(tiers))
    return len(nouveaux)
