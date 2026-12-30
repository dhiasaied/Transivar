"""Applique une saisie faite sur un poste, en la fusionnant avec les changements du serveur."""

from datetime import datetime
from functools import lru_cache
from typing import Any
from uuid import UUID

from fastapi import UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import TypeAdapter, ValidationError
from pydantic_core import to_jsonable_python
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from transivar_shared.commun import Saisie
from transivar_shared.documents import TAILLE_DOCUMENT, DocumentSaisie
from transivar_shared.dossiers import DossierCreation, DossierSaisie, Note
from transivar_shared.erreurs import CodeErreur
from transivar_shared.synchronisation import (
    Action,
    ChampEnConflit,
    EtatOperation,
    Objet,
    Operation,
    ResultatOperation,
)
from transivar_shared.tiers import TiersSaisie

from transivar_server.modules.acces.autorisation import Acteur
from transivar_server.modules.documents import service as documents
from transivar_server.modules.documents.modeles import Document
from transivar_server.modules.dossiers import service as dossiers
from transivar_server.modules.dossiers.modeles import Conteneur, Dossier, Expedition, Marchandise
from transivar_server.modules.synchronisation.modeles import OperationRecue
from transivar_server.modules.tiers import service as tiers
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.audit import Audit, noter
from transivar_server.noyau.depot import champ_refuse, introuvable, refus
from transivar_server.noyau.erreurs import ErreurMetier
from transivar_server.noyau.excel import lire_envoi

ENTITES: dict[Objet, Any] = {
    Objet.DOSSIER: Dossier,
    Objet.TIERS: Tiers,
    Objet.MARCHANDISE: Marchandise,
    Objet.EXPEDITION: Expedition,
    Objet.CONTENEUR: Conteneur,
    Objet.DOCUMENT: Document,
}


def valider[S: Saisie](modele: type[S], valeurs: dict[str, Any]) -> S:
    try:
        return modele.model_validate(valeurs)
    except ValidationError as erreur:
        details = [{**e, "loc": ("body", *e["loc"])} for e in erreur.errors()]
        raise RequestValidationError(details) from None


def valider_json(texte: str) -> Operation:
    try:
        return Operation.model_validate_json(texte)
    except ValidationError as erreur:
        details = [{**e, "loc": ("body", *e["loc"])} for e in erreur.errors()]
        raise RequestValidationError(details) from None


def appliquer(
    session: Session, acteur: Acteur, operation: Operation, fichier: UploadFile | None
) -> ResultatOperation:
    if not acteur.peut(operation.objet.permission):
        raise ErreurMetier("Votre rôle ne permet pas cette action.", CodeErreur.ACCES_REFUSE, 403)
    # Le même envoi reçu deux fois en même temps attend ici la fin du premier.
    reservee = session.scalar(
        insert(OperationRecue)
        .values(cle=operation.cle, utilisateur_id=acteur.utilisateur.id)
        .on_conflict_do_nothing()
        .returning(OperationRecue.cle)
    )
    recue = session.get(OperationRecue, operation.cle)
    if recue is None:
        raise introuvable()
    if reservee is None:
        if recue.utilisateur_id != acteur.utilisateur.id:
            raise introuvable()
        return ResultatOperation.model_validate(recue.resultat)

    if operation.action is Action.CREER:
        resultat = _creer(session, acteur, operation, fichier)
    else:
        resultat = _modifier(session, acteur, operation)
        if resultat.etat is EtatOperation.CONFLIT:
            # Rien n'est enregistré, pas même la réception : le poste renverra après un choix.
            session.rollback()
            return resultat
    recue.resultat = resultat.model_dump(mode="json", exclude={"conflits"})
    return resultat


def _creer(
    session: Session, acteur: Acteur, operation: Operation, fichier: UploadFile | None
) -> ResultatOperation:
    objet, valeurs = operation.objet, operation.valeurs
    fait = ResultatOperation(etat=EtatOperation.APPLIQUEE, id=operation.id)
    if objet is not Objet.NOTE and session.get(ENTITES[objet], operation.id):
        raise refus("Cet élément est déjà enregistré.")
    if objet is Objet.DOSSIER:
        creation = valider(DossierCreation, valeurs | {"id": operation.id})
        cree = dossiers.creer(session, acteur, creation)
        fait.version, fait.numero = cree.version, cree.numero
        return fait
    if objet is Objet.TIERS:
        fiche = tiers.enregistrer(session, Tiers(id=operation.id), valider(TiersSaisie, valeurs))
        fait.version = fiche.version
        return fait

    dossier = _dossier(session, acteur, operation)
    if objet is Objet.NOTE:
        note = valider(Note, valeurs).texte
        if operation.hors_ligne:
            note += f"\nÉcrite sans connexion le {_moment(operation.fait_le)}."
        dossiers.ajouter_evenement(session, dossier, note)
    elif objet is Objet.DOCUMENT:
        if fichier is None:
            raise champ_refuse("fichier", "Le fichier est absent.")
        document = Document(id=operation.id)
        documents.renseigner(session, document, valider(DocumentSaisie, valeurs))
        octets = lire_envoi(fichier, TAILLE_DOCUMENT)
        documents.deposer(session, dossier, document, fichier.filename, octets)
        fait.version = document.version
    else:
        element: Any = ENTITES[objet](id=operation.id)
        dossiers.enregistrer_element(session, dossier, element, valider(objet.saisie, valeurs))
        fait.version = element.version
    return fait


def _moment(valeur: datetime) -> str:
    return f"{valeur.astimezone():%d/%m/%Y à %H:%M}"


def _dossier(session: Session, acteur: Acteur, operation: Operation) -> Dossier:
    if operation.dossier_id is None:
        raise champ_refuse("dossier_id", "Le dossier est absent.")
    return dossiers.ouvrir_pour_modifier(session, acteur, operation.dossier_id)


@lru_cache
def _adaptateur(modele: type[Saisie], champ: str) -> TypeAdapter[Any]:
    return TypeAdapter(modele.model_fields[champ].rebuild_annotation())


def _lire(modele: type[Saisie], champ: str, valeur: Any) -> Any:
    """Convertit une valeur reçue ; illisible, elle reste différente de toutes les autres."""
    try:
        lue = _adaptateur(modele, champ).validate_python(valeur)
    except ValidationError:
        return object()
    return set(lue) if isinstance(lue, list) else lue


def _modifier(session: Session, acteur: Acteur, operation: Operation) -> ResultatOperation:
    objet = operation.objet
    if not objet.modifiable:
        raise refus("Cette modification demande une connexion.")
    entite: Any
    if objet is Objet.DOSSIER:
        entite = dossiers.ouvrir_pour_modifier(session, acteur, operation.id)
    elif objet is Objet.TIERS:
        entite = session.get(Tiers, operation.id, with_for_update=True)
    else:
        dossier = _dossier(session, acteur, operation)
        entite = session.get(ENTITES[objet], operation.id)
        if entite and entite.dossier_id != dossier.id:
            raise introuvable()
    if entite is None:
        raise introuvable()
    if entite.supprime_le:
        raise refus("Cet élément a été supprimé sur le serveur.")

    modele, valeurs = objet.saisie, operation.valeurs
    if not valeurs.keys() <= modele.model_fields.keys():
        raise refus("Cette saisie vient d'une version incompatible de Transivar.")
    if objet is Objet.TIERS and "rib" in valeurs:
        # Le poste n'en connaît que la fin : il ne peut pas voir un changement fait ailleurs.
        raise refus("Le RIB d'une fiche existante se modifie avec une connexion.")
    actuel = {champ: getattr(entite, champ) for champ in modele.model_fields}
    conflits, changes = [], {}
    for champ, valeur in valeurs.items():
        present = set(actuel[champ]) if isinstance(actuel[champ], list) else actuel[champ]
        if present == _lire(modele, champ, valeur):
            continue
        if present == _lire(modele, champ, operation.base.get(champ)):
            changes[champ] = valeur
            continue
        auteur, date = _dernier_auteur(session, entite.id, champ)
        conflits.append(
            ChampEnConflit(
                champ=champ,
                base=operation.base.get(champ),
                serveur=to_jsonable_python(actuel[champ]),
                poste=valeur,
                auteur=auteur,
                date=date,
            )
        )
    if conflits:
        return ResultatOperation(
            etat=EtatOperation.CONFLIT, id=entite.id, version=entite.version, conflits=conflits
        )

    avant = entite.version
    if changes:
        donnees: Any = valider(modele, to_jsonable_python(actuel) | changes)
        if isinstance(donnees, DossierSaisie):
            dossiers.modifier(session, acteur, entite.id, avant, donnees)
        elif isinstance(donnees, TiersSaisie):
            tiers.enregistrer(session, entite, donnees)
        else:
            dossiers.enregistrer_element(session, dossier, entite, donnees)
        session.flush()
    fusion = operation.version is not None and operation.version != avant
    detail = {"version_de_depart": operation.version, "champs": sorted(changes)}
    if operation.resolution:
        noter(session, "conflit_resolu", objet.value, entite.id, apres=detail)
    elif fusion:
        noter(session, "fusion", objet.value, entite.id, apres=detail)
    return ResultatOperation(
        etat=EtatOperation.FUSIONNEE if fusion else EtatOperation.APPLIQUEE,
        id=entite.id,
        version=entite.version,
        numero=entite.numero if objet is Objet.DOSSIER else None,
    )


def _dernier_auteur(
    session: Session, id_: UUID, champ: str
) -> tuple[str, datetime] | tuple[None, None]:
    ligne = session.execute(
        select(Audit.auteur, Audit.date)
        .where(Audit.objet_id == id_, Audit.action == "modification", Audit.apres.has_key(champ))
        .order_by(Audit.id.desc())
        .limit(1)
    ).first()
    return (ligne.auteur, ligne.date) if ligne else (None, None)
