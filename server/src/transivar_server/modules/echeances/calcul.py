"""Échéances calculées d'un dossier, tenues à jour après chaque modification."""

import calendar
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, event, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, UOWTransaction
from transivar_shared.declarations import StatutDeclaration, TypeDeclaration
from transivar_shared.dossiers import StatutDossier
from transivar_shared.echeances import NatureFrais, Origine
from transivar_shared.regles import Delai, Repere, Unite, applicables

from transivar_server.modules.declarations import etapes
from transivar_server.modules.declarations.service import lister as lister_declarations
from transivar_server.modules.documents.service import lister as lister_documents
from transivar_server.modules.documents.service import manques
from transivar_server.modules.dossiers.modeles import Dossier, Evenement
from transivar_server.modules.echeances.conteneurs import (
    charger_tarifs,
    periodes,
    transporteur_de,
)
from transivar_server.modules.echeances.modeles import CalculEcheances, Echeance, TarifConteneur
from transivar_server.modules.regles.modeles import JeuRegles
from transivar_server.modules.regles.service import contenu_applicable, situer
from transivar_server.modules.risques.modeles import EvaluationRisque, FacteurRisque
from transivar_server.noyau.modeles import PieceComptable, maintenant

VERROU_CALCUL = 7_246_003
OUVERTS = [s for s in StatutDossier if s.modifiable]
RAPPEL_CONTENEUR = 3
RAPPEL_DOCUMENT = 15


@dataclass(frozen=True)
class Attendue:
    code: str
    cle: str
    origine: Origine
    libelle: str
    date_limite: date
    rappel: int
    faite_le: date | None
    source: str | None
    a_verifier: bool = False


def ajouter_mois(jour: date, mois: int) -> date:
    """Même jour du mois, ou dernier jour si ce mois est plus court."""
    annee, rang = divmod(jour.year * 12 + jour.month - 1 + mois, 12)
    dernier = calendar.monthrange(annee, rang + 1)[1]
    return date(annee, rang + 1, min(jour.day, dernier))


def _limite(depart: date, delai: Delai) -> date:
    if delai.unite is Unite.MOIS:
        return ajouter_mois(depart, delai.duree)
    return depart + timedelta(days=delai.duree)


class Reperes:
    """Dates connues d'un dossier. Un départ prend la première, une fin attend la dernière."""

    def __init__(self, session: Session, dossier: Dossier) -> None:
        self._session, self._dossier = session, dossier
        self.documents = lister_documents(session, dossier)
        self._etapes = {e.code: e.fait_le for e in etapes.lister(session, dossier)}
        self.declarations = [
            d
            for d in lister_declarations(session, dossier)
            if d.statut is not StatutDeclaration.ANNULEE
        ]

    def _statuts(self, type_: TypeDeclaration, statut: StatutDeclaration) -> list[date | None]:
        return [
            next((h.date_effet for h in d.historique if h.statut is statut), None)
            for d in self.declarations
            if d.type is type_
        ]

    def dates(self, repere: Repere, code: str | None) -> list[date | None]:
        ddm, s = TypeDeclaration.DDM, StatutDeclaration
        voyages = self._dossier.expeditions
        match repere:
            case Repere.OUVERTURE:
                return [self._dossier.cree_le.astimezone().date()]
            case Repere.DEPART:
                return [e.depart_reel for e in voyages]
            case Repere.ARRIVEE_PREVUE:
                return [e.arrivee_reelle or e.arrivee_prevue for e in voyages]
            case Repere.ARRIVEE:
                return [e.arrivee_reelle for e in voyages]
            case Repere.DEPOT_DAE:
                return self._statuts(TypeDeclaration.DAE, s.DEPOSEE)
            case Repere.DEPOT:
                return self._statuts(ddm, s.DEPOSEE)
            case Repere.PAIEMENT:
                return self._statuts(ddm, s.PAYEE)
            case Repere.BAE:
                return self._statuts(ddm, s.BAE)
            case Repere.ENLEVEMENT:
                return self._statuts(ddm, s.ENLEVEE)
            case Repere.ETAPE:
                return [self._etapes.get(code or "")]
            case Repere.DOCUMENT:
                return [
                    d.date_document or d.cree_le.astimezone().date()
                    for d in self.documents
                    if d.type == code
                ]
            case Repere.PIECES:
                complet = not manques(self._session, self._dossier, avant_depot=True)
                return [date.today() if complet else None]

    def debut(self, repere: Repere, code: str | None = None) -> date | None:
        return min((d for d in self.dates(repere, code) if d), default=None)

    def fin(self, repere: Repere, code: str | None = None) -> date | None:
        dates = self.dates(repere, code)
        connues = [d for d in dates if d]
        if connues and len(connues) == len(dates):
            return max(connues)
        # Une fois la déclaration déposée, il n'y a plus de pièces à réunir pour elle.
        return self.fin(Repere.DEPOT) if repere is Repere.PIECES else None


# Chaque module y ajoute ce qu'il déduit des mêmes données.
APRES_CALCUL: list[Callable[[Session, Dossier, Reperes, Sequence[Attendue]], None]] = []


def _regles(session: Session, dossier: Dossier, reperes: Reperes) -> list[Attendue]:
    attendues = []
    for delai in applicables(contenu_applicable(session).delais, situer(dossier)):
        depart = reperes.debut(delai.depart, delai.depart_code)
        if depart is None:
            continue
        attendues.append(
            Attendue(
                code=delai.code,
                cle="",
                origine=Origine.REGLE,
                libelle=delai.libelle,
                date_limite=_limite(depart, delai),
                rappel=delai.rappel,
                faite_le=reperes.fin(delai.fin, delai.fin_code),
                source=delai.source,
                a_verifier=delai.a_verifier,
            )
        )
    return attendues


def _conteneurs(session: Session, dossier: Dossier) -> list[Attendue]:
    voyages = dossier.expeditions
    tarifs = charger_tarifs(session, {e.transporteur_id for e in voyages if e.transporteur_id})
    attendues = []
    for conteneur in dossier.conteneurs:
        for p in periodes(conteneur, transporteur_de(conteneur, voyages), tarifs):
            sortie = p.nature is NatureFrais.SURESTARIES
            action = "Sortir du port" if sortie else "Restituer"
            attendues.append(
                Attendue(
                    code=p.nature.value.upper(),
                    cle=str(conteneur.id),
                    origine=Origine.CONTENEUR,
                    libelle=f"{action} le conteneur {conteneur.numero}",
                    date_limite=p.dernier_jour_franc,
                    rappel=RAPPEL_CONTENEUR,
                    faite_le=p.fin,
                    source="Tarif du transporteur" if p.tarif else "Franchise du conteneur",
                )
            )
    return attendues


def _documents(reperes: Reperes) -> list[Attendue]:
    depot = reperes.fin(Repere.DEPOT)
    attendues = []
    for document in reperes.documents:
        limite = document.expire_le
        if limite is None:
            continue
        remplacants = [
            d.cree_le.astimezone().date()
            for d in reperes.documents
            if d.type == document.type
            and d.id != document.id
            and (d.expire_le is None or d.expire_le > limite)
        ]
        attendues.append(
            Attendue(
                code="VALIDITE_DOCUMENT",
                cle=str(document.id),
                origine=Origine.DOCUMENT,
                libelle=f"Fin de validité : {document.libelle}"[:200],
                date_limite=limite,
                rappel=RAPPEL_DOCUMENT,
                faite_le=min(remplacants, default=depot),
                source=None,
            )
        )
    return attendues


def recalculer(session: Session, dossier: Dossier) -> None:
    """Met les échéances calculées en accord avec le dossier. Ne touche pas aux saisies."""
    session.expire(dossier)
    reperes = Reperes(session, dossier)
    attendues = [
        *_regles(session, dossier, reperes),
        *_conteneurs(session, dossier),
        *_documents(reperes),
    ]
    requete = select(Echeance).where(Echeance.dossier_id == dossier.id, Echeance.code.is_not(None))
    existantes = {(e.code, e.cle): e for e in session.scalars(requete)}
    for attendue in attendues:
        echeance = existantes.pop((attendue.code, attendue.cle), None)
        if echeance is None:
            echeance = Echeance(dossier_id=dossier.id)
            session.add(echeance)
        valeurs = vars(attendue) | {"supprime_le": None}
        if attendue.faite_le and echeance.faite_le and not echeance.supprime_le:
            # « Pièces réunies » n'a pas de date propre : on garde celle du premier constat.
            valeurs["faite_le"] = min(attendue.faite_le, echeance.faite_le)
        _appliquer(echeance, valeurs)
    for echeance in existantes.values():
        if echeance.supprime_le is None:
            echeance.supprime_le = maintenant()
    session.execute(
        insert(CalculEcheances)
        .values(dossier_id=dossier.id, calcule_le=maintenant())
        .on_conflict_do_update(
            index_elements=[CalculEcheances.dossier_id], set_={"calcule_le": maintenant()}
        )
    )
    for suite in APRES_CALCUL:
        suite(session, dossier, reperes, attendues)
    session.flush()


def _appliquer(echeance: Echeance, valeurs: dict[str, Any]) -> None:
    for champ, valeur in valeurs.items():
        if getattr(echeance, champ) != valeur:
            setattr(echeance, champ, valeur)


@event.listens_for(Session, "after_flush")
def _relever(session: Session, _: UOWTransaction) -> None:
    """Retient les dossiers dont un élément vient de changer, quel que soit le module."""
    for objet in (*session.new, *session.dirty):
        if isinstance(
            objet, Echeance | Evenement | EvaluationRisque | FacteurRisque | PieceComptable
        ):
            continue
        id_ = objet.id if isinstance(objet, Dossier) else getattr(objet, "dossier_id", None)
        if isinstance(id_, UUID):
            session.info.setdefault("dossiers_modifies", set()).add(id_)


def _avant_validation(session: Session) -> None:
    session.flush()
    for id_ in sorted(session.info.pop("dossiers_modifies", ())):
        # Un seul calcul à la fois par dossier, sans gêner les ajouts qui s'y rattachent.
        dossier = session.get(Dossier, id_, with_for_update={"key_share": True})
        if dossier:
            recalculer(session, dossier)


# Avant l'audit, qui garde un verrou commun à tous jusqu'à la fin de la transaction.
event.listen(Session, "before_commit", _avant_validation, insert=True)


@event.listens_for(Session, "after_rollback")
def _oublier(session: Session) -> None:
    session.info.pop("dossiers_modifies", None)


def _seuil(session: Session) -> datetime:
    """Un calcul plus ancien est à refaire : nouveau jour, nouvelles règles ou nouveau tarif."""
    minuit = datetime.combine(date.today(), time.min).astimezone()
    changements = (
        session.scalar(select(func.max(JeuRegles.publie_le))),
        session.scalar(select(func.max(TarifConteneur.modifie_le))),
    )
    return max(minuit, *(c for c in changements if c))


def _perimes(session: Session) -> ColumnElement[bool]:
    return and_(
        Dossier.supprime_le.is_(None),
        Dossier.statut.in_(OUVERTS),
        or_(CalculEcheances.calcule_le.is_(None), CalculEcheances.calcule_le < _seuil(session)),
    )


def calculs_en_retard(session: Session) -> int:
    """Dossiers qui attendent un nouveau calcul depuis plus d'une heure."""
    if _seuil(session) > maintenant() - timedelta(hours=1):
        return 0
    return (
        session.scalar(
            select(func.count())
            .select_from(Dossier)
            .outerjoin(CalculEcheances, CalculEcheances.dossier_id == Dossier.id)
            .where(_perimes(session))
        )
        or 0
    )


def recalculer_perimes(session: Session, limite: int = 50) -> int:
    """Recalcule un lot de dossiers ouverts ; renvoie leur nombre."""
    if not session.scalar(text("SELECT pg_try_advisory_xact_lock(:v)"), {"v": VERROU_CALCUL}):
        return 0
    requete = (
        select(Dossier)
        .outerjoin(CalculEcheances, CalculEcheances.dossier_id == Dossier.id)
        .where(_perimes(session))
        .limit(limite)
        # Un dossier en cours de modification sera recalculé par sa propre transaction.
        .with_for_update(of=Dossier, skip_locked=True)
    )
    dossiers = list(session.scalars(requete))
    for dossier in dossiers:
        recalculer(session, dossier)
    return len(dossiers)
