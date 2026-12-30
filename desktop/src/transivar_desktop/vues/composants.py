"""Petits éléments communs aux écrans."""

from collections.abc import Callable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget
from transivar_shared import NOM_APPLICATION

from transivar_desktop import theme


class Pastille(QWidget):
    """Point de couleur, toujours accompagné d'un texte."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(12, 12)
        self._couleur = theme.NEUTRE

    @property
    def couleur(self) -> str:
        return self._couleur

    def colorer(self, couleur: str) -> None:
        self._couleur = couleur
        self.update()

    def paintEvent(self, _: QPaintEvent) -> None:
        with QPainter(self) as peintre:
            peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
            peintre.setPen(Qt.PenStyle.NoPen)
            peintre.setBrush(QColor(self._couleur))
            peintre.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))


def texte(contenu: str = "", nom: str = "") -> QLabel:
    etiquette = QLabel(contenu)
    etiquette.setObjectName(nom)
    etiquette.setWordWrap(True)
    # Un message venu du serveur ne doit jamais être interprété comme du HTML.
    etiquette.setTextFormat(Qt.TextFormat.PlainText)
    return etiquette


def trait() -> QFrame:
    ligne = QFrame()
    ligne.setObjectName("trait")
    ligne.setFixedHeight(1)
    return ligne


def bouton(
    libelle: str, action: Callable[[], object], nom: str = "", visible: bool = True
) -> QPushButton:
    element = QPushButton(libelle)
    element.setObjectName(nom)
    element.clicked.connect(lambda: action())
    element.setVisible(visible)
    return element


def rangee(*elements: QWidget | None) -> QHBoxLayout:
    """Aligne des éléments ; ``None`` marque l'espace libre."""
    ligne = QHBoxLayout()
    ligne.setSpacing(10)
    for element in elements:
        if element is None:
            ligne.addStretch(1)
        else:
            ligne.addWidget(element)
    if None not in elements:
        # Le premier élément prend la place libre : les boutons gardent leur taille.
        ligne.setStretch(0, 1)
    return ligne


def confirmer(parent: QWidget, question: str, action: str) -> bool:
    boite = QMessageBox(QMessageBox.Icon.NoIcon, NOM_APPLICATION, question, parent=parent)
    boite.setTextFormat(Qt.TextFormat.PlainText)
    oui = boite.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    boite.setDefaultButton(boite.addButton("Annuler", QMessageBox.ButtonRole.RejectRole))
    boite.exec()
    return boite.clickedButton() is oui


def informer(parent: QWidget, message: str) -> None:
    boite = QMessageBox(QMessageBox.Icon.NoIcon, NOM_APPLICATION, message, parent=parent)
    boite.setTextFormat(Qt.TextFormat.PlainText)
    boite.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    boite.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    boite.open()
