"""Étapes du dédouanement : saisies à la main ou déduites du dossier."""

from collections.abc import Callable
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session
from transivar_shared.declarations import EtapeFaite, EtapeLecture, StatutDeclaration
from transivar_shared.regles import SuiviEtape, applicables

from transivar_server.modules.declarations.modeles import EtapeDossier
from transivar_server.modules.declarations.service import lister as lister_declarations
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.dossiers.service import CONTROLES_CLOTURE, ajouter_evenement
from transivar_server.modules.regles.service import contenu_applicable, situer
from transivar_server.noyau.audit import Auteur
from transivar_server.noyau.depot import champ_refuse, introuvable, refus
from transivar_server.noyau.modeles import maintenant

STATUTS = {
    SuiviEtape.DEPOT: {StatutDeclaration.DEPOSEE},
    # Sans droits à payer, le bon à enlever suit directement la liquidation.
    SuiviEtape.PAIEMENT: {StatutDeclaration.PAYEE, StatutDeclaration.BAE},
    SuiviEtape.BAE: {StatutDeclaration.BAE},
    SuiviEtape.ENLEVEMENT: {StatutDeclaration.ENLEVEE},
}


def _toutes(dates: list[date | None]) -> date | None:
    """Date la plus récente si aucune ne manque : l'étape est alors terminée partout."""
    connues = [d for d in dates if d]
    return max(connues) if connues and len(connues) == len(dates) else None


def _dates_automatiques(session: Session, dossier: Dossier) -> Callable[[SuiviEtape], date | None]:
    declarations = [
        d
        for d in lister_declarations(session, dossier)
        if d.statut is not StatutDeclaration.ANNULEE
    ]

    def trouver(suivi: SuiviEtape) -> date | None:
        match suivi:
            case SuiviEtape.DEPART:
                return _toutes([e.depart_reel for e in dossier.expeditions])
            case SuiviEtape.ARRIVEE:
                return _toutes([e.arrivee_reelle for e in dossier.expeditions])
            case SuiviEtape.CONTENEURS:
                return _toutes([c.restitution for c in dossier.conteneurs])
            case SuiviEtape.MANUEL:
                return None
        return _toutes(
            [
                next((h.date_effet for h in d.historique if h.statut in STATUTS[suivi]), None)
                for d in declarations
            ]
        )

    return trouver


def _saisies(session: Session, dossier: Dossier) -> dict[str, EtapeDossier]:
    requete = select(EtapeDossier).where(
        EtapeDossier.dossier_id == dossier.id, EtapeDossier.supprime_le.is_(None)
    )
    return {e.code: e for e in session.scalars(requete)}


def lister(session: Session, dossier: Dossier) -> list[EtapeLecture]:
    saisies, trouver = _saisies(session, dossier), _dates_automatiques(session, dossier)
    resultat = []
    for etape in applicables(contenu_applicable(session).etapes, situer(dossier)):
        manuelle = etape.suivi is SuiviEtape.MANUEL
        saisie = saisies.get(etape.code) if manuelle else None
        fait_le = saisie.fait_le if saisie else trouver(etape.suivi)
        resultat.append(
            EtapeLecture(
                code=etape.code,
                libelle=etape.libelle,
                manuelle=manuelle,
                suivi=etape.suivi.libelle,
                faite=fait_le is not None,
                fait_le=fait_le,
                auteur=saisie.auteur if saisie else None,
                a_verifier=etape.a_verifier,
            )
        )
    return resultat


def _trouver(session: Session, dossier: Dossier, code: str) -> EtapeLecture:
    etape = next((e for e in lister(session, dossier) if e.code == code), None)
    if etape is None:
        raise introuvable()
    if not etape.manuelle:
        raise refus(f"Cette étape se met à jour seule : {etape.suivi.lower()}.")
    return etape


def cocher(session: Session, dossier: Dossier, code: str, donnees: EtapeFaite) -> None:
    etape = _trouver(session, dossier, code)
    if donnees.fait_le > date.today():
        raise champ_refuse("fait_le", "Cette date est dans le futur.")
    auteur: Auteur = session.info.get("auteur", Auteur())
    saisie = _saisies(session, dossier).get(code)
    if saisie is None:
        saisie = EtapeDossier(dossier_id=dossier.id, code=code)
        session.add(saisie)
    saisie.fait_le, saisie.auteur = donnees.fait_le, auteur.nom
    ajouter_evenement(
        session, dossier, f"Étape faite le {donnees.fait_le:%d/%m/%Y} : {etape.libelle}"
    )
    session.flush()


def decocher(session: Session, dossier: Dossier, code: str) -> None:
    etape = _trouver(session, dossier, code)
    saisie = _saisies(session, dossier).get(code)
    if saisie:
        saisie.supprime_le = maintenant()
        ajouter_evenement(session, dossier, f"Étape annulée : {etape.libelle}")
        session.flush()


def _restantes(session: Session, dossier: Dossier) -> list[str]:
    return [f"Étape à terminer : {e.libelle}." for e in lister(session, dossier) if not e.faite]


CONTROLES_CLOTURE.append(_restantes)
