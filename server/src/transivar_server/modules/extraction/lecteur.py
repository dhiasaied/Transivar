"""Lit un fichier déposé dans un processus à part, sans accès aux secrets du serveur.

Un fichier piégé ne peut ainsi arrêter que cette lecture. L'entrée standard reçoit une
ligne de paramètres JSON puis le fichier ; la sortie est un objet JSON.
"""

import base64
import html
import io
import json
import re
import sys
import warnings
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from PIL import Image, ImageOps

PAGES = 20
CARACTERES = 200_000
COTE = 4000
# En dessous, la page n'est qu'une image : le texte est lu par OCR.
TEXTE_MINIMAL = 25
OCR_FIABLE = 0.85
REDUCTION = 0.7
CHIFFRES = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789", "\x00")
Image.MAX_IMAGE_PIXELS = 60_000_000


def langues(dossier: str) -> list[str]:
    presentes = {f.stem for f in Path(dossier).glob("*.traineddata")}
    return [langue for langue in ("fra", "eng", "ara") if langue in presentes]


def _reconnaitre(image: Image.Image, dossier: str) -> tuple[str, float]:
    """Texte et fiabilité de l'OCR ; l'arabe est ajouté si la première lecture est douteuse."""
    from tesserocr import PSM, PyTessBaseAPI

    connues = langues(dossier)
    if not connues:
        return "", 0.0
    latines = [langue for langue in connues if langue != "ara"]
    essais = [(latines or connues, 1.0)]
    if "ara" in connues:
        # Selon la taille des lettres, des lignes arabes courtes sont sautées : deux échelles.
        essais += [(connues, 1.0), (connues, REDUCTION)]
    meilleur, etendue = ("", 0.0), 0.0
    for langues_essai, echelle in essais:
        with PyTessBaseAPI(path=dossier, lang="+".join(langues_essai), psm=PSM.AUTO) as moteur:
            if "ara" not in langues_essai:
                # Garde l'écart entre les colonnes ; en arabe, ce réglage colle les mots.
                moteur.SetVariable("preserve_interword_spaces", "1")
            moteur.SetImage(image if echelle == 1 else ImageOps.scale(image, echelle))
            moteur.SetSourceResolution(300)
            texte = moteur.GetUTF8Text()
            qualite = moteur.MeanTextConf() / 100 if texte.strip() else 0.0
        # Une lecture sûre mais incomplète ne vaut pas une lecture entière.
        lu = qualite * len(re.findall(r"\w", texte))
        if lu > etendue:
            meilleur, etendue = (texte, qualite), lu
        if latines and langues_essai == latines and qualite >= OCR_FIABLE:
            break
    return meilleur


def _reduire(image: Image.Image, cote: int) -> Image.Image:
    propre = ImageOps.exif_transpose(image).convert("RGB")
    propre.thumbnail((cote, cote))
    return propre


def _coder(image: Image.Image, cote: int, format_: str) -> str:
    sortie = io.BytesIO()
    _reduire(image, cote).save(sortie, format_, **({"quality": 80} if format_ == "JPEG" else {}))
    return base64.b64encode(sortie.getvalue()).decode()


def _page(texte: str, qualite: float, ocr: bool) -> dict[str, Any]:
    return {
        "texte": texte.translate(CHIFFRES).replace("\r\n", "\n"),
        "qualite": round(qualite, 3),
        "ocr": ocr,
    }


def _lire_image(image: Image.Image, params: dict[str, Any]) -> dict[str, Any]:
    texte, qualite = _reconnaitre(_reduire(image, COTE), params["tessdata"])
    page = _page(texte, qualite, True)
    if params.get("images"):
        page["image"] = _coder(image, 1800, "JPEG")
    return page


def _ouvrir_pdf(octets: bytes) -> Any:
    import pypdfium2

    return pypdfium2.PdfDocument(octets)


def _dessiner(page: Any, resolution: int) -> Image.Image:
    echelle = min(resolution / 72, COTE / max(*page.get_size(), 1))
    image: Image.Image = page.render(scale=echelle).to_pil()
    return image


def _lire_pdf(octets: bytes, params: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    pdf = _ouvrir_pdf(octets)
    pages = []
    for i in range(min(len(pdf), PAGES)):
        texte = pdf[i].get_textpage().get_text_bounded()
        if len(re.findall(r"\w", texte)) >= TEXTE_MINIMAL:
            pages.append(_page(texte, 1.0, False))
        else:
            pages.append(_lire_image(_dessiner(pdf[i], 300), params))
    return pages, len(pdf)


def _lire_classeur(octets: bytes) -> str:
    from openpyxl import load_workbook

    classeur = load_workbook(io.BytesIO(octets), read_only=True, data_only=True)
    lignes: list[str] = []
    for feuille in classeur.worksheets[:10]:
        for ligne in feuille.iter_rows(max_row=2000, max_col=40, values_only=True):
            cellules = [str(c) for c in ligne if c is not None]
            if cellules:
                lignes.append("   ".join(cellules))
    return "\n".join(lignes)


def _lire_word(octets: bytes) -> str:
    with ZipFile(io.BytesIO(octets)) as archive, archive.open("word/document.xml") as contenu:
        xml = contenu.read(20_000_000).decode("utf-8", "ignore")
    # Lu sans analyseur XML : un fichier piégé n'a aucune entité à déployer.
    xml = re.sub(r"</w:(?:p|tr)>", "\n", xml)
    xml = re.sub(r"</w:tc>|<w:tab/>", "   ", xml)
    return html.unescape(re.sub(r"<[^>]*>", "", xml))


def lire(octets: bytes, params: dict[str, Any]) -> dict[str, Any]:
    mime = params["mime"]
    if mime == "application/pdf":
        pages, total = _lire_pdf(octets, params)
    elif mime.startswith("image/"):
        pages, total = [_lire_image(Image.open(io.BytesIO(octets)), params)], 1
    else:
        texte = _lire_classeur(octets) if "sheet" in mime else _lire_word(octets)
        pages, total = [_page(texte, 1.0, False)], 1
    for page in pages:
        page["texte"] = page["texte"][: CARACTERES // len(pages)]
    return {"pages": pages, "total": total}


def dessiner(octets: bytes, params: dict[str, Any]) -> dict[str, Any]:
    if params["mime"] == "application/pdf":
        image = _dessiner(_ouvrir_pdf(octets)[params["page"] - 1], 110)
    else:
        image = Image.open(io.BytesIO(octets))
    return {"image": _coder(image, 1600, "PNG")}


def principal() -> None:
    # Une image démesurée est refusée au lieu d'épuiser la mémoire.
    warnings.simplefilter("error", Image.DecompressionBombWarning)
    params = json.loads(sys.stdin.buffer.readline())
    octets = sys.stdin.buffer.read()
    resultat = dessiner(octets, params) if "page" in params else lire(octets, params)
    sys.stdout.write(json.dumps(resultat))


if __name__ == "__main__":
    principal()
