"""Recalcule en arrière-plan les échéances qu'aucune modification n'a mises à jour."""

import logging
from threading import Event, Thread

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from transivar_server.modules.echeances.calcul import recalculer_perimes

journal = logging.getLogger("transivar.echeances")
LOT = 50


class Veille:
    def __init__(self, moteur: Engine, intervalle: int) -> None:
        self._moteur, self._intervalle = moteur, intervalle
        self._arret = Event()
        self._fil = Thread(target=self._surveiller, name="echeances", daemon=True)

    def demarrer(self) -> None:
        if self._intervalle:
            self._fil.start()

    def arreter(self) -> None:
        self._arret.set()
        if self._fil.is_alive():
            self._fil.join(timeout=10)

    def _surveiller(self) -> None:
        while not self._arret.wait(self._intervalle):
            try:
                while not self._arret.is_set() and self.passer() == LOT:
                    pass
            except Exception:
                # Base arrêtée ou dossier illisible : nouvel essai au prochain passage.
                journal.exception("calcul des échéances interrompu")

    def passer(self) -> int:
        with Session(self._moteur) as session:
            nombre = recalculer_perimes(session, LOT)
            session.commit()
        return nombre
