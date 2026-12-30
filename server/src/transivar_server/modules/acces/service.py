"""Connexion, compte personnel et gestion des utilisateurs."""

import secrets
from datetime import timedelta
from urllib.parse import quote
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from transivar_shared import NOM_APPLICATION
from transivar_shared.acces import (
    DemandeConnexion,
    Jetons,
    Profil,
    Role,
    SecretDoubleAuthentification,
    UtilisateurSaisie,
)
from transivar_shared.erreurs import CodeErreur

from transivar_server.modules.acces.autorisation import non_authentifie
from transivar_server.modules.acces.modeles import SessionUtilisateur, Utilisateur
from transivar_server.modules.agences.modeles import Agence
from transivar_server.noyau.audit import Auteur, noter
from transivar_server.noyau.depot import (
    appliquer,
    champ_refuse,
    charger,
    refus,
    verifier_version,
)
from transivar_server.noyau.erreurs import ErreurMetier
from transivar_server.noyau.modeles import maintenant
from transivar_server.noyau.securite import (
    creer_jeton,
    creer_secret_totp,
    empreinte_jeton,
    hacher,
    mot_de_passe_correct,
    pas_totp_valide,
)

DUREE_ACCES = timedelta(minutes=15)
DUREE_SESSION = timedelta(hours=12)
ECHECS_TOLERES = 5
BLOCAGE_MAXIMAL = timedelta(minutes=15)


def _refuser_connexion(session: Session, email: str, motif: str) -> ErreurMetier:
    noter(session, "connexion_refusee", "utilisateur", apres={"email": email, "motif": motif})
    # Le refus annule la transaction : on valide d'abord le compteur et l'audit.
    session.commit()
    return non_authentifie("Adresse, mot de passe ou code incorrect.")


def _compter_echec(utilisateur: Utilisateur) -> None:
    utilisateur.echecs += 1
    if utilisateur.echecs >= ECHECS_TOLERES:
        duree = timedelta(minutes=2 ** min(utilisateur.echecs - ECHECS_TOLERES, 10))
        utilisateur.bloque_jusqua = maintenant() + min(duree, BLOCAGE_MAXIMAL)


def connecter(session: Session, demande: DemandeConnexion, auteur: Auteur) -> Jetons:
    session.info["auteur"] = auteur
    utilisateur = session.scalar(
        select(Utilisateur).where(Utilisateur.email == demande.email).with_for_update()
    )
    correct = mot_de_passe_correct(
        demande.mot_de_passe, utilisateur.mot_de_passe if utilisateur else None
    )
    if utilisateur is None or not utilisateur.actif:
        raise _refuser_connexion(session, demande.email, "compte inconnu ou désactivé")
    if utilisateur.bloque_jusqua and utilisateur.bloque_jusqua > maintenant():
        raise _refuser_connexion(session, demande.email, "compte bloqué")
    if not correct:
        _compter_echec(utilisateur)
        raise _refuser_connexion(session, demande.email, "mot de passe incorrect")
    if utilisateur.totp_actif:
        if not demande.code:
            raise ErreurMetier(
                "Saisissez le code de votre application d'authentification.",
                CodeErreur.CODE_REQUIS,
                401,
            )
        pas = pas_totp_valide(
            utilisateur.totp_secret or "", demande.code, utilisateur.totp_dernier_pas
        )
        if pas is None:
            _compter_echec(utilisateur)
            raise _refuser_connexion(session, demande.email, "code incorrect")
        utilisateur.totp_dernier_pas = pas

    utilisateur.echecs, utilisateur.bloque_jusqua = 0, None
    utilisateur.derniere_connexion = maintenant()
    session.info["auteur"] = Auteur(utilisateur.nom, utilisateur.id, auteur.poste, auteur.suivi)
    ouverte = SessionUtilisateur(utilisateur=utilisateur, expire_le=maintenant() + DUREE_SESSION)
    jetons = _donner_jetons(ouverte)
    session.add(ouverte)
    noter(session, "connexion", "utilisateur", utilisateur.id)
    return jetons


def _donner_jetons(ouverte: SessionUtilisateur) -> Jetons:
    acces, renouvellement = creer_jeton(), creer_jeton()
    ouverte.renouvellement_precedent = ouverte.renouvellement
    ouverte.acces = empreinte_jeton(acces)
    ouverte.renouvellement = empreinte_jeton(renouvellement)
    ouverte.acces_expire_le = min(maintenant() + DUREE_ACCES, ouverte.expire_le)
    return Jetons(
        acces=acces,
        renouvellement=renouvellement,
        profil=Profil.model_validate(ouverte.utilisateur),
    )


def renouveler(session: Session, jeton: str) -> Jetons:
    cle = empreinte_jeton(jeton)
    ouverte = session.scalar(
        select(SessionUtilisateur)
        .where(
            (SessionUtilisateur.renouvellement == cle)
            | (SessionUtilisateur.renouvellement_precedent == cle)
        )
        .with_for_update(of=SessionUtilisateur)
    )
    if ouverte is None or ouverte.revoquee_le or ouverte.expire_le <= maintenant():
        raise non_authentifie()
    if ouverte.renouvellement != cle:
        # Jeton déjà échangé : l'un des deux porteurs n'est pas légitime.
        ouverte.revoquee_le = maintenant()
        noter(session, "session_revoquee", "utilisateur", ouverte.utilisateur_id)
        session.commit()
        raise non_authentifie()
    if not ouverte.utilisateur.actif:
        raise non_authentifie()
    return _donner_jetons(ouverte)


def fermer_sessions(session: Session, utilisateur_id: UUID, sauf: UUID | None = None) -> None:
    requete = update(SessionUtilisateur).where(
        SessionUtilisateur.utilisateur_id == utilisateur_id,
        SessionUtilisateur.revoquee_le.is_(None),
    )
    if sauf:
        requete = requete.where(SessionUtilisateur.id != sauf)
    session.execute(requete.values(revoquee_le=maintenant()))


def _controler_mot_de_passe(utilisateur: Utilisateur, mot_de_passe: str) -> None:
    if not mot_de_passe_correct(mot_de_passe, utilisateur.mot_de_passe):
        raise champ_refuse("actuel", "Le mot de passe actuel est incorrect.")


def changer_mot_de_passe(
    session: Session, utilisateur: Utilisateur, session_id: UUID, actuel: str, nouveau: str
) -> None:
    _controler_mot_de_passe(utilisateur, actuel)
    if nouveau == actuel:
        raise champ_refuse("nouveau", "Choisissez un mot de passe différent de l'actuel.")
    if utilisateur.email.split("@")[0] in nouveau.lower():
        raise champ_refuse("nouveau", "Le mot de passe ne doit pas contenir votre identifiant.")
    utilisateur.mot_de_passe = hacher(nouveau)
    utilisateur.doit_changer_mot_de_passe = False
    fermer_sessions(session, utilisateur.id, sauf=session_id)


def preparer_totp(utilisateur: Utilisateur) -> SecretDoubleAuthentification:
    if utilisateur.totp_actif:
        raise refus("La double authentification est déjà active.")
    secret = creer_secret_totp()
    utilisateur.totp_secret = secret
    compte = quote(f"{NOM_APPLICATION}:{utilisateur.email}")
    return SecretDoubleAuthentification(
        secret=secret, adresse=f"otpauth://totp/{compte}?secret={secret}&issuer={NOM_APPLICATION}"
    )


def confirmer_totp(utilisateur: Utilisateur, code: str) -> None:
    pas = pas_totp_valide(utilisateur.totp_secret, code, None) if utilisateur.totp_secret else None
    if pas is None:
        raise champ_refuse("code", "Ce code est incorrect ou expiré.")
    utilisateur.totp_actif, utilisateur.totp_dernier_pas = True, pas


def desactiver_totp(utilisateur: Utilisateur, mot_de_passe: str) -> None:
    _controler_mot_de_passe(utilisateur, mot_de_passe)
    utilisateur.totp_actif, utilisateur.totp_secret = False, None


def _definir(session: Session, utilisateur: Utilisateur, donnees: UtilisateurSaisie) -> None:
    if donnees.role is Role.ADMINISTRATEUR:
        agences = []
    else:
        voulues = set(donnees.agences)
        agences = list(
            session.scalars(
                select(Agence).where(Agence.id.in_(voulues), Agence.supprime_le.is_(None))
            )
        )
        if not agences or len(agences) != len(voulues):
            raise champ_refuse("agences", "Choisissez au moins une agence existante.")
    appliquer(utilisateur, donnees, sauf={"agences"})
    avant = utilisateur.agences
    if set(avant) != {a.id for a in agences}:
        utilisateur.liste_agences = agences
        noter(
            session,
            "agences_autorisees",
            "utilisateur",
            utilisateur.id,
            {"agences": avant},
            {"agences": [a.id for a in agences]},
        )


def _mot_de_passe_provisoire(utilisateur: Utilisateur) -> str:
    provisoire = secrets.token_urlsafe(12)
    utilisateur.mot_de_passe = hacher(provisoire)
    utilisateur.doit_changer_mot_de_passe = True
    return provisoire


def creer_utilisateur(session: Session, donnees: UtilisateurSaisie) -> tuple[Utilisateur, str]:
    utilisateur = Utilisateur()
    session.add(utilisateur)
    with session.no_autoflush:
        provisoire = _mot_de_passe_provisoire(utilisateur)
        _definir(session, utilisateur, donnees)
    session.flush()
    return utilisateur, provisoire


def _garder_un_administrateur(session: Session) -> None:
    session.flush()
    restants = session.scalar(
        select(func.count()).where(Utilisateur.role == Role.ADMINISTRATEUR, Utilisateur.actif)
    )
    if not restants:
        raise refus("Il doit rester au moins un administrateur actif.")


def modifier_utilisateur(
    session: Session, id_: UUID, version: int, donnees: UtilisateurSaisie
) -> Utilisateur:
    # Verrou commun : deux administrateurs ne peuvent pas se retirer l'un l'autre.
    session.execute(
        select(Utilisateur.id)
        .where(Utilisateur.role == Role.ADMINISTRATEUR)
        .order_by(Utilisateur.id)
        .with_for_update()
    )
    utilisateur = charger(session, Utilisateur, id_)
    session.refresh(utilisateur)
    verifier_version(utilisateur, version)
    _definir(session, utilisateur, donnees)
    _garder_un_administrateur(session)
    if not utilisateur.actif:
        fermer_sessions(session, utilisateur.id)
    return utilisateur


def reinitialiser(session: Session, id_: UUID) -> tuple[Utilisateur, str]:
    utilisateur = charger(session, Utilisateur, id_)
    provisoire = _mot_de_passe_provisoire(utilisateur)
    utilisateur.echecs, utilisateur.bloque_jusqua = 0, None
    utilisateur.totp_actif, utilisateur.totp_secret = False, None
    fermer_sessions(session, utilisateur.id)
    session.flush()
    return utilisateur, provisoire
