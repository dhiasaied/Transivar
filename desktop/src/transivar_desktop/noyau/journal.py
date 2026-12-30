"""Journal du poste et erreurs imprévues."""

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QMessageBox
from transivar_shared import NOM_APPLICATION


def configurer_journal() -> Path:
    dossier = Path(
        QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
    )
    dossier.mkdir(parents=True, exist_ok=True)
    fichier = dossier / "transivar.log"
    sortie = RotatingFileHandler(fichier, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    logging.basicConfig(
        level=logging.INFO,
        handlers=[sortie],
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # httpx note chaque adresse appelée : inutile et potentiellement sensible.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return fichier


def installer_filet(fichier: Path) -> None:
    """Affiche un message au lieu de fermer l'application sans explication."""
    ouvert = False

    def signaler(
        genre: type[BaseException], erreur: BaseException, trace: TracebackType | None
    ) -> None:
        nonlocal ouvert
        if issubclass(genre, KeyboardInterrupt):
            sys.__excepthook__(genre, erreur, trace)
            return
        logging.getLogger("transivar").critical("erreur imprévue", exc_info=(genre, erreur, trace))
        if ouvert:
            return
        ouvert = True
        try:
            QMessageBox.critical(
                None,
                NOM_APPLICATION,
                "Une erreur imprévue est survenue. Votre dernière action n'a peut-être pas "
                f"été enregistrée.\n\nJournal à transmettre au support :\n{fichier}",
            )
        finally:
            ouvert = False

    sys.excepthook = signaler
