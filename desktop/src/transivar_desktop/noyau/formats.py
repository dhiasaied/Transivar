"""Présentation des dates et des nombres à la française."""

from datetime import date, datetime
from decimal import Decimal


def jour(valeur: date | None) -> str:
    return f"{valeur:%d/%m/%Y}" if valeur else ""


def moment(valeur: datetime | None) -> str:
    return f"{valeur.astimezone():%d/%m/%Y %H:%M}" if valeur else ""


def nombre(valeur: Decimal | None, decimales: int = 3) -> str:
    if valeur is None:
        return ""
    return f"{valeur:,.{decimales}f}".replace(",", "\u202f").replace(".", ",")


def quantite(valeur: Decimal | None) -> str:
    """Sans zéros inutiles : 12,5 et non 12,500."""
    texte = nombre(valeur)
    return texte.rstrip("0").rstrip(",") if "," in texte else texte


def lire_nombre(saisie: str) -> str:
    return "".join(saisie.split()).replace(",", ".")


def lire_jour(saisie: str) -> str:
    """Convertit jj/mm/aaaa ; une saisie incorrecte est laissée au contrôle suivant."""
    for modele in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(saisie.strip(), modele).date().isoformat()
        except ValueError:
            continue
    return saisie
