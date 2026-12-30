"""Contrôle de l'état du serveur."""

import logging

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from transivar_shared import VERSION, VERSION_API
from transivar_shared.systeme import EtatBase, EtatServeur, EtatStructure

from transivar_server.noyau.migrations import structure_a_jour
from transivar_server.noyau.modeles import maintenant

journal = logging.getLogger("transivar.systeme")


def lire_etat(moteur: Engine) -> EtatServeur:
    base, structure = EtatBase.INDISPONIBLE, EtatStructure.INCONNUE
    try:
        with moteur.connect() as connexion:
            base = EtatBase.DISPONIBLE
            a_jour = structure_a_jour(connexion)
        structure = EtatStructure.A_JOUR if a_jour else EtatStructure.A_MIGRER
    except SQLAlchemyError:
        journal.warning("contrôle de la base en échec", exc_info=True)
    return EtatServeur(
        version=VERSION,
        version_api=VERSION_API,
        heure_serveur=maintenant(),
        base=base,
        structure=structure,
    )
