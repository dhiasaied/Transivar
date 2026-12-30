"""Écrans métier reliés à un faux serveur, sans fil d'exécution séparé."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from PySide6.QtWidgets import QPushButton
from transivar_desktop.noyau.client_api import ErreurApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.surveillance import Surveillance
from transivar_desktop.vues import declarations as ecran_declarations
from transivar_desktop.vues import dossiers  # noqa: F401  (ajoute les onglets)
from transivar_desktop.vues import regles as ecran_regles
from transivar_desktop.vues.connexion import VueConnexion
from transivar_desktop.vues.dossier import VueDossier
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre
from transivar_desktop.vues.regles import VueRegles
from transivar_desktop.vues.tarif import VueTarif
from transivar_desktop.vues.tiers import VueTiers
from transivar_shared.acces import Profil, Role
from transivar_shared.commun import Page
from transivar_shared.declarations import (
    CalculLecture,
    DeclarationLecture,
    EtapeLecture,
    LigneLecture,
    MontantTaxe,
    ResultatCalcul,
    TarifLecture,
)
from transivar_shared.documents import DocumentsDossier, PieceAttendue
from transivar_shared.dossiers import DossierLecture
from transivar_shared.erreurs import CodeErreur, DetailErreur
from transivar_shared.facturation import FacturationDossier
from transivar_shared.regles import ContenuRegles, JeuLecture, JeuResume
from transivar_shared.risques import RisqueLecture
from transivar_shared.tiers import TiersLecture, TiersSaisie

INSTANT = datetime(2026, 12, 1, 9, tzinfo=UTC)
ENTITE = {"version": 3, "modifie_le": INSTANT}


class Serveur:
    """Réponses par méthode et adresse ; chaque appel est noté."""

    def __init__(self):
        self.reponses, self.appels = {}, []

    def repondre(self, methode, chemin, corps, parametres):
        self.appels.append((methode, chemin, corps, parametres))
        reponse = self.reponses[methode, chemin]
        if isinstance(reponse, Exception):
            raise reponse
        return reponse

    def lire(self, chemin, modele, **parametres):
        return self.repondre("GET", chemin, None, parametres)

    def envoyer(
        self, methode, chemin, modele, corps=None, fichiers=None, formulaire=None, **parametres
    ):
        return self.repondre(methode, chemin, corps, parametres)

    def connecter(self, demande):
        return self.repondre("POST", "/connexion", demande, {})


class Direct:
    def lancer(self, travail, succes, echec):
        try:
            resultat = travail()
        except Exception as erreur:
            echec(erreur)
        else:
            succes(resultat)


def profil(role):
    return Profil(
        id=uuid4(),
        nom="Rim",
        email="rim@test.tn",
        role=role,
        agences=[],
        doit_changer_mot_de_passe=False,
        double_authentification=False,
    )


@pytest.fixture
def serveur():
    return Serveur()


@pytest.fixture
def contexte(qapp, serveur):
    contexte = Contexte(serveur, Direct())
    contexte.definir_profil(profil(Role.ADMINISTRATEUR))
    contexte.erreur.connect(lambda message: pytest.fail(message))
    return contexte


def dialogue(vue):
    return vue.findChildren(Formulaire)[-1]


def visible(vue, libelle):
    boutons = [b for b in vue.findChildren(QPushButton) if b.text() == libelle]
    return any(not b.isHidden() for b in boutons)


# Formulaire


def formulaire(contexte, envoyer, valeurs=None):
    champs = [
        Champ("raison_sociale", "Raison sociale"),
        Champ("pays", "Pays"),
        Champ("est_client", "Client", Genre.CASE),
    ]
    return Formulaire(contexte, "Fiche", TiersSaisie, champs, envoyer, valeurs)


def test_formulaire_signale_la_saisie_avant_envoi(qtbot, contexte):
    envois = []
    fiche = formulaire(contexte, lambda _, donnees: envois.append(donnees))
    fiche.soumettre()
    assert not envois
    assert not fiche.lignes["raison_sociale"].erreur.isHidden()


def test_formulaire_place_les_refus_du_serveur(qtbot, contexte):
    details = [
        DetailErreur(champ="pays", message="Pays refusé."),
        DetailErreur(champ="", message="Autre motif."),
    ]

    def refuser(*_):
        raise ErreurApi("Refus.", code=CodeErreur.VALIDATION, details=details)

    fiche = formulaire(contexte, refuser, {"raison_sociale": "A", "pays": "TN", "est_client": True})
    fiche.soumettre()
    assert fiche.lignes["pays"].erreur.text() == "Pays refusé."
    assert fiche.message.text() == "Autre motif."
    assert fiche.valider.isEnabled()


# Connexion


def test_connexion_demande_le_code_puis_ouvre(qtbot, contexte, serveur):
    vue = VueConnexion(contexte, Surveillance("http://127.0.0.1:1", Direct(), lambda _: serveur))
    qtbot.addWidget(vue)
    vue.show()
    serveur.reponses["POST", "/connexion"] = ErreurApi("Code ?", code=CodeErreur.CODE_REQUIS)
    vue.email.setText("rim@test.tn")
    vue.mot_de_passe.setText("secret")
    vue.connecter()
    assert vue.code.isVisible()
    serveur.reponses["POST", "/connexion"] = profil(Role.AGENT)
    vue.code.setText("123456")
    with qtbot.waitSignal(vue.connecte):
        vue.connecter()
    assert serveur.appels[-1][2].code == "123456"
    assert not vue.mot_de_passe.text()


# Listes


def page(*elements):
    return Page(elements=list(elements), total=len(elements), page=1, taille=50)


def modele(classe, **valeurs):
    """Objet reçu du serveur ; les champs facultatifs non précisés sont vides."""
    vides = {nom: None for nom in classe.model_fields}
    return classe.model_construct(**(vides | valeurs))


def test_modifier_un_client_envoie_la_version(qtbot, contexte, serveur):
    client = modele(
        TiersLecture,
        **ENTITE,
        id=uuid4(),
        raison_sociale="Textiles",
        pays="TN",
        est_client=True,
        est_fournisseur=False,
        est_transporteur=False,
        assujetti_tva=True,
    )
    serveur.reponses["GET", "/tiers"] = page(client)
    serveur.reponses["PUT", f"/tiers/{client.id}"] = client
    vue = VueTiers(contexte)
    qtbot.addWidget(vue)
    vue.show()
    vue.liste.table.ouvert.emit(client)
    fiche = dialogue(vue)
    fiche.lignes["raison_sociale"].element.setText("Textiles du Golfe")
    fiche.soumettre()
    envoi = next(a for a in serveur.appels if a[0] == "PUT")
    assert (envoi[2].raison_sociale, envoi[3]) == ("Textiles du Golfe", {"version": 3})


def test_tarif_modifiable_selon_le_role(qtbot, contexte, serveur):
    code = TarifLecture(
        **ENTITE,
        id=uuid4(),
        code="52081100",
        libelle="Tissu",
        origine=None,
        taux_dd=Decimal("12.5"),
        taux_dc=Decimal(0),
        taux_tva=Decimal(19),
        fodec=True,
        avance=False,
    )
    serveur.reponses["GET", "/tarif"] = page(code)
    for role, attendu in ((Role.DECLARANT, True), (Role.AGENT, False)):
        contexte.definir_profil(profil(role))
        vue = VueTarif(contexte)
        qtbot.addWidget(vue)
        vue.show()
        assert vue.liste.table.item(0, 3).text() == "12,5 %"
        assert visible(vue, "Nouveau") is attendu


# Règles


def jeu(publie):
    contenu = ContenuRegles.model_validate(
        {
            "exigences": [{"code": "FACTURE", "libelle": "Facture"}],
            "etapes": [{"code": "DEPOT", "libelle": "Dépôt", "suivi": "depot"}],
            "regimes": [{"code": "CONSOMMATION", "libelle": "Consommation", "sens": "import"}],
            "taxes": [{"code": "DD", "libelle": "Droit", "formule": "VD * taux_dd / 100"}],
        }
    )
    commun = {
        **ENTITE,
        "id": uuid4(),
        "pays": "TN",
        "numero": 2,
        "libelle": "Tunisie",
        "debut": date(2026, 1, 1),
        "publie_le": INSTANT if publie else None,
    }
    return modele(JeuLecture, **commun, contenu=contenu), modele(JeuResume, **commun)


@pytest.mark.parametrize("publie", [True, False])
def test_seul_un_brouillon_de_regles_se_modifie(qtbot, contexte, serveur, publie):
    lecture, resume = jeu(publie)
    serveur.reponses["GET", "/regles"] = [resume]
    serveur.reponses["GET", f"/regles/{lecture.id}"] = lecture
    vue = VueRegles(contexte)
    qtbot.addWidget(vue)
    assert not serveur.appels
    vue.show()
    assert visible(vue, "Publier") is not publie
    assert visible(vue, "Nouvelle version") is publie
    assert visible(vue.onglets, "Ajouter") is not publie


def test_modifier_une_taxe_garde_les_autres_regles(qtbot, contexte, serveur, monkeypatch):
    lecture, resume = jeu(False)
    serveur.reponses["GET", "/regles"] = [resume]
    serveur.reponses["GET", f"/regles/{lecture.id}"] = lecture
    serveur.reponses["PUT", f"/regles/{lecture.id}"] = lecture
    vue = VueRegles(contexte)
    qtbot.addWidget(vue)
    vue.show()
    vue.onglets.widget(4).table.ouvert.emit(lecture.contenu.taxes[0])
    fiche = dialogue(vue)
    fiche.lignes["formule"].element.setText("VD * 2")
    fiche.soumettre()
    envoye = serveur.appels[-1][2].contenu
    assert [t.formule for t in envoye.taxes] == ["VD * 2"]
    assert envoye.exigences == lecture.contenu.exigences
    monkeypatch.setattr(ecran_regles, "confirmer", lambda *_: True)
    vue.onglets.widget(0).table.selectRow(0)
    vue.onglets.widget(0).findChildren(QPushButton)[0].click()
    assert serveur.appels[-1][2].contenu.exigences == []


# Dossier


def modele_dossier(statut="en_cours"):
    client = {"id": uuid4(), "raison_sociale": "Textiles", "pays": "TN"}
    return DossierLecture.model_validate(
        {
            **ENTITE,
            "id": uuid4(),
            "numero": "TUN-IMP-2026-00001",
            "agence_id": uuid4(),
            "agence_code": "TUN",
            "sens": "import",
            "mode": "maritime",
            "statut": statut,
            "client": client,
            "reference_client": None,
            "cree_le": INSTANT,
            "correspondant": None,
            "incoterm": None,
            "devise": "USD",
            "observations": None,
            "marchandises": [],
            "expeditions": [],
            "conteneurs": [],
            "evenements": [],
        }
    )


def ouvrir_dossier(qtbot, contexte, serveur, declarations=(), statut="en_cours"):
    dossier = modele_dossier(statut)
    base = f"/dossiers/{dossier.id}"
    piece = PieceAttendue(
        code="FACTURE",
        libelle="Facture",
        obligatoire=True,
        avant_depot=True,
        fournie=False,
        expiree=False,
        source=None,
        a_verifier=False,
    )
    etape = EtapeLecture(
        code="DEPOT",
        libelle="Dépôt",
        manuelle=False,
        suivi="Dépôt",
        faite=False,
        fait_le=None,
        auteur=None,
        a_verifier=False,
    )
    serveur.reponses |= {
        ("GET", base): dossier,
        ("GET", f"{base}/documents"): DocumentsDossier(
            documents=[], pieces=[piece], regles_id=uuid4()
        ),
        ("GET", f"{base}/declarations"): list(declarations),
        ("GET", "/regles/applicables"): jeu(True)[0],
        ("GET", f"{base}/echeances"): [],
        ("GET", f"{base}/risque"): RisqueLecture(score=0, facteurs=[]),
        ("GET", f"{base}/facturation"): FacturationDossier(
            frais=[],
            factures=[],
            timbre=Decimal(1),
            taux_defaut=Decimal(19),
            delai_paiement=30,
            obstacles=[],
        ),
        ("GET", f"{base}/etapes"): [
            etape,
            etape.model_copy(update={"code": "APUREMENT", "manuelle": True}),
        ],
    }
    vue = VueDossier(contexte, dossier)
    qtbot.addWidget(vue)
    vue.show()
    noms = [vue.onglets.tabText(i) for i in range(vue.onglets.count())]
    return vue, {nom: vue.onglets.widget(i) for i, nom in enumerate(noms)}, base


def declaration(**valeurs):
    taxe = MontantTaxe(code="RPD", libelle="Redevance", montant=Decimal(30), a_verifier=True)
    ligne = modele(
        LigneLecture,
        **ENTITE,
        id=uuid4(),
        designation="Tissu",
        valeur=Decimal(500),
        taux_dc=Decimal(0),
        taux_tva=Decimal(19),
        fodec=False,
    )
    resultat = ResultatCalcul(
        lignes=[], taxes=[taxe], valeur_douane=Decimal(1000), total=Decimal(30), avertissements=[]
    )
    calcul = CalculLecture(
        numero=4,
        calcule_le=INSTANT,
        auteur="Rim",
        regles_numero=1,
        resultat=resultat,
        valide_le=None,
        valide_par=None,
        perime=valeurs.pop("perime", False),
    )
    base = {
        "type": "ddm",
        "regime": "CONSOMMATION",
        "statut": "brouillon",
        "date_reference": "2026-12-01",
        "taux_change": "3.1",
        "fret": 0,
        "assurance": 0,
        "autres_frais": 0,
        "historique": [],
        "a_reprendre": False,
    }
    vides = dict.fromkeys(("bureau", "numero", "couloir", "observations"))
    lue = DeclarationLecture.model_validate(
        ENTITE | {"id": uuid4(), "lignes": [], "calculs": [calcul]} | vides | base | valeurs
    )
    return lue.model_copy(update={"lignes": [ligne]})


def test_onglets_du_dossier(qtbot, contexte, serveur):
    _, onglets, _ = ouvrir_dossier(qtbot, contexte, serveur)
    assert list(onglets) == [
        "Résumé",
        "Marchandises",
        "Transport",
        "Documents",
        "Déclarations",
        "Étapes",
        "Échéances",
        "Facturation",
    ]


def test_dossier_cloture_en_lecture_seule(qtbot, contexte, serveur):
    _, onglets, _ = ouvrir_dossier(qtbot, contexte, serveur, [declaration()], "cloture")
    assert not visible(onglets["Marchandises"], "Ajouter une marchandise")
    assert not visible(onglets["Documents"], "Déposer un fichier")
    assert not visible(onglets["Déclarations"], "Calculer")


def test_etape_automatique_non_cochable(qtbot, contexte, serveur):
    _, onglets, _ = ouvrir_dossier(qtbot, contexte, serveur)
    etapes = onglets["Étapes"]
    etapes.table.selectRow(0)
    assert not etapes.marquer.isEnabled()
    etapes.table.selectRow(1)
    assert etapes.marquer.isEnabled()


def test_validation_annonce_les_regles_incertaines(qtbot, contexte, serveur, monkeypatch):
    lue = declaration()
    _, onglets, base = ouvrir_dossier(qtbot, contexte, serveur, [lue])
    serveur.reponses["POST", f"{base}/declarations/{lue.id}/valider"] = lue
    questions = []
    monkeypatch.setattr(ecran_declarations, "confirmer", lambda _, q, __: not questions.append(q))
    onglets["Déclarations"]._valider()
    assert "Redevance" in questions[0]
    demande = next(a[2] for a in serveur.appels if a[0] == "POST")
    assert (demande.calcul, demande.regles_acceptees) == (4, True)


@pytest.mark.parametrize(
    ("valeurs", "validable", "modifiable"),
    [({}, True, True), ({"perime": True}, False, True), ({"statut": "deposee"}, False, False)],
)
def test_actions_selon_l_etat(qtbot, contexte, serveur, valeurs, validable, modifiable):
    _, onglets, _ = ouvrir_dossier(qtbot, contexte, serveur, [declaration(**valeurs)])
    onglet = onglets["Déclarations"]
    assert visible(onglet, "Valider le calcul") is validable
    assert visible(onglet, "Calculer") is modifiable
    assert visible(onglet, "Changer le statut")


def test_taux_manquant_puis_corrige(qtbot, contexte, serveur):
    lue = declaration()
    _, onglets, base = ouvrir_dossier(qtbot, contexte, serveur, [lue])
    onglet, ligne = onglets["Déclarations"], lue.lignes[0]
    assert onglet.articles.item(0, 4).text() == "À saisir"
    serveur.reponses["PUT", f"{base}/declarations/{lue.id}/lignes/{ligne.id}"] = lue
    onglet.articles.ouvert.emit(ligne)
    fiche = dialogue(onglet)
    fiche.soumettre()
    assert not fiche.lignes["taux_dd"].erreur.isHidden()
    fiche.lignes["taux_dd"].element.setText("12,5")
    fiche.soumettre()
    envoi = next(a for a in serveur.appels if a[0] == "PUT")
    assert envoi[2].taux_dd == Decimal("12.5")
    assert envoi[3] == {"version": 3, "version_ligne": 3}
