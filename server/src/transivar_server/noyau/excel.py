"""Lecture et écriture de classeurs Excel."""

import io
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any
from zipfile import BadZipFile, ZipFile

from fastapi import UploadFile
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from transivar_shared.commun import normaliser

from transivar_server.noyau.depot import champ_refuse

TYPE_EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TAILLE_MAXIMALE = 10 * 1024 * 1024
TAILLE_DECOMPRESSEE = 200 * 1024 * 1024


def lire_envoi(fichier: UploadFile, maximum: int = TAILLE_MAXIMALE) -> bytes:
    octets = fichier.file.read(maximum + 1)
    if len(octets) > maximum:
        raise champ_refuse("fichier", f"Le fichier dépasse {maximum // 1024**2} Mo.")
    if not octets:
        raise champ_refuse("fichier", "Le fichier est vide.")
    return octets


def _simplifier(valeur: Any) -> Any:
    if isinstance(valeur, float):
        # Excel enregistre « 1234567 » en nombre : on évite « 1234567.0 ».
        return str(int(valeur)) if valeur.is_integer() else repr(valeur)
    if isinstance(valeur, datetime):
        return valeur.date().isoformat()
    if isinstance(valeur, bool) or valeur is None:
        return valeur
    return str(valeur).strip() or None


def lire_classeur(
    octets: bytes, colonnes: dict[str, str], lignes_maximum: int = 20_000
) -> list[tuple[int, dict[str, Any]]]:
    """Lit la première feuille. ``colonnes`` associe chaque titre attendu à un champ."""
    try:
        with ZipFile(io.BytesIO(octets)) as archive:
            if sum(f.file_size for f in archive.infolist()) > TAILLE_DECOMPRESSEE:
                raise champ_refuse("fichier", "Le contenu du classeur est trop volumineux.")
        classeur = load_workbook(io.BytesIO(octets), read_only=True, data_only=True)
        feuille = classeur.worksheets[0]
        lignes = feuille.iter_rows(values_only=True)
        titres = [normaliser(str(t or "")).strip(" *") for t in next(lignes, ())]
        attendus = {normaliser(titre): champ for titre, champ in colonnes.items()}
        champs = [attendus.get(t) for t in titres]
        manquants = [t for t in colonnes if normaliser(t) not in titres]
        if manquants:
            raise champ_refuse("fichier", f"Colonnes absentes : {', '.join(manquants)}.")
        resultat = []
        for numero, ligne in enumerate(lignes, start=2):
            valeurs = {c: _simplifier(v) for c, v in zip(champs, ligne, strict=False) if c}
            if any(v is not None for v in valeurs.values()):
                resultat.append((numero, {c: v for c, v in valeurs.items() if v is not None}))
            if len(resultat) > lignes_maximum:
                raise champ_refuse("fichier", f"Limite de {lignes_maximum} lignes dépassée.")
    except (BadZipFile, KeyError, ValueError, OSError, IndexError):
        raise champ_refuse("fichier", "Ce fichier n'est pas un classeur Excel lisible.") from None
    if not resultat:
        raise champ_refuse("fichier", "Le classeur ne contient aucune ligne.")
    return resultat


def ecrire_classeur(titre: str, entetes: Sequence[str], lignes: Iterable[Sequence[Any]]) -> bytes:
    classeur = Workbook()
    feuille = classeur.active
    assert feuille is not None  # noqa: S101
    feuille.title = titre[:31]
    feuille.append(list(entetes))
    for ligne in lignes:
        feuille.append(list(ligne))
    for rangee in feuille.iter_rows():
        for case in rangee:
            if isinstance(case.value, str):
                # Un texte commençant par « = » ne doit pas devenir une formule.
                case.data_type = "s"
    for i, entete in enumerate(entetes, start=1):
        feuille.cell(1, i).font = Font(bold=True)
        feuille.column_dimensions[get_column_letter(i)].width = max(14, len(entete) + 4)
    feuille.freeze_panes = "A2"
    sortie = io.BytesIO()
    classeur.save(sortie)
    return sortie.getvalue()


def lire_oui_non(valeur: Any) -> Any:
    if isinstance(valeur, str):
        return {"oui": True, "x": True, "1": True, "non": False, "0": False}.get(
            normaliser(valeur), valeur
        )
    return valeur
