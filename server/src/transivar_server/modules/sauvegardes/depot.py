"""Dossier des sauvegardes.

copies/<date>/base.chiffre      tout PostgreSQL, à cet instant
copies/<date>/manifeste.json    contrôlé par une empreinte à clé
journaux/<segment>.chiffre      ce qui a changé depuis, en continu
journaux/etat.json              dernier instant couvert
documents/<xx>/<id>.bin         fichiers déjà chiffrés, jamais modifiés, copiés une fois
"""

import gzip
import hmac
import json
import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import BinaryIO, cast

from pydantic import BaseModel

from transivar_server.modules.sauvegardes.coffre import CopieIllisible, Ecriture, Lecture
from transivar_server.noyau.modeles import maintenant
from transivar_server.noyau.securite import empreinte

SEGMENT = 16 * 1024 * 1024
PAR_FICHIER = 0x1_0000_0000 // SEGMENT
# Gardées même si elles sont anciennes : un service arrêté ne doit pas vider le dossier.
COPIES_MINIMALES = 3


class SauvegardeImpossible(Exception):
    """Raison montrée à l'administrateur."""


class Manifeste(BaseModel):
    nom: str
    debut: datetime
    fin: datetime
    # Identifiant de la base PostgreSQL : deux bases ne partagent pas un dossier.
    systeme: str
    ligne: int
    premier_journal: int
    taille: int


def nom_journal(ligne: int, rang: int) -> str:
    """Nom PostgreSQL du segment de journal ``rang`` ; ``ligne`` change à chaque restauration."""
    return f"{ligne:08X}{rang // PAR_FICHIER:08X}{rang % PAR_FICHIER:08X}"


def lire_nom_journal(nom: str) -> tuple[int, int] | None:
    if len(nom) != 24 or any(c not in "0123456789ABCDEF" for c in nom):
        return None
    return int(nom[:8], 16), int(nom[8:16], 16) * PAR_FICHIER + int(nom[16:], 16)


def _ecrire_json(chemin: Path, contenu: str) -> None:
    temporaire = chemin.with_name(chemin.name + ".tmp")
    with temporaire.open("w", encoding="utf-8") as fichier:
        json.dump({"contenu": contenu, "empreinte": empreinte(contenu, "sauvegardes")}, fichier)
        fichier.flush()
        os.fsync(fichier.fileno())
    temporaire.replace(chemin)


def _lire_json(chemin: Path) -> str:
    try:
        objet = json.loads(chemin.read_text(encoding="utf-8"))
        contenu, attendue = str(objet["contenu"]), str(objet["empreinte"])
    except (ValueError, KeyError, TypeError):
        raise CopieIllisible(f"{chemin.name} est abîmé") from None
    if not hmac.compare_digest(empreinte(contenu, "sauvegardes"), attendue):
        raise CopieIllisible(f"{chemin.name} est abîmé ou vient d'une autre clé maîtresse")
    return contenu


class Depot:
    def __init__(self, racine: Path) -> None:
        self.racine = racine
        self.copies = racine / "copies"
        self.journaux = racine / "journaux"
        self.documents = racine / "documents"
        self._connus: set[str] = set()

    def preparer(self) -> None:
        for dossier in (self.copies, self.journaux, self.documents):
            dossier.mkdir(parents=True, exist_ok=True)

    # Copies complètes

    def manifestes(self) -> list[Manifeste]:
        """Copies utilisables, de la plus ancienne à la plus récente."""
        fichiers = sorted(self.copies.glob("*/manifeste.json"))
        return [Manifeste.model_validate_json(_lire_json(f)) for f in fichiers]

    @contextmanager
    def nouvelle_copie(self, nom: str) -> Iterator[Path]:
        """Dossier provisoire, supprimé si la copie échoue."""
        provisoire = self.copies / f"{nom}.tmp"
        provisoire.mkdir()
        try:
            yield provisoire
        except BaseException:
            shutil.rmtree(provisoire, ignore_errors=True)
            raise

    def valider_copie(self, provisoire: Path, manifeste: Manifeste) -> None:
        _ecrire_json(provisoire / "manifeste.json", manifeste.model_dump_json())
        provisoire.rename(self.copies / manifeste.nom)

    @contextmanager
    def ecrire_base(self, dossier: Path, nom: str) -> Iterator[BinaryIO]:
        with (
            Ecriture(dossier / "base.chiffre", f"base/{nom}") as coffre,
            gzip.GzipFile(fileobj=cast(BinaryIO, coffre), mode="wb", compresslevel=1) as sortie,
        ):
            yield cast(BinaryIO, sortie)

    @contextmanager
    def lire_base(self, nom: str) -> Iterator[BinaryIO]:
        with (
            (self.copies / nom / "base.chiffre").open("rb") as fichier,
            gzip.GzipFile(fileobj=cast(BinaryIO, Lecture(fichier, f"base/{nom}"))) as entree,
        ):
            yield cast(BinaryIO, entree)

    # Journaux

    def ranger_journal(self, segment: Path) -> None:
        cible = self.journaux / f"{segment.name}.chiffre"
        with Ecriture(cible, f"journal/{segment.name}") as coffre:
            coffre.write(gzip.compress(segment.read_bytes(), compresslevel=1))

    def lire_journal(self, nom: str) -> bytes:
        with (self.journaux / f"{nom}.chiffre").open("rb") as fichier:
            return gzip.decompress(Lecture(fichier, f"journal/{nom}").readall() or b"")

    def rangs_journaux(self, ligne: int) -> set[int]:
        noms = (lire_nom_journal(f.name[:24]) for f in self.journaux.glob("*.chiffre"))
        return {n[1] for n in noms if n and n[0] == ligne}

    def protege_jusqua(self) -> dict[int, datetime]:
        """Dernier instant couvert, pour chaque ligne de temps."""
        chemin = self.journaux / "etat.json"
        if not chemin.exists():
            return {}
        return {
            int(k): datetime.fromisoformat(v) for k, v in json.loads(_lire_json(chemin)).items()
        }

    def noter_protection(self, ligne: int, instant: datetime) -> None:
        etat = {str(k): v.isoformat() for k, v in self.protege_jusqua().items()}
        contenu = json.dumps(etat | {str(ligne): instant.isoformat()})
        _ecrire_json(self.journaux / "etat.json", contenu)

    # Documents

    def copier_documents(self, source: Path) -> int:
        """Copie les nouveaux fichiers ; aucun n'est jamais effacé d'ici."""
        if not self._connus:
            self._connus = {f.name for f in self.documents.glob("??/*.bin")}
        nouveaux = 0
        for fichier in source.glob("??/*.bin"):
            if fichier.name in self._connus:
                continue
            cible = self.documents / fichier.parent.name / fichier.name
            cible.parent.mkdir(exist_ok=True)
            temporaire = cible.with_suffix(".tmp")
            try:
                with fichier.open("rb") as entree, temporaire.open("wb") as sortie:
                    shutil.copyfileobj(entree, sortie)
                    sortie.flush()
                    os.fsync(sortie.fileno())
            except FileNotFoundError:
                # Dépôt annulé entre-temps : le serveur a retiré son fichier.
                temporaire.unlink(missing_ok=True)
                continue
            temporaire.replace(cible)
            self._connus.add(fichier.name)
            nouveaux += 1
        return nouveaux

    # Ménage

    def nettoyer(self, jours: int) -> int:
        """Retire les copies trop anciennes et les journaux qu'elles seules utilisaient."""
        copies = self.manifestes()
        limite = maintenant() - timedelta(days=jours)
        perimees = [c for c in copies[:-COPIES_MINIMALES] if c.fin < limite]
        for copie in perimees:
            shutil.rmtree(self.copies / copie.nom)
        gardees = [c for c in copies if c not in perimees]
        debuts: dict[int, int] = {}
        for copie in gardees:
            rang = min(copie.premier_journal, debuts.get(copie.ligne, copie.premier_journal))
            debuts[copie.ligne] = rang
        for fichier in self.journaux.glob("*.chiffre"):
            lu = lire_nom_journal(fichier.name[:24])
            # Sans copie complète, un journal ne se restaure pas ; on le garde par prudence.
            if lu and debuts and lu[1] < debuts.get(lu[0], min(debuts.values())):
                fichier.unlink()
        return len(perimees)
