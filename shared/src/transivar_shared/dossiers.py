"""Dossiers de transit : marchandises, expéditions et conteneurs."""

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from transivar_shared.commun import (
    CodePays,
    Court,
    Devise,
    Lecture,
    LectureEntite,
    Long,
    Majuscules,
    Montant,
    Nom,
    Poids,
    Quantite,
    Saisie,
)
from transivar_shared.tiers import TiersResume


class Sens(StrEnum):
    IMPORT = "import"
    EXPORT = "export"

    @property
    def libelle(self) -> str:
        return self.value.capitalize()


class Mode(StrEnum):
    MARITIME = "maritime"
    AERIEN = "aerien"
    ROUTIER = "routier"

    @property
    def libelle(self) -> str:
        return {"maritime": "Maritime", "aerien": "Aérien", "routier": "Routier"}[self]

    @property
    def titre_transport(self) -> str:
        return {"maritime": "Connaissement", "aerien": "LTA", "routier": "CMR"}[self]


class StatutDossier(StrEnum):
    OUVERT = "ouvert"
    EN_COURS = "en_cours"
    CLOTURE = "cloture"
    ANNULE = "annule"

    @property
    def libelle(self) -> str:
        return {
            "ouvert": "Ouvert",
            "en_cours": "En cours",
            "cloture": "Clôturé",
            "annule": "Annulé",
        }[self]

    @property
    def modifiable(self) -> bool:
        return self in (StatutDossier.OUVERT, StatutDossier.EN_COURS)

    @property
    def suivants(self) -> tuple["StatutDossier", ...]:
        s = StatutDossier
        return {
            s.OUVERT: (s.EN_COURS, s.CLOTURE, s.ANNULE),
            s.EN_COURS: (s.CLOTURE, s.ANNULE),
            s.CLOTURE: (s.EN_COURS,),
            s.ANNULE: (s.EN_COURS,),
        }[self]


class Incoterm(StrEnum):
    EXW = "EXW"
    FCA = "FCA"
    FAS = "FAS"
    FOB = "FOB"
    CPT = "CPT"
    CFR = "CFR"
    CIP = "CIP"
    CIF = "CIF"
    DAP = "DAP"
    DPU = "DPU"
    DDP = "DDP"


class TypeConteneur(StrEnum):
    DRY20 = "20DRY"
    DRY40 = "40DRY"
    HC40 = "40HC"
    REEFER20 = "20RF"
    REEFER40 = "40RF"
    TOIT_OUVERT = "OT"
    PLATEAU = "FR"
    CITERNE = "TK"

    @property
    def libelle(self) -> str:
        return {
            "20DRY": "20 pieds",
            "40DRY": "40 pieds",
            "40HC": "40 pieds grand volume",
            "20RF": "20 pieds frigorifique",
            "40RF": "40 pieds frigorifique",
            "OT": "Toit ouvert",
            "FR": "Plateau",
            "TK": "Citerne",
        }[self]


def normaliser_ngp(valeur: str) -> str:
    code = re.sub(r"[\s.]", "", valeur)
    if not re.fullmatch(r"[0-9]{8,11}", code):
        raise ValueError("Le code NGP comporte de 8 à 11 chiffres.")
    return code


def normaliser_conteneur(valeur: str) -> str:
    """Contrôle le numéro selon la norme ISO 6346, chiffre de contrôle compris."""
    numero = re.sub(r"[\s/-]", "", valeur).upper()
    if not re.fullmatch(r"[A-Z]{3}[UJZ][0-9]{7}", numero):
        raise ValueError("Numéro attendu : quatre lettres et sept chiffres, comme MSCU6639870.")
    total = 0
    for rang, caractere in enumerate(numero[:10]):
        valeur_iso = int(caractere, 36)
        if valeur_iso > 9:
            # La norme saute les multiples de 11.
            valeur_iso += (valeur_iso - 10 + 9) // 10
        total += valeur_iso * 2**rang
    if total % 11 % 10 != int(numero[10]):
        raise ValueError("Le dernier chiffre ne correspond pas : vérifiez le numéro du conteneur.")
    return numero


CodeNgp = Annotated[str, StringConstraints(max_length=20), AfterValidator(normaliser_ngp)]
NumeroConteneur = Annotated[
    str, StringConstraints(max_length=20), AfterValidator(normaliser_conteneur)
]
Colis = Annotated[int, Field(ge=0, le=1_000_000)]
Jours = Annotated[int, Field(ge=0, le=365)]


class DossierSaisie(Saisie):
    agence_id: UUID
    sens: Sens
    mode: Mode
    client_id: UUID
    # Fournisseur à l'import, acheteur étranger à l'export.
    correspondant_id: UUID | None = None
    incoterm: Incoterm | None = None
    devise: Devise = "EUR"
    reference_client: Court | None = None
    observations: Long | None = None


class DossierCreation(DossierSaisie):
    # Fourni par un poste qui a créé le dossier hors connexion.
    id: UUID | None = None


class ChangementStatut(Saisie):
    statut: StatutDossier
    motif: Long | None = None


class Note(Saisie):
    texte: Long


class MarchandiseSaisie(Saisie):
    designation: Nom
    code_ngp: CodeNgp | None = None
    origine: CodePays | None = None
    quantite: Quantite
    unite: Court = "KG"
    colis: Colis | None = None
    poids_brut: Poids | None = None
    poids_net: Poids | None = None
    valeur: Montant
    controle_technique: bool = False
    autorisation_importation: bool = False
    dangereuse: bool = False
    conteneurs: list[UUID] = Field(default_factory=list)

    @model_validator(mode="after")
    def _verifier(self) -> Self:
        if self.poids_net and self.poids_brut and self.poids_net > self.poids_brut:
            raise ValueError("Le poids net dépasse le poids brut.")
        return self


class ExpeditionSaisie(Saisie):
    mode: Mode
    transporteur_id: UUID | None = None
    titre: Annotated[str, Majuscules, StringConstraints(min_length=1, max_length=60)] | None = None
    moyen: Nom | None = None
    voyage: Court | None = None
    lieu_depart: Nom | None = None
    lieu_arrivee: Nom | None = None
    depart_prevu: date | None = None
    depart_reel: date | None = None
    arrivee_prevue: date | None = None
    arrivee_reelle: date | None = None

    @model_validator(mode="after")
    def _verifier(self) -> Self:
        paires = (
            (self.depart_prevu, self.arrivee_prevue),
            (self.depart_reel, self.arrivee_reelle),
        )
        if any(depart and arrivee and arrivee < depart for depart, arrivee in paires):
            raise ValueError("L'arrivée précède le départ.")
        return self


class ConteneurSaisie(Saisie):
    numero: NumeroConteneur
    type: TypeConteneur
    expedition_id: UUID | None = None
    plomb: Court | None = None
    franchise_jours: Jours | None = None
    dechargement: date | None = None
    sortie: date | None = None
    restitution: date | None = None

    @model_validator(mode="after")
    def _verifier(self) -> Self:
        dates = [d for d in (self.dechargement, self.sortie, self.restitution) if d]
        if dates != sorted(dates):
            raise ValueError("Ordre attendu : déchargement, sortie, puis restitution.")
        return self


class MarchandiseLecture(LectureEntite):
    designation: str
    code_ngp: str | None
    origine: str | None
    quantite: Decimal
    unite: str
    colis: int | None
    poids_brut: Decimal | None
    poids_net: Decimal | None
    valeur: Decimal
    controle_technique: bool
    autorisation_importation: bool
    dangereuse: bool
    conteneurs: list[UUID]


class ExpeditionLecture(LectureEntite):
    mode: Mode
    transporteur: TiersResume | None
    titre: str | None
    moyen: str | None
    voyage: str | None
    lieu_depart: str | None
    lieu_arrivee: str | None
    depart_prevu: date | None
    depart_reel: date | None
    arrivee_prevue: date | None
    arrivee_reelle: date | None


class ConteneurLecture(LectureEntite):
    numero: str
    type: TypeConteneur
    expedition_id: UUID | None
    plomb: str | None
    franchise_jours: int | None
    dechargement: date | None
    sortie: date | None
    restitution: date | None


class EvenementLecture(Lecture):
    date: datetime
    auteur: str
    texte: str


class DossierResume(LectureEntite):
    numero: str
    agence_id: UUID
    agence_code: str
    sens: Sens
    mode: Mode
    statut: StatutDossier
    client: TiersResume
    reference_client: str | None
    cree_le: datetime


class DossierLecture(DossierResume):
    correspondant: TiersResume | None
    incoterm: Incoterm | None
    devise: str
    observations: str | None
    marchandises: list[MarchandiseLecture]
    expeditions: list[ExpeditionLecture]
    conteneurs: list[ConteneurLecture]
    evenements: list[EvenementLecture]
