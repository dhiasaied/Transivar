"""Contrôles : chacun rend un constat lisible et, s'il le faut, quoi faire."""

import shutil
from datetime import datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from transivar_shared.extraction import StatutAnalyse
from transivar_shared.supervision import (
    Controle,
    NatureSauvegarde,
    Niveau,
    SauvegardeLecture,
    StatutSauvegarde,
    Supervision,
)

from transivar_server.config import lire_configuration
from transivar_server.modules.echeances.calcul import calculs_en_retard
from transivar_server.modules.extraction.modeles import Analyse
from transivar_server.modules.sauvegardes.modeles import Sauvegarde
from transivar_server.modules.sauvegardes.service import derniere, lire_service
from transivar_server.modules.supervision.mesures import TRANCHES
from transivar_server.modules.supervision.modeles import MesureRequetes
from transivar_server.noyau.modeles import maintenant

BON, ATTENTION, CRITIQUE = Niveau.BON, Niveau.ATTENTION, Niveau.CRITIQUE
# Sous ce nombre, une seule requête lente ou en erreur suffirait à alerter.
REQUETES_MINIMALES = 20
CONSULTER = "Consultez les journaux du service de sauvegarde."


def _date(instant: datetime) -> str:
    return instant.astimezone().strftime("%d/%m/%Y à %H:%M")


def _duree(ecart: timedelta) -> str:
    minutes = max(0, int(ecart.total_seconds() // 60))
    if minutes < 120:
        return f"{minutes} min"
    heures = minutes // 60
    return f"{heures} h" if heures < 48 else f"{heures // 24} jours"


def _octets(nombre: int) -> str:
    go = nombre / 1024**3
    if go < 1:
        return f"{nombre / 1024**2:.0f} Mo"
    return f"{go:.1f} Go".replace(".", ",") if go < 100 else f"{go:.0f} Go"


def _au_dela(valeur: float, attention: float, critique: float) -> Niveau:
    return CRITIQUE if valeur > critique else ATTENTION if valeur > attention else BON


def _reussie(session: Session, nature: NatureSauvegarde) -> datetime | None:
    return session.scalar(
        select(func.max(Sauvegarde.debut)).where(
            Sauvegarde.nature == nature, Sauvegarde.statut == StatutSauvegarde.REUSSIE
        )
    )


def _continu(session: Session) -> Controle:
    intitule = "Archivage continu"
    service = lire_service(session)
    if service.vu_le is None:
        conseil = "Démarrez le service de sauvegarde (guide d'installation)."
        return Controle(
            intitule=intitule, niveau=CRITIQUE, constat="Jamais démarré.", conseil=conseil
        )
    if service.protege_jusqua is None:
        constat = service.probleme or "Aucun changement archivé."
        return Controle(intitule=intitule, niveau=CRITIQUE, constat=constat, conseil=CONSULTER)
    retard = maintenant() - service.protege_jusqua
    minutes = retard.total_seconds() / 60
    # Une copie ou un essai en cours suspend l'archivage : on laisse un peu de temps.
    marge = 3 * lire_configuration().sauvegardes_intervalle / 60
    niveau = _au_dela(minutes, max(15, marge), max(60, 2 * marge))
    constat = f"Données en sécurité jusqu'au {_date(service.protege_jusqua)}."
    if niveau is BON:
        return Controle(intitule=intitule, niveau=niveau, constat=constat)
    constat += f" Retard : {_duree(retard)}."
    if service.probleme:
        constat += f" {service.probleme}"
    return Controle(intitule=intitule, niveau=niveau, constat=constat, conseil=CONSULTER)


def _copie(session: Session) -> Controle:
    intitule = "Copie complète"
    reussie = _reussie(session, NatureSauvegarde.COPIE)
    suivi = derniere(session, NatureSauvegarde.COPIE)
    echec = suivi if suivi and suivi.statut is StatutSauvegarde.ECHOUEE else None
    if reussie is None:
        constat = echec.message if echec and echec.message else "Aucune copie complète."
        return Controle(intitule=intitule, niveau=CRITIQUE, constat=constat, conseil=CONSULTER)
    age = maintenant() - reussie
    niveau = _au_dela(age.total_seconds() / 3600, 26, 50)
    constat = f"Dernière copie réussie le {_date(reussie)}."
    if echec:
        niveau = max(niveau, ATTENTION, key=list(Niveau).index)
        constat += f" Échec le {_date(echec.debut)} : {echec.message}"
    conseil = "" if niveau is BON else CONSULTER
    return Controle(intitule=intitule, niveau=niveau, constat=constat, conseil=conseil)


def _essai(session: Session) -> Controle:
    intitule = "Essai de restauration"
    suivi = derniere(session, NatureSauvegarde.VERIFICATION)
    if suivi and suivi.statut is StatutSauvegarde.ECHOUEE:
        return Controle(
            intitule=intitule,
            niveau=CRITIQUE,
            constat=f"Échec le {_date(suivi.debut)} : {suivi.message}",
            conseil="La sauvegarde pourrait être inutilisable. Traitez ce point en premier.",
        )
    if suivi is None:
        return Controle(
            intitule=intitule,
            niveau=ATTENTION,
            constat="Aucun essai pour l'instant.",
            conseil="Le service en fait un après la première copie, puis chaque semaine.",
        )
    ancien = maintenant() - suivi.debut > timedelta(days=9)
    return Controle(
        intitule=intitule,
        niveau=ATTENTION if ancien else BON,
        constat=f"Réussi le {_date(suivi.debut)}. {suivi.message or ''}".strip(),
        conseil=CONSULTER if ancien else "",
    )


def _place(intitule: str, libre: int, totale: int) -> Controle:
    part = 100 * libre / totale if totale else 0
    niveau = CRITIQUE if part < 5 else ATTENTION if part < 15 else BON
    return Controle(
        intitule=intitule,
        niveau=niveau,
        constat=f"{_octets(libre)} libres sur {_octets(totale)} ({part:.0f} %).",
        conseil="" if niveau is BON else "Libérez de la place ou agrandissez ce disque.",
    )


def _disques(session: Session) -> list[Controle]:
    dossier = lire_configuration().documents_dossier
    dossier.mkdir(parents=True, exist_ok=True)
    disque = shutil.disk_usage(dossier)
    controles = [_place("Disque des documents", disque.free, disque.total)]
    service = lire_service(session)
    if service.place_totale:
        controles.append(
            _place("Disque des sauvegardes", service.place_libre, service.place_totale)
        )
    return controles


def _base(session: Session) -> Controle:
    taille, ouvertes, maximum = session.execute(
        text(
            "SELECT pg_database_size(current_database()), "
            "(SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend'), "
            "current_setting('max_connections')::int"
        )
    ).one()
    niveau = _au_dela(100 * ouvertes / maximum, 80, 95)
    return Controle(
        intitule="Base de données",
        niveau=niveau,
        constat=f"{_octets(taille)}. Connexions : {ouvertes} sur {maximum}.",
        conseil=""
        if niveau is BON
        else "Augmentez max_connections ou réduisez TRANSIVAR_BASE_CONNEXIONS.",
    )


def percentile(durees: list[int], part: float) -> int | None:
    """Borne haute, en ms, de la tranche qui contient cette part ; ``None`` au-delà de la fin."""
    seuil, cumul = part * sum(durees), 0
    for borne, nombre in zip(TRANCHES, durees, strict=False):
        cumul += nombre
        if cumul >= seuil:
            return borne
    return None


def _requetes(session: Session) -> Controle:
    intitule = "Réponses du serveur"
    lignes = session.execute(
        select(MesureRequetes.nombre, MesureRequetes.erreurs, MesureRequetes.durees).where(
            MesureRequetes.minute >= maintenant() - timedelta(hours=1)
        )
    ).all()
    nombre, erreurs = sum(x.nombre for x in lignes), sum(x.erreurs for x in lignes)
    if not nombre:
        return Controle(intitule=intitule, niveau=BON, constat="Aucune demande depuis une heure.")
    durees = [sum(tranche) for tranche in zip(*(x.durees for x in lignes), strict=True)]
    borne = percentile(durees, 0.95)
    part = 100 * erreurs / nombre
    lent = _au_dela(borne or 2 * TRANCHES[-1], 1000, 2000)
    niveau = max(lent, _au_dela(part, 1, 5), key=list(Niveau).index)
    if nombre < REQUETES_MINIMALES:
        niveau = BON
    delai = (
        f"95 % en moins de {borne / 1000:g} s".replace(".", ",")
        if borne
        else f"plus de 5 % au-delà de {TRANCHES[-1] // 1000} s"
    )
    en_erreur = f"{erreurs} en erreur" if erreurs else "aucune erreur"
    return Controle(
        intitule=intitule,
        niveau=niveau,
        constat=f"Depuis une heure : {nombre} demandes, {delai}, {en_erreur}.",
        conseil="" if niveau is BON else 'Cherchez « statut": 5 » et « duree_ms » au journal.',
    )


def _lectures(session: Session) -> Controle:
    intitule = "Lecture des documents"
    actuel = maintenant()
    attente, plus_ancienne = session.execute(
        select(func.count(), func.min(Analyse.demandee_le)).where(
            Analyse.statut.in_([StatutAnalyse.ATTENTE, StatutAnalyse.EN_COURS])
        )
    ).one()
    echecs = (
        session.scalar(
            select(func.count()).where(
                Analyse.statut == StatutAnalyse.ECHEC,
                Analyse.demandee_le >= actuel - timedelta(days=1),
            )
        )
        or 0
    )
    retard = actuel - plus_ancienne if plus_ancienne else timedelta()
    minutes = retard.total_seconds() / 60
    niveau = max(_au_dela(minutes, 30, 240), _au_dela(echecs, 0, 20), key=list(Niveau).index)
    constat = f"{attente} en attente" + (f", depuis {_duree(retard)} au plus" if attente else "")
    constat += f". {echecs} en échec depuis hier." if echecs else ". Aucun échec depuis hier."
    return Controle(
        intitule=intitule,
        niveau=niveau,
        constat=constat,
        conseil="" if niveau is BON else "Consultez les journaux de l'API et « Lecture et IA ».",
    )


def _calculs(session: Session) -> Controle:
    retard = calculs_en_retard(session)
    return Controle(
        intitule="Calcul des échéances",
        niveau=ATTENTION if retard else BON,
        constat=f"{retard} dossiers en attente d'un nouveau calcul." if retard else "À jour.",
        conseil="Consultez les journaux de l'API, source transivar.echeances." if retard else "",
    )


def controler(session: Session) -> list[Controle]:
    return [
        _copie(session),
        _continu(session),
        _essai(session),
        *_disques(session),
        _base(session),
        _requetes(session),
        _lectures(session),
        _calculs(session),
    ]


def superviser(session: Session) -> Supervision:
    recentes = session.scalars(select(Sauvegarde).order_by(Sauvegarde.debut.desc()).limit(30))
    return Supervision(
        heure=maintenant(),
        controles=controler(session),
        sauvegardes=[SauvegardeLecture.model_validate(s) for s in recentes],
        copie_demandee=copie_attendue(session),
    )


def copie_attendue(session: Session) -> bool:
    """Vrai tant que le service n'a pas donné suite à la dernière demande."""
    demande = lire_service(session).copie_demandee_le
    return demande is not None and not session.scalar(
        select(Sauvegarde.id)
        .where(Sauvegarde.nature == NatureSauvegarde.COPIE, Sauvegarde.debut >= demande)
        .limit(1)
    )
