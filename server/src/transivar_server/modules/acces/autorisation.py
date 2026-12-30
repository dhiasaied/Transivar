"""Identifie l'utilisateur de chaque requête et contrôle ses droits."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import ColumnElement, select, true
from transivar_shared.acces import PERMISSIONS, Permission, Role
from transivar_shared.erreurs import CodeErreur

from transivar_server.modules.acces.modeles import SessionUtilisateur, Utilisateur
from transivar_server.noyau.audit import Auteur
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.depot import introuvable
from transivar_server.noyau.erreurs import ErreurMetier
from transivar_server.noyau.modeles import maintenant
from transivar_server.noyau.securite import empreinte_jeton

porteur = HTTPBearer(auto_error=False)


def non_authentifie(message: str = "Votre session a expiré. Reconnectez-vous.") -> ErreurMetier:
    return ErreurMetier(message, CodeErreur.NON_AUTHENTIFIE, 401)


def poste(request: Request) -> str | None:
    nom = request.headers.get("X-Poste", "")
    return "".join(c for c in nom if c.isprintable())[:80] or None


@dataclass(frozen=True)
class Acteur:
    utilisateur: Utilisateur
    session: SessionUtilisateur

    @property
    def nom(self) -> str:
        return self.utilisateur.nom

    def peut(self, permission: Permission) -> bool:
        return permission in PERMISSIONS[self.utilisateur.role]

    def voit_agence(self, agence_id: UUID) -> bool:
        return self.utilisateur.role is Role.ADMINISTRATEUR or agence_id in self.utilisateur.agences

    def exiger_agence(self, agence_id: UUID) -> None:
        # Même réponse que pour un élément absent : son existence n'est pas révélée.
        if not self.voit_agence(agence_id):
            raise introuvable()

    def filtre_agences(self, colonne: Any) -> ColumnElement[bool]:
        if self.utilisateur.role is Role.ADMINISTRATEUR:
            return true()
        return colonne.in_(self.utilisateur.agences)  # type: ignore[no-any-return]


def identifier(
    request: Request,
    session: Transaction,
    jeton: Annotated[HTTPAuthorizationCredentials | None, Depends(porteur)],
) -> Acteur:
    """Utilisateur connecté, même s'il doit encore changer son mot de passe."""
    if jeton is None:
        raise non_authentifie("Connectez-vous pour continuer.")
    ouverte = session.scalar(
        select(SessionUtilisateur).where(
            SessionUtilisateur.acces == empreinte_jeton(jeton.credentials)
        )
    )
    if (
        ouverte is None
        or ouverte.revoquee_le is not None
        or ouverte.acces_expire_le <= maintenant()
        or not ouverte.utilisateur.actif
    ):
        raise non_authentifie()
    acteur = Acteur(ouverte.utilisateur, ouverte)
    session.info["auteur"] = Auteur(
        acteur.nom, acteur.utilisateur.id, poste(request), request.state.suivi
    )
    return acteur


Identifie = Annotated[Acteur, Depends(identifier)]


def exiger(permission: Permission) -> Callable[..., Acteur]:
    def controler(acteur: Identifie) -> Acteur:
        if acteur.utilisateur.doit_changer_mot_de_passe:
            raise ErreurMetier(
                "Choisissez d'abord un nouveau mot de passe.",
                CodeErreur.MOT_DE_PASSE_A_CHANGER,
                403,
            )
        if not acteur.peut(permission):
            raise ErreurMetier(
                "Votre rôle ne permet pas cette action.", CodeErreur.ACCES_REFUSE, 403
            )
        return acteur

    return controler


Lecteur = Annotated[Acteur, Depends(exiger(Permission.LIRE))]
Administrateur = Annotated[Acteur, Depends(exiger(Permission.ADMINISTRER))]
Auditeur = Annotated[Acteur, Depends(exiger(Permission.AUDIT_LIRE))]
