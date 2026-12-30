"""Opérations communes à toutes les tables métier."""

from typing import Any, ClassVar
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import ColumnElement, Select, and_, event, func, inspect, select
from sqlalchemy.orm import Mapped, Session, mapped_column, object_session
from sqlalchemy.orm.attributes import InstrumentedAttribute
from sqlalchemy.orm.exc import StaleDataError
from transivar_shared.commun import Lecture, Page, normaliser
from transivar_shared.erreurs import CodeErreur, DetailErreur

from transivar_server.noyau.erreurs import ErreurMetier
from transivar_server.noyau.modeles import Base, EntiteSynchronisee, maintenant


def introuvable() -> ErreurMetier:
    return ErreurMetier("Cet élément n'existe pas.", CodeErreur.INTROUVABLE, 404)


def refus(message: str, details: list[str] | None = None) -> ErreurMetier:
    return ErreurMetier(
        message,
        CodeErreur.REGLE_METIER,
        409,
        [DetailErreur(champ="", message=d) for d in details or []],
    )


def champ_refuse(champ: str, message: str) -> ErreurMetier:
    return ErreurMetier(
        message, CodeErreur.VALIDATION, 422, [DetailErreur(champ=champ, message=message)]
    )


def charger[T: EntiteSynchronisee](session: Session, modele: type[T], id_: UUID) -> T:
    entite = session.get(modele, id_)
    if entite is None or entite.supprime_le is not None:
        raise introuvable()
    return entite


def verifier_version(entite: EntiteSynchronisee, version: int) -> None:
    if entite.version != version:
        raise StaleDataError("version dépassée")


def appliquer(entite: Any, donnees: BaseModel, *, sauf: set[str] | None = None) -> None:
    for champ, valeur in donnees.model_dump(exclude=sauf).items():
        if getattr(entite, champ) != valeur:
            setattr(entite, champ, valeur)


def _est_utilise(entite: EntiteSynchronisee) -> bool:
    """Cherche une ligne active d'une autre table qui désigne cet élément."""
    session = object_session(entite)
    assert session is not None  # noqa: S101
    table = inspect(entite).mapper.local_table
    for autre in Base.metadata.sorted_tables:
        if "supprime_le" not in autre.c:
            continue
        for lien in autre.foreign_keys:
            if lien.column.table is table and session.scalar(
                select(autre.c.id)
                .where(lien.parent == entite.id, autre.c.supprime_le.is_(None))
                .limit(1)
            ):
                return True
    return False


def supprimer(entite: EntiteSynchronisee, version: int) -> None:
    verifier_version(entite, version)
    if _est_utilise(entite):
        raise refus("Cet élément est encore utilisé : il ne peut pas être supprimé.")
    entite.supprime_le = maintenant()


def paginer[T](session: Session, requete: Select[T], page: int, taille: int) -> tuple[list[T], int]:
    total = session.scalar(select(func.count()).select_from(requete.order_by(None).subquery()))
    elements = session.scalars(requete.limit(taille).offset((page - 1) * taille)).all()
    return list(elements), total or 0


def repondre_page[L: Lecture](
    session: Session, requete: Select[Any], lecture: type[L], page: int, taille: int
) -> Page[L]:
    elements, total = paginer(session, requete, page, taille)
    return Page(
        elements=[lecture.model_validate(e) for e in elements],
        total=total,
        page=page,
        taille=taille,
    )


def contient(colonne: InstrumentedAttribute[str], saisie: str) -> ColumnElement[bool]:
    """Chaque mot saisi doit apparaître, dans n'importe quel ordre."""
    return and_(
        True, *(colonne.contains(mot, autoescape=True) for mot in normaliser(saisie).split())
    )


class Recherchable:
    """Tient à jour une colonne de recherche à partir des champs choisis."""

    CHAMPS_RECHERCHE: ClassVar[tuple[str, ...]] = ()
    recherche: Mapped[str] = mapped_column(default="")


@event.listens_for(Recherchable, "before_insert", propagate=True)
@event.listens_for(Recherchable, "before_update", propagate=True)
def _indexer(_: Any, __: Any, cible: Recherchable) -> None:
    valeurs = (getattr(cible, champ) for champ in cible.CHAMPS_RECHERCHE)
    cible.recherche = normaliser(" ".join(str(v) for v in valeurs if v))
