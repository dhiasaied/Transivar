"""Tableau paginé par le serveur."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from transivar_shared.commun import Page

from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte, message_erreur
from transivar_desktop.vues.composants import texte


@dataclass(frozen=True)
class Colonne:
    titre: str
    valeur: Callable[[Any], str]
    largeur: int | None = None
    a_droite: bool = False
    couleur: Callable[[Any], str | None] | None = None


class Tableau(QTableWidget):
    """Liste en lecture seule ; double-clic ou Entrée ouvre la ligne."""

    ouvert = Signal(object)
    choisi = Signal(object)

    def __init__(self, colonnes: Sequence[Colonne]) -> None:
        super().__init__(0, len(colonnes))
        self._colonnes = colonnes
        self.elements: list[Any] = []
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(40)
        self.setShowGrid(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setTabKeyNavigation(False)
        self.setWordWrap(False)
        entete = self.horizontalHeader()
        entete.setHighlightSections(False)
        entete.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for i, colonne in enumerate(colonnes):
            if colonne.largeur:
                self.setColumnWidth(i, colonne.largeur)
            else:
                entete.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
            titre = QTableWidgetItem(colonne.titre)
            if colonne.a_droite:
                titre.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.setHorizontalHeaderItem(i, titre)
        self.cellActivated.connect(lambda ligne, _: self.ouvert.emit(self.elements[ligne]))
        self.itemSelectionChanged.connect(lambda: self.choisi.emit(self.selection))

    @property
    def selection(self) -> Any | None:
        lignes = self.selectionModel().selectedRows()
        return self.elements[lignes[0].row()] if lignes else None

    def remplir(self, elements: Sequence[Any]) -> None:
        self.clearSelection()
        self.elements = list(elements)
        self.setRowCount(len(elements))
        for i, element in enumerate(elements):
            for j, colonne in enumerate(self._colonnes):
                contenu = colonne.valeur(element)
                case = QTableWidgetItem(contenu)
                case.setToolTip(contenu if len(contenu) > 30 else "")
                if colonne.a_droite:
                    case.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                if colonne.couleur and (teinte := colonne.couleur(element)):
                    case.setForeground(QColor(teinte))
                self.setItem(i, j, case)
        self.choisi.emit(None)


class TableauPagine(QWidget):
    TAILLE = 50

    def __init__(
        self,
        contexte: Contexte,
        colonnes: Sequence[Colonne],
        charger: Callable[[ClientApi, int, int], Page[Any]],
        vide: str,
    ) -> None:
        super().__init__()
        self._contexte, self._charger, self._vide = contexte, charger, vide
        self._page, self._demande = 1, 0
        self.table = Tableau(colonnes)
        self.message = texte(nom="discret")
        self.compte = texte(nom="discret")
        self.precedent = QPushButton("Précédent")
        self.precedent.clicked.connect(lambda: self.actualiser(self._page - 1))
        self.suivant = QPushButton("Suivant")
        self.suivant.clicked.connect(lambda: self.actualiser(self._page + 1))
        pied = QHBoxLayout()
        pied.addWidget(self.compte, 1)
        pied.addWidget(self.precedent)
        pied.addWidget(self.suivant)
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        page.addWidget(self.message)
        page.addWidget(self.table, 1)
        page.addLayout(pied)
        self.message.setText("Chargement…")
        self.precedent.hide()
        self.suivant.hide()

    def showEvent(self, evenement: QShowEvent) -> None:
        super().showEvent(evenement)
        # Un écran affiché montre toujours des données récentes.
        self.actualiser()

    def actualiser(self, page: int | None = None) -> None:
        numero = max(1, page or self._page)
        self._demande += 1
        demande, charger = self._demande, self._charger

        def recevoir(resultat: Page[Any]) -> None:
            if demande != self._demande:
                return
            pages = max(1, -(-resultat.total // resultat.taille))
            if numero > pages:
                self.actualiser(pages)
                return
            self._page = numero
            self.table.remplir(resultat.elements)
            self.message.setObjectName("discret")
            self.message.style().polish(self.message)
            self.message.setText("" if resultat.total else self._vide)
            self.message.setVisible(not resultat.total)
            suffixe = f", page {numero} sur {pages}" if pages > 1 else ""
            pluriel = "s" if resultat.total > 1 else ""
            self.compte.setText(f"{resultat.total} résultat{pluriel}{suffixe}")
            self.precedent.setVisible(pages > 1)
            self.suivant.setVisible(pages > 1)
            self.precedent.setEnabled(numero > 1)
            self.suivant.setEnabled(numero < pages)

        def echouer(erreur: Exception) -> None:
            if demande == self._demande:
                self.message.setObjectName("erreur")
                self.message.style().polish(self.message)
                self.message.setText(message_erreur(erreur))
                self.message.show()

        self._contexte.executer(
            lambda client: charger(client, numero, self.TAILLE), recevoir, echouer
        )
