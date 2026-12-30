"""Écran « Dossiers » : liste, recherche et ouverture d'un dossier."""

from enum import StrEnum
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QLineEdit, QStackedWidget, QVBoxLayout, QWidget
from transivar_shared.acces import AgenceLecture, Permission
from transivar_shared.commun import Page
from transivar_shared.dossiers import (
    DossierCreation,
    DossierLecture,
    DossierResume,
    Mode,
    Sens,
    StatutDossier,
)

from transivar_desktop import theme
from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.formats import moment
from transivar_desktop.vues.composants import bouton, rangee, texte
from transivar_desktop.vues.declarations import OngletDeclarations, OngletEtapes
from transivar_desktop.vues.documents import OngletDocuments
from transivar_desktop.vues.dossier import ONGLETS, VueDossier, champs_dossier
from transivar_desktop.vues.echeances import OngletEcheances
from transivar_desktop.vues.facturation import OngletFacturation
from transivar_desktop.vues.formulaire import Formulaire
from transivar_desktop.vues.tableau import Colonne, TableauPagine

ONGLETS += [
    ("Documents", OngletDocuments),
    ("Déclarations", OngletDeclarations),
    ("Étapes", OngletEtapes),
    ("Échéances", OngletEcheances),
    ("Facturation", OngletFacturation),
]

COULEURS_STATUT = {StatutDossier.CLOTURE: theme.VERT, StatutDossier.ANNULE: theme.ENCRE_DOUCE}


def _filtre(nom: str, tous: str, enumeration: Any) -> QComboBox:
    liste = QComboBox()
    liste.setAccessibleName(nom)
    liste.addItem(tous, None)
    for valeur in enumeration:
        assert isinstance(valeur, StrEnum)  # noqa: S101
        liste.addItem(valeur.libelle, valeur.value)  # type: ignore[attr-defined]
    return liste


class VueDossiers(QStackedWidget):
    """Affiche la liste, ou le dossier ouvert à sa place."""

    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self.recherche = QLineEdit()
        self.recherche.setPlaceholderText("Numéro, client, référence, conteneur ou titre")
        self.recherche.setAccessibleName("Rechercher")
        self.recherche.setClearButtonEnabled(True)
        self.sens = _filtre("Sens", "Import et export", Sens)
        self.mode = _filtre("Mode", "Tous les modes", Mode)
        self.statut = _filtre("Statut", "Tous les statuts", StatutDossier)
        self.liste = TableauPagine(
            contexte,
            [
                Colonne("Numéro", lambda d: d.numero, 180),
                Colonne("Client", lambda d: d.client.raison_sociale),
                Colonne("Référence client", lambda d: d.reference_client or "", 160),
                Colonne("Sens", lambda d: d.sens.libelle, 80),
                Colonne("Mode", lambda d: d.mode.libelle, 90),
                Colonne(
                    "Statut",
                    lambda d: d.statut.libelle,
                    100,
                    couleur=lambda d: COULEURS_STATUT.get(d.statut),
                ),
                Colonne("Créé le", lambda d: moment(d.cree_le), 140),
            ],
            self._charger,
            "Aucun dossier. Modifiez la recherche ou créez un dossier.",
        )
        attente = QTimer(self, singleShot=True, interval=250)
        attente.timeout.connect(lambda: self.liste.actualiser(1))
        self.recherche.textChanged.connect(lambda _: attente.start())
        for filtre in (self.sens, self.mode, self.statut):
            filtre.currentIndexChanged.connect(lambda _: self.liste.actualiser(1))
        self.liste.table.ouvert.connect(lambda d: self.ouvrir(d.id))

        page = QWidget()
        colonne = QVBoxLayout(page)
        colonne.setContentsMargins(36, 30, 36, 24)
        colonne.setSpacing(12)
        colonne.addLayout(
            rangee(
                texte("Dossiers", "titre"),
                bouton(
                    "Nouveau dossier",
                    self._creer,
                    "principal",
                    contexte.peut(Permission.DOSSIERS_MODIFIER),
                ),
            )
        )
        filtres = rangee(self.recherche, self.sens, self.mode, self.statut)
        filtres.setStretch(0, 1)
        colonne.addLayout(filtres)
        colonne.addWidget(self.liste, 1)
        self.addWidget(page)
        self.detail: VueDossier | None = None

    def _charger(self, client: ClientApi, page: int, taille: int) -> Page[DossierResume]:
        return client.lire(
            "/dossiers",
            Page[DossierResume],
            page=page,
            taille=taille,
            q=self.recherche.text().strip(),
            sens=self.sens.currentData(),
            mode=self.mode.currentData(),
            statut=self.statut.currentData(),
        )

    def ouvrir(self, id_: Any, onglet: str = "") -> None:
        def montrer(dossier: DossierLecture) -> None:
            self._montrer(dossier)
            if self.detail:
                self.detail.montrer_onglet(onglet)

        self._contexte.executer(
            lambda client: client.lire(f"/dossiers/{id_}", DossierLecture), montrer
        )

    def relire(self) -> None:
        if self.detail:
            self.detail.recharger()
        else:
            self.liste.actualiser()

    def _montrer(self, dossier: DossierLecture) -> None:
        self._fermer()
        self.detail = VueDossier(self._contexte, dossier)
        self.detail.retour.connect(self._fermer)
        self.addWidget(self.detail)
        self.setCurrentWidget(self.detail)

    def _fermer(self) -> None:
        if self.detail:
            self.removeWidget(self.detail)
            self.detail.deleteLater()
            self.detail = None

    def _creer(self) -> None:
        self._contexte.executer(
            lambda client: client.lire("/agences", list[AgenceLecture]), self._saisir
        )

    def _saisir(self, agences: list[AgenceLecture]) -> None:
        dialogue = Formulaire(
            self._contexte,
            "Nouveau dossier",
            DossierCreation,
            champs_dossier(agences),
            lambda client, donnees: client.envoyer("POST", "/dossiers", DossierLecture, donnees),
            {"devise": "EUR"},
            "Créer le dossier",
            parent=self,
        )
        dialogue.reussi.connect(self._montrer)
        dialogue.open()
