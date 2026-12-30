"""Écran « Échéances » et onglet des échéances d'un dossier."""

from collections.abc import Callable
from datetime import date
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QLineEdit, QVBoxLayout, QWidget
from transivar_shared.acces import Permission
from transivar_shared.commun import Page, Saisie
from transivar_shared.echeances import (
    EcheanceLecture,
    EcheanceSaisie,
    Gravite,
    Origine,
    Personne,
    SuiviEcheance,
)

from transivar_desktop import theme
from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.formats import jour, nombre
from transivar_desktop.vues.composants import bouton, confirmer, rangee, texte
from transivar_desktop.vues.dossier import Onglet
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre
from transivar_desktop.vues.tableau import Colonne, Tableau, TableauPagine

ALERTES = "alertes"
COULEURS = {
    Gravite.DEPASSEE: theme.ROUGE,
    Gravite.PROCHE: theme.ORANGE,
    Gravite.FAITE: theme.VERT,
}


def situer(echeance: EcheanceLecture) -> str:
    """État en mots, avec le nombre de jours : la couleur ne porte jamais seule le sens."""
    if echeance.faite_le:
        return f"Faite le {jour(echeance.faite_le)}"
    reste = (echeance.date_limite - date.today()).days
    if reste == 0:
        return "Aujourd'hui"
    return f"Dépassée de {-reste} j" if reste < 0 else f"Dans {reste} j"


ETAT = Colonne("État", situer, 130, couleur=lambda e: COULEURS.get(e.gravite))
LIMITE = Colonne("Date limite", lambda e: jour(e.date_limite), 100)
RESPONSABLE = Colonne(
    "Responsable", lambda e: e.responsable.nom if e.responsable else "Personne", 100
)
FRAIS = Colonne(
    "Frais estimés",
    lambda e: f"{nombre(e.montant, 2)} {e.devise}" if e.montant else "",
    105,
    True,
)


class VueEcheances(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self.recherche = QLineEdit()
        self.recherche.setPlaceholderText("Dossier, client ou échéance")
        self.recherche.setAccessibleName("Rechercher")
        self.recherche.setClearButtonEnabled(True)
        self.gravite = QComboBox()
        self.gravite.setAccessibleName("État")
        self.gravite.addItem("Dépassées et proches", ALERTES)
        self.gravite.addItem("Toutes celles à faire", None)
        for gravite in (Gravite.DEPASSEE, Gravite.PROCHE, Gravite.A_VENIR, Gravite.FAITE):
            pluriel = "" if gravite is Gravite.A_VENIR else "s"
            self.gravite.addItem(f"{gravite.libelle}{pluriel}", gravite.value)
        self.origine = QComboBox()
        self.origine.setAccessibleName("Origine")
        self.origine.addItem("Toutes les origines", None)
        for origine in Origine:
            self.origine.addItem(origine.libelle, origine.value)
        self.a_moi = QCheckBox("Les miennes")
        self.liste = TableauPagine(
            contexte,
            [
                LIMITE,
                ETAT,
                Colonne("Échéance", lambda e: e.libelle),
                Colonne("Dossier", lambda e: e.dossier_numero, 155),
                Colonne("Client", lambda e: e.client, 120),
                RESPONSABLE,
                FRAIS,
            ],
            self._charger,
            "Aucune échéance pour ces filtres.",
        )
        attente = QTimer(self, singleShot=True, interval=250)
        attente.timeout.connect(lambda: self.liste.actualiser(1))
        self.recherche.textChanged.connect(lambda _: attente.start())
        for filtre in (self.gravite, self.origine):
            filtre.currentIndexChanged.connect(lambda _: self.liste.actualiser(1))
        self.a_moi.toggled.connect(lambda _: self.liste.actualiser(1))
        self.liste.table.ouvert.connect(
            lambda e: contexte.dossier_demande.emit(e.dossier_id, "Échéances")
        )

        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        page.addWidget(texte("Échéances", "titre"))
        filtres = rangee(self.recherche, self.gravite, self.origine, self.a_moi)
        filtres.setStretch(0, 1)
        page.addLayout(filtres)
        page.addWidget(self.liste, 1)
        page.addWidget(
            texte(
                "Double-cliquez une échéance pour ouvrir son dossier. Les frais de conteneurs "
                "sont estimés à ce jour : seule la facture du transporteur fait foi.",
                "discret",
            )
        )

    def _charger(self, client: ClientApi, page: int, taille: int) -> Page[EcheanceLecture]:
        gravite = self.gravite.currentData()
        return client.lire(
            "/echeances",
            Page[EcheanceLecture],
            page=page,
            taille=taille,
            q=self.recherche.text().strip(),
            gravite=None if gravite == ALERTES else gravite,
            alertes=True if gravite == ALERTES else None,
            origine=self.origine.currentData(),
            a_moi=self.a_moi.isChecked() or None,
        )


class OngletEcheances(Onglet):
    def afficher(self) -> None:
        self.modifiable = self.peut(Permission.MARCHANDISES_MODIFIER)
        self.retirer = bouton("Supprimer", self._retirer, visible=self.modifiable)
        self.terminer = bouton("Marquer comme faite", self._terminer, visible=self.modifiable)
        self.suivre = bouton("Modifier", self._modifier, visible=self.modifiable)
        self.table = Tableau(
            [
                LIMITE,
                ETAT,
                Colonne("Échéance", lambda e: e.libelle),
                RESPONSABLE,
                FRAIS,
                Colonne(
                    "Origine",
                    _origine,
                    170,
                    couleur=lambda e: theme.ORANGE if e.a_verifier else None,
                ),
            ]
        )
        self.table.choisi.connect(self._selectionner)
        if self.modifiable:
            self.table.ouvert.connect(lambda _: self._modifier())
        self._selectionner(None)
        self.page.addSpacing(10)
        self.page.addLayout(
            rangee(
                texte("Échéances", "section"),
                self.retirer,
                self.terminer,
                self.suivre,
                bouton("Ajouter une échéance", lambda: self._editer(None), visible=self.modifiable),
            )
        )
        self.bilan = texte("Chargement…", "discret")
        self.page.addWidget(self.bilan)
        self.page.addWidget(self.table, 1)
        self.contexte.executer(
            lambda client: client.lire(self._chemin(), list[EcheanceLecture]), self._montrer
        )

    def _chemin(self) -> str:
        return f"/dossiers/{self.dossier.id}/echeances"

    def _montrer(self, echeances: list[EcheanceLecture]) -> None:
        self.bilan.setText(
            "Les échéances calculées suivent les dates du dossier. Vous pouvez en ajouter."
            if echeances
            else "Aucune échéance pour l'instant. Elles apparaissent avec les dates du dossier."
        )
        self.table.remplir(echeances)

    def _selectionner(self, echeance: EcheanceLecture | None) -> None:
        saisie = echeance is not None and echeance.origine is Origine.MANUELLE
        self.suivre.setEnabled(echeance is not None)
        self.retirer.setEnabled(saisie)
        self.terminer.setEnabled(saisie and echeance is not None and not echeance.faite_le)

    def _modifier(self) -> None:
        echeance = self.table.selection
        if echeance:
            self._editer(echeance)

    def _editer(self, echeance: EcheanceLecture | None) -> None:
        chemin = f"/dossiers/{self.dossier.id}/equipe"
        self.contexte.executer(
            lambda client: client.lire(chemin, list[Personne]),
            lambda equipe: self._saisir(echeance, equipe),
        )

    def _saisir(self, echeance: EcheanceLecture | None, equipe: list[Personne]) -> None:
        personnes: list[tuple[Any, str]] = [(p.id, p.nom) for p in equipe]
        suivi = [
            Champ("responsable_id", "Responsable", Genre.CHOIX, [(None, "Personne"), *personnes]),
            Champ("remarque", "Remarque", Genre.LONG),
        ]
        valeurs: dict[str, Any] = dict(echeance) if echeance else {"rappel": 3}
        if echeance and echeance.responsable:
            valeurs["responsable_id"] = echeance.responsable.id
        if echeance and echeance.origine is not Origine.MANUELLE:
            self._ouvrir(
                "Suivre l'échéance",
                SuiviEcheance,
                suivi,
                self._envoi("PUT", echeance, "/suivi"),
                valeurs,
                f"{echeance.libelle}, avant le {jour(echeance.date_limite)}. "
                "Cette date se calcule à partir du dossier.",
            )
            return
        champs = [
            Champ("libelle", "Échéance", large=True),
            Champ("date_limite", "Date limite", Genre.DATE),
            Champ("rappel", "Alerte, en jours avant la date", Genre.NOMBRE),
            suivi[0],
            Champ("faite_le", "Faite le", Genre.DATE),
            suivi[1],
        ]
        self._ouvrir(
            "Modifier l'échéance" if echeance else "Nouvelle échéance",
            EcheanceSaisie,
            champs,
            self._envoi("PUT" if echeance else "POST", echeance),
            valeurs,
        )

    def _envoi(
        self, methode: str, echeance: EcheanceLecture | None, suite: str = ""
    ) -> Callable[[ClientApi, Any], list[EcheanceLecture]]:
        chemin = f"{self._chemin()}/{echeance.id}{suite}" if echeance else self._chemin()
        version: dict[str, Any] = {"version": echeance.version} if echeance else {}
        return lambda client, donnees: client.envoyer(
            methode, chemin, list[EcheanceLecture], donnees, **version
        )

    def _ouvrir(
        self,
        titre: str,
        modele: type[Saisie],
        champs: list[Champ],
        envoyer: Callable[[ClientApi, Any], Any],
        valeurs: dict[str, Any],
        introduction: str = "",
    ) -> None:
        dialogue = Formulaire(
            self.contexte,
            titre,
            modele,
            champs,
            envoyer,
            valeurs,
            introduction=introduction,
            parent=self,
        )
        dialogue.reussi.connect(self._montrer)
        dialogue.open()

    def _terminer(self) -> None:
        echeance = self.table.selection
        if not echeance:
            return
        donnees = EcheanceSaisie(
            libelle=echeance.libelle,
            date_limite=echeance.date_limite,
            rappel=echeance.rappel,
            responsable_id=echeance.responsable.id if echeance.responsable else None,
            remarque=echeance.remarque,
            faite_le=date.today(),
        )
        envoyer = self._envoi("PUT", echeance)
        self.contexte.executer(lambda client: envoyer(client, donnees), self._montrer)

    def _retirer(self) -> None:
        echeance = self.table.selection
        if echeance and confirmer(self, f"Supprimer « {echeance.libelle} » ?", "Supprimer"):
            chemin = f"{self._chemin()}/{echeance.id}"
            self.contexte.executer(
                lambda client: client.envoyer(
                    "DELETE", chemin, type(None), version=echeance.version
                ),
                lambda _: self.vue.recharger(),
            )


def _origine(echeance: EcheanceLecture) -> str:
    source = echeance.source or echeance.origine.libelle
    return f"{source}, à vérifier" if echeance.a_verifier else source
