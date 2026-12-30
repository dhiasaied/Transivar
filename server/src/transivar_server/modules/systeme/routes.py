"""Routes publiques de surveillance : aucune donnée métier."""

from fastapi import APIRouter, Request, Response
from transivar_shared.systeme import EtatServeur

from transivar_server.modules.systeme.service import lire_etat

routes = APIRouter(prefix="/systeme", tags=["Système"])


@routes.get("/vie", status_code=204, summary="Le processus répond")
async def vie() -> None:
    return None


@routes.get("/etat", summary="État détaillé, affiché par le poste")
def etat(request: Request) -> EtatServeur:
    return lire_etat(request.app.state.moteur)


@routes.get("/pret", status_code=204, summary="Le serveur peut recevoir du trafic")
def pret(request: Request) -> Response:
    return Response(status_code=204 if lire_etat(request.app.state.moteur).pret else 503)
