"""Données lues dans les documents : propositions, vérification et réglages de l'IA."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from transivar_shared.acces import Permission
from transivar_shared.commun import Lecture, LectureEntite, Saisie
from transivar_shared.documents import DocumentSaisie
from transivar_shared.dossiers import (
    ConteneurSaisie,
    DossierSaisie,
    ExpeditionSaisie,
    MarchandiseSaisie,
)


class Cible(StrEnum):
    """Partie du dossier que complète une valeur lue."""

    DOCUMENT = "document"
    DOSSIER = "dossier"
    EXPEDITION = "expedition"
    CONTENEUR = "conteneur"
    MARCHANDISE = "marchandise"

    @property
    def libelle(self) -> str:
        return {
            "document": "Document",
            "dossier": "Dossier",
            "expedition": "Expédition",
            "conteneur": "Conteneur",
            "marchandise": "Marchandise",
        }[self]

    @property
    def saisie(self) -> type[Saisie]:
        types: dict[Cible, type[Saisie]] = {
            Cible.DOCUMENT: DocumentSaisie,
            Cible.DOSSIER: DossierSaisie,
            Cible.EXPEDITION: ExpeditionSaisie,
            Cible.CONTENEUR: ConteneurSaisie,
            Cible.MARCHANDISE: MarchandiseSaisie,
        }
        return types[self]

    @property
    def permission(self) -> Permission:
        return {
            Cible.DOCUMENT: Permission.DOCUMENTS_MODIFIER,
            Cible.MARCHANDISE: Permission.MARCHANDISES_MODIFIER,
        }.get(self, Permission.DOSSIERS_MODIFIER)

    @property
    def multiple(self) -> bool:
        """Plusieurs éléments par dossier : l'utilisateur choisit lequel compléter."""
        return self not in (Cible.DOCUMENT, Cible.DOSSIER)


# Seuls ces champs peuvent être proposés. Tout le reste se saisit à la main.
CHAMPS: dict[Cible, tuple[str, ...]] = {
    Cible.DOCUMENT: ("type", "reference", "date_document", "expire_le"),
    Cible.DOSSIER: ("reference_client", "incoterm", "devise"),
    Cible.EXPEDITION: (
        "titre",
        "moyen",
        "voyage",
        "lieu_depart",
        "lieu_arrivee",
        "depart_prevu",
        "arrivee_prevue",
    ),
    Cible.CONTENEUR: ("numero", "type", "plomb"),
    Cible.MARCHANDISE: (
        "designation",
        "code_ngp",
        "origine",
        "quantite",
        "unite",
        "valeur",
        "colis",
        "poids_brut",
        "poids_net",
    ),
}


def en_texte(valeur: Any) -> str | None:
    """Écriture unique d'une valeur : sert à la comparer et à la transmettre."""
    if valeur is None or valeur == "":
        return None
    if isinstance(valeur, Decimal):
        return format(valeur.normalize(), "f")
    return str(valeur)


def controler(cible: Cible, champ: str, valeur: str) -> tuple[str, str]:
    """Valeur mise au format attendu, puis message d'erreur éventuel."""
    description = cible.saisie.model_fields[champ]
    format_: Any = description.annotation
    for contrainte in description.metadata:
        format_ = Annotated[format_, contrainte]
    adaptateur: TypeAdapter[Any] = TypeAdapter(format_)
    try:
        return en_texte(adaptateur.validate_python(valeur.strip())) or "", ""
    except ValidationError as erreur:
        premiere = erreur.errors()[0]
        if premiere["type"] == "value_error":
            return valeur.strip(), str(premiere.get("ctx", {}).get("error", ""))
        return valeur.strip(), "Le format n'est pas valide."


class StatutAnalyse(StrEnum):
    ATTENTE = "attente"
    EN_COURS = "en_cours"
    A_VERIFIER = "a_verifier"
    TERMINEE = "terminee"
    SANS_RESULTAT = "sans_resultat"
    ECHEC = "echec"
    # Une version plus récente du fichier ou une nouvelle lecture a pris la suite.
    REMPLACEE = "remplacee"

    @property
    def libelle(self) -> str:
        return {
            "attente": "Lecture en attente",
            "en_cours": "Lecture en cours",
            "a_verifier": "À vérifier",
            "terminee": "Vérifié",
            "sans_resultat": "Rien à proposer",
            "echec": "Lecture impossible",
            "remplacee": "Remplacée",
        }[self]

    @property
    def en_marche(self) -> bool:
        return self in (StatutAnalyse.ATTENTE, StatutAnalyse.EN_COURS)


class Decision(StrEnum):
    ATTENTE = "attente"
    ACCEPTEE = "acceptee"
    CORRIGEE = "corrigee"
    REFUSEE = "refusee"


class Confiance(StrEnum):
    ELEVEE = "elevee"
    MOYENNE = "moyenne"
    FAIBLE = "faible"

    @property
    def libelle(self) -> str:
        return {"elevee": "Élevée", "moyenne": "Moyenne", "faible": "Faible"}[self]


def niveau(score: int) -> Confiance:
    if score >= 85:
        return Confiance.ELEVEE
    return Confiance.MOYENNE if score >= 60 else Confiance.FAIBLE


class Controle(Lecture):
    """Un contrôle fait par Transivar, jamais par le modèle."""

    libelle: str
    reussi: bool


class ChampLu(Lecture):
    id: UUID
    champ: str
    valeur: str
    score: int
    controles: list[Controle]
    extrait: str | None
    page: int | None
    decision: Decision
    valeur_retenue: str | None

    @property
    def confiance(self) -> Confiance:
        return niveau(self.score)


class GroupeLu(Lecture):
    """Valeurs qui décrivent un même élément du dossier."""

    cible: Cible
    rang: int
    # Élément existant qui correspond, s'il y en a un.
    cible_id: UUID | None
    champs: list[ChampLu]

    @property
    def en_attente(self) -> bool:
        return any(c.decision is Decision.ATTENTE for c in self.champs)


class Existant(Lecture):
    """Élément du dossier que les valeurs lues peuvent compléter."""

    cible: Cible
    id: UUID
    version: int
    libelle: str
    valeurs: dict[str, str | None]


class AnalyseResume(Lecture):
    id: UUID
    dossier_id: UUID
    dossier_numero: str
    client: str
    document_id: UUID
    document: str
    statut: StatutAnalyse
    # « Règles locales » ou nom du modèle.
    moteur: str | None
    message: str | None
    restants: int
    demandee_le: datetime


class CompteAnalyses(Lecture):
    a_verifier: int


class AnalyseLecture(AnalyseResume):
    pages: int
    # Une image de chaque page peut être affichée à côté des valeurs.
    affichable: bool
    # Le dossier est ouvert : les valeurs peuvent encore y entrer.
    modifiable: bool
    # Types de documents connus, avec leur libellé.
    types: dict[str, str]
    groupes: list[GroupeLu]
    existants: list[Existant]


class ChoixGroupe(Saisie):
    cible: Cible
    rang: int = Field(ge=0)
    # Vide : un nouvel élément est ajouté au dossier.
    cible_id: UUID | None = None
    version: int | None = None
    # Vide pour une valeur écartée. Chaque valeur proposée doit avoir reçu une réponse.
    valeurs: dict[str, str | None]

    @model_validator(mode="after")
    def _verifier(self) -> Self:
        if not self.valeurs.keys() <= set(CHAMPS[self.cible]):
            raise ValueError("Un champ ne fait pas partie de cet élément.")
        if any(v and len(v) > 500 for v in self.valeurs.values()):
            raise ValueError("Une valeur est trop longue.")
        if (self.cible_id is None) != (self.version is None):
            raise ValueError("Indiquez l'élément et sa version ensemble.")
        return self


class ValidationAnalyse(Saisie):
    groupes: list[ChoixGroupe] = Field(min_length=1, max_length=300)


class ModeleIA(StrEnum):
    OPUS = "claude-opus-5-6"
    SONNET = "claude-sonnet-5-6"
    HAIKU = "claude-haiku-5-5"

    @property
    def libelle(self) -> str:
        return {
            "claude-opus-5-6": "Claude Opus 5.6",
            "claude-sonnet-5-6": "Claude Sonnet 5.6",
            "claude-haiku-5-5": "Claude Haiku 5.5",
        }[self]

    @property
    def prix(self) -> tuple[Decimal, Decimal]:
        """Dollars par million de jetons, en entrée puis en sortie (décembre 2026)."""
        return {
            ModeleIA.OPUS: (Decimal(4), Decimal(20)),
            ModeleIA.SONNET: (Decimal(2), Decimal(10)),
            ModeleIA.HAIKU: (Decimal("0.10"), Decimal("0.50")),
        }[self]


class ReglageSaisie(Saisie):
    # Lit chaque fichier dès son dépôt ; sinon, sur demande.
    automatique: bool = True
    ia_active: bool = False
    modele: ModeleIA = ModeleIA.OPUS
    # Vide : la clé déjà enregistrée est gardée.
    cle: str | None = Field(default=None, max_length=300, repr=False)
    effacer_cle: bool = False
    # Documents envoyés à l'IA par mois, au plus.
    plafond: int = Field(default=500, ge=1, le=100_000)
    # L'administrateur confirme que l'envoi de documents à l'étranger est autorisé.
    transfert_autorise: bool = False


class ReglageLecture(LectureEntite):
    automatique: bool
    ia_active: bool
    modele: ModeleIA
    cle_presente: bool
    plafond: int
    transfert_autorise: bool
    # Consommation du mois en cours.
    envoyes: int
    jetons_entree: int
    jetons_sortie: int
    langues_ocr: list[str]
