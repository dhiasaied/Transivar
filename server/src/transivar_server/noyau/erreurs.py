"""Transforme chaque erreur en réponse claire, sans détail technique."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as AttenteDepassee
from sqlalchemy.orm.exc import StaleDataError
from starlette.exceptions import HTTPException
from transivar_shared import EN_TETE_SUIVI
from transivar_shared.commun import details_validation
from transivar_shared.erreurs import CodeErreur, DetailErreur, ReponseErreur

journal = logging.getLogger("transivar.erreurs")

# Contraintes d'unicité que l'utilisateur peut rencontrer.
UNICITES = {
    "uq_agence_code_active": ("code", "Ce code d'agence est déjà utilisé."),
    "pk_dossier": ("id", "Ce dossier est déjà enregistré."),
    "uq_conteneur_dossier_numero": ("numero", "Ce conteneur est déjà dans le dossier."),
    "uq_tarif_ngp_code_origine": ("code", "Ce code est déjà enregistré pour cette origine."),
    "uq_tarif_transporteur": ("debut", "Un tarif identique commence déjà à cette date."),
    "uq_tiers_matricule": ("matricule_fiscal", "Ce matricule fiscal est déjà enregistré."),
    "uq_utilisateur_email": ("email", "Cette adresse est déjà utilisée."),
}


class ErreurMetier(Exception):
    """Refus prévu par une règle métier ; le message est montré à l'utilisateur."""

    def __init__(
        self,
        message: str,
        code: CodeErreur,
        statut: int = 400,
        details: list[DetailErreur] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.statut = statut
        self.details = details


def _repondre(
    request: Request,
    statut: int,
    code: CodeErreur,
    message: str,
    details: list[DetailErreur] | None = None,
    en_tetes: dict[str, str] | None = None,
) -> JSONResponse:
    suivi = request.state.suivi
    corps = ReponseErreur(code=code, message=message, suivi=suivi, details=details or [])
    return JSONResponse(
        corps.model_dump(mode="json"),
        statut,
        headers={**(en_tetes or {}), EN_TETE_SUIVI: suivi},
    )


def installer_erreurs(app: FastAPI) -> None:
    @app.exception_handler(ErreurMetier)
    def metier(request: Request, erreur: ErreurMetier) -> JSONResponse:
        return _repondre(request, erreur.statut, erreur.code, erreur.message, erreur.details)

    @app.exception_handler(RequestValidationError)
    def validation(request: Request, erreur: RequestValidationError) -> JSONResponse:
        details = details_validation(erreur.errors(), ignorer=1)
        return _repondre(
            request, 422, CodeErreur.VALIDATION, "Certaines informations sont à corriger.", details
        )

    @app.exception_handler(HTTPException)
    def http(request: Request, erreur: HTTPException) -> JSONResponse:
        if erreur.status_code == 404:
            code, message = CodeErreur.INTROUVABLE, "Cet élément n'existe pas."
        else:
            code, message = CodeErreur.REQUETE_REFUSEE, "Cette demande n'est pas acceptée."
        en_tetes = dict(erreur.headers) if erreur.headers else None
        return _repondre(request, erreur.status_code, code, message, en_tetes=en_tetes)

    @app.exception_handler(StaleDataError)
    def conflit(request: Request, _: StaleDataError) -> JSONResponse:
        return _repondre(
            request,
            409,
            CodeErreur.CONFLIT_VERSION,
            "Cet élément a été modifié entre-temps. Rechargez-le avant d'enregistrer.",
        )

    @app.exception_handler(OperationalError)
    @app.exception_handler(InterfaceError)
    @app.exception_handler(AttenteDepassee)
    def base(request: Request, erreur: Exception) -> JSONResponse:
        journal.error("base indisponible", exc_info=erreur, extra={"suivi": request.state.suivi})
        return _repondre(
            request,
            503,
            CodeErreur.BASE_INDISPONIBLE,
            "La base de données ne répond pas. Réessayez dans un instant.",
        )

    @app.exception_handler(IntegrityError)
    def integrite(request: Request, erreur: IntegrityError) -> JSONResponse:
        contrainte = getattr(getattr(erreur.orig, "diag", None), "constraint_name", None) or ""
        if contrainte in UNICITES:
            champ, message = UNICITES[contrainte]
            details = [DetailErreur(champ=champ, message=message)]
            return _repondre(request, 409, CodeErreur.DEJA_UTILISE, message, details)
        return interne(request, erreur)

    @app.exception_handler(Exception)
    def interne(request: Request, erreur: Exception) -> JSONResponse:
        journal.error("erreur interne", exc_info=erreur, extra={"suivi": request.state.suivi})
        return _repondre(
            request,
            500,
            CodeErreur.INTERNE,
            "Une erreur est survenue sur le serveur. Transmettez le code de suivi au support.",
        )
