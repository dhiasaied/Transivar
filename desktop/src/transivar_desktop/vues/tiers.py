"""Écran « Clients et partenaires »."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QFileDialog, QLineEdit, QVBoxLayout, QWidget
from transivar_shared.acces import Permission
from transivar_shared.commun import Page
from transivar_shared.tiers import GenreTiers, ResultatImport, TiersLecture, TiersSaisie

from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.copie import MASQUE
from transivar_desktop.vues.composants import bouton, confirmer, informer, rangee, texte
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre
from transivar_desktop.vues.tableau import Colonne, TableauPagine

CHAMPS = (
    Champ("raison_sociale", "Raison sociale", large=True),
    Champ("est_client", "Client", Genre.CASE),
    Champ("est_fournisseur", "Fournisseur", Genre.CASE),
    Champ("est_transporteur", "Transporteur", Genre.CASE),
    Champ("assujetti_tva", "Assujetti à la TVA", Genre.CASE),
    Champ("pays", "Pays", aide="Code à deux lettres : TN, FR, IT…"),
    Champ("matricule_fiscal", "Matricule fiscal", aide="Exemple : 1234567A/A/M/000"),
    Champ("code_douane", "Code en douane"),
    Champ("rib", "RIB ou IBAN"),
    Champ("adresse", "Adresse", large=True),
    Champ("code_postal", "Code postal"),
    Champ("ville", "Ville"),
    Champ("telephone", "Téléphone"),
    Champ("email", "Adresse électronique"),
    Champ("contact_nom", "Contact"),
    Champ("contact_telephone", "Téléphone du contact"),
    Champ("contact_email", "Adresse électronique du contact"),
    Champ("notes", "Notes", Genre.LONG),
)


def chercher_tiers(
    genre: GenreTiers | None,
) -> Callable[[ClientApi, str], list[tuple[Any, str]]]:
    """Source d'un champ de recherche, limitée à un rôle."""

    def source(client: ClientApi, q: str) -> list[tuple[Any, str]]:
        page = client.lire("/tiers", Page[TiersLecture], q=q, genre=genre, taille=12)
        return [(t.id, f"{t.raison_sociale} ({t.pays})") for t in page.elements]

    return source


class VueTiers(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        modifiable = contexte.peut(Permission.TIERS_MODIFIER)
        self.recherche = QLineEdit()
        self.recherche.setPlaceholderText("Nom, ville, contact ou matricule fiscal")
        self.recherche.setAccessibleName("Rechercher")
        self.recherche.setClearButtonEnabled(True)
        self.genre = QComboBox()
        self.genre.setAccessibleName("Rôle")
        self.genre.addItem("Tous les rôles", None)
        for genre in GenreTiers:
            self.genre.addItem(f"{genre.libelle}s", genre.value)

        self.liste = TableauPagine(
            contexte,
            [
                Colonne("Raison sociale", lambda t: t.raison_sociale),
                Colonne("Rôles", lambda t: t.roles, 200),
                Colonne("Ville", lambda t: t.ville or "", 140),
                Colonne("Pays", lambda t: t.pays, 60),
                Colonne("Téléphone", lambda t: t.telephone or "", 140),
            ],
            self._charger,
            "Aucun résultat. Modifiez la recherche ou ajoutez un partenaire.",
        )
        attente = QTimer(self, singleShot=True, interval=250)
        attente.timeout.connect(lambda: self.liste.actualiser(1))
        self.recherche.textChanged.connect(lambda _: attente.start())
        self.genre.currentIndexChanged.connect(lambda _: self.liste.actualiser(1))
        self.liste.table.ouvert.connect(self._editer)
        self.supprimer = bouton("Supprimer", self._supprimer, visible=modifiable)
        self.supprimer.setEnabled(False)
        self.liste.table.choisi.connect(lambda t: self.supprimer.setEnabled(t is not None))

        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        page.addLayout(
            rangee(
                texte("Clients et partenaires", "titre"),
                self.supprimer,
                bouton("Importer un classeur", self._importer, visible=modifiable),
                bouton("Nouveau", lambda: self._editer(None), "principal", modifiable),
            )
        )
        filtres = rangee(self.recherche, self.genre)
        filtres.setStretch(0, 1)
        page.addLayout(filtres)
        page.addWidget(self.liste, 1)

    def _charger(self, client: ClientApi, page: int, taille: int) -> Page[TiersLecture]:
        return client.lire(
            "/tiers",
            Page[TiersLecture],
            page=page,
            taille=taille,
            q=self.recherche.text().strip(),
            genre=self.genre.currentData(),
        )

    def _editer(self, tiers: TiersLecture | None) -> None:
        if not self._contexte.peut(Permission.TIERS_MODIFIER):
            if tiers:
                valeurs = tiers.model_dump()
                lignes = [
                    f"{c.libelle} : {valeurs[c.nom]}"
                    for c in CHAMPS
                    if c.genre is not Genre.CASE and valeurs[c.nom]
                ]
                informer(self, "\n".join([f"Rôles : {tiers.roles}", *lignes]))
            return

        # Copie locale : le RIB, réduit à sa fin, ne se modifie qu'avec une connexion.
        masque = tiers is not None and (tiers.rib or "").startswith(MASQUE)

        def envoyer(client: ClientApi, donnees: TiersSaisie) -> TiersLecture:
            if tiers is None:
                return client.envoyer("POST", "/tiers", TiersLecture, donnees)
            parametres: dict[str, Any] = {"version": tiers.version}
            if masque:
                parametres["depuis_copie"] = True
            return client.envoyer(
                "PUT",
                f"/tiers/{tiers.id}",
                TiersLecture,
                donnees,
                **parametres,
            )

        dialogue = Formulaire(
            self._contexte,
            "Modifier la fiche" if tiers else "Nouveau client ou partenaire",
            TiersSaisie,
            [c for c in CHAMPS if not masque or c.nom != "rib"],
            envoyer,
            tiers.model_dump() if tiers else {"pays": "TN", "assujetti_tva": True},
            parent=self,
        )
        dialogue.reussi.connect(lambda _: self.liste.actualiser())
        dialogue.open()

    def _supprimer(self) -> None:
        tiers = self.liste.table.selection
        if tiers and confirmer(self, f"Supprimer {tiers.raison_sociale} ?", "Supprimer"):
            self._contexte.executer(
                lambda client: client.envoyer(
                    "DELETE", f"/tiers/{tiers.id}", type(None), version=tiers.version
                ),
                lambda _: self.liste.actualiser(),
            )

    def _importer(self) -> None:
        importer_classeur(self, self._contexte, "/tiers", self.liste.actualiser)


def importer_classeur(
    parent: QWidget, contexte: Contexte, chemin: str, fini: Callable[[], None]
) -> None:
    """Contrôle un classeur, montre le résultat, puis l'enregistre après accord."""
    if confirmer(
        parent,
        "Le classeur doit suivre le modèle Transivar. Voulez-vous d'abord enregistrer ce modèle ?",
        "Enregistrer le modèle",
    ):
        nom, _ = QFileDialog.getSaveFileName(parent, "Modèle", "modele.xlsx", "Excel (*.xlsx)")
        if nom:
            contexte.executer(
                lambda client: Path(nom).write_bytes(client.telecharger(f"{chemin}/modele")),
                lambda _: informer(parent, f"Modèle enregistré : {nom}"),
            )
        return
    nom, _ = QFileDialog.getOpenFileName(parent, "Classeur à importer", "", "Excel (*.xlsx)")
    if not nom:
        return

    def envoyer(client: ClientApi, simulation: bool) -> ResultatImport:
        fichier = Path(nom)
        return client.envoyer(
            "POST",
            f"{chemin}/import",
            ResultatImport,
            fichiers={"fichier": (fichier.name, fichier.read_bytes())},
            simulation=simulation,
        )

    def montrer(resultat: ResultatImport) -> None:
        if resultat.enregistre:
            informer(parent, f"{resultat.lignes} lignes importées.")
            fini()
        elif resultat.erreurs:
            lignes = [f"Ligne {e.ligne} : {e.message}" for e in resultat.erreurs[:15]]
            reste = len(resultat.erreurs) - len(lignes)
            if reste:
                lignes.append(f"… et {reste} autres erreurs.")
            informer(parent, "Rien n'a été importé. À corriger :\n\n" + "\n".join(lignes))
        elif confirmer(parent, f"{resultat.lignes} lignes prêtes. Les enregistrer ?", "Importer"):
            contexte.executer(lambda client: envoyer(client, False), montrer)

    contexte.executer(lambda client: envoyer(client, True), montrer)
