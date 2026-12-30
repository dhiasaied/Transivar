"""Ce que partagent tous les écrans : client, tâches et utilisateur connecté."""

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal
from transivar_shared.acces import Permission, Profil

from transivar_desktop.noyau.client_api import ClientApi, ErreurApi, SessionExpiree
from transivar_desktop.noyau.taches import Executant

if TYPE_CHECKING:
    from transivar_desktop.noyau.synchronisation import Synchronisation

journal = logging.getLogger("transivar.ecrans")


def message_erreur(erreur: Exception) -> str:
    if not isinstance(erreur, ErreurApi):
        journal.error("erreur imprévue sur le poste", exc_info=erreur)
        return "Une erreur est survenue sur ce poste. Elle est inscrite dans son journal."
    lignes = [erreur.message]
    lignes += [f"• {d.message}" for d in erreur.details if d.message != erreur.message]
    if erreur.suivi and erreur.code in (None, "interne"):
        lignes.append(f"Code de suivi : {erreur.suivi}")
    return "\n".join(lignes)


def _si_ouvert(action: Callable[[], None]) -> None:
    """Ignore une réponse arrivée après la fermeture de l'écran qui l'attendait."""
    try:
        action()
    except RuntimeError as erreur:
        if "already deleted" not in str(erreur):
            raise


class Contexte(QObject):
    # Dossier à afficher, avec le nom de l'onglet voulu.
    dossier_demande = Signal(object, str)
    # Titre de l'écran à afficher.
    ecran_demande = Signal(str)
    session_expiree = Signal(str)
    profil_change = Signal(object)
    # Erreur sans écran pour l'afficher à côté de l'action.
    erreur = Signal(str)

    def __init__(self, client: ClientApi, executant: Executant) -> None:
        super().__init__()
        self.client = client
        self._executant = executant
        self.profil: Profil | None = None
        # Absente quand le poste ne travaille qu'en ligne.
        self.synchronisation: Synchronisation | None = None

    def peut(self, permission: Permission) -> bool:
        return self.profil is not None and self.profil.peut(permission)

    def definir_profil(self, profil: Profil) -> None:
        self.profil = profil
        self.profil_change.emit(profil)

    def executer[T](
        self,
        travail: Callable[[ClientApi], T],
        succes: Callable[[T], None],
        echec: Callable[[Exception], None] | None = None,
    ) -> None:
        client, profil = self.client, self.profil

        def reussir(resultat: T) -> None:
            if client is self.client:
                _si_ouvert(lambda: succes(resultat))

        def echouer(erreur: Exception) -> None:
            if client is not self.client:
                return
            if isinstance(erreur, SessionExpiree) and profil is not None:
                # Plusieurs appels peuvent échouer ensemble : un seul message suffit.
                if self.profil is not None:
                    self.profil = None
                    self.session_expiree.emit(erreur.message)
                return
            if echec:
                _si_ouvert(lambda: echec(erreur))
            else:
                self.erreur.emit(message_erreur(erreur))

        self._executant.lancer(lambda: travail(client), reussir, echouer)
