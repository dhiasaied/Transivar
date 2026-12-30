"""Routes de la lecture des documents et de sa vérification."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from transivar_shared.acces import Permission
from transivar_shared.commun import Page
from transivar_shared.extraction import (
    AnalyseLecture,
    AnalyseResume,
    CompteAnalyses,
    ReglageLecture,
    ReglageSaisie,
    ValidationAnalyse,
)

from transivar_server.modules.acces.autorisation import Acteur, Administrateur, Lecteur, exiger
from transivar_server.modules.acces.routes import NumeroPage, TaillePage
from transivar_server.modules.documents import service as documents
from transivar_server.modules.documents import stockage
from transivar_server.modules.documents.routes import Lisible, Modifiable
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.extraction import ia, service
from transivar_server.modules.extraction.lecture import LectureImpossible, dessiner_page
from transivar_server.noyau.audit import noter
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.depot import introuvable, paginer, refus

routes = APIRouter(tags=["Lecture des documents"])
Verificateur = Annotated[Acteur, Depends(exiger(Permission.DOCUMENTS_MODIFIER))]


@routes.get("/analyses")
def lister(
    acteur: Verificateur, session: Transaction, page: NumeroPage = 1, taille: TaillePage = 50
) -> Page[AnalyseResume]:
    analyses, total = paginer(session, service.a_verifier(acteur), page, taille)
    elements = [
        service.resumer(a, session.get_one(Dossier, a.document.dossier_id)) for a in analyses
    ]
    return Page(elements=elements, total=total, page=page, taille=taille)


@routes.get("/analyses/compte")
def compter(acteur: Verificateur, session: Transaction) -> CompteAnalyses:
    requete = service.a_verifier(acteur).order_by(None).subquery()
    nombre = session.scalar(select(func.count()).select_from(requete))
    return CompteAnalyses(a_verifier=nombre or 0)


@routes.get("/analyses/{id_}")
def lire(id_: UUID, acteur: Lecteur, session: Transaction) -> AnalyseLecture:
    return service.detailler(session, *service.ouvrir(session, acteur, id_))


@routes.get("/analyses/{id_}/pages/{numero}")
def montrer_page(id_: UUID, numero: int, acteur: Lecteur, session: Transaction) -> Response:
    analyse, _ = service.ouvrir(session, acteur, id_)
    if not 1 <= numero <= analyse.pages:
        raise introuvable()
    octets = stockage.relire(analyse.version_id)
    try:
        image = dessiner_page(octets, analyse.fichier.mime, numero)
    except LectureImpossible as erreur:
        raise refus(str(erreur)) from None
    noter(session, "consultation", "document", analyse.document_id, apres={"page": numero})
    return Response(image, media_type="image/png", headers={"Cache-Control": "no-store"})


@routes.post("/analyses/{id_}/validation")
def valider(
    id_: UUID, demande: ValidationAnalyse, acteur: Verificateur, session: Transaction
) -> AnalyseLecture:
    analyse = service.valider(session, acteur, id_, demande)
    return service.detailler(session, *service.ouvrir(session, acteur, analyse.id))


@routes.get("/dossiers/{id_}/analyses")
def lister_du_dossier(dossier: Lisible, session: Transaction) -> list[AnalyseResume]:
    return service.du_dossier(session, dossier)


@routes.post("/dossiers/{id_}/documents/{document_id}/analyse", status_code=202)
def relire(document_id: UUID, dossier: Modifiable, session: Transaction) -> AnalyseResume:
    document = documents.ouvrir(session, dossier, document_id)
    return service.resumer(service.relancer(session, document), dossier)


@routes.get("/administration/extraction")
def lire_reglage(_: Administrateur, session: Transaction) -> ReglageLecture:
    return service.detailler_reglage(session)


@routes.put("/administration/extraction")
def regler(
    version: int, donnees: ReglageSaisie, _: Administrateur, session: Transaction
) -> ReglageLecture:
    service.regler(session, version, donnees)
    return service.detailler_reglage(session)


@routes.post("/administration/extraction/essai", status_code=204)
def essayer(_: Administrateur, session: Transaction) -> None:
    """Vérifie la clé enregistrée sans envoyer de document."""
    reglage = service.lire_reglage(session)
    if reglage.cle is None:
        raise refus("Enregistrez d'abord une clé.")
    try:
        ia.essayer(ia.Acces(reglage.cle, reglage.modele))
    except ia.IAIndisponible as erreur:
        raise refus(f"Essai refusé : {erreur}.") from None
