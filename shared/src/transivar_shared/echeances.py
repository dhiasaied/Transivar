"""Échéances des dossiers, tarifs de conteneurs et tableau de bord."""

from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import Field, model_validator

from transivar_shared.commun import Devise, Lecture, LectureEntite, Long, Montant, Nom, Saisie
from transivar_shared.dossiers import StatutDossier, TypeConteneur
from transivar_shared.risques import CompteRisques, RisqueDossier
from transivar_shared.tiers import TiersResume

Jours = Annotated[int, Field(ge=0, le=365)]


class Origine(StrEnum):
    MANUELLE = "manuelle"
    REGLE = "regle"
    CONTENEUR = "conteneur"
    DOCUMENT = "document"

    @property
    def libelle(self) -> str:
        return {
            "manuelle": "Saisie",
            "regle": "Règle douanière",
            "conteneur": "Conteneur",
            "document": "Document",
        }[self]


class Gravite(StrEnum):
    DEPASSEE = "depassee"
    PROCHE = "proche"
    A_VENIR = "a_venir"
    FAITE = "faite"

    @property
    def libelle(self) -> str:
        return {
            "depassee": "Dépassée",
            "proche": "Proche",
            "a_venir": "À venir",
            "faite": "Faite",
        }[self]


class EcheanceSaisie(Saisie):
    libelle: Nom
    date_limite: date
    # Nombre de jours avant la date où l'échéance devient une alerte.
    rappel: Jours = 3
    responsable_id: UUID | None = None
    remarque: Long | None = None
    faite_le: date | None = None


class SuiviEcheance(Saisie):
    """Seules informations modifiables d'une échéance calculée."""

    responsable_id: UUID | None = None
    remarque: Long | None = None


class Personne(Lecture):
    id: UUID
    nom: str


class EcheanceLecture(LectureEntite):
    dossier_id: UUID
    dossier_numero: str
    client: str
    origine: Origine
    libelle: str
    date_limite: date
    rappel: int
    faite_le: date | None
    source: str | None
    a_verifier: bool
    responsable: Personne | None
    remarque: str | None
    # Frais de conteneur estimés à ce jour.
    montant: Decimal | None = None
    devise: str | None = None

    @property
    def gravite(self) -> Gravite:
        if self.faite_le:
            return Gravite.FAITE
        aujourdhui = date.today()
        if self.date_limite < aujourdhui:
            return Gravite.DEPASSEE
        proche = self.date_limite - timedelta(days=self.rappel) <= aujourdhui
        return Gravite.PROCHE if proche else Gravite.A_VENIR


class CompteAlertes(Lecture):
    depassees: int
    proches: int
    sans_responsable: int


class NatureFrais(StrEnum):
    SURESTARIES = "surestaries"
    DETENTION = "detention"
    COMBINE = "combine"

    @property
    def libelle(self) -> str:
        return {
            "surestaries": "Surestaries (déchargement à sortie)",
            "detention": "Détention (sortie à restitution)",
            "combine": "Forfait unique (déchargement à restitution)",
        }[self]

    @property
    def court(self) -> str:
        return {"surestaries": "Surestaries", "detention": "Détention", "combine": "Forfait"}[self]


class Tranche(Saisie):
    # Vide : jusqu'à la restitution. Seulement pour la dernière tranche.
    jours: Annotated[int, Field(ge=1, le=365)] | None = None
    montant: Montant


class TarifConteneurSaisie(Saisie):
    transporteur_id: UUID
    nature: NatureFrais
    # Vide : tous les types de conteneurs.
    type_conteneur: TypeConteneur | None = None
    debut: date
    franchise: Jours
    # Vrai si le jour du déchargement ou de la sortie est déjà un jour de franchise.
    premier_jour_compte: bool = True
    devise: Devise
    tranches: Annotated[list[Tranche], Field(min_length=1, max_length=3)]

    @model_validator(mode="after")
    def _verifier_tranches(self) -> Self:
        *debut, fin = self.tranches
        if any(t.jours is None for t in debut) or fin.jours is not None:
            raise ValueError("Seule la dernière tranche n'a pas de durée.")
        return self


class TarifConteneurLecture(LectureEntite):
    transporteur: TiersResume
    nature: NatureFrais
    type_conteneur: TypeConteneur | None
    debut: date
    franchise: int
    premier_jour_compte: bool
    devise: str
    tranches: list[Tranche]


class Mois(Lecture):
    debut: date
    imports: int
    exports: int


class Arrivee(Lecture):
    dossier_id: UUID
    dossier_numero: str
    client: str
    lieu: str | None
    date_prevue: date
    pieces_manquantes: int


class Somme(Lecture):
    devise: str
    montant: Decimal


class TableauBord(Lecture):
    alertes: CompteAlertes
    statuts: dict[StatutDossier, int]
    ouverts_ce_mois: int
    clotures_ce_mois: int
    declarations_en_cours: int
    litiges: int
    droits_du_mois: Decimal
    # Du dépôt au bon à enlever, sur 90 jours. Vide sans donnée.
    delai_moyen: Decimal | None
    frais_conteneurs: list[Somme]
    mois: list[Mois]
    urgences: list[EcheanceLecture]
    arrivees: list[Arrivee]
    risques: CompteRisques
    a_risque: list[RisqueDossier]


class NomRapport(StrEnum):
    DOSSIERS = "dossiers"
    ECHEANCES = "echeances"
    DROITS = "droits"
    CONTENEURS = "conteneurs"
    FACTURES = "factures"
    PAIEMENTS = "paiements"
    CREANCES = "creances"

    @property
    def libelle(self) -> str:
        return {
            "dossiers": "Dossiers",
            "echeances": "Échéances",
            "droits": "Droits et taxes",
            "conteneurs": "Conteneurs et surestaries",
            "factures": "Factures et avoirs",
            "paiements": "Paiements",
            "creances": "Créances clients",
        }[self]

    @property
    def periode(self) -> str:
        """Date sur laquelle porte la période choisie."""
        return {
            "dossiers": "date de création",
            "echeances": "date limite",
            "droits": "date de dépôt de la déclaration",
            "conteneurs": "date de déchargement",
            "factures": "date d'émission",
            "paiements": "date de paiement",
            "creances": "date d'échéance",
        }[self]


class Format(StrEnum):
    PDF = "pdf"
    EXCEL = "xlsx"
