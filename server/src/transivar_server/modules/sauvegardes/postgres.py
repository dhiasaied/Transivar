"""Appel des programmes de PostgreSQL."""

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import URL

from transivar_server.config import lire_configuration
from transivar_server.modules.sauvegardes.depot import SauvegardeImpossible

# Sous Windows, aucune fenêtre de commande ne doit s'ouvrir.
OPTIONS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def programme(nom: str) -> str:
    dossier = lire_configuration().pg_bin
    return str(dossier / nom) if dossier else nom


def acces(adresse: URL) -> list[str]:
    return ["-h", str(adresse.host), "-p", str(adresse.port or 5432), "-U", str(adresse.username)]


def environnement(adresse: URL | None = None) -> dict[str, str]:
    """Le mot de passe passe par l'environnement : une commande est visible de tous."""
    mot_de_passe = {"PGPASSWORD": str(adresse.password)} if adresse and adresse.password else {}
    return {**os.environ, "LC_MESSAGES": "C", **mot_de_passe}


def introuvable(nom: str) -> SauvegardeImpossible:
    return SauvegardeImpossible(
        f"Programme PostgreSQL introuvable : {Path(nom).stem}. Réglez TRANSIVAR_PG_BIN."
    )


def executer(commande: list[str], journal: Path, adresse: URL | None = None) -> None:
    """Lance un programme jusqu'à sa fin ; ses messages vont dans ``journal``.

    Un tube resterait ouvert tant que vit un serveur PostgreSQL lancé par ``pg_ctl``.
    """
    with journal.open("wb") as sortie:
        try:
            resultat = subprocess.run(  # noqa: S603
                commande,
                env=environnement(adresse),
                stdin=subprocess.DEVNULL,
                stdout=sortie,
                stderr=subprocess.STDOUT,
                creationflags=OPTIONS,
                check=False,
            )
        except FileNotFoundError:
            raise introuvable(commande[0]) from None
    if resultat.returncode:
        raise SauvegardeImpossible(f"{Path(commande[0]).stem} a échoué : {fin_de(journal)}")


def fin_de(journal: Path) -> str:
    return journal.read_text(encoding="utf-8", errors="replace").strip()[-600:]
