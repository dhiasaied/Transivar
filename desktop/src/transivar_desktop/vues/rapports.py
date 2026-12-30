"""Écran « Rapports » : édition en PDF ou en Excel."""

from datetime import date
from functools import partial
from typing import Any, Self
from uuid import UUID

from pydantic import model_validator
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QVBoxLayout, QWidget
from transivar_shared.acces import AgenceLecture
from transivar_shared.commun import Saisie
from transivar_shared.echeances import Format, NomRapport
from transivar_shared.tiers import GenreTiers

from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.vues.composants import bouton, texte
from transivar_desktop.vues.fichiers import enregistrer
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre
from transivar_desktop.vues.tiers import chercher_tiers

DESCRIPTIONS = {
    NomRapport.DOSSIERS: "Liste des dossiers, avec leur nombre par statut.",
    NomRapport.ECHEANCES: "Échéances à faire des dossiers ouverts, de la plus urgente à la "
    "plus lointaine.",
    NomRapport.DROITS: "Valeur en douane, droits et taxes des déclarations déposées, avec le "
    "total de chaque taxe.",
    NomRapport.CONTENEURS: "Franchise, jours dus et frais estimés de chaque conteneur déchargé.",
    NomRapport.FACTURES: "Journal des factures et des avoirs, avec la TVA par taux.",
    NomRapport.PAIEMENTS: "Encaissements et remboursements, avec le total de chaque mode.",
    NomRapport.CREANCES: "Ce que les clients doivent encore, par ancienneté du retard.",
}

# Situation du jour : aucune période n'est proposée.
SANS_PERIODE = (NomRapport.ECHEANCES, NomRapport.CREANCES)


class _Demande(Saisie):
    du: date | None = None
    au: date | None = None
    agence_id: UUID | None = None
    client_id: UUID | None = None
    format: Format

    @model_validator(mode="after")
    def _verifier_periode(self) -> Self:
        if self.du and self.au and self.du > self.au:
            raise ValueError("La fin de la période précède son début.")
        return self


class VueRapports(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        page.addWidget(texte("Rapports", "titre"))
        page.addWidget(
            texte(
                "Un rapport porte sur les agences auxquelles vous avez accès. "
                "La fiche d'un dossier et le détail d'une déclaration s'éditent depuis le dossier.",
                "discret",
            )
        )
        cadre = QFrame()
        cadre.setObjectName("panneau")
        grille = QGridLayout(cadre)
        grille.setContentsMargins(20, 16, 20, 16)
        grille.setHorizontalSpacing(24)
        grille.setVerticalSpacing(18)
        grille.setColumnStretch(1, 1)
        for rang, nom in enumerate(NomRapport):
            editer = bouton("Éditer…", partial(self._preparer, nom))
            editer.setAccessibleName(f"Éditer le rapport {nom.libelle}")
            grille.addWidget(texte(nom.libelle, "intitule"), rang, 0)
            grille.addWidget(texte(DESCRIPTIONS[nom]), rang, 1)
            grille.addWidget(editer, rang, 2, Qt.AlignmentFlag.AlignVCenter)
        grille.setColumnMinimumWidth(0, 190)
        page.addWidget(cadre)
        page.addStretch(1)

    def _preparer(self, nom: NomRapport) -> None:
        self._contexte.executer(
            lambda client: client.lire("/agences", list[AgenceLecture]),
            lambda agences: self._demander(nom, agences),
        )

    def _demander(self, nom: NomRapport, agences: list[AgenceLecture]) -> None:
        jour = date.today()
        # Une échéance se lit jusqu'au bout ; les autres rapports partent du mois en cours.
        periode: dict[str, Any] = (
            {} if nom in SANS_PERIODE else {"du": jour.replace(day=1), "au": jour}
        )
        dialogue = Formulaire(
            self._contexte,
            nom.libelle,
            _Demande,
            [
                Champ("du", "Du", Genre.DATE, aide="Vide : depuis le début"),
                Champ("au", "Au", Genre.DATE, aide="Vide : sans fin"),
                Champ(
                    "agence_id",
                    "Agence",
                    Genre.CHOIX,
                    [(None, "Toutes"), *((a.id, a.nom) for a in agences)],
                ),
                Champ(
                    "client_id",
                    "Client",
                    Genre.RECHERCHE,
                    source=chercher_tiers(GenreTiers.CLIENT),
                    aide="Vide : tous",
                ),
                Champ(
                    "format",
                    "Format",
                    Genre.CHOIX,
                    [(Format.PDF, "PDF, pour lire ou imprimer"), (Format.EXCEL, "Excel")],
                ),
            ],
            lambda _, donnees: donnees,
            periode,
            "Choisir le fichier…",
            f"La période porte sur la {nom.periode}.",
            parent=self,
        )
        dialogue.reussi.connect(lambda demande: self._editer(nom, demande))
        dialogue.open()

    def _editer(self, nom: NomRapport, demande: _Demande) -> None:
        parametres = {
            c: str(v) for c, v in demande.model_dump(mode="json").items() if v is not None
        }
        fichier = f"Transivar-{nom.value}-{date.today()}.{demande.format.value}"
        enregistrer(
            self,
            self._contexte,
            fichier,
            lambda client: client.telecharger(f"/rapports/{nom.value}", **parametres),
        )
