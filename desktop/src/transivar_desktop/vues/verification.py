"""Vérification des données lues : l'utilisateur décide de chaque valeur."""

from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from transivar_shared.commun import Page
from transivar_shared.extraction import (
    AnalyseLecture,
    AnalyseResume,
    ChampLu,
    ChoixGroupe,
    Cible,
    Confiance,
    Decision,
    Existant,
    GroupeLu,
    StatutAnalyse,
    ValidationAnalyse,
)

from transivar_desktop import theme
from transivar_desktop.noyau.client_api import ClientApi, ErreurApi
from transivar_desktop.noyau.contexte import Contexte, message_erreur
from transivar_desktop.noyau.formats import jour, moment, quantite
from transivar_desktop.vues.composants import bouton, rangee, texte
from transivar_desktop.vues.dossier import (
    CHAMPS_EXPEDITION,
    CHAMPS_MARCHANDISE,
    champs_conteneur,
    champs_dossier,
)
from transivar_desktop.vues.formulaire import Champ, Genre, creer_element, lire_element
from transivar_desktop.vues.tableau import Colonne, TableauPagine

CHAMPS_DOCUMENT = (
    Champ("reference", "Référence"),
    Champ("date_document", "Date du document", Genre.DATE),
    Champ("expire_le", "Valable jusqu'au", Genre.DATE),
)
CONSULTABLES = (StatutAnalyse.A_VERIFIER, StatutAnalyse.TERMINEE, StatutAnalyse.ECHEC,
                StatutAnalyse.SANS_RESULTAT)  # fmt: skip
COULEURS = {
    StatutAnalyse.A_VERIFIER: theme.ORANGE,
    StatutAnalyse.TERMINEE: theme.VERT,
    StatutAnalyse.ECHEC: theme.ROUGE,
}
STYLES = {Confiance.ELEVEE: "succes", Confiance.MOYENNE: "alerte", Confiance.FAIBLE: "erreur"}
DECISIONS = {
    Decision.ACCEPTEE: "Retenue",
    Decision.CORRIGEE: "Corrigée",
    Decision.REFUSEE: "Écartée",
}


def _champs(types: dict[str, str]) -> dict[Cible, dict[str, Champ]]:
    choix = [*types.items(), ("AUTRE", "Autre document")]
    listes: dict[Cible, Sequence[Champ]] = {
        Cible.DOCUMENT: (Champ("type", "Type", Genre.CHOIX, choix), *CHAMPS_DOCUMENT),
        Cible.DOSSIER: champs_dossier([]),
        Cible.EXPEDITION: CHAMPS_EXPEDITION,
        Cible.CONTENEUR: champs_conteneur([]),
        Cible.MARCHANDISE: CHAMPS_MARCHANDISE,
    }
    return {cible: {c.nom: c for c in liste} for cible, liste in listes.items()}


def _convertir(champ: Champ, valeur: str | None) -> Any:
    """Valeur transmise en texte, rendue à son type pour l'afficher à la française."""
    try:
        if valeur and champ.genre is Genre.DATE:
            return date.fromisoformat(valeur)
        if valeur and champ.genre is Genre.NOMBRE:
            return Decimal(valeur)
    except (ValueError, InvalidOperation):
        pass
    return valeur


def _afficher(champ: Champ, valeur: str | None) -> str:
    propre = _convertir(champ, valeur)
    if isinstance(propre, date):
        return jour(propre)
    if isinstance(propre, Decimal):
        return quantite(propre)
    return dict(champ.choix).get(propre, propre or "")


class LigneChamp(QWidget):
    """Une valeur proposée, avec ses contrôles et le choix à faire."""

    change = Signal()

    def __init__(self, contexte: Contexte, champ: Champ, lu: ChampLu, modifiable: bool) -> None:
        super().__init__()
        self.lu, self._champ = lu, champ
        self.saisie = creer_element(contexte, champ, _convertir(champ, lu.valeur))
        self.saisie.setAccessibleName(champ.libelle)
        if isinstance(self.saisie, QComboBox):
            if lu.valeur not in [str(donnee) for donnee, _ in champ.choix]:
                # Une valeur hors liste n'est jamais remplacée d'office par une autre.
                self.saisie.setCurrentIndex(-1)
            self.saisie.activated.connect(lambda _: self.decider(True))
        elif isinstance(self.saisie, QLineEdit):
            self.saisie.textEdited.connect(lambda _: self.decider(True))
        self.retenir = QPushButton("Retenir")
        self.retenir.setObjectName("retenir")
        self.ecarter = QPushButton("Écarter")
        self.ecarter.setObjectName("ecarter")
        self._choix = QButtonGroup(self)
        for action in (self.retenir, self.ecarter):
            action.setCheckable(True)
            action.setAutoDefault(False)
            action.setAccessibleDescription(champ.libelle)
            self._choix.addButton(action)
        self._choix.buttonToggled.connect(lambda *_: self._actualiser())

        self.actuel = texte(nom="discret")
        niveau = lu.confiance
        confiance = texte(f"Confiance {niveau.libelle.lower()}, {lu.score} %", STYLES[niveau])
        confiance.setWordWrap(False)
        confiance.setToolTip(
            "\n".join(f"{'✓' if c.reussi else '✗'} {c.libelle}" for c in lu.controles)
        )
        echecs = [c.libelle for c in lu.controles if not c.reussi]
        self.erreur = texte(nom="erreur")
        self.erreur.hide()

        page = QGridLayout(self)
        page.setContentsMargins(0, 8, 0, 8)
        page.setHorizontalSpacing(10)
        page.setVerticalSpacing(3)
        page.setColumnStretch(0, 1)
        page.addWidget(texte(champ.libelle, "intitule"), 0, 0)
        page.addWidget(confiance, 0, 1, 1, 2, Qt.AlignmentFlag.AlignRight)
        if modifiable and lu.decision is Decision.ATTENTE:
            page.addWidget(self.saisie, 1, 0)
            page.addWidget(self.retenir, 1, 1)
            page.addWidget(self.ecarter, 1, 2)
        else:
            self.saisie.setParent(self)
            self.saisie.hide()
            page.addWidget(texte(_afficher(champ, lu.valeur_retenue or lu.valeur)), 1, 0)
            page.addWidget(texte(DECISIONS.get(lu.decision, "À vérifier"), "discret"), 1, 2)
        page.addWidget(self.actuel, 2, 0, 1, 3)
        if lu.extrait:
            ou = f"Page {lu.page} : " if lu.page else ""
            page.addWidget(texte(f"{ou}« {lu.extrait} »", "discret"), 3, 0, 1, 3)
        if echecs:
            page.addWidget(texte(". ".join(echecs) + ".", "alerte"), 4, 0, 1, 3)
        page.addWidget(self.erreur, 5, 0, 1, 3)

    def comparer(self, existant: Existant | None) -> None:
        valeur = existant.valeurs.get(self._champ.nom) if existant else None
        self.actuel.setText(
            f"Remplacera dans le dossier : {_afficher(self._champ, valeur)}" if valeur else ""
        )
        self.actuel.setVisible(bool(valeur) and self.lu.decision is Decision.ATTENTE)

    def decider(self, retenir: bool) -> None:
        (self.retenir if retenir else self.ecarter).setChecked(True)

    @property
    def decidee(self) -> bool:
        return self._choix.checkedButton() is not None

    @property
    def valeur(self) -> str | None:
        """Vide si la valeur est écartée."""
        if self.ecarter.isChecked():
            return None
        saisie = lire_element(self._champ, self.saisie)
        return str(saisie) if saisie is not None else None

    def _actualiser(self) -> None:
        self.saisie.setEnabled(not self.ecarter.isChecked())
        self.signaler("")
        self.change.emit()

    def signaler(self, message: str) -> None:
        self.erreur.setText(message)
        self.erreur.setVisible(bool(message))


class BlocGroupe(QFrame):
    """Valeurs d'un même élément : document, dossier, conteneur, marchandise…"""

    change = Signal()

    def __init__(
        self,
        contexte: Contexte,
        groupe: GroupeLu,
        existants: list[Existant],
        champs: dict[str, Champ],
        modifiable: bool,
    ) -> None:
        super().__init__()
        self.setObjectName("panneau")
        self.groupe = groupe
        permis = contexte.peut(groupe.cible.permission)
        self.modifiable = modifiable and permis and groupe.en_attente
        self._existants = {e.id: e for e in existants if e.cible is groupe.cible}
        self.lignes = {
            lu.champ: LigneChamp(contexte, champs[lu.champ], lu, self.modifiable)
            for lu in groupe.champs
        }
        titre = groupe.cible.libelle + (f" {groupe.rang + 1}" if groupe.cible.multiple else "")
        page = QVBoxLayout(self)
        page.setContentsMargins(18, 14, 18, 10)
        page.setSpacing(2)
        page.addLayout(
            rangee(
                texte(titre, "section"),
                bouton("Tout retenir", lambda: self._tout(True), "lien", self.modifiable),
                bouton("Tout écarter", lambda: self._tout(False), "lien", self.modifiable),
            )
        )
        self.element = QComboBox()
        self.element.setAccessibleName(f"Où enregistrer {titre}")
        if groupe.cible.multiple:
            self.element.addItem("Ajouter au dossier", None)
        for existant in self._existants.values():
            self.element.addItem(f"Compléter : {existant.libelle}", existant.id)
        self.element.setCurrentIndex(max(0, self.element.findData(groupe.cible_id)))
        self.element.currentIndexChanged.connect(lambda _: self._comparer())
        self.element.setVisible(groupe.cible.multiple and self.modifiable)
        page.addWidget(self.element)
        if modifiable and groupe.en_attente and not permis:
            page.addWidget(
                texte("Votre rôle ne modifie pas cette partie : un collègue la vérifiera.",
                      "discret")
            )  # fmt: skip
        self.erreur = texte(nom="erreur")
        self.erreur.hide()
        page.addWidget(self.erreur)
        for ligne in self.lignes.values():
            ligne.change.connect(self.change)
            page.addWidget(ligne)
        self._comparer()

    def _tout(self, retenir: bool) -> None:
        for ligne in self.lignes.values():
            ligne.decider(retenir)

    def _comparer(self) -> None:
        existant = self._existants.get(self.element.currentData())
        for ligne in self.lignes.values():
            ligne.comparer(existant)

    @property
    def restantes(self) -> int:
        return sum(not ligne.decidee for ligne in self.lignes.values()) if self.modifiable else 0

    @property
    def complet(self) -> bool:
        return self.modifiable and not self.restantes

    @property
    def entame(self) -> bool:
        return self.modifiable and 0 < self.restantes < len(self.lignes)

    def controler(self) -> bool:
        """Une valeur retenue ne peut pas être vide : il faut alors l'écarter."""
        vides = [
            ligne
            for ligne in self.lignes.values()
            if ligne.retenir.isChecked() and ligne.valeur is None
        ]
        for ligne in vides:
            ligne.signaler("Indiquez une valeur ou écartez-la.")
        return not vides

    def choix(self) -> ChoixGroupe:
        existant = self._existants.get(self.element.currentData())
        return ChoixGroupe(
            cible=self.groupe.cible,
            rang=self.groupe.rang,
            cible_id=existant.id if existant else None,
            version=existant.version if existant else None,
            valeurs={nom: ligne.valeur for nom, ligne in self.lignes.items()},
        )


class Apercu(QWidget):
    """Pages du document, affichées à côté des valeurs."""

    def __init__(self, contexte: Contexte, analyse: AnalyseLecture) -> None:
        super().__init__()
        self._contexte, self._analyse, self._numero = contexte, analyse, 1
        self._image = QPixmap()
        self.page = QLabel()
        self.page.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.page.setAccessibleName("Page du document")
        self.defilement = QScrollArea()
        self.defilement.setObjectName("apercu")
        self.defilement.setWidgetResizable(True)
        self.defilement.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.defilement.setWidget(self.page)
        self.compte = texte(nom="discret")
        self.precedente = bouton("Page précédente", lambda: self._aller(-1))
        self.suivante = bouton("Page suivante", lambda: self._aller(1))
        colonne = QVBoxLayout(self)
        colonne.setContentsMargins(0, 0, 0, 0)
        colonne.addWidget(self.defilement, 1)
        plusieurs = analyse.pages > 1
        for element in (self.compte, self.precedente, self.suivante):
            element.setVisible(plusieurs)
        colonne.addLayout(rangee(self.compte, self.precedente, self.suivante))
        self._aller(0)

    def _aller(self, pas: int) -> None:
        self._numero = numero = min(max(1, self._numero + pas), self._analyse.pages)
        self.compte.setText(f"Page {numero} sur {self._analyse.pages}")
        self.precedente.setEnabled(numero > 1)
        self.suivante.setEnabled(numero < self._analyse.pages)
        self._image = QPixmap()
        self.page.setText("Chargement…")

        def recevoir(octets: bytes) -> None:
            if numero == self._numero:
                self._image.loadFromData(octets)
                self._ajuster()

        self._contexte.executer(
            lambda client: client.telecharger(f"/analyses/{self._analyse.id}/pages/{numero}"),
            recevoir,
            lambda erreur: self.page.setText(message_erreur(erreur)),
        )

    def _ajuster(self) -> None:
        if not self._image.isNull():
            largeur = max(200, self.defilement.viewport().width())
            self.page.setPixmap(
                self._image.scaledToWidth(largeur, Qt.TransformationMode.SmoothTransformation)
            )

    def resizeEvent(self, evenement: QResizeEvent) -> None:
        super().resizeEvent(evenement)
        self._ajuster()


class Verification(QDialog):
    """Compare le document et les valeurs lues, puis enregistre les décisions."""

    enregistre = Signal()

    def __init__(
        self, contexte: Contexte, analyse: AnalyseLecture, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._contexte, self._analyse = contexte, analyse
        self.setWindowTitle("Données lues dans un document")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        self.resize(1180, 760)

        champs = _champs(analyse.types)
        self.blocs = [
            BlocGroupe(contexte, g, analyse.existants, champs[g.cible], analyse.modifiable)
            for g in analyse.groupes
        ]
        corps = QWidget()
        colonne = QVBoxLayout(corps)
        colonne.setContentsMargins(0, 0, 10, 0)
        colonne.setSpacing(12)
        for bloc in self.blocs:
            bloc.change.connect(self._compter)
            colonne.addWidget(bloc)
        if not self.blocs:
            colonne.addWidget(texte("Aucune donnée à proposer : saisissez-les à la main."))
        colonne.addStretch(1)
        defilement = QScrollArea()
        defilement.setWidgetResizable(True)
        defilement.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        defilement.setWidget(corps)

        self.apercu = Apercu(contexte, analyse) if analyse.affichable and analyse.pages else None
        milieu = QHBoxLayout()
        milieu.setSpacing(18)
        if self.apercu:
            milieu.addWidget(self.apercu, 5)
        milieu.addWidget(defilement, 6)

        self.message = texte(nom="erreur")
        self.message.hide()
        self.compte = texte(nom="discret")
        a_decider = any(b.modifiable for b in self.blocs)
        fermer = bouton("Annuler" if a_decider else "Fermer", self.reject)
        fermer.setAutoDefault(False)
        self.valider = bouton("Enregistrer mes choix", self.soumettre, "principal", a_decider)
        self.valider.setAutoDefault(False)

        page = QVBoxLayout(self)
        page.setContentsMargins(24, 20, 24, 20)
        page.setSpacing(12)
        page.addWidget(texte(analyse.document, "constat"))
        origine = f"{analyse.dossier_numero}, {analyse.client}."
        if analyse.moteur:
            origine += f" Lecture : {analyse.moteur}."
        page.addWidget(texte(origine, "discret"))
        if analyse.message:
            page.addWidget(texte(analyse.message, "alerte"))
        page.addLayout(milieu, 1)
        page.addWidget(self.message)
        page.addLayout(rangee(self.compte, fermer, self.valider))
        self._compter()

    def _compter(self) -> None:
        actifs = [b for b in self.blocs if b.modifiable]
        total = sum(len(b.lignes) for b in actifs)
        decidees = total - sum(b.restantes for b in actifs)
        entames = [b for b in actifs if b.entame]
        pluriel = "s" if decidees > 1 else ""
        avance = f"{decidees} valeur{pluriel} décidée{pluriel} sur {total}."
        if not actifs:
            self.compte.setText("")
        elif entames:
            self.compte.setText(f"{avance} Terminez les parties commencées.")
        else:
            self.compte.setText(f"{avance} Rien n'est enregistré dans le dossier sans votre choix.")
        self.valider.setEnabled(any(b.complet for b in actifs) and not entames)

    def soumettre(self) -> None:
        complets = [b for b in self.blocs if b.complet]
        self._signaler({}, "")
        if not complets or not all([b.controler() for b in complets]):
            return
        demande = ValidationAnalyse(groupes=[b.choix() for b in complets])
        self.valider.setEnabled(False)
        self._contexte.executer(
            lambda client: client.envoyer(
                "POST", f"/analyses/{self._analyse.id}/validation", AnalyseLecture, demande
            ),
            lambda _: self._reussir(),
            self._echouer,
        )

    def _reussir(self) -> None:
        self.enregistre.emit()
        self.accept()

    def _echouer(self, erreur: Exception) -> None:
        self.valider.setEnabled(True)
        details = erreur.details if isinstance(erreur, ErreurApi) else []
        self._signaler({d.champ: d.message for d in details}, message_erreur(erreur))

    def _signaler(self, erreurs: dict[str, str], message: str) -> None:
        """Place chaque refus du serveur sous la valeur ou la partie concernée."""
        for bloc in self.blocs:
            base = f"{bloc.groupe.cible}.{bloc.groupe.rang}"
            autres = [
                m
                for champ, m in erreurs.items()
                if champ.startswith(f"{base}.")
                and champ.removeprefix(f"{base}.") not in bloc.lignes
            ]
            if base in erreurs:
                autres.append(erreurs[base])
            bloc.erreur.setText("\n".join(autres))
            bloc.erreur.setVisible(bool(autres))
            for nom, ligne in bloc.lignes.items():
                ligne.signaler(erreurs.get(f"{base}.{nom}", ""))
        self.message.setText(message)
        self.message.setVisible(bool(message))


def verifier(
    contexte: Contexte, analyse_id: UUID, parent: QWidget, apres: Callable[[], None]
) -> None:
    def ouvrir(analyse: AnalyseLecture) -> None:
        dialogue = Verification(contexte, analyse, parent)
        dialogue.enregistre.connect(apres)
        dialogue.open()

    contexte.executer(lambda client: client.lire(f"/analyses/{analyse_id}", AnalyseLecture), ouvrir)


class VueVerifications(QWidget):
    """Tous les documents dont les données lues attendent une décision."""

    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self.liste = TableauPagine(
            contexte,
            [
                Colonne("Document", lambda a: a.document),
                Colonne("Dossier", lambda a: a.dossier_numero, 155),
                Colonne("Client", lambda a: a.client),
                Colonne("Valeurs à vérifier", lambda a: str(a.restants), 140, True),
                Colonne("Lecture", lambda a: a.moteur or "", 150),
                Colonne("Demandée le", lambda a: moment(a.demandee_le), 140),
            ],
            self._charger,
            "Aucune donnée à vérifier.",
        )
        self.ouvrir_dossier = bouton("Ouvrir le dossier", self._ouvrir_dossier)
        self.verifier = bouton("Vérifier", self._verifier, "principal")
        for action in (self.ouvrir_dossier, self.verifier):
            action.setEnabled(False)
        self.liste.table.choisi.connect(self._selectionner)
        self.liste.table.ouvert.connect(lambda _: self._verifier())
        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        page.addLayout(
            rangee(texte("Données à vérifier", "titre"), self.ouvrir_dossier, self.verifier)
        )
        page.addWidget(
            texte(
                "Valeurs lues dans les documents déposés. Elles n'entrent dans un dossier "
                "que si vous les retenez.",
                "discret",
            )
        )
        page.addWidget(self.liste, 1)

    def _charger(self, client: ClientApi, page: int, taille: int) -> Page[AnalyseResume]:
        return client.lire("/analyses", Page[AnalyseResume], page=page, taille=taille)

    def _selectionner(self, analyse: AnalyseResume | None) -> None:
        self.verifier.setEnabled(analyse is not None)
        self.ouvrir_dossier.setEnabled(analyse is not None)

    def _verifier(self) -> None:
        analyse = self.liste.table.selection
        if analyse:
            verifier(self._contexte, analyse.id, self, self.liste.actualiser)

    def _ouvrir_dossier(self) -> None:
        analyse = self.liste.table.selection
        if analyse:
            self._contexte.dossier_demande.emit(analyse.dossier_id, "Documents")
