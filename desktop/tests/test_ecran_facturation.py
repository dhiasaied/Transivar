"""Frais, factures, avoirs, paiements et réglages, face au faux serveur."""

from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton
from test_ecrans import (  # noqa: F401
    ENTITE,
    contexte,
    dialogue,
    ouvrir_dossier,
    profil,
    serveur,
    visible,
)
from transivar_desktop.noyau.client_api import ServeurInjoignable
from transivar_desktop.vues import facturation as ecran_dossier
from transivar_desktop.vues.facture import DetailFacture
from transivar_desktop.vues.factures import VueFactures
from transivar_desktop.vues.reglages_facturation import CHEMIN, VueReglagesFacturation
from transivar_shared.acces import Role
from transivar_shared.commun import Page
from transivar_shared.facturation import (
    Categorie,
    CompteFactures,
    FacturationDossier,
    FactureLecture,
    FactureResume,
    FraisLecture,
    LigneFacture,
    ModePaiement,
    PaiementLecture,
    Partie,
    ReglageFacturationLecture,
    calculer_totaux,
)

AUJOURDHUI = date.today()
MILLE = Decimal("1000.000")


def frais(categorie=Categorie.DEBOURS, prix=MILLE, facture=None):
    return FraisLecture(
        **ENTITE,
        id=uuid4(),
        categorie=categorie,
        libelle=f"Frais {categorie.libelle}",
        date_frais=AUJOURDHUI,
        quantite=Decimal(1),
        prix_unitaire=prix,
        taux_tva=Decimal(0 if categorie is Categorie.DEBOURS else 19),
        montant_ht=prix,
        fournisseur=None,
        reference=None,
        facture_numero=facture,
    )


def resume(solde="1120", echeance=30, **valeurs):
    base = {
        "id": uuid4(),
        "numero": "TUN-FAC-2026-00001",
        "genre": "facture",
        "dossier_id": uuid4(),
        "dossier_numero": "TUN-IMP-2026-00001",
        "client": "Textiles",
        "date_emission": AUJOURDHUI,
        "echeance": AUJOURDHUI + timedelta(days=echeance),
        "total": "1120",
        "solde": solde,
    }
    return base | valeurs


def lecture(solde="1120", paiements=(), **valeurs):
    H = Categorie.HONORAIRES
    montants = [(Categorie.DEBOURS, Decimal(0), MILLE), (H, Decimal(19), Decimal(100))]
    lignes = [
        LigneFacture(
            id=uuid4(),
            categorie=categorie,
            libelle=categorie.libelle,
            reference=None,
            quantite=Decimal(1),
            prix_unitaire=montant,
            taux_tva=taux,
            montant_ht=montant,
            reste_ht=montant,
        )
        for categorie, taux, montant in montants
    ]
    partie = Partie(raison_sociale="Textiles")
    return FactureLecture.model_validate(
        resume(solde)
        | {
            "emetteur": partie,
            "destinataire": partie,
            "totaux": calculer_totaux(montants, Decimal(1)),
            "lignes": lignes,
            "paiements": list(paiements),
            "avoirs": [],
            "timbre_repris": False,
            "mention": None,
            "motif": None,
            "auteur": "Rim",
        }
        | valeurs
    )


def ouvrir(qtbot, contexte, serveur, lignes=(), obstacles=(), factures=(), statut="en_cours"):  # noqa: F811
    vue, _, base = ouvrir_dossier(qtbot, contexte, serveur, statut=statut)
    serveur.reponses["GET", f"{base}/facturation"] = FacturationDossier(
        frais=list(lignes),
        factures=[FactureResume.model_validate(f) for f in factures],
        timbre=Decimal(1),
        taux_defaut=Decimal(19),
        delai_paiement=30,
        obstacles=list(obstacles),
    )
    vue.recharger()
    vue.montrer_onglet("Facturation")
    return vue.onglets.currentWidget(), base


def detail(qtbot, contexte, facture):  # noqa: F811
    parent = QLabel()
    qtbot.addWidget(parent)
    fenetre = DetailFacture(contexte, facture, parent)
    fenetre.show()
    return fenetre, parent


def cliquer(vue, libelle):
    boutons = [b for b in vue.findChildren(QPushButton) if b.text() == libelle]
    next(b for b in boutons if not b.isHidden()).click()


def textes(vue):
    return [e.text() for e in vue.findChildren(QLabel) if not e.isHidden()]


# Onglet du dossier


def test_facturer_les_frais_choisis(qtbot, contexte, serveur):  # noqa: F811
    deja = frais(facture="TUN-FAC-2026-00001")
    un, deux = frais(), frais(Categorie.HONORAIRES, Decimal(100))
    onglet, base = ouvrir(qtbot, contexte, serveur, [deja, un, deux])
    emise = lecture()
    serveur.reponses["POST", f"{base}/factures"] = emise
    serveur.reponses["GET", f"/factures/{emise.id}"] = emise
    cliquer(onglet, "Facturer…")
    fiche = dialogue(onglet)
    cases = fiche.lignes["frais"].element
    # Ce qui est déjà facturé n'est plus proposé.
    assert cases.count() == 2
    assert any("1\u202f120,000 TND, dont TVA 19,000" in t for t in textes(fiche))
    cases.item(1).setCheckState(Qt.CheckState.Unchecked)
    assert any("1\u202f001,000 TND" in t for t in textes(fiche))
    fiche.soumettre()
    envoi = next(a for a in serveur.appels if a[:2] == ("POST", f"{base}/factures"))
    assert envoi[2].frais == [un.id]
    assert envoi[2].echeance == AUJOURDHUI + timedelta(days=30)


def test_second_essai_garde_le_meme_identifiant(qtbot, contexte, serveur):  # noqa: F811
    onglet, base = ouvrir(qtbot, contexte, serveur, [frais()])
    serveur.reponses["POST", f"{base}/factures"] = ServeurInjoignable("Coupure.")
    cliquer(onglet, "Facturer…")
    fiche = dialogue(onglet)
    fiche.soumettre()
    assert fiche.message.text() == "Coupure."
    fiche.soumettre()
    ids = {a[2].id for a in serveur.appels if a[:2] == ("POST", f"{base}/factures")}
    assert len(ids) == 1


def test_mentions_manquantes_annoncees(qtbot, contexte, serveur, monkeypatch):  # noqa: F811
    messages = []
    monkeypatch.setattr(ecran_dossier, "informer", lambda _, m: messages.append(m))
    onglet, _ = ouvrir(qtbot, contexte, serveur, [frais()], ["L'adresse manque."])
    cliquer(onglet, "Facturer…")
    assert "L'adresse manque." in messages[0]
    assert not onglet.findChildren(ecran_dossier.Formulaire)


def test_un_debours_n_a_pas_de_tva(qtbot, contexte, serveur):  # noqa: F811
    onglet, base = ouvrir(qtbot, contexte, serveur)
    serveur.reponses["POST", f"{base}/frais"] = {}
    cliquer(onglet, "Ajouter un frais")
    fiche = dialogue(onglet)
    taux = fiche.lignes["taux_tva"].element
    assert taux.currentData() == 19
    fiche.lignes["categorie"].element.setCurrentIndex(0)
    assert taux.currentData() == 0
    assert not taux.isEnabled()
    fiche.lignes["libelle"].element.setText("Quittance")
    fiche.lignes["prix_unitaire"].element.setText("1 250,500")
    fiche.soumettre()
    envoye = next(a[2] for a in serveur.appels if a[:2] == ("POST", f"{base}/frais"))
    assert (envoye.prix_unitaire, envoye.taux_tva) == (Decimal("1250.500"), 0)


def test_frais_facture_non_modifiable(qtbot, contexte, serveur, monkeypatch):  # noqa: F811
    messages = []
    monkeypatch.setattr(ecran_dossier, "informer", lambda _, m: messages.append(m))
    ligne = frais(facture="TUN-FAC-2026-00009")
    onglet, _ = ouvrir(qtbot, contexte, serveur, [ligne])
    onglet.frais.table.ouvert.emit(ligne)
    assert "TUN-FAC-2026-00009" in messages[0]
    assert not visible(onglet, "Facturer…")


@pytest.mark.parametrize(
    ("role", "statut", "ajouter", "facturer"),
    [
        (Role.COMPTABLE, "cloture", True, True),
        (Role.AGENT, "en_cours", True, False),
        (Role.DECLARANT, "en_cours", False, False),
        (Role.ADMINISTRATEUR, "annule", False, True),
    ],
)
def test_actions_selon_le_role(qtbot, contexte, serveur, role, statut, ajouter, facturer):  # noqa: F811
    contexte.definir_profil(profil(role))
    onglet, _ = ouvrir(qtbot, contexte, serveur, [frais()], statut=statut)
    assert visible(onglet, "Ajouter un frais") is ajouter
    assert visible(onglet, "Facturer…") is facturer


def test_hors_connexion_message_dans_l_onglet(qtbot, contexte, serveur):  # noqa: F811
    vue, _, base = ouvrir_dossier(qtbot, contexte, serveur)
    serveur.reponses["GET", f"{base}/facturation"] = ServeurInjoignable("Hors connexion.")
    vue.recharger()
    vue.montrer_onglet("Facturation")
    assert "Hors connexion." in textes(vue.onglets.currentWidget())


# Facture ouverte


def test_enregistrer_un_paiement(qtbot, contexte, serveur):  # noqa: F811
    facture = lecture()
    fenetre, _parent = detail(qtbot, contexte, facture)
    chemin = f"/factures/{facture.id}/paiements"
    serveur.reponses["POST", chemin] = facture.model_copy(update={"solde": Decimal(0)})
    cliquer(fenetre, "Enregistrer un paiement")
    fiche = dialogue(fenetre)
    # Le reste dû est proposé.
    assert fiche.lignes["montant"].element.text() == "1120"
    with qtbot.waitSignal(fenetre.change):
        fiche.soumettre()
    envoye = serveur.appels[-1][2]
    assert (envoye.montant, envoye.mode) == (Decimal(1120), ModePaiement.VIREMENT)
    assert not envoye.remboursement
    assert "Soldée" in textes(fenetre)
    assert not visible(fenetre, "Enregistrer un paiement")


def test_rembourser(qtbot, contexte, serveur):  # noqa: F811
    facture = lecture("-50")
    fenetre, _parent = detail(qtbot, contexte, facture)
    serveur.reponses["POST", f"/factures/{facture.id}/paiements"] = facture
    cliquer(fenetre, "Enregistrer un remboursement")
    dialogue(fenetre).soumettre()
    assert (serveur.appels[-1][2].montant, serveur.appels[-1][2].remboursement) == (50, True)


def test_avoir_partiel(qtbot, contexte, serveur):  # noqa: F811
    facture = lecture()
    fenetre, _parent = detail(qtbot, contexte, facture)
    serveur.reponses["POST", f"/factures/{facture.id}/avoirs"] = facture
    serveur.reponses["GET", f"/factures/{facture.id}"] = facture
    cliquer(fenetre, "Faire un avoir")
    fiche = dialogue(fenetre)
    un, deux = (fiche.lignes[f"ligne_{i}"].element for i in range(2))
    assert (un.text(), deux.text()) == ("1000", "100")
    un.setText("")
    deux.setText("100,001")
    fiche.lignes["motif"].element.setPlainText("Erreur")
    fiche.soumettre()
    assert fiche.lignes["ligne_1"].erreur.text() == "La valeur est trop grande."
    deux.setText("0")
    fiche.soumettre()
    assert fiche.message.text() == "Indiquez au moins un montant à reprendre."
    assert not serveur.appels
    deux.setText("40,5")
    fiche.soumettre()
    envoye = serveur.appels[0][2]
    assert [(x.ligne_id, x.montant_ht) for x in envoye.lignes] == [
        (facture.lignes[1].id, Decimal("40.5"))
    ]
    assert not envoye.timbre


def test_annuler_un_paiement(qtbot, contexte, serveur):  # noqa: F811
    paiement = PaiementLecture(
        **ENTITE,
        id=uuid4(),
        montant=MILLE,
        date_paiement=AUJOURDHUI,
        mode=ModePaiement.CHEQUE,
        reference="C-1",
        remboursement=False,
        auteur="Rim",
        annule_le=None,
        annule_par=None,
        motif_annulation=None,
    )
    facture = lecture("120", [paiement])
    fenetre, _parent = detail(qtbot, contexte, facture)
    chemin = f"/factures/{facture.id}/paiements/{paiement.id}/annuler"
    serveur.reponses["POST", chemin] = facture
    fenetre.paiements.selectRow(0)
    cliquer(fenetre, "Annuler ce paiement")
    fiche = dialogue(fenetre)
    fiche.lignes["motif"].element.setPlainText("Rejeté")
    fiche.soumettre()
    assert (serveur.appels[-1][2].motif, serveur.appels[-1][3]) == ("Rejeté", {"version": 3})


def test_facture_en_lecture_seule_sans_droit(qtbot, contexte):  # noqa: F811
    contexte.definir_profil(profil(Role.AGENT))
    fenetre, _parent = detail(qtbot, contexte, lecture())
    for libelle in ("Enregistrer un paiement", "Faire un avoir", "Annuler ce paiement"):
        assert not visible(fenetre, libelle)
    assert visible(fenetre, "PDF")


# Liste et réglages


def test_liste_des_factures(qtbot, contexte, serveur):  # noqa: F811
    retard = FactureResume.model_validate(resume(echeance=-5))
    avoir = FactureResume.model_validate(
        resume("0", genre="avoir", echeance=30, numero="TUN-AVO-2026-00001")
    )
    serveur.reponses["GET", "/factures"] = Page(
        elements=[retard, avoir], total=2, page=1, taille=50
    )
    serveur.reponses["GET", "/factures/compte"] = CompteFactures(
        en_retard=1,
        montant_en_retard=Decimal(1120),
        a_encaisser=Decimal(3000),
        a_rembourser=Decimal(0),
    )
    vue = VueFactures(contexte)
    qtbot.addWidget(vue)
    vue.show()
    table = vue.liste.table
    assert (table.item(0, 4).text(), table.item(0, 6).text()) == ("En retard", "1\u202f120,000")
    assert (table.item(1, 4).text(), table.item(1, 6).text()) == ("Avoir", "")
    assert "dont 1\u202f120,000 TND en retard (1 facture)" in vue.resume.text()
    vue.etat.setCurrentIndex(1)
    assert serveur.appels[-1][3]["etat"] == "en_retard"  # la liste, après les totaux
    table.selectRow(0)
    with qtbot.waitSignal(contexte.dossier_demande) as demande:
        cliquer(vue, "Ouvrir le dossier")
    assert demande.args == [retard.dossier_id, "Facturation"]


def test_premiers_reglages(qtbot, contexte, serveur):  # noqa: F811
    serveur.reponses["GET", CHEMIN] = None
    vue = VueReglagesFacturation(contexte)
    qtbot.addWidget(vue)
    vue.show()
    assert any("El Fatoora" in t for t in textes(vue))
    cliquer(vue, "Modifier les réglages")
    fiche = dialogue(vue)
    assert fiche.lignes["timbre"].element.text() == "1"
    for nom, valeur in {
        "raison_sociale": "Transit",
        "matricule_fiscal": "1000009Z/A/M/000",
        "adresse": "1 rue",
        "ville": "Radès",
    }.items():
        fiche.lignes[nom].element.setText(valeur)
    vides = dict.fromkeys(("code_postal", "telephone", "email", "banque", "rib", "pied"))
    serveur.reponses["PUT", CHEMIN] = ReglageFacturationLecture(
        **ENTITE,
        **vides,
        id=uuid4(),
        raison_sociale="Transit",
        matricule_fiscal="1000009ZAM000",
        adresse="1 rue",
        ville="Radès",
        timbre=Decimal(1),
        taux_defaut=Decimal(19),
        delai_paiement=30,
    )
    fiche.soumettre()
    assert serveur.appels[-1][3] == {"version": 0}
    assert "1000009ZAM000" in textes(vue)
