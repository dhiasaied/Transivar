"""Journaux JSON sur la sortie standard, une ligne par événement."""

import io
import json
import logging
import sys
from datetime import UTC, datetime


class FormatJson(logging.Formatter):
    CHAMPS = ("suivi", "methode", "chemin", "statut", "duree_ms")

    def format(self, record: logging.LogRecord) -> str:
        ligne: dict[str, object] = {
            "date": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "niveau": record.levelname,
            "source": record.name,
            "message": record.getMessage(),
        }
        ligne |= {c: getattr(record, c) for c in self.CHAMPS if hasattr(record, c)}
        if record.exc_info:
            ligne["exception"] = self.formatException(record.exc_info)
        return json.dumps(ligne, ensure_ascii=False)


def configurer_journal(niveau: str) -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    sortie = logging.StreamHandler(sys.stdout)
    sortie.setFormatter(FormatJson())
    logging.basicConfig(level=niveau.upper(), handlers=[sortie], force=True)
    # Alembic écrirait deux lignes à chaque contrôle de l'état.
    logging.getLogger("alembic").setLevel(logging.WARNING)
    # Le serveur écrit déjà une ligne par requête, sans les paramètres d'adresse.
    logging.getLogger("uvicorn.access").disabled = True
