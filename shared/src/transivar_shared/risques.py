"""Risque de retard d'un dossier : un score, et pour chaque point sa cause et l'action à faire."""

from enum import StrEnum
from typing import NamedTuple
from uuid import UUID

from transivar_shared.commun import Lecture

SCORE_MAX = 100
SEUIL_MOYEN = 25
SEUIL_ELEVE = 50
# Au-delà, l'arrivée ou le départ est trop loin pour presser le client.
JOURS_PIECES = 14
JOURS_DECLARATION = 7
PIECES_COMPTEES = 3
# Une étape est lente à partir du double de sa durée habituelle, et de deux jours de plus.
LENTEUR_FACTEUR = 2
LENTEUR_JOURS = 2
# Sans assez de passages connus, aucune durée n'est dite habituelle.
PASSAGES_MINIMUM = 5


class Niveau(StrEnum):
    AUCUN = "aucun"
    FAIBLE = "faible"
    MOYEN = "moyen"
    ELEVE = "eleve"

    @property
    def libelle(self) -> str:
        return {
            "aucun": "Aucun risque relevé",
            "faible": "Risque faible",
            "moyen": "Risque moyen",
            "eleve": "Risque élevé",
        }[self]

    @property
    def bornes(self) -> tuple[int, int]:
        """Plus petit et plus grand score de ce niveau."""
        return {
            "aucun": (0, 0),
            "faible": (1, SEUIL_MOYEN - 1),
            "moyen": (SEUIL_MOYEN, SEUIL_ELEVE - 1),
            "eleve": (SEUIL_ELEVE, SCORE_MAX),
        }[self]

    @classmethod
    def du_score(cls, score: int) -> "Niveau":
        return next(n for n in reversed(cls) if score >= n.bornes[0])


class CodeFacteur(StrEnum):
    PIECES = "pieces"
    DECLARATION = "declaration"
    LITIGE = "litige"
    COULOIR = "couloir"
    CONTROLE = "controle"
    FRANCHISE = "franchise"
    DELAI = "delai"
    LENTEUR = "lenteur"

    @property
    def regle(self) -> "RegleRisque":
        return BAREME[self]


class RegleRisque(NamedTuple):
    libelle: str
    # Points au premier niveau d'alerte, puis au second.
    simple: int
    fort: int
    explication: str
    # Onglet du dossier où agir.
    onglet: str


BAREME = {
    CodeFacteur.PIECES: RegleRisque(
        "Pièces manquantes",
        5,
        10,
        "5 points par pièce obligatoire absente avant le dépôt, "
        f"{PIECES_COMPTEES} pièces au plus ; 10 par pièce si l'arrivée "
        f"ou le départ est à {JOURS_PIECES} jours ou moins.",
        "Documents",
    ),
    CodeFacteur.DECLARATION: RegleRisque(
        "Déclaration non déposée",
        15,
        30,
        f"15 points si l'arrivée ou le départ est à {JOURS_DECLARATION} jours ou moins ; "
        "30 si cette date est passée.",
        "Déclarations",
    ),
    CodeFacteur.LITIGE: RegleRisque(
        "Déclaration en litige", 40, 40, "40 points tant que le litige dure.", "Déclarations"
    ),
    CodeFacteur.COULOIR: RegleRisque(
        "Couloir de contrôle",
        10,
        25,
        "10 points en couloir orange, 25 en couloir rouge, jusqu'au bon à enlever.",
        "Déclarations",
    ),
    CodeFacteur.CONTROLE: RegleRisque(
        "Contrôle technique en attente",
        20,
        20,
        "20 points tant que l'étape de contrôle technique n'est pas faite.",
        "Étapes",
    ),
    CodeFacteur.FRANCHISE: RegleRisque(
        "Franchise de conteneur",
        20,
        35,
        "20 points si la franchise se termine bientôt, 35 si elle est dépassée.",
        "Transport",
    ),
    CodeFacteur.DELAI: RegleRisque(
        "Délai réglementaire",
        10,
        20,
        "10 points si un délai ou la validité d'un document se termine bientôt, "
        "20 s'il est dépassé.",
        "Échéances",
    ),
    CodeFacteur.LENTEUR: RegleRisque(
        "Étape plus longue que d'habitude",
        15,
        15,
        "15 points si la déclaration reste dans le même état au moins deux fois plus longtemps "
        f"que d'habitude, et {LENTEUR_JOURS} jours de plus. La durée habituelle est la médiane "
        f"des douze derniers mois, à partir de {PASSAGES_MINIMUM} passages connus.",
        "Déclarations",
    ),
}


class FacteurLecture(Lecture):
    code: CodeFacteur
    poids: int
    cause: str
    action: str

    @property
    def libelle(self) -> str:
        return self.code.regle.libelle

    @property
    def onglet(self) -> str:
        return self.code.regle.onglet


class RisqueLecture(Lecture):
    """Le score est la somme des poids, limitée à 100."""

    score: int
    facteurs: list[FacteurLecture]

    @property
    def niveau(self) -> Niveau:
        return Niveau.du_score(self.score)


class RisqueDossier(RisqueLecture):
    dossier_id: UUID
    dossier_numero: str
    client: str


class CompteRisques(Lecture):
    eleves: int
    moyens: int
    faibles: int
