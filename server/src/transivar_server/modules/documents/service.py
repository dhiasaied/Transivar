"""Dépôt des documents et pièces attendues."""

import hashlib
from collections.abc import Callable
from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import event, func, select
from sqlalchemy.orm import Session
from transivar_shared.documents import (
    DocumentLecture,
    DocumentSaisie,
    DocumentsDossier,
    PieceAttendue,
)
from transivar_shared.regles import applicables

from transivar_server.modules.documents import stockage
from transivar_server.modules.documents.modeles import Document, VersionDocument
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.dossiers.service import CONTROLES_CLOTURE, ajouter_evenement
from transivar_server.modules.regles.service import (
    contenu_applicable,
    jeu_applicable,
    lire_contenu,
    situer,
)
from transivar_server.noyau.audit import Auteur
from transivar_server.noyau.depot import appliquer, champ_refuse, charger, introuvable

AUTRE = "AUTRE"
# Chaque module y ajoute ce qu'il fait d'un nouveau fichier.
APRES_DEPOT: list[Callable[[Session, Document, VersionDocument], None]] = []


@event.listens_for(Session, "after_rollback")
def _effacer_fichiers(session: Session) -> None:
    """Un dépôt annulé ne laisse pas de fichier orphelin."""
    for id_ in session.info.pop("fichiers", []):
        stockage.retirer(id_)


@event.listens_for(Session, "after_commit")
def _garder_fichiers(session: Session) -> None:
    session.info.pop("fichiers", None)


def lister(session: Session, dossier: Dossier) -> list[Document]:
    requete = select(Document).where(
        Document.dossier_id == dossier.id, Document.supprime_le.is_(None)
    )
    return list(session.scalars(requete.order_by(Document.cree_le, Document.id)))


def ouvrir(session: Session, dossier: Dossier, id_: UUID) -> Document:
    document = charger(session, Document, id_)
    if document.dossier_id != dossier.id:
        raise introuvable()
    return document


def pieces(session: Session, dossier: Dossier) -> list[PieceAttendue]:
    documents = lister(session, dossier)
    presents = {d.type for d in documents}
    valables = {d.type for d in documents if not d.expire_le or d.expire_le >= date.today()}
    return [
        PieceAttendue(
            code=e.code,
            libelle=e.libelle,
            obligatoire=e.obligatoire,
            avant_depot=e.avant_depot,
            fournie=e.code in valables,
            expiree=e.code in presents - valables,
            source=e.source,
            a_verifier=e.a_verifier,
        )
        for e in applicables(contenu_applicable(session).exigences, situer(dossier))
    ]


def etat(session: Session, dossier: Dossier) -> DocumentsDossier:
    jeu = jeu_applicable(session)
    return DocumentsDossier(
        documents=[DocumentLecture.model_validate(d) for d in lister(session, dossier)],
        pieces=pieces(session, dossier),
        regles_id=jeu.id if jeu else None,
    )


def a_fournir(session: Session, dossier: Dossier, avant_depot: bool = False) -> list[PieceAttendue]:
    """Pièces obligatoires absentes ou expirées."""
    return [
        p
        for p in pieces(session, dossier)
        if p.obligatoire and not p.fournie and (p.avant_depot or not avant_depot)
    ]


def manques(session: Session, dossier: Dossier, avant_depot: bool = False) -> list[str]:
    """Pièces obligatoires absentes ou expirées, en phrases."""
    return [
        f"{'Pièce expirée' if p.expiree else 'Pièce manquante'} : {p.libelle}."
        for p in a_fournir(session, dossier, avant_depot)
    ]


CONTROLES_CLOTURE.append(manques)


def renseigner(session: Session, document: Document, donnees: DocumentSaisie) -> None:
    jeu = jeu_applicable(session)
    connus = {e.code: e.libelle for e in lire_contenu(jeu).exigences} if jeu else {}
    if donnees.type != AUTRE and donnees.type not in connus and donnees.type != document.type:
        raise champ_refuse("type", "Choisissez un type de la liste.")
    if donnees.type == AUTRE and not donnees.libelle:
        raise champ_refuse("libelle", "Indiquez de quel document il s'agit.")
    appliquer(document, donnees, sauf={"libelle"})
    document.libelle = donnees.libelle or connus.get(donnees.type) or document.libelle


def deposer(
    session: Session, dossier: Dossier, document: Document, nom: str | None, octets: bytes
) -> None:
    """Ajoute une version au document."""
    nom_propre = stockage.nettoyer_nom(nom)
    mime = stockage.reconnaitre(nom_propre, octets)
    somme = hashlib.sha256(octets).hexdigest()
    double = session.scalar(
        select(Document.libelle)
        .join(VersionDocument)
        .where(
            Document.dossier_id == dossier.id,
            Document.supprime_le.is_(None),
            VersionDocument.sha256 == somme,
        )
        .limit(1)
    )
    if double:
        raise champ_refuse("fichier", f"Ce fichier est déjà dans le dossier : {double}.")
    document.dossier_id = dossier.id
    session.add(document)
    session.flush()
    dernier = session.scalar(
        select(func.max(VersionDocument.numero)).where(VersionDocument.document_id == document.id)
    )
    auteur: Auteur = session.info.get("auteur", Auteur())
    version = VersionDocument(
        id=uuid4(),
        document_id=document.id,
        numero=(dernier or 0) + 1,
        nom_fichier=nom_propre,
        mime=mime,
        taille=len(octets),
        sha256=somme,
        auteur=auteur.nom,
    )
    session.info.setdefault("fichiers", []).append(version.id)
    stockage.enregistrer(version.id, octets)
    session.add(version)
    suite = f", version {version.numero}" if version.numero > 1 else ""
    ajouter_evenement(session, dossier, f"Document déposé : {document.libelle}{suite}")
    session.flush()
    session.refresh(document)
    for suite_a_donner in APRES_DEPOT:
        suite_a_donner(session, document, version)
