"""Copie complète et archivage continu de PostgreSQL.

``pg_receivewal`` reçoit les journaux au fil de l'eau par une connexion de réplication. Un
emplacement réservé dans la base garantit qu'aucun n'est effacé avant d'avoir été reçu.
"""

import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from threading import Event

from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.pool import NullPool

from transivar_server.config import Configuration
from transivar_server.modules.sauvegardes.depot import (
    SEGMENT,
    Depot,
    Manifeste,
    SauvegardeImpossible,
    lire_nom_journal,
    nom_journal,
)
from transivar_server.modules.sauvegardes.postgres import (
    OPTIONS,
    acces,
    environnement,
    executer,
    fin_de,
    programme,
)
from transivar_server.noyau.modeles import maintenant

EMPLACEMENT = "transivar_sauvegarde"
ATTENTE_JOURNAL = 60


def _lsn(valeur: str) -> int:
    haut, bas = valeur.split("/")
    return (int(haut, 16) << 32) + int(bas, 16)


class Copieur:
    def __init__(self, configuration: Configuration) -> None:
        if configuration.base_sauvegarde_url is None:
            raise SauvegardeImpossible("TRANSIVAR_BASE_SAUVEGARDE_URL n'est pas défini.")
        self._adresse = make_url(configuration.base_sauvegarde_url.get_secret_value())
        self._moteur: Engine = create_engine(
            self._adresse, poolclass=NullPool, connect_args={"connect_timeout": 5}
        )
        self._source = configuration.documents_dossier
        self.depot = Depot(configuration.sauvegardes_dossier)
        self.travail = configuration.sauvegardes_travail
        self._recus = self.travail / "recus"
        self._reception: subprocess.Popen[bytes] | None = None
        self.depot.preparer()
        self._recus.mkdir(parents=True, exist_ok=True)

    def _situer(self) -> tuple[str, int]:
        """Identifiant de la base et ligne de temps ; refuse un dossier d'une autre base."""
        with self._moteur.connect() as connexion:
            systeme, taille, ligne = connexion.execute(
                text(
                    "SELECT s.system_identifier::text, "
                    "pg_size_bytes(current_setting('wal_segment_size')), c.timeline_id "
                    "FROM pg_control_system() s, pg_control_checkpoint() c"
                )
            ).one()
        if taille != SEGMENT:
            raise SauvegardeImpossible("Les journaux de PostgreSQL doivent faire 16 Mo.")
        copies = self.depot.manifestes()
        if copies and copies[-1].systeme != systeme:
            raise SauvegardeImpossible(
                "Ce dossier contient les sauvegardes d'une autre base. Choisissez-en un autre."
            )
        return systeme, ligne

    # Journaux

    def recevoir(self) -> None:
        """Lance la réception des journaux, ou la relance si elle s'est arrêtée."""
        if self._reception and self._reception.poll() is None:
            return
        commande = [programme("pg_receivewal"), *acces(self._adresse), "-w", "-S", EMPLACEMENT]
        journal = self.travail / "reception.log"
        executer([*commande, "--create-slot", "--if-not-exists"], journal, self._adresse)
        with journal.open("wb") as sortie:
            self._reception = subprocess.Popen(  # noqa: S603
                [*commande, "-D", str(self._recus), "--synchronous"],
                env=environnement(self._adresse),
                stdin=subprocess.DEVNULL,
                stdout=sortie,
                stderr=subprocess.STDOUT,
                creationflags=OPTIONS,
            )
        self._attendre_reception(journal)

    def _attendre_reception(self, journal: Path) -> None:
        """Avant la première connexion, l'emplacement ne retient rien : un journal serait perdu."""
        assert self._reception is not None  # noqa: S101
        branche = text("SELECT active FROM pg_replication_slots WHERE slot_name = :nom")
        fin = time.monotonic() + ATTENTE_JOURNAL
        with self._moteur.connect() as connexion:
            while not connexion.scalar(branche, {"nom": EMPLACEMENT}):
                if self._reception.poll() is not None or time.monotonic() > fin:
                    raise SauvegardeImpossible(f"pg_receivewal ne démarre pas : {fin_de(journal)}")
                time.sleep(0.2)

    def arreter(self) -> None:
        if self._reception:
            self._reception.terminate()
            self._reception.wait(timeout=20)
            self._reception = None
        self._moteur.dispose()

    def proteger(self, arret: Event | None = None) -> datetime:
        """Met en sécurité tout ce qui est déjà enregistré ; renvoie l'instant couvert."""
        ligne = self._situer()[1]
        self.recevoir()
        with self._moteur.connect() as connexion:
            fermeture = text("SELECT clock_timestamp(), pg_switch_wal()::text")
            ligne_lue = connexion.execute(fermeture).one()
        instant: datetime = ligne_lue[0]
        attendu = (_lsn(ligne_lue[1]) - 1) // SEGMENT
        fin = time.monotonic() + ATTENTE_JOURNAL
        self._ranger()
        while attendu not in self.depot.rangs_journaux(ligne):
            if (arret and arret.is_set()) or time.monotonic() > fin:
                raise SauvegardeImpossible(
                    f"Le journal {nom_journal(ligne, attendu)} n'est pas arrivé."
                )
            time.sleep(0.5)
            self._ranger()
        # Un document est écrit avant la ligne qui le cite : copié après elle, il est là.
        self.depot.copier_documents(self._source)
        self.depot.noter_protection(ligne, instant)
        return instant

    def _ranger(self) -> None:
        for segment in sorted(self._recus.iterdir()):
            # Un journal en cours de réception finit par « .partial ».
            if lire_nom_journal(segment.name) and segment.stat().st_size == SEGMENT:
                self.depot.ranger_journal(segment)
                segment.unlink()

    # Copie complète

    def _copier_base(self, provisoire: Path, nom: str) -> None:
        # Passe par un fichier : sous Windows, la sortie standard de pg_basebackup est altérée.
        clair = self.travail / f"copie-{nom}"
        commande = [
            programme("pg_basebackup"),
            *acces(self._adresse),
            # La copie contient ses propres journaux : elle se restaure même seule.
            *("-w", "-D", str(clair), "-F", "tar", "-X", "fetch", "-c", "fast", "--no-manifest"),
        ]
        try:
            executer(commande, self.travail / "copie.log", self._adresse)
            with (
                (clair / "base.tar").open("rb") as source,
                self.depot.ecrire_base(provisoire, nom) as cible,
            ):
                shutil.copyfileobj(source, cible, 1024 * 1024)
        finally:
            shutil.rmtree(clair, ignore_errors=True)

    def copier(self) -> Manifeste:
        """Copie toute la base sans l'arrêter, puis les documents."""
        systeme, ligne = self._situer()
        debut = maintenant()
        nom = debut.strftime("%Y%m%dT%H%M%S%fZ")
        with self._moteur.connect() as connexion:
            position = str(connexion.scalar(text("SELECT pg_current_wal_lsn()::text")))
        with self.depot.nouvelle_copie(nom) as provisoire:
            self._copier_base(provisoire, nom)
            self.depot.copier_documents(self._source)
            manifeste = Manifeste(
                nom=nom,
                debut=debut,
                fin=maintenant(),
                systeme=systeme,
                ligne=ligne,
                premier_journal=_lsn(position) // SEGMENT,
                taille=(provisoire / "base.chiffre").stat().st_size,
            )
            self.depot.valider_copie(provisoire, manifeste)
        return manifeste

    def copie_attendue(self, heure: int, demandee_le: datetime | None = None) -> bool:
        """Vrai si l'heure de la copie est passée, si on l'a demandée ou s'il n'y en a aucune."""
        copies = self.depot.manifestes()
        # Après une restauration, les anciennes copies ne couvrent pas la suite.
        if not copies or copies[-1].ligne != self._situer()[1]:
            return True
        derniere = copies[-1].debut
        if demandee_le and demandee_le > derniere:
            return True
        actuel = datetime.now().astimezone()
        prevue = actuel.replace(hour=heure, minute=0, second=0, microsecond=0)
        return derniere < prevue <= actuel
