"""Contrôle du poste après une installation : « Transivar.exe --controle rapport.txt »."""

from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PySide6.QtCore import QLibraryInfo, QSize, QTranslator
from PySide6.QtGui import QImageReader
from transivar_shared import NOM_APPLICATION, VERSION

from transivar_desktop.noyau.client_api import ClientApi, ErreurApi, certificats
from transivar_desktop.noyau.copie import CopieLocale
from transivar_desktop.noyau.preferences import Preferences
from transivar_desktop.noyau.surveillance import Situation, interpreter

RESSOURCES = Path(__file__).parent.parent / "ressources"


class Defaut(Exception):
    """Élément du poste absent ou inutilisable."""


def _interface() -> str:
    lecteur = QImageReader(str(RESSOURCES / "transivar.svg"))
    lecteur.setScaledSize(QSize(64, 64))
    if lecteur.read().isNull():
        raise Defaut("Les images du programme ne s'affichent pas.")
    dossier = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if not QTranslator().load("qtbase_fr", dossier):
        raise Defaut("La traduction française est absente.")
    return "images et traduction présentes"


def _copie() -> str:
    with TemporaryDirectory() as dossier:
        copie = CopieLocale.ouvrir(Path(dossier), uuid4())
        copie.fermer()
        if copie.fichier.read_bytes()[:15] == b"SQLite format 3":
            raise Defaut("Le fichier n'est pas chiffré.")
    return "créée, chiffrée et effacée"


def _confiance() -> str:
    nombre = len(certificats().get_ca_certs())
    if not nombre:
        raise Defaut("Windows ne fournit aucune autorité de certification.")
    return f"{nombre} autorités fournies par Windows"


def controler(rapport: Path) -> int:
    """Écrit le rapport. Renvoie 1 si le poste a un défaut, 0 sinon."""
    lignes, code = [f"{NOM_APPLICATION} {VERSION}"], 0
    controles: list[tuple[str, Callable[[], str]]] = [
        ("Interface", _interface),
        ("Copie locale chiffrée", _copie),
        ("Certificats", _confiance),
    ]
    for nom, verifier in controles:
        try:
            lignes.append(f"[OK] {nom} : {verifier()}")
        except Exception as erreur:
            lignes.append(f"[DÉFAUT] {nom} : {erreur}")
            code = 1
    adresse = Preferences().adresse_serveur
    try:
        constat = interpreter(ClientApi(adresse).lire_etat())
        niveau = "OK" if constat.situation is Situation.PRET else "À VOIR"
        lignes.append(f"[{niveau}] Serveur {adresse} : {constat.titre}")
    except ErreurApi as erreur:
        lignes.append(f"[À VOIR] Serveur {adresse} : {erreur.message}")
    rapport.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return code
