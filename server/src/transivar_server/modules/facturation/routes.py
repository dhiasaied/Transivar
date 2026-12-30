"""Routes des frais, des factures, des avoirs, des paiements et des réglages."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from transivar_shared.acces import Permission
from transivar_shared.commun import Page
from transivar_shared.echeances import Format
from transivar_shared.facturation import (
    AnnulationPaiement,
    AvoirSaisie,
    CompteFactures,
    EtatFacture,
    FacturationDossier,
    FactureLecture,
    FactureResume,
    FactureSaisie,
    FraisSaisie,
    PaiementSaisie,
    ReglageFacturationLecture,
    ReglageFacturationSaisie,
)

from transivar_server.modules.acces.autorisation import Acteur, Administrateur, Lecteur, exiger
from transivar_server.modules.acces.routes import NumeroPage, TaillePage
from transivar_server.modules.declarations.routes import Lisible
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.facturation import service
from transivar_server.modules.facturation.edition import composer
from transivar_server.modules.facturation.modeles import Facture, Frais
from transivar_server.modules.rapports.routes import repondre
from transivar_server.noyau.audit import noter
from transivar_server.noyau.base import Transaction

routes = APIRouter(tags=["Facturation"])
Gestionnaire = Annotated[Acteur, Depends(exiger(Permission.FRAIS_MODIFIER))]
Comptable = Annotated[Acteur, Depends(exiger(Permission.FACTURER))]
FRAIS = "/dossiers/{id_}/frais"
REGLAGE = "/administration/facturation"


def dossier_a_imputer(id_: UUID, acteur: Gestionnaire, session: Transaction) -> Dossier:
    return service.ouvrir_pour_facturer(session, acteur, id_)


def dossier_a_facturer(id_: UUID, acteur: Comptable, session: Transaction) -> Dossier:
    return service.ouvrir_pour_facturer(session, acteur, id_)


def facture_ouverte(facture_id: UUID, acteur: Comptable, session: Transaction) -> Facture:
    return service.ouvrir(session, acteur, facture_id)


AImputer = Annotated[Dossier, Depends(dossier_a_imputer)]
AFacturer = Annotated[Dossier, Depends(dossier_a_facturer)]
Ouverte = Annotated[Facture, Depends(facture_ouverte)]


@routes.get("/dossiers/{id_}/facturation")
def lire_dossier(dossier: Lisible, session: Transaction) -> FacturationDossier:
    return service.du_dossier(session, dossier)


@routes.post(FRAIS, status_code=201)
def ajouter_frais(
    donnees: FraisSaisie, dossier: AImputer, session: Transaction
) -> FacturationDossier:
    service.enregistrer_frais(session, dossier, Frais(), donnees)
    return service.du_dossier(session, dossier)


@routes.put(FRAIS + "/{frais_id}")
def modifier_frais(
    frais_id: UUID, version: int, donnees: FraisSaisie, dossier: AImputer, session: Transaction
) -> FacturationDossier:
    frais = service.ouvrir_frais(session, dossier, frais_id, version)
    service.enregistrer_frais(session, dossier, frais, donnees)
    return service.du_dossier(session, dossier)


@routes.delete(FRAIS + "/{frais_id}", status_code=204)
def effacer_frais(frais_id: UUID, version: int, dossier: AImputer, session: Transaction) -> None:
    service.effacer_frais(service.ouvrir_frais(session, dossier, frais_id, version), version)


@routes.post("/dossiers/{id_}/factures", status_code=201)
def facturer(donnees: FactureSaisie, dossier: AFacturer, session: Transaction) -> FactureLecture:
    return service.lire(session, service.facturer(session, dossier, donnees))


@routes.get("/factures")
def lister(
    acteur: Lecteur,
    session: Transaction,
    q: Annotated[str, Query(max_length=100)] = "",
    etat: EtatFacture | None = None,
    agence_id: UUID | None = None,
    client_id: UUID | None = None,
    page: NumeroPage = 1,
    taille: TaillePage = 50,
) -> Page[FactureResume]:
    requete = service.chercher(acteur, q, etat, agence_id, client_id)
    total = session.scalar(select(func.count()).select_from(requete.order_by(None).subquery()))
    elements = service.resumes(session, requete.limit(taille).offset((page - 1) * taille))
    return Page(elements=elements, total=total or 0, page=page, taille=taille)


@routes.get("/factures/compte")
def compter(acteur: Lecteur, session: Transaction) -> CompteFactures:
    return service.compter(session, acteur)


@routes.get("/factures/{facture_id}")
def lire(facture_id: UUID, acteur: Lecteur, session: Transaction) -> FactureLecture:
    return service.lire(session, service.trouver(session, acteur, facture_id))


@routes.get("/factures/{facture_id}/pdf", response_class=Response)
def editer(facture_id: UUID, acteur: Lecteur, session: Transaction) -> Response:
    facture = service.trouver(session, acteur, facture_id)
    noter(session, "export", "facture", facture.id, apres={"numero": facture.numero})
    contenu = composer(service.lire(session, facture), service.pied(facture))
    return repondre(contenu, Format.PDF, facture.numero)


@routes.post("/factures/{facture_id}/avoirs", status_code=201)
def crediter(donnees: AvoirSaisie, facture: Ouverte, session: Transaction) -> FactureLecture:
    return service.lire(session, service.crediter(session, facture, donnees))


@routes.post("/factures/{facture_id}/paiements", status_code=201)
def payer(donnees: PaiementSaisie, facture: Ouverte, session: Transaction) -> FactureLecture:
    service.payer(session, facture, donnees)
    return service.lire(session, facture)


@routes.post("/factures/{facture_id}/paiements/{paiement_id}/annuler")
def annuler_paiement(
    paiement_id: UUID,
    version: int,
    donnees: AnnulationPaiement,
    facture: Ouverte,
    session: Transaction,
) -> FactureLecture:
    service.annuler_paiement(session, facture, paiement_id, version, donnees)
    return service.lire(session, facture)


@routes.get(REGLAGE)
def lire_reglage(_: Administrateur, session: Transaction) -> ReglageFacturationLecture | None:
    reglage = service.lire_reglage(session)
    return ReglageFacturationLecture.model_validate(reglage) if reglage else None


@routes.put(REGLAGE)
def regler(
    version: int, donnees: ReglageFacturationSaisie, _: Administrateur, session: Transaction
) -> ReglageFacturationLecture:
    return ReglageFacturationLecture.model_validate(service.regler(session, version, donnees))
