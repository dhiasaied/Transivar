"""Routes de synchronisation des postes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Query, UploadFile
from transivar_shared.synchronisation import Changements, Operation, ResultatOperation

from transivar_server.modules.acces.autorisation import Lecteur
from transivar_server.modules.synchronisation import descente, montee
from transivar_server.noyau.base import Transaction

routes = APIRouter(prefix="/synchronisation", tags=["Synchronisation"])


def lire_operation(operation: Annotated[str, Form(max_length=40_000)]) -> Operation:
    """L'opération est en JSON, à côté du fichier éventuel."""
    return montee.valider_json(operation)


@routes.get("/changements")
def changements(
    acteur: Lecteur,
    session: Transaction,
    depuis: Annotated[int, Query(ge=0)] = 0,
    perimetre: Annotated[str, Query(max_length=40)] = "",
) -> Changements:
    return descente.changements(session, acteur, depuis, perimetre)


@routes.post("/operations")
def appliquer(
    acteur: Lecteur,
    session: Transaction,
    operation: Annotated[Operation, Depends(lire_operation)],
    fichier: UploadFile | None = None,
) -> ResultatOperation:
    return montee.appliquer(session, acteur, operation, fichier)
