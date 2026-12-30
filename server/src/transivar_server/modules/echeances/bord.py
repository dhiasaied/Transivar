"""Chiffres du tableau de bord."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import ColumnElement, Numeric, Subquery, cast, func, literal, select
from sqlalchemy.dialects.postgresql import array, distinct_on
from sqlalchemy.orm import Session, aliased
from transivar_shared.declarations import StatutDeclaration
from transivar_shared.dossiers import Sens, StatutDossier
from transivar_shared.echeances import Arrivee, Gravite, Mois, Origine, Somme, TableauBord

from transivar_server.modules.acces.autorisation import Acteur
from transivar_server.modules.declarations.modeles import Calcul, Declaration, Historique
from transivar_server.modules.documents.service import manques
from transivar_server.modules.dossiers.modeles import Dossier, Expedition
from transivar_server.modules.echeances.calcul import OUVERTS, ajouter_mois
from transivar_server.modules.echeances.service import chercher, compter, lectures
from transivar_server.modules.risques import service as risques

TERMINEES = (
    StatutDeclaration.BROUILLON,
    StatutDeclaration.ENLEVEE,
    StatutDeclaration.ANNULEE,
)


def _minuit(jour: date) -> datetime:
    return datetime.combine(jour, time.min).astimezone()


def derniers_calculs() -> Subquery:
    """Dernier calcul validé de chaque déclaration : celui qui a servi au dépôt."""
    return (
        select(Calcul.declaration_id, Calcul.resultat)
        .where(Calcul.valide_le.is_not(None))
        .ext(distinct_on(Calcul.declaration_id))
        .order_by(Calcul.declaration_id, Calcul.numero.desc())
        .subquery()
    )


def _mois(session: Session, filtre: list[ColumnElement[bool]], courant: date) -> list[Mois]:
    debuts = [ajouter_mois(courant, i) for i in range(-11, 1)]
    rang = func.width_bucket(Dossier.cree_le, array([literal(_minuit(d)) for d in debuts]))
    comptes: dict[tuple[int, Sens], int] = {}
    lignes = session.execute(
        select(rang, Dossier.sens, func.count())
        .where(*filtre, Dossier.cree_le >= _minuit(debuts[0]))
        .group_by(rang, Dossier.sens)
    )
    for numero, sens, nombre in lignes:
        comptes[numero, sens] = nombre
    return [
        Mois(
            debut=debut,
            imports=comptes.get((i, Sens.IMPORT), 0),
            exports=comptes.get((i, Sens.EXPORT), 0),
        )
        for i, debut in enumerate(debuts, start=1)
    ]


def _arrivees(
    session: Session, filtre: list[ColumnElement[bool]], jour: date, nombre: int = 6
) -> list[Arrivee]:
    lignes = session.execute(
        select(Expedition, Dossier)
        .join(Dossier, Dossier.id == Expedition.dossier_id)
        .where(
            *filtre,
            Dossier.sens == Sens.IMPORT,
            Dossier.statut.in_(OUVERTS),
            Expedition.supprime_le.is_(None),
            Expedition.arrivee_reelle.is_(None),
            Expedition.arrivee_prevue.between(jour, jour + timedelta(days=14)),
        )
        .order_by(Expedition.arrivee_prevue, Expedition.id)
        .limit(nombre)
    )
    return [
        Arrivee(
            dossier_id=dossier.id,
            dossier_numero=dossier.numero,
            client=dossier.client.raison_sociale,
            lieu=voyage.lieu_arrivee,
            date_prevue=voyage.arrivee_prevue,
            pieces_manquantes=len(manques(session, dossier, avant_depot=True)),
        )
        for voyage, dossier in lignes
    ]


def _frais_conteneurs(session: Session, acteur: Acteur, agence_id: UUID | None) -> list[Somme]:
    """Frais en cours, estimés à ce jour, des conteneurs non restitués."""
    requete = chercher(
        acteur, gravites=[Gravite.DEPASSEE], origine=Origine.CONTENEUR, agence_id=agence_id
    )
    totaux: dict[str, Decimal] = defaultdict(Decimal)
    for echeance in lectures(session, session.scalars(requete).all()):
        if echeance.montant and echeance.devise:
            totaux[echeance.devise] += echeance.montant
    return [Somme(devise=d, montant=m) for d, m in sorted(totaux.items())]


def tableau(session: Session, acteur: Acteur, agence_id: UUID | None = None) -> TableauBord:
    jour = date.today()
    courant = jour.replace(day=1)
    filtre = [Dossier.supprime_le.is_(None), acteur.filtre_agences(Dossier.agence_id)]
    if agence_id:
        filtre.append(Dossier.agence_id == agence_id)

    statuts = session.execute(
        select(Dossier.statut, func.count()).where(*filtre).group_by(Dossier.statut)
    )
    # Un dossier clôturé ne change plus : sa dernière modification est sa clôture.
    clotures = session.scalar(
        select(func.count())
        .select_from(Dossier)
        .where(
            *filtre,
            Dossier.statut == StatutDossier.CLOTURE,
            Dossier.modifie_le >= _minuit(courant),
        )
    )
    declarations = {
        statut: nombre
        for statut, nombre in session.execute(
            select(Declaration.statut, func.count())
            .join(Dossier, Dossier.id == Declaration.dossier_id)
            .where(*filtre, Declaration.supprime_le.is_(None))
            .group_by(Declaration.statut)
        )
    }
    calculs = derniers_calculs()
    depot, bae = aliased(Historique), aliased(Historique)
    droits = session.scalar(
        select(func.sum(cast(calculs.c.resultat["total"].astext, Numeric)))
        .join(Declaration, Declaration.id == calculs.c.declaration_id)
        .join(Dossier, Dossier.id == Declaration.dossier_id)
        .join(depot, depot.declaration_id == Declaration.id)
        .where(
            *filtre,
            Declaration.statut != StatutDeclaration.ANNULEE,
            depot.statut == StatutDeclaration.DEPOSEE,
            depot.date_effet >= courant,
        )
    )
    delai = session.scalar(
        select(func.avg(bae.date_effet - depot.date_effet))
        .select_from(depot)
        .join(bae, bae.declaration_id == depot.declaration_id)
        .join(Declaration, Declaration.id == depot.declaration_id)
        .join(Dossier, Dossier.id == Declaration.dossier_id)
        .where(
            *filtre,
            depot.statut == StatutDeclaration.DEPOSEE,
            bae.statut == StatutDeclaration.BAE,
            bae.date_effet >= jour - timedelta(days=90),
        )
    )
    mois = _mois(session, filtre, courant)
    urgentes = chercher(
        acteur, gravites=[Gravite.DEPASSEE, Gravite.PROCHE], agence_id=agence_id
    ).limit(8)
    a_risque = risques.chercher(acteur, agence_id=agence_id).limit(5)
    return TableauBord(
        alertes=compter(session, acteur, agence_id),
        statuts={s: 0 for s in StatutDossier} | {s: n for s, n in statuts},
        ouverts_ce_mois=mois[-1].imports + mois[-1].exports,
        clotures_ce_mois=clotures or 0,
        declarations_en_cours=sum(n for s, n in declarations.items() if s not in TERMINEES),
        litiges=declarations.get(StatutDeclaration.LITIGE, 0),
        droits_du_mois=droits or Decimal(0),
        delai_moyen=round(delai, 1) if delai is not None else None,
        frais_conteneurs=_frais_conteneurs(session, acteur, agence_id),
        mois=mois,
        urgences=lectures(session, session.scalars(urgentes).all()),
        arrivees=_arrivees(session, filtre, jour),
        risques=risques.compter(session, acteur, agence_id),
        a_risque=risques.lectures(session.scalars(a_risque).all()),
    )
