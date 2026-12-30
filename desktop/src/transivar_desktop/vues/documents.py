"""Onglet « Documents » : pièces attendues et fichiers déposés."""

from pathlib import Path
from typing import Any
from uuid import UUID

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog
from transivar_shared.acces import Permission
from transivar_shared.documents import (
    FORMATS,
    DocumentLecture,
    DocumentSaisie,
    DocumentsDossier,
    PieceAttendue,
)
from transivar_shared.extraction import AnalyseResume, StatutAnalyse

from transivar_desktop import theme
from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.formats import jour, moment
from transivar_desktop.vues.composants import bouton, informer, rangee, texte
from transivar_desktop.vues.dossier import Liste, Onglet
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre
from transivar_desktop.vues.tableau import Colonne, Tableau
from transivar_desktop.vues.verification import (
    CHAMPS_DOCUMENT,
    CONSULTABLES,
    COULEURS,
    verifier,
)

FILTRE = "Documents (" + " ".join(f"*.{extension}" for extension in FORMATS) + ")"


def _etat(piece: PieceAttendue) -> str:
    if piece.fournie:
        return "Fournie"
    if piece.expiree:
        return "Expirée"
    return "Manquante" if piece.obligatoire else "Facultative"


def _couleur(piece: PieceAttendue) -> str | None:
    if piece.fournie:
        return theme.VERT
    return theme.ROUGE if piece.obligatoire or piece.expiree else None


def _moment_attendu(piece: PieceAttendue) -> str:
    quand = "Avant le dépôt" if piece.avant_depot else "Avant la clôture"
    return f"{quand} (règle à vérifier)" if piece.a_verifier else quand


def _derniere(document: DocumentLecture) -> str:
    version = document.versions[0]
    suffixe = f" (version {version.numero})" if version.numero > 1 else ""
    return version.nom_fichier + suffixe


RELECTURE = 3000


class OngletDocuments(Onglet):
    def afficher(self) -> None:
        self._attente = texte("Chargement…", "discret")
        self.page.addWidget(self._attente)
        self.page.addStretch(1)
        self.contexte.executer(
            lambda client: client.lire(self._chemin(), DocumentsDossier), self._montrer
        )

    def _chemin(self) -> str:
        return f"/dossiers/{self.dossier.id}/documents"

    def _montrer(self, etat: DocumentsDossier) -> None:
        self._attente.hide()
        self.page.takeAt(self.page.count() - 1)
        self._pieces = etat.pieces
        modifiable = self.peut(Permission.DOCUMENTS_MODIFIER)
        manquantes = [p for p in etat.pieces if p.obligatoire and not p.fournie]
        if etat.provisoire:
            bilan, nom = "Les pièces attendues seront connues après l'envoi du dossier", "discret"
        elif etat.regles_id is None:
            bilan, nom = "Aucune règle publiée : les pièces attendues sont inconnues.", "alerte"
        elif manquantes:
            pluriel = "s" if len(manquantes) > 1 else ""
            bilan = f"{len(manquantes)} pièce{pluriel} obligatoire{pluriel} à fournir"
            nom = "erreur"
        else:
            bilan, nom = "Toutes les pièces obligatoires sont là", "succes"

        etiquette = texte(bilan, nom)
        etiquette.setWordWrap(False)
        pieces = Tableau(
            [
                Colonne("Pièce attendue", lambda p: p.libelle),
                Colonne("État", _etat, 110, couleur=_couleur),
                Colonne("Échéance", _moment_attendu, 250),
            ]
        )
        pieces.remplir(sorted(etat.pieces, key=lambda p: (p.fournie, not p.obligatoire)))
        if modifiable:
            pieces.ouvert.connect(lambda p: self._deposer(p.code))
        self.page.addSpacing(10)
        self.page.addLayout(rangee(texte("Pièces attendues", "section"), etiquette))
        self.page.addWidget(pieces, 3)
        pieces.setVisible(not etat.provisoire)

        self._enregistrer = bouton("Enregistrer sous…", self._telecharger)
        self._remplacer = bouton("Nouvelle version", self._ajouter_version, visible=modifiable)
        self._relire = bouton("Relire le fichier", self._demander_lecture, visible=modifiable)
        self._verifier = bouton("Vérifier les données", self._ouvrir_verification)
        actions = (self._verifier, self._relire, self._enregistrer, self._remplacer)
        self._analyses: dict[UUID, AnalyseResume] = {}
        self.liste = Liste(
            "Fichiers déposés",
            [
                Colonne("Document", lambda d: d.libelle),
                Colonne("Référence", lambda d: d.reference or "", 130),
                Colonne("Fichier", _derniere),
                Colonne(
                    "Valable jusqu'au",
                    lambda d: jour(d.expire_le),
                    130,
                    couleur=lambda d: theme.ROUGE if d.expire else None,
                ),
                Colonne("Déposé le", lambda d: moment(d.versions[0].depose_le), 135),
                Colonne("Données lues", self._etat_lecture, 110, couleur=self._couleur_lecture),
            ],
            "Aucun fichier déposé.",
            "Déposer un fichier",
            self._editer,
            lambda d: self.supprimer("documents", d, f"« {d.libelle} »"),
            modifiable,
        )
        for action in actions:
            action.setEnabled(False)
        self.liste.table.choisi.connect(self._selectionner)
        self._documents = etat.documents
        self.liste.remplir(etat.documents)
        self.page.addWidget(self.liste, 2)
        if etat.documents:
            self.page.addLayout(rangee(texte("Fichier choisi", "discret"), *actions))
        self._attente_lecture = QTimer(self, singleShot=True, interval=RELECTURE)
        self._attente_lecture.timeout.connect(self._suivre)
        if etat.documents:
            self._suivre()

    def _suivre(self) -> None:
        """Montre l'avancement de la lecture. Sans connexion, la colonne reste vide."""
        chemin = f"/dossiers/{self.dossier.id}/analyses"
        self.contexte.executer(
            lambda client: client.lire(chemin, list[AnalyseResume]),
            self._noter_lectures,
            lambda _: None,
        )

    def _noter_lectures(self, analyses: list[AnalyseResume]) -> None:
        nouvelles = {a.document_id: a for a in analyses}
        if nouvelles != self._analyses:
            choisi = self.liste.table.selection
            self._analyses = nouvelles
            self.liste.remplir(self._documents)
            if choisi in self._documents:
                self.liste.table.selectRow(self._documents.index(choisi))
        if any(a.statut.en_marche for a in analyses):
            self._attente_lecture.start()

    def _etat_lecture(self, document: DocumentLecture) -> str:
        analyse = self._analyses.get(document.id)
        if analyse is None:
            return ""
        if analyse.statut is StatutAnalyse.A_VERIFIER:
            return f"{analyse.restants} à vérifier"
        return analyse.statut.libelle

    def _couleur_lecture(self, document: DocumentLecture) -> str | None:
        analyse = self._analyses.get(document.id)
        return COULEURS.get(analyse.statut) if analyse else None

    def _demander_lecture(self) -> None:
        document = self.liste.table.selection
        if document:
            chemin = f"{self._chemin()}/{document.id}/analyse"
            self.contexte.executer(
                lambda client: client.envoyer("POST", chemin, AnalyseResume),
                lambda _: self._suivre(),
            )

    def _ouvrir_verification(self) -> None:
        document = self.liste.table.selection
        analyse = self._analyses.get(document.id) if document else None
        if analyse:
            verifier(self.contexte, analyse.id, self, self.vue.recharger)

    def _selectionner(self, document: DocumentLecture | None) -> None:
        self._enregistrer.setEnabled(document is not None)
        self._remplacer.setEnabled(document is not None)
        analyse = self._analyses.get(document.id) if document else None
        self._relire.setEnabled(
            document is not None and not (analyse is not None and analyse.statut.en_marche)
        )
        self._verifier.setEnabled(analyse is not None and analyse.statut in CONSULTABLES)

    def _champs(self) -> list[Champ]:
        types = [(p.code, p.libelle) for p in self._pieces]
        return [
            Champ("type", "Type", Genre.CHOIX, [*types, ("AUTRE", "Autre document")]),
            Champ("libelle", "Libellé", aide="Obligatoire pour un autre document"),
            *CHAMPS_DOCUMENT,
            Champ("remarque", "Remarque", Genre.LONG),
        ]

    def _choisir(self) -> Path | None:
        nom, _ = QFileDialog.getOpenFileName(self, "Fichier à déposer", "", FILTRE)
        return Path(nom) if nom else None

    def _editer(self, document: DocumentLecture | None) -> None:
        if document is None:
            self._deposer()
            return
        champs = self._champs()
        if document.type not in {code for code, _ in champs[0].choix}:
            # Type d'une ancienne règle : il reste affiché tel quel.
            choix = [(document.type, document.libelle), *champs[0].choix]
            champs[0] = Champ("type", "Type", Genre.CHOIX, choix)
        self.saisir(
            "Modifier le document",
            DocumentSaisie,
            champs,
            "documents",
            document,
            document.model_dump(),
        )

    def _deposer(self, type_: str | None = None) -> None:
        fichier = self._choisir()
        if fichier:
            self.formulaire_depot(fichier, type_).open()

    def formulaire_depot(self, fichier: Path, type_: str | None = None) -> Formulaire:
        def envoyer(client: ClientApi, donnees: DocumentSaisie) -> Any:
            return client.envoyer(
                "POST",
                self._chemin(),
                DocumentLecture,
                fichiers={"fichier": (fichier.name, fichier.read_bytes())},
                formulaire={"donnees": donnees.model_dump_json()},
            )

        dialogue = Formulaire(
            self.contexte,
            "Déposer un fichier",
            DocumentSaisie,
            self._champs(),
            envoyer,
            {"type": type_},
            "Déposer",
            introduction=fichier.name,
            parent=self,
        )
        dialogue.reussi.connect(lambda _: self.vue.recharger())
        return dialogue

    def _ajouter_version(self) -> None:
        document, fichier = self.liste.table.selection, self._choisir()
        if not document or not fichier:
            return
        self.contexte.executer(
            lambda client: client.envoyer(
                "POST",
                f"{self._chemin()}/{document.id}/versions",
                DocumentLecture,
                fichiers={"fichier": (fichier.name, fichier.read_bytes())},
            ),
            lambda _: self.vue.recharger(),
        )

    def _telecharger(self) -> None:
        document = self.liste.table.selection
        if not document:
            return
        version = document.versions[0]
        nom, _ = QFileDialog.getSaveFileName(self, "Enregistrer sous", version.nom_fichier)
        if nom:
            chemin = f"{self._chemin()}/{document.id}/versions/{version.numero}"
            self.contexte.executer(
                lambda client: Path(nom).write_bytes(client.telecharger(chemin)),
                lambda _: informer(self, f"Fichier enregistré : {nom}"),
            )
