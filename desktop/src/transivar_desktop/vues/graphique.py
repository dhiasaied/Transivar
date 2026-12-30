"""Barres groupées par mois, avec le détail au survol."""

from collections.abc import Sequence
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from transivar_desktop import theme

GAUCHE, HAUT, BAS = 34, 12, 24
LARGEUR_LIBELLE = 32


@dataclass(frozen=True)
class Groupe:
    libelle: str
    detail: str
    valeurs: tuple[int, ...]


def graduer(maximum: int) -> tuple[int, int]:
    """Pas et sommet de l'axe, en nombres ronds, pour quatre intervalles au plus."""
    pas = 1
    while maximum > 4 * pas:
        # 1, 2, 5, 10, 20, 50…
        pas = pas * 5 // 2 if str(pas).startswith("2") else pas * 2
    return pas, max(pas, -(-maximum // pas) * pas)


class Barres(QWidget):
    def __init__(self, couleurs: Sequence[str]) -> None:
        super().__init__()
        self._couleurs = [QColor(c) for c in couleurs]
        self.groupes: list[Groupe] = []
        self._survol = -1
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(150)

    def sizeHint(self) -> QSize:
        return QSize(420, 190)

    def remplir(self, groupes: Sequence[Groupe], titre: str) -> None:
        self.groupes = list(groupes)
        self.setAccessibleName(titre)
        # Un lecteur d'écran reçoit les mêmes valeurs que le survol.
        self.setAccessibleDescription(". ".join(g.detail for g in groupes))
        self.update()

    def _pas(self) -> float:
        return (self.width() - GAUCHE) / max(1, len(self.groupes))

    def _rang(self, x: float) -> int:
        rang = int((x - GAUCHE) // self._pas())
        return rang if x >= GAUCHE and rang < len(self.groupes) else -1

    def mouseMoveEvent(self, evenement: QMouseEvent) -> None:
        rang = self._rang(evenement.position().x())
        if rang != self._survol:
            self._survol = rang
            self.update()
        if rang >= 0:
            position = evenement.globalPosition().toPoint()
            QToolTip.showText(position, self.groupes[rang].detail, self)

    def leaveEvent(self, _: QEvent) -> None:
        self._survol = -1
        self.update()

    def paintEvent(self, _: QPaintEvent) -> None:
        if not self.groupes:
            return
        pas, sommet = graduer(max(max(g.valeurs) for g in self.groupes))
        base = self.height() - BAS
        echelle = (base - HAUT) / sommet
        with QPainter(self) as peintre:
            peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
            police = QFont(self.font())
            police.setPointSizeF(8.5)
            peintre.setFont(police)
            for valeur in range(0, sommet + 1, pas):
                y = base - valeur * echelle
                peintre.setPen(QPen(QColor(theme.TRAIT), 1))
                peintre.drawLine(QPointF(GAUCHE, y), QPointF(self.width(), y))
                peintre.setPen(QColor(theme.ENCRE_DOUCE))
                zone = QRectF(0, y - 9, GAUCHE - 8, 18)
                droite = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                peintre.drawText(zone, droite, str(valeur))
            for rang, groupe in enumerate(self.groupes):
                self._dessiner(peintre, rang, groupe, base, echelle)

    def _dessiner(
        self, peintre: QPainter, rang: int, groupe: Groupe, base: float, echelle: float
    ) -> None:
        pas = self._pas()
        debut = GAUCHE + rang * pas
        if rang == self._survol:
            fond = QRectF(debut, HAUT, pas, base - HAUT)
            peintre.fillRect(fond, QColor(theme.ACCENT_PALE))
        nombre = len(groupe.valeurs)
        largeur = min(20.0, (pas * 0.66 - 2 * (nombre - 1)) / nombre)
        x = debut + (pas - largeur * nombre - 2 * (nombre - 1)) / 2
        for valeur, couleur in zip(groupe.valeurs, self._couleurs, strict=True):
            hauteur = valeur * echelle
            if hauteur:
                # Arrondi en haut seulement : la barre part franchement de l'axe.
                rayon = min(4.0, hauteur, largeur / 2)
                haut = QPainterPath()
                haut.addRoundedRect(QRectF(x, base - hauteur, largeur, hauteur), rayon, rayon)
                pied = QPainterPath()
                pied.addRect(QRectF(x, base - hauteur / 2, largeur, hauteur / 2))
                peintre.fillPath(haut.united(pied), couleur)
            x += largeur + 2
        # Faute de place, un mois sur deux, en gardant le dernier.
        if pas < LARGEUR_LIBELLE and (len(self.groupes) - 1 - rang) % 2:
            return
        peintre.setPen(QColor(theme.ENCRE_DOUCE))
        zone = QRectF(debut - pas / 2, base + 4, 2 * pas, BAS - 4)
        peintre.drawText(zone, Qt.AlignmentFlag.AlignCenter, groupe.libelle)
