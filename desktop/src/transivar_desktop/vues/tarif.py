"""Écran « Tarif douanier » : taux par code NGP."""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget
from transivar_shared.acces import Permission
from transivar_shared.commun import Page
from transivar_shared.declarations import TarifLecture, TarifSaisie

from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.formats import quantite
from transivar_desktop.vues.composants import bouton, confirmer, rangee, texte
from transivar_desktop.vues.declarations import CHAMPS_TAUX
from transivar_desktop.vues.formulaire import Champ, Formulaire
from transivar_desktop.vues.tableau import Colonne, TableauPagine
from transivar_desktop.vues.tiers import importer_classeur

CHAMPS = (
    Champ("code", "Code NGP", aide="De 8 à 11 chiffres"),
    Champ("origine", "Pays d'origine", aide="Seulement pour le taux d'un accord : FR, TR…"),
    Champ("libelle", "Libellé", large=True),
    *CHAMPS_TAUX,
)


class VueTarif(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self._modifiable = contexte.peut(Permission.DECLARATIONS_MODIFIER)
        self.recherche = QLineEdit()
        self.recherche.setPlaceholderText("Code NGP ou libellé")
        self.recherche.setAccessibleName("Rechercher")
        self.recherche.setClearButtonEnabled(True)
        self.liste = TableauPagine(
            contexte,
            [
                Colonne("Code NGP", lambda t: t.code, 120),
                Colonne("Libellé", lambda t: t.libelle),
                Colonne("Origine", lambda t: t.origine or "Toutes", 90),
                Colonne("Droit", lambda t: f"{quantite(t.taux_dd)} %", 90, True),
                Colonne("Conso.", lambda t: f"{quantite(t.taux_dc)} %", 90, True),
                Colonne("TVA", lambda t: f"{quantite(t.taux_tva)} %", 90, True),
                Colonne("FODEC", lambda t: "Oui" if t.fodec else "Non", 80),
            ],
            self._charger,
            "Aucun code. Importez le tarif ou ajoutez un code.",
        )
        attente = QTimer(self, singleShot=True, interval=250)
        attente.timeout.connect(lambda: self.liste.actualiser(1))
        self.recherche.textChanged.connect(lambda _: attente.start())
        self.supprimer = bouton("Supprimer", self._supprimer, visible=self._modifiable)
        self.supprimer.setEnabled(False)
        self.liste.table.choisi.connect(lambda t: self.supprimer.setEnabled(t is not None))
        if self._modifiable:
            self.liste.table.ouvert.connect(self._editer)

        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        page.addLayout(
            rangee(
                texte("Tarif douanier", "titre"),
                self.supprimer,
                bouton("Importer un classeur", self._importer, visible=self._modifiable),
                bouton("Nouveau", lambda: self._editer(None), "principal", self._modifiable),
            )
        )
        page.addWidget(self.recherche)
        page.addWidget(self.liste, 1)

    def _charger(self, client: ClientApi, page: int, taille: int) -> Page[TarifLecture]:
        q = self.recherche.text().strip()
        return client.lire("/tarif", Page[TarifLecture], page=page, taille=taille, q=q)

    def _editer(self, tarif: TarifLecture | None) -> None:
        def envoyer(client: ClientApi, donnees: TarifSaisie) -> TarifLecture:
            if tarif is None:
                return client.envoyer("POST", "/tarif", TarifLecture, donnees)
            chemin = f"/tarif/{tarif.id}"
            return client.envoyer("PUT", chemin, TarifLecture, donnees, version=tarif.version)

        dialogue = Formulaire(
            self._contexte,
            "Modifier le code" if tarif else "Nouveau code",
            TarifSaisie,
            CHAMPS,
            envoyer,
            dict(tarif) if tarif else {},
            parent=self,
        )
        dialogue.reussi.connect(lambda _: self.liste.actualiser())
        dialogue.open()

    def _supprimer(self) -> None:
        tarif = self.liste.table.selection
        if tarif and confirmer(self, f"Supprimer le code {tarif.code} ?", "Supprimer"):
            self._contexte.executer(
                lambda client: client.envoyer(
                    "DELETE", f"/tarif/{tarif.id}", type(None), version=tarif.version
                ),
                lambda _: self.liste.actualiser(),
            )

    def _importer(self) -> None:
        importer_classeur(self, self._contexte, "/tarif", self.liste.actualiser)
