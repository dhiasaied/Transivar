# Application autonome : lancée par « outils/installateur.py construire ».
from pathlib import Path

RACINE = Path(SPECPATH).parent.parent
PAQUET = RACINE / "desktop" / "src" / "transivar_desktop"
CONSTRUCTION = RACINE / "build" / "windows"
# Rendu logiciel d'OpenGL et parties de Qt que l'application n'utilise pas.
INUTILES = ("opengl32sw", "d3dcompiler", "Qt6Quick", "Qt6Qml", "Qt6Pdf", "Qt6VirtualKeyboard")
# Outils de développement et commandes facultatives des bibliothèques.
EXCLUS = ["PIL", "click", "mypy", "psutil", "pygments", "pytest", "rich", "setuptools", "tkinter"]
EXCLUS += ["transivar_server", "unittest"]

analyse = Analysis(
    [str(PAQUET / "__main__.py")],
    pathex=[str(RACINE / "desktop" / "src"), str(RACINE / "shared" / "src")],
    datas=[(str(PAQUET / "ressources"), "transivar_desktop/ressources")],
    excludes=EXCLUS,
)
analyse.binaries = [b for b in analyse.binaries if not Path(b[0]).name.startswith(INUTILES)]
analyse.datas = [
    d for d in analyse.datas if "translations" not in d[0] or Path(d[0]).name == "qtbase_fr.qm"
]

programme = EXE(
    PYZ(analyse.pure),
    analyse.scripts,
    exclude_binaries=True,
    name="Transivar",
    icon=str(CONSTRUCTION / "transivar.ico"),
    version=str(CONSTRUCTION / "version.txt"),
    console=False,
    upx=False,
)
COLLECT(programme, analyse.binaries, analyse.datas, name="Transivar", upx=False)
