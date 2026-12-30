"""Enregistrement et recherche des évaluations."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.orm import Session, contains_eager
from transivar_shared.risques import (
    SCORE_MAX,
    CompteRisques,
    FacteurLecture,
    Niveau,
    RisqueDossier,
    RisqueLecture,
)

from transivar_server.modules.acces.autorisation import Acteur
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.echeances.calcul import APRES_CALCUL, OUVERTS, Attendue, Reperes
from transivar_server.modules.risques.calcul import evaluer
from transivar_server.modules.risques.modeles import EvaluationRisque, FacteurRisque
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.depot import contient
from transivar_server.noyau.modeles import maintenant


def enregistrer(
    session: Session, dossier: Dossier, reperes: Reperes, attendues: Sequence[Attendue]
) -> None:
    """Remplace l'évaluation si son résultat change, et seulement dans ce cas."""
    facteurs = {f.code: f for f in evaluer(session, dossier, reperes, attendues)}
    score = min(SCORE_MAX, sum(f.poids for f in facteurs.values()))
    evaluation = session.get(EvaluationRisque, dossier.id)
    if evaluation is None:
        evaluation = EvaluationRisque(dossier_id=dossier.id, score=score, facteurs=[])
        session.add(evaluation)
    anciens = {f.code: f for f in evaluation.facteurs}
    if {c: (f.poids, f.cause, f.action) for c, f in anciens.items()} == {
        c: (f.poids, f.cause, f.action) for c, f in facteurs.items()
    }:
        return
    evaluation.score, evaluation.modifie_le = score, maintenant()
    for code, ancien in anciens.items():
        if code not in facteurs:
            evaluation.facteurs.remove(ancien)
    for code, facteur in facteurs.items():
        if code not in anciens:
            evaluation.facteurs.append(FacteurRisque(**vars(facteur)))
            continue
        for champ, valeur in vars(facteur).items():
            setattr(anciens[code], champ, valeur)


APRES_CALCUL.append(enregistrer)


def _facteurs(evaluation: EvaluationRisque) -> list[FacteurLecture]:
    return [
        FacteurLecture.model_validate(f)
        for f in sorted(evaluation.facteurs, key=lambda f: (-f.poids, f.code))
    ]


def du_dossier(session: Session, dossier: Dossier) -> RisqueLecture | None:
    """Vide tant que le dossier n'a pas été évalué."""
    evaluation = session.get(EvaluationRisque, dossier.id)
    if evaluation is None:
        return None
    return RisqueLecture(score=evaluation.score, facteurs=_facteurs(evaluation))


def _visibles(acteur: Acteur, agence_id: UUID | None) -> list[ColumnElement[bool]]:
    filtres = [
        EvaluationRisque.score > 0,
        Dossier.supprime_le.is_(None),
        Dossier.statut.in_(OUVERTS),
        acteur.filtre_agences(Dossier.agence_id),
    ]
    return [*filtres, Dossier.agence_id == agence_id] if agence_id else filtres


def chercher(
    acteur: Acteur, q: str = "", niveau: Niveau | None = None, agence_id: UUID | None = None
) -> Select[EvaluationRisque]:
    """Dossiers ouverts à risque, le score le plus haut d'abord."""
    requete = (
        select(EvaluationRisque)
        .join(Dossier, Dossier.id == EvaluationRisque.dossier_id)
        .where(*_visibles(acteur, agence_id))
        .options(contains_eager(EvaluationRisque.dossier).selectinload(Dossier.client))
        .order_by(EvaluationRisque.score.desc(), Dossier.cree_le, Dossier.id)
    )
    if niveau:
        requete = requete.where(EvaluationRisque.score.between(*niveau.bornes))
    if q.strip():
        clients = select(Tiers.id).where(contient(Tiers.recherche, q))
        requete = requete.where(or_(contient(Dossier.recherche, q), Dossier.client_id.in_(clients)))
    return requete


def lectures(evaluations: Sequence[EvaluationRisque]) -> list[RisqueDossier]:
    return [
        RisqueDossier(
            dossier_id=e.dossier_id,
            dossier_numero=e.dossier.numero,
            client=e.dossier.client.raison_sociale,
            score=e.score,
            facteurs=_facteurs(e),
        )
        for e in evaluations
    ]


def compter(session: Session, acteur: Acteur, agence_id: UUID | None = None) -> CompteRisques:
    def nombre(niveau: Niveau) -> ColumnElement[int]:
        return func.count().filter(EvaluationRisque.score.between(*niveau.bornes))

    eleves, moyens, faibles = session.execute(
        select(nombre(Niveau.ELEVE), nombre(Niveau.MOYEN), nombre(Niveau.FAIBLE))
        .select_from(EvaluationRisque)
        .join(Dossier, Dossier.id == EvaluationRisque.dossier_id)
        .where(*_visibles(acteur, agence_id))
    ).one()
    return CompteRisques(eleves=eleves, moyens=moyens, faibles=faibles)
