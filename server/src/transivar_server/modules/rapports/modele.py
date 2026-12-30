"""Contenu d'un rapport, indépendant de son format."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum, auto

type Valeur = str | int | date | Decimal | None


class Genre(Enum):
    TEXTE = auto()
    DATE = auto()
    NOMBRE = auto()


@dataclass(frozen=True)
class Colonne:
    titre: str
    # Part de la largeur de la page.
    largeur: float = 1
    genre: Genre = Genre.TEXTE


@dataclass(frozen=True)
class Tableau:
    colonnes: Sequence[Colonne]
    lignes: Sequence[Sequence[Valeur]]
    titre: str = ""
    vide: str = "Aucune ligne."


@dataclass(frozen=True)
class Cadre:
    """Bloc d'identité, par exemple l'émetteur d'une facture."""

    titre: str
    nom: str
    lignes: Sequence[str]


@dataclass(frozen=True)
class Rapport:
    titre: str
    # Filtres ou informations d'identification, sous le titre.
    criteres: Sequence[tuple[str, str]]
    tableaux: Sequence[Tableau]
    totaux: Sequence[tuple[str, Valeur]] = ()
    notes: Sequence[str] = field(default_factory=tuple)
    # Placés côte à côte sous le titre, en PDF seulement.
    cadres: Sequence[Cadre] = ()


def en_texte(valeur: Valeur) -> str:
    """Date et nombre à la française."""
    if valeur is None:
        return ""
    if isinstance(valeur, date):
        return f"{valeur:%d/%m/%Y}"
    if isinstance(valeur, int | Decimal):
        # Espace insécable : un montant n'est jamais coupé en fin de ligne.
        return f"{valeur:,}".replace(",", "\u00a0").replace(".", ",")
    return valeur


def sans_zeros(valeur: Decimal | None) -> str | None:
    """Quantité ou taux : 12,5 et non 12,500."""
    return None if valeur is None else en_texte(Decimal(f"{valeur.normalize():f}"))


def montant(valeur: Decimal | None, decimales: int = 3) -> Decimal | None:
    return None if valeur is None else round(valeur, decimales)
