"""Écran « Adresse du serveur »."""

from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget
from transivar_shared.systeme import EtatServeur

from transivar_desktop.noyau.client_api import ClientApi, ErreurApi
from transivar_desktop.noyau.preferences import (
    AdresseInvalide,
    Preferences,
    normaliser_adresse,
)
from transivar_desktop.noyau.surveillance import Situation, Surveillance, interpreter
from transivar_desktop.noyau.taches import Executant
from transivar_desktop.vues.composants import texte


class VueConnexionServeur(QWidget):
    adresse_changee = Signal(str)

    def __init__(
        self,
        preferences: Preferences,
        surveillance: Surveillance,
        executant: Executant,
        fabrique: Callable[[str], ClientApi] = ClientApi,
    ) -> None:
        super().__init__()
        self._preferences = preferences
        self._surveillance = surveillance
        self._executant = executant
        self._fabrique = fabrique

        intitule = texte("Adresse", "intitule")
        self.champ = QLineEdit(preferences.adresse_serveur)
        self.champ.setMaximumWidth(520)
        self.champ.setAccessibleName("Adresse du serveur")
        self.champ.textEdited.connect(lambda: self._dire(""))
        self.champ.returnPressed.connect(self.enregistrer)
        intitule.setBuddy(self.champ)

        self.bouton_enregistrer = QPushButton("Enregistrer")
        self.bouton_enregistrer.setObjectName("principal")
        self.bouton_enregistrer.clicked.connect(self.enregistrer)
        self.bouton_tester = QPushButton("Tester l'adresse")
        self.bouton_tester.clicked.connect(self.tester)
        self.message = texte()

        boutons = QHBoxLayout()
        boutons.setSpacing(10)
        boutons.addWidget(self.bouton_enregistrer)
        boutons.addWidget(self.bouton_tester)
        boutons.addStretch(1)

        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 30)
        page.setSpacing(8)
        page.addWidget(texte("Adresse du serveur", "titre"))
        page.addWidget(
            texte(
                "Votre administrateur vous communique cette adresse. "
                "Elle est enregistrée sur ce poste.",
                "discret",
            )
        )
        page.addSpacing(14)
        page.addWidget(intitule)
        page.addWidget(self.champ)
        page.addSpacing(8)
        page.addLayout(boutons)
        page.addWidget(self.message)
        page.addStretch(1)

    def _dire(self, message: str, nom: str = "discret") -> None:
        self.message.setObjectName(nom)
        self.message.style().polish(self.message)
        self.message.setText(message)

    def _lire_adresse(self) -> str | None:
        try:
            adresse = normaliser_adresse(self.champ.text())
        except AdresseInvalide as erreur:
            self._dire(str(erreur), "erreur")
            self.champ.setFocus()
            return None
        self.champ.setText(adresse)
        return adresse

    def tester(self) -> None:
        adresse = self._lire_adresse()
        if adresse is None:
            return
        self.bouton_tester.setEnabled(False)
        self._dire("Test en cours…")

        def conclure(message: str, nom: str) -> None:
            self.bouton_tester.setEnabled(True)
            # L'adresse a pu changer pendant le test : le résultat serait trompeur.
            if self.champ.text() == adresse:
                self._dire(message, nom)
            else:
                self._dire("")

        def succes(etat: EtatServeur) -> None:
            constat = interpreter(etat)
            if constat.situation is Situation.PRET:
                conclure("Le serveur répond correctement.", "succes")
            else:
                conclure(f"{constat.titre}. {constat.conseil}", "erreur")

        def echec(erreur: Exception) -> None:
            message = "Le test n'a pas pu aboutir."
            if isinstance(erreur, ErreurApi):
                message = erreur.message
            conclure(message, "erreur")

        self._executant.lancer(self._fabrique(adresse).lire_etat, succes, echec)

    def enregistrer(self) -> None:
        adresse = self._lire_adresse()
        if adresse is None:
            return
        self._preferences.adresse_serveur = adresse
        if adresse != self._surveillance.adresse:
            self._surveillance.changer_adresse(adresse)
            self.adresse_changee.emit(adresse)
        self._dire("Adresse enregistrée.", "succes")
