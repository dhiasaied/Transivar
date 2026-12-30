"""Écran de connexion."""

from pydantic import ValidationError
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget
from transivar_shared import NOM_APPLICATION
from transivar_shared.acces import DemandeConnexion, Profil
from transivar_shared.erreurs import CodeErreur

from transivar_desktop.noyau.client_api import ErreurApi
from transivar_desktop.noyau.contexte import Contexte, message_erreur
from transivar_desktop.noyau.surveillance import Constat, Surveillance
from transivar_desktop.vues.composants import Pastille, bouton, rangee, texte
from transivar_desktop.vues.etat_systeme import COULEURS


class VueConnexion(QWidget):
    connecte = Signal(object)
    adresse_demandee = Signal()

    def __init__(self, contexte: Contexte, surveillance: Surveillance) -> None:
        super().__init__()
        self.setObjectName("connexion")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._contexte = contexte

        self.email = QLineEdit()
        self.email.setAccessibleName("Adresse électronique")
        self.mot_de_passe = QLineEdit()
        self.mot_de_passe.setAccessibleName("Mot de passe")
        self.mot_de_passe.setEchoMode(QLineEdit.EchoMode.Password)
        self.code = QLineEdit()
        self.code.setAccessibleName("Code à six chiffres")
        self.code.setPlaceholderText("Code à six chiffres")
        self.code.hide()
        self.message = texte(nom="erreur")
        self.valider = bouton("Se connecter", self.connecter, "principal")
        for champ in (self.email, self.mot_de_passe, self.code):
            champ.returnPressed.connect(self.connecter)

        self.pastille = Pastille()
        self.etat = texte(nom="discret")
        surveillance.constat_change.connect(self._montrer_etat)
        self._montrer_etat(surveillance.constat)

        bloc = QWidget()
        bloc.setFixedWidth(360)
        colonne = QVBoxLayout(bloc)
        colonne.setSpacing(6)
        colonne.addWidget(texte(NOM_APPLICATION, "marque_connexion"))
        colonne.addWidget(texte("Transit et opérations douanières", "discret"))
        colonne.addSpacing(22)
        colonne.addWidget(texte("Adresse électronique", "intitule"))
        colonne.addWidget(self.email)
        colonne.addSpacing(8)
        colonne.addWidget(texte("Mot de passe", "intitule"))
        colonne.addWidget(self.mot_de_passe)
        colonne.addWidget(self.code)
        colonne.addWidget(self.message)
        colonne.addWidget(self.valider)
        colonne.addSpacing(22)
        colonne.addLayout(
            rangee(
                self.pastille,
                self.etat,
                None,
                bouton("Adresse du serveur", self.adresse_demandee.emit, "lien"),
            )
        )
        page = QVBoxLayout(self)
        page.addWidget(bloc, 0, Qt.AlignmentFlag.AlignCenter)

    def _montrer_etat(self, constat: Constat) -> None:
        self.pastille.colorer(COULEURS[constat.situation])
        self.etat.setText(constat.titre)

    def reinitialiser(self, message: str = "") -> None:
        self.mot_de_passe.clear()
        self.code.clear()
        self.code.hide()
        self.message.setText(message)
        (self.mot_de_passe if self.email.text() else self.email).setFocus()

    def connecter(self) -> None:
        if not self.valider.isEnabled():
            return
        try:
            demande = DemandeConnexion(
                email=self.email.text(),
                mot_de_passe=self.mot_de_passe.text(),
                code=self.code.text().strip() or None,
            )
        except ValidationError:
            self.message.setText("Saisissez votre adresse électronique et votre mot de passe.")
            return
        self.valider.setEnabled(False)
        self.message.setText("")
        self._contexte.executer(
            lambda client: client.connecter(demande), self._reussir, self._echouer
        )

    def _reussir(self, profil: Profil) -> None:
        self.valider.setEnabled(True)
        self.reinitialiser()
        self.connecte.emit(profil)

    def _echouer(self, erreur: Exception) -> None:
        self.valider.setEnabled(True)
        self.message.setText(message_erreur(erreur))
        if isinstance(erreur, ErreurApi) and erreur.code is CodeErreur.CODE_REQUIS:
            self.code.show()
            self.code.setFocus()
        elif self.code.isVisible():
            self.code.clear()
            self.code.setFocus()
        else:
            self.mot_de_passe.selectAll()
            self.mot_de_passe.setFocus()
