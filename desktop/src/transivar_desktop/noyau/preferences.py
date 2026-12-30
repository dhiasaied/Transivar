"""Préférences du poste : aucune donnée secrète ici."""

import sys
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QSettings
from transivar_shared import NOM_APPLICATION

ADRESSE_PAR_DEFAUT = "http://127.0.0.1:8010"
# Écrit par l'installateur, à côté du programme : seul un administrateur peut le changer.
FICHIER_ADRESSE = "serveur.txt"


class AdresseInvalide(ValueError):
    """Adresse refusée ; le message est montré à l'utilisateur."""


def _est_locale(hote: str) -> bool:
    if hote == "localhost":
        return True
    try:
        return ip_address(hote).is_loopback
    except ValueError:
        return False


def normaliser_adresse(saisie: str) -> str:
    """Vérifie l'adresse et impose HTTPS dès que le serveur est sur un autre poste."""
    texte = saisie.strip()
    if not texte:
        raise AdresseInvalide("Indiquez l'adresse du serveur.")
    if "://" not in texte:
        texte = f"https://{texte}"
    texte = texte.removesuffix("/")
    try:
        parties = urlsplit(texte)
        hote, _ = parties.hostname, parties.port
    except ValueError:
        hote, parties = None, None
    if (
        parties is None
        or not hote
        or parties.netloc.endswith(":")
        or any(c.isspace() for c in texte)
        or parties.scheme not in ("http", "https")
        or parties.username is not None
        or parties.path
        or parties.query
        or parties.fragment
    ):
        raise AdresseInvalide(
            "Cette adresse n'est pas valide. Exemple : https://transivar.masociete.tn"
        )
    if parties.scheme == "http" and not _est_locale(hote):
        raise AdresseInvalide(
            "L'adresse doit commencer par https:// pour protéger les données échangées."
        )
    return f"{parties.scheme}://{parties.netloc}"


def adresse_installee() -> str:
    """Adresse choisie à l'installation, tant que l'utilisateur n'en a pas saisi une autre."""
    if getattr(sys, "frozen", False):
        try:
            fichier = Path(sys.executable).parent / FICHIER_ADRESSE
            return normaliser_adresse(fichier.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, AdresseInvalide):
            pass
    return ADRESSE_PAR_DEFAUT


class Preferences:
    def __init__(self, reglages: QSettings | None = None) -> None:
        self._reglages = reglages or QSettings(
            QSettings.Format.IniFormat,
            QSettings.Scope.UserScope,
            NOM_APPLICATION,
            NOM_APPLICATION,
        )

    @property
    def adresse_serveur(self) -> str:
        try:
            return normaliser_adresse(str(self._reglages.value("serveur/adresse", "")))
        except AdresseInvalide:
            return adresse_installee()

    @adresse_serveur.setter
    def adresse_serveur(self, valeur: str) -> None:
        self._reglages.setValue("serveur/adresse", normaliser_adresse(valeur))
        self._reglages.sync()
