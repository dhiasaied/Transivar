"""Règles douanières d'un pays : versionnées, datées et modifiables par un administrateur."""

from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from transivar_shared.commun import CodePays, Lecture, LectureEntite, Majuscules, Nom, Saisie
from transivar_shared.dossiers import Mode, Sens
from transivar_shared.formules import FormuleInvalide, Valeur, evaluer_condition, evaluer_nombre

CodeRegle = Annotated[str, Majuscules, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{1,29}$")]
Formule = Annotated[str, StringConstraints(min_length=1, max_length=300)]
Chapitre = Annotated[str, StringConstraints(pattern=r"^[0-9]{2,11}$")]

# Variables utilisables dans les formules, avec une valeur d'essai.
VARIABLES: dict[str, Valeur] = {
    "VD": Decimal(1000),
    "taux_dd": Decimal(10),
    "taux_dc": Decimal(10),
    "taux_tva": Decimal(19),
    "quantite": Decimal(10),
    "poids_net": Decimal(10),
    "fodec": True,
    "avance": True,
    "assujetti": True,
}


class Condition(StrEnum):
    TOUJOURS = "toujours"
    CONTROLE_TECHNIQUE = "controle_technique"
    AUTORISATION = "autorisation_importation"
    DANGEREUSE = "dangereuse"
    CODES_NGP = "codes_ngp"
    CONTENEUR = "conteneur"

    @property
    def libelle(self) -> str:
        return {
            "toujours": "Toujours",
            "controle_technique": "Si contrôle technique",
            "autorisation_importation": "Si autorisation d'importation",
            "dangereuse": "Si marchandise dangereuse",
            "codes_ngp": "Selon le code NGP",
            "conteneur": "Si conteneur",
        }[self]


class SuiviEtape(StrEnum):
    """Ce qui marque l'étape comme faite."""

    MANUEL = "manuel"
    DEPART = "depart"
    ARRIVEE = "arrivee"
    DEPOT = "depot"
    PAIEMENT = "paiement"
    BAE = "bae"
    ENLEVEMENT = "enlevement"
    CONTENEURS = "conteneurs"

    @property
    def libelle(self) -> str:
        return {
            "manuel": "Saisie manuelle",
            "depart": "Date de départ réelle",
            "arrivee": "Date d'arrivée réelle",
            "depot": "Déclaration déposée",
            "paiement": "Déclaration payée",
            "bae": "Bon à enlever obtenu",
            "enlevement": "Marchandise enlevée",
            "conteneurs": "Conteneurs restitués",
        }[self]


class Repere(StrEnum):
    """Moment d'un dossier d'où part un délai, ou qui y met fin."""

    OUVERTURE = "ouverture"
    DEPART = "depart"
    ARRIVEE_PREVUE = "arrivee_prevue"
    ARRIVEE = "arrivee"
    DEPOT_DAE = "depot_dae"
    DEPOT = "depot"
    PAIEMENT = "paiement"
    BAE = "bae"
    ENLEVEMENT = "enlevement"
    PIECES = "pieces"
    ETAPE = "etape"
    DOCUMENT = "document"

    @property
    def libelle(self) -> str:
        return {
            "ouverture": "Ouverture du dossier",
            "depart": "Départ réel",
            "arrivee_prevue": "Arrivée prévue ou réelle",
            "arrivee": "Arrivée réelle",
            "depot_dae": "Dépôt de la demande d'enlèvement",
            "depot": "Dépôt de la déclaration en détail",
            "paiement": "Paiement des droits",
            "bae": "Bon à enlever",
            "enlevement": "Enlèvement",
            "pieces": "Pièces réunies pour le dépôt",
            "etape": "Étape",
            "document": "Document",
        }[self]


class Unite(StrEnum):
    JOURS = "jours"
    MOIS = "mois"


class _Regle(Saisie):
    code: CodeRegle
    libelle: Nom
    source: Nom | None = None
    # Règle sans texte officiel récent : signalée partout où elle sert.
    a_verifier: bool = False


class _RegleCiblee(_Regle):
    sens: Sens | None = None
    mode: Mode | None = None
    condition: Condition = Condition.TOUJOURS
    codes_ngp: list[Chapitre] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def _verifier_codes(self) -> Self:
        if (self.condition is Condition.CODES_NGP) != bool(self.codes_ngp):
            raise ValueError("Indiquez des codes NGP seulement pour la condition « code NGP ».")
        return self


class Exigence(_RegleCiblee):
    """Document attendu dans un dossier."""

    obligatoire: bool = True
    # Nécessaire dès le dépôt de la déclaration, et pas seulement à la clôture.
    avant_depot: bool = True


class Etape(_RegleCiblee):
    suivi: SuiviEtape = SuiviEtape.MANUEL


class Regime(_Regle):
    sens: Sens
    suspensif: bool = False


class Taxe(_Regle):
    formule: Formule
    # Vide : la taxe s'applique toujours.
    si: Formule | None = None


class Delai(_RegleCiblee):
    """Échéance calculée : durée à partir d'un repère, close par un autre."""

    depart: Repere
    # Code de l'étape ou du document, selon le repère.
    depart_code: CodeRegle | None = None
    duree: int = Field(ge=0, le=3650)
    unite: Unite = Unite.JOURS
    fin: Repere
    fin_code: CodeRegle | None = None
    rappel: int = Field(default=3, ge=0, le=365)

    @model_validator(mode="after")
    def _verifier_reperes(self) -> Self:
        for repere, code in ((self.depart, self.depart_code), (self.fin, self.fin_code)):
            if (repere in (Repere.ETAPE, Repere.DOCUMENT)) != (code is not None):
                raise ValueError("Indiquez un code seulement pour une étape ou un document.")
        if self.depart is Repere.PIECES:
            raise ValueError("Un délai ne peut pas partir des pièces réunies.")
        return self


class ContenuRegles(Saisie):
    exigences: list[Exigence] = Field(default_factory=list, max_length=200)
    etapes: list[Etape] = Field(default_factory=list, max_length=100)
    regimes: list[Regime] = Field(default_factory=list, max_length=100)
    taxes: list[Taxe] = Field(default_factory=list, max_length=50)
    delais: list[Delai] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _verifier(self) -> Self:
        for liste in (self.exigences, self.etapes, self.regimes, self.taxes, self.delais):
            codes = [regle.code for regle in liste]
            if double := next((c for c in codes if codes.count(c) > 1), None):
                raise ValueError(f"Le code {double} est utilisé deux fois.")
        connus = {
            Repere.ETAPE: {e.code for e in self.etapes},
            Repere.DOCUMENT: {e.code for e in self.exigences},
        }
        for delai in self.delais:
            for repere, code in ((delai.depart, delai.depart_code), (delai.fin, delai.fin_code)):
                if code and code not in connus[repere]:
                    raise ValueError(f"{delai.libelle} : le code {code} n'existe pas.")
        variables = dict(VARIABLES)
        for taxe in self.taxes:
            if taxe.code in variables:
                raise ValueError(f"Le code {taxe.code} est réservé.")
            try:
                variables[taxe.code] = evaluer_nombre(taxe.formule, variables)
                if taxe.si:
                    evaluer_condition(taxe.si, variables)
            except FormuleInvalide as erreur:
                raise ValueError(f"{taxe.libelle} : {erreur}") from None
        return self


class JeuSaisie(Saisie):
    libelle: Nom
    debut: date
    contenu: ContenuRegles


class JeuResume(LectureEntite):
    pays: CodePays
    numero: int
    libelle: str
    debut: date
    publie_le: datetime | None


class JeuLecture(JeuResume):
    contenu: ContenuRegles


class DuplicationJeu(Saisie):
    libelle: Nom
    debut: date


class Situation(Lecture):
    """Ce qu'il faut savoir d'un dossier pour choisir ses règles."""

    sens: Sens
    modes: set[Mode]
    codes_ngp: set[str]
    conditions: set[Condition]


def applicables[R: _RegleCiblee](regles: Iterable[R], situation: Situation) -> list[R]:
    def convient(regle: R) -> bool:
        if regle.sens and regle.sens is not situation.sens:
            return False
        if regle.mode and regle.mode not in situation.modes:
            return False
        if regle.condition is Condition.CODES_NGP:
            return any(
                code.startswith(debut) for code in situation.codes_ngp for debut in regle.codes_ngp
            )
        return regle.condition is Condition.TOUJOURS or regle.condition in situation.conditions

    return [regle for regle in regles if convient(regle)]
