"""Contrôles du serveur et sauvegardes, montrés aux administrateurs."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class Niveau(StrEnum):
    BON = "bon"
    ATTENTION = "attention"
    CRITIQUE = "critique"

    @property
    def libelle(self) -> str:
        return {
            Niveau.BON: "Normal",
            Niveau.ATTENTION: "À surveiller",
            Niveau.CRITIQUE: "À traiter",
        }[self]


class NatureSauvegarde(StrEnum):
    COPIE = "copie"
    VERIFICATION = "verification"

    @property
    def libelle(self) -> str:
        return {
            NatureSauvegarde.COPIE: "Copie complète",
            NatureSauvegarde.VERIFICATION: "Essai de restauration",
        }[self]


class StatutSauvegarde(StrEnum):
    EN_COURS = "en_cours"
    REUSSIE = "reussie"
    ECHOUEE = "echouee"

    @property
    def libelle(self) -> str:
        return {
            StatutSauvegarde.EN_COURS: "En cours",
            StatutSauvegarde.REUSSIE: "Réussie",
            StatutSauvegarde.ECHOUEE: "Échouée",
        }[self]


class Controle(BaseModel):
    intitule: str
    niveau: Niveau
    constat: str
    # Vide quand il n'y a rien à faire.
    conseil: str = ""


class SauvegardeLecture(BaseModel):
    model_config = {"from_attributes": True}

    nature: NatureSauvegarde
    statut: StatutSauvegarde
    nom: str
    debut: datetime
    fin: datetime | None
    taille: int
    message: str | None


class Supervision(BaseModel):
    heure: datetime
    controles: list[Controle]
    sauvegardes: list[SauvegardeLecture] = Field(default_factory=list)
    copie_demandee: bool = False

    @property
    def anomalies(self) -> int:
        return sum(c.niveau is not Niveau.BON for c in self.controles)


class CompteAnomalies(BaseModel):
    anomalies: int
