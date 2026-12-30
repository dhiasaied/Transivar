"""Décide quand synchroniser et résume la situation du poste pour les écrans."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from PySide6.QtCore import QObject, Signal
from transivar_shared.acces import Profil

from transivar_desktop.noyau.contexte import Contexte, message_erreur
from transivar_desktop.noyau.copie import Bilan, CopieLocale, Saisie
from transivar_desktop.noyau.hors_ligne import ClientPoste
from transivar_desktop.noyau.surveillance import Constat, Situation, Surveillance

journal = logging.getLogger("transivar.synchronisation")

# Fréquence de mise à jour de la copie quand tout fonctionne.
INTERVALLE = timedelta(minutes=5)


class Synchronisation(QObject):
    """Vit dans le fil de l'interface ; la copie est lue et écrite dans un autre."""

    etat_change = Signal()
    # Saisies envoyées ou retour en ligne : les écrans ouverts sont à relire.
    terminee = Signal(object)
    _copie_change = Signal()

    def __init__(self, contexte: Contexte, surveillance: Surveillance) -> None:
        super().__init__(contexte)
        self._contexte, self._surveillance = contexte, surveillance
        self.en_cours = False
        self.erreur = ""
        # Dernier état lu dans la copie.
        self.saisies: list[Saisie] = []
        self.copie_du: datetime | None = None
        self._derniere: datetime | None = None
        contexte.synchronisation = self
        contexte.profil_change.connect(self._accueillir)
        surveillance.constat_change.connect(self._suivre)
        self._copie_change.connect(self.actualiser)

    @property
    def client(self) -> ClientPoste | None:
        client = self._contexte.client
        return client if isinstance(client, ClientPoste) and client.copie else None

    @property
    def local(self) -> bool:
        return self.client is not None and self.client.local

    @property
    def a_reconnecter(self) -> bool:
        return self.client is not None and self.client.a_reconnecter

    @property
    def serveur_pret(self) -> bool:
        return self._surveillance.constat.situation is Situation.PRET

    def avec_copie[T](
        self, travail: Callable[[CopieLocale], T], succes: Callable[[T], None]
    ) -> None:
        client = self.client
        copie = client.copie if client else None
        if copie:
            self._contexte.executer(lambda _: travail(copie), succes)

    def actualiser(self) -> None:
        def montrer(lu: tuple[list[Saisie], datetime | None]) -> None:
            self.saisies, self.copie_du = lu
            self.etat_change.emit()

        self.avec_copie(lambda copie: (copie.saisies(), copie.synchronisee_le), montrer)

    def changer(self, travail: Callable[[CopieLocale], None]) -> None:
        """Modifie une saisie en attente, puis tente aussitôt de l'envoyer."""

        def suivre(_: None) -> None:
            self.actualiser()
            self.synchroniser()

        self.avec_copie(travail, suivre)

    def _accueillir(self, _: Profil) -> None:
        self.erreur, self._derniere = "", None
        self.saisies, self.copie_du = [], None
        client = self.client
        if client:
            # Appelé depuis d'autres fils : le signal ramène le travail dans celui-ci.
            client.au_changement = self._copie_change.emit
            self.actualiser()
            if not client.local or self.serveur_pret:
                self.synchroniser()

    def _suivre(self, constat: Constat) -> None:
        client = self.client
        if client is None:
            return
        if constat.situation is Situation.HORS_LIGNE:
            if not client.local:
                self._contexte.executer(lambda _: client.passer_en_local(), lambda _: None)
        elif constat.situation is Situation.PRET:
            perimee = self._derniere is None or datetime.now(UTC) - self._derniere > INTERVALLE
            if client.local or perimee or any(s.etat == "attente" for s in self.saisies):
                self.synchroniser()

    def synchroniser(self) -> None:
        client = self.client
        if client is None or self.en_cours or client.a_reconnecter:
            return
        self.en_cours = True
        avant = client.local
        self.etat_change.emit()

        def reussir(bilan: Bilan | None) -> None:
            self.en_cours = False
            if bilan is not None:
                self.erreur, self._derniere = "", datetime.now(UTC)
                if bilan.envoyees or avant:
                    self.terminee.emit(bilan)
            self.actualiser()

        def echouer(erreur: Exception) -> None:
            self.en_cours = False
            self.erreur = message_erreur(erreur)
            journal.warning("synchronisation interrompue : %s", self.erreur)
            self.actualiser()

        self._contexte.executer(lambda _: client.synchroniser(), reussir, echouer)
