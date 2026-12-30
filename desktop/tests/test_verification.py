"""Vérification des données lues : aucun choix d'avance, rien d'enregistré sans décision."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage
from test_ecrans import Direct, Serveur, profil, visible
from transivar_desktop.noyau.client_api import ErreurApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.vues.reglages_lecture import VueReglagesLecture
from transivar_desktop.vues.verification import Verification, VueVerifications
from transivar_shared.acces import Role
from transivar_shared.commun import Page
from transivar_shared.erreurs import CodeErreur, DetailErreur
from transivar_shared.extraction import (
    AnalyseLecture,
    AnalyseResume,
    ChampLu,
    Cible,
    Controle,
    Existant,
    GroupeLu,
    ModeleIA,
    ReglageLecture,
    StatutAnalyse,
)

INSTANT = datetime(2026, 12, 1, 9, tzinfo=UTC)
DOSSIER, CONTENEUR = uuid4(), uuid4()


def image():
    tampon = QBuffer()
    tampon.open(QIODevice.OpenModeFlag.WriteOnly)
    page = QImage(40, 60, QImage.Format.Format_RGB32)
    page.fill(0xFFFFFF)
    page.save(tampon, "PNG")
    return bytes(tampon.data().data())


class ServeurDocuments(Serveur):
    def telecharger(self, chemin, **parametres):
        return self.repondre("GET", chemin, None, parametres)


@pytest.fixture
def serveur():
    return ServeurDocuments()


@pytest.fixture
def ouvrir(qapp, qtbot, serveur):
    def faire(vue, role=Role.ADMINISTRATEUR, *arguments):
        contexte = Contexte(serveur, Direct())
        contexte.definir_profil(profil(role))
        contexte.erreur.connect(lambda message: pytest.fail(message))
        ecran = vue(contexte, *arguments)
        qtbot.addWidget(ecran)
        return ecran

    return faire


def lu(champ, valeur, score=90, **autres):
    base = {
        "id": uuid4(),
        "champ": champ,
        "valeur": valeur,
        "score": score,
        "controles": [Controle(libelle="Format correct", reussi=score > 50)],
        "extrait": f"… {valeur}",
        "page": 1,
        "decision": "attente",
        "valeur_retenue": None,
    }
    return ChampLu(**(base | autres))


def analyse(**autres):
    base = {
        "id": uuid4(),
        "document_id": uuid4(),
        "document": "Facture commerciale INV-1",
        "dossier_id": DOSSIER,
        "dossier_numero": "RAD-IMP-2026-00001",
        "client": "Textiles",
        "statut": StatutAnalyse.A_VERIFIER,
        "moteur": "Règles locales",
        "message": None,
        "restants": 4,
        "demandee_le": INSTANT,
        "pages": 2,
        "affichable": True,
        "modifiable": True,
        "types": {"FACTURE_COMMERCIALE": "Facture commerciale"},
        "groupes": [
            GroupeLu(
                cible=Cible.DOSSIER,
                rang=0,
                cible_id=DOSSIER,
                champs=[lu("devise", "USD"), lu("reference_client", "PO-1", 30)],
            ),
            GroupeLu(
                cible=Cible.CONTENEUR,
                rang=0,
                cible_id=None,
                champs=[lu("numero", "MSCU6639870"), lu("plomb", "TN88213")],
            ),
        ],
        "existants": [
            Existant(
                cible=Cible.DOSSIER,
                id=DOSSIER,
                version=4,
                libelle="RAD-IMP-2026-00001",
                valeurs={"devise": "EUR"},
            ),
            Existant(
                cible=Cible.CONTENEUR,
                id=CONTENEUR,
                version=2,
                libelle="CSQU3054383",
                valeurs={"numero": "CSQU3054383"},
            ),
        ],
    }
    return AnalyseLecture(**(base | autres))


def pages(serveur, lue):
    for numero in (1, 2):
        serveur.reponses["GET", f"/analyses/{lue.id}/pages/{numero}"] = image()


@pytest.fixture
def fenetre(ouvrir, serveur):
    def faire(role=Role.ADMINISTRATEUR, **autres):
        lue = analyse(**autres)
        pages(serveur, lue)
        return ouvrir(Verification, role, lue), lue

    return faire


def envois(serveur):
    return [appel for appel in serveur.appels if appel[0] == "POST"]


def test_aucun_choix_d_avance(fenetre, serveur):
    vue, _ = fenetre()
    dossier, conteneur = vue.blocs
    assert not any(ligne.decidee for b in vue.blocs for ligne in b.lignes.values())
    assert not vue.valider.isEnabled()
    vue.soumettre()
    assert not envois(serveur)
    # Une partie commencée doit être finie avant d'enregistrer quoi que ce soit.
    dossier.lignes["devise"].decider(True)
    conteneur._tout(True)
    assert not vue.valider.isEnabled()
    assert "Terminez" in vue.compte.text()
    dossier.lignes["reference_client"].decider(False)
    assert vue.valider.isEnabled()


def test_date_a_la_francaise(fenetre):
    champ = lu("date_document", "2026-11-14")
    groupe = GroupeLu(cible=Cible.DOCUMENT, rang=0, cible_id=None, champs=[champ])
    vue, _ = fenetre(groupes=[groupe])
    ligne = vue.blocs[0].lignes["date_document"]
    assert ligne.saisie.text() == "14/11/2026"
    assert ligne.valeur == "2026-11-14"


def test_valeur_actuelle_remplacee(fenetre):
    vue, _ = fenetre()
    dossier, conteneur = vue.blocs
    assert "EUR" in dossier.lignes["devise"].actuel.text()
    assert dossier.lignes["reference_client"].actuel.isHidden()
    assert conteneur.lignes["numero"].actuel.isHidden()
    conteneur.element.setCurrentIndex(1)
    assert "CSQU3054383" in conteneur.lignes["numero"].actuel.text()


def test_enregistrer_retient_corrige_et_ecarte(fenetre, serveur, qtbot):
    vue, lue = fenetre()
    dossier, conteneur = vue.blocs
    dossier.lignes["devise"].decider(True)
    dossier.lignes["reference_client"].decider(False)
    conteneur.element.setCurrentIndex(1)
    conteneur.lignes["plomb"].decider(True)
    # Taper une correction vaut décision.
    numero = conteneur.lignes["numero"]
    numero.saisie.setText("MSCU6639871")
    numero.saisie.textEdited.emit("MSCU6639871")
    assert numero.decidee
    chemin = f"/analyses/{lue.id}/validation"
    serveur.reponses["POST", chemin] = lue
    with qtbot.waitSignal(vue.enregistre):
        vue.soumettre()
    demande = envois(serveur)[0][2]
    assert [(g.cible, g.cible_id, g.version) for g in demande.groupes] == [
        (Cible.DOSSIER, DOSSIER, 4),
        (Cible.CONTENEUR, CONTENEUR, 2),
    ]
    assert demande.groupes[0].valeurs == {"devise": "USD", "reference_client": None}
    assert demande.groupes[1].valeurs == {"numero": "MSCU6639871", "plomb": "TN88213"}


def test_valeur_retenue_mais_effacee(fenetre, serveur):
    vue, _ = fenetre()
    for bloc in vue.blocs:
        bloc._tout(True)
    ligne = vue.blocs[1].lignes["numero"]
    ligne.saisie.setText("")
    vue.soumettre()
    assert not ligne.erreur.isHidden()
    assert not envois(serveur)


def test_refus_du_serveur_place_sous_la_valeur(fenetre, serveur):
    vue, lue = fenetre()
    for bloc in vue.blocs:
        bloc._tout(True)
    details = [DetailErreur(champ="conteneur.0.numero", message="Chiffre de contrôle faux.")]
    serveur.reponses["POST", f"/analyses/{lue.id}/validation"] = ErreurApi(
        "Certaines valeurs sont à corriger.", code=CodeErreur.VALIDATION, details=details
    )
    vue.soumettre()
    assert vue.blocs[1].lignes["numero"].erreur.text() == "Chiffre de contrôle faux."
    assert not vue.message.isHidden()
    assert vue.valider.isEnabled()


def test_partie_hors_du_role(fenetre, serveur):
    """Le déclarant ne modifie ni le dossier ni les conteneurs."""
    vue, _ = fenetre(Role.DECLARANT)
    assert not any(b.modifiable for b in vue.blocs)
    assert not visible(vue, "Enregistrer mes choix")
    assert not visible(vue, "Tout retenir")


def test_lecture_seule_apres_validation(fenetre):
    champ = lu("devise", "USD", decision="corrigee", valeur_retenue="EUR")
    groupe = GroupeLu(cible=Cible.DOSSIER, rang=0, cible_id=DOSSIER, champs=[champ])
    vue, _ = fenetre(statut=StatutAnalyse.TERMINEE, restants=0, groupes=[groupe])
    assert not vue.blocs[0].modifiable
    assert not visible(vue, "Enregistrer mes choix")


def test_choix_hors_liste_jamais_remplace(fenetre):
    groupe = GroupeLu(cible=Cible.CONTENEUR, rang=0, cible_id=None, champs=[lu("type", "99XX", 20)])
    vue, _ = fenetre(groupes=[groupe])
    assert vue.blocs[0].lignes["type"].saisie.currentIndex() == -1


def test_pages_du_document(fenetre, serveur):
    vue, lue = fenetre()
    assert not vue.apercu.page.pixmap().isNull()
    assert not vue.apercu.precedente.isEnabled()
    serveur.reponses["GET", f"/analyses/{lue.id}/pages/2"] = ErreurApi("Page illisible.")
    vue.apercu._aller(1)
    assert vue.apercu.page.text() == "Page illisible."
    assert not vue.apercu.suivante.isEnabled()


def test_liste_ouvre_la_verification(ouvrir, serveur):
    lue = analyse(pages=0)
    resume = AnalyseResume(**{c: getattr(lue, c) for c in AnalyseResume.model_fields})
    serveur.reponses["GET", "/analyses"] = Page(elements=[resume], total=1, page=1, taille=50)
    serveur.reponses["GET", f"/analyses/{lue.id}"] = lue
    vue = ouvrir(VueVerifications)
    vue.liste.actualiser(1)
    vue.liste.table.selectRow(0)
    vue.verifier.click()
    fenetre = vue.findChildren(Verification)[0]
    assert fenetre.apercu is None
    assert len(fenetre.blocs) == 2


def reglage(**autres):
    base = {
        "version": 1,
        "automatique": True,
        "ia_active": False,
        "modele": ModeleIA.OPUS,
        "plafond": 500,
        "transfert_autorise": False,
        "cle_presente": False,
        "envoyes": 0,
        "jetons_entree": 0,
        "jetons_sortie": 0,
        "langues_ocr": ["fra", "eng", "ara"],
    }
    vides = dict.fromkeys(ReglageLecture.model_fields)
    return ReglageLecture.model_construct(**(vides | base | autres))


def test_reglages_affiches(ouvrir, serveur):
    chemin = "/administration/extraction"
    serveur.reponses["GET", chemin] = reglage()
    vue = ouvrir(VueReglagesLecture)
    assert vue.modifier.isEnabled()
    assert not vue.essayer.isEnabled()
    vue._montrer(reglage(cle_presente=True, jetons_entree=1_000_000))
    assert vue.essayer.isEnabled()
    vue._editer()
