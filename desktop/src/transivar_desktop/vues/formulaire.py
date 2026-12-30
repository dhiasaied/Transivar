"""Formulaire décrit par une liste de champs et contrôlé par le format partagé."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum, auto
from typing import Any

from pydantic import ValidationError
from PySide6.QtCore import QStringListModel, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from transivar_shared.commun import Saisie, details_validation
from transivar_shared.erreurs import DetailErreur

from transivar_desktop.noyau.client_api import ClientApi, ErreurApi
from transivar_desktop.noyau.contexte import Contexte, message_erreur
from transivar_desktop.noyau.formats import jour, lire_jour, lire_nombre
from transivar_desktop.vues.composants import texte

type Choix = Sequence[tuple[Any, str]]


class Genre(Enum):
    TEXTE = auto()
    SECRET = auto()
    LONG = auto()
    NOMBRE = auto()
    DATE = auto()
    CHOIX = auto()
    MULTIPLE = auto()
    CASE = auto()
    RECHERCHE = auto()
    # Codes séparés par des virgules.
    LISTE = auto()


@dataclass(frozen=True)
class Champ:
    nom: str
    libelle: str
    genre: Genre = Genre.TEXTE
    choix: Choix = ()
    aide: str = ""
    # Occupe toute la largeur du formulaire.
    large: bool = False
    # RECHERCHE : interroge le serveur et renvoie des couples (identifiant, libellé).
    source: Callable[[ClientApi, str], list[tuple[Any, str]]] | None = None


@dataclass(frozen=True)
class Reference:
    """Valeur initiale d'un champ de recherche."""

    id: Any
    libelle: str


class _Recherche(QLineEdit):
    """Propose des éléments du serveur ; seul un élément choisi est retenu."""

    def __init__(self, contexte: Contexte, champ: Champ) -> None:
        super().__init__()
        self._contexte, self._source = contexte, champ.source
        self._trouves: dict[str, Any] = {}
        self._modele = QStringListModel(self)
        completion = QCompleter(self._modele, self)
        completion.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.setCompleter(completion)
        self.setPlaceholderText("Saisissez quelques lettres")
        self._attente = QTimer(self, singleShot=True, interval=250)
        self._attente.timeout.connect(self._chercher)
        self.textEdited.connect(lambda: self._attente.start())

    def _chercher(self) -> None:
        demande, source = self.text(), self._source
        if source is None:
            return

        def recevoir(elements: list[tuple[Any, str]]) -> None:
            if self.text() != demande:
                return
            self._trouves |= {libelle: id_ for id_, libelle in elements}
            self._modele.setStringList([libelle for _, libelle in elements])
            if self.hasFocus():
                self.completer().complete()

        self._contexte.executer(lambda client: source(client, demande), recevoir)

    def choisir(self, reference: Reference | None) -> None:
        if reference:
            self._trouves[reference.libelle] = reference.id
            self.setText(reference.libelle)

    def valeur(self) -> Any:
        saisie = self.text().strip()
        # Un texte non choisi est transmis tel quel : le contrôle le signalera.
        return self._trouves.get(saisie, saisie) if saisie else None


def creer_element(contexte: Contexte, champ: Champ, valeur: Any) -> QWidget:
    match champ.genre:
        case Genre.LONG:
            zone = QPlainTextEdit(valeur or "")
            zone.setTabChangesFocus(True)
            zone.setFixedHeight(84)
            return zone
        case Genre.CHOIX:
            liste = QComboBox()
            for donnee, libelle in champ.choix:
                liste.addItem(libelle, donnee)
            liste.setCurrentIndex(
                max(0, next((i for i, (d, _) in enumerate(champ.choix) if d == valeur), 0))
            )
            return liste
        case Genre.MULTIPLE:
            cases = QListWidget()
            cases.setFixedHeight(min(150, 34 * max(2, len(champ.choix)) + 16))
            for donnee, libelle in champ.choix:
                element = QListWidgetItem(libelle, cases)
                element.setData(Qt.ItemDataRole.UserRole, donnee)
                coche = donnee in (valeur or ())
                element.setCheckState(Qt.CheckState.Checked if coche else Qt.CheckState.Unchecked)
            return cases
        case Genre.CASE:
            case_a_cocher = QCheckBox(champ.libelle)
            case_a_cocher.setChecked(bool(valeur))
            return case_a_cocher
        case Genre.RECHERCHE:
            recherche = _Recherche(contexte, champ)
            recherche.choisir(valeur)
            return recherche
    ligne = QLineEdit()
    if champ.genre is Genre.SECRET:
        ligne.setEchoMode(QLineEdit.EchoMode.Password)
    if champ.genre is Genre.DATE:
        ligne.setPlaceholderText("jj/mm/aaaa")
    if champ.genre is Genre.LISTE:
        ligne.setText(", ".join(valeur or ()))
    elif isinstance(valeur, date):
        ligne.setText(jour(valeur))
    elif isinstance(valeur, Decimal):
        ligne.setText(format(valeur.normalize(), "f").replace(".", ","))
    elif valeur is not None:
        ligne.setText(str(valeur))
    return ligne


def lire_element(champ: Champ, element: QWidget) -> Any:
    if isinstance(element, _Recherche):
        return element.valeur()
    if isinstance(element, QPlainTextEdit):
        return element.toPlainText().strip() or None
    if isinstance(element, QComboBox):
        return element.currentData()
    if isinstance(element, QListWidget):
        elements = [element.item(i) for i in range(element.count())]
        return [
            e.data(Qt.ItemDataRole.UserRole)
            for e in elements
            if e.checkState() is Qt.CheckState.Checked
        ]
    if isinstance(element, QCheckBox):
        return element.isChecked()
    assert isinstance(element, QLineEdit)  # noqa: S101
    saisie = element.text()
    if champ.genre is Genre.SECRET:
        return saisie or None
    if not saisie.strip():
        return None
    if champ.genre is Genre.LISTE:
        return [code.strip() for code in saisie.split(",") if code.strip()]
    if champ.genre is Genre.NOMBRE:
        return lire_nombre(saisie)
    return lire_jour(saisie) if champ.genre is Genre.DATE else saisie


@dataclass
class _Ligne:
    champ: Champ
    element: QWidget
    erreur: Any = field(repr=False)


class Formulaire(QDialog):
    """Contrôle la saisie, l'envoie, puis émet ``reussi`` avec la réponse."""

    reussi = Signal(object)

    def __init__(
        self,
        contexte: Contexte,
        titre: str,
        modele: type[Saisie],
        champs: Sequence[Champ],
        envoyer: Callable[[ClientApi, Any], Any],
        valeurs: dict[str, Any] | None = None,
        bouton: str = "Enregistrer",
        introduction: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._contexte, self._modele, self._envoyer = contexte, modele, envoyer
        self.setWindowTitle(titre)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumWidth(460 if len(champs) < 5 else 720)
        valeurs = valeurs or {}

        corps = QWidget()
        grille = QGridLayout(corps)
        grille.setContentsMargins(2, 2, 10, 2)
        grille.setHorizontalSpacing(20)
        grille.setVerticalSpacing(12)
        colonnes = 1 if len(champs) < 5 else 2
        for c in range(colonnes):
            grille.setColumnStretch(c, 1)
        self.lignes: dict[str, _Ligne] = {}
        rang = colonne = 0
        for champ in champs:
            large = champ.large or champ.genre is Genre.LONG
            if large and colonne:
                rang, colonne = rang + 1, 0
            grille.addLayout(
                self._ajouter(champ, valeurs.get(champ.nom)),
                rang,
                colonne,
                1,
                colonnes if large else 1,
                Qt.AlignmentFlag.AlignTop,
            )
            colonne = 0 if large else (colonne + 1) % colonnes
            rang += colonne == 0
        grille.setRowStretch(rang + 1, 1)

        defilement = QScrollArea()
        defilement.setWidgetResizable(True)
        defilement.setWidget(corps)
        defilement.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        hauteur = corps.sizeHint().height() + 6
        defilement.setMinimumHeight(min(hauteur, 540))

        self.message = texte(nom="erreur")
        self.message.hide()
        self.valider = QPushButton(bouton)
        self.valider.setObjectName("principal")
        self.valider.setDefault(True)
        self.valider.clicked.connect(self.soumettre)
        annuler = QPushButton("Annuler")
        annuler.setAutoDefault(False)
        annuler.clicked.connect(self.reject)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(annuler)
        actions.addWidget(self.valider)

        page = QVBoxLayout(self)
        page.setContentsMargins(24, 20, 24, 20)
        page.setSpacing(12)
        page.addWidget(texte(titre, "constat"))
        if introduction:
            page.addWidget(texte(introduction, "discret"))
        page.addWidget(defilement, 1)
        page.addWidget(self.message)
        page.addLayout(actions)

    def _ajouter(self, champ: Champ, valeur: Any) -> QVBoxLayout:
        element = creer_element(self._contexte, champ, valeur)
        element.setAccessibleName(champ.libelle)
        bloc = QVBoxLayout()
        bloc.setSpacing(4)
        if champ.genre is not Genre.CASE:
            intitule = texte(champ.libelle, "intitule")
            intitule.setBuddy(element)
            bloc.addWidget(intitule)
        bloc.addWidget(element)
        if champ.aide:
            bloc.addWidget(texte(champ.aide, "discret"))
        erreur = texte(nom="erreur")
        erreur.hide()
        bloc.addWidget(erreur)
        self.lignes[champ.nom] = _Ligne(champ, element, erreur)
        return bloc

    def _signaler(self, details: Sequence[DetailErreur], message: str = "") -> None:
        for ligne in self.lignes.values():
            ligne.erreur.hide()
        premiere: _Ligne | None = None
        autres = [message] if message else []
        for detail in details:
            visee = self.lignes.get(detail.champ.split(".")[0])
            if visee is None:
                autres.append(detail.message)
                continue
            visee.erreur.setText(detail.message)
            visee.erreur.show()
            premiere = premiere or visee
        self.message.setText("\n".join(dict.fromkeys(autres)))
        self.message.setVisible(bool(autres))
        if premiere:
            premiere.element.setFocus()

    def soumettre(self) -> None:
        saisie = {
            nom: lire_element(ligne.champ, ligne.element) for nom, ligne in self.lignes.items()
        }
        # Un champ vide garde la valeur par défaut du format, s'il en a une.
        saisie = {nom: v for nom, v in saisie.items() if v is not None}
        try:
            donnees = self._modele.model_validate(saisie)
        except ValidationError as erreur:
            self._signaler(details_validation(erreur.errors()))
            return
        self._signaler([])
        self.valider.setEnabled(False)
        self._contexte.executer(
            lambda client: self._envoyer(client, donnees), self._reussir, self._echouer
        )

    def _reussir(self, resultat: Any) -> None:
        self.reussi.emit(resultat)
        self.accept()

    def _echouer(self, erreur: Exception) -> None:
        self.valider.setEnabled(True)
        if isinstance(erreur, ErreurApi) and erreur.details:
            connus = any(d.champ.split(".")[0] in self.lignes for d in erreur.details)
            self._signaler(erreur.details, "" if connus else erreur.message)
        else:
            self._signaler([], message_erreur(erreur))
