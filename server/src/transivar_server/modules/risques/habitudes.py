"""Durée habituelle de chaque état d'une déclaration, tirée des dossiers passés."""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from transivar_shared.declarations import StatutDeclaration
from transivar_shared.risques import PASSAGES_MINIMUM

from transivar_server.modules.declarations.modeles import Historique
from transivar_server.noyau.modeles import maintenant

PERIODE = timedelta(days=365)


def durees_habituelles(session: Session) -> dict[StatutDeclaration, float]:
    """Médiane en jours, toutes agences confondues ; un état trop peu connu est absent."""
    connues: dict[StatutDeclaration, float] | None = session.info.get("durees_habituelles")
    if connues is not None:
        return connues
    suivante = func.lead(Historique.date_effet).over(
        partition_by=Historique.declaration_id,
        order_by=(Historique.enregistre_le, Historique.id),
    )
    passages = (
        select(Historique.statut, (suivante - Historique.date_effet).label("jours"))
        .where(Historique.enregistre_le >= maintenant() - PERIODE)
        .subquery()
    )
    lignes = session.execute(
        select(passages.c.statut, func.percentile_cont(0.5).within_group(passages.c.jours))
        .where(passages.c.jours >= 0)
        .group_by(passages.c.statut)
        .having(func.count() >= PASSAGES_MINIMUM)
    )
    # Gardé le temps de la session : un lot de dossiers ne refait pas ce calcul.
    resultat = {statut: float(mediane) for statut, mediane in lignes}
    session.info["durees_habituelles"] = resultat
    return resultat
