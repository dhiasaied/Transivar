"""Fichiers chiffrés par morceaux : une copie de plusieurs gigaoctets ne tient pas en mémoire.

Chaque fichier a sa clé, tirée de la clé maîtresse et d'un sel. Chaque morceau est numéroté et le
dernier est marqué : un fichier coupé, réordonné ou modifié est refusé à la lecture.
"""

import io
import os
import secrets
import struct
from pathlib import Path
from types import TracebackType
from typing import BinaryIO, Self

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from transivar_server.noyau.securite import cle_derivee

MARQUE = b"TRVSAUV1"
MORCEAU = 1024 * 1024
SCEAU = 16


class CopieIllisible(Exception):
    """Fichier abîmé, ou écrit avec une autre clé maîtresse."""


def _chiffre(sel: bytes, nom: str) -> AESGCM:
    contexte = f"transivar/sauvegardes/{nom}".encode()
    return AESGCM(HKDF(SHA256(), 32, sel, contexte).derive(cle_derivee("sauvegardes")))


def _numero(rang: int, dernier: bool) -> bytes:
    return struct.pack(">QI", rang, dernier)


class Ecriture(io.RawIOBase):
    """Fichier ouvert en écriture ; il n'apparaît sous son nom qu'une fois complet."""

    def __init__(self, chemin: Path, nom: str) -> None:
        self._chemin, self._temporaire = chemin, chemin.with_name(chemin.name + ".tmp")
        sel = secrets.token_bytes(16)
        self._chiffre, self._reste, self._rang = _chiffre(sel, nom), bytearray(), 0
        self._fichier = self._temporaire.open("wb")
        self._fichier.write(MARQUE + sel)

    def writable(self) -> bool:
        return True

    def write(self, donnees: object) -> int:
        octets = memoryview(donnees)  # type: ignore[arg-type]
        self._reste += octets
        # Le dernier morceau est marqué comme tel : on en garde toujours un en attente.
        while len(self._reste) > MORCEAU:
            self._sceller(bytes(self._reste[:MORCEAU]), dernier=False)
            del self._reste[:MORCEAU]
        return octets.nbytes

    def _sceller(self, morceau: bytes, dernier: bool) -> None:
        self._fichier.write(self._chiffre.encrypt(_numero(self._rang, dernier), morceau, None))
        self._rang += 1

    def __exit__(
        self,
        genre: type[BaseException] | None,
        erreur: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        with self._fichier:
            if genre is None:
                self._sceller(bytes(self._reste), dernier=True)
                self._fichier.flush()
                os.fsync(self._fichier.fileno())
        if genre is None:
            self._temporaire.replace(self._chemin)
        else:
            self._temporaire.unlink(missing_ok=True)

    def __enter__(self) -> Self:
        return self


class Lecture(io.RawIOBase):
    def __init__(self, fichier: BinaryIO, nom: str) -> None:
        entete = fichier.read(len(MARQUE) + 16)
        if entete[: len(MARQUE)] != MARQUE:
            raise CopieIllisible(f"{nom} n'est pas une copie Transivar")
        self._fichier, self._nom = fichier, nom
        self._chiffre, self._rang = _chiffre(entete[len(MARQUE) :], nom), 0
        self._suivant = fichier.read(MORCEAU + SCEAU)
        self._clair = memoryview(b"")
        self._fini = False

    def readable(self) -> bool:
        return True

    def readinto(self, tampon: object) -> int:
        while not self._clair and not self._fini:
            morceau, self._suivant = self._suivant, self._fichier.read(MORCEAU + SCEAU)
            self._fini = not self._suivant
            try:
                clair = self._chiffre.decrypt(_numero(self._rang, self._fini), morceau, None)
            except InvalidTag:
                raise CopieIllisible(
                    f"{self._nom} est abîmé ou vient d'une autre clé maîtresse"
                ) from None
            self._clair, self._rang = memoryview(clair), self._rang + 1
        cible = memoryview(tampon)  # type: ignore[arg-type]
        nombre = min(len(cible), len(self._clair))
        cible[:nombre] = self._clair[:nombre]
        self._clair = self._clair[nombre:]
        return nombre
