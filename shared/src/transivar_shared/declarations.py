"""Déclarations en douane, tarif, calcul des droits et étapes du dédouanement."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import Field

from transivar_shared.commun import (
    CodePays,
    Court,
    Lecture,
    LectureEntite,
    Long,
    Montant,
    Nom,
    Saisie,
    Taux,
)
from transivar_shared.dossiers import CodeNgp
from transivar_shared.regles import CodeRegle

TauxChange = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=6)]


class TypeDeclaration(StrEnum):
    DDM = "ddm"
    DAE = "dae"

    @property
    def libelle(self) -> str:
        return {"ddm": "Déclaration en détail (DDM)", "dae": "Demande d'enlèvement (DAE)"}[self]


class Couloir(StrEnum):
    VERT = "vert"
    ORANGE = "orange"
    ROUGE = "rouge"

    @property
    def libelle(self) -> str:
        return self.value.capitalize()


class StatutDeclaration(StrEnum):
    BROUILLON = "brouillon"
    DEPOSEE = "deposee"
    CONTROLE = "controle"
    LIQUIDEE = "liquidee"
    PAYEE = "payee"
    BAE = "bae"
    ENLEVEE = "enlevee"
    LITIGE = "litige"
    ANNULEE = "annulee"

    @property
    def libelle(self) -> str:
        return {
            "brouillon": "Brouillon",
            "deposee": "Déposée",
            "controle": "En contrôle",
            "liquidee": "Liquidée",
            "payee": "Payée",
            "bae": "Bon à enlever obtenu",
            "enlevee": "Marchandise enlevée",
            "litige": "En litige",
            "annulee": "Annulée",
        }[self]

    @property
    def suivants(self) -> tuple["StatutDeclaration", ...]:
        s = StatutDeclaration
        return {
            s.BROUILLON: (s.DEPOSEE, s.ANNULEE),
            s.DEPOSEE: (s.CONTROLE, s.LIQUIDEE, s.LITIGE, s.ANNULEE),
            s.CONTROLE: (s.LIQUIDEE, s.LITIGE),
            s.LIQUIDEE: (s.PAYEE, s.BAE, s.LITIGE),
            s.PAYEE: (s.BAE, s.LITIGE),
            s.BAE: (s.ENLEVEE,),
            s.ENLEVEE: (),
            s.LITIGE: (s.CONTROLE, s.LIQUIDEE, s.ANNULEE),
            s.ANNULEE: (),
        }[self]


class DeclarationSaisie(Saisie):
    type: TypeDeclaration = TypeDeclaration.DDM
    regime: CodeRegle
    bureau: Nom | None = None
    # Choisit la version des règles et le taux de change à appliquer.
    date_reference: date
    taux_change: TauxChange
    # En monnaie locale.
    fret: Montant = Decimal(0)
    assurance: Montant = Decimal(0)
    autres_frais: Montant = Decimal(0)
    observations: Long | None = None


class LigneSaisie(Saisie):
    taux_dd: Taux
    taux_dc: Taux = Decimal(0)
    taux_tva: Taux
    fodec: bool = False
    avance: bool = False


class ChangementDeclaration(Saisie):
    statut: StatutDeclaration
    date_effet: date
    numero: Court | None = None
    couloir: Couloir | None = None
    motif: Long | None = None


class ValidationCalcul(Saisie):
    calcul: int
    # Nécessaire quand une règle « à vérifier » a servi au calcul.
    regles_acceptees: bool = False


class MontantTaxe(Lecture):
    code: str
    libelle: str
    montant: Decimal
    a_verifier: bool


class CalculLigne(Lecture):
    ligne_id: UUID
    designation: str
    code_ngp: str
    valeur_douane: Decimal
    taxes: list[MontantTaxe]
    total: Decimal


class ResultatCalcul(Lecture):
    lignes: list[CalculLigne]
    # Total de chaque taxe, toutes lignes comprises.
    taxes: list[MontantTaxe]
    valeur_douane: Decimal
    total: Decimal
    avertissements: list[str]

    @property
    def regles_a_verifier(self) -> list[str]:
        return [t.libelle for t in self.taxes if t.a_verifier and t.montant]


class CalculLecture(Lecture):
    numero: int
    calcule_le: datetime
    auteur: str
    regles_numero: int
    resultat: ResultatCalcul
    valide_le: datetime | None
    valide_par: str | None
    # Les données ont changé depuis : le calcul ne peut plus être validé.
    perime: bool


class LigneLecture(LectureEntite):
    marchandise_id: UUID
    designation: str
    code_ngp: str | None
    origine: str | None
    quantite: Decimal
    unite: str
    poids_net: Decimal | None
    valeur: Decimal
    taux_dd: Decimal | None
    taux_dc: Decimal
    taux_tva: Decimal | None
    fodec: bool
    avance: bool


class HistoriqueLecture(Lecture):
    statut: StatutDeclaration
    date_effet: date
    auteur: str
    motif: str | None
    enregistre_le: datetime


class DeclarationLecture(LectureEntite):
    type: TypeDeclaration
    regime: str
    bureau: str | None
    numero: str | None
    couloir: Couloir | None
    statut: StatutDeclaration
    date_reference: date
    taux_change: Decimal
    fret: Decimal
    assurance: Decimal
    autres_frais: Decimal
    observations: str | None
    lignes: list[LigneLecture]
    calculs: list[CalculLecture]
    historique: list[HistoriqueLecture]
    # Le dossier a changé depuis la reprise de ses marchandises.
    a_reprendre: bool


class TarifSaisie(Saisie):
    code: CodeNgp
    libelle: Nom
    # Vide : taux de droit commun. Sinon, taux d'un accord avec ce pays.
    origine: CodePays | None = None
    taux_dd: Taux
    taux_dc: Taux = Decimal(0)
    taux_tva: Taux
    fodec: bool = False
    avance: bool = False


class TarifLecture(LectureEntite):
    code: str
    libelle: str
    origine: str | None
    taux_dd: Decimal
    taux_dc: Decimal
    taux_tva: Decimal
    fodec: bool
    avance: bool


class EtapeFaite(Saisie):
    fait_le: date


class EtapeLecture(Lecture):
    code: str
    libelle: str
    # Faux : l'étape se déduit des dates et des déclarations.
    manuelle: bool
    suivi: str
    faite: bool
    fait_le: date | None
    auteur: str | None
    a_verifier: bool
