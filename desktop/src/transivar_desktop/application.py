"""Démarrage de l'application de bureau."""

import ctypes
import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
from transivar_shared import NOM_APPLICATION, VERSION

from transivar_desktop.noyau.controle import controler
from transivar_desktop.noyau.hors_ligne import ClientPoste
from transivar_desktop.noyau.journal import configurer_journal, installer_filet
from transivar_desktop.noyau.preferences import Preferences
from transivar_desktop.noyau.surveillance import Surveillance
from transivar_desktop.noyau.taches import Executant
from transivar_desktop.theme import STYLE
from transivar_desktop.vues.fenetre_principale import FenetrePrincipale

ICONE = Path(__file__).parent / "ressources" / "transivar.svg"


def preparer(app: QApplication) -> None:
    app.setApplicationName(NOM_APPLICATION)
    app.setApplicationVersion(VERSION)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(str(ICONE)))
    QLocale.setDefault(QLocale(QLocale.Language.French, QLocale.Country.Tunisia))
    # Traduit les boutons et menus fournis par Qt (Annuler, Copier, etc.).
    traduction = QTranslator(app)
    if traduction.load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(traduction)


def signaler_ouverture() -> None:
    """Permet au désinstallateur de demander la fermeture de l'application."""
    if sys.platform == "win32":
        # Gardé par Windows jusqu'à la fin du programme.
        ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\Transivar-poste")


def lancer() -> int:
    app = QApplication(sys.argv)
    preparer(app)
    if len(sys.argv) == 3 and sys.argv[1] == "--controle":
        return controler(Path(sys.argv[2]))
    signaler_ouverture()
    fichier_journal = configurer_journal()
    installer_filet(fichier_journal)
    preferences = Preferences()
    executant = Executant()
    surveillance = Surveillance(preferences.adresse_serveur, executant)
    fenetre = FenetrePrincipale(
        preferences,
        surveillance,
        executant,
        lambda adresse: ClientPoste(adresse, fichier_journal.parent),
    )
    fenetre.show()
    surveillance.demarrer()
    return app.exec()
