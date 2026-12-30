"""Frais des dossiers, factures, avoirs et paiements. Les montants sont en dinars."""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from transivar_shared.commun import (
    Court,
    Email,
    Lecture,
    LectureEntite,
    Long,
    Montant,
    Nom,
    Saisie,
)
from transivar_shared.tiers import Compte, Matricule, TiersResume

DEVISE = "TND"
MILLIME = Decimal("0.001")
# Taux en vigueur en Tunisie ; zéro pour une opération exonérée ou en suspension.
TAUX_TVA = (Decimal(19), Decimal(13), Decimal(7), Decimal(0))

Positif = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]


def arrondir(montant: Decimal) -> Decimal:
    return montant.quantize(MILLIME, ROUND_HALF_UP)


class Categorie(StrEnum):
    DEBOURS = "debours"
    HONORAIRES = "honoraires"

    @property
    def libelle(self) -> str:
        return {"debours": "Débours", "honoraires": "Honoraires"}[self]


class GenrePiece(StrEnum):
    FACTURE = "facture"
    AVOIR = "avoir"

    @property
    def libelle(self) -> str:
        return self.value.capitalize()


class EtatFacture(StrEnum):
    EN_RETARD = "en_retard"
    A_ENCAISSER = "a_encaisser"
    A_REMBOURSER = "a_rembourser"
    SOLDEE = "soldee"
    AVOIR = "avoir"

    @property
    def libelle(self) -> str:
        return {
            "en_retard": "En retard",
            "a_encaisser": "À encaisser",
            "a_rembourser": "À rembourser",
            "soldee": "Soldée",
            "avoir": "Avoir",
        }[self]


class ModePaiement(StrEnum):
    VIREMENT = "virement"
    CHEQUE = "cheque"
    ESPECES = "especes"
    TRAITE = "traite"
    CARTE = "carte"
    RETENUE = "retenue"

    @property
    def libelle(self) -> str:
        return {
            "virement": "Virement",
            "cheque": "Chèque",
            "especes": "Espèces",
            "traite": "Traite",
            "carte": "Carte",
            "retenue": "Retenue à la source",
        }[self]


class FraisSaisie(Saisie):
    categorie: Categorie
    libelle: Nom
    date_frais: date
    quantite: Positif = Decimal(1)
    prix_unitaire: Positif
    taux_tva: Decimal = Decimal(0)
    fournisseur_id: UUID | None = None
    # Quittance, facture du fournisseur ou autre justificatif.
    reference: Court | None = None

    @model_validator(mode="after")
    def _verifier(self) -> Self:
        if self.taux_tva not in TAUX_TVA:
            raise ValueError("Choisissez un taux de TVA de la liste.")
        if self.categorie is Categorie.DEBOURS and self.taux_tva:
            raise ValueError("Un débours est refacturé à l'identique, sans TVA.")
        if arrondir(self.quantite * self.prix_unitaire) == 0:
            raise ValueError("Le montant doit être supérieur à zéro.")
        return self


class FraisLecture(LectureEntite):
    categorie: Categorie
    libelle: str
    date_frais: date
    quantite: Decimal
    prix_unitaire: Decimal
    taux_tva: Decimal
    montant_ht: Decimal
    fournisseur: TiersResume | None
    reference: str | None
    # Facture qui le contient ; vide s'il reste à facturer.
    facture_numero: str | None = None


class Taxe(Lecture):
    taux: Decimal
    base: Decimal
    montant: Decimal


class Totaux(Lecture):
    debours: Decimal
    honoraires: Decimal
    taxes: list[Taxe]
    tva: Decimal
    timbre: Decimal
    total: Decimal


def calculer_totaux(
    lignes: Iterable[tuple[Categorie, Decimal, Decimal]],
    timbre: Decimal,
    deja: Iterable[tuple[Categorie, Decimal, Decimal]] = (),
) -> Totaux:
    """Totaux de lignes (catégorie, taux, montant hors taxes).

    La TVA s'arrondit une fois par taux. ``deja`` contient ce qu'ont repris les avoirs
    précédents : plusieurs avoirs partiels rendent ainsi exactement la TVA facturée.
    """
    sommes = {c: Decimal("0.000") for c in Categorie}
    bases: dict[Decimal, Decimal] = defaultdict(Decimal)
    avant: dict[Decimal, Decimal] = defaultdict(Decimal)
    for categorie, taux, montant in lignes:
        sommes[categorie] += montant
        if categorie is Categorie.HONORAIRES:
            bases[Decimal(taux)] += montant
    for categorie, taux, montant in deja:
        if categorie is Categorie.HONORAIRES:
            avant[Decimal(taux)] += montant
    taxes = [
        Taxe(
            taux=taux,
            base=base,
            montant=arrondir((avant[taux] + base) * taux / 100)
            - arrondir(avant[taux] * taux / 100),
        )
        for taux, base in sorted(bases.items(), reverse=True)
    ]
    tva = sum((t.montant for t in taxes), Decimal("0.000"))
    return Totaux(
        debours=sommes[Categorie.DEBOURS],
        honoraires=sommes[Categorie.HONORAIRES],
        taxes=taxes,
        tva=tva,
        timbre=timbre,
        total=sum(sommes.values(), Decimal("0.000")) + tva + timbre,
    )


class FactureSaisie(Saisie):
    # Créé par le poste : un second envoi rend la même facture au lieu d'en émettre une autre.
    id: UUID = Field(default_factory=uuid4)
    frais: Annotated[list[UUID], Field(min_length=1, max_length=200)]
    # Vide : délai de paiement des réglages.
    echeance: date | None = None
    # Exonération, suspension de TVA, référence de commande…
    mention: Long | None = None


class LigneAvoir(Saisie):
    ligne_id: UUID
    montant_ht: Positif


class AvoirSaisie(Saisie):
    id: UUID = Field(default_factory=uuid4)
    motif: Long
    lignes: Annotated[list[LigneAvoir], Field(max_length=200)]
    timbre: bool = False

    @model_validator(mode="after")
    def _verifier(self) -> Self:
        if not self.lignes and not self.timbre:
            raise ValueError("Indiquez au moins un montant à reprendre.")
        if len({ligne.ligne_id for ligne in self.lignes}) != len(self.lignes):
            raise ValueError("Une ligne ne peut figurer qu'une fois.")
        return self


class PaiementSaisie(Saisie):
    id: UUID = Field(default_factory=uuid4)
    montant: Positif
    date_paiement: date
    mode: ModePaiement
    # Numéro de chèque, de virement ou de certificat de retenue.
    reference: Court | None = None
    # Vrai pour une somme rendue au client.
    remboursement: bool = False

    @model_validator(mode="after")
    def _verifier(self) -> Self:
        if self.date_paiement > date.today():
            raise ValueError("La date du paiement ne peut pas être dans le futur.")
        return self


class AnnulationPaiement(Saisie):
    motif: Long


class PaiementLecture(LectureEntite):
    montant: Decimal
    date_paiement: date
    mode: ModePaiement
    reference: str | None
    remboursement: bool
    auteur: str
    annule_le: datetime | None
    annule_par: str | None
    motif_annulation: str | None


class FactureResume(Lecture):
    id: UUID
    numero: str
    genre: GenrePiece
    dossier_id: UUID
    dossier_numero: str
    client: str
    date_emission: date
    echeance: date | None
    total: Decimal
    # Reste dû par le client ; négatif s'il faut lui rendre de l'argent.
    solde: Decimal
    # Facture corrigée par un avoir.
    origine_numero: str | None = None

    @property
    def etat(self) -> EtatFacture:
        if self.genre is GenrePiece.AVOIR:
            return EtatFacture.AVOIR
        if self.solde == 0:
            return EtatFacture.SOLDEE
        if self.solde < 0:
            return EtatFacture.A_REMBOURSER
        retard = self.echeance is not None and self.echeance < date.today()
        return EtatFacture.EN_RETARD if retard else EtatFacture.A_ENCAISSER


class LigneFacture(Lecture):
    id: UUID
    categorie: Categorie
    libelle: str
    reference: str | None
    quantite: Decimal
    prix_unitaire: Decimal
    taux_tva: Decimal
    montant_ht: Decimal
    # Part qu'un avoir peut encore reprendre.
    reste_ht: Decimal


class Partie(Lecture):
    """Émetteur ou client, tel qu'il était le jour de l'émission."""

    raison_sociale: str
    matricule_fiscal: str | None = None
    adresse: str | None = None
    code_postal: str | None = None
    ville: str | None = None
    telephone: str | None = None
    email: str | None = None
    banque: str | None = None
    rib: str | None = None


class FactureLecture(FactureResume):
    emetteur: Partie
    destinataire: Partie
    totaux: Totaux
    lignes: list[LigneFacture]
    paiements: list[PaiementLecture]
    avoirs: list[FactureResume]
    timbre_repris: bool
    mention: str | None
    motif: str | None
    auteur: str


class FacturationDossier(Lecture):
    frais: list[FraisLecture]
    factures: list[FactureResume]
    timbre: Decimal
    taux_defaut: Decimal
    delai_paiement: int
    # Ce qui empêche d'émettre une facture, par exemple une adresse manquante.
    obstacles: list[str]


class CompteFactures(Lecture):
    en_retard: int
    montant_en_retard: Decimal
    a_encaisser: Decimal
    a_rembourser: Decimal


class ReglageFacturationSaisie(Saisie):
    """Mentions de la société, le timbre et les conditions portées sur les factures."""

    raison_sociale: Nom
    matricule_fiscal: Matricule
    adresse: Nom
    code_postal: Court | None = None
    ville: Nom
    telephone: Court | None = None
    email: Email | None = None
    banque: Nom | None = None
    rib: Compte | None = None
    timbre: Montant = Decimal("1.000")
    taux_defaut: Decimal = Decimal(19)
    delai_paiement: Annotated[int, Field(ge=0, le=365)] = 30
    pied: Long | None = None

    @model_validator(mode="after")
    def _verifier(self) -> Self:
        if self.taux_defaut not in TAUX_TVA:
            raise ValueError("Choisissez un taux de TVA de la liste.")
        return self


class ReglageFacturationLecture(LectureEntite):
    raison_sociale: str
    matricule_fiscal: str
    adresse: str
    code_postal: str | None
    ville: str
    telephone: str | None
    email: str | None
    banque: str | None
    rib: str | None
    timbre: Decimal
    taux_defaut: Decimal
    delai_paiement: int
    pied: str | None
