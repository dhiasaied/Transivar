"""Écran « État du système »."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from transivar_shared import VERSION
from transivar_shared.systeme import EtatBase, EtatStructure

from transivar_desktop import theme
from transivar_desktop.noyau.surveillance import Constat, Situation, Surveillance
from transivar_desktop.vues.composants import Pastille, texte, trait

COULEURS = {
    Situation.INCONNUE: theme.NEUTRE,
    Situation.PRET: theme.VERT,
    Situation.LIMITE: theme.ORANGE,
    Situation.HORS_LIGNE: theme.ROUGE,
}

STRUCTURES = {
    EtatStructure.A_JOUR: ("À jour", theme.VERT),
    EtatStructure.A_MIGRER: ("Mise à jour à terminer", theme.ORANGE),
    EtatStructure.INCONNUE: ("Non vérifiée", theme.NEUTRE),
}


class LigneEtat:
    """Une ligne « élément, état » du tableau."""

    def __init__(self, grille: QGridLayout, rang: int, intitule: str) -> None:
        self.pastille = Pastille()
        self.valeur = texte()
        grille.addWidget(texte(intitule, "intitule"), rang, 0)
        grille.addWidget(self.pastille, rang, 1, Qt.AlignmentFlag.AlignVCenter)
        grille.addWidget(self.valeur, rang, 2)

    def afficher(self, valeur: str, couleur: str) -> None:
        self.valeur.setText(valeur)
        self.pastille.colorer(couleur)


class VueEtatSysteme(QWidget):
    def __init__(self, surveillance: Surveillance) -> None:
        super().__init__()
        self._surveillance = surveillance

        self.pastille = Pastille()
        self.constat = texte(nom="constat")
        self.conseil = texte(nom="discret")
        self.heure = texte(nom="discret")
        self.bouton = QPushButton("Vérifier maintenant")
        self.bouton.clicked.connect(surveillance.controler)

        resume = QHBoxLayout()
        resume.setSpacing(12)
        resume.addWidget(self.pastille)
        resume.addWidget(self.constat, 1)
        resume.addWidget(self.bouton)

        panneau = QFrame()
        panneau.setObjectName("panneau")
        grille = QGridLayout(panneau)
        grille.setContentsMargins(20, 18, 20, 18)
        grille.setHorizontalSpacing(12)
        grille.setVerticalSpacing(14)
        grille.setColumnMinimumWidth(0, 190)
        grille.setColumnStretch(2, 1)
        self.serveur = LigneEtat(grille, 0, "Serveur")
        grille.addWidget(trait(), 1, 0, 1, 3)
        self.base = LigneEtat(grille, 2, "Base de données")
        grille.addWidget(trait(), 3, 0, 1, 3)
        self.structure = LigneEtat(grille, 4, "Structure de la base")
        grille.addWidget(trait(), 5, 0, 1, 3)
        self.poste = LigneEtat(grille, 6, "Ce poste")
        self.poste.afficher(f"Version {VERSION}", theme.VERT)

        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 30)
        page.setSpacing(8)
        page.addWidget(texte("État du système", "titre"))
        page.addSpacing(14)
        page.addLayout(resume)
        page.addWidget(self.conseil)
        page.addSpacing(12)
        page.addWidget(panneau)
        page.addWidget(self.heure)
        page.addStretch(1)

        surveillance.constat_change.connect(self.afficher)
        surveillance.controle_en_cours.connect(self._marquer_controle)
        self.afficher(surveillance.constat)

    def _marquer_controle(self, en_cours: bool) -> None:
        self.bouton.setText("Vérification…" if en_cours else "Vérifier maintenant")

    def afficher(self, constat: Constat) -> None:
        self.pastille.colorer(COULEURS[constat.situation])
        self.constat.setText(constat.titre)
        suivi = f" Code de suivi : {constat.suivi}." if constat.suivi else ""
        self.conseil.setText(constat.conseil + suivi)
        self.heure.setText(f"Dernier contrôle à {constat.heure:%H:%M:%S}" if constat.heure else "")

        adresse = self._surveillance.adresse
        if constat.etat is None:
            serveurs = {
                Situation.INCONNUE: (f"Contrôle en cours, {adresse}", theme.NEUTRE),
                Situation.HORS_LIGNE: (f"Injoignable, {adresse}", theme.ROUGE),
            }
            self.serveur.afficher(
                *serveurs.get(constat.situation, (f"Réponse en erreur, {adresse}", theme.ORANGE))
            )
            self.base.afficher("Non vérifiée", theme.NEUTRE)
            self.structure.afficher("Non vérifiée", theme.NEUTRE)
            return

        self.serveur.afficher(f"Version {constat.etat.version}, {adresse}", theme.VERT)
        if constat.etat.base is EtatBase.DISPONIBLE:
            self.base.afficher("Disponible", theme.VERT)
        else:
            self.base.afficher("Indisponible", theme.ROUGE)
        self.structure.afficher(*STRUCTURES[constat.etat.structure])
