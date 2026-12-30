"""Routes de connexion, du compte, des utilisateurs, des agences et de l'audit."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from sqlalchemy import select
from transivar_shared.acces import (
    AgenceLecture,
    AgenceSaisie,
    AuditLecture,
    ChangementMotDePasse,
    ConfirmationCode,
    ConfirmationMotDePasse,
    DemandeConnexion,
    DemandeRenouvellement,
    Jetons,
    MotDePasseProvisoire,
    Profil,
    SecretDoubleAuthentification,
    UtilisateurLecture,
    UtilisateurSaisie,
    VerificationAudit,
)
from transivar_shared.commun import Page

from transivar_server.modules.acces import service
from transivar_server.modules.acces.autorisation import (
    Administrateur,
    Auditeur,
    Identifie,
    Lecteur,
    poste,
)
from transivar_server.modules.acces.modeles import Utilisateur, utilisateur_agence
from transivar_server.modules.agences.modeles import Agence
from transivar_server.noyau.audit import Audit, Auteur, noter, verifier_chaine
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.depot import (
    appliquer,
    charger,
    refus,
    repondre_page,
    supprimer,
    verifier_version,
)
from transivar_server.noyau.modeles import maintenant

NumeroPage = Annotated[int, Query(ge=1, le=100_000)]
TaillePage = Annotated[int, Query(ge=1, le=200)]

routes = APIRouter()


@routes.post("/connexion", tags=["Connexion"])
def connecter(demande: DemandeConnexion, request: Request, session: Transaction) -> Jetons:
    auteur = Auteur("Inconnu", poste=poste(request), suivi=request.state.suivi)
    return service.connecter(session, demande, auteur)


@routes.post("/connexion/renouveler", tags=["Connexion"])
def renouveler(demande: DemandeRenouvellement, session: Transaction) -> Jetons:
    return service.renouveler(session, demande.renouvellement)


@routes.post("/connexion/fermer", status_code=204, tags=["Connexion"])
def fermer(acteur: Identifie, session: Transaction) -> None:
    acteur.session.revoquee_le = maintenant()
    noter(session, "deconnexion", "utilisateur", acteur.utilisateur.id)


@routes.get("/compte", tags=["Compte"])
def compte(acteur: Identifie) -> Profil:
    return Profil.model_validate(acteur.utilisateur)


@routes.post("/compte/mot-de-passe", tags=["Compte"])
def mot_de_passe(demande: ChangementMotDePasse, acteur: Identifie, session: Transaction) -> Profil:
    service.changer_mot_de_passe(
        session, acteur.utilisateur, acteur.session.id, demande.actuel, demande.nouveau
    )
    return Profil.model_validate(acteur.utilisateur)


@routes.post("/compte/double-authentification", tags=["Compte"])
def preparer_totp(acteur: Lecteur) -> SecretDoubleAuthentification:
    return service.preparer_totp(acteur.utilisateur)


@routes.post("/compte/double-authentification/confirmer", tags=["Compte"])
def confirmer_totp(demande: ConfirmationCode, acteur: Lecteur) -> Profil:
    service.confirmer_totp(acteur.utilisateur, demande.code)
    return Profil.model_validate(acteur.utilisateur)


@routes.post("/compte/double-authentification/desactiver", tags=["Compte"])
def desactiver_totp(demande: ConfirmationMotDePasse, acteur: Lecteur) -> Profil:
    service.desactiver_totp(acteur.utilisateur, demande.mot_de_passe)
    return Profil.model_validate(acteur.utilisateur)


@routes.get("/utilisateurs", tags=["Utilisateurs"])
def utilisateurs(
    _: Administrateur, session: Transaction, page: NumeroPage = 1, taille: TaillePage = 50
) -> Page[UtilisateurLecture]:
    requete = select(Utilisateur).order_by(Utilisateur.nom)
    return repondre_page(session, requete, UtilisateurLecture, page, taille)


@routes.post("/utilisateurs", status_code=201, tags=["Utilisateurs"])
def creer_utilisateur(
    donnees: UtilisateurSaisie, _: Administrateur, session: Transaction
) -> MotDePasseProvisoire:
    utilisateur, provisoire = service.creer_utilisateur(session, donnees)
    return MotDePasseProvisoire(
        utilisateur=UtilisateurLecture.model_validate(utilisateur), mot_de_passe=provisoire
    )


@routes.put("/utilisateurs/{id_}", tags=["Utilisateurs"])
def modifier_utilisateur(
    id_: UUID, version: int, donnees: UtilisateurSaisie, _: Administrateur, session: Transaction
) -> UtilisateurLecture:
    utilisateur = service.modifier_utilisateur(session, id_, version, donnees)
    session.flush()
    return UtilisateurLecture.model_validate(utilisateur)


@routes.post("/utilisateurs/{id_}/reinitialiser", tags=["Utilisateurs"])
def reinitialiser(id_: UUID, _: Administrateur, session: Transaction) -> MotDePasseProvisoire:
    utilisateur, provisoire = service.reinitialiser(session, id_)
    return MotDePasseProvisoire(
        utilisateur=UtilisateurLecture.model_validate(utilisateur), mot_de_passe=provisoire
    )


@routes.get("/agences", tags=["Agences"])
def agences(acteur: Lecteur, session: Transaction) -> list[AgenceLecture]:
    requete = select(Agence).where(Agence.supprime_le.is_(None), acteur.filtre_agences(Agence.id))
    return [AgenceLecture.model_validate(a) for a in session.scalars(requete.order_by(Agence.code))]


@routes.post("/agences", status_code=201, tags=["Agences"])
def creer_agence(donnees: AgenceSaisie, _: Administrateur, session: Transaction) -> AgenceLecture:
    agence = Agence(**donnees.model_dump())
    session.add(agence)
    session.flush()
    return AgenceLecture.model_validate(agence)


@routes.put("/agences/{id_}", tags=["Agences"])
def modifier_agence(
    id_: UUID, version: int, donnees: AgenceSaisie, _: Administrateur, session: Transaction
) -> AgenceLecture:
    agence = charger(session, Agence, id_)
    verifier_version(agence, version)
    appliquer(agence, donnees)
    session.flush()
    return AgenceLecture.model_validate(agence)


@routes.delete("/agences/{id_}", status_code=204, tags=["Agences"])
def supprimer_agence(id_: UUID, version: int, _: Administrateur, session: Transaction) -> None:
    agence = charger(session, Agence, id_)
    if session.scalar(
        select(utilisateur_agence.c.agence_id).where(utilisateur_agence.c.agence_id == id_).limit(1)
    ):
        raise refus("Cette agence est encore attribuée à des utilisateurs.")
    supprimer(agence, version)


@routes.get("/audit", tags=["Audit"])
def audit(
    _: Auditeur,
    session: Transaction,
    objet_id: UUID | None = None,
    objet_type: str | None = None,
    action: str | None = None,
    depuis: datetime | None = None,
    jusqua: datetime | None = None,
    page: NumeroPage = 1,
    taille: TaillePage = 50,
) -> Page[AuditLecture]:
    requete = select(Audit).order_by(Audit.id.desc())
    if objet_id:
        requete = requete.where(Audit.objet_id == objet_id)
    if objet_type:
        requete = requete.where(Audit.objet_type == objet_type)
    if action:
        requete = requete.where(Audit.action == action)
    if depuis:
        requete = requete.where(Audit.date >= depuis)
    if jusqua:
        requete = requete.where(Audit.date < jusqua)
    return repondre_page(session, requete, AuditLecture, page, taille)


@routes.get("/audit/verification", tags=["Audit"])
def verifier_audit(_: Auditeur, session: Transaction) -> VerificationAudit:
    lignes, anomalie = verifier_chaine(session)
    return VerificationAudit(integre=anomalie is None, lignes=lignes, premiere_anomalie=anomalie)
