"""Utilisateurs, rôles, agences et journal d'audit."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from pydantic import Field, StringConstraints

from transivar_shared.commun import Email, Lecture, LectureEntite, Majuscules, Nom, Saisie


class Role(StrEnum):
    ADMINISTRATEUR = "administrateur"
    AGENT = "agent"
    DECLARANT = "declarant"
    COMPTABLE = "comptable"
    CONSULTATION = "consultation"

    @property
    def libelle(self) -> str:
        return {
            Role.ADMINISTRATEUR: "Administrateur",
            Role.AGENT: "Agent de transit",
            Role.DECLARANT: "Déclarant",
            Role.COMPTABLE: "Comptable",
            Role.CONSULTATION: "Consultation",
        }[self]


class Permission(StrEnum):
    LIRE = "lire"
    ADMINISTRER = "administrer"
    AUDIT_LIRE = "audit_lire"
    TIERS_MODIFIER = "tiers_modifier"
    BANQUE_LIRE = "banque_lire"
    DOSSIERS_MODIFIER = "dossiers_modifier"
    MARCHANDISES_MODIFIER = "marchandises_modifier"
    DOCUMENTS_MODIFIER = "documents_modifier"
    DECLARATIONS_MODIFIER = "declarations_modifier"
    FRAIS_MODIFIER = "frais_modifier"
    FACTURER = "facturer"


PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMINISTRATEUR: frozenset(Permission),
    Role.AGENT: frozenset(
        {
            Permission.LIRE,
            Permission.TIERS_MODIFIER,
            Permission.BANQUE_LIRE,
            Permission.DOSSIERS_MODIFIER,
            Permission.MARCHANDISES_MODIFIER,
            Permission.DOCUMENTS_MODIFIER,
            Permission.FRAIS_MODIFIER,
        }
    ),
    Role.DECLARANT: frozenset(
        {
            Permission.LIRE,
            Permission.MARCHANDISES_MODIFIER,
            Permission.DOCUMENTS_MODIFIER,
            Permission.DECLARATIONS_MODIFIER,
        }
    ),
    Role.COMPTABLE: frozenset(
        {
            Permission.LIRE,
            Permission.BANQUE_LIRE,
            Permission.FRAIS_MODIFIER,
            Permission.FACTURER,
        }
    ),
    Role.CONSULTATION: frozenset({Permission.LIRE}),
}

MotDePasse = Annotated[str, Field(min_length=12, max_length=200)]
CodeAgence = Annotated[str, Majuscules, StringConstraints(pattern=r"^[A-Z0-9]{2,10}$")]


class AgenceSaisie(Saisie):
    code: CodeAgence
    nom: Nom
    ville: Nom


class AgenceLecture(LectureEntite):
    code: str
    nom: str
    ville: str


class DemandeConnexion(Saisie):
    email: Email
    # Longueur libre : la règle des 12 caractères ne concerne que les nouveaux mots de passe.
    mot_de_passe: Annotated[str, Field(min_length=1, max_length=200)]
    code: str | None = None


class DemandeRenouvellement(Saisie):
    renouvellement: str


class Profil(Lecture):
    id: UUID
    nom: str
    email: str
    role: Role
    # Vide pour un administrateur : il voit toutes les agences.
    agences: list[UUID]
    doit_changer_mot_de_passe: bool
    double_authentification: bool

    def peut(self, permission: Permission) -> bool:
        return permission in PERMISSIONS[self.role]


class Jetons(Lecture):
    acces: str
    renouvellement: str
    profil: Profil


class ChangementMotDePasse(Saisie):
    actuel: str
    nouveau: MotDePasse


class ConfirmationMotDePasse(Saisie):
    mot_de_passe: str


class ConfirmationCode(Saisie):
    code: str


class SecretDoubleAuthentification(Lecture):
    secret: str
    adresse: str


class UtilisateurSaisie(Saisie):
    nom: Nom
    email: Email
    role: Role
    agences: list[UUID] = Field(default_factory=list)
    actif: bool = True


class UtilisateurLecture(LectureEntite):
    nom: str
    email: str
    role: Role
    agences: list[UUID]
    actif: bool
    double_authentification: bool
    derniere_connexion: datetime | None


class MotDePasseProvisoire(Lecture):
    utilisateur: UtilisateurLecture
    # Montré une seule fois : le serveur n'en garde qu'une empreinte.
    mot_de_passe: str


class AuditLecture(Lecture):
    id: int
    date: datetime
    auteur: str
    poste: str | None
    suivi: str | None
    action: str
    objet_type: str
    objet_id: UUID | None
    avant: dict[str, Any] | None
    apres: dict[str, Any] | None


class VerificationAudit(Lecture):
    integre: bool
    lignes: int
    # Première ligne dont l'empreinte ne correspond plus.
    premiere_anomalie: int | None = None
