"""Format unique des erreurs renvoyées par l'API."""

from enum import StrEnum

from pydantic import BaseModel


class CodeErreur(StrEnum):
    VALIDATION = "validation"
    INTROUVABLE = "introuvable"
    CONFLIT_VERSION = "conflit_version"
    DEJA_UTILISE = "deja_utilise"
    REGLE_METIER = "regle_metier"
    REQUETE_REFUSEE = "requete_refusee"
    NON_AUTHENTIFIE = "non_authentifie"
    CODE_REQUIS = "code_requis"
    MOT_DE_PASSE_A_CHANGER = "mot_de_passe_a_changer"
    ACCES_REFUSE = "acces_refuse"
    BASE_INDISPONIBLE = "base_indisponible"
    INTERNE = "interne"


class DetailErreur(BaseModel):
    champ: str
    message: str


class ReponseErreur(BaseModel):
    code: CodeErreur
    message: str
    # Code à communiquer au support : il retrouve l'erreur dans les journaux.
    suivi: str
    details: list[DetailErreur] = []
