"""Routes des documents d'un dossier."""

from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from transivar_shared.acces import Permission
from transivar_shared.documents import (
    TAILLE_DOCUMENT,
    DocumentLecture,
    DocumentSaisie,
    DocumentsDossier,
)

from transivar_server.modules.acces.autorisation import Acteur, Lecteur, exiger
from transivar_server.modules.documents import service, stockage
from transivar_server.modules.documents.modeles import Document
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.dossiers.service import (
    ajouter_evenement,
    ouvrir,
    ouvrir_pour_modifier,
)
from transivar_server.noyau.audit import noter
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.depot import introuvable, supprimer, verifier_version
from transivar_server.noyau.excel import lire_envoi

routes = APIRouter(prefix="/dossiers/{id_}/documents", tags=["Documents"])
Archiviste = Annotated[Acteur, Depends(exiger(Permission.DOCUMENTS_MODIFIER))]


def dossier_lisible(id_: UUID, acteur: Lecteur, session: Transaction) -> Dossier:
    return ouvrir(session, acteur, id_)


def dossier_a_completer(id_: UUID, acteur: Archiviste, session: Transaction) -> Dossier:
    return ouvrir_pour_modifier(session, acteur, id_)


Lisible = Annotated[Dossier, Depends(dossier_lisible)]
Modifiable = Annotated[Dossier, Depends(dossier_a_completer)]


def lire_donnees(donnees: Annotated[str, Form(max_length=5000)]) -> DocumentSaisie:
    """Décrit le document, en JSON, à côté du fichier."""
    try:
        return DocumentSaisie.model_validate_json(donnees)
    except ValidationError as erreur:
        details = [{**e, "loc": ("body", *e["loc"])} for e in erreur.errors()]
        raise RequestValidationError(details) from None


@routes.get("")
def lister(dossier: Lisible, session: Transaction) -> DocumentsDossier:
    return service.etat(session, dossier)


@routes.post("", status_code=201)
def deposer(
    fichier: UploadFile,
    dossier: Modifiable,
    donnees: Annotated[DocumentSaisie, Depends(lire_donnees)],
    session: Transaction,
) -> DocumentLecture:
    document = Document()
    service.renseigner(session, document, donnees)
    octets = lire_envoi(fichier, TAILLE_DOCUMENT)
    service.deposer(session, dossier, document, fichier.filename, octets)
    return DocumentLecture.model_validate(document)


@routes.post("/{document_id}/versions", status_code=201)
def ajouter_version(
    document_id: UUID, fichier: UploadFile, dossier: Modifiable, session: Transaction
) -> DocumentLecture:
    document = service.ouvrir(session, dossier, document_id)
    octets = lire_envoi(fichier, TAILLE_DOCUMENT)
    service.deposer(session, dossier, document, fichier.filename, octets)
    return DocumentLecture.model_validate(document)


@routes.put("/{document_id}")
def modifier(
    document_id: UUID,
    version: int,
    donnees: DocumentSaisie,
    dossier: Modifiable,
    session: Transaction,
) -> DocumentLecture:
    document = service.ouvrir(session, dossier, document_id)
    verifier_version(document, version)
    service.renseigner(session, document, donnees)
    session.flush()
    return DocumentLecture.model_validate(document)


@routes.delete("/{document_id}", status_code=204)
def effacer(document_id: UUID, version: int, dossier: Modifiable, session: Transaction) -> None:
    document = service.ouvrir(session, dossier, document_id)
    supprimer(document, version)
    ajouter_evenement(session, dossier, f"Document supprimé : {document.libelle}")


@routes.get("/{document_id}/versions/{numero}")
def telecharger(document_id: UUID, numero: int, dossier: Lisible, session: Transaction) -> Response:
    document = service.ouvrir(session, dossier, document_id)
    version = next((v for v in document.versions if v.numero == numero), None)
    if version is None:
        raise introuvable()
    octets = stockage.relire(version.id)
    noter(session, "telechargement", "document", document.id, apres={"version": numero})
    return Response(
        octets,
        media_type=version.mime,
        headers={
            # Toujours enregistré, jamais affiché par un navigateur.
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(version.nom_fichier)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
