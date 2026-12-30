"""État du serveur, affiché par le poste."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel


class EtatBase(StrEnum):
    DISPONIBLE = "disponible"
    INDISPONIBLE = "indisponible"


class EtatStructure(StrEnum):
    A_JOUR = "a_jour"
    A_MIGRER = "a_migrer"
    INCONNUE = "inconnue"


class EtatServeur(BaseModel):
    version: str
    version_api: int
    heure_serveur: datetime
    base: EtatBase
    structure: EtatStructure

    @property
    def pret(self) -> bool:
        return self.base is EtatBase.DISPONIBLE and self.structure is EtatStructure.A_JOUR
