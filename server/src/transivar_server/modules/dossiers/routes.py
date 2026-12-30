"""Routes des dossiers et de leur contenu."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from transivar_shared.acces import Permission
from transivar_shared.commun import Page
from transivar_shared.dossiers import (
    ChangementStatut,
    ConteneurLecture,
    ConteneurSaisie,
    DossierCreation,
    DossierLecture,
    DossierResume,
    DossierSaisie,
    ExpeditionLecture,
    ExpeditionSaisie,
    MarchandiseLecture,
    MarchandiseSaisie,
    Mode,
    Note,
    Sens,
    StatutDossier,
)

from transivar_server.modules.acces.autorisation import Acteur, Lecteur, exiger
from transivar_server.modules.acces.routes import NumeroPage, TaillePage
from transivar_server.modules.dossiers import service
from transivar_server.modules.dossiers.modeles import Conteneur, Dossier, Expedition, Marchandise
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.depot import repondre_page

routes = APIRouter(prefix="/dossiers", tags=["Dossiers"])
Gestionnaire = Annotated[Acteur, Depends(exiger(Permission.DOSSIERS_MODIFIER))]
Operateur = Annotated[Acteur, Depends(exiger(Permission.MARCHANDISES_MODIFIER))]


def dossier_modifiable(id_: UUID, acteur: Gestionnaire, session: Transaction) -> Dossier:
    return service.ouvrir_pour_modifier(session, acteur, id_)


def dossier_exploitable(id_: UUID, acteur: Operateur, session: Transaction) -> Dossier:
    return service.ouvrir_pour_modifier(session, acteur, id_)


Modifiable = Annotated[Dossier, Depends(dossier_modifiable)]
Exploitable = Annotated[Dossier, Depends(dossier_exploitable)]


def _detail(session: Transaction, dossier: Dossier) -> DossierLecture:
    session.flush()
    session.refresh(dossier)
    return DossierLecture.model_validate(dossier)


@routes.get("")
def lister(
    acteur: Lecteur,
    session: Transaction,
    q: Annotated[str, Query(max_length=100)] = "",
    sens: Sens | None = None,
    mode: Mode | None = None,
    statut: StatutDossier | None = None,
    agence_id: UUID | None = None,
    client_id: UUID | None = None,
    page: NumeroPage = 1,
    taille: TaillePage = 50,
) -> Page[DossierResume]:
    requete = service.chercher(acteur, q, sens, mode, statut, agence_id, client_id)
    return repondre_page(session, requete, DossierResume, page, taille)


@routes.post("", status_code=201)
def creer(donnees: DossierCreation, acteur: Gestionnaire, session: Transaction) -> DossierLecture:
    return _detail(session, service.creer(session, acteur, donnees))


@routes.get("/{id_}")
def lire(id_: UUID, acteur: Lecteur, session: Transaction) -> DossierLecture:
    return DossierLecture.model_validate(service.ouvrir(session, acteur, id_))


@routes.put("/{id_}")
def modifier(
    id_: UUID, version: int, donnees: DossierSaisie, acteur: Gestionnaire, session: Transaction
) -> DossierLecture:
    return _detail(session, service.modifier(session, acteur, id_, version, donnees))


@routes.post("/{id_}/statut")
def changer_statut(
    id_: UUID, version: int, demande: ChangementStatut, acteur: Gestionnaire, session: Transaction
) -> DossierLecture:
    return _detail(session, service.changer_statut(session, acteur, id_, version, demande))


@routes.post("/{id_}/notes", status_code=204)
def noter(note: Note, dossier: Exploitable, session: Transaction) -> None:
    service.ajouter_evenement(session, dossier, note.texte)


@routes.post("/{id_}/marchandises", status_code=201)
def ajouter_marchandise(
    donnees: MarchandiseSaisie, dossier: Exploitable, session: Transaction
) -> MarchandiseLecture:
    element = service.enregistrer_element(session, dossier, Marchandise(), donnees)
    return MarchandiseLecture.model_validate(element)


@routes.put("/{id_}/marchandises/{element_id}")
def modifier_marchandise(
    element_id: UUID,
    version: int,
    donnees: MarchandiseSaisie,
    dossier: Exploitable,
    session: Transaction,
) -> MarchandiseLecture:
    element = service.charger_element(session, dossier, Marchandise, element_id, version)
    service.enregistrer_element(session, dossier, element, donnees)
    return MarchandiseLecture.model_validate(element)


@routes.delete("/{id_}/marchandises/{element_id}", status_code=204)
def supprimer_marchandise(
    element_id: UUID, version: int, dossier: Exploitable, session: Transaction
) -> None:
    element = service.charger_element(session, dossier, Marchandise, element_id, version)
    service.supprimer_element(element, version)


@routes.post("/{id_}/expeditions", status_code=201)
def ajouter_expedition(
    donnees: ExpeditionSaisie, dossier: Modifiable, session: Transaction
) -> ExpeditionLecture:
    element = service.enregistrer_element(session, dossier, Expedition(), donnees)
    return ExpeditionLecture.model_validate(element)


@routes.put("/{id_}/expeditions/{element_id}")
def modifier_expedition(
    element_id: UUID,
    version: int,
    donnees: ExpeditionSaisie,
    dossier: Modifiable,
    session: Transaction,
) -> ExpeditionLecture:
    element = service.charger_element(session, dossier, Expedition, element_id, version)
    service.enregistrer_element(session, dossier, element, donnees)
    session.refresh(element)
    return ExpeditionLecture.model_validate(element)


@routes.delete("/{id_}/expeditions/{element_id}", status_code=204)
def supprimer_expedition(
    element_id: UUID, version: int, dossier: Modifiable, session: Transaction
) -> None:
    element = service.charger_element(session, dossier, Expedition, element_id, version)
    service.supprimer_element(element, version)


@routes.post("/{id_}/conteneurs", status_code=201)
def ajouter_conteneur(
    donnees: ConteneurSaisie, dossier: Modifiable, session: Transaction
) -> ConteneurLecture:
    element = service.enregistrer_element(session, dossier, Conteneur(), donnees)
    return ConteneurLecture.model_validate(element)


@routes.put("/{id_}/conteneurs/{element_id}")
def modifier_conteneur(
    element_id: UUID,
    version: int,
    donnees: ConteneurSaisie,
    dossier: Modifiable,
    session: Transaction,
) -> ConteneurLecture:
    element = service.charger_element(session, dossier, Conteneur, element_id, version)
    service.enregistrer_element(session, dossier, element, donnees)
    return ConteneurLecture.model_validate(element)


@routes.delete("/{id_}/conteneurs/{element_id}", status_code=204)
def supprimer_conteneur(
    element_id: UUID, version: int, dossier: Modifiable, session: Transaction
) -> None:
    element = service.charger_element(session, dossier, Conteneur, element_id, version)
    service.supprimer_element(element, version)
