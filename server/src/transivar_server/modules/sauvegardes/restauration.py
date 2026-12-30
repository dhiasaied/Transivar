"""Reconstruction de la base et des documents, dans un dossier vide."""

import shutil
import socket
import sys
import tarfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from uuid import UUID

from sqlalchemy import URL, Engine, create_engine, func, make_url, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from transivar_server.config import Configuration
from transivar_server.modules.documents import stockage
from transivar_server.modules.documents.modeles import VersionDocument
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.sauvegardes.depot import (
    Depot,
    Manifeste,
    SauvegardeImpossible,
    nom_journal,
)
from transivar_server.modules.sauvegardes.postgres import executer, fin_de, programme
from transivar_server.noyau.audit import Audit, verifier_chaine

# Documents déchiffrés pendant un essai ; la présence de tous les autres est contrôlée.
ECHANTILLON = 200
DEMARRAGE_MAXIMAL = 30 * 60


def choisir(depot: Depot, instant: datetime | None, nom: str | None) -> Manifeste:
    copies = depot.manifestes()
    if nom:
        copies = [c for c in copies if c.nom == nom]
    if instant:
        copies = [c for c in copies if c.fin <= instant]
    if not copies:
        raise SauvegardeImpossible("Aucune copie complète ne convient.")
    copie = copies[-1]
    couvert = depot.protege_jusqua().get(copie.ligne)
    if instant and (couvert is None or instant > couvert):
        limite = couvert.astimezone().strftime("%d/%m/%Y à %H:%M:%S") if couvert else "inconnue"
        raise SauvegardeImpossible(f"Cet instant n'est pas couvert. Limite : {limite}.")
    return copie


def _journaux_utiles(depot: Depot, copie: Manifeste) -> list[str]:
    rangs = sorted(r for r in depot.rangs_journaux(copie.ligne) if r >= copie.premier_journal)
    for precedent, rang in pairwise(rangs):
        if rang != precedent + 1:
            # PostgreSQL s'arrêterait là sans rien dire : mieux vaut le savoir.
            manquant = nom_journal(copie.ligne, precedent + 1)
            raise SauvegardeImpossible(
                f"Le journal {manquant} manque. Restaurez avec --copie-seule, sans les "
                "changements postérieurs à la copie."
            )
    return [nom_journal(copie.ligne, r) for r in rangs]


def restaurer(
    depot: Depot,
    cible: Path,
    instant: datetime | None = None,
    nom: str | None = None,
    copie_seule: bool = False,
    documents: bool = True,
) -> Manifeste:
    """Prépare ``cible/postgres`` et ``cible/documents`` ; PostgreSQL finit au démarrage."""
    if cible.exists() and any(cible.iterdir()):
        raise SauvegardeImpossible(f"Le dossier {cible} n'est pas vide : rien n'a été modifié.")
    copie = choisir(depot, instant, nom)
    noms = [] if copie_seule else _journaux_utiles(depot, copie)
    base = cible / "postgres"
    base.mkdir(parents=True, mode=0o700)
    with depot.lire_base(copie.nom) as entree, tarfile.open(fileobj=entree, mode="r|") as archive:
        archive.extractall(base, filter="data")
    for nom_segment in noms:
        (base / "pg_wal" / nom_segment).write_bytes(depot.lire_journal(nom_segment))
    if noms:
        # Les journaux sont déjà en place : PostgreSQL les cherche ailleurs, échoue, puis les lit.
        reglages = ["restore_command = 'exit 1'", "recovery_target_timeline = 'current'"]
        if instant:
            reglages.append(f"recovery_target_time = '{instant.isoformat()}'")
            reglages.append("recovery_target_action = 'promote'")
        with (base / "postgresql.auto.conf").open("a", encoding="utf-8") as fichier:
            fichier.write("\n# Restauration Transivar\n" + "\n".join(reglages) + "\n")
        (base / "recovery.signal").touch()
    if documents:
        shutil.copytree(
            depot.documents, cible / "documents", ignore=shutil.ignore_patterns("*.tmp")
        )
    return copie


@dataclass(frozen=True)
class Essai:
    copie: Manifeste
    dossiers: int
    documents: int
    audit: int
    derniere_ecriture: datetime | None

    @property
    def resume(self) -> str:
        suite = ""
        if self.derniere_ecriture:
            suite = f" Dernière écriture : {self.derniere_ecriture.astimezone():%d/%m/%Y à %H:%M}."
        return (
            f"{self.dossiers} dossiers, {self.documents} documents et {self.audit} lignes "
            f"d'audit retrouvés.{suite}"
        )


def _port_libre() -> int:
    with socket.socket() as prise:
        prise.bind(("127.0.0.1", 0))
        return int(prise.getsockname()[1])


@contextmanager
def base_provisoire(base: Path, adresse: URL) -> Iterator[Engine]:
    """Démarre la base restaurée à l'écart, sur un port libre de cette machine."""
    port = _port_libre()
    options = f"-p {port} -c listen_addresses=127.0.0.1 -c shared_buffers=32MB"
    if sys.platform != "win32":
        options += f" -c unix_socket_directories={base.absolute()}"
    pg_ctl, journal = programme("pg_ctl"), base.parent / "postgres.log"
    # -W : la reprise des journaux peut dépasser l'attente de pg_ctl.
    demarrer = [pg_ctl, "start", "-W", "-D", str(base), "-l", str(journal), "-o", options]
    executer(demarrer, base.parent / "demarrage.log")
    moteur = create_engine(adresse.set(host="127.0.0.1", port=port), poolclass=NullPool)
    try:
        debut = time.monotonic()
        while True:
            try:
                with moteur.connect() as connexion:
                    if not connexion.scalar(text("SELECT pg_is_in_recovery()")):
                        break
            except OperationalError:
                # Le fichier de suivi met un instant à apparaître, puis disparaît à l'arrêt.
                ecoule = time.monotonic() - debut
                arretee = ecoule > 10 and not (base / "postmaster.pid").exists()
                if arretee or ecoule > DEMARRAGE_MAXIMAL:
                    raise SauvegardeImpossible(
                        f"La base restaurée ne démarre pas : {fin_de(journal)}"
                    ) from None
            time.sleep(0.5)
        yield moteur
    finally:
        moteur.dispose()
        if (base / "postmaster.pid").exists():
            arreter = [pg_ctl, "stop", "-w", "-m", "immediate", "-D", str(base)]
            executer(arreter, base.parent / "arret.log")


def _controler_documents(session: Session, depot: Depot) -> int:
    ids: list[UUID] = list(session.scalars(select(VersionDocument.id).order_by(func.random())))
    absents = sum(not stockage.chemin(i, depot.documents).exists() for i in ids)
    if absents:
        raise SauvegardeImpossible(f"{absents} document(s) manquent dans la sauvegarde.")
    for id_ in ids[:ECHANTILLON]:
        try:
            stockage.relire(id_, depot.documents)
        except Exception:
            raise SauvegardeImpossible(f"Le document {id_} est illisible.") from None
    return len(ids)


def essayer(depot: Depot, configuration: Configuration, dossier: Path) -> Essai:
    """Restaure pour de vrai dans ``dossier``, contrôle le résultat, puis efface tout."""
    adresse = make_url(configuration.base_url.get_secret_value())
    try:
        # Les documents sont contrôlés sur place : les recopier n'apprendrait rien de plus.
        copie = restaurer(depot, dossier, documents=False)
        with base_provisoire(dossier / "postgres", adresse) as moteur, Session(moteur) as session:
            lignes, anomalie = verifier_chaine(session)
            if anomalie:
                raise SauvegardeImpossible(f"Le journal d'audit est altéré à la ligne {anomalie}.")
            return Essai(
                copie=copie,
                dossiers=session.scalar(select(func.count()).select_from(Dossier)) or 0,
                documents=_controler_documents(session, depot),
                audit=lignes,
                derniere_ecriture=session.scalar(select(func.max(Audit.date))),
            )
    finally:
        shutil.rmtree(dossier, ignore_errors=True)
