"""Enregistrement d'un fichier produit ou gardé par le serveur."""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QWidget

from transivar_desktop.noyau.client_api import ClientApi, ErreurApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.vues.composants import informer


def _ecrire(chemin: str, octets: bytes) -> None:
    try:
        Path(chemin).write_bytes(octets)
    except OSError as erreur:
        raise ErreurApi(
            "Le fichier n'a pas pu être enregistré. S'il est ouvert, fermez-le puis réessayez."
        ) from erreur


def enregistrer(
    parent: QWidget, contexte: Contexte, nom: str, lire: Callable[[ClientApi], bytes]
) -> None:
    """Demande où enregistrer, puis télécharge sans bloquer l'écran."""
    choisi, _ = QFileDialog.getSaveFileName(parent, "Enregistrer sous", nom)
    if choisi:
        contexte.executer(
            lambda client: _ecrire(choisi, lire(client)),
            lambda _: informer(parent, f"Fichier enregistré : {choisi}"),
        )
