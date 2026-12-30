"""Numérote chaque dossier et chaque tiers modifié, quel que soit le module."""

from uuid import UUID

from sqlalchemy import event, literal, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, UOWTransaction

from transivar_server.modules.declarations.modeles import Declaration
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.synchronisation.modeles import NUMERO, Changement
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.audit import VERROU_AUDIT
from transivar_server.noyau.modeles import PieceComptable, maintenant

DOSSIER, TIERS, DECLARATION = "dossier", "tiers", "declaration"


@event.listens_for(Session, "after_flush")
def _relever(session: Session, _: UOWTransaction) -> None:
    for objet in (*session.new, *session.dirty):
        if isinstance(objet, PieceComptable):
            continue
        candidats = {
            TIERS: objet.id if isinstance(objet, Tiers) else None,
            DOSSIER: objet.id if isinstance(objet, Dossier) else getattr(objet, "dossier_id", None),
            DECLARATION: getattr(objet, "declaration_id", None),
        }
        for cle, id_ in candidats.items():
            if isinstance(id_, UUID):
                session.info.setdefault("changements", {}).setdefault(cle, set()).add(id_)


@event.listens_for(Session, "before_commit")
def _numeroter(session: Session) -> None:
    session.flush()
    changements = session.info.pop("changements", None)
    if not changements:
        return
    dossiers = changements.get(DOSSIER, set())
    if declarations := changements.get(DECLARATION):
        requete = select(Declaration.dossier_id).where(Declaration.id.in_(declarations))
        dossiers |= set(session.scalars(requete))
    # Verrou gardé jusqu'à la validation : un poste ne peut pas voir un numéro
    # avant un numéro plus petit, donc il ne manque aucun changement.
    session.execute(text("SELECT pg_advisory_xact_lock(:v)"), {"v": VERROU_AUDIT})
    for objet, modele, agence, ids in (
        (DOSSIER, Dossier, Dossier.agence_id, dossiers),
        (TIERS, Tiers, literal(None), changements.get(TIERS, set())),
    ):
        if not ids:
            continue
        source = select(
            literal(objet), modele.id, agence, NUMERO.next_value(), literal(maintenant())
        ).where(modele.id.in_(ids))
        ajout = insert(Changement).from_select(
            ["objet", "objet_id", "agence_id", "numero", "date"], source
        )
        session.execute(
            ajout.on_conflict_do_update(
                index_elements=[Changement.objet, Changement.objet_id],
                set_={"numero": ajout.excluded.numero, "date": ajout.excluded.date},
            )
        )


@event.listens_for(Session, "after_rollback")
def _oublier(session: Session) -> None:
    session.info.pop("changements", None)
