"""Contrôles du serveur : ce qui déclenche une alerte, et ce qui n'en déclenche pas."""

import shutil
from collections import namedtuple
from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from transivar_server import commandes
from transivar_server.modules.sauvegardes.modeles import Sauvegarde
from transivar_server.modules.sauvegardes.service import lire_service
from transivar_server.modules.supervision import service
from transivar_server.modules.supervision.mesures import TRANCHES, Compteur, Releve
from transivar_server.modules.supervision.modeles import MesureRequetes
from transivar_server.noyau.modeles import maintenant
from transivar_shared.acces import Role
from transivar_shared.supervision import NatureSauvegarde, Niveau, StatutSauvegarde, Supervision

CHEMIN = "administration/supervision"
BON, ATTENTION, CRITIQUE = Niveau.BON, Niveau.ATTENTION, Niveau.CRITIQUE
COPIE, ESSAI = NatureSauvegarde.COPIE, NatureSauvegarde.VERIFICATION
Disque = namedtuple("Disque", "total used free")


@pytest.fixture(autouse=True)
def session(moteur, proprietaire, monkeypatch):
    monkeypatch.setattr(shutil, "disk_usage", lambda _: Disque(1000 * 2**30, 0, 500 * 2**30))
    with Session(moteur) as session:
        regler(session, vu_le=None, protege_jusqua=None, probleme=None, copie_demandee_le=None)
        regler(session, place_libre=0, place_totale=0)
        yield session


def regler(session, **valeurs):
    etat = lire_service(session)
    for nom, valeur in valeurs.items():
        setattr(etat, nom, valeur)
    session.commit()


def noter(session, nature, age, statut=StatutSauvegarde.REUSSIE, message=None):
    debut = maintenant() - age
    session.add(
        Sauvegarde(nature=nature, statut=statut, nom="x", debut=debut, fin=debut, message=message)
    )
    session.commit()


def controle(session, intitule):
    return next(c for c in service.controler(session) if c.intitule == intitule)


def heures(nombre):
    return timedelta(hours=nombre)


def test_reserve_aux_administrateurs(connecter):
    for role in Role:
        attendu = 200 if role is Role.ADMINISTRATEUR else 403
        client = connecter(role)
        for reponse in (client.get(CHEMIN), client.get(f"{CHEMIN}/compte")):
            assert reponse.status_code == attendu
    assert connecter(Role.COMPTABLE).post(f"{CHEMIN}/copie").status_code == 403


def test_sans_sauvegarde_alerte(session, connecter):
    lue = Supervision.model_validate(connecter().get(CHEMIN).json())
    niveaux = {c.intitule: c.niveau for c in lue.controles}
    assert niveaux["Copie complète"] is CRITIQUE
    assert niveaux["Archivage continu"] is CRITIQUE
    assert niveaux["Base de données"] is BON
    assert connecter().get(f"{CHEMIN}/compte").json() == {"anomalies": lue.anomalies}


@pytest.mark.parametrize(("age", "niveau"), [(3, BON), (30, ATTENTION), (60, CRITIQUE)])
def test_age_de_la_copie(session, age, niveau):
    noter(session, COPIE, heures(age))
    assert controle(session, "Copie complète").niveau is niveau


def test_echec_recent_signale_malgre_une_copie_valable(session):
    noter(session, COPIE, heures(20))
    noter(session, COPIE, heures(1), StatutSauvegarde.ECHOUEE, "Disque plein.")
    lu = controle(session, "Copie complète")
    assert lu.niveau is ATTENTION
    assert "Disque plein." in lu.constat


@pytest.mark.parametrize(("minutes", "niveau"), [(4, BON), (20, ATTENTION), (90, CRITIQUE)])
def test_retard_de_l_archivage(session, minutes, niveau):
    instant = maintenant() - timedelta(minutes=minutes)
    regler(session, vu_le=instant, protege_jusqua=instant)
    assert controle(session, "Archivage continu").niveau is niveau


def test_essai_de_restauration(session):
    assert controle(session, "Essai de restauration").niveau is ATTENTION
    noter(session, ESSAI, heures(24 * 12))
    assert controle(session, "Essai de restauration").niveau is ATTENTION
    noter(session, ESSAI, heures(5))
    assert controle(session, "Essai de restauration").niveau is BON
    noter(session, ESSAI, heures(1), StatutSauvegarde.ECHOUEE, "Copie abîmée.")
    assert controle(session, "Essai de restauration").niveau is CRITIQUE


@pytest.mark.parametrize(("libre", "niveau"), [(500, BON), (100, ATTENTION), (10, CRITIQUE)])
def test_place_sur_les_disques(session, monkeypatch, libre, niveau):
    monkeypatch.setattr(shutil, "disk_usage", lambda _: Disque(1000 * 2**30, 0, libre * 2**30))
    regler(session, place_libre=libre, place_totale=1000)
    assert controle(session, "Disque des documents").niveau is niveau
    assert controle(session, "Disque des sauvegardes").niveau is niveau


def mesurer(moteur, *requetes):
    compteur = Compteur()
    for statut, duree in requetes:
        compteur.noter("/api/v1/dossiers", statut, duree)
    Releve(moteur, compteur, 0).passer()


def test_mesures_additionnees(session, moteur, monkeypatch):
    fixe = maintenant()
    monkeypatch.setattr("transivar_server.modules.supervision.mesures.maintenant", lambda: fixe)
    mesurer(moteur, (200, 10), (500, 40))
    mesurer(moteur, (200, 50), (404, 60), (200, 99_999))
    ligne = session.scalars(select(MesureRequetes)).one()
    assert (ligne.nombre, ligne.erreurs) == (5, 1)
    assert ligne.durees == [3, 1, *[0] * (len(TRANCHES) - 2), 1]


def test_reponses_lentes_ou_en_erreur(session, moteur):
    assert controle(session, "Réponses du serveur").niveau is BON
    mesurer(moteur, *[(200, 80)] * 100)
    lu = controle(session, "Réponses du serveur")
    assert lu.niveau is BON
    assert "95 % en moins de 0,1 s, aucune erreur" in lu.constat
    mesurer(moteur, *[(200, 1500)] * 50)
    assert controle(session, "Réponses du serveur").niveau is ATTENTION
    mesurer(moteur, *[(500, 10)] * 50)
    assert controle(session, "Réponses du serveur").niveau is CRITIQUE


def test_une_seule_erreur_la_nuit_n_alerte_pas(session, moteur):
    mesurer(moteur, (500, 6000))
    assert controle(session, "Réponses du serveur").niveau is BON


def test_mesures_gardees_si_la_base_est_absente(moteur, proprietaire, session):
    compteur = Compteur()
    compteur.noter("/api/v1/dossiers", 200, 10)
    with proprietaire.begin() as connexion:
        connexion.execute(text("REVOKE INSERT ON mesure_requetes FROM transivar_app"))
    try:
        with pytest.raises(Exception, match="permission denied"):
            Releve(moteur, compteur, 0).passer()
    finally:
        with proprietaire.begin() as connexion:
            connexion.execute(text("GRANT INSERT ON mesure_requetes TO transivar_app"))
    Releve(moteur, compteur, 0).passer()
    assert session.scalar(select(MesureRequetes.nombre)) == 1


def test_api_mesure_ses_requetes(app, connecter):
    # Les contrôles de santé ne comptent pas.
    client = connecter()
    client.get("systeme/etat")
    client.get("dossiers")
    compteur = next(m.kwargs["mesurer"] for m in app.user_middleware if "mesurer" in m.kwargs)
    minutes = compteur.__self__.retirer()
    assert sum(m.nombre for m in minutes.values()) == 2


def test_demande_de_copie_une_seule_fois(session, connecter):
    client = connecter()
    assert client.post(f"{CHEMIN}/copie").json()["copie_demandee"] is True
    session.expire_all()
    demande = lire_service(session).copie_demandee_le
    assert client.post(f"{CHEMIN}/copie").json()["copie_demandee"] is True
    session.expire_all()
    assert lire_service(session).copie_demandee_le == demande
    actions = [a["action"] for a in client.get("audit").json()["elements"]]
    assert actions.count("demande_copie") == 1
    session.add(Sauvegarde(nature=COPIE, nom=""))
    session.commit()
    assert client.get(CHEMIN).json()["copie_demandee"] is False


def test_commande_de_controle(session, capsys):
    with pytest.raises(SystemExit) as sortie:
        commandes.controler()
    assert sortie.value.code == 1
    assert "[À traiter] Copie complète" in capsys.readouterr().out
    noter(session, COPIE, heures(1))
    noter(session, ESSAI, heures(1))
    regler(session, vu_le=maintenant(), protege_jusqua=maintenant())
    commandes.controler()
