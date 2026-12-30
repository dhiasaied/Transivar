import json
import logging

import pytest
from fastapi import Depends
from pydantic import BaseModel, SecretStr, ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError
from starlette.testclient import TestClient
from transivar_server import commandes
from transivar_server.application import creer_application
from transivar_server.config import Configuration, Environnement
from transivar_server.modules.agences.modeles import Agence
from transivar_server.noyau.base import ouvrir_session
from transivar_server.noyau.erreurs import ErreurMetier
from transivar_server.noyau.journal import FormatJson
from transivar_server.noyau.migrations import revisions_attendues
from transivar_shared import EN_TETE_SUIVI, VERSION, VERSION_API
from transivar_shared.erreurs import CodeErreur, ReponseErreur
from transivar_shared.systeme import EtatServeur

ETAT, PRET = "/api/v1/systeme/etat", "/api/v1/systeme/pret"
Transaction = Depends(ouvrir_session, scope="function")


class Saisie(BaseModel):
    nom: str


def verifier(reponse, statut, code) -> ReponseErreur:
    assert reponse.status_code == statut
    erreur = ReponseErreur.model_validate(reponse.json())
    assert erreur.code is code
    assert erreur.suivi == reponse.headers[EN_TETE_SUIVI]
    return erreur


def test_serveur_pret(client):
    etat = EtatServeur.model_validate(client.get(ETAT).json())
    assert etat.pret
    assert (etat.version, etat.version_api) == (VERSION, VERSION_API)
    assert client.get(PRET).status_code == 204
    assert client.get("/api/v1/systeme/vie").status_code == 204


def test_base_absente_signalee_sans_details(configuration):
    coupee = configuration.model_copy(
        update={
            "base_url": SecretStr("postgresql+psycopg://transivar_app:TresSecret@127.0.0.1:1/x")
        }
    )
    with TestClient(creer_application(coupee), raise_server_exceptions=False) as client:
        reponse = client.get(ETAT)
        assert reponse.json()["base"] == "indisponible"
        assert reponse.json()["structure"] == "inconnue"
        assert "TresSecret" not in reponse.text
        assert client.get(PRET).status_code == 503
        assert client.get("/api/v1/systeme/vie").status_code == 204


def test_structure_ancienne_signalee(client, proprietaire):
    with proprietaire.begin() as connexion:
        connexion.execute(text("UPDATE alembic_version SET version_num = 'ancienne'"))
    try:
        assert client.get(ETAT).json()["structure"] == "a_migrer"
        assert client.get(PRET).status_code == 503
    finally:
        with proprietaire.begin() as connexion:
            (tete,) = revisions_attendues()
            connexion.execute(text("UPDATE alembic_version SET version_num = :t"), {"t": tete})


def test_erreurs_au_format_commun(app, client):
    @app.get("/t/bogue")
    def bogue():
        raise RuntimeError("mot de passe = secret")

    @app.get("/t/metier")
    def metier():
        raise ErreurMetier("Dossier clos.", CodeErreur.REQUETE_REFUSEE, 409)

    @app.get("/t/conflit")
    def conflit():
        raise StaleDataError("version")

    @app.post("/t/saisie")
    def saisie(_: Saisie):
        return None

    interne = client.get("/t/bogue")
    verifier(interne, 500, CodeErreur.INTERNE)
    assert "secret" not in interne.text
    assert verifier(client.get("/t/metier"), 409, CodeErreur.REQUETE_REFUSEE).message == (
        "Dossier clos."
    )
    verifier(client.get("/t/conflit"), 409, CodeErreur.CONFLIT_VERSION)
    verifier(client.get("/absent"), 404, CodeErreur.INTROUVABLE)
    methode = client.delete(ETAT)
    verifier(methode, 405, CodeErreur.REQUETE_REFUSEE)
    assert "GET" in methode.headers["allow"]
    details = verifier(client.post("/t/saisie", json={}), 422, CodeErreur.VALIDATION).details
    assert [(d.champ, d.message) for d in details] == [("nom", "Ce champ est obligatoire.")]


def test_transaction_validee_ou_annulee(app, client, moteur, proprietaire):
    @app.post("/t/agence/{code}")
    def creer(code: str, echouer: bool = False, session: Session = Transaction):
        session.add(Agence(code=code, nom="A", ville="V"))
        session.flush()
        if echouer:
            raise ErreurMetier("Refus.", CodeErreur.REQUETE_REFUSEE)

    @app.post("/t/tardif")
    def tardif(session: Session = Transaction):
        # Refusé par la base à la validation, après la fin de la route.
        session.add(Agence(code="invalide !", nom="A", ville="V"))

    assert client.post("/t/agence/AAA").status_code == 200
    assert client.post("/t/agence/BBB?echouer=true").status_code == 400
    assert client.post("/t/tardif").status_code == 500
    with Session(moteur) as session:
        assert session.scalars(select(Agence.code)).all() == ["AAA"]


def test_documentation_fermee_en_production(configuration):
    production = configuration.model_copy(update={"environnement": Environnement.PRODUCTION})
    with TestClient(creer_application(production)) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_journal_sans_parametres_d_adresse(client, caplog):
    with caplog.at_level(logging.INFO, "transivar.requetes"):
        reponse = client.get(f"{ETAT}?client=Dupont")
    (ligne,) = [r for r in caplog.records if r.name == "transivar.requetes"]
    contenu = json.loads(FormatJson().format(ligne))
    assert contenu["suivi"] == reponse.headers[EN_TETE_SUIVI]
    assert contenu["statut"] == 200
    assert "Dupont" not in json.dumps(contenu)


def test_configuration_refuse_un_autre_pilote():
    with pytest.raises(ValidationError):
        Configuration(base_url=SecretStr("sqlite://"))
    with pytest.raises(ValidationError, match="32 octets"):
        Configuration(cle_maitresse=SecretStr("trop courte"))


def test_demo_interdite_en_production(configuration, monkeypatch):
    monkeypatch.setenv("TRANSIVAR_ENVIRONNEMENT", "production")
    monkeypatch.setattr(commandes, "lire_configuration", Configuration)
    with pytest.raises(SystemExit, match="interdites"):
        commandes.demo()
