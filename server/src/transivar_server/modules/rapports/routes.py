"""Routes des rapports. Chaque édition est inscrite au journal d'audit."""

import re
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Response
from sqlalchemy.orm import Session
from transivar_shared.echeances import Format, NomRapport

from transivar_server.modules.acces.autorisation import Lecteur
from transivar_server.modules.declarations.routes import Lisible
from transivar_server.modules.declarations.service import trouver as trouver_declaration
from transivar_server.modules.rapports import pdf, tableur
from transivar_server.modules.rapports.fiches import detail_declaration, fiche_dossier
from transivar_server.modules.rapports.listes import Demande, Filtres, etablir
from transivar_server.modules.rapports.modele import Rapport
from transivar_server.noyau.audit import Auteur, noter
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.depot import champ_refuse
from transivar_server.noyau.excel import TYPE_EXCEL

routes = APIRouter(tags=["Rapports"])
TYPES = {Format.PDF: "application/pdf", Format.EXCEL: TYPE_EXCEL}
# Au-delà, l'édition dépasserait le délai d'attente du poste.
MAXIMUMS = {Format.PDF: 2_000, Format.EXCEL: 20_000}


def _auteur(session: Session) -> str:
    auteur: Auteur = session.info.get("auteur", Auteur())
    return auteur.nom


def repondre(contenu: bytes, format_: Format, nom: str) -> Response:
    fichier = re.sub(r"[^A-Za-z0-9-]+", "-", nom)
    return Response(
        contenu,
        media_type=TYPES[format_],
        headers={
            "Content-Disposition": f'attachment; filename="{fichier}.{format_}"',
            "Cache-Control": "no-store",
        },
    )


def _fiche(session: Session, rapport: Rapport, table: str, id_: UUID, nom: str) -> Response:
    noter(session, "export", table, id_, apres={"rapport": rapport.titre})
    contenu = pdf.composer(rapport, _auteur(session), paysage=False)
    return repondre(contenu, Format.PDF, nom)


@routes.get("/rapports/{nom}", response_class=Response)
def editer(
    nom: NomRapport,
    acteur: Lecteur,
    session: Transaction,
    format: Format = Format.PDF,
    du: date | None = None,
    au: date | None = None,
    agence_id: UUID | None = None,
    client_id: UUID | None = None,
) -> Response:
    if du and au and du > au:
        raise champ_refuse("au", "La fin de la période précède son début.")
    filtres = Filtres(du, au, agence_id, client_id)
    rapport = etablir(Demande(session, acteur, filtres, MAXIMUMS[format]), nom)
    noter(
        session,
        "export",
        "rapport",
        apres={"rapport": nom, "format": format}
        | {c: v for c, v in vars(filtres).items() if v is not None},
    )
    auteur = _auteur(session)
    composer = pdf.composer if format is Format.PDF else tableur.composer
    return repondre(composer(rapport, auteur), format, f"Transivar-{nom}-{date.today()}")


@routes.get("/dossiers/{id_}/fiche", response_class=Response)
def fiche(dossier: Lisible, session: Transaction) -> Response:
    rapport = fiche_dossier(session, dossier)
    return _fiche(session, rapport, "dossier", dossier.id, f"Dossier-{dossier.numero}")


@routes.get("/dossiers/{id_}/declarations/{declaration_id}/detail", response_class=Response)
def detail(declaration_id: UUID, dossier: Lisible, session: Transaction) -> Response:
    declaration = trouver_declaration(session, dossier, declaration_id)
    rapport = detail_declaration(session, dossier, declaration)
    nom = f"Droits-et-taxes-{dossier.numero}"
    return _fiche(session, rapport, "declaration", declaration.id, nom)
