"""Service qui protège les données sans intervention, et ses commandes."""

import argparse
import logging
import shutil
import signal
import sys
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from uuid import uuid4

from sqlalchemy import Engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from transivar_shared.supervision import NatureSauvegarde, StatutSauvegarde

from transivar_server.config import Configuration, lire_configuration
from transivar_server.modules.sauvegardes.coffre import CopieIllisible
from transivar_server.modules.sauvegardes.copie import Copieur
from transivar_server.modules.sauvegardes.depot import Depot, SauvegardeImpossible
from transivar_server.modules.sauvegardes.modeles import Sauvegarde, ServiceSauvegarde
from transivar_server.modules.sauvegardes.restauration import essayer, restaurer
from transivar_server.noyau.base import creer_moteur
from transivar_server.noyau.journal import configurer_journal
from transivar_server.noyau.modeles import maintenant

journal = logging.getLogger("transivar.sauvegardes")
ESSAI_TOUS_LES = timedelta(days=7)
# Un échec n'est pas retenté à chaque passage : une copie charge la base.
REPRISE = timedelta(hours=1)
ECHECS = (SauvegardeImpossible, CopieIllisible, OSError, SQLAlchemyError)


def lire_service(session: Session, verrouiller: bool = False) -> ServiceSauvegarde:
    """La ligne unique, créée par la migration."""
    return session.get_one(ServiceSauvegarde, 1, with_for_update=verrouiller)


class Protecteur:
    def __init__(self, configuration: Configuration) -> None:
        self._configuration = configuration
        self._moteur: Engine = creer_moteur(configuration)
        self.copieur = Copieur(configuration)
        self.arret = Event()

    def fermer(self) -> None:
        self.copieur.arreter()
        self._moteur.dispose()

    def _suivre(self, nature: NatureSauvegarde) -> bool:
        """Copie ou essai, avec son résultat dans la base ; faux en cas d'échec."""
        with Session(self._moteur, expire_on_commit=False) as session:
            suivi = Sauvegarde(nature=nature, nom="")
            session.add(suivi)
            session.commit()
            try:
                if nature is NatureSauvegarde.COPIE:
                    manifeste = self.copieur.copier()
                    suivi.nom, suivi.taille = manifeste.nom, manifeste.taille
                    self.copieur.depot.nettoyer(self._configuration.sauvegardes_jours)
                else:
                    dossier = self.copieur.travail / f"essai-{uuid4().hex[:8]}"
                    essai = essayer(self.copieur.depot, self._configuration, dossier)
                    suivi.nom, suivi.message = essai.copie.nom, essai.resume
                suivi.statut = StatutSauvegarde.REUSSIE
            except ECHECS as erreur:
                journal.exception("%s en échec", nature.libelle)
                suivi.statut, suivi.message = StatutSauvegarde.ECHOUEE, str(erreur)[:1000]
            suivi.fin = maintenant()
            session.commit()
        return suivi.statut is StatutSauvegarde.REUSSIE

    def copier(self) -> bool:
        return self._suivre(NatureSauvegarde.COPIE)

    def verifier(self) -> bool:
        return self._suivre(NatureSauvegarde.VERIFICATION)

    def passer(self) -> None:
        """Un passage : journaux, copie si c'est l'heure, essai s'il est dû."""
        probleme, instant = None, None
        try:
            instant = self.copieur.proteger(self.arret)
        except ECHECS as erreur:
            journal.exception("archivage continu en échec")
            probleme = str(erreur)[:1000]
        disque = shutil.disk_usage(self.copieur.depot.racine)
        with Session(self._moteur, expire_on_commit=False) as session:
            service = lire_service(session, verrouiller=True)
            service.vu_le, service.probleme = maintenant(), probleme
            service.place_libre, service.place_totale = disque.free, disque.total
            service.protege_jusqua = instant or service.protege_jusqua
            demandee_le = service.copie_demandee_le
            copie = derniere(session, NatureSauvegarde.COPIE)
            essai = derniere(session, NatureSauvegarde.VERIFICATION)
            session.commit()
        if probleme or self.arret.is_set():
            return
        demande = demandee_le is not None and (copie is None or demandee_le > copie.debut)
        if (demande or not _a_menager(copie)) and self.copieur.copie_attendue(
            self._configuration.sauvegardes_heure, demandee_le
        ):
            self.copier()
        elif not _a_menager(essai) and (
            essai is None
            or essai.statut is StatutSauvegarde.ECHOUEE
            or essai.debut < maintenant() - ESSAI_TOUS_LES
        ):
            self.verifier()

    def clore_interrompues(self) -> None:
        """Après un arrêt brutal, une copie restée « en cours » n'aboutira jamais."""
        with Session(self._moteur) as session:
            for suivi in session.scalars(
                select(Sauvegarde).where(Sauvegarde.statut == StatutSauvegarde.EN_COURS)
            ):
                suivi.statut, suivi.fin = StatutSauvegarde.ECHOUEE, maintenant()
                suivi.message = "Interrompue par l'arrêt du service."
            session.commit()
        for reste in [
            *self.copieur.depot.copies.glob("*.tmp"),
            *self.copieur.travail.glob("essai-*"),
            *self.copieur.travail.glob("copie-*"),
        ]:
            shutil.rmtree(reste, ignore_errors=True)

    def servir(self) -> None:
        journal.info("service de sauvegarde démarré")
        pret = False
        while not self.arret.is_set():
            try:
                if not pret:
                    self.clore_interrompues()
                    pret = True
                self.passer()
            except Exception:
                # Base arrêtée, le plus souvent : nouvel essai au prochain passage.
                journal.exception("passage interrompu")
                # Une copie coupée par cette panne est encore « en cours ».
                pret = False
            self.arret.wait(self._configuration.sauvegardes_intervalle)


def derniere(session: Session, nature: NatureSauvegarde) -> Sauvegarde | None:
    """Dernière copie ou dernier essai terminé, réussi ou non."""
    return session.scalar(
        select(Sauvegarde)
        .where(Sauvegarde.nature == nature, Sauvegarde.statut != StatutSauvegarde.EN_COURS)
        .order_by(Sauvegarde.debut.desc())
        .limit(1)
    )


def _a_menager(suivi: Sauvegarde | None) -> bool:
    """Vrai juste après un échec."""
    return (
        suivi is not None
        and suivi.statut is StatutSauvegarde.ECHOUEE
        and suivi.debut > maintenant() - REPRISE
    )


def _instant(valeur: str) -> datetime:
    try:
        return datetime.fromisoformat(valeur).astimezone()
    except ValueError:
        raise argparse.ArgumentTypeError("exemple attendu : 2026-12-30T14:30") from None


def _lister(depot: Depot) -> None:
    copies = depot.manifestes()
    if not copies:
        print("Aucune copie complète.")
    for copie in copies:
        print(f"{copie.nom}  {copie.fin.astimezone():%d/%m/%Y %H:%M}  {copie.taille / 1e6:.1f} Mo")
    for instant in depot.protege_jusqua().values():
        print(f"Changements archivés jusqu'au {instant.astimezone():%d/%m/%Y %H:%M:%S}")


def _agir(action: str, configuration: Configuration) -> None:
    protecteur = Protecteur(configuration)
    try:
        if action == "service":
            signal.signal(signal.SIGTERM, lambda *_: protecteur.arret.set())
            signal.signal(signal.SIGINT, lambda *_: protecteur.arret.set())
            protecteur.servir()
        elif not (protecteur.copier() if action == "copier" else protecteur.verifier()):
            sys.exit("Échec : voir le message ci-dessus.")
        else:
            print("Copie terminée." if action == "copier" else "Restauration réussie.")
    finally:
        protecteur.fermer()


def commande() -> None:
    """Point d'entrée de ``transivar-sauvegardes``."""
    analyseur = argparse.ArgumentParser(prog="transivar-sauvegardes", description=__doc__)
    actions = analyseur.add_subparsers(dest="action", required=True)
    actions.add_parser("service", help="protège les données en continu")
    actions.add_parser("copier", help="fait une copie complète maintenant")
    actions.add_parser("verifier", help="essaie de restaurer la dernière copie")
    actions.add_parser("liste", help="montre les copies disponibles")
    retour = actions.add_parser("restaurer", help="reconstruit la base dans un dossier vide")
    retour.add_argument("--vers", type=Path, required=True, help="dossier vide ou à créer")
    retour.add_argument("--instant", type=_instant, help="revenir à cet instant (heure locale)")
    retour.add_argument("--copie", help="nom de la copie complète à utiliser")
    retour.add_argument("--copie-seule", action="store_true", help="ignorer les journaux")
    choix = analyseur.parse_args()
    if choix.action == "restaurer" and choix.copie_seule and choix.instant:
        analyseur.error("--instant a besoin des journaux : retirez --copie-seule")

    configuration = lire_configuration()
    configurer_journal(configuration.niveau_journal)
    depot = Depot(configuration.sauvegardes_dossier)
    try:
        if choix.action == "liste":
            _lister(depot)
        elif choix.action == "restaurer":
            copie = restaurer(depot, choix.vers, choix.instant, choix.copie, choix.copie_seule)
            print(f"Copie {copie.nom} restaurée dans {choix.vers}.")
            print("Démarrez PostgreSQL sur le dossier « postgres » : il termine la reprise.")
        else:
            _agir(choix.action, configuration)
    except (SauvegardeImpossible, CopieIllisible) as erreur:
        sys.exit(f"Échec : {erreur}")
