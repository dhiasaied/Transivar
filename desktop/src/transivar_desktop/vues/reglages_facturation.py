"""Société qui facture, timbre et conditions de paiement ; réservé aux administrateurs."""

from typing import Any, cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget
from transivar_shared.facturation import (
    DEVISE,
    TAUX_TVA,
    ReglageFacturationLecture,
    ReglageFacturationSaisie,
)

from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.formats import nombre, quantite
from transivar_desktop.vues.composants import bouton, rangee, texte
from transivar_desktop.vues.dossier import panneau
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre

CHEMIN = "/administration/facturation"
AVERTISSEMENT = (
    "Transivar édite des factures en PDF et ne les transmet pas à la plateforme El Fatoora "
    "(Tunisie TradeNet). Depuis le 1er janvier 2026, la facturation électronique s'étend aux "
    "prestations de services : voyez avec votre comptable comment transmettre vos factures. "
    "Faites aussi valider les taux de TVA, le droit de timbre et le traitement des débours."
)
CHAMPS = [
    Champ("raison_sociale", "Raison sociale"),
    Champ("matricule_fiscal", "Matricule fiscal"),
    Champ("adresse", "Adresse", large=True),
    Champ("code_postal", "Code postal"),
    Champ("ville", "Ville"),
    Champ("telephone", "Téléphone"),
    Champ("email", "Adresse électronique"),
    Champ("banque", "Banque"),
    Champ("rib", "RIB", aide="Chiffré dans la base."),
    Champ("timbre", f"Droit de timbre ({DEVISE})", Genre.NOMBRE),
    Champ("taux_defaut", "TVA proposée", Genre.CHOIX, [(t, f"{t} %") for t in TAUX_TVA]),
    Champ("delai_paiement", "Délai de paiement, en jours", Genre.NOMBRE),
    Champ("pied", "Texte en bas de facture", Genre.LONG),
]


class VueReglagesFacturation(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self.reglage: ReglageFacturationLecture | None = None
        self.modifier = bouton("Modifier les réglages", self._editer, "principal")
        self.modifier.setEnabled(False)
        self._contenu = QVBoxLayout()
        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(14)
        page.addLayout(rangee(texte("Réglages de facturation", "titre"), self.modifier))
        page.addWidget(texte(AVERTISSEMENT, "alerte"))
        page.addLayout(self._contenu)
        page.addStretch(1)
        contexte.executer(
            lambda client: client.lire(CHEMIN, cast(Any, ReglageFacturationLecture | None)),
            self._montrer,
        )

    def _montrer(self, reglage: ReglageFacturationLecture | None) -> None:
        self.reglage = reglage
        self.modifier.setEnabled(True)
        while element := self._contenu.takeAt(0):
            if ancien := element.widget():
                ancien.deleteLater()
        if reglage is None:
            self._contenu.addWidget(
                texte("Remplissez ces réglages avant d'émettre une première facture.")
            )
            return
        r = reglage
        ville = " ".join(p for p in (r.code_postal, r.ville) if p)
        jours = f"{r.delai_paiement} jour{'s' if r.delai_paiement > 1 else ''}"
        self._contenu.addWidget(
            panneau(
                [
                    ("Raison sociale", r.raison_sociale),
                    ("Matricule fiscal", r.matricule_fiscal),
                    ("Adresse", f"{r.adresse}, {ville}"),
                    ("Contact", ", ".join(p for p in (r.telephone, r.email) if p)),
                    ("Banque", " ".join(p for p in (r.banque, r.rib) if p)),
                    ("Droit de timbre", f"{nombre(r.timbre)} {DEVISE} par facture"),
                    ("TVA proposée", f"{quantite(r.taux_defaut)} %"),
                    ("Délai de paiement", jours),
                    ("Texte en bas de facture", r.pied or ""),
                ]
            ),
            0,
            Qt.AlignmentFlag.AlignTop,
        )

    def _editer(self) -> None:
        defauts = {
            nom: champ.default
            for nom, champ in ReglageFacturationSaisie.model_fields.items()
            if not champ.is_required()
        }
        reglage = self.reglage
        dialogue = Formulaire(
            self._contexte,
            "Réglages de facturation",
            ReglageFacturationSaisie,
            CHAMPS,
            lambda client, donnees: client.envoyer(
                "PUT",
                CHEMIN,
                ReglageFacturationLecture,
                donnees,
                version=reglage.version if reglage else 0,
            ),
            reglage.model_dump() if reglage else defauts,
            introduction="Une facture déjà émise garde les mentions du jour de son émission.",
            parent=self,
        )
        dialogue.reussi.connect(self._montrer)
        dialogue.open()
