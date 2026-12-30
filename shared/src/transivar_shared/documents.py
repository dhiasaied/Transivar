"""Documents d'un dossier et pièces attendues."""

from datetime import date, datetime
from uuid import UUID

from transivar_shared.commun import Court, Lecture, LectureEntite, Long, Nom, Saisie
from transivar_shared.regles import CodeRegle

TAILLE_DOCUMENT = 25 * 1024 * 1024
FORMATS = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class DocumentSaisie(Saisie):
    # Code d'une pièce attendue, ou AUTRE avec un libellé.
    type: CodeRegle
    libelle: Nom | None = None
    reference: Court | None = None
    date_document: date | None = None
    expire_le: date | None = None
    remarque: Long | None = None


class VersionLecture(Lecture):
    numero: int
    nom_fichier: str
    mime: str
    taille: int
    sha256: str
    auteur: str
    depose_le: datetime


class DocumentLecture(LectureEntite):
    type: str
    libelle: str
    reference: str | None
    date_document: date | None
    expire_le: date | None
    remarque: str | None
    versions: list[VersionLecture]

    @property
    def expire(self) -> bool:
        return self.expire_le is not None and self.expire_le < date.today()


class PieceAttendue(Lecture):
    code: str
    libelle: str
    obligatoire: bool
    avant_depot: bool
    fournie: bool
    # Présente, mais sa date de validité est dépassée.
    expiree: bool
    source: str | None
    a_verifier: bool


class DocumentsDossier(Lecture):
    documents: list[DocumentLecture]
    pieces: list[PieceAttendue]
    # Vide si aucune règle n'est publiée pour le pays.
    regles_id: UUID | None
    # Dossier créé sans connexion : ses pièces seront connues après l'envoi.
    provisoire: bool = False
