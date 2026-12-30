"""Éléments communs aux formats échangés."""

import unicodedata
from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from pydantic_core import ErrorDetails

from transivar_shared.erreurs import DetailErreur


def normaliser(texte: str) -> str:
    """Minuscules sans accents : « Société » et « SOCIETE » se retrouvent."""
    decompose = unicodedata.normalize("NFKD", texte.replace("\x00", ""))
    return "".join(c for c in decompose if not unicodedata.combining(c)).casefold()


def _majuscules(valeur: Any) -> Any:
    return valeur.strip().upper() if isinstance(valeur, str) else valeur


# Appliqué avant le contrôle du format : « tun » est accepté et devient « TUN ».
Majuscules = BeforeValidator(_majuscules)

Court = Annotated[str, StringConstraints(min_length=1, max_length=60)]
Nom = Annotated[str, StringConstraints(min_length=1, max_length=160)]
Long = Annotated[str, StringConstraints(min_length=1, max_length=2000)]
CodePays = Annotated[str, Majuscules, StringConstraints(pattern=r"^[A-Z]{2}$")]
Devise = Annotated[str, Majuscules, StringConstraints(pattern=r"^[A-Z]{3}$")]
Email = Annotated[
    str,
    StringConstraints(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=160, to_lower=True),
]
Montant = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=3)]
Quantite = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=3)]
Poids = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=3)]
Taux = Annotated[Decimal, Field(ge=0, le=1000, max_digits=8, decimal_places=4)]


class Saisie(BaseModel):
    """Données envoyées par un poste : tout champ inconnu est refusé."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="before")
    @classmethod
    def _refuser_caractere_nul(cls, donnees: Any) -> Any:
        if isinstance(donnees, dict) and any(
            isinstance(v, str) and "\x00" in v for v in donnees.values()
        ):
            raise ValueError("caractère interdit")
        return donnees


class Lecture(BaseModel):
    """Données renvoyées par le serveur : un poste plus ancien ignore les ajouts."""

    model_config = ConfigDict(extra="ignore", from_attributes=True)


class LectureEntite(Lecture):
    id: UUID
    version: int
    modifie_le: datetime


class Page[T](BaseModel):
    elements: list[T]
    total: int
    page: int
    taille: int


MESSAGES_VALIDATION = {
    "missing": "Ce champ est obligatoire.",
    "string_too_short": "La valeur est trop courte.",
    "string_too_long": "La valeur est trop longue.",
    "string_pattern_mismatch": "Le format n'est pas valide.",
    "string_type": "Ce champ est obligatoire.",
    "uuid_parsing": "L'identifiant n'est pas valide.",
    "json_invalid": "Le contenu envoyé est illisible.",
    "decimal_parsing": "Indiquez un nombre.",
    "decimal_type": "Ce champ est obligatoire.",
    "decimal_max_places": "Trop de chiffres après la virgule.",
    "int_parsing": "Indiquez un nombre entier.",
    "greater_than": "La valeur doit être supérieure à zéro.",
    "greater_than_equal": "La valeur est trop petite.",
    "less_than_equal": "La valeur est trop grande.",
    "date_from_datetime_parsing": "Indiquez une date.",
    "enum": "Choisissez une valeur de la liste.",
}


def details_validation(
    erreurs: Iterable[ErrorDetails | dict[str, Any]], ignorer: int = 0
) -> list[DetailErreur]:
    """Traduit les erreurs de Pydantic ; ``ignorer`` retire le préfixe « body »."""
    details = []
    for erreur in erreurs:
        message = MESSAGES_VALIDATION.get(erreur["type"], "La valeur n'est pas valide.")
        if erreur["type"] == "value_error":
            # Message rédigé par nos propres contrôles.
            message = str(erreur.get("ctx", {}).get("error", message))
        champ = ".".join(str(partie) for partie in erreur["loc"][ignorer:])
        details.append(DetailErreur(champ=champ, message=message))
    return details
