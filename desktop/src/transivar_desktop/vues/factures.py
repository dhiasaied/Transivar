"""Écran « Factures » : factures et avoirs de toute l'activité."""

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QComboBox, QLineEdit, QVBoxLayout, QWidget
from transivar_shared.commun import Page
from transivar_shared.facturation import DEVISE, CompteFactures, EtatFacture, FactureResume

from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.formats import jour, nombre
from transivar_desktop.vues.composants import bouton, rangee, texte
from transivar_desktop.vues.facture import ETAT, montant, ouvrir_facture, solde
from transivar_desktop.vues.tableau import Colonne, TableauPagine


def _resumer(compte: CompteFactures) -> str:
    parties = [f"À encaisser : {montant(compte.a_encaisser)}"]
    if compte.en_retard:
        pluriel = "s" if compte.en_retard > 1 else ""
        parties.append(
            f"dont {montant(compte.montant_en_retard)} en retard "
            f"({compte.en_retard} facture{pluriel})"
        )
    resume = ", ".join(parties)
    if compte.a_rembourser:
        resume += f". À rembourser : {montant(compte.a_rembourser)}"
    return resume + "."


class VueFactures(QWidget):
    # La liste se charge hors du fil de l'écran : le signal y ramène les totaux.
    totaux_lus = Signal(object)

    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self.resume = texte(nom="discret")
        self.totaux_lus.connect(self._afficher_totaux)
        self.recherche = QLineEdit()
        self.recherche.setPlaceholderText("Numéro de facture, client ou dossier")
        self.recherche.setAccessibleName("Rechercher")
        self.recherche.setClearButtonEnabled(True)
        self.etat = QComboBox()
        self.etat.setAccessibleName("État")
        self.etat.addItem("Tous les états", None)
        for etat in EtatFacture:
            self.etat.addItem(etat.libelle, etat.value)
        self.dossier = bouton("Ouvrir le dossier", self._ouvrir_dossier)
        self.dossier.setEnabled(False)
        self.liste = TableauPagine(
            contexte,
            [
                Colonne("Numéro", lambda f: f.numero, 165),
                Colonne("Client", lambda f: f.client),
                Colonne("Émission", lambda f: jour(f.date_emission), 100),
                Colonne("Échéance", lambda f: jour(f.echeance), 100),
                ETAT,
                Colonne(f"Total ({DEVISE})", lambda f: nombre(f.total), 115, True),
                Colonne("Reste dû", solde, 110, True),
            ],
            self._charger,
            "Aucune facture. Les factures s'émettent depuis l'onglet « Facturation » d'un dossier.",
        )
        self.liste.table.choisi.connect(lambda f: self.dossier.setEnabled(f is not None))
        self.liste.table.ouvert.connect(
            lambda f: ouvrir_facture(contexte, self, f.id, self.liste.actualiser)
        )
        attente = QTimer(self, singleShot=True, interval=250)
        attente.timeout.connect(lambda: self.liste.actualiser(1))
        self.recherche.textChanged.connect(lambda _: attente.start())
        self.etat.currentIndexChanged.connect(lambda _: self.liste.actualiser(1))

        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        page.addLayout(rangee(texte("Factures", "titre"), self.dossier))
        page.addWidget(self.resume)
        page.addLayout(rangee(self.recherche, self.etat))
        page.addWidget(self.liste, 1)

    def _charger(self, client: ClientApi, page: int, taille: int) -> Page[FactureResume]:
        # Les totaux se relisent avec la liste : un paiement les change aussi.
        self.totaux_lus.emit(client.lire("/factures/compte", CompteFactures))
        return client.lire(
            "/factures",
            Page[FactureResume],
            page=page,
            taille=taille,
            q=self.recherche.text().strip(),
            etat=self.etat.currentData(),
        )

    def _afficher_totaux(self, compte: CompteFactures) -> None:
        self.resume.setText(_resumer(compte))

    def _ouvrir_dossier(self) -> None:
        if facture := self.liste.table.selection:
            self._contexte.dossier_demande.emit(facture.dossier_id, "Facturation")
