"""Compte les requêtes en mémoire, puis les range dans la base chaque minute."""

import logging
import os
import socket
from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from threading import Event, Lock, Thread

from sqlalchemy import Engine, delete
from sqlalchemy.dialects.postgresql import array, insert

from transivar_server.modules.supervision.modeles import MesureRequetes
from transivar_server.noyau.modeles import maintenant

journal = logging.getLogger("transivar.supervision")
# Durées en millisecondes ; la dernière tranche contient tout ce qui dépasse.
TRANCHES = (50, 100, 200, 500, 1000, 2000, 5000, 10_000)
CONSERVATION = timedelta(days=30)
INTERVALLE = 60


@dataclass
class Minute:
    nombre: int = 0
    erreurs: int = 0
    durees: list[int] = field(default_factory=lambda: [0] * (len(TRANCHES) + 1))


class Compteur:
    def __init__(self) -> None:
        self._verrou = Lock()
        self._minutes: dict[datetime, Minute] = {}

    def noter(self, chemin: str, statut: int, duree_ms: float) -> None:
        # Les contrôles de santé, très rapides, fausseraient les durées.
        if "/systeme/" in chemin:
            return
        cle = maintenant().replace(second=0, microsecond=0)
        with self._verrou:
            minute = self._minutes.setdefault(cle, Minute())
            minute.nombre += 1
            minute.erreurs += statut >= 500
            minute.durees[bisect_left(TRANCHES, duree_ms)] += 1

    def retirer(self) -> dict[datetime, Minute]:
        with self._verrou:
            minutes, self._minutes = self._minutes, {}
        return minutes

    def remettre(self, minutes: dict[datetime, Minute]) -> None:
        """Rend des mesures que la base n'a pas pu prendre, sans dépasser une heure."""
        limite = maintenant() - timedelta(hours=1)
        with self._verrou:
            for cle, minute in minutes.items():
                if cle < limite:
                    continue
                actuelle = self._minutes.setdefault(cle, Minute())
                actuelle.nombre += minute.nombre
                actuelle.erreurs += minute.erreurs
                actuelle.durees = [
                    a + b for a, b in zip(actuelle.durees, minute.durees, strict=True)
                ]


class Releve:
    """Range les mesures en arrière-plan."""

    def __init__(self, moteur: Engine, compteur: Compteur, intervalle: int = INTERVALLE) -> None:
        self._moteur, self._compteur, self._intervalle = moteur, compteur, intervalle
        self._instance = f"{socket.gethostname()[:60]}-{os.getpid()}"
        self._arret = Event()
        self._fil = Thread(target=self._surveiller, name="mesures", daemon=True)

    def demarrer(self) -> None:
        if self._intervalle:
            self._fil.start()

    def arreter(self) -> None:
        self._arret.set()
        if self._fil.is_alive():
            self._fil.join(timeout=10)

    def _surveiller(self) -> None:
        arrete = False
        while not arrete:
            arrete = self._arret.wait(self._intervalle)
            try:
                self.passer()
            except Exception:
                journal.warning("mesures non enregistrées", exc_info=True)

    def passer(self) -> None:
        minutes = self._compteur.retirer()
        if not minutes:
            return
        table = MesureRequetes.__table__
        ajout = insert(MesureRequetes)
        nouvelle = ajout.excluded
        # Une minute peut être rangée en deux fois : les nombres s'additionnent.
        durees = [table.c.durees[i + 1] + nouvelle.durees[i + 1] for i in range(len(TRANCHES) + 1)]
        requete = ajout.on_conflict_do_update(
            index_elements=["minute", "instance"],
            set_={
                "nombre": table.c.nombre + nouvelle.nombre,
                "erreurs": table.c.erreurs + nouvelle.erreurs,
                "durees": array(durees),
            },
        )
        try:
            with self._moteur.begin() as connexion:
                connexion.execute(
                    requete,
                    [
                        {
                            "minute": cle,
                            "instance": self._instance,
                            "nombre": m.nombre,
                            "erreurs": m.erreurs,
                            "durees": m.durees,
                        }
                        for cle, m in minutes.items()
                    ],
                )
                limite = maintenant() - CONSERVATION
                connexion.execute(delete(MesureRequetes).where(MesureRequetes.minute < limite))
        except Exception:
            self._compteur.remettre(minutes)
            raise
