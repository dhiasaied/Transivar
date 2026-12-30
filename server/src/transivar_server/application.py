"""Construction de l'API."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from transivar_shared import NOM_APPLICATION, VERSION

from transivar_server.config import Configuration, lire_configuration
from transivar_server.modules.acces.routes import routes as routes_acces
from transivar_server.modules.declarations.routes import routes as routes_declarations
from transivar_server.modules.documents.routes import routes as routes_documents
from transivar_server.modules.dossiers.routes import routes as routes_dossiers
from transivar_server.modules.echeances.routes import routes as routes_echeances
from transivar_server.modules.echeances.veille import Veille
from transivar_server.modules.extraction.atelier import Atelier
from transivar_server.modules.extraction.routes import routes as routes_extraction
from transivar_server.modules.facturation.routes import routes as routes_facturation
from transivar_server.modules.rapports.routes import routes as routes_rapports
from transivar_server.modules.regles.routes import routes as routes_regles
from transivar_server.modules.risques.routes import routes as routes_risques
from transivar_server.modules.supervision.mesures import Compteur, Releve
from transivar_server.modules.supervision.routes import routes as routes_supervision
from transivar_server.modules.synchronisation.routes import routes as routes_synchronisation
from transivar_server.modules.systeme.routes import routes as routes_systeme
from transivar_server.modules.tiers.routes import routes as routes_tiers
from transivar_server.noyau.base import creer_moteur
from transivar_server.noyau.erreurs import installer_erreurs
from transivar_server.noyau.journal import configurer_journal
from transivar_server.noyau.suivi import SuiviRequetes


def creer_application(configuration: Configuration | None = None) -> FastAPI:
    """Point d'entrée d'Uvicorn (option ``--factory``)."""
    configuration = configuration or lire_configuration()
    configurer_journal(configuration.niveau_journal)
    moteur = creer_moteur(configuration)
    compteur = Compteur()

    @asynccontextmanager
    async def cycle_de_vie(_: FastAPI) -> AsyncIterator[None]:
        veille = Veille(moteur, configuration.echeances_intervalle)
        atelier = Atelier(moteur, configuration.extraction_intervalle)
        releve = Releve(moteur, compteur, configuration.mesures_intervalle)
        veille.demarrer()
        releve.demarrer()
        atelier.demarrer()
        yield
        veille.arreter()
        atelier.arreter()
        releve.arreter()
        moteur.dispose()

    visible = configuration.documentation_visible
    app = FastAPI(
        title=f"{NOM_APPLICATION} API",
        version=VERSION,
        lifespan=cycle_de_vie,
        docs_url="/docs" if visible else None,
        redoc_url=None,
        openapi_url="/openapi.json" if visible else None,
    )
    app.state.moteur = moteur
    app.add_middleware(SuiviRequetes, mesurer=compteur.noter)
    installer_erreurs(app)

    api = APIRouter(prefix="/api/v1")
    api.include_router(routes_systeme)
    api.include_router(routes_acces)
    api.include_router(routes_tiers)
    api.include_router(routes_dossiers)
    api.include_router(routes_regles)
    api.include_router(routes_documents)
    api.include_router(routes_extraction)
    api.include_router(routes_declarations)
    api.include_router(routes_echeances)
    api.include_router(routes_risques)
    api.include_router(routes_facturation)
    api.include_router(routes_rapports)
    api.include_router(routes_synchronisation)
    api.include_router(routes_supervision)
    app.include_router(api)
    return app
