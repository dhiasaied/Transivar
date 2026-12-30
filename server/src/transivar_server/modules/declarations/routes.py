"""Routes des déclarations, des étapes et du tarif."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, UploadFile
from transivar_shared.acces import Permission
from transivar_shared.commun import Page
from transivar_shared.declarations import (
    ChangementDeclaration,
    DeclarationLecture,
    DeclarationSaisie,
    EtapeFaite,
    EtapeLecture,
    LigneSaisie,
    TarifLecture,
    TarifSaisie,
    ValidationCalcul,
)
from transivar_shared.tiers import ResultatImport

from transivar_server.modules.acces.autorisation import Acteur, Lecteur, exiger
from transivar_server.modules.acces.routes import NumeroPage, TaillePage
from transivar_server.modules.declarations import etapes, service, tarif
from transivar_server.modules.declarations.modeles import Declaration, Tarif
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.dossiers.routes import Exploitable
from transivar_server.modules.dossiers.service import ouvrir, ouvrir_pour_modifier
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.depot import (
    appliquer,
    charger,
    repondre_page,
    supprimer,
    verifier_version,
)
from transivar_server.noyau.excel import TYPE_EXCEL, ecrire_classeur, lire_envoi

routes = APIRouter()
Declarant = Annotated[Acteur, Depends(exiger(Permission.DECLARATIONS_MODIFIER))]
DOSSIER = "/dossiers/{id_}/declarations"
UNE = DOSSIER + "/{declaration_id}"


def dossier_lisible(id_: UUID, acteur: Lecteur, session: Transaction) -> Dossier:
    return ouvrir(session, acteur, id_)


def dossier_a_declarer(id_: UUID, acteur: Declarant, session: Transaction) -> Dossier:
    return ouvrir_pour_modifier(session, acteur, id_)


Lisible = Annotated[Dossier, Depends(dossier_lisible)]
ADeclarer = Annotated[Dossier, Depends(dossier_a_declarer)]


def declaration_ouverte(
    declaration_id: UUID, version: int, dossier: ADeclarer, session: Transaction
) -> Declaration:
    return service.ouvrir(session, dossier, declaration_id, version)


Ouverte = Annotated[Declaration, Depends(declaration_ouverte)]


@routes.get(DOSSIER, tags=["Déclarations"])
def lister(dossier: Lisible, session: Transaction) -> list[DeclarationLecture]:
    return [service.lecture(session, dossier, d) for d in service.lister(session, dossier)]


@routes.post(DOSSIER, status_code=201, tags=["Déclarations"])
def creer(
    donnees: DeclarationSaisie, dossier: ADeclarer, session: Transaction
) -> DeclarationLecture:
    return service.lecture(session, dossier, service.creer(session, dossier, donnees))


@routes.put(UNE, tags=["Déclarations"])
def modifier(
    donnees: DeclarationSaisie, dossier: ADeclarer, declaration: Ouverte, session: Transaction
) -> DeclarationLecture:
    service.modifier(session, dossier, declaration, donnees)
    return service.lecture(session, dossier, declaration)


@routes.post(UNE + "/reprendre", tags=["Déclarations"])
def reprendre(dossier: ADeclarer, declaration: Ouverte, session: Transaction) -> DeclarationLecture:
    service.reprendre(session, dossier, declaration)
    return service.lecture(session, dossier, declaration)


@routes.put(UNE + "/lignes/{ligne_id}", tags=["Déclarations"])
def modifier_ligne(
    ligne_id: UUID,
    version_ligne: int,
    donnees: LigneSaisie,
    dossier: ADeclarer,
    declaration: Ouverte,
    session: Transaction,
) -> DeclarationLecture:
    service.modifier_ligne(session, declaration, ligne_id, version_ligne, donnees)
    return service.lecture(session, dossier, declaration)


@routes.post(UNE + "/calculer", tags=["Déclarations"])
def calculer(dossier: ADeclarer, declaration: Ouverte, session: Transaction) -> DeclarationLecture:
    service.lancer_calcul(session, dossier, declaration)
    return service.lecture(session, dossier, declaration)


@routes.post(UNE + "/valider", tags=["Déclarations"])
def valider(
    demande: ValidationCalcul, dossier: ADeclarer, declaration: Ouverte, session: Transaction
) -> DeclarationLecture:
    service.valider_calcul(session, dossier, declaration, demande)
    return service.lecture(session, dossier, declaration)


@routes.post(UNE + "/statut", tags=["Déclarations"])
def changer_statut(
    demande: ChangementDeclaration, dossier: ADeclarer, declaration: Ouverte, session: Transaction
) -> DeclarationLecture:
    service.changer_statut(session, dossier, declaration, demande)
    return service.lecture(session, dossier, declaration)


@routes.get("/dossiers/{id_}/etapes", tags=["Étapes"])
def lister_etapes(dossier: Lisible, session: Transaction) -> list[EtapeLecture]:
    return etapes.lister(session, dossier)


@routes.put("/dossiers/{id_}/etapes/{code}", tags=["Étapes"])
def cocher(
    code: str, donnees: EtapeFaite, dossier: Exploitable, session: Transaction
) -> list[EtapeLecture]:
    etapes.cocher(session, dossier, code, donnees)
    return etapes.lister(session, dossier)


@routes.delete("/dossiers/{id_}/etapes/{code}", tags=["Étapes"])
def decocher(code: str, dossier: Exploitable, session: Transaction) -> list[EtapeLecture]:
    etapes.decocher(session, dossier, code)
    return etapes.lister(session, dossier)


@routes.get("/tarif", tags=["Tarif"])
def lister_tarif(
    _: Lecteur,
    session: Transaction,
    q: Annotated[str, Query(max_length=100)] = "",
    page: NumeroPage = 1,
    taille: TaillePage = 50,
) -> Page[TarifLecture]:
    return repondre_page(session, tarif.chercher(q), TarifLecture, page, taille)


@routes.get("/tarif/modele", tags=["Tarif"])
def modele(_: Declarant) -> Response:
    exemple = ["52081100", "Exemple de libellé", "", "0", "0", "19", "non", "non"]
    octets = ecrire_classeur("Tarif", list(tarif.COLONNES), [exemple])
    return Response(octets, media_type=TYPE_EXCEL)


@routes.post("/tarif/import", tags=["Tarif"])
def importer(
    fichier: UploadFile, _: Declarant, session: Transaction, simulation: bool = True
) -> ResultatImport:
    return tarif.importer(session, lire_envoi(fichier), simulation)


@routes.post("/tarif", status_code=201, tags=["Tarif"])
def creer_tarif(donnees: TarifSaisie, _: Declarant, session: Transaction) -> TarifLecture:
    nouveau = Tarif(**donnees.model_dump())
    session.add(nouveau)
    session.flush()
    return TarifLecture.model_validate(nouveau)


@routes.put("/tarif/{id_}", tags=["Tarif"])
def modifier_tarif(
    id_: UUID, version: int, donnees: TarifSaisie, _: Declarant, session: Transaction
) -> TarifLecture:
    existant = charger(session, Tarif, id_)
    verifier_version(existant, version)
    appliquer(existant, donnees)
    session.flush()
    return TarifLecture.model_validate(existant)


@routes.delete("/tarif/{id_}", status_code=204, tags=["Tarif"])
def effacer_tarif(id_: UUID, version: int, _: Declarant, session: Transaction) -> None:
    supprimer(charger(session, Tarif, id_), version)
