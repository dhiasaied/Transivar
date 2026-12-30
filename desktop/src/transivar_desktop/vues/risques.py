"""Risque de retard : score, causes et actions, dans un dossier et pour toute l'activité."""

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from transivar_shared.commun import Page
from transivar_shared.risques import (
    BAREME,
    SCORE_MAX,
    SEUIL_ELEVE,
    SEUIL_MOYEN,
    FacteurLecture,
    Niveau,
    RisqueDossier,
    RisqueLecture,
)

from transivar_desktop import theme
from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte, message_erreur
from transivar_desktop.vues.composants import Pastille, bouton, informer, rangee, texte, trait
from transivar_desktop.vues.tableau import Colonne, TableauPagine

COULEURS = {
    Niveau.AUCUN: theme.VERT,
    Niveau.FAIBLE: theme.NEUTRE,
    Niveau.MOYEN: theme.ORANGE,
    Niveau.ELEVE: theme.ROUGE,
}
EXPLICATION = (
    f"Le score additionne les points ci-dessous et s'arrête à {SCORE_MAX}. "
    f"Le risque est moyen à partir de {SEUIL_MOYEN} et élevé à partir de {SEUIL_ELEVE}. "
    "Aucune intelligence artificielle n'intervient."
)
SCORE = Colonne("Score", lambda r: str(r.score), 65, True, lambda r: COULEURS[r.niveau])
NIVEAU = Colonne("Niveau", lambda r: r.niveau.libelle, 120, couleur=lambda r: COULEURS[r.niveau])
DOSSIER = Colonne("Dossier", lambda r: r.dossier_numero, 155)
CAUSE = Colonne("Cause principale", lambda r: principal(r).libelle)


def principal(risque: RisqueLecture) -> FacteurLecture:
    return risque.facteurs[0]


def resumer(risque: RisqueLecture) -> str:
    if risque.niveau is Niveau.AUCUN:
        return risque.niveau.libelle
    return f"{risque.niveau.libelle} : {risque.score} sur {SCORE_MAX}"


def expliquer(parent: QWidget) -> None:
    regles = [f"{r.libelle} : {r.explication}" for r in BAREME.values()]
    informer(parent, "\n\n".join([EXPLICATION, *regles]))


class DetailRisque(QWidget):
    """Score puis, pour chaque facteur, ses points, sa cause et l'action conseillée."""

    def __init__(self, ouvrir: Callable[[str], None]) -> None:
        super().__init__()
        self._ouvrir = ouvrir
        self.pastille = Pastille()
        self.resume = texte(nom="intitule")
        self.lignes = QVBoxLayout()
        self.lignes.setSpacing(10)
        entete = rangee(
            self.pastille,
            self.resume,
            bouton("Comprendre le score", lambda: expliquer(self), "lien"),
        )
        entete.setStretch(0, 0)
        entete.setStretch(1, 1)
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(8)
        page.addLayout(entete)
        page.addLayout(self.lignes)

    def annoncer(self, message: str) -> None:
        self._vider()
        self.pastille.hide()
        self.resume.setObjectName("discret")
        self.resume.style().polish(self.resume)
        self.resume.setText(message)

    def remplir(self, risque: RisqueLecture) -> None:
        self._vider()
        self.pastille.show()
        self.pastille.colorer(COULEURS[risque.niveau])
        self.resume.setObjectName("intitule")
        self.resume.style().polish(self.resume)
        self.resume.setText(resumer(risque))
        for facteur in risque.facteurs:
            self.lignes.addWidget(self._ligne(facteur))
        somme = sum(f.poids for f in risque.facteurs)
        if somme > risque.score:
            self.lignes.addWidget(
                texte(f"Les points font {somme} : le score s'arrête à {SCORE_MAX}.", "discret")
            )

    def _vider(self) -> None:
        while (ancienne := self.lignes.takeAt(0)) is not None:
            if element := ancienne.widget():
                element.hide()
                element.deleteLater()

    def _ligne(self, facteur: FacteurLecture) -> QWidget:
        ligne = QWidget()
        points = texte(f"+{facteur.poids}", "intitule")
        points.setAccessibleName(f"{facteur.poids} points")
        points.setFixedWidth(38)
        nom = texte(facteur.libelle, "intitule")
        contenu = QVBoxLayout()
        contenu.setSpacing(3)
        contenu.addLayout(
            rangee(
                nom,
                bouton(
                    f"Ouvrir « {facteur.onglet} »", lambda: self._ouvrir(facteur.onglet), "lien"
                ),
            )
        )
        contenu.addWidget(texte(facteur.cause))
        contenu.addWidget(texte(f"À faire : {facteur.action}"))
        cote = QHBoxLayout()
        cote.addWidget(points, 0, Qt.AlignmentFlag.AlignTop)
        cote.addLayout(contenu, 1)
        # Aligne les points sur l'intitulé, dont la ligne a la hauteur du bouton.
        points.setContentsMargins(0, 7, 0, 0)
        page = QVBoxLayout(ligne)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(6)
        page.addWidget(trait())
        page.addLayout(cote)
        return ligne


class PanneauRisque(QFrame):
    """Risque d'un dossier ouvert, lu à part pour ne pas retarder le reste."""

    def __init__(self, contexte: Contexte, dossier_id: Any, ouvrir: Callable[[str], None]) -> None:
        super().__init__()
        self.setObjectName("panneau")
        self.detail = DetailRisque(ouvrir)
        colonne = QVBoxLayout(self)
        colonne.setContentsMargins(18, 14, 18, 14)
        colonne.setSpacing(6)
        colonne.addWidget(texte("Risque de retard", "section"))
        colonne.addWidget(self.detail)
        self.detail.annoncer("Chargement…")
        chemin = f"/dossiers/{dossier_id}/risque"
        contexte.executer(
            lambda client: client.lire(chemin, RisqueLecture | None),  # type: ignore[arg-type]
            self._montrer,
            lambda erreur: self.detail.annoncer(message_erreur(erreur)),
        )

    def _montrer(self, risque: RisqueLecture | None) -> None:
        if risque is None:
            self.detail.annoncer("Pas encore évalué : le calcul se fait en quelques minutes.")
        else:
            self.detail.remplir(risque)


class VueRisques(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self.choisi: RisqueDossier | None = None
        self.recherche = QLineEdit()
        self.recherche.setPlaceholderText("Dossier ou client")
        self.recherche.setAccessibleName("Rechercher")
        self.recherche.setClearButtonEnabled(True)
        self.niveau = QComboBox()
        self.niveau.setAccessibleName("Niveau")
        self.niveau.addItem("Tous les niveaux", None)
        for niveau in (Niveau.ELEVE, Niveau.MOYEN, Niveau.FAIBLE):
            self.niveau.addItem(niveau.libelle, niveau.value)
        self.liste = TableauPagine(
            contexte,
            [
                SCORE,
                NIVEAU,
                DOSSIER,
                Colonne("Client", lambda r: r.client),
                CAUSE,
            ],
            self._charger,
            "Aucun dossier à risque pour ces filtres.",
        )
        attente = QTimer(self, singleShot=True, interval=250)
        attente.timeout.connect(lambda: self.liste.actualiser(1))
        self.recherche.textChanged.connect(lambda _: attente.start())
        self.niveau.currentIndexChanged.connect(lambda _: self.liste.actualiser(1))
        self.liste.table.ouvert.connect(lambda r: self._ouvrir("Résumé"))
        self.liste.table.choisi.connect(self._choisir)

        self.titre = texte(nom="section")
        self.detail = DetailRisque(self._ouvrir)
        contenu = QWidget()
        colonne = QVBoxLayout(contenu)
        colonne.setContentsMargins(18, 14, 18, 14)
        colonne.addWidget(self.titre)
        colonne.addWidget(self.detail)
        colonne.addStretch(1)
        self.cadre = QScrollArea()
        self.cadre.setObjectName("panneau")
        self.cadre.setWidgetResizable(True)
        self.cadre.setWidget(contenu)

        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        page.addWidget(texte("Risques de retard", "titre"))
        filtres = rangee(self.recherche, self.niveau)
        filtres.setStretch(0, 1)
        page.addLayout(filtres)
        page.addWidget(self.liste, 1)
        page.addWidget(self.cadre, 1)
        self.cadre.hide()

    def _charger(self, client: ClientApi, page: int, taille: int) -> Page[RisqueDossier]:
        return client.lire(
            "/risques",
            Page[RisqueDossier],
            page=page,
            taille=taille,
            q=self.recherche.text().strip(),
            niveau=self.niveau.currentData(),
        )

    def _choisir(self, risque: RisqueDossier | None) -> None:
        table = self.liste.table
        if risque is None and table.elements:
            # Le dossier le plus à risque s'explique sans attendre un clic.
            table.selectRow(0)
            risque = table.elements[0]
        self.choisi = risque
        self.cadre.setVisible(risque is not None)
        if risque:
            self.titre.setText(f"{risque.dossier_numero}, {risque.client}")
            self.detail.remplir(risque)

    def _ouvrir(self, onglet: str) -> None:
        if self.choisi:
            self._contexte.dossier_demande.emit(self.choisi.dossier_id, onglet)
