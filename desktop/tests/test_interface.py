import threading
from datetime import UTC, datetime
from typing import ClassVar
from uuid import uuid4

import pytest
from PySide6.QtCore import QSettings, QThread
from transivar_desktop import theme
from transivar_desktop.noyau.client_api import ErreurApi, ServeurInjoignable
from transivar_desktop.noyau.preferences import Preferences
from transivar_desktop.noyau.surveillance import Situation, Surveillance
from transivar_desktop.noyau.taches import Executant
from transivar_desktop.vues.fenetre_principale import FenetrePrincipale
from transivar_shared import VERSION_API
from transivar_shared.acces import Profil, Role
from transivar_shared.commun import Page
from transivar_shared.echeances import CompteAlertes, TableauBord
from transivar_shared.extraction import CompteAnalyses, ReglageLecture
from transivar_shared.facturation import CompteFactures
from transivar_shared.risques import CompteRisques
from transivar_shared.supervision import CompteAnomalies, Supervision
from transivar_shared.systeme import EtatBase, EtatServeur, EtatStructure

ETAT = EtatServeur(
    version="0.1.0",
    version_api=VERSION_API,
    heure_serveur=datetime.now(UTC),
    base=EtatBase.DISPONIBLE,
    structure=EtatStructure.A_JOUR,
)


PROFIL = Profil(
    id=uuid4(),
    nom="Rim",
    email="rim@test.tn",
    role=Role.CONSULTATION,
    agences=[],
    doit_changer_mot_de_passe=False,
    double_authentification=False,
)


class FauxClient:
    """Répond selon l'adresse ; une fonction peut retarder ou faire échouer la réponse."""

    reponses: ClassVar[dict] = {}

    def __init__(self, adresse):
        self.adresse = adresse

    def deconnecter(self):
        pass

    def lire(self, chemin, modele, **parametres):
        if modele is CompteAlertes:
            return CompteAlertes(depassees=2, proches=1, sans_responsable=0)
        if modele is CompteAnalyses:
            return CompteAnalyses(a_verifier=4)
        if modele is CompteRisques:
            return CompteRisques(eleves=3, moyens=1, faibles=0)
        if modele is CompteFactures:
            return CompteFactures(en_retard=2, montant_en_retard=30, a_encaisser=50, a_rembourser=0)
        if modele is CompteAnomalies:
            return CompteAnomalies(anomalies=1)
        if chemin == "/administration/facturation":
            return None
        if modele in (TableauBord, ReglageLecture, Supervision):
            raise ServeurInjoignable("Injoignable.")
        return [] if chemin == "/agences" else Page(elements=[], total=0, page=1, taille=50)

    def lire_etat(self):
        reponse = self.reponses.get(self.adresse, ETAT)
        if callable(reponse):
            reponse = reponse()
        if isinstance(reponse, Exception):
            raise reponse
        return reponse


@pytest.fixture
def poste(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(FauxClient, "reponses", {})
    preferences = Preferences(QSettings(str(tmp_path / "t.ini"), QSettings.Format.IniFormat))
    executant = Executant()
    surveillance = Surveillance(preferences.adresse_serveur, executant, FauxClient)
    fenetre = FenetrePrincipale(preferences, surveillance, executant, FauxClient)
    qtbot.addWidget(fenetre)
    fenetre.show()
    fenetre.ouvrir_espace(PROFIL)
    yield fenetre, surveillance, preferences
    surveillance.arreter()
    executant.terminer()


def controler(qtbot, surveillance):
    with qtbot.waitSignal(surveillance.constat_change):
        surveillance.controler()


def test_fenetre_affiche_le_nom_et_le_serveur_pret(qtbot, poste):
    fenetre, surveillance, _ = poste
    assert fenetre.windowTitle() == "Transivar"
    controler(qtbot, surveillance)
    assert fenetre.espace.resume.text() == "Tout fonctionne"
    assert fenetre.espace.vue_etat.base.valeur.text() == "Disponible"
    assert fenetre.espace.vue_etat.structure.pastille.couleur == theme.VERT


def test_hors_ligne_puis_retour(qtbot, poste):
    fenetre, surveillance, _ = poste
    FauxClient.reponses[surveillance.adresse] = ServeurInjoignable("Injoignable.")
    controler(qtbot, surveillance)
    assert surveillance.constat.situation is Situation.HORS_LIGNE
    assert fenetre.espace.vue_etat.base.valeur.text() == "Non vérifiée"
    FauxClient.reponses.clear()
    controler(qtbot, surveillance)
    assert surveillance.constat.situation is Situation.PRET


def test_code_de_suivi_affiche(qtbot, poste):
    fenetre, surveillance, _ = poste
    FauxClient.reponses[surveillance.adresse] = ErreurApi("Panne.", "ABC123")
    controler(qtbot, surveillance)
    assert "ABC123" in fenetre.espace.vue_etat.conseil.text()


def test_erreur_imprevue_ne_bloque_pas_la_surveillance(qtbot, poste):
    _, surveillance, _ = poste
    FauxClient.reponses[surveillance.adresse] = RuntimeError("bogue")
    controler(qtbot, surveillance)
    assert surveillance.constat.situation is Situation.LIMITE
    FauxClient.reponses.clear()
    controler(qtbot, surveillance)
    assert surveillance.constat.situation is Situation.PRET


def test_reponse_tardive_ancienne_adresse_ignoree(qtbot, poste):
    _, surveillance, _ = poste
    porte = threading.Event()

    def lente():
        porte.wait(5)
        return ServeurInjoignable("ancienne adresse")

    FauxClient.reponses[surveillance.adresse] = lente
    surveillance.controler()
    surveillance.changer_adresse("https://nouveau.tn")
    qtbot.waitUntil(lambda: surveillance.constat.situation is Situation.PRET)
    porte.set()
    qtbot.waitUntil(lambda: not surveillance._executant._en_cours)
    assert surveillance.constat.situation is Situation.PRET


def test_resultat_livre_dans_le_fil_de_l_interface(qtbot, qapp):
    executant, fils = Executant(), []
    executant.lancer(lambda: 1, lambda _: fils.append(QThread.currentThread()), fils.append)
    qtbot.waitUntil(lambda: bool(fils))
    assert fils[0] is qapp.thread()


def test_adresse_non_protegee_refusee(poste):
    fenetre, _, preferences = poste
    avant = preferences.adresse_serveur
    fenetre.vue_adresse.champ.setText("http://serveur.tn")
    fenetre.vue_adresse.bouton_enregistrer.click()
    assert "https://" in fenetre.vue_adresse.message.text()
    assert preferences.adresse_serveur == avant


def test_adresse_enregistree_et_controlee(qtbot, poste):
    fenetre, surveillance, preferences = poste
    fenetre.vue_adresse.champ.setText("serveur.tn")
    fenetre.vue_adresse.bouton_enregistrer.click()
    assert preferences.adresse_serveur == surveillance.adresse == "https://serveur.tn"
    qtbot.waitUntil(lambda: surveillance.constat.situation is Situation.PRET)


def test_essai_adresse_ne_l_enregistre_pas(qtbot, poste):
    fenetre, _, preferences = poste
    avant, vue = preferences.adresse_serveur, fenetre.vue_adresse
    vue.champ.setText("https://essai.tn")
    vue.bouton_tester.click()
    qtbot.waitUntil(vue.bouton_tester.isEnabled)
    assert vue.message.text() == "Le serveur répond correctement."
    FauxClient.reponses["https://essai.tn"] = ServeurInjoignable("Injoignable.")
    vue.bouton_tester.click()
    qtbot.waitUntil(vue.bouton_tester.isEnabled)
    assert vue.message.text() == "Injoignable."
    assert preferences.adresse_serveur == avant


def test_menu_selon_le_role(poste):
    fenetre, *_ = poste
    titres = {b.text() for b in fenetre.espace.groupe.buttons()}
    assert "Mon compte" in titres
    assert not titres & {"Utilisateurs", "Agences", "Journal d'audit"}
    fenetre.ouvrir_espace(PROFIL.model_copy(update={"role": Role.ADMINISTRATEUR}))
    titres = {b.text() for b in fenetre.espace.groupe.buttons()}
    assert {"Utilisateurs", "Agences", "Journal d'audit", "Lecture et IA"} <= titres


def test_donnees_a_verifier_dans_le_menu(poste, qtbot):
    fenetre, *_ = poste
    assert not any("vérifier" in b.text() for b in fenetre.espace.groupe.buttons())
    fenetre.ouvrir_espace(PROFIL.model_copy(update={"role": Role.DECLARANT}))
    boutons = fenetre.espace.groupe.buttons()
    qtbot.waitUntil(lambda: any(b.text() == "Données à vérifier (4)" for b in boutons))


def test_alertes_dans_le_menu(poste, qtbot):
    fenetre, *_ = poste
    boutons = fenetre.espace.groupe.buttons()
    qtbot.waitUntil(lambda: any(b.text() == "Échéances (3)" for b in boutons))
    qtbot.waitUntil(lambda: any(b.text() == "Risques de retard (3)" for b in boutons))
    assert fenetre.espace.aller("Échéances") is fenetre.espace.ecrans.currentWidget()
    fenetre.contexte.ecran_demande.emit("Rapports")
    assert fenetre.espace.aller("Rapports") is fenetre.espace.ecrans.currentWidget()


def test_factures_en_retard_pour_le_comptable(poste, qtbot):
    fenetre, *_ = poste
    fenetre.ouvrir_espace(PROFIL.model_copy(update={"role": Role.COMPTABLE}))
    boutons = fenetre.espace.groupe.buttons()
    qtbot.waitUntil(lambda: any(b.text() == "Factures (2)" for b in boutons))
    # Les totaux arrivent d'un autre fil d'exécution que celui de l'écran.
    vue = fenetre.espace.aller("Factures")
    qtbot.waitUntil(lambda: "30,000 TND en retard (2 factures)" in vue.resume.text())


def test_deconnexion_ramene_a_l_ecran_de_connexion(poste):
    fenetre, *_ = poste
    fenetre.deconnecter()
    assert fenetre.racine.currentWidget() is fenetre.vue_connexion
    assert fenetre.espace is None
