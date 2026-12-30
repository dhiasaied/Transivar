"""Base PostgreSQL réelle, créée pour la session de tests puis supprimée."""

import base64
import os
from pathlib import Path
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from starlette.testclient import TestClient
from transivar_server.application import creer_application
from transivar_server.commandes import migrer
from transivar_server.config import Configuration, lire_configuration
from transivar_server.modules.acces.modeles import Utilisateur
from transivar_server.modules.agences.modeles import Agence
from transivar_server.noyau.base import creer_moteur
from transivar_server.noyau.modeles import Base
from transivar_server.noyau.securite import hacher
from transivar_shared.acces import Role

ENV = {**dotenv_values(Path(__file__).parents[2] / ".env"), **os.environ}


# Installées par la migration, communes à tous les tests.
TABLES_CONSERVEES = {"jeu_regles", "service_sauvegarde"}
MOT_DE_PASSE = "mot de passe de test"


def vider(connexion):
    # DELETE est bien plus rapide que TRUNCATE sur des tables presque vides.
    connexion.execute(text("ALTER TABLE audit DISABLE TRIGGER USER"))
    for table in reversed(Base.metadata.sorted_tables):
        if table.name not in TABLES_CONSERVEES:
            connexion.execute(table.delete())
    connexion.execute(text("DELETE FROM jeu_regles WHERE numero > 1"))
    connexion.execute(text("ALTER TABLE audit ENABLE TRIGGER USER"))


def _adresse(nom: str, base: str):
    if nom not in ENV:
        pytest.exit("Base de test absente : lancez « uv run python outils/dev.py demarrer ».", 2)
    return make_url(ENV[nom]).set(database=base)


@pytest.fixture(scope="session")
def configuration(tmp_path_factory):
    nom = f"transivar_test_{uuid4().hex[:12]}"
    proprietaire = _adresse("TRANSIVAR_BASE_MIGRATION_URL", nom)
    administration = create_engine(
        proprietaire.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        with administration.connect() as connexion:
            connexion.execute(text(f'CREATE DATABASE "{nom}"'))
            # Base jetable : inutile d'attendre le disque à chaque validation.
            connexion.execute(text(f'ALTER DATABASE "{nom}" SET synchronous_commit = off'))
    except OperationalError:
        pytest.exit("PostgreSQL est arrêté : « uv run python outils/dev.py demarrer ».", 2)

    valeurs = {
        "TRANSIVAR_CLE_MAITRESSE": base64.b64encode(bytes(range(32))).decode(),
        "TRANSIVAR_DOCUMENTS_DOSSIER": str(tmp_path_factory.mktemp("documents")),
        "TRANSIVAR_ECHEANCES_INTERVALLE": "0",
        "TRANSIVAR_EXTRACTION_INTERVALLE": "0",
        "TRANSIVAR_MESURES_INTERVALLE": "0",
        "TRANSIVAR_ENVIRONNEMENT": "test",
        "TRANSIVAR_BASE_MIGRATION_URL": proprietaire.render_as_string(hide_password=False),
        "TRANSIVAR_BASE_URL": _adresse("TRANSIVAR_BASE_URL", nom).render_as_string(
            hide_password=False
        ),
    }
    with pytest.MonkeyPatch.context() as environnement:
        for cle, valeur in valeurs.items():
            environnement.setenv(cle, valeur)
        lire_configuration.cache_clear()
        try:
            migrer()
            yield Configuration()
        finally:
            lire_configuration.cache_clear()
            with administration.connect() as connexion:
                connexion.execute(text(f'DROP DATABASE "{nom}" WITH (FORCE)'))
            administration.dispose()


@pytest.fixture
def moteur(configuration):
    """Compte applicatif, comme en production."""
    moteur = creer_moteur(configuration)
    yield moteur
    moteur.dispose()


@pytest.fixture
def proprietaire(configuration):
    moteur = create_engine(configuration.base_migration_url.get_secret_value())
    yield moteur
    with moteur.begin() as connexion:
        vider(connexion)
    moteur.dispose()


@pytest.fixture
def app(configuration):
    return creer_application(configuration)


@pytest.fixture
def client(app):
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture(scope="session")
def hachage():
    return hacher(MOT_DE_PASSE)


@pytest.fixture
def agences(moteur, proprietaire):
    """Identifiants des agences TUN et SFX."""
    with Session(moteur, expire_on_commit=False) as session:
        liste = [Agence(code=c, nom=c, ville=c) for c in ("TUN", "SFX")]
        session.add_all(liste)
        session.commit()
        return {a.code: a.id for a in liste}


@pytest.fixture
def connecter(app, moteur, agences, hachage):
    """Ouvre une session pour un rôle, par défaut dans l'agence TUN."""
    clients = []

    def ouvrir(role=Role.ADMINISTRATEUR, code="TUN"):
        email = f"{role}.{code}@test.tn".lower()
        with Session(moteur) as session:
            if not session.query(Utilisateur).filter_by(email=email).first():
                admin = role is Role.ADMINISTRATEUR
                liste = [] if admin else [session.get(Agence, agences[code])]
                session.add(
                    Utilisateur(
                        email=email,
                        nom=email,
                        role=role,
                        mot_de_passe=hachage,
                        liste_agences=liste,
                    )
                )
                session.commit()
        client = TestClient(app, base_url="http://testserver/api/v1", raise_server_exceptions=False)
        clients.append(client)
        reponse = client.post("connexion", json={"email": email, "mot_de_passe": MOT_DE_PASSE})
        client.headers["Authorization"] = f"Bearer {reponse.json()['acces']}"
        client.jetons = reponse.json()
        return client

    yield ouvrir
    for client in clients:
        client.close()


@pytest.fixture
def dossier(connecter, agences):
    """Crée un dossier d'import maritime ; les valeurs données remplacent celles d'origine."""

    def creer(**valeurs):
        client = connecter()
        tiers = {"raison_sociale": "Client test", "est_client": True, "est_transporteur": True}
        existants = client.get("tiers", params={"q": "client test"}).json()["elements"]
        client_id = (existants or [client.post("tiers", json=tiers).json()])[0]["id"]
        base = {
            "agence_id": str(agences["TUN"]),
            "sens": "import",
            "mode": "maritime",
            "client_id": client_id,
        }
        reponse = client.post("dossiers", json=base | valeurs)
        assert reponse.status_code == 201, reponse.text
        return reponse.json()

    return creer


@pytest.fixture
def marchandise(connecter):
    def ajouter(dossier_id, **valeurs):
        base = {"designation": "Tissu", "quantite": "100", "valeur": "1000", "code_ngp": "52081100"}
        reponse = connecter().post(f"dossiers/{dossier_id}/marchandises", json=base | valeurs)
        assert reponse.status_code == 201, reponse.text
        return reponse.json()

    return ajouter
