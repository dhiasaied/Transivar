"""Écran « Tableau de bord » : ce qui demande une action, puis l'activité."""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QPushButton, QVBoxLayout, QWidget
from transivar_shared.acces import AgenceLecture
from transivar_shared.dossiers import StatutDossier
from transivar_shared.echeances import Mois, TableauBord

from transivar_desktop import theme
from transivar_desktop.noyau.contexte import Contexte, message_erreur
from transivar_desktop.noyau.formats import jour, nombre
from transivar_desktop.vues.composants import Pastille, rangee, texte
from transivar_desktop.vues.echeances import ETAT
from transivar_desktop.vues.graphique import Barres, Groupe
from transivar_desktop.vues.risques import CAUSE, DOSSIER, SCORE
from transivar_desktop.vues.tableau import Colonne, Tableau

MOIS = [
    "janv.",
    "févr.",
    "mars",
    "avr.",
    "mai",
    "juin",
    "juil.",
    "août",
    "sept.",
    "oct.",
    "nov.",
    "déc.",
]


class Tuile(QPushButton):
    """Un chiffre, son intitulé et une précision. Un clic ouvre l'écran voulu."""

    def __init__(self, titre: str) -> None:
        super().__init__()
        self.setObjectName("tuile")
        self.titre = titre
        self.valeur, self.precision = texte("…", "chiffre"), texte(nom="discret")
        self.valeur.setWordWrap(False)
        colonne = QVBoxLayout(self)
        colonne.setContentsMargins(16, 12, 12, 12)
        colonne.setSpacing(2)
        for element in (texte(titre), self.valeur, self.precision):
            element.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            colonne.addWidget(element)
        colonne.addStretch(1)
        self.setMinimumHeight(134)

    def sizeHint(self) -> QSize:
        return QSize(150, 134)

    def minimumSizeHint(self) -> QSize:
        return QSize(120, 134)

    def remplir(self, valeur: str, precision: str, couleur: str | None = None) -> None:
        self.valeur.setText(valeur)
        self.valeur.setStyleSheet(f"color: {couleur};" if couleur else "")
        self.precision.setText(precision)
        self.setAccessibleName(f"{self.titre} : {valeur}. {precision}")


def _panneau(titre: str, *complements: QWidget) -> tuple[QFrame, QVBoxLayout]:
    cadre = QFrame()
    cadre.setObjectName("panneau")
    colonne = QVBoxLayout(cadre)
    colonne.setContentsMargins(18, 14, 18, 14)
    colonne.addLayout(rangee(texte(titre, "section"), *complements))
    return cadre, colonne


def _compter(quantite: int, singulier: str, pluriel: str | None = None) -> str:
    return f"{quantite} {singulier if quantite < 2 else pluriel or singulier + 's'}"


def _legende(couleur: str, libelle: str) -> list[QWidget]:
    pastille = Pastille()
    pastille.colorer(couleur)
    nom = texte(libelle, "discret")
    nom.setWordWrap(False)
    return [pastille, nom]


def _groupe(mois: Mois) -> Groupe:
    nom = MOIS[mois.debut.month - 1]
    detail = (
        f"{nom} {mois.debut.year} : {_compter(mois.imports, 'import')}, "
        f"{_compter(mois.exports, 'export')}"
    )
    return Groupe(nom, detail, (mois.imports, mois.exports))


class VueTableauBord(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self._demande = 0
        self.agence = QComboBox()
        self.agence.setAccessibleName("Agence")
        self.agence.addItem("Toutes les agences", None)
        self.agence.hide()
        self.agence.currentIndexChanged.connect(lambda _: self.actualiser())
        self.message = texte(nom="erreur")
        self.message.hide()

        self.dossiers = Tuile("Dossiers ouverts")
        self.alertes = Tuile("Échéances dépassées")
        self.declarations = Tuile("Déclarations en cours")
        self.droits = Tuile("Droits et taxes du mois")
        self.conteneurs = Tuile("Frais de conteneurs")
        tuiles = QHBoxLayout()
        tuiles.setSpacing(12)
        for tuile in (
            self.alertes,
            self.dossiers,
            self.declarations,
            self.droits,
            self.conteneurs,
        ):
            tuiles.addWidget(tuile, 1)

        for tuile, ecran in (
            (self.alertes, "Échéances"),
            (self.dossiers, "Dossiers"),
            (self.declarations, None),
            (self.droits, "Rapports"),
            (self.conteneurs, "Échéances"),
        ):
            if ecran:
                tuile.clicked.connect(lambda _, e=ecran: contexte.ecran_demande.emit(e))
            else:
                tuile.setEnabled(False)

        def ouvrir(onglet: str) -> Callable[[Any], None]:
            return lambda element: contexte.dossier_demande.emit(element.dossier_id, onglet)

        cadre_urgences, urgences = _panneau("À traiter d'abord")
        self.sans_urgence = texte("Aucune échéance dépassée ou proche.", "discret")
        self.urgences = Tableau(
            [
                Colonne("Échéance", lambda e: e.libelle),
                Colonne("Dossier", lambda e: e.dossier_numero, 155),
                ETAT,
            ]
        )
        self.urgences.ouvert.connect(ouvrir("Échéances"))
        urgences.addWidget(self.sans_urgence)
        urgences.addWidget(self.urgences, 1)

        cadre_arrivees, arrivees = _panneau("Arrivées des 14 prochains jours")
        self.sans_arrivee = texte("Aucune arrivée prévue.", "discret")
        self.arrivees = Tableau(
            [
                Colonne("Prévue le", lambda a: jour(a.date_prevue), 100),
                Colonne("Dossier", lambda a: a.dossier_numero, 155),
                Colonne("Client", lambda a: a.client),
                Colonne(
                    "Pièces",
                    lambda a: (
                        _compter(a.pieces_manquantes, "manquante")
                        if a.pieces_manquantes
                        else "Complètes"
                    ),
                    115,
                    couleur=lambda a: theme.ORANGE if a.pieces_manquantes else theme.VERT,
                ),
            ]
        )
        self.arrivees.ouvert.connect(ouvrir("Documents"))
        arrivees.addWidget(self.sans_arrivee)
        arrivees.addWidget(self.arrivees, 1)

        self.graphique = Barres([theme.ACCENT, theme.SERIE_2])
        cadre_activite, activite = _panneau(
            "Dossiers créés par mois",
            *_legende(theme.ACCENT, "Import"),
            *_legende(theme.SERIE_2, "Export"),
        )
        activite.addWidget(self.graphique, 1)

        self.bilan_risques = texte(nom="discret")
        self.bilan_risques.setWordWrap(False)
        cadre_risques, risques = _panneau("Risques de retard", self.bilan_risques)
        self.sans_risque = texte("Aucun dossier à risque.", "discret")
        self.risques = Tableau([SCORE, DOSSIER, CAUSE])
        self.risques.ouvert.connect(ouvrir("Résumé"))
        risques.addWidget(self.sans_risque)
        risques.addWidget(self.risques, 1)

        def aligner(gauche: QFrame, part: int, droite: QFrame, reste: int) -> QHBoxLayout:
            ligne = QHBoxLayout()
            ligne.setSpacing(12)
            ligne.addWidget(gauche, part)
            ligne.addWidget(droite, reste)
            return ligne

        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        page.addLayout(rangee(texte("Tableau de bord", "titre"), self.agence))
        page.addWidget(self.message)
        page.addLayout(tuiles)
        page.addLayout(aligner(cadre_urgences, 11, cadre_risques, 9), 1)
        page.addLayout(aligner(cadre_arrivees, 3, cadre_activite, 2), 1)
        contexte.executer(
            lambda client: client.lire("/agences", list[AgenceLecture]), self._proposer
        )

    def _proposer(self, agences: list[AgenceLecture]) -> None:
        for agence in agences:
            self.agence.addItem(agence.nom, agence.id)
        self.agence.setVisible(len(agences) > 1)

    def showEvent(self, evenement: QShowEvent) -> None:
        super().showEvent(evenement)
        self.actualiser()

    def actualiser(self) -> None:
        self._demande += 1
        demande, agence = self._demande, self.agence.currentData()

        def recevoir(bord: TableauBord) -> None:
            if demande == self._demande:
                self._montrer(bord)

        def echouer(erreur: Exception) -> None:
            if demande == self._demande:
                self.message.setText(message_erreur(erreur))
                self.message.show()

        self._contexte.executer(
            lambda client: client.lire("/tableau-de-bord", TableauBord, agence_id=agence),
            recevoir,
            echouer,
        )

    def _montrer(self, bord: TableauBord) -> None:
        self.message.hide()
        a, statuts = bord.alertes, bord.statuts
        self.alertes.remplir(
            str(a.depassees),
            f"{_compter(a.proches, 'proche')}, {a.sans_responsable} à confier",
            theme.ROUGE if a.depassees else None,
        )
        ouverts = statuts[StatutDossier.OUVERT] + statuts[StatutDossier.EN_COURS]
        self.dossiers.remplir(
            str(ouverts),
            f"Ce mois : {_compter(bord.ouverts_ce_mois, 'créé')}, "
            f"{_compter(bord.clotures_ce_mois, 'clôturé')}",
        )
        delai = (
            f"BAE en {nombre(bord.delai_moyen, 1)} j en moyenne"
            if bord.delai_moyen is not None
            else "Délai moyen pas encore connu"
        )
        litiges = f"{_compter(bord.litiges, 'litige')}. " if bord.litiges else ""
        self.declarations.remplir(str(bord.declarations_en_cours), litiges + delai)
        self.droits.remplir(nombre(bord.droits_du_mois, 0), "TND, déjà déposés")
        frais = bord.frais_conteneurs
        principal = max(frais, key=lambda s: s.montant, default=None)
        autres = [f"{nombre(s.montant, 0)} {s.devise}" for s in frais if s is not principal]
        self.conteneurs.remplir(
            nombre(principal.montant if principal else Decimal(0), 0),
            f"{principal.devise}, estimés à ce jour" + "".join(f", plus {t}" for t in autres)
            if principal
            else "Aucun retard de restitution",
            theme.ROUGE if principal else None,
        )
        self.urgences.remplir(bord.urgences)
        self.urgences.setVisible(bool(bord.urgences))
        self.sans_urgence.setVisible(not bord.urgences)
        self.arrivees.remplir(bord.arrivees)
        self.arrivees.setVisible(bool(bord.arrivees))
        self.sans_arrivee.setVisible(not bord.arrivees)
        r = bord.risques
        self.bilan_risques.setText(f"{_compter(r.eleves, 'élevé')}, {_compter(r.moyens, 'moyen')}")
        self.risques.remplir(bord.a_risque)
        self.risques.setVisible(bool(bord.a_risque))
        self.sans_risque.setVisible(not bord.a_risque)
        self.graphique.remplir([_groupe(m) for m in bord.mois], "Dossiers créés par mois")
