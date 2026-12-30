"""Dialogue avec l'API Transivar. À appeler hors du fil de l'interface."""

import platform
import ssl
from collections.abc import Hashable
from functools import cache, lru_cache
from threading import Lock
from typing import Any, cast

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError
from transivar_shared import EN_TETE_SUIVI, VERSION
from transivar_shared.acces import DemandeConnexion, DemandeRenouvellement, Jetons, Profil
from transivar_shared.erreurs import CodeErreur, DetailErreur, ReponseErreur
from transivar_shared.systeme import EtatServeur

# Réponses d'un intermédiaire sans serveur derrière lui, ou d'un serveur sans base.
INDISPONIBLE = (502, 503, 504)


class ErreurApi(Exception):
    """Échec d'un appel, avec un message destiné à l'utilisateur."""

    def __init__(
        self,
        message: str,
        suivi: str | None = None,
        code: CodeErreur | None = None,
        details: list[DetailErreur] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.suivi = suivi
        self.code = code
        self.details = details or []


class ServeurInjoignable(ErreurApi):
    """Aucune réponse : le poste est hors ligne ou l'adresse est fausse."""


class SessionExpiree(ErreurApi):
    """L'utilisateur doit se reconnecter."""


@lru_cache
def certificats() -> ssl.SSLContext:
    # Magasin de Windows : il contient aussi l'autorité interne de l'entreprise.
    return ssl.create_default_context()


@cache
def _adaptateur(modele: Any) -> Any:
    return TypeAdapter(modele)


class ClientApi:
    def __init__(self, adresse: str, transport: httpx.BaseTransport | None = None) -> None:
        self.adresse = adresse
        # En mémoire seulement : fermer l'application ferme la session.
        self._jetons: Jetons | None = None
        self._verrou = Lock()
        nom_poste = platform.node().encode("ascii", "replace").decode()
        self._http = httpx.Client(
            base_url=f"{adresse}/api/v1",
            timeout=httpx.Timeout(60, connect=5),
            verify=certificats(),
            transport=transport,
            headers={"User-Agent": f"Transivar/{VERSION}", "X-Poste": nom_poste},
        )

    def _transmettre(self, methode: str, chemin: str, **options: Any) -> httpx.Response:
        try:
            reponse = self._http.request(methode, chemin, **options)
        except httpx.TimeoutException as erreur:
            raise ServeurInjoignable("Le serveur met trop de temps à répondre.") from erreur
        except httpx.TransportError as erreur:
            raise ServeurInjoignable(f"Le serveur {self.adresse} est injoignable.") from erreur
        if reponse.is_success:
            return reponse
        if reponse.status_code in INDISPONIBLE:
            raise ServeurInjoignable("Le serveur ou sa base de données ne répond pas.")
        try:
            detail = ReponseErreur.model_validate_json(reponse.content)
        except ValidationError:
            # Réponse d'un intermédiaire (proxy) : elle n'a pas notre format.
            raise ErreurApi(
                f"Réponse inattendue du serveur (code {reponse.status_code}).",
                reponse.headers.get(EN_TETE_SUIVI),
            ) from None
        raise ErreurApi(detail.message, detail.suivi, detail.code, detail.details)

    def _appeler(self, methode: str, chemin: str, **options: Any) -> httpx.Response:
        """Appel authentifié ; renouvelle une fois l'accès s'il a expiré."""
        jetons = self._jetons
        if jetons is None:
            raise SessionExpiree("Connectez-vous pour continuer.")
        try:
            return self._transmettre(methode, chemin, headers=_porteur(jetons), **options)
        except ErreurApi as erreur:
            if erreur.code is not CodeErreur.NON_AUTHENTIFIE:
                raise
        return self._transmettre(
            methode, chemin, headers=_porteur(self._renouveler(jetons)), **options
        )

    def _renouveler(self, perimes: Jetons) -> Jetons:
        # Un seul échange à la fois : le jeton de renouvellement ne sert qu'une fois.
        with self._verrou:
            if self._jetons is None:
                raise SessionExpiree("Connectez-vous pour continuer.")
            if self._jetons is not perimes:
                return self._jetons
            demande = DemandeRenouvellement(renouvellement=perimes.renouvellement)
            try:
                reponse = self._transmettre(
                    "POST", "/connexion/renouveler", json=demande.model_dump()
                )
            except ErreurApi as erreur:
                if erreur.code is CodeErreur.NON_AUTHENTIFIE:
                    self._jetons = None
                    raise SessionExpiree(erreur.message, erreur.suivi, erreur.code) from None
                raise
            self._jetons = Jetons.model_validate_json(reponse.content)
            return self._jetons

    def lire_etat(self) -> EtatServeur:
        reponse = self._transmettre("GET", "/systeme/etat", timeout=8)
        try:
            return EtatServeur.model_validate_json(reponse.content)
        except ValidationError:
            raise ErreurApi("Cette adresse ne correspond pas à un serveur Transivar.") from None

    def connecter(self, demande: DemandeConnexion) -> Profil:
        reponse = self._transmettre("POST", "/connexion", json=demande.model_dump())
        self._jetons = Jetons.model_validate_json(reponse.content)
        return self._jetons.profil

    def deconnecter(self) -> None:
        """Ferme la session sur ce poste, même si le serveur ne répond pas."""
        try:
            if self._jetons:
                self._appeler("POST", "/connexion/fermer", timeout=5)
        except ErreurApi:
            pass
        finally:
            self._jetons = None

    def lire[T](self, chemin: str, modele: type[T], **parametres: Any) -> T:
        return self.envoyer("GET", chemin, modele, **parametres)

    def envoyer[T](
        self,
        methode: str,
        chemin: str,
        modele: type[T],
        corps: BaseModel | None = None,
        fichiers: dict[str, tuple[str, bytes]] | None = None,
        formulaire: dict[str, str] | None = None,
        **parametres: Any,
    ) -> T:
        """``modele`` décrit la réponse attendue ; ``type(None)`` si elle est vide."""
        reponse = self._appeler(
            methode,
            chemin,
            params={c: v for c, v in parametres.items() if v not in (None, "")},
            json=corps.model_dump(mode="json") if corps else None,
            files=fichiers,
            data=formulaire,
        )
        if modele is type(None):
            return None
        try:
            lecture = _adaptateur(cast("Hashable", modele)).validate_json(reponse.content)
            return cast("T", lecture)
        except ValidationError as erreur:
            raise ErreurApi(
                "La réponse du serveur est illisible. Vérifiez les versions installées.",
                reponse.headers.get(EN_TETE_SUIVI),
            ) from erreur

    def telecharger(self, chemin: str, **parametres: Any) -> bytes:
        return self._appeler("GET", chemin, params=parametres).content


def _porteur(jetons: Jetons) -> dict[str, str]:
    return {"Authorization": f"Bearer {jetons.acces}"}
