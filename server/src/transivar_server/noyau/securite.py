"""Chiffrement des données sensibles, mots de passe, jetons et codes temporaires."""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from functools import lru_cache
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import Dialect, LargeBinary, TypeDecorator

from transivar_server.config import lire_configuration

# Placé devant chaque donnée chiffrée : permettra de changer de clé sans ambiguïté.
FORMAT = b"\x01"


@lru_cache(maxsize=8)
def cle_derivee(usage: str) -> bytes:
    """Une clé par usage, toutes issues de la clé maîtresse."""
    maitresse = lire_configuration().cle_maitresse_octets
    return HKDF(SHA256(), 32, None, f"transivar/{usage}".encode()).derive(maitresse)


def chiffrer(donnees: bytes, usage: str, contexte: str) -> bytes:
    nonce = secrets.token_bytes(12)
    return FORMAT + nonce + AESGCM(cle_derivee(usage)).encrypt(nonce, donnees, contexte.encode())


def dechiffrer(donnees: bytes, usage: str, contexte: str) -> bytes:
    if donnees[:1] != FORMAT:
        raise ValueError("format de chiffrement inconnu")
    return AESGCM(cle_derivee(usage)).decrypt(donnees[1:13], donnees[13:], contexte.encode())


def empreinte(valeur: str, usage: str) -> str:
    """Empreinte à clé : retrouve une valeur exacte sans la déchiffrer."""
    return hmac.new(cle_derivee(usage), valeur.encode(), hashlib.sha256).hexdigest()


class TexteChiffre(TypeDecorator[str]):
    """Colonne lisible par l'application, illisible dans la base et ses sauvegardes."""

    impl = LargeBinary
    cache_ok = True

    def __init__(self, contexte: str = "") -> None:
        super().__init__()
        self.contexte = contexte

    def process_bind_param(self, value: str | None, dialect: Dialect) -> bytes | None:
        return None if value is None else chiffrer(value.encode(), "colonnes", self.contexte)

    def process_result_value(self, value: Any, dialect: Dialect) -> str | None:
        if value is None:
            return None
        return dechiffrer(bytes(value), "colonnes", self.contexte).decode()


_hacheur = PasswordHasher()


def hacher(mot_de_passe: str) -> str:
    return _hacheur.hash(mot_de_passe)


@lru_cache
def _hachage_factice() -> str:
    return hacher(secrets.token_urlsafe())


def mot_de_passe_correct(mot_de_passe: str, hachage: str | None) -> bool:
    """Prend le même temps pour un compte inconnu, afin de ne pas révéler son absence."""
    try:
        _hacheur.verify(hachage or _hachage_factice(), mot_de_passe)
    except (VerificationError, InvalidHashError):
        return False
    return hachage is not None


def creer_jeton() -> str:
    return secrets.token_urlsafe(32)


def empreinte_jeton(jeton: str) -> str:
    # Un jeton est déjà aléatoire : une empreinte simple suffit.
    return hashlib.sha256(jeton.encode()).hexdigest()


def creer_secret_totp() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_totp(secret: str, pas: int) -> str:
    """Code à six chiffres (RFC 6238, SHA-1, 30 secondes)."""
    condense = hmac.new(base64.b32decode(secret), struct.pack(">Q", pas), "sha1").digest()
    debut = condense[-1] & 15
    nombre = struct.unpack(">I", condense[debut : debut + 4])[0] & 0x7FFFFFFF
    return f"{nombre % 1_000_000:06d}"


def pas_totp_valide(secret: str, code: str, dernier_pas: int | None) -> int | None:
    """Renvoie la période du code ; un code déjà utilisé est refusé."""
    saisi = "".join(code.split()).encode()
    actuel = int(time.time()) // 30
    for pas in (actuel - 1, actuel, actuel + 1):
        if hmac.compare_digest(code_totp(secret, pas).encode(), saisi):
            return pas if dernier_pas is None or pas > dernier_pas else None
    return None
