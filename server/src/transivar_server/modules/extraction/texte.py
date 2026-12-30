"""Retrouve dates, nombres et codes dans un texte, quelle que soit leur écriture."""

import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from functools import lru_cache

from transivar_shared.commun import normaliser

MOIS = {
    "jan": 1, "janv": 1, "january": 1, "janvier": 1,
    "feb": 2, "fev": 2, "fevr": 2, "february": 2, "fevrier": 2,
    "mar": 3, "mars": 3, "march": 3,
    "apr": 4, "avr": 4, "april": 4, "avril": 4,
    "may": 5, "mai": 5,
    "jun": 6, "june": 6, "juin": 6,
    "jul": 7, "juil": 7, "july": 7, "juillet": 7,
    "aug": 8, "aout": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "septembre": 9,
    "oct": 10, "october": 10, "octobre": 10,
    "nov": 11, "november": 11, "novembre": 11,
    "dec": 12, "december": 12, "decembre": 12,
}  # fmt: skip
DATE = (
    r"(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4}"
    r"|\d{1,2}(?:st|nd|rd|th|er)?[\s-]+[^\W\d_]{3,9}\.?[\s,-]+\d{4}"
    r"|[^\W\d_]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})"
)
ESPACES = " \u00a0\u202f"
NOMBRE = rf"(?<![\d.,])(?:\d{{1,3}}(?:[{ESPACES}.,']\d{{3}})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)(?!\d)"


def lire_date(texte: str) -> date | None:
    """Date écrite en chiffres (jour avant mois) ou en lettres, en français ou en anglais."""
    morceaux = re.findall(r"\d+|[^\W\d_]{3,}", normaliser(texte))
    nombres = [int(m) for m in morceaux if m.isdigit()]
    mois = next((MOIS[m] for m in morceaux if m in MOIS), None)
    try:
        if mois and len(nombres) == 2:
            return date(nombres[1], mois, nombres[0])
        if len(nombres) == 3 and not mois:
            a, b, c = nombres
            return date(a, b, c) if a > 31 else date(c, b, a)
    except ValueError:
        pass
    return None


def lire_nombres(texte: str) -> set[Decimal]:
    """Valeurs possibles : « 1,234 » vaut 1234 en anglais et 1,234 en français."""
    propre = re.sub(r"[\s']", "", texte)
    if not re.fullmatch(r"\d+(?:[.,]\d+)*", propre):
        return set()
    separateurs = re.findall(r"[.,]", propre)
    entier = Decimal(re.sub(r"[.,]", "", propre))
    if not separateurs:
        return {entier}
    fin = re.split(r"[.,]", propre)[-1]
    decimale = entier.scaleb(-len(fin))
    milliers = len(fin) == 3
    if len(set(separateurs)) == 2 or len(separateurs) == 1:
        # Le dernier signe sépare les décimales, sauf s'il peut séparer des milliers.
        return {decimale, entier} if milliers and len(separateurs) == 1 else {decimale}
    return {entier}


def extrait(texte: str, debut: int, fin: int) -> str:
    """Ligne qui contient la valeur, raccourcie autour d'elle."""
    gauche = max(texte.rfind("\n", 0, debut) + 1, debut - 60)
    limite = texte.find("\n", fin)
    droite = min(len(texte) if limite < 0 else limite, fin + 60)
    return " ".join(texte[gauche:droite].split())


@lru_cache(maxsize=64)
def _serrer(texte: str) -> tuple[str, tuple[int, ...]]:
    """Lettres et chiffres seuls, avec leur position d'origine."""
    lettres, positions = [], []
    for i, caractere in enumerate(texte):
        for c in normaliser(caractere):
            if c.isalnum():
                lettres.append(c)
                positions.append(i)
    return "".join(lettres), tuple(positions)


def _trouver_code(texte: str, valeur: str) -> Iterator[tuple[int, int]]:
    cherche = _serrer(valeur)[0]
    if not cherche:
        return
    serre, positions = _serrer(texte)
    depart = serre.find(cherche)
    while depart >= 0:
        debut, fin = positions[depart], positions[depart + len(cherche) - 1] + 1
        entier = not (texte[debut - 1 : debut].isalnum() or texte[fin : fin + 1].isalnum())
        # Un code court doit être un mot entier : « CIF » n'est pas dans « spécifique ».
        if entier or len(cherche) >= 8:
            yield debut, fin
        depart = serre.find(cherche, depart + 1)


def retrouver(texte: str, valeur: str, nombre: bool = False) -> str | None:
    """Extrait du texte où figure la valeur, ou rien si elle n'y est pas."""
    trouves: Iterator[tuple[int, int]]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", valeur):
        attendue = date.fromisoformat(valeur)
        trouves = (
            (m.start(), m.end())
            for m in re.finditer(DATE, texte)
            if lire_date(m.group()) == attendue
        )
    elif nombre and re.fullmatch(r"\d+(?:\.\d+)?", valeur):
        trouves = (
            (m.start(), m.end())
            for m in re.finditer(NOMBRE, texte)
            if Decimal(valeur) in lire_nombres(m.group())
        )
    else:
        trouves = _trouver_code(texte, valeur)
    position = next(trouves, None)
    return extrait(texte, *position) if position else None
