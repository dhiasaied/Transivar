"""Routes des règles douanières."""

from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import select
from transivar_shared.regles import DuplicationJeu, JeuLecture, JeuResume, JeuSaisie

from transivar_server.modules.acces.autorisation import Administrateur, Lecteur
from transivar_server.modules.regles import service
from transivar_server.modules.regles.modeles import JeuRegles
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.depot import charger, supprimer, verifier_version

routes = APIRouter(prefix="/regles", tags=["Règles"])


@routes.get("")
def lister(_: Lecteur, session: Transaction) -> list[JeuResume]:
    requete = select(JeuRegles).where(JeuRegles.supprime_le.is_(None))
    jeux = session.scalars(requete.order_by(JeuRegles.pays, JeuRegles.numero.desc()))
    return [JeuResume.model_validate(j) for j in jeux]


@routes.get("/applicables")
def applicables(_: Lecteur, session: Transaction) -> JeuLecture | None:
    jeu = service.jeu_applicable(session)
    return JeuLecture.model_validate(jeu) if jeu else None


@routes.get("/{id_}")
def lire(id_: UUID, _: Lecteur, session: Transaction) -> JeuLecture:
    return JeuLecture.model_validate(charger(session, JeuRegles, id_))


@routes.post("/{id_}/dupliquer", status_code=201)
def dupliquer(
    id_: UUID, donnees: DuplicationJeu, _: Administrateur, session: Transaction
) -> JeuLecture:
    origine = charger(session, JeuRegles, id_)
    return JeuLecture.model_validate(service.dupliquer(session, origine, donnees))


@routes.put("/{id_}")
def modifier(
    id_: UUID, version: int, donnees: JeuSaisie, _: Administrateur, session: Transaction
) -> JeuLecture:
    jeu = charger(session, JeuRegles, id_)
    verifier_version(jeu, version)
    service.modifier(session, jeu, donnees)
    return JeuLecture.model_validate(jeu)


@routes.post("/{id_}/publier")
def publier(id_: UUID, version: int, _: Administrateur, session: Transaction) -> JeuLecture:
    jeu = charger(session, JeuRegles, id_)
    verifier_version(jeu, version)
    service.publier(session, jeu)
    return JeuLecture.model_validate(jeu)


@routes.delete("/{id_}", status_code=204)
def effacer(id_: UUID, version: int, _: Administrateur, session: Transaction) -> None:
    jeu = charger(session, JeuRegles, id_)
    service.exiger_brouillon(jeu)
    supprimer(jeu, version)
