"""Contrôles du serveur et sauvegardes ; réservé aux administrateurs."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QFrame, QGridLayout, QScrollArea, QVBoxLayout, QWidget
from transivar_shared.supervision import (
    Controle,
    Niveau,
    SauvegardeLecture,
    StatutSauvegarde,
    Supervision,
)

from transivar_desktop import theme
from transivar_desktop.noyau.contexte import Contexte, message_erreur
from transivar_desktop.noyau.formats import moment
from transivar_desktop.vues.composants import Pastille, bouton, rangee, texte
from transivar_desktop.vues.tableau import Colonne, Tableau

CHEMIN = "/administration/supervision"
INTERVALLE = 60_000
COULEURS = {
    Niveau.BON: theme.VERT,
    Niveau.ATTENTION: theme.ORANGE,
    Niveau.CRITIQUE: theme.ROUGE,
}
STATUTS = {
    StatutSauvegarde.EN_COURS: None,
    StatutSauvegarde.REUSSIE: theme.VERT,
    StatutSauvegarde.ECHOUEE: theme.ROUGE,
}


def _statut(sauvegarde: SauvegardeLecture) -> str:
    return sauvegarde.statut.libelle


def _couleur(sauvegarde: SauvegardeLecture) -> str | None:
    return STATUTS[sauvegarde.statut]


def _duree(sauvegarde: SauvegardeLecture) -> str:
    if sauvegarde.fin is None:
        return ""
    secondes = round((sauvegarde.fin - sauvegarde.debut).total_seconds())
    return f"{secondes} s" if secondes < 120 else f"{secondes // 60} min"


def _taille(sauvegarde: SauvegardeLecture) -> str:
    if not sauvegarde.taille:
        return ""
    mo = sauvegarde.taille / 1e6
    return (f"{mo:.1f} Mo" if mo < 1000 else f"{mo / 1000:.1f} Go").replace(".", ",")


class VueSupervision(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self.resume = texte(nom="discret")
        self.erreur = texte(nom="alerte")
        self.erreur.hide()
        self.copier = bouton("Demander une copie", self._demander, "principal")
        self.copier.setEnabled(False)

        panneau = QFrame()
        panneau.setObjectName("panneau")
        self.grille = QGridLayout(panneau)
        self.grille.setContentsMargins(20, 16, 20, 16)
        self.grille.setHorizontalSpacing(12)
        self.grille.setVerticalSpacing(10)
        self.grille.setColumnMinimumWidth(1, 180)
        self.grille.setColumnStretch(2, 1)

        self.sauvegardes = Tableau(
            [
                Colonne("Début", lambda s: moment(s.debut), 140),
                Colonne("Opération", lambda s: s.nature.libelle, 165),
                Colonne("État", _statut, 90, couleur=_couleur),
                Colonne("Durée", _duree, 70, True),
                Colonne("Taille", _taille, 85, True),
                Colonne("Résultat", lambda s: s.message or ""),
            ]
        )
        self.sauvegardes.setMinimumHeight(220)

        contenu = QWidget()
        contenu.setObjectName("contenu")
        page = QVBoxLayout(contenu)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        entete = rangee(
            texte("Supervision", "titre"), bouton("Actualiser", self.charger), self.copier
        )
        page.addLayout(entete)
        page.addWidget(self.resume)
        page.addWidget(self.erreur)
        page.addWidget(panneau)
        page.addSpacing(6)
        page.addWidget(texte("Dernières sauvegardes", "intitule"))
        page.addWidget(self.sauvegardes, 1)
        defilement = QScrollArea()
        defilement.setWidgetResizable(True)
        defilement.setFrameShape(QFrame.Shape.NoFrame)
        defilement.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        defilement.setWidget(contenu)
        cadre = QVBoxLayout(self)
        cadre.setContentsMargins(0, 0, 0, 0)
        cadre.addWidget(defilement)

        self._minuterie = QTimer(self, interval=INTERVALLE)
        self._minuterie.timeout.connect(self._rafraichir)
        self._minuterie.start()

    def showEvent(self, evenement: QShowEvent) -> None:
        super().showEvent(evenement)
        self.charger()

    def _rafraichir(self) -> None:
        if self.isVisible():
            self.charger()

    def charger(self) -> None:
        self._contexte.executer(
            lambda client: client.lire(CHEMIN, Supervision), self._montrer, self._signaler
        )

    def _demander(self) -> None:
        self.copier.setEnabled(False)
        self._contexte.executer(
            lambda client: client.envoyer("POST", f"{CHEMIN}/copie", Supervision),
            self._montrer,
            self._signaler,
        )

    def _signaler(self, erreur: Exception) -> None:
        # Les anciens constats restent, mais datés : rien n'indique qu'ils sont encore vrais.
        self.erreur.setText(message_erreur(erreur))
        self.erreur.show()

    def _montrer(self, supervision: Supervision) -> None:
        self.erreur.hide()
        nombre = supervision.anomalies
        if not nombre:
            bilan = "Tout est normal."
        else:
            bilan = f"{nombre} point{'s' if nombre > 1 else ''} à regarder."
        self.resume.setText(f"{bilan} Contrôle du {moment(supervision.heure)}.")
        self.copier.setEnabled(not supervision.copie_demandee)
        self.copier.setText(
            "Copie demandée" if supervision.copie_demandee else "Demander une copie"
        )
        while (ancien := self.grille.takeAt(0)) is not None:
            if element := ancien.widget():
                element.hide()
                element.deleteLater()
        for rang, controle in enumerate(supervision.controles):
            self._ajouter(rang, controle)
        self.sauvegardes.remplir(supervision.sauvegardes)

    def _ajouter(self, rang: int, controle: Controle) -> None:
        pastille = Pastille()
        pastille.colorer(COULEURS[controle.niveau])
        # La couleur seule ne suffit pas : un lecteur d'écran et une infobulle disent le niveau.
        pastille.setAccessibleName(controle.niveau.libelle)
        pastille.setToolTip(controle.niveau.libelle)
        haut = Qt.AlignmentFlag.AlignTop
        # Descendue à mi-hauteur de la première ligne de texte.
        porteur = QWidget()
        marge = QVBoxLayout(porteur)
        marge.setContentsMargins(0, (self.fontMetrics().height() - pastille.height()) // 2, 0, 0)
        marge.addWidget(pastille)
        self.grille.addWidget(porteur, rang, 0, haut)
        self.grille.addWidget(texte(controle.intitule, "intitule"), rang, 1, haut)
        constat = controle.constat
        if controle.niveau is not Niveau.BON:
            constat = f"{controle.niveau.libelle}. {constat}"
        if controle.conseil:
            constat += f"\n{controle.conseil}"
        self.grille.addWidget(texte(constat), rang, 2, haut)
