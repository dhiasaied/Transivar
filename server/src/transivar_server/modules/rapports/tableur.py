"""Export Excel : dates et nombres restent calculables."""

import io
from datetime import date
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.cell import Cell
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from transivar_shared import NOM_APPLICATION

from transivar_server.modules.rapports.modele import Genre, Rapport, Tableau, Valeur


def _ecrire(feuille: Worksheet, rang: int, colonne: int, valeur: Valeur) -> None:
    case = feuille.cell(rang, colonne, valeur)
    if not isinstance(case, Cell):
        return
    if isinstance(valeur, str):
        # Un texte commençant par « = » ne doit pas devenir une formule.
        case.data_type = "s"
    elif isinstance(valeur, date):
        case.number_format = "dd/mm/yyyy"
    elif isinstance(valeur, Decimal):
        case.number_format = "#,##0.000"


def _donnees(feuille: Worksheet, tableau: Tableau) -> None:
    for i, colonne in enumerate(tableau.colonnes, start=1):
        _ecrire(feuille, 1, i, colonne.titre)
        entete = feuille.cell(1, i)
        entete.font = Font(bold=True)
        droite = colonne.genre is Genre.NOMBRE
        entete.alignment = Alignment(horizontal="right" if droite else "left")
        largeur = max(12, len(colonne.titre) + 4, colonne.largeur * 14)
        feuille.column_dimensions[get_column_letter(i)].width = largeur
    for rang, ligne in enumerate(tableau.lignes, start=2):
        for i, valeur in enumerate(ligne, start=1):
            _ecrire(feuille, rang, i, valeur)
    feuille.freeze_panes = "A2"
    if tableau.lignes:
        feuille.auto_filter.ref = feuille.dimensions


def composer(rapport: Rapport, auteur: str) -> bytes:
    """Une feuille par tableau, puis la synthèse : filtres, totaux et remarques."""
    classeur = Workbook()
    classeur.remove(classeur.worksheets[0])
    classeur.properties.creator = NOM_APPLICATION
    classeur.properties.title = rapport.titre
    for tableau in rapport.tableaux:
        _donnees(classeur.create_sheet((tableau.titre or rapport.titre)[:31]), tableau)
    synthese = classeur.create_sheet("Synthèse")
    lignes: list[tuple[str, Valeur]] = [
        (NOM_APPLICATION, rapport.titre),
        ("Édité le", date.today()),
        ("Par", auteur),
        *rapport.criteres,
        *rapport.totaux,
        *((("Remarque"), note) for note in rapport.notes),
    ]
    for rang, (nom, valeur) in enumerate(lignes, start=1):
        _ecrire(synthese, rang, 1, nom)
        synthese.cell(rang, 1).font = Font(bold=True)
        _ecrire(synthese, rang, 2, valeur)
        synthese.cell(rang, 2).alignment = Alignment(horizontal="left")
    synthese.column_dimensions["A"].width = 32
    synthese.column_dimensions["B"].width = 60
    sortie = io.BytesIO()
    classeur.save(sortie)
    return sortie.getvalue()
