"""Clients, fournisseurs et transporteurs."""

import re
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import AfterValidator, StringConstraints, model_validator

from transivar_shared.commun import (
    CodePays,
    Court,
    Email,
    Lecture,
    LectureEntite,
    Long,
    Nom,
    Saisie,
)
from transivar_shared.erreurs import DetailErreur


class GenreTiers(StrEnum):
    CLIENT = "client"
    FOURNISSEUR = "fournisseur"
    TRANSPORTEUR = "transporteur"

    @property
    def libelle(self) -> str:
        return self.value.capitalize()


def _iban_valide(iban: str) -> bool:
    chiffres = "".join(str(int(c, 36)) for c in iban[4:] + iban[:4])
    return int(chiffres) % 97 == 1


def normaliser_compte(valeur: str) -> str:
    """Accepte un RIB tunisien (20 chiffres) ou un IBAN, et contrôle sa clé."""
    compte = re.sub(r"[\s-]", "", valeur).upper()
    if re.fullmatch(r"[0-9]{20}", compte):
        valide = int(compte[:18]) * 100 % 97 + int(compte[18:]) == 97
    else:
        valide = bool(re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", compte)) and _iban_valide(
            compte
        )
    if not valide:
        raise ValueError("Ce RIB ou cet IBAN est incorrect : vérifiez les chiffres saisis.")
    return compte


def normaliser_matricule(valeur: str) -> str:
    return re.sub(r"[\s/.-]", "", valeur).upper()


Compte = Annotated[str, StringConstraints(max_length=60), AfterValidator(normaliser_compte)]
Matricule = Annotated[
    str, StringConstraints(min_length=1, max_length=40), AfterValidator(normaliser_matricule)
]


class TiersSaisie(Saisie):
    raison_sociale: Nom
    est_client: bool = False
    est_fournisseur: bool = False
    est_transporteur: bool = False
    pays: CodePays = "TN"
    matricule_fiscal: Matricule | None = None
    assujetti_tva: bool = True
    code_douane: Court | None = None
    rib: Compte | None = None
    adresse: Nom | None = None
    code_postal: Court | None = None
    ville: Nom | None = None
    telephone: Court | None = None
    email: Email | None = None
    contact_nom: Nom | None = None
    contact_telephone: Court | None = None
    contact_email: Email | None = None
    notes: Long | None = None

    @model_validator(mode="after")
    def _verifier(self) -> Self:
        if not (self.est_client or self.est_fournisseur or self.est_transporteur):
            raise ValueError("Cochez au moins un rôle : client, fournisseur ou transporteur.")
        if (
            self.pays == "TN"
            and self.matricule_fiscal
            and not re.fullmatch(r"[0-9]{7}[A-Z]([A-Z]{2}[0-9]{3})?", self.matricule_fiscal)
        ):
            raise ValueError("Matricule fiscal tunisien attendu : 1234567A/A/M/000.")
        return self


class TiersResume(Lecture):
    """Ce qu'affichent les listes et les dossiers."""

    id: UUID
    raison_sociale: str
    pays: str


class TiersLecture(LectureEntite):
    raison_sociale: str
    est_client: bool
    est_fournisseur: bool
    est_transporteur: bool
    pays: str
    matricule_fiscal: str | None
    assujetti_tva: bool
    code_douane: str | None
    # Réduit aux quatre derniers caractères sans la permission nécessaire.
    rib: str | None
    adresse: str | None
    code_postal: str | None
    ville: str | None
    telephone: str | None
    email: str | None
    contact_nom: str | None
    contact_telephone: str | None
    contact_email: str | None
    notes: str | None

    @property
    def roles(self) -> str:
        roles = (
            (self.est_client, GenreTiers.CLIENT),
            (self.est_fournisseur, GenreTiers.FOURNISSEUR),
            (self.est_transporteur, GenreTiers.TRANSPORTEUR),
        )
        return ", ".join(genre.libelle for oui, genre in roles if oui)


class ErreurLigne(DetailErreur):
    ligne: int


class ResultatImport(Lecture):
    lignes: int
    erreurs: list[ErreurLigne]
    enregistre: bool
