"""Mise en page PDF."""

import io
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from transivar_shared import NOM_APPLICATION

from transivar_server.modules.rapports.modele import (
    Cadre,
    Genre,
    Rapport,
    Tableau,
    Valeur,
    en_texte,
)

# Polices fournies avec ReportLab et intégrées au fichier : mêmes accents sur tous les postes.
_POLICES = Path(reportlab.__file__).parent / "fonts"
NORMAL, GRAS = "TransivarTexte", "TransivarGras"
pdfmetrics.registerFont(TTFont(NORMAL, _POLICES / "Vera.ttf"))
pdfmetrics.registerFont(TTFont(GRAS, _POLICES / "VeraBd.ttf"))

ENCRE, DOUCE = HexColor("#16232E"), HexColor("#566573")
ACCENT, TRAIT = HexColor("#1D5C96"), HexColor("#D8DEE4")
MARGE = 14 * mm

TEXTE = ParagraphStyle("texte", fontName=NORMAL, fontSize=7.5, leading=10, textColor=ENCRE)
DROITE = ParagraphStyle("droite", TEXTE, alignment=TA_RIGHT)
ENTETE = ParagraphStyle("entete", TEXTE, fontName=GRAS, textColor=DOUCE)
ENTETE_DROITE = ParagraphStyle("entete_droite", ENTETE, alignment=TA_RIGHT)
TITRE = ParagraphStyle("titre", TEXTE, fontName=GRAS, fontSize=15, leading=20, spaceAfter=6)
SECTION = ParagraphStyle(
    "section", TEXTE, fontName=GRAS, fontSize=9.5, leading=13, spaceBefore=12, spaceAfter=4
)
NOTE = ParagraphStyle("note", TEXTE, textColor=DOUCE, spaceBefore=3)
TOTAL = ParagraphStyle("total", TEXTE, fontName=GRAS)
TOTAL_DROITE = ParagraphStyle("total_droite", TOTAL, alignment=TA_RIGHT)


def _texte(valeur: Valeur, style: ParagraphStyle = TEXTE) -> Paragraph:
    # Le texte saisi ne doit pas être lu comme des balises de mise en forme.
    return Paragraph(escape(en_texte(valeur)).replace("\n", "<br/>"), style)


def _paires(paires: Sequence[tuple[str, Valeur]], largeur: float) -> Table:
    lignes = [[_texte(nom, NOTE), _texte(valeur)] for nom, valeur in paires]
    table = Table(lignes, [largeur * 0.22, largeur * 0.78], hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (0, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ]
        )
    )
    return table


def _tableau(tableau: Tableau, largeur: float) -> list[Flowable]:
    blocs: list[Flowable] = [_texte(tableau.titre, SECTION)] if tableau.titre else []
    if not tableau.lignes:
        return [*blocs, _texte(tableau.vide, NOTE)]
    parts = sum(c.largeur for c in tableau.colonnes)
    nombres = [c.genre is Genre.NOMBRE for c in tableau.colonnes]
    contenu: list[list[Any]] = [
        [
            _texte(c.titre, ENTETE_DROITE if droite else ENTETE)
            for c, droite in zip(tableau.colonnes, nombres, strict=True)
        ]
    ]
    for ligne in tableau.lignes:
        contenu.append(
            [
                _texte(v, DROITE if droite else TEXTE)
                for v, droite in zip(ligne, nombres, strict=True)
            ]
        )
    table = Table(contenu, [largeur * c.largeur / parts for c in tableau.colonnes], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, ACCENT),
                ("LINEBELOW", (0, 1), (-1, -1), 0.4, TRAIT),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("LEFTPADDING", (0, 0), (0, -1), 0),
                ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return [*blocs, table]


def _cadres(cadres: Sequence[Cadre], largeur: float) -> Table:
    cases = [
        [_texte(c.titre, ENTETE), _texte(c.nom, TOTAL), *(_texte(ligne) for ligne in c.lignes)]
        for c in cadres
    ]
    table = Table([cases], [largeur / len(cadres)] * len(cadres), hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (0, -1), 0),
                ("LINEABOVE", (0, 0), (-1, 0), 0.8, ACCENT),
            ]
        )
    )
    return table


def _totaux(totaux: Sequence[tuple[str, Valeur]], largeur: float) -> Table:
    lignes = [[_texte(nom, TOTAL), _texte(valeur, TOTAL_DROITE)] for nom, valeur in totaux]
    table = Table(lignes, [largeur * 0.32, largeur * 0.18], hAlign="RIGHT")
    table.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, 0), (-1, 0), 0.8, ACCENT),
                ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
            ]
        )
    )
    return table


class _Pages(Canvas):
    """Écrit l'en-tête et le pied une fois le nombre de pages connu."""

    def __init__(
        self, *arguments: Any, titre: str, marque: str, edition: str, **options: Any
    ) -> None:
        super().__init__(*arguments, **options)
        self.titre, self.marque, self.edition = titre, marque, edition
        self._pages: list[dict[str, Any]] = []

    def showPage(self) -> None:
        self._pages.append(dict(self.__dict__))
        self._startPage()  # type: ignore[attr-defined]

    def save(self) -> None:
        for numero, page in enumerate(self._pages, start=1):
            self.__dict__.update(page)
            self._encadrer(numero, len(self._pages))
            super().showPage()
        super().save()

    def _encadrer(self, numero: int, total: int) -> None:
        largeur, hauteur = self._pagesize  # type: ignore[attr-defined]
        self.setFillColor(ACCENT)
        self.setFont(GRAS, 10)
        self.drawString(MARGE, hauteur - 12 * mm, self.marque)
        self.setFillColor(DOUCE)
        self.setFont(NORMAL, 7)
        self.drawRightString(largeur - MARGE, hauteur - 12 * mm, self.titre)
        self.setStrokeColor(TRAIT)
        self.line(MARGE, hauteur - 14.5 * mm, largeur - MARGE, hauteur - 14.5 * mm)
        self.drawString(MARGE, 9 * mm, self.edition)
        self.drawRightString(largeur - MARGE, 9 * mm, f"Page {numero} sur {total}")


def composer(
    rapport: Rapport,
    auteur: str,
    paysage: bool = True,
    marque: str = NOM_APPLICATION,
    bas: str = "",
) -> bytes:
    """``marque`` est le nom en haut de page : celui de la société sur une facture.

    ``bas`` remplace la date d'édition en bas de page.
    """
    format_page = landscape(A4) if paysage else A4
    largeur = format_page[0] - 2 * MARGE
    sortie = io.BytesIO()
    document = SimpleDocTemplate(
        sortie,
        pagesize=format_page,
        # Le cadre de ReportLab ajoute 6 points de chaque côté.
        leftMargin=MARGE - 6,
        rightMargin=MARGE - 6,
        topMargin=20 * mm,
        bottomMargin=16 * mm,
        title=rapport.titre,
        author=marque,
        lang="fr",
    )
    blocs: list[Flowable] = [_texte(rapport.titre, TITRE)]
    if rapport.cadres:
        blocs += [_cadres(rapport.cadres, largeur), Spacer(0, 8)]
    if rapport.criteres:
        blocs.append(_paires(rapport.criteres, largeur))
        blocs.append(Spacer(0, 8))
    for tableau in rapport.tableaux:
        blocs += _tableau(tableau, largeur)
    if rapport.totaux:
        blocs += [Spacer(0, 8), _totaux(rapport.totaux, largeur)]
    if rapport.notes:
        blocs += [Spacer(0, 8), *(_texte(note, NOTE) for note in rapport.notes)]

    def ouvrir(*arguments: Any, **options: Any) -> Canvas:
        edition = bas
        if not bas:
            edition = f"Édité le {datetime.now():%d/%m/%Y à %H:%M} par {auteur}"
        return _Pages(*arguments, titre=rapport.titre, marque=marque, edition=edition, **options)

    document.build(blocs, canvasmaker=ouvrir)
    return sortie.getvalue()
