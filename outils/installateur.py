"""Prépare l'installateur Windows du poste.

uv run --group installateur python outils/installateur.py construire   crée dist/Transivar
uv run --group installateur python outils/installateur.py emballer     crée l'installateur

Entre les deux, signez dist/Transivar/Transivar.exe si vous avez un certificat.
"""

import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from PySide6.QtCore import QBuffer, QIODevice, QMarginsF, QSize
from PySide6.QtGui import (
    QFont,
    QGuiApplication,
    QImageReader,
    QPageLayout,
    QPageSize,
    QPdfWriter,
    QTextDocument,
)
from transivar_shared import NOM_APPLICATION, VERSION

RACINE = Path(__file__).resolve().parent.parent
WINDOWS = RACINE / "deploy" / "windows"
CONSTRUCTION = RACINE / "build" / "windows"
SORTIE = RACINE / "dist"
PROGRAMME = SORTIE / NOM_APPLICATION
RESSOURCES = RACINE / "desktop" / "src" / "transivar_desktop" / "ressources"
TAILLES = (16, 24, 32, 48, 64, 128, 256)


def creer_icone(cible: Path) -> None:
    """Un fichier .ico contient ici une image PNG par taille."""
    images = []
    for taille in TAILLES:
        lecteur = QImageReader(str(RESSOURCES / "transivar.svg"))
        lecteur.setScaledSize(QSize(taille, taille))
        memoire = QBuffer()
        memoire.open(QIODevice.OpenModeFlag.WriteOnly)
        if not lecteur.read().save(memoire, "PNG"):  # type: ignore[call-overload]
            sys.exit("L'icône n'a pas pu être créée.")
        images.append(bytes(memoire.data().data()))
    entete, position = struct.pack("<HHH", 0, 1, len(images)), 6 + 16 * len(images)
    for taille, image in zip(TAILLES, images, strict=True):
        cote = taille % 256
        entete += struct.pack("<BBBBHHII", cote, cote, 0, 0, 1, 32, len(image), position)
        position += len(image)
    cible.write_bytes(entete + b"".join(images))


def creer_version(cible: Path) -> None:
    """Informations montrées par Windows dans les propriétés du programme."""
    nombres = (*(int(n) for n in VERSION.split(".")), 0)
    textes = {
        "CompanyName": NOM_APPLICATION,
        "FileDescription": NOM_APPLICATION,
        "FileVersion": VERSION,
        "OriginalFilename": f"{NOM_APPLICATION}.exe",
        "ProductName": NOM_APPLICATION,
        "ProductVersion": VERSION,
    }
    lignes = ", ".join(f"StringStruct({c!r}, {v!r})" for c, v in textes.items())
    cible.write_text(
        f"VSVersionInfo(ffi=FixedFileInfo(filevers={nombres}, prodvers={nombres}), kids=["
        f"StringFileInfo([StringTable('040C04B0', [{lignes}])]), "
        "VarFileInfo([VarStruct('Translation', [0x040C, 1200])])])",
        encoding="utf-8",
    )


def creer_guide(cible: Path) -> None:
    markdown = (RACINE / "docs" / "GUIDE.md").read_text(encoding="utf-8")
    # Les liens vers d'autres fichiers du projet ne mènent nulle part sur un poste.
    markdown = re.sub(r"\[([^\]]+)\]\((?!https?:)[^)]*\)", r"\1", markdown)
    # Espaces insécables : la ponctuation reste avec son mot en fin de ligne.
    markdown = re.sub(r"(?<=«) | (?=[»;:?!%])", "\N{NO-BREAK SPACE}", markdown)
    markdown = re.sub(r"`([^`]+)`", r"**\1**", markdown)
    document = QTextDocument()
    document.setDefaultFont(QFont("Segoe UI", 10))
    document.setMarkdown(markdown)
    style = (
        "<style>body { font-family: 'Segoe UI'; font-size: 10pt; } h1 { color: #1D5C96; } "
        "h2 { color: #1D5C96; margin-top: 18px; } th { background: #E8EEF4; } "
        "td, th { padding: 4px; }</style>"
    )
    document.setHtml(document.toHtml().replace("<head>", f"<head>{style}", 1))
    ecrivain = QPdfWriter(str(cible))
    ecrivain.setTitle(f"Guide de {NOM_APPLICATION} {VERSION}")
    ecrivain.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    # Qt ajoute lui-même une marge de deux centimètres.
    ecrivain.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
    document.print_(ecrivain)


def dependances(nom: str, vues: set[str]) -> set[str]:
    """Paquets livrés avec le poste, y compris ceux dont ils dépendent."""
    try:
        exigences = distribution(nom).requires or []
    except PackageNotFoundError:
        return vues
    vues.add(canonicalize_name(nom))
    for exigence in map(Requirement, exigences):
        utile = exigence.marker is None or exigence.marker.evaluate({"extra": ""})
        if utile and canonicalize_name(exigence.name) not in vues:
            dependances(exigence.name, vues)
    return vues


def copier_licences(cible: Path) -> None:
    cible.mkdir()
    lignes = [
        f"{NOM_APPLICATION} contient les logiciels libres suivants.",
        "Qt et PySide6 sont utilisés sous licence LGPL version 3 (LGPL-3.txt et GPL-3.txt).",
        "Leurs fichiers, dans le dossier _internal\\PySide6, peuvent être remplacés par une autre",
        "version compatible. Code source : https://code.qt.io",
        "",
    ]
    for nom in sorted(dependances("transivar-desktop", set())):
        if nom.startswith("transivar"):
            continue
        paquet = distribution(nom)
        donnees = paquet.metadata
        licence = donnees.get("License-Expression") or donnees.get("License") or "voir son fichier"
        lignes.append(
            f"{paquet.metadata['Name']} {paquet.version} : {licence.partition(chr(10))[0]}"
        )
        for fichier in paquet.files or []:
            if "licenses" in fichier.parts and "Qt-Commercial" not in fichier.name:
                shutil.copyfile(str(fichier.locate()), cible / f"{nom}-{fichier.name}")
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", cible / "python-LICENSE.txt")
    lignes.append(f"Python {sys.version.split()[0]} : PSF-2.0")
    for texte in (WINDOWS / "licences").iterdir():
        shutil.copyfile(texte, cible / texte.name)
    (cible / "LISEZ-MOI.txt").write_text("\n".join(lignes) + "\n", encoding="utf-8")


def construire() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
    application = QGuiApplication([])
    CONSTRUCTION.mkdir(parents=True, exist_ok=True)
    creer_icone(CONSTRUCTION / "transivar.ico")
    creer_version(CONSTRUCTION / "version.txt")
    commande = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN"]
    commande += ["--distpath", str(SORTIE), "--workpath", str(CONSTRUCTION)]
    subprocess.run([*commande, str(WINDOWS / "transivar.spec")], check=True)
    creer_guide(PROGRAMME / f"Guide de {NOM_APPLICATION}.pdf")
    copier_licences(PROGRAMME / "Licences")
    application.quit()
    taille = sum(f.stat().st_size for f in PROGRAMME.rglob("*") if f.is_file())
    print(f"{PROGRAMME} : {taille / 1e6:.0f} Mo")


def compilateur() -> str:
    dossiers = [os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")]
    if local := os.environ.get("LOCALAPPDATA"):
        dossiers.append(f"{local}/Programs")
    for dossier in filter(None, dossiers):
        for trouve in sorted(Path(dossier).glob("Inno Setup */ISCC.exe"), reverse=True):
            return str(trouve)
    sys.exit("Installez Inno Setup 7 : https://jrsoftware.org/isdl.php")


def emballer(version: str = VERSION) -> None:
    if not (PROGRAMME / f"{NOM_APPLICATION}.exe").is_file():
        sys.exit("Lancez d'abord « construire ».")
    valeurs = {
        "Version": version,
        "Programme": PROGRAMME,
        "Construction": CONSTRUCTION,
        "Sortie": SORTIE,
    }
    options = [f"/D{nom}={valeur}" for nom, valeur in valeurs.items()]
    subprocess.run([compilateur(), "/Qp", *options, str(WINDOWS / "transivar.iss")], check=True)
    installateur = SORTIE / f"{NOM_APPLICATION}-{version}-installation.exe"
    print(installateur)
    print("SHA-256 :", hashlib.sha256(installateur.read_bytes()).hexdigest())


if __name__ == "__main__":
    actions = {"construire": construire, "emballer": emballer}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        sys.exit(__doc__)
    actions[sys.argv[1]]()
