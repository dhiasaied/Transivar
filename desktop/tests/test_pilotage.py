"""Échéances, tableau de bord, tarifs de conteneurs et rapports, face au faux serveur."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from PySide6.QtWidgets import QFileDialog
from test_ecrans import (  # noqa: F401
    ENTITE,
    contexte,
    dialogue,
    ouvrir_dossier,
    profil,
    serveur,
    visible,
)
from transivar_desktop.vues import echeances as ecran
from transivar_desktop.vues import fichiers
from transivar_desktop.vues.echeances import OngletEcheances, VueEcheances, situer
from transivar_desktop.vues.graphique import Barres, Groupe, graduer
from transivar_desktop.vues.rapports import VueRapports
from transivar_desktop.vues.tableau_bord import VueTableauBord
from transivar_desktop.vues.tarifs_conteneurs import VueTarifsConteneurs
from transivar_shared.acces import Role
from transivar_shared.commun import Page
from transivar_shared.dossiers import StatutDossier
from transivar_shared.echeances import (
    Arrivee,
    CompteAlertes,
    EcheanceLecture,
    Mois,
    NomRapport,
    Personne,
    Somme,
    TableauBord,
    TarifConteneurLecture,
)
from transivar_shared.risques import CodeFacteur, CompteRisques, FacteurLecture, RisqueDossier

AUJOURDHUI = date.today()
RIM = Personne(id=uuid4(), nom="Rim")


def echeance(jours=0, **valeurs):
    base = {
        **ENTITE,
        "id": uuid4(),
        "dossier_id": uuid4(),
        "dossier_numero": "TUN-IMP-2026-00001",
        "client": "Textiles",
        "origine": "conteneur",
        "libelle": "Restituer",
        "date_limite": AUJOURDHUI + timedelta(days=jours),
        "rappel": 3,
        "faite_le": None,
        "source": None,
        "a_verifier": False,
        "responsable": None,
        "remarque": None,
    }
    return EcheanceLecture.model_validate(base | valeurs)


def page(*elements):
    return Page(elements=list(elements), total=len(elements), page=1, taille=50)


def test_etat_en_mots():
    textes = [situer(echeance(j)) for j in (-2, 0, 5)]
    assert textes == ["Dépassée de 2 j", "Aujourd'hui", "Dans 5 j"]
    assert [echeance(j).gravite.value for j in (-1, 0, 3, 4)] == [
        "depassee",
        "proche",
        "proche",
        "a_venir",
    ]


def test_liste_filtre_puis_ouvre_le_dossier(qtbot, contexte, serveur):  # noqa: F811
    due = echeance(-1)
    serveur.reponses["GET", "/echeances"] = page(due)
    vue = VueEcheances(contexte)
    qtbot.addWidget(vue)
    vue.show()
    assert serveur.appels[-1][3]["alertes"] is True
    vue.gravite.setCurrentIndex(vue.gravite.findData("faite"))
    parametres = serveur.appels[-1][3]
    assert (parametres["gravite"], parametres["alertes"]) == ("faite", None)
    with qtbot.waitSignal(contexte.dossier_demande) as signal:
        vue.liste.table.ouvert.emit(due)
    assert signal.args == [due.dossier_id, "Échéances"]


@pytest.fixture
def onglet(qtbot, contexte, serveur):  # noqa: F811
    def ouvrir(*echeances, statut="en_cours"):
        vue, *_ = ouvrir_dossier(qtbot, contexte, serveur, statut=statut)
        base = f"/dossiers/{vue.dossier.id}"
        serveur.reponses["GET", f"{base}/echeances"] = list(echeances)
        serveur.reponses["GET", f"{base}/equipe"] = [RIM]
        vue.recharger()
        return next(
            vue.onglets.widget(i)
            for i in range(vue.onglets.count())
            if isinstance(vue.onglets.widget(i), OngletEcheances)
        ), base

    return ouvrir


def test_echeance_calculee_seulement_suivie(onglet, serveur):  # noqa: F811
    due = echeance(-1)
    vue, base = onglet(due)
    vue.table.selectRow(0)
    assert vue.suivre.isEnabled()
    assert not vue.retirer.isEnabled()
    assert not vue.terminer.isEnabled()
    chemin = f"{base}/echeances/{due.id}/suivi"
    serveur.reponses["PUT", chemin] = [due]
    vue.suivre.click()
    fiche = dialogue(vue)
    assert set(fiche.lignes) == {"responsable_id", "remarque"}
    fiche.lignes["responsable_id"].element.setCurrentIndex(1)
    fiche.soumettre()
    methode, envoye, corps, parametres = serveur.appels[-1]
    assert (methode, envoye, parametres) == ("PUT", chemin, {"version": 3})
    assert corps.responsable_id == RIM.id


def test_echeance_saisie_marquee_faite(onglet, serveur, monkeypatch):  # noqa: F811
    due = echeance(1, origine="manuelle", responsable=RIM, remarque="Urgent")
    vue, base = onglet(due)
    serveur.reponses["PUT", f"{base}/echeances/{due.id}"] = []
    serveur.reponses["DELETE", f"{base}/echeances/{due.id}"] = None
    vue.table.selectRow(0)
    vue.terminer.click()
    corps = serveur.appels[-1][2]
    assert (corps.faite_le, corps.responsable_id, corps.remarque) == (AUJOURDHUI, RIM.id, "Urgent")
    vue, base = onglet(due)
    serveur.reponses["DELETE", f"{base}/echeances/{due.id}"] = None
    monkeypatch.setattr(ecran, "confirmer", lambda *_: True)
    vue.table.selectRow(0)
    vue.retirer.click()
    assert "DELETE" in [a[0] for a in serveur.appels]


def test_dossier_cloture_sans_action(onglet):
    vue, _ = onglet(echeance(), statut="cloture")
    assert not visible(vue, "Ajouter une échéance")
    assert not visible(vue, "Modifier")


def test_tableau_de_bord(qtbot, contexte, serveur):  # noqa: F811
    arrivee = Arrivee(
        dossier_id=uuid4(),
        dossier_numero="TUN-IMP-2026-00002",
        client="Textiles",
        lieu="Radès",
        date_prevue=AUJOURDHUI,
        pieces_manquantes=2,
    )
    risque = RisqueDossier(
        dossier_id=uuid4(),
        dossier_numero="TUN-IMP-2026-00003",
        client="Textiles",
        score=65,
        facteurs=[
            FacteurLecture(code=CodeFacteur.DECLARATION, poids=30, cause="Rien.", action="Déposer.")
        ],
    )
    bord = TableauBord(
        alertes=CompteAlertes(depassees=3, proches=1, sans_responsable=2),
        statuts=dict.fromkeys(StatutDossier, 0) | {StatutDossier.EN_COURS: 7},
        ouverts_ce_mois=4,
        clotures_ce_mois=1,
        declarations_en_cours=2,
        litiges=1,
        droits_du_mois=Decimal("1234567.5"),
        delai_moyen=Decimal("2.5"),
        frais_conteneurs=[
            Somme(devise="EUR", montant=Decimal(100)),
            Somme(devise="USD", montant=Decimal(520)),
        ],
        mois=[Mois(debut=date(2026, 12, 1), imports=1, exports=2)],
        urgences=[echeance(-3)],
        arrivees=[arrivee],
        risques=CompteRisques(eleves=1, moyens=4, faibles=0),
        a_risque=[risque],
    )
    serveur.reponses["GET", "/agences"] = []
    serveur.reponses["GET", "/tableau-de-bord"] = bord
    vue = VueTableauBord(contexte)
    qtbot.addWidget(vue)
    vue.show()
    assert vue.alertes.valeur.text() == "3"
    assert vue.dossiers.valeur.text() == "7"
    assert "1 litige" in vue.declarations.precision.text()
    assert vue.conteneurs.precision.text() == "USD, estimés à ce jour, plus 100 EUR"
    assert vue.graphique.accessibleDescription() == "déc. 2026 : 1 import, 2 exports"
    with qtbot.waitSignal(contexte.ecran_demande) as signal:
        vue.alertes.click()
    assert signal.args == ["Échéances"]
    with qtbot.waitSignal(contexte.dossier_demande) as signal:
        vue.arrivees.ouvert.emit(arrivee)
    assert signal.args == [arrivee.dossier_id, "Documents"]
    assert vue.bilan_risques.text() == "1 élevé, 4 moyens"
    assert vue.risques.item(0, 2).text() == "Déclaration non déposée"
    with qtbot.waitSignal(contexte.dossier_demande) as signal:
        vue.risques.ouvert.emit(risque)
    assert signal.args == [risque.dossier_id, "Résumé"]


def test_axe_en_nombres_ronds(qtbot):
    axes = {m: graduer(m) for m in (0, 1, 6, 9, 37, 1050)}
    assert axes == {
        0: (1, 1),
        1: (1, 1),
        6: (2, 6),
        9: (5, 10),
        37: (10, 40),
        1050: (500, 1500),
    }
    barres = Barres(["#1D5C96", "#C8741A"])
    qtbot.addWidget(barres)
    barres.remplir([Groupe("a", "a", (0, 0)), Groupe("b", "b", (3, 1))], "Essai")
    barres.resize(300, 200)
    assert not barres.grab().isNull()


def test_tarif_en_tranches(qtbot, contexte, serveur):  # noqa: F811
    tarif = TarifConteneurLecture.model_validate(
        {
            **ENTITE,
            "id": uuid4(),
            "transporteur": {"id": uuid4(), "raison_sociale": "Ligne", "pays": "FR"},
            "nature": "combine",
            "type_conteneur": None,
            "debut": "2026-01-01",
            "franchise": 7,
            "premier_jour_compte": True,
            "devise": "USD",
            "tranches": [{"jours": 5, "montant": "40"}, {"jours": None, "montant": "80"}],
        }
    )
    serveur.reponses["GET", "/tarifs-conteneurs"] = page(tarif)
    serveur.reponses["PUT", f"/tarifs-conteneurs/{tarif.id}"] = tarif
    vue = VueTarifsConteneurs(contexte)
    qtbot.addWidget(vue)
    vue.show()
    assert vue.liste.table.item(0, 5).text() == "5 j à 40, puis 80 USD par jour"
    vue.liste.table.ouvert.emit(tarif)
    fiche = dialogue(vue)
    # Une dernière tranche limitée laisserait des jours sans prix.
    fiche.lignes["jours_2"].element.setText("5")
    fiche.soumettre()
    assert "sauf de la dernière" in fiche.message.text()
    fiche.lignes["montant_3"].element.setText("120,5")
    fiche.soumettre()
    _, _, corps, parametres = next(a for a in reversed(serveur.appels) if a[0] == "PUT")
    assert parametres == {"version": 3}
    tranches = [(t.jours, t.montant) for t in corps.tranches]
    assert tranches == [(5, Decimal(40)), (5, Decimal(80)), (None, Decimal("120.5"))]


def test_tarifs_en_lecture_seule(qtbot, contexte, serveur):  # noqa: F811
    contexte.definir_profil(profil(Role.CONSULTATION))
    serveur.reponses["GET", "/tarifs-conteneurs"] = page()
    vue = VueTarifsConteneurs(contexte)
    qtbot.addWidget(vue)
    vue.show()
    assert not visible(vue, "Nouveau")


def editer_rapport(vue, serveur, monkeypatch, cible, octets=b"%PDF"):  # noqa: F811
    serveur.reponses["GET", "/agences"] = []
    demandes = []

    def telecharger(chemin, **parametres):
        demandes.append((chemin, parametres))
        return octets

    serveur.telecharger = telecharger
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(cible), ""))
    vue._preparer(NomRapport.DROITS)
    dialogue(vue).soumettre()
    return demandes


def test_rapport_enregistre(qtbot, contexte, serveur, monkeypatch, tmp_path):  # noqa: F811
    messages = []
    monkeypatch.setattr(fichiers, "informer", lambda _, message: messages.append(message))
    vue = VueRapports(contexte)
    qtbot.addWidget(vue)
    cible = tmp_path / "droits.pdf"
    ((chemin, parametres),) = editer_rapport(vue, serveur, monkeypatch, cible)
    assert chemin == "/rapports/droits"
    assert parametres == {
        "du": str(AUJOURDHUI.replace(day=1)),
        "au": str(AUJOURDHUI),
        "format": "pdf",
    }
    assert Path(cible).read_bytes() == b"%PDF"
    assert messages == [f"Fichier enregistré : {cible}"]


def test_fichier_impossible_a_ecrire(qtbot, contexte, serveur, monkeypatch, tmp_path):  # noqa: F811
    contexte.erreur.disconnect()
    vue = VueRapports(contexte)
    qtbot.addWidget(vue)
    with qtbot.waitSignal(contexte.erreur) as signal:
        editer_rapport(vue, serveur, monkeypatch, tmp_path / "absent" / "droits.pdf")
    assert "fermez-le" in signal.args[0]
