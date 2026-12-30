"""Attribue un code de suivi à chaque requête et la journalise."""

import logging
import time
from collections.abc import Callable
from secrets import token_hex

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from transivar_shared import EN_TETE_SUIVI

journal = logging.getLogger("transivar.requetes")


class SuiviRequetes:
    def __init__(self, app: ASGIApp, mesurer: Callable[[str, int, float], None]) -> None:
        self.app, self.mesurer = app, mesurer

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        suivi = token_hex(5).upper()
        scope.setdefault("state", {})["suivi"] = suivi
        debut = time.perf_counter()
        statut = 500

        async def envoyer(message: Message) -> None:
            nonlocal statut
            if message["type"] == "http.response.start":
                statut = message["status"]
                MutableHeaders(scope=message)[EN_TETE_SUIVI] = suivi
            await send(message)

        try:
            await self.app(scope, receive, envoyer)
        finally:
            duree = round((time.perf_counter() - debut) * 1000, 1)
            self.mesurer(scope["path"], statut, duree)
            journal.info(
                "requête",
                extra={
                    "suivi": suivi,
                    "methode": scope["method"],
                    # Sans la chaîne de requête : elle peut contenir un nom ou un numéro.
                    "chemin": scope["path"],
                    "statut": statut,
                    "duree_ms": duree,
                },
            )
