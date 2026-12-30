"""Classement et lecture sans IA, par mots clés et formats connus.

Moins complet que l'IA, mais toujours disponible : ni réseau, ni clé, ni coût.
"""

import re
from collections.abc import Collection
from decimal import Decimal

from transivar_shared.commun import normaliser
from transivar_shared.dossiers import Incoterm, TypeConteneur, normaliser_conteneur
from transivar_shared.extraction import Cible, en_texte

from transivar_server.modules.extraction.proposition import Extraction, ValeurLue, epurer
from transivar_server.modules.extraction.texte import DATE, NOMBRE, lire_date, lire_nombres

TITRES = {
    "FACTURE_COMMERCIALE": ("commercial invoice", "facture commerciale", "invoice", "facture",
                            "فاتورة تجارية", "فاتورة"),
    "FACTURE_DEFINITIVE": ("facture definitive", "final invoice"),
    "LISTE_COLISAGE": ("packing list", "liste de colisage", "note de colisage", "قائمة التعبئة"),
    "CONNAISSEMENT": ("bill of lading", "connaissement", "sea waybill", "سند الشحن",
                      "بوليصة الشحن"),
    "LTA": ("air waybill", "lettre de transport aerien"),
    "CMR": ("lettre de voiture", "cmr"),
    "TITRE_DOMICILIE": ("facture domiciliee", "titre de commerce exterieur"),
    "CERTIFICAT_ORIGINE": ("certificate of origin", "certificat d'origine",
                           "certificat de circulation", "شهادة المنشأ"),
    "AMC": ("autorisation de mise a la consommation",),
    "AUTORISATION_IMPORTATION": ("autorisation d'importation", "import permit", "import licence"),
    "CERTIFICAT_PHYTOSANITAIRE": ("phytosanitary certificate", "certificat phytosanitaire"),
    "CERTIFICAT_VETERINAIRE": ("veterinary certificate", "certificat veterinaire"),
    "FICHE_SECURITE": ("safety data sheet", "fiche de donnees de securite"),
    "JUSTIFICATIF_PAIEMENT": ("quittance",),
}  # fmt: skip
TRANSPORT = {"CONNAISSEMENT", "LTA", "CMR"}
FACTURES = {"FACTURE_COMMERCIALE", "FACTURE_DEFINITIVE", "TITRE_DOMICILIE"}

NUMERO = r"(?:\bn\s?[°ºo]\b\.?|\bn[°º]|\bnos?\b\.?|\bnr\b\.?|number|num[ée]ro|#|رقم)"
# Un code se lit depuis son début : jamais la fin d'un mot commencé par l'étiquette.
CODE = r"(?<![A-Z0-9])(?=[A-Z0-9/.\-]*\d)[A-Z0-9][A-Z0-9/.\-]{2,40}"
REFERENCES = {
    "CONNAISSEMENT": r"(?:\bB\s?/?\s?L\b|bill of lading|connaissement|waybill|سند الشحن)",
    "LTA": r"(?:\bM?AWB\b|air waybill|\bLTA\b)",
    "CMR": r"(?:\bCMR\b|lettre de voiture)",
}
FACTURE = r"(?:facture|invoice|فاتورة)(?:\s+(?:commerciale|d[ée]finitive|domicili[ée]e|تجارية))?"
DEVISES = (
    *("EUR", "USD", "TND", "GBP", "CHF", "JPY", "CNY", "TRY", "MAD", "DZD", "LYD", "EGP"),
    *("AED", "SAR", "CAD", "SEK", "NOK", "DKK", "PLN"),
)
SYMBOLES = {"€": "EUR", "£": "GBP", "US$": "USD"}
ETIQUETTES = {
    nom: f"(?:{'|'.join(ecritures)})"
    for nom, ecritures in {
        "reference": (r"r[ée]f[ée]rence", "رقم", r"certificat[^\n]{0,40}?", r"\bn[°º]"),
        "date_document": (
            r"\bdated?(?:\s+(?:de (?:la )?facture|d['’][ée]mission|of issue|du document))?",
            r"(?:invoice|issue) date",
            "التاريخ",
        ),
        "expire_le": (
            r"valable jusqu['’]au",
            r"valid(?:ity)? until",
            "expiry date",
            r"date d['’]expiration",
            r"expires? (?:on|le)",
        ),
        "incoterm": (
            r"incoterms?(?:\s*(?:®|2020|2010))?",
            "terms of delivery",
            "conditions de livraison",
        ),
        "reference_client": (
            r"votre r[ée]f[ée]rence",
            r"your ref(?:erence)?\.?",
            "purchase order",
            "(?:bon de )?commande",
            r"\bP\.?O\.?",
            r"\border",
        ),
        "moyen": (r"\bvessel(?:\s*name)?", "navire", "السفينة"),
        "lieu_depart": (
            "port of loading",
            "port de chargement",
            "airport of departure",
            r"a[ée]roport de d[ée]part",
            "ميناء الشحن",
        ),
        "lieu_arrivee": (
            "port of discharge",
            r"port de d[ée]chargement",
            "airport of destination",
            r"a[ée]roport de destination",
            "ميناء التفريغ",
        ),
        "depart_prevu": (r"\bETD\b", r"date de d[ée]part pr[ée]vue"),
        "arrivee_prevue": (r"\bETA\b", r"date d['’]arriv[ée]e pr[ée]vue"),
        "poids_brut": ("poids brut", "gross weight", "الوزن الإجمالي"),
        "poids_net": ("poids net", "net weight", "الوزن الصافي"),
        "colis": ("nombre de colis", r"(?:number|no\.?) of (?:packages|pkgs)", "عدد الطرود"),
    }.items()
}
UNITES = {
    "kg": "KG", "kgs": "KG", "kilogrammes": "KG", "t": "T", "tonnes": "T", "mt": "T",
    "pcs": "U", "pce": "U", "pces": "U", "pieces": "U", "pieces.": "U", "units": "U",
    "unites": "U", "ea": "U", "u": "U", "m": "M", "ml": "M", "m2": "M2", "m3": "M3",
    "l": "L", "litres": "L", "ctn": "CARTON", "cartons": "CARTON", "paires": "PAIRE",
    "pairs": "PAIRE", "sets": "SET",
}  # fmt: skip
CONTENEUR = r"\b[A-Z]{3}[UJZ][\s-]?\d{3}[\s-]?\d{3}[\s/-]?\d\b"
TAILLE = (
    r"\b(20|40|45)\s?(?:['’]|ft|pieds)?\s?-?"
    r"(HC|HQ|DV|DC|GP|DRY|ST|RF|RH|OT|FR|TK)\b|\b(22|42|45)([GRUPT])\d\b"
)
# Une espace sépare aussi les colonnes : les chiffres nationaux doivent toucher le code.
CODE_NGP = r"(?<![\d.])\d{4}([. ]?)\d{2}\1\d{2}(?:\.?\d{1,3})?(?![\d.,]*\d)"


def classer(texte: str, connus: Collection[str]) -> str | None:
    """Type du document d'après son titre : la première ligne courte qui le nomme."""
    for ligne in texte.splitlines()[:60]:
        propre = " ".join(normaliser(ligne).split())
        trouves = [
            (len(cle), code)
            for code, cles in TITRES.items()
            if code in connus
            for cle in cles
            if re.search(rf"\b{re.escape(normaliser(cle))}\b", propre)
            and len(propre) <= len(cle) + 45
        ]
        if trouves:
            return max(trouves)[1]
    return None


def _apres(texte: str, etiquette: str, motif: str, options: int = re.IGNORECASE) -> str | None:
    """Valeur placée après une étiquette, sur la même ligne ou au début de la suivante."""
    trouve = re.search(rf"{etiquette}[ \t]*[:=\-]?\s*({motif})", texte, options)
    return trouve[1].strip(" .-/") if trouve else None


def _date(texte: str, etiquette: str) -> str | None:
    lue = _apres(texte, etiquette, DATE)
    jour = lire_date(lue) if lue else None
    return jour.isoformat() if jour else None


def _nombre(texte: str, etiquette: str) -> str | None:
    lu = _apres(texte, etiquette, NOMBRE)
    valeurs = lire_nombres(lu) if lu else set()
    return en_texte(max(valeurs)) if valeurs else None


def _lieu(texte: str, etiquette: str) -> str | None:
    lu = _apres(texte, etiquette, r"[^\W\d_][^\n:;|]{1,60}")
    # Deux espaces séparent deux colonnes d'un formulaire.
    return re.split(r"\s{2,}|\t", lu)[0].strip(" ,") if lu else None


def _devise(texte: str) -> str | None:
    codes = "|".join(DEVISES)
    if nommee := _apres(texte, r"(?:devise|currency|monnaie|العملة)", rf"\b(?:{codes})\b"):
        return nommee.upper()
    presentes = set(re.findall(rf"\b(?:{codes})\b", texte))
    presentes |= {code for symbole, code in SYMBOLES.items() if symbole in texte}
    return presentes.pop() if len(presentes) == 1 else None


def _conteneurs(texte: str) -> list[ValeurLue]:
    trouves: dict[str, tuple[int, int]] = {}
    for m in re.finditer(CONTENEUR, texte):
        try:
            trouves.setdefault(normaliser_conteneur(m.group()), (m.start(), m.end()))
        except ValueError:
            continue
    places = sorted(trouves.items(), key=lambda t: t[1])
    lues = []
    for rang, (numero, (debut, fin)) in enumerate(places):
        suite = places[rang + 1][1][0] if rang + 1 < len(places) else fin + 200
        ligne = texte.find("\n", fin)
        details = texte[debut : min(suite, fin + 200)]
        lues.append(ValeurLue(Cible.CONTENEUR, "numero", numero, rang))
        # La taille est sur la ligne du conteneur ; ailleurs, elle parle peut-être d'un autre.
        if type_ := _taille(texte[debut : min(suite, ligne if ligne >= 0 else suite)]):
            lues.append(ValeurLue(Cible.CONTENEUR, "type", type_, rang))
        plomb = _apres(details, rf"(?:seal|plomb|scell[ée])\s*{NUMERO}?", CODE)
        if plomb:
            lues.append(ValeurLue(Cible.CONTENEUR, "plomb", plomb, rang))
    return lues


def _taille(ligne: str) -> str | None:
    trouve = re.search(TAILLE, ligne, re.IGNORECASE)
    if trouve is None:
        return None
    pieds, genre, iso, famille = trouve.groups()
    genre = genre or {"G": "DRY", "R": "RF", "U": "OT", "P": "FR", "T": "TK"}[famille.upper()]
    genre = genre.upper()
    if genre in ("OT", "FR", "TK"):
        return str(TypeConteneur(genre))
    haut = genre in ("HC", "HQ") or iso == "45"
    vingt = pieds == "20" or iso == "22"
    if genre in ("RF", "RH"):
        return str(TypeConteneur.REEFER20 if vingt else TypeConteneur.REEFER40)
    if vingt:
        return str(TypeConteneur.DRY20)
    return str(TypeConteneur.HC40 if haut else TypeConteneur.DRY40)


def _marchandises(texte: str, avec_valeur: bool) -> list[ValeurLue]:
    """Lignes qui portent un code de nomenclature : désignation, quantité, valeur."""
    lues: list[ValeurLue] = []
    rang = 0
    for ligne in texte.splitlines():
        code = re.search(CODE_NGP, ligne)
        if code is None or re.search(CONTENEUR, ligne):
            continue
        avant, apres = ligne[: code.start()], ligne[code.end() :]
        nom = max(
            (m.strip(" -:;,.") for m in re.findall(r"[^\W\d_][^\n]*", avant) or [""]), key=len
        )
        if len(nom) < 4 or re.fullmatch(r"(?:hs|ngp|code|tarif|sh)[\s\w.:/°-]{0,20}", nom, re.I):
            nom = ""
        elements = {"designation": nom[:160], "code_ngp": re.sub(r"\D", "", code.group())}
        mesure = re.search(rf"({NOMBRE})\s*([^\W\d_]+[23]?)\b", apres)
        unite = UNITES.get(normaliser(mesure[2])) if mesure else None
        if mesure and unite:
            elements |= {
                "quantite": en_texte(max(lire_nombres(mesure[1]))) or "",
                "unite": unite,
            }
            montants = re.findall(NOMBRE, apres[mesure.end() :])
            if avec_valeur and montants:
                elements["valeur"] = en_texte(max(lire_nombres(montants[-1]))) or ""
        lues += [ValeurLue(Cible.MARCHANDISE, c, v, rang) for c, v in elements.items() if v]
        rang += 1
    totaux = {
        champ: _nombre(texte, rf"{ETIQUETTES[champ]}[^\n\d]{{0,25}}")
        for champ in ("poids_brut", "poids_net", "colis")
    }
    if rang <= 1:
        # Avec plusieurs marchandises, un total ne dit rien de chacune.
        lues += [ValeurLue(Cible.MARCHANDISE, c, v) for c, v in totaux.items() if v]
    return lues


def extraire(texte: str, connus: Collection[str], actuel: str | None = None) -> Extraction:
    type_ = classer(texte, connus)
    nature = type_ or actuel or ""
    reference = _apres(texte, rf"{REFERENCES.get(nature, FACTURE)}\s*{NUMERO}", CODE)
    if reference is None and nature not in FACTURES | TRANSPORT:
        reference = _apres(texte, rf"{ETIQUETTES['reference']}\s*{NUMERO}?", CODE)
    trouvees: dict[tuple[Cible, str], str | None] = {
        (Cible.DOCUMENT, "type"): type_,
        (Cible.DOCUMENT, "reference"): reference,
        (Cible.DOCUMENT, "date_document"): _date(texte, ETIQUETTES["date_document"]),
        (Cible.DOCUMENT, "expire_le"): _date(texte, ETIQUETTES["expire_le"]),
    }
    if nature in FACTURES:
        codes = rf"\b(?:{'|'.join(Incoterm)})\b"
        trouvees |= {
            # Sans étiquette, seul un code suivi d'un lieu est retenu : « CIF Radès ».
            (Cible.DOSSIER, "incoterm"): _apres(texte, ETIQUETTES["incoterm"], codes)
            or _apres(texte, "", rf"{codes}(?=\s+[A-Z])", 0),
            (Cible.DOSSIER, "devise"): _devise(texte),
            (Cible.DOSSIER, "reference_client"): _apres(
                texte, rf"{ETIQUETTES['reference_client']}\s*{NUMERO}?", CODE
            ),
        }
    if nature in TRANSPORT:
        vol = _apres(texte, rf"(?:flight|\bvol)\s*{NUMERO}?", r"[A-Z0-9]{2}\s?\d{2,4}")
        voyage = _apres(texte, rf"(?:voyage|voy\.)\s*{NUMERO}?", CODE)
        trouvees |= {
            (Cible.EXPEDITION, "titre"): reference,
            (Cible.EXPEDITION, "moyen"): _lieu(texte, ETIQUETTES["moyen"]) or vol,
            (Cible.EXPEDITION, "voyage"): voyage,
            (Cible.EXPEDITION, "lieu_depart"): _lieu(texte, ETIQUETTES["lieu_depart"]),
            (Cible.EXPEDITION, "lieu_arrivee"): _lieu(texte, ETIQUETTES["lieu_arrivee"]),
            (Cible.EXPEDITION, "depart_prevu"): _date(texte, ETIQUETTES["depart_prevu"]),
            (Cible.EXPEDITION, "arrivee_prevue"): _date(texte, ETIQUETTES["arrivee_prevue"]),
        }
    valeurs = [ValeurLue(cible, champ, v) for (cible, champ), v in trouvees.items() if v]
    if nature in FACTURES | TRANSPORT | {"LISTE_COLISAGE"}:
        valeurs += _conteneurs(texte)
        valeurs += _marchandises(texte, nature in FACTURES)
    return Extraction(epurer(valeurs))


def total_annonce(texte: str) -> Decimal | None:
    """Montant total écrit sur une facture, pour contrôler la somme des lignes."""
    lu = _nombre(
        texte,
        r"(?:(?:grand |invoice )?total(?:\s+(?:amount|invoice|facture|g[ée]n[ée]ral|ht|due))?"
        r"|montant total)[^\n\d]{0,30}",
    )
    return Decimal(lu) if lu else None
