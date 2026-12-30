"""Montants en toutes lettres, tels qu'ils figurent au bas d'une facture."""

from decimal import Decimal

_UNITES = [
    "zéro",
    "un",
    "deux",
    "trois",
    "quatre",
    "cinq",
    "six",
    "sept",
    "huit",
    "neuf",
    "dix",
    "onze",
    "douze",
    "treize",
    "quatorze",
    "quinze",
    "seize",
    "dix-sept",
    "dix-huit",
    "dix-neuf",
]
_DIZAINES = [
    "_",
    "_",
    "vingt",
    "trente",
    "quarante",
    "cinquante",
    "soixante",
    "soixante",
    "quatre-vingt",
    "quatre-vingt",
]
_GRANDS = ((10**9, "milliard"), (10**6, "million"))


def _moins_de_cent(n: int) -> str:
    if n < 20:
        return _UNITES[n]
    dizaine, unite = divmod(n, 10)
    nom = _DIZAINES[dizaine]
    if dizaine in (7, 9):
        unite += 10
    if unite == 0:
        return nom + ("s" if dizaine == 8 else "")
    if unite in (1, 11) and dizaine < 8:
        return f"{nom} et {_UNITES[unite]}"
    return f"{nom}-{_UNITES[unite]}"


def _moins_de_mille(n: int, invariable: bool = False) -> str:
    centaine, reste = divmod(n, 100)
    if not centaine:
        texte = _moins_de_cent(reste)
        # « quatre-vingt mille », mais « quatre-vingts dinars ».
        return texte.removesuffix("s") if invariable and reste == 80 else texte
    debut = "cent" if centaine == 1 else f"{_UNITES[centaine]} cent"
    if not reste:
        return debut + ("s" if centaine > 1 and not invariable else "")
    return f"{debut} {_moins_de_mille(reste, invariable)}"


def entier(n: int) -> str:
    if n == 0:
        return _UNITES[0]
    parties = []
    for valeur, nom in _GRANDS:
        combien, n = divmod(n, valeur)
        if combien:
            parties.append(f"{_moins_de_mille(combien)} {nom}{'s' if combien > 1 else ''}")
    milliers, n = divmod(n, 1000)
    if milliers:
        parties.append("mille" if milliers == 1 else f"{_moins_de_mille(milliers, True)} mille")
    if n:
        parties.append(_moins_de_mille(n))
    return " ".join(parties)


def dinars(montant: Decimal) -> str:
    """1234,500 : « mille deux cent trente-quatre dinars et cinq cents millimes »."""
    millimes = int(montant * 1000)
    unites, reste = divmod(millimes, 1000)
    # « un million de dinars », mais « un million deux cents dinars ».
    de = "de " if unites >= 10**6 and unites % 10**6 == 0 else ""
    texte = f"{entier(unites)} {de}dinar{'s' if unites > 1 else ''}"
    if reste:
        texte += f" et {entier(reste)} millime{'s' if reste > 1 else ''}"
    return texte
