"""Routes de supervision, réservées aux administrateurs."""

from fastapi import APIRouter
from transivar_shared.supervision import CompteAnomalies, Niveau, Supervision

from transivar_server.modules.acces.autorisation import Administrateur
from transivar_server.modules.sauvegardes.service import lire_service
from transivar_server.modules.supervision import service
from transivar_server.noyau.audit import noter
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.modeles import maintenant

routes = APIRouter(prefix="/administration/supervision", tags=["Supervision"])


@routes.get("")
def lire(_: Administrateur, session: Transaction) -> Supervision:
    return service.superviser(session)


@routes.get("/compte")
def compter(_: Administrateur, session: Transaction) -> CompteAnomalies:
    controles = service.controler(session)
    return CompteAnomalies(anomalies=sum(c.niveau is not Niveau.BON for c in controles))


@routes.post("/copie", summary="Demander une copie complète au service de sauvegarde")
def demander_copie(_: Administrateur, session: Transaction) -> Supervision:
    if not service.copie_attendue(session):
        lire_service(session, verrouiller=True).copie_demandee_le = maintenant()
        noter(session, "demande_copie", "sauvegarde")
        session.flush()
    return service.superviser(session)
