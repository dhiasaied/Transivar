"""Écran « Mon compte »."""

import io

import segno
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget
from transivar_shared.acces import (
    ChangementMotDePasse,
    ConfirmationCode,
    ConfirmationMotDePasse,
    Profil,
    SecretDoubleAuthentification,
)

from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.vues.composants import bouton, rangee, texte
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre


def formulaire_mot_de_passe(contexte: Contexte, parent: QWidget, introduction: str) -> Formulaire:
    return Formulaire(
        contexte,
        "Changer de mot de passe",
        ChangementMotDePasse,
        [
            Champ("actuel", "Mot de passe actuel", Genre.SECRET),
            Champ("nouveau", "Nouveau mot de passe", Genre.SECRET, aide="Au moins 12 caractères."),
        ],
        lambda client, donnees: client.envoyer("POST", "/compte/mot-de-passe", Profil, donnees),
        introduction=introduction,
        parent=parent,
    )


class VueCompte(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self.identite = texte()
        self.double = texte()
        self.message = texte(nom="succes")
        self.activer = bouton("Activer", self._preparer)
        self.desactiver = bouton("Désactiver", self._desactiver)
        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 30)
        page.setSpacing(8)
        page.addWidget(texte("Mon compte", "titre"))
        page.addWidget(self.identite)
        page.addSpacing(18)
        page.addWidget(texte("Mot de passe", "section"))
        page.addLayout(rangee(bouton("Changer de mot de passe", self._mot_de_passe), None))
        page.addSpacing(18)
        page.addWidget(texte("Double authentification", "section"))
        page.addWidget(self.double)
        page.addLayout(rangee(self.activer, self.desactiver, None))
        page.addWidget(self.message)
        page.addStretch(1)
        contexte.profil_change.connect(self._afficher)
        if contexte.profil:
            self._afficher(contexte.profil)

    def _afficher(self, profil: Profil) -> None:
        self.identite.setText(f"{profil.nom}, {profil.role.libelle}\n{profil.email}")
        actif = profil.double_authentification
        self.double.setText(
            "Active : un code vous est demandé à chaque connexion."
            if actif
            else "Inactive. Une application d'authentification sur votre téléphone peut protéger "
            "votre compte."
        )
        self.activer.setVisible(not actif)
        self.desactiver.setVisible(actif)

    def _enregistrer(self, message: str) -> object:
        def recevoir(profil: Profil) -> None:
            self._contexte.definir_profil(profil)
            self.message.setText(message)

        return recevoir

    def _mot_de_passe(self) -> None:
        dialogue = formulaire_mot_de_passe(
            self._contexte, self, "Vos sessions ouvertes sur d'autres postes seront fermées."
        )
        dialogue.reussi.connect(self._enregistrer("Mot de passe modifié."))
        dialogue.open()

    def _preparer(self) -> None:
        self._contexte.executer(
            lambda client: client.envoyer(
                "POST", "/compte/double-authentification", SecretDoubleAuthentification
            ),
            self._confirmer,
        )

    def _confirmer(self, secret: SecretDoubleAuthentification) -> None:
        dialogue = Formulaire(
            self._contexte,
            "Activer la double authentification",
            ConfirmationCode,
            [Champ("code", "Code à six chiffres")],
            lambda client, donnees: client.envoyer(
                "POST", "/compte/double-authentification/confirmer", Profil, donnees
            ),
            bouton="Activer",
            introduction="Scannez ce code avec votre application, puis saisissez le code affiché. "
            f"Saisie manuelle : {secret.secret}",
            parent=self,
        )
        tampon = io.BytesIO()
        segno.make(secret.adresse).save(tampon, kind="png", scale=5, border=3)
        image = QPixmap()
        image.loadFromData(tampon.getvalue())
        etiquette = QLabel()
        etiquette.setPixmap(image)
        dispositif = dialogue.layout()
        assert isinstance(dispositif, QVBoxLayout)  # noqa: S101
        dispositif.insertWidget(2, etiquette, 0, Qt.AlignmentFlag.AlignCenter)
        dialogue.reussi.connect(self._enregistrer("Double authentification activée."))
        dialogue.open()

    def _desactiver(self) -> None:
        dialogue = Formulaire(
            self._contexte,
            "Désactiver la double authentification",
            ConfirmationMotDePasse,
            [Champ("mot_de_passe", "Mot de passe", Genre.SECRET)],
            lambda client, donnees: client.envoyer(
                "POST", "/compte/double-authentification/desactiver", Profil, donnees
            ),
            bouton="Désactiver",
            parent=self,
        )
        dialogue.reussi.connect(self._enregistrer("Double authentification désactivée."))
        dialogue.open()
