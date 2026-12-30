"""Commandes d'administration du serveur."""

import sys
from getpass import getpass

from alembic import command
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from transivar_shared.acces import ChangementMotDePasse, Role, UtilisateurSaisie
from transivar_shared.supervision import Niveau

from transivar_server.config import Environnement, lire_configuration
from transivar_server.modules.acces.demo import creer_comptes
from transivar_server.modules.acces.modeles import Utilisateur
from transivar_server.modules.agences.demo import creer_agences
from transivar_server.modules.declarations.demo import creer_declarations
from transivar_server.modules.documents.demo import creer_documents
from transivar_server.modules.dossiers.demo import creer_dossiers
from transivar_server.modules.echeances.demo import creer_echeances
from transivar_server.modules.extraction import service as extraction  # noqa: F401  (fait lire)
from transivar_server.modules.facturation.demo import creer_factures
from transivar_server.modules.regles.service import installer_regles
from transivar_server.modules.risques import service as risques  # noqa: F401  (fait évaluer)
from transivar_server.modules.risques.demo import creer_risques
from transivar_server.modules.supervision.service import controler as verifier_serveur
from transivar_server.modules.synchronisation import changements  # noqa: F401  (numérote)
from transivar_server.modules.tiers.demo import creer_tiers
from transivar_server.noyau.base import creer_moteur
from transivar_server.noyau.migrations import configuration_alembic
from transivar_server.noyau.securite import hacher


def migrer() -> None:
    """Met la structure de la base à jour."""
    command.upgrade(configuration_alembic(), "head")
    print("Structure de la base à jour.")
    adresse = lire_configuration().base_migration_url
    assert adresse is not None  # noqa: S101
    moteur = create_engine(adresse.get_secret_value())
    with Session(moteur) as session:
        if installer_regles(session):
            print("Règles douanières de départ installées.")
        session.commit()
    moteur.dispose()


def administrateur() -> None:
    """Crée le premier administrateur ; les suivants se créent dans l'application."""
    moteur = creer_moteur(lire_configuration())
    with Session(moteur) as session:
        if session.scalar(select(Utilisateur.id).where(Utilisateur.role == Role.ADMINISTRATEUR)):
            sys.exit("Un administrateur existe déjà.")
        nom, email = input("Nom : "), input("Adresse électronique : ")
        mot_de_passe = getpass("Mot de passe (12 caractères au moins) : ")
        if mot_de_passe != getpass("Confirmez le mot de passe : "):
            sys.exit("Les deux mots de passe sont différents.")
        try:
            donnees = UtilisateurSaisie(nom=nom, email=email, role=Role.ADMINISTRATEUR)
            ChangementMotDePasse(actuel="", nouveau=mot_de_passe)
        except ValidationError:
            sys.exit("Nom, adresse ou mot de passe non valide.")
        session.add(
            Utilisateur(
                nom=donnees.nom,
                email=donnees.email,
                role=donnees.role,
                mot_de_passe=hacher(mot_de_passe),
            )
        )
        session.commit()
    moteur.dispose()
    print("Administrateur créé.")


def demo() -> None:
    """Ajoute les données fictives, jamais en production."""
    configuration = lire_configuration()
    if configuration.environnement is Environnement.PRODUCTION:
        sys.exit("Refusé : les données de démonstration sont interdites en production.")
    moteur = creer_moteur(configuration)
    with Session(moteur) as session:
        ajouts = {"agence(s)": creer_agences(session)}
        session.flush()
        if configuration.demo_mot_de_passe:
            mot_de_passe = configuration.demo_mot_de_passe.get_secret_value()
            ajouts["compte(s)"] = creer_comptes(session, mot_de_passe)
        ajouts["tiers"] = creer_tiers(session)
        session.flush()
        ajouts["dossier(s)"] = creer_dossiers(session)
        session.flush()
        ajouts["document(s)"] = creer_documents(session)
        ajouts["déclaration(s)"] = creer_declarations(session)
        session.flush()
        ajouts["échéance(s)"] = creer_echeances(session)
        ajouts["dossier(s) à risque"] = creer_risques(session)
        ajouts["pièce(s) de facturation"] = creer_factures(session)
        session.commit()
    moteur.dispose()
    print("Données de démonstration :", ", ".join(f"{n} {nom}" for nom, n in ajouts.items()))


def controler() -> None:
    """Affiche les contrôles et sort en erreur s'il faut agir : à lancer depuis un planificateur."""
    moteur = creer_moteur(lire_configuration())
    try:
        with Session(moteur) as session:
            controles = verifier_serveur(session)
    except SQLAlchemyError:
        sys.exit("Base de données injoignable.")
    finally:
        moteur.dispose()
    for controle in controles:
        print(f"[{controle.niveau.libelle}] {controle.intitule} : {controle.constat}")
    if any(c.niveau is Niveau.CRITIQUE for c in controles):
        sys.exit(1)
