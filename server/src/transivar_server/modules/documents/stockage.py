"""Contrôle et rangement des fichiers, chiffrés sur le disque."""

import io
import os
from pathlib import Path
from uuid import UUID
from zipfile import BadZipFile, ZipFile

from transivar_shared.documents import FORMATS
from transivar_shared.erreurs import CodeErreur

from transivar_server.config import lire_configuration
from transivar_server.noyau.depot import champ_refuse
from transivar_server.noyau.erreurs import ErreurMetier
from transivar_server.noyau.securite import chiffrer, dechiffrer

USAGE = "documents"


def _type_archive(octets: bytes) -> str | None:
    try:
        with ZipFile(io.BytesIO(octets)) as archive:
            noms = set(archive.namelist())
    except BadZipFile:
        return None
    if any(nom.lower().endswith("vbaproject.bin") for nom in noms):
        raise champ_refuse("fichier", "Les fichiers contenant des macros sont refusés.")
    if "xl/workbook.xml" in noms:
        return FORMATS["xlsx"]
    return FORMATS["docx"] if "word/document.xml" in noms else None


def reconnaitre(nom: str, octets: bytes) -> str:
    """Type réel du fichier, lu dans son contenu et comparé à son extension."""
    if octets.startswith(b"%PDF-"):
        mime: str | None = FORMATS["pdf"]
    elif octets.startswith(b"\xff\xd8\xff"):
        mime = FORMATS["jpg"]
    elif octets.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = FORMATS["png"]
    else:
        mime = _type_archive(octets)
    if mime is None:
        raise champ_refuse("fichier", "Formats acceptés : PDF, JPEG, PNG, XLSX et DOCX.")
    if FORMATS.get(Path(nom).suffix.lower().lstrip(".")) != mime:
        raise champ_refuse("fichier", "L'extension ne correspond pas au contenu du fichier.")
    return mime


def nettoyer_nom(nom: str | None) -> str:
    """Garde le nom seul, sans dossier ni caractère interdit sous Windows."""
    base = (nom or "document").replace("\\", "/").rsplit("/", 1)[-1]
    propre = "".join(c for c in base if c.isprintable() and c not in '<>:"|?*').strip(" .")
    racine, point, extension = propre.rpartition(".")
    return f"{racine[:180]}{point}{extension[:10]}" if point else propre[:190] or "document"


def chemin(id_: UUID, dossier: Path | None = None) -> Path:
    """``dossier`` permet de lire une sauvegarde au lieu des documents du serveur."""
    racine = dossier or lire_configuration().documents_dossier
    return racine / id_.hex[:2] / f"{id_.hex}.bin"


def enregistrer(id_: UUID, octets: bytes) -> None:
    cible = chemin(id_)
    cible.parent.mkdir(parents=True, exist_ok=True)
    # Écrit à côté puis renommé : une coupure ne laisse pas de fichier incomplet.
    temporaire = cible.with_suffix(".tmp")
    with temporaire.open("wb") as fichier:
        fichier.write(chiffrer(octets, USAGE, str(id_)))
        fichier.flush()
        os.fsync(fichier.fileno())
    temporaire.replace(cible)


def retirer(id_: UUID) -> None:
    chemin(id_).unlink(missing_ok=True)


def relire(id_: UUID, dossier: Path | None = None) -> bytes:
    try:
        return dechiffrer(chemin(id_, dossier).read_bytes(), USAGE, str(id_))
    except FileNotFoundError:
        raise ErreurMetier(
            "Ce fichier est absent du serveur. Prévenez l'administrateur.",
            CodeErreur.INTROUVABLE,
            404,
        ) from None
