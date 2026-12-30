"""Supervision : constats, sauvegardes et demande de copie, face au faux serveur."""

from datetime import timedelta

import pytest
from PySide6.QtWidgets import QLabel
from test_ecrans import INSTANT, contexte, serveur  # noqa: F401
from transivar_desktop import theme
from transivar_desktop.noyau.client_api import ServeurInjoignable
from transivar_desktop.vues.composants import Pastille
from transivar_desktop.vues.supervision import CHEMIN, VueSupervision
from transivar_shared.supervision import (
    Controle,
    NatureSauvegarde,
    Niveau,
    SauvegardeLecture,
    StatutSauvegarde,
    Supervision,
)


def etat(niveau=Niveau.BON, demandee=False):
    return Supervision(
        heure=INSTANT,
        copie_demandee=demandee,
        controles=[
            Controle(intitule="Copie complète", niveau=Niveau.BON, constat="Réussie."),
            Controle(
                intitule="Disque des documents",
                niveau=niveau,
                constat="2,0 Go libres.",
                conseil="" if niveau is Niveau.BON else "Libérez de la place.",
            ),
        ],
        sauvegardes=[
            SauvegardeLecture(
                nature=NatureSauvegarde.COPIE,
                statut=StatutSauvegarde.REUSSIE,
                nom="x",
                debut=INSTANT,
                fin=INSTANT + timedelta(seconds=42),
                taille=12_340_000,
                message=None,
            ),
            SauvegardeLecture(
                nature=NatureSauvegarde.VERIFICATION,
                statut=StatutSauvegarde.EN_COURS,
                nom="",
                debut=INSTANT,
                fin=None,
                taille=0,
                message=None,
            ),
        ],
    )


@pytest.fixture
def vue(qtbot, contexte, serveur):  # noqa: F811
    serveur.reponses["GET", CHEMIN] = etat()
    vue = VueSupervision(contexte)
    qtbot.addWidget(vue)
    vue.show()
    return vue


def affiches(vue):
    return [e.text() for e in vue.findChildren(QLabel) if not e.isHidden()]


def test_tout_va_bien(vue):
    assert vue.resume.text().startswith("Tout est normal.")
    table = vue.sauvegardes
    assert [table.item(0, i).text() for i in (1, 2, 3, 4)] == [
        "Copie complète",
        "Réussie",
        "42 s",
        "12,3 Mo",
    ]
    assert [table.item(1, i).text() for i in (2, 3, 4)] == ["En cours", "", ""]


def test_anomalie_dite_en_mots(vue, serveur, qtbot):  # noqa: F811
    serveur.reponses["GET", CHEMIN] = etat(Niveau.CRITIQUE)
    vue.charger()
    assert vue.resume.text().startswith("1 point à regarder.")
    attendu = "À traiter. 2,0 Go libres.\nLibérez de la place."
    # La mise en page montre les nouvelles lignes au tour suivant de la boucle Qt.
    qtbot.waitUntil(lambda: attendu in affiches(vue))
    visibles = [p for p in vue.findChildren(Pastille) if not p.isHidden()]
    assert [(p.couleur, p.accessibleName()) for p in visibles] == [
        (theme.VERT, "Normal"),
        (theme.ROUGE, "À traiter"),
    ]


def test_demande_de_copie(vue, serveur):  # noqa: F811
    serveur.reponses["POST", f"{CHEMIN}/copie"] = etat(demandee=True)
    vue.copier.click()
    assert vue.copier.text() == "Copie demandée"
    assert not vue.copier.isEnabled()


def test_serveur_injoignable_garde_le_dernier_constat(vue, serveur, qtbot):  # noqa: F811
    serveur.reponses["GET", CHEMIN] = ServeurInjoignable("Injoignable.")
    vue.charger()
    assert vue.erreur.text() == "Injoignable."
    assert not vue.erreur.isHidden()
    qtbot.waitUntil(lambda: "Réussie." in affiches(vue))
