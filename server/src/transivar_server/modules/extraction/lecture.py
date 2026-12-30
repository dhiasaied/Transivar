"""Lance la lecture d'un fichier et reçoit son texte."""

import base64
import json
import logging
import os
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any

from transivar_server.config import lire_configuration

journal = logging.getLogger("transivar.extraction")
DUREE = 180
# Rien d'autre n'est transmis : ni adresse de la base, ni clé maîtresse.
ENVIRONNEMENT = ("SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "LANG")


class LectureImpossible(Exception):
    """Message destiné à l'utilisateur."""


@dataclass(frozen=True)
class PageLue:
    texte: str
    qualite: float = 1.0
    ocr: bool = False
    # JPEG d'une page sans texte, gardé seulement s'il doit être envoyé à l'IA.
    image: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class TexteLu:
    pages: list[PageLue]
    total: int

    @property
    def vide(self) -> bool:
        return not any(page.texte.strip() for page in self.pages)


def _executer(octets: bytes, params: dict[str, Any]) -> dict[str, Any]:
    dossier = lire_configuration().tessdata_dossier.resolve()
    entete = json.dumps(params | {"tessdata": f"{dossier.as_posix()}/"}).encode()
    try:
        resultat = subprocess.run(
            [
                sys.executable,
                "-I",
                "-X",
                "utf8",
                "-m",
                "transivar_server.modules.extraction.lecteur",
            ],
            input=entete + b"\n" + octets,
            capture_output=True,
            timeout=DUREE,
            env={nom: os.environ[nom] for nom in ENVIRONNEMENT if nom in os.environ},
        )
    except subprocess.TimeoutExpired:
        raise LectureImpossible("La lecture du fichier a pris trop de temps.") from None
    if resultat.returncode:
        # Dernière ligne seulement : le nom de l'erreur, sans le contenu du document.
        fin = resultat.stderr.decode(errors="replace").strip().splitlines()[-1:]
        journal.warning("lecture interrompue", extra={"donnees": {"erreur": str(fin)[:200]}})
        raise LectureImpossible("Le fichier est protégé, endommagé ou trop grand pour être lu.")
    contenu: dict[str, Any] = json.loads(resultat.stdout)
    return contenu


def lire_fichier(octets: bytes, mime: str, images: bool = False) -> TexteLu:
    contenu = _executer(octets, {"mime": mime, "images": images})
    return TexteLu([PageLue(**page) for page in contenu["pages"]], contenu["total"])


def dessiner_page(octets: bytes, mime: str, page: int) -> bytes:
    return base64.b64decode(_executer(octets, {"mime": mime, "page": page})["image"])
