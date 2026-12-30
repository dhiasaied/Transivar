"""Exécute un travail lent sans bloquer l'interface."""

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot


class _Signaux(QObject):
    succes = Signal(object)
    echec = Signal(object)


class _Travail(QRunnable):
    def __init__(self, travail: Callable[[], Any], signaux: _Signaux) -> None:
        super().__init__()
        self._travail = travail
        self._signaux = signaux

    def run(self) -> None:
        try:
            resultat = self._travail()
        except Exception as erreur:
            self._signaux.echec.emit(erreur)
        else:
            self._signaux.succes.emit(resultat)


class Executant(QObject):
    """Lance des travaux et rend leur résultat dans le fil de l'interface."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._bassin = QThreadPool(self)
        self._en_cours: set[_Livraison] = set()

    def lancer[T](
        self,
        travail: Callable[[], T],
        succes: Callable[[T], None],
        echec: Callable[[Exception], None],
    ) -> None:
        livraison = _Livraison(succes, echec, self._en_cours.discard)
        self._en_cours.add(livraison)
        self._bassin.start(_Travail(travail, livraison.signaux))

    def terminer(self) -> None:
        """Abandonne les résultats attendus puis laisse finir les travaux lancés."""
        for livraison in self._en_cours:
            livraison.annuler()
        self._bassin.clear()
        self._bassin.waitForDone(11_000)


class _Livraison(QObject):
    """Reçoit le résultat dans le fil où elle a été créée, celui de l'interface."""

    def __init__(
        self,
        succes: Callable[[Any], None],
        echec: Callable[[Exception], None],
        fin: Callable[["_Livraison"], None],
    ) -> None:
        super().__init__()
        self._succes, self._echec, self._fin = succes, echec, fin
        self._annulee = False
        self.signaux = _Signaux()
        self.signaux.succes.connect(self._reussir, Qt.ConnectionType.QueuedConnection)
        self.signaux.echec.connect(self._echouer, Qt.ConnectionType.QueuedConnection)

    def annuler(self) -> None:
        self._annulee = True

    @Slot(object)
    def _reussir(self, resultat: object) -> None:
        self._fin(self)
        if not self._annulee:
            self._succes(resultat)

    @Slot(object)
    def _echouer(self, erreur: Exception) -> None:
        self._fin(self)
        if not self._annulee:
            self._echec(erreur)
