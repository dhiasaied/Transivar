"""Clés confiées à Windows : illisibles depuis un autre compte ou un autre poste."""

import ctypes
import sys
from ctypes import POINTER, Structure, byref, c_char, c_void_p, create_string_buffer
from ctypes.wintypes import DWORD

CONTEXTE = b"Transivar, copie locale"
SANS_DIALOGUE = 1


class ProtectionIndisponible(Exception):
    """La clé n'a pas pu être protégée ou relue."""


class _Bloc(Structure):
    _fields_ = [("taille", DWORD), ("donnees", POINTER(c_char))]


def _bloc(octets: bytes) -> _Bloc:
    return _Bloc(len(octets), create_string_buffer(octets, len(octets)))


def _appeler(fonction: str, octets: bytes) -> bytes:
    if sys.platform != "win32":
        raise ProtectionIndisponible("Le travail sans connexion demande Windows.")
    sortie = _Bloc()
    entree, contexte = _bloc(octets), _bloc(CONTEXTE)
    reussi = getattr(ctypes.windll.crypt32, fonction)(
        byref(entree), None, byref(contexte), None, None, SANS_DIALOGUE, byref(sortie)
    )
    if not reussi:
        raise ProtectionIndisponible("Windows refuse de protéger ou de rendre la clé.")
    try:
        return ctypes.string_at(sortie.donnees, sortie.taille)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(sortie.donnees, c_void_p))


def proteger(secret: bytes) -> bytes:
    return _appeler("CryptProtectData", secret)


def rendre(protege: bytes) -> bytes:
    return _appeler("CryptUnprotectData", protege)
