from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from PySide6.QtCore import QSettings
from transivar_desktop.noyau.client_api import (
    ClientApi,
    ErreurApi,
    ServeurInjoignable,
    SessionExpiree,
)
from transivar_desktop.noyau.controle import controler
from transivar_desktop.noyau.formats import lire_jour, lire_nombre, nombre, quantite
from transivar_desktop.noyau.preferences import (
    ADRESSE_PAR_DEFAUT,
    AdresseInvalide,
    Preferences,
    normaliser_adresse,
)
from transivar_desktop.noyau.protection import ProtectionIndisponible
from transivar_desktop.noyau.surveillance import Situation, interpreter
from transivar_shared import VERSION_API
from transivar_shared.acces import AgenceLecture, DemandeConnexion, Jetons, Profil, Role
from transivar_shared.systeme import EtatBase, EtatServeur, EtatStructure


def etat(**changements) -> EtatServeur:
    return EtatServeur(
        **{
            "version": "0.1.0",
            "version_api": VERSION_API,
            "heure_serveur": datetime.now(UTC),
            "base": EtatBase.DISPONIBLE,
            "structure": EtatStructure.A_JOUR,
        }
        | changements
    )


def client(repondre) -> ClientApi:
    return ClientApi("https://serveur.test", httpx.MockTransport(repondre))


@pytest.mark.parametrize(
    ("saisie", "attendu"),
    [
        (" https://transivar.exemple.tn/ ", "https://transivar.exemple.tn"),
        ("transivar.exemple.tn", "https://transivar.exemple.tn"),
        ("http://127.0.0.1:8010", "http://127.0.0.1:8010"),
        ("http://localhost:8010", "http://localhost:8010"),
        ("http://[::1]:8010", "http://[::1]:8010"),
    ],
)
def test_adresse_acceptee(saisie, attendu):
    assert normaliser_adresse(saisie) == attendu


@pytest.mark.parametrize(
    "saisie",
    [
        "",
        "http://transivar.exemple.tn",
        "http://127.0.0.1.exemple.tn",
        "http://localhost.exemple.tn",
        "https://nom:secret@exemple.tn",
        "ftp://exemple.tn",
        "https://exemple.tn:abc",
        "https://exemple.tn/chemin",
        "https://exemple .tn",
        "https://",
    ],
)
def test_adresse_refusee(saisie):
    with pytest.raises(AdresseInvalide):
        normaliser_adresse(saisie)


def test_preferences_conservees_et_reparees(tmp_path):
    fichier = str(tmp_path / "t.ini")
    Preferences(QSettings(fichier, QSettings.Format.IniFormat)).adresse_serveur = "exemple.tn"
    relues = QSettings(fichier, QSettings.Format.IniFormat)
    assert Preferences(relues).adresse_serveur == "https://exemple.tn"
    relues.setValue("serveur/adresse", "http://pirate.tn")
    assert Preferences(relues).adresse_serveur == ADRESSE_PAR_DEFAUT


def test_adresse_choisie_a_l_installation(tmp_path, monkeypatch):
    preferences = Preferences(QSettings(str(tmp_path / "t.ini"), QSettings.Format.IniFormat))
    fichier = tmp_path / "serveur.txt"
    fichier.write_text("https://installe.tn\r\n", encoding="utf-8")
    monkeypatch.setattr("sys.executable", str(tmp_path / "Transivar.exe"))
    assert preferences.adresse_serveur == ADRESSE_PAR_DEFAUT
    monkeypatch.setattr("sys.frozen", True, raising=False)
    assert preferences.adresse_serveur == "https://installe.tn"
    fichier.write_text("http://pirate.tn", encoding="utf-8")
    assert preferences.adresse_serveur == ADRESSE_PAR_DEFAUT
    preferences.adresse_serveur = "https://choisi.tn"
    assert preferences.adresse_serveur == "https://choisi.tn"


def test_controle_du_poste(qapp, tmp_path, monkeypatch):
    rapport = tmp_path / "rapport.txt"
    adresse = "transivar_desktop.noyau.controle.Preferences"
    monkeypatch.setattr(adresse, lambda: SimpleNamespace(adresse_serveur="http://127.0.0.1:9"))
    assert controler(rapport) == 0
    texte = rapport.read_text(encoding="utf-8")
    assert "[OK] Copie locale chiffrée" in texte
    # Un serveur absent n'est pas un défaut du poste.
    assert "[À VOIR] Serveur" in texte

    def refuser(*_):
        raise ProtectionIndisponible("Refus")

    monkeypatch.setattr("transivar_desktop.noyau.copie.proteger", refuser)
    assert controler(rapport) == 1
    assert "[DÉFAUT] Copie locale chiffrée : Refus" in rapport.read_text(encoding="utf-8")


def test_client_lit_etat():
    attendu = etat()
    recu = client(lambda r: httpx.Response(200, content=attendu.model_dump_json()))
    assert recu.lire_etat() == attendu


def test_client_transmet_message_et_suivi():
    corps = {"code": "interne", "message": "Panne claire", "suivi": "ABC123"}
    with pytest.raises(ErreurApi, match="Panne claire") as info:
        client(lambda r: httpx.Response(500, json=corps)).lire_etat()
    assert info.value.suivi == "ABC123"


@pytest.mark.parametrize("statut", [200, 502])
def test_client_supporte_une_reponse_etrangere(statut):
    with pytest.raises(ErreurApi):
        client(lambda r: httpx.Response(statut, text="<html>")).lire_etat()


@pytest.mark.parametrize("genre", [httpx.ConnectError, httpx.ReadTimeout, httpx.ReadError])
def test_client_signale_absence_de_reseau(genre):
    def echouer(requete):
        raise genre("panne", request=requete)

    with pytest.raises(ServeurInjoignable):
        client(echouer).lire_etat()


@pytest.mark.parametrize(
    ("changements", "situation", "extrait"),
    [
        ({}, Situation.PRET, "fonctionne"),
        ({"base": EtatBase.INDISPONIBLE}, Situation.LIMITE, "indisponible"),
        ({"structure": EtatStructure.A_MIGRER}, Situation.LIMITE, "Mise à jour"),
        ({"version_api": VERSION_API + 1}, Situation.LIMITE, "incompatibles"),
    ],
)
def test_interpretation(changements, situation, extrait):
    constat = interpreter(etat(**changements))
    assert constat.situation is situation
    assert extrait in constat.titre


def test_versions_incompatibles_designent_le_bon_cote():
    assert "ce poste" in interpreter(etat(version_api=VERSION_API + 1)).conseil
    assert "le serveur" in interpreter(etat(version_api=VERSION_API - 1)).conseil


def reponse(modele, statut=200):
    return httpx.Response(statut, content=modele.model_dump_json())


def test_acces_renouvele_une_seule_fois_pour_plusieurs_appels():
    profil = Profil(
        id=uuid4(),
        nom="A",
        email="a@b.tn",
        role=Role.AGENT,
        agences=[],
        doit_changer_mot_de_passe=False,
        double_authentification=False,
    )
    refus = {"code": "non_authentifie", "message": "Expirée", "suivi": "X"}
    renouvellements = []

    def repondre(requete):
        chemin = requete.url.path
        if chemin.endswith("/connexion"):
            return reponse(Jetons(acces="a1", renouvellement="r1", profil=profil))
        if chemin.endswith("/renouveler"):
            renouvellements.append(requete.content)
            return reponse(Jetons(acces="a2", renouvellement="r2", profil=profil))
        if requete.headers["Authorization"] != "Bearer a2":
            return httpx.Response(401, json=refus)
        return httpx.Response(200, json=[])

    api = client(repondre)
    with pytest.raises(SessionExpiree):
        api.lire("/agences", list[AgenceLecture])
    api.connecter(DemandeConnexion(email="a@b.tn", mot_de_passe="x"))
    with ThreadPoolExecutor(5) as bassin:
        taches = [bassin.submit(api.lire, "/agences", list[AgenceLecture]) for _ in range(5)]
        assert [t.result() for t in taches] == [[]] * 5
    assert len(renouvellements) == 1


@pytest.mark.parametrize(
    ("saisie", "attendu"),
    [("05/03/2026", "2026-03-05"), ("5/3/26", "2026-03-05"), ("31/02/2026", "31/02/2026")],
)
def test_lecture_des_dates(saisie, attendu):
    assert lire_jour(saisie) == attendu


def test_nombres_a_la_francaise():
    assert nombre(Decimal("1234567.5")) == "1\u202f234\u202f567,500"
    assert quantite(Decimal("120.000")) == "120"
    assert lire_nombre("1\u202f234,5") == "1234.5"
