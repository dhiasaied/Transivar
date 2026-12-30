"""Surveille le serveur et résume son état pour l'utilisateur."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum, auto

from PySide6.QtCore import QObject, QTimer, Signal
from transivar_shared import VERSION_API
from transivar_shared.systeme import EtatBase, EtatServeur, EtatStructure

from transivar_desktop.noyau.client_api import ClientApi, ErreurApi, ServeurInjoignable
from transivar_desktop.noyau.taches import Executant

journal = logging.getLogger("transivar.surveillance")


class Situation(Enum):
    INCONNUE = auto()
    PRET = auto()
    LIMITE = auto()
    HORS_LIGNE = auto()


@dataclass(frozen=True)
class Constat:
    situation: Situation
    titre: str
    conseil: str
    etat: EtatServeur | None = None
    suivi: str | None = None
    heure: datetime | None = None


PREMIER_CONSTAT = Constat(
    Situation.INCONNUE, "Connexion au serveur en cours", "Le premier contrôle est en cours."
)


def interpreter(etat: EtatServeur) -> Constat:
    def constat(situation: Situation, titre: str, conseil: str) -> Constat:
        return Constat(situation, titre, conseil, etat, heure=datetime.now())

    if etat.version_api != VERSION_API:
        ancien = "ce poste" if etat.version_api > VERSION_API else "le serveur"
        return constat(
            Situation.LIMITE,
            "Versions incompatibles",
            f"Demandez à votre administrateur de mettre à jour {ancien}.",
        )
    if etat.base is not EtatBase.DISPONIBLE:
        return constat(
            Situation.LIMITE,
            "Base de données indisponible",
            "Le serveur répond, mais pas sa base. Prévenez votre administrateur.",
        )
    if etat.structure is not EtatStructure.A_JOUR:
        return constat(
            Situation.LIMITE,
            "Mise à jour de la base à terminer",
            "Un administrateur doit lancer la migration sur le serveur.",
        )
    return constat(Situation.PRET, "Tout fonctionne", "Le serveur et la base répondent.")


class Surveillance(QObject):
    constat_change = Signal(object)
    controle_en_cours = Signal(bool)

    INTERVALLE_MS = 15_000

    def __init__(
        self,
        adresse: str,
        executant: Executant,
        fabrique: Callable[[str], ClientApi] = ClientApi,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._executant = executant
        self._fabrique = fabrique
        self._client = fabrique(adresse)
        self._occupe = False
        self.constat = PREMIER_CONSTAT
        self._minuterie = QTimer(self, interval=self.INTERVALLE_MS)
        self._minuterie.timeout.connect(self.controler)

    def demarrer(self) -> None:
        self._minuterie.start()
        self.controler()

    def arreter(self) -> None:
        self._minuterie.stop()

    @property
    def adresse(self) -> str:
        return self._client.adresse

    def changer_adresse(self, adresse: str) -> None:
        self._client = self._fabrique(adresse)
        self._occupe = False
        self._publier(PREMIER_CONSTAT)
        self.controler()

    def controler(self) -> None:
        if self._occupe:
            return
        self._occupe = True
        self.controle_en_cours.emit(True)
        client = self._client

        def recevoir(constat: Constat) -> None:
            # Réponse d'une ancienne adresse : elle ne concerne plus ce serveur.
            if client is self._client:
                self._occupe = False
                self.controle_en_cours.emit(False)
                self._publier(constat)

        self._executant.lancer(
            client.lire_etat,
            lambda etat: recevoir(interpreter(etat)),
            lambda erreur: recevoir(self._constater_echec(erreur)),
        )

    @staticmethod
    def _constater_echec(erreur: Exception) -> Constat:
        maintenant = datetime.now()
        if isinstance(erreur, ServeurInjoignable):
            return Constat(
                Situation.HORS_LIGNE,
                "Serveur injoignable",
                f"{erreur.message} Vérifiez le réseau ou l'adresse du serveur.",
                heure=maintenant,
            )
        if isinstance(erreur, ErreurApi):
            return Constat(
                Situation.LIMITE,
                "Le serveur signale un problème",
                erreur.message,
                suivi=erreur.suivi,
                heure=maintenant,
            )
        journal.error("contrôle du serveur en échec", exc_info=erreur)
        return Constat(
            Situation.LIMITE,
            "Contrôle impossible",
            "Une erreur est survenue sur ce poste. Elle est inscrite dans son journal.",
            heure=maintenant,
        )

    def _publier(self, constat: Constat) -> None:
        self.constat = constat
        self.constat_change.emit(constat)
