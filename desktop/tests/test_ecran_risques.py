"""Risques de retard : liste, détail et panneau du dossier, face au faux serveur."""

from uuid import uuid4

from PySide6.QtWidgets import QLabel, QPushButton
from test_ecrans import contexte, ouvrir_dossier, serveur  # noqa: F401
from transivar_desktop.noyau.client_api import ServeurInjoignable
from transivar_desktop.vues import risques as ecran
from transivar_desktop.vues.dossier import ONGLETS, VueDossier
from transivar_desktop.vues.risques import DetailRisque, VueRisques
from transivar_shared.commun import Page
from transivar_shared.risques import (
    BAREME,
    CodeFacteur,
    FacteurLecture,
    RisqueDossier,
    RisqueLecture,
)

DECLARATION = FacteurLecture(
    code=CodeFacteur.DECLARATION, poids=30, cause="Rien n'est déposé.", action="Déposer."
)
PIECES = FacteurLecture(code=CodeFacteur.PIECES, poids=20, cause="2 pièces.", action="Demander.")


def risque(*facteurs, numero="TUN-IMP-2026-00001", score=None):
    return RisqueDossier(
        dossier_id=uuid4(),
        dossier_numero=numero,
        client="Textiles",
        score=score or sum(f.poids for f in facteurs),
        facteurs=list(facteurs),
    )


def textes(vue):
    return [e.text() for e in vue.findChildren(QLabel) if not e.isHidden()]


def cliquer(vue, libelle):
    next(b for b in vue.findChildren(QPushButton) if b.text() == libelle).click()


def test_liste_explique_le_premier_dossier(qtbot, contexte, serveur):  # noqa: F811
    haut, bas = risque(DECLARATION, PIECES), risque(PIECES, numero="TUN-IMP-2026-00002")
    serveur.reponses["GET", "/risques"] = Page(elements=[haut, bas], total=2, page=1, taille=50)
    vue = VueRisques(contexte)
    qtbot.addWidget(vue)
    vue.show()
    table = vue.liste.table
    assert [table.item(0, i).text() for i in (0, 1, 2, 4)] == [
        "50",
        "Risque élevé",
        haut.dossier_numero,
        "Déclaration non déposée",
    ]
    affiches = textes(vue.detail)
    assert "Risque élevé : 50 sur 100" in affiches
    for facteur in haut.facteurs:
        assert {f"+{facteur.poids}", facteur.cause, f"À faire : {facteur.action}"} <= set(affiches)
    with qtbot.waitSignal(contexte.dossier_demande) as signal:
        cliquer(vue.detail, "Ouvrir « Déclarations »")
    assert signal.args == [haut.dossier_id, "Déclarations"]

    table.selectRow(1)
    assert "Risque faible : 20 sur 100" in textes(vue.detail)
    with qtbot.waitSignal(contexte.dossier_demande) as signal:
        table.ouvert.emit(bas)
    assert signal.args == [bas.dossier_id, "Résumé"]


def test_filtre_sans_resultat(qtbot, contexte, serveur):  # noqa: F811
    serveur.reponses["GET", "/risques"] = Page(
        elements=[risque(PIECES)], total=1, page=1, taille=50
    )
    vue = VueRisques(contexte)
    qtbot.addWidget(vue)
    vue.show()
    assert vue.cadre.isVisible()
    serveur.reponses["GET", "/risques"] = Page(elements=[], total=0, page=1, taille=50)
    vue.niveau.setCurrentIndex(1)
    assert serveur.appels[-1][3]["niveau"] == "eleve"
    assert not vue.cadre.isVisible()
    assert vue.liste.message.text().startswith("Aucun dossier à risque")


def _panneau(qtbot, contexte, serveur, reponse, statut="ouvert"):  # noqa: F811
    vue, _, base = ouvrir_dossier(qtbot, contexte, serveur, statut=statut)
    serveur.reponses["GET", f"{base}/risque"] = reponse
    vue = VueDossier(contexte, vue.dossier)
    qtbot.addWidget(vue)
    return vue, vue.onglets.widget(0).findChild(DetailRisque)


def test_panneau_du_dossier_mene_a_l_action(qtbot, contexte, serveur):  # noqa: F811
    lu = RisqueLecture(score=50, facteurs=[DECLARATION, PIECES])
    vue, detail = _panneau(qtbot, contexte, serveur, lu)
    assert detail.resume.text() == "Risque élevé : 50 sur 100"
    cliquer(detail, "Ouvrir « Documents »")
    assert vue.onglets.tabText(vue.onglets.currentIndex()) == "Documents"


def test_panneau_sans_facteur_ou_sans_reponse(qtbot, contexte, serveur):  # noqa: F811
    attendus = {
        "Aucun risque relevé": RisqueLecture(score=0, facteurs=[]),
        "Pas encore évalué": None,
        "Hors ligne": ServeurInjoignable("Hors ligne."),
    }
    for debut, reponse in attendus.items():
        detail = _panneau(qtbot, contexte, serveur, reponse)[1]
        assert detail.resume.text().startswith(debut)


def test_dossier_cloture_sans_panneau(qtbot, contexte, serveur):  # noqa: F811
    assert _panneau(qtbot, contexte, serveur, None, "cloture")[1] is None


def test_somme_au_dela_du_plafond(qtbot):
    detail = DetailRisque(lambda _: None)
    qtbot.addWidget(detail)
    detail.remplir(RisqueLecture(score=100, facteurs=[DECLARATION] * 4))
    assert "Les points font 120 : le score s'arrête à 100." in textes(detail)


def test_bareme_complet_et_onglets_connus(qtbot, monkeypatch):
    messages = []
    monkeypatch.setattr(ecran, "informer", lambda _, message: messages.append(message))
    ecran.expliquer(None)
    assert all(r.explication in messages[0] for r in BAREME.values())
    assert {r.onglet for r in BAREME.values()} <= {nom for nom, _ in ONGLETS}
