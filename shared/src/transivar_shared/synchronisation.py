"""Échanges entre la copie locale d'un poste et le serveur."""

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import Field

from transivar_shared.acces import AgenceLecture, Permission
from transivar_shared.commun import Lecture, Saisie
from transivar_shared.declarations import DeclarationLecture, EtapeLecture
from transivar_shared.documents import DocumentSaisie, DocumentsDossier
from transivar_shared.dossiers import (
    ConteneurSaisie,
    DossierLecture,
    DossierSaisie,
    ExpeditionSaisie,
    MarchandiseSaisie,
    Note,
)
from transivar_shared.echeances import EcheanceLecture
from transivar_shared.regles import JeuLecture
from transivar_shared.risques import RisqueLecture
from transivar_shared.tiers import TiersLecture, TiersSaisie


class Objet(StrEnum):
    """Ce qu'un poste peut enregistrer sans connexion."""

    DOSSIER = "dossier"
    TIERS = "tiers"
    MARCHANDISE = "marchandise"
    EXPEDITION = "expedition"
    CONTENEUR = "conteneur"
    DOCUMENT = "document"
    NOTE = "note"

    @property
    def libelle(self) -> str:
        return {
            "dossier": "Dossier",
            "tiers": "Client ou partenaire",
            "marchandise": "Marchandise",
            "expedition": "Expédition",
            "conteneur": "Conteneur",
            "document": "Document",
            "note": "Note",
        }[self]

    @property
    def saisie(self) -> type[Saisie]:
        return _SAISIES[self]

    @property
    def permission(self) -> Permission:
        return _PERMISSIONS[self]

    @property
    def modifiable(self) -> bool:
        """Les documents et les notes s'ajoutent seulement."""
        return self not in (Objet.DOCUMENT, Objet.NOTE)


_SAISIES: dict[Objet, type[Saisie]] = {
    Objet.DOSSIER: DossierSaisie,
    Objet.TIERS: TiersSaisie,
    Objet.MARCHANDISE: MarchandiseSaisie,
    Objet.EXPEDITION: ExpeditionSaisie,
    Objet.CONTENEUR: ConteneurSaisie,
    Objet.DOCUMENT: DocumentSaisie,
    Objet.NOTE: Note,
}
_PERMISSIONS = {
    Objet.DOSSIER: Permission.DOSSIERS_MODIFIER,
    Objet.TIERS: Permission.TIERS_MODIFIER,
    Objet.MARCHANDISE: Permission.MARCHANDISES_MODIFIER,
    Objet.EXPEDITION: Permission.DOSSIERS_MODIFIER,
    Objet.CONTENEUR: Permission.DOSSIERS_MODIFIER,
    Objet.DOCUMENT: Permission.DOCUMENTS_MODIFIER,
    Objet.NOTE: Permission.MARCHANDISES_MODIFIER,
}


class Action(StrEnum):
    CREER = "creer"
    MODIFIER = "modifier"


class Operation(Saisie):
    # Un second envoi avec la même clé ne change rien : la première réponse est renvoyée.
    cle: UUID
    objet: Objet
    action: Action
    id: UUID
    dossier_id: UUID | None = None
    # Version affichée quand la modification a été faite.
    version: int | None = None
    # Création : tous les champs. Modification : les seuls champs changés.
    valeurs: dict[str, Any]
    # Valeur de départ de chaque champ changé.
    base: dict[str, Any] = Field(default_factory=dict)
    # L'utilisateur a choisi entre sa valeur et celle du serveur.
    resolution: bool = False
    # Saisie faite sans connexion, et non envoyée aussitôt.
    hors_ligne: bool = False
    fait_le: datetime


class EtatOperation(StrEnum):
    APPLIQUEE = "appliquee"
    # Un autre utilisateur avait changé d'autres champs : les deux saisies sont gardées.
    FUSIONNEE = "fusionnee"
    # Le même champ a deux valeurs : rien n'est enregistré avant un choix.
    CONFLIT = "conflit"


class ChampEnConflit(Lecture):
    champ: str
    base: Any
    serveur: Any
    poste: Any
    auteur: str | None = None
    date: datetime | None = None


class ResultatOperation(Lecture):
    etat: EtatOperation
    id: UUID
    version: int | None = None
    # Numéro définitif d'un dossier créé sur le poste.
    numero: str | None = None
    conflits: list[ChampEnConflit] = Field(default_factory=list)


class PaquetDossier(Lecture):
    """Tout ce qu'affiche un dossier ouvert."""

    dossier: DossierLecture
    documents: DocumentsDossier | None = None
    declarations: list[DeclarationLecture] | None = None
    etapes: list[EtapeLecture] | None = None
    echeances: list[EcheanceLecture] | None = None
    risque: RisqueLecture | None = None


class Changements(Lecture):
    # Résume les droits et les règles : s'il change, la copie locale est refaite.
    perimetre: str
    repartir: bool
    # À renvoyer au prochain appel.
    repere: int
    reste: bool
    # Durée d'utilisation sans connexion ; 0 l'interdit.
    jours: int
    dossiers: list[PaquetDossier] = Field(default_factory=list)
    tiers: list[TiersLecture] = Field(default_factory=list)
    supprimes: list[UUID] = Field(default_factory=list)
    # Envoyées seulement quand la copie est refaite.
    agences: list[AgenceLecture] = Field(default_factory=list)
    regles: JeuLecture | None = None
