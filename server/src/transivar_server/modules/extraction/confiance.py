"""Score de confiance calculé par Transivar, à partir de contrôles vérifiables.

Le modèle d'IA n'est jamais interrogé sur sa propre certitude.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from transivar_shared.commun import normaliser
from transivar_shared.extraction import Cible, controler

from transivar_server.modules.extraction.lecture import TexteLu
from transivar_server.modules.extraction.proposition import ValeurLue
from transivar_server.modules.extraction.regles_locales import total_annonce
from transivar_server.modules.extraction.texte import retrouver

NOMBRES = {"quantite", "valeur", "colis", "poids_brut", "poids_net"}
# Déduites ou traduites : leur écriture dans le document diffère de la valeur proposée.
INTERPRETEES = {
    (Cible.DOCUMENT, "type"),
    (Cible.CONTENEUR, "type"),
    (Cible.MARCHANDISE, "unite"),
    (Cible.MARCHANDISE, "origine"),
}
# Un seul par dossier : une autre valeur ailleurs est une contradiction.
UNIQUES = {(Cible.DOSSIER, "incoterm"), (Cible.DOSSIER, "devise")}
# Départ, bonus et malus sont en points ; le total est pondéré par la qualité de lecture.
BASE, BONUS, MALUS = 70, 15, 30
PLAFOND_ABSENTE, PLAFOND_FORMAT = 35, 20


@dataclass(frozen=True)
class ValeurNotee:
    lue: ValeurLue
    valeur: str
    score: int
    controles: list[dict[str, Any]]
    extrait: str | None
    page: int | None


def _decimal(valeur: str | None) -> Decimal | None:
    try:
        return Decimal(valeur) if valeur else None
    except InvalidOperation:
        return None


def _situer(lue: ValeurLue, valeur: str, texte: TexteLu) -> tuple[str | None, int | None]:
    for numero, page in enumerate(texte.pages, start=1):
        for ecriture in dict.fromkeys((lue.valeur, valeur)):
            trouve = retrouver(page.texte, ecriture, lue.champ in NOMBRES)
            if trouve:
                return trouve, numero
    return None, None


def _vraisemblance(lue: ValeurLue, valeur: str, voisins: dict[str, str]) -> tuple[str, bool] | None:
    """Contrôle propre au champ, en plus de son format."""
    if (lue.cible, lue.champ) == (Cible.CONTENEUR, "numero"):
        return "Chiffre de contrôle du conteneur exact", True
    if lue.champ in ("date_document", "expire_le", "depart_prevu", "arrivee_prevue"):
        jour, auj = date.fromisoformat(valeur), date.today()
        fin = auj + timedelta(days=3660 if lue.champ == "expire_le" else 200)
        if lue.champ == "date_document":
            fin = auj
        return "Date vraisemblable", auj - timedelta(days=730) <= jour <= fin
    if lue.champ in ("poids_net", "poids_brut"):
        net, brut = _decimal(voisins.get("poids_net")), _decimal(voisins.get("poids_brut"))
        if net is not None and brut is not None:
            return "Poids net inférieur au poids brut", net <= brut
    return None


def noter_valeurs(
    lues: list[ValeurLue],
    texte: TexteLu,
    locales: list[ValeurLue] | None,
    ailleurs: dict[tuple[Cible, str], set[str]],
) -> list[ValeurNotee]:
    """Contrôle et note chaque valeur.

    ``locales`` : lecture des règles locales, si une IA a proposé les valeurs.
    ``ailleurs`` : valeurs déjà lues ou saisies pour le même dossier.
    """
    confirmees = {(v.cible, v.champ, normaliser(v.valeur)) for v in locales or []}
    voisins: dict[tuple[Cible, int], dict[str, str]] = {}
    for lue in lues:
        voisins.setdefault((lue.cible, lue.rang), {})[lue.champ] = lue.valeur
    montants = [_decimal(v.valeur) for v in lues if v.champ == "valeur"]
    total = total_annonce("\n".join(p.texte for p in texte.pages)) if montants else None
    somme_exacte = (
        sum((m for m in montants if m is not None), Decimal()) == total if total else None
    )
    notees = []
    for lue in lues:
        valeur, erreur = controler(lue.cible, lue.champ, lue.valeur)
        extrait, page = _situer(lue, valeur, texte)
        cle = (lue.cible, lue.champ)
        controles: list[tuple[str, bool]] = []
        points = BASE
        if erreur:
            controles.append((erreur, False))
        if cle not in INTERPRETEES:
            controles.append(
                ("Écrite dans le document", True)
                if extrait
                else ("Introuvable dans le texte du document", False)
            )
        if not erreur:
            propre = _vraisemblance(lue, valeur, voisins[lue.cible, lue.rang])
            if lue.champ == "valeur" and somme_exacte is not None:
                propre = ("Somme des lignes égale au total de la facture", somme_exacte)
            if propre:
                controles.append(propre)
                points += BONUS if propre[1] else -MALUS
        if locales is not None and (*cle, normaliser(valeur)) in confirmees:
            controles.append(("Trouvée aussi par les règles locales", True))
            points += BONUS
        connues = ailleurs.get(cle, set())
        if normaliser(valeur) in connues:
            controles.append(("Identique ailleurs dans le dossier", True))
            points += BONUS
        elif connues and cle in UNIQUES:
            controles.append(("Différente ailleurs dans le dossier", False))
            points -= MALUS
        qualite = texte.pages[page - 1].qualite if page else min(p.qualite for p in texte.pages)
        if qualite < 1:
            controles.append((f"Lecture optique fiable à {qualite:.0%}", qualite >= 0.75))
        score = round(min(points, 100) * qualite)
        if not extrait and cle not in INTERPRETEES:
            score = min(score, PLAFOND_ABSENTE)
        if erreur:
            score = min(score, PLAFOND_FORMAT)
        notees.append(
            ValeurNotee(
                lue,
                valeur,
                max(score, 0),
                [{"libelle": libelle, "reussi": reussi} for libelle, reussi in controles],
                extrait,
                page,
            )
        )
    return notees
