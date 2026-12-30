"""Écrans du travail sans connexion, sur une vraie copie locale chiffrée."""

import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs
from uuid import uuid4

import httpx
import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QLabel, QPushButton
from test_ecrans import Direct, dialogue, modele_dossier, profil
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.copie import Bilan, CopieLocale
from transivar_desktop.noyau.hors_ligne import ClientPoste, analyser
from transivar_desktop.noyau.protection import ProtectionIndisponible, proteger, rendre
from transivar_desktop.noyau.surveillance import PREMIER_CONSTAT, Constat, Situation
from transivar_desktop.noyau.synchronisation import Synchronisation
from transivar_desktop.vues import synchronisation as ecran
from transivar_desktop.vues.dossier import VueDossier
from transivar_desktop.vues.dossiers import VueDossiers
from transivar_desktop.vues.fenetre_principale import Espace
from transivar_desktop.vues.risques import DetailRisque
from transivar_desktop.vues.synchronisation import (
    LIBELLES,
    Bandeau,
    DialogueConflit,
    VueSynchronisation,
    accorder,
)
from transivar_desktop.vues.tiers import VueTiers
from transivar_shared.acces import Role
from transivar_shared.documents import DocumentsDossier
from transivar_shared.risques import CodeFacteur, FacteurLecture, RisqueLecture
from transivar_shared.synchronisation import (
    ChampEnConflit,
    Changements,
    Objet,
    PaquetDossier,
    ResultatOperation,
)
from transivar_shared.tiers import TiersLecture

MAINTENANT = datetime.now(UTC)


class FausseSurveillance(QObject):
    constat_change = Signal(object)
    controle_en_cours = Signal(bool)

    def __init__(self):
        super().__init__()
        self.constat, self.adresse = PREMIER_CONSTAT, "http://127.0.0.1:1"

    def controler(self):
        self.constat_change.emit(self.constat)

    def passer(self, situation):
        self.constat = Constat(situation, "", "")
        self.constat_change.emit(self.constat)


RISQUE = RisqueLecture(
    score=30,
    facteurs=[
        FacteurLecture(
            code=CodeFacteur.DECLARATION, poids=30, cause="Rien de déposé.", action="Déposer."
        )
    ],
)


class ServeurHttp:
    """Répond aux seules adresses de la synchronisation ; coupé, il ne répond pas."""

    def __init__(self, lot):
        self.lot, self.coupe, self.recues, self.reponses = lot, False, [], []

    def __call__(self, requete):
        if self.coupe:
            raise httpx.ConnectError("coupé", request=requete)
        if requete.url.path.endswith("/changements"):
            return httpx.Response(200, content=self.lot.model_dump_json())
        if requete.url.path.endswith("/operations"):
            operation = json.loads(parse_qs(requete.read().decode())["operation"][0])
            self.recues.append(operation)
            if self.reponses:
                return httpx.Response(200, content=self.reponses.pop(0).model_dump_json())
            resultat = ResultatOperation(etat="appliquee", id=operation["id"], version=9)
            return httpx.Response(200, content=resultat.model_dump_json())
        return httpx.Response(404, json={"code": "introuvable", "message": "Non", "suivi": "X"})


@pytest.fixture
def poste(qtbot, tmp_path, monkeypatch):
    """Contexte d'un agent dont le poste a déjà une copie avec un dossier et son client."""
    d = modele_dossier()
    client_fiche = TiersLecture(
        **dict.fromkeys(TiersLecture.model_fields)
        | d.client.model_dump()
        | {
            "version": 1,
            "modifie_le": MAINTENANT,
            "est_client": True,
            "est_fournisseur": False,
            "est_transporteur": False,
            "assujetti_tva": True,
            "rib": "•••• 4242",
        }
    )
    lot = Changements(
        perimetre="p",
        repartir=True,
        repere=1,
        reste=False,
        jours=7,
        dossiers=[
            PaquetDossier(
                dossier=d,
                documents=DocumentsDossier(documents=[], pieces=[], regles_id=None),
                declarations=[],
                etapes=[],
                echeances=[],
                risque=RISQUE,
            )
        ],
        tiers=[client_fiche],
    )
    serveur = ServeurHttp(lot)
    utilisateur = profil(Role.AGENT)
    client = ClientPoste("http://127.0.0.1:1", tmp_path, httpx.MockTransport(serveur))
    client.copie = CopieLocale.ouvrir(tmp_path / "copies", utilisateur.id)
    client.copie.retenir_compte(utilisateur, "un mot de passe")
    client.copie.recevoir(lot)
    client.copie.terminer()
    # Session ouverte sans passer par l'écran de connexion.
    monkeypatch.setattr(client, "_appeler", client._transmettre)
    contexte = Contexte(client, Direct())
    contexte.surveillance = FausseSurveillance()
    synchro = Synchronisation(contexte, contexte.surveillance)
    contexte.definir_profil(utilisateur)
    contexte.serveur, contexte.dossier = serveur, d
    contexte.erreur.connect(lambda message: pytest.fail(message))
    yield contexte
    assert synchro is contexte.synchronisation
    client.copie.fermer()


def couper(contexte):
    contexte.serveur.coupe = True
    contexte.surveillance.passer(Situation.HORS_LIGNE)


def retablir(contexte):
    contexte.serveur.coupe = False
    contexte.surveillance.passer(Situation.PRET)


def ouvrir(qtbot, contexte):
    vue = VueDossiers(contexte)
    qtbot.addWidget(vue)
    vue.show()
    vue.ouvrir(contexte.dossier.id)
    return vue


def noter(vue, texte="Appeler"):
    next(b for b in vue.findChildren(QPushButton) if b.text() == "Ajouter une note").click()
    fiche = dialogue(vue)
    fiche.lignes["texte"].element.setPlainText(texte)
    fiche.soumettre()
    assert fiche.message.isHidden(), fiche.message.text()


def test_note_ajoutee_hors_ligne_puis_envoyee(qtbot, poste):
    bandeau = Bandeau(poste, lambda: None, lambda: None)
    qtbot.addWidget(bandeau)
    assert bandeau.isHidden()
    couper(poste)
    assert not bandeau.isHidden()
    assert bandeau.message.text().startswith("Hors ligne")
    vue = ouvrir(qtbot, poste)
    noter(vue)
    assert vue.detail.dossier.evenements[0].texte == "Appeler"
    assert "1 saisie à envoyer" in bandeau.message.text()
    retablir(poste)
    assert [o["valeurs"] for o in poste.serveur.recues] == [{"texte": "Appeler"}]
    assert bandeau.message.text() == "1 saisie envoyée."
    bandeau.action.click()
    assert bandeau.isHidden()


def test_risque_lu_dans_la_copie(qtbot, poste):
    poste.serveur.coupe = True
    vue = VueDossier(poste, poste.dossier)
    qtbot.addWidget(vue)
    detail = vue.onglets.widget(0).findChild(DetailRisque)
    assert detail.resume.text() == "Risque moyen : 30 sur 100"
    assert "À faire : Déposer." in [e.text() for e in detail.findChildren(QLabel)]


def test_dossier_masque_relu_apres_l_envoi(qtbot, poste):
    couper(poste)
    vide = lambda: None  # noqa: E731
    espace = Espace(poste, poste.surveillance, vide, vide)
    qtbot.addWidget(espace)
    dossiers = espace.aller("Dossiers")
    dossiers.ouvrir(poste.dossier.id)
    noter(dossiers)
    espace.aller("Synchronisation")
    lus = []
    dossiers.detail.recharger = lambda: lus.append(1)
    poste.synchronisation.terminee.emit(Bilan())
    assert lus == [1]


def test_reconnexion_demandee(qtbot, poste):
    appels = []
    bandeau = Bandeau(poste, lambda: None, lambda: appels.append(1))
    qtbot.addWidget(bandeau)
    couper(poste)
    poste.client.a_reconnecter = True
    poste.client.au_changement()
    assert "Reconnectez-vous" in bandeau.message.text()
    bandeau.action.click()
    assert appels == [1]
    retablir(poste)
    # Sans session, rien n'est tenté.
    assert poste.client.local


def test_conflit_regle_a_l_ecran(qtbot, poste):
    vue = VueSynchronisation(poste)
    qtbot.addWidget(vue)
    vue.show()
    assert vue.table.isHidden()
    couper(poste)
    dossiers = ouvrir(qtbot, poste)
    dossiers.detail._modifier()
    fiche = dialogue(dossiers)
    fiche.lignes["reference_client"].element.setText("POSTE")
    fiche.soumettre()
    assert dossiers.detail.dossier.reference_client == "POSTE"
    poste.serveur.reponses = [
        ResultatOperation(
            etat="conflit",
            id=poste.dossier.id,
            version=5,
            conflits=[
                ChampEnConflit(
                    champ="reference_client",
                    base=poste.dossier.reference_client,
                    serveur="BUREAU",
                    poste="POSTE",
                    auteur="Sami",
                    date=MAINTENANT,
                )
            ],
        )
    ]
    retablir(poste)
    bandeau = Bandeau(poste, lambda: None, lambda: None)
    qtbot.addWidget(bandeau)
    assert bandeau.message.text() == "À régler : 1 conflit."
    assert "→ POSTE" in vue.detail.text()
    vue.regler.click()
    choix = vue.findChildren(DialogueConflit)[-1]
    textes = [e.text() for e in choix.findChildren(ecran.texte().__class__)]
    assert {"BUREAU", "POSTE"} <= set(textes)
    assert any("Sami" in t for t in textes)
    # Aucune valeur n'est choisie d'avance.
    assert not choix.valider.isEnabled()
    choix.choix["reference_client"].button(1).click()
    choix.valider.click()
    derniere = poste.serveur.recues[-1]
    assert derniere["resolution"]
    assert derniere["base"] == {"reference_client": "BUREAU"}
    assert vue.table.isHidden()


def test_saisie_refusee_abandonnee(qtbot, poste, monkeypatch):
    couper(poste)
    noter(ouvrir(qtbot, poste))
    vue = VueSynchronisation(poste)
    qtbot.addWidget(vue)
    vue.show()
    poste.client.copie.refuser(poste.synchronisation.saisies[0].operation, "Dossier clôturé.")
    poste.synchronisation.actualiser()
    assert vue.detail.text().startswith("Dossier clôturé.")
    assert not vue.reessayer.isHidden()
    monkeypatch.setattr(ecran, "confirmer", lambda *_: True)
    vue.abandonner.click()
    assert poste.synchronisation.saisies == []


def test_fiche_client_sans_rib_modifiable(qtbot, poste):
    couper(poste)
    vue = VueTiers(poste)
    qtbot.addWidget(vue)
    vue.show()
    vue.liste.table.selectRow(0)
    vue._editer(vue.liste.table.selection)
    fiche = dialogue(vue)
    assert "rib" not in fiche.lignes
    fiche.lignes["ville"].element.setText("Bizerte")
    # La connexion revient pendant la saisie : le RIB du serveur ne doit pas être vidé.
    retablir(poste)
    fiche.soumettre()
    (saisie,) = poste.client.copie.saisies()
    assert saisie.operation.valeurs == {"ville": "Bizerte"}


def test_toute_saisie_a_un_libelle():
    for objet in Objet:
        assert objet.saisie.model_fields.keys() == LIBELLES[objet].keys(), objet


def test_actions_reservees_au_serveur():
    dossier, autre = uuid4(), uuid4()
    for methode, chemin in (
        ("POST", f"/dossiers/{dossier}/statut"),
        ("DELETE", f"/dossiers/{dossier}/marchandises/{autre}"),
        ("POST", f"/dossiers/{dossier}/declarations"),
        ("POST", f"/dossiers/{dossier}/declarations/{autre}/valider"),
        ("PUT", f"/dossiers/{dossier}/documents/{autre}"),
        ("PUT", f"/dossiers/{dossier}/etapes/BAD"),
        ("POST", "/utilisateurs"),
        ("POST", "/tiers/import"),
        ("PUT", "/regles/1"),
    ):
        assert analyser(methode, chemin) is None, chemin


def test_modification_annulee_ne_part_pas(qtbot, poste):
    couper(poste)
    vue = ouvrir(qtbot, poste)
    depart = poste.dossier.reference_client or ""
    for valeur in ("AUTRE", depart):
        vue.detail._modifier()
        fiche = dialogue(vue)
        fiche.lignes["reference_client"].element.setText(valeur)
        fiche.soumettre()
    assert poste.client.copie.saisies() == []


def test_cle_liee_a_windows():
    protegee = proteger(b"cle")
    assert b"cle" not in protegee
    assert rendre(protegee) == b"cle"
    with pytest.raises(ProtectionIndisponible):
        rendre(protegee[:-1] + b"?")


def test_accord():
    assert accorder(1, "saisie envoyée") == "1 saisie envoyée"
    assert accorder(2, "saisie envoyée") == "2 saisies envoyées"


def test_copie_perimee_apres_sept_jours(poste):
    copie = poste.client.copie
    copie.noter(synchronisee_le=(datetime.now(UTC) - timedelta(days=6)).isoformat())
    assert copie.utilisable
    copie.noter(synchronisee_le=(datetime.now(UTC) - timedelta(days=7, hours=1)).isoformat())
    assert not copie.utilisable
