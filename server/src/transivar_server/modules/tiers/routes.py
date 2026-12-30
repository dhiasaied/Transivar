"""Routes des clients, fournisseurs et transporteurs."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, UploadFile
from transivar_shared.acces import Permission
from transivar_shared.commun import Page
from transivar_shared.tiers import GenreTiers, ResultatImport, TiersLecture, TiersSaisie

from transivar_server.modules.acces.autorisation import Acteur, Lecteur, exiger
from transivar_server.modules.acces.routes import NumeroPage, TaillePage
from transivar_server.modules.tiers import service
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.depot import charger, paginer, supprimer, verifier_version
from transivar_server.noyau.excel import TYPE_EXCEL, ecrire_classeur, lire_envoi

routes = APIRouter(prefix="/tiers", tags=["Tiers"])
Editeur = Annotated[Acteur, Depends(exiger(Permission.TIERS_MODIFIER))]


def _lecture(tiers: Tiers, acteur: Acteur) -> TiersLecture:
    return service.lecture(tiers, acteur.peut(Permission.BANQUE_LIRE))


@routes.get("")
def lister(
    acteur: Lecteur,
    session: Transaction,
    q: Annotated[str, Query(max_length=100)] = "",
    genre: GenreTiers | None = None,
    pays: Annotated[str | None, Query(max_length=2)] = None,
    page: NumeroPage = 1,
    taille: TaillePage = 50,
) -> Page[TiersLecture]:
    elements, total = paginer(session, service.chercher(q, genre, pays), page, taille)
    return Page(
        elements=[_lecture(t, acteur) for t in elements], total=total, page=page, taille=taille
    )


@routes.get("/modele")
def modele(_: Editeur) -> Response:
    exemple = [
        "Société Exemple",
        "oui",
        "non",
        "non",
        "TN",
        "1234567A/A/M/000",
        "oui",
        "",
        "",
        "12 rue de l'Exemple",
        "1000",
        "Tunis",
        "71 000 000",
        "contact@exemple.tn",
    ]
    return Response(
        ecrire_classeur("Tiers", list(service.COLONNES), [exemple]), media_type=TYPE_EXCEL
    )


@routes.post("/import")
def importer(
    fichier: UploadFile, _: Editeur, session: Transaction, simulation: bool = True
) -> ResultatImport:
    return service.importer(session, lire_envoi(fichier), simulation)


@routes.get("/{id_}")
def lire(id_: UUID, acteur: Lecteur, session: Transaction) -> TiersLecture:
    return _lecture(charger(session, Tiers, id_), acteur)


@routes.post("", status_code=201)
def creer(donnees: TiersSaisie, acteur: Editeur, session: Transaction) -> TiersLecture:
    return _lecture(service.enregistrer(session, Tiers(), donnees), acteur)


@routes.put("/{id_}")
def modifier(
    id_: UUID, version: int, donnees: TiersSaisie, acteur: Editeur, session: Transaction
) -> TiersLecture:
    tiers = charger(session, Tiers, id_)
    verifier_version(tiers, version)
    return _lecture(service.enregistrer(session, tiers, donnees), acteur)


@routes.delete("/{id_}", status_code=204)
def effacer(id_: UUID, version: int, _: Editeur, session: Transaction) -> None:
    supprimer(charger(session, Tiers, id_), version)
