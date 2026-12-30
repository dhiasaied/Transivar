"""Forme commune à ce que lisent les règles locales et l'IA."""

from dataclasses import dataclass, field

from transivar_shared.extraction import CHAMPS, Cible

REGLES_LOCALES = "Règles locales"
ELEMENTS = 300


@dataclass(frozen=True)
class ValeurLue:
    cible: Cible
    champ: str
    valeur: str
    # Distingue les éléments d'une même sorte : premier conteneur, deuxième conteneur…
    rang: int = 0

    @property
    def cle(self) -> tuple[Cible, int, str]:
        return self.cible, self.rang, self.champ


@dataclass
class Extraction:
    valeurs: list[ValeurLue] = field(default_factory=list)
    moteur: str = REGLES_LOCALES
    jetons_entree: int = 0
    jetons_sortie: int = 0


def epurer(valeurs: list[ValeurLue]) -> list[ValeurLue]:
    """Ne garde que les champs permis, une seule fois chacun et sans valeur vide."""
    gardees: dict[tuple[Cible, int, str], ValeurLue] = {}
    for lue in valeurs:
        valeur = " ".join(lue.valeur.replace("\x00", "").split())[:500]
        permis = lue.champ in CHAMPS[lue.cible] and 0 <= lue.rang < ELEMENTS
        if valeur and permis and (lue.cible.multiple or lue.rang == 0):
            propre = ValeurLue(lue.cible, lue.champ, valeur, lue.rang)
            gardees.setdefault(propre.cle, propre)
    return list(gardees.values())
