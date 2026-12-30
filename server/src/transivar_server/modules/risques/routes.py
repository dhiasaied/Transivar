"""Routes des risques de retard, en lecture seule : le score se calcule avec le dossier."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from transivar_shared.commun import Page
from transivar_shared.risques import CompteRisques, Niveau, RisqueDossier, RisqueLecture

from transivar_server.modules.acces.autorisation import Lecteur
from transivar_server.modules.acces.routes import NumeroPage, TaillePage
from transivar_server.modules.declarations.routes import Lisible
from transivar_server.modules.risques import service
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.depot import paginer

routes = APIRouter(tags=["Risques de retard"])


@routes.get("/risques")
def lister(
    acteur: Lecteur,
    session: Transaction,
    q: Annotated[str, Query(max_length=100)] = "",
    niveau: Niveau | None = None,
    agence_id: UUID | None = None,
    page: NumeroPage = 1,
    taille: TaillePage = 50,
) -> Page[RisqueDossier]:
    requete = service.chercher(acteur, q, niveau, agence_id)
    elements, total = paginer(session, requete, page, taille)
    return Page(elements=service.lectures(elements), total=total, page=page, taille=taille)


@routes.get("/risques/compte")
def compter(acteur: Lecteur, session: Transaction) -> CompteRisques:
    return service.compter(session, acteur)


@routes.get("/dossiers/{id_}/risque")
def lire(dossier: Lisible, session: Transaction) -> RisqueLecture | None:
    return service.du_dossier(session, dossier)
