"""Calcul des droits et taxes. Aucun accès à la base : mêmes données, même résultat."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from transivar_shared.declarations import CalculLigne, MontantTaxe, ResultatCalcul
from transivar_shared.formules import Valeur, evaluer_condition, evaluer_nombre
from transivar_shared.regles import Taxe

MILLIME = Decimal("0.001")


@dataclass(frozen=True)
class Article:
    id: UUID
    designation: str
    code_ngp: str
    valeur: Decimal
    quantite: Decimal
    poids_net: Decimal
    taux_dd: Decimal
    taux_dc: Decimal
    taux_tva: Decimal
    fodec: bool
    avance: bool


def arrondir(montant: Decimal) -> Decimal:
    return montant.quantize(MILLIME, ROUND_HALF_UP)


def repartir(total: Decimal, poids: Sequence[Decimal]) -> list[Decimal]:
    """Partage un montant ; le dernier article reçoit l'écart d'arrondi."""
    somme = sum(poids, Decimal())
    parts = [arrondir(total * p / somme) for p in poids]
    parts[-1] += total - sum(parts, Decimal())
    return parts


def calculer(
    articles: Sequence[Article],
    taxes: Sequence[Taxe],
    taux_change: Decimal,
    frais: Decimal,
    assujetti: bool,
    exigible: bool,
    avertissements: list[str],
) -> ResultatCalcul:
    """Valeur en douane de chaque article, puis taxes dans l'ordre des règles.

    ``frais`` (fret, assurance, autres) est en monnaie locale et se répartit selon la valeur.
    Si ``exigible`` est faux (export, régime suspensif), seule la valeur est calculée.
    """
    valeurs = [arrondir(a.valeur * taux_change) for a in articles]
    parts = repartir(arrondir(frais), [a.valeur for a in articles])
    lignes = []
    for article, valeur, part in zip(articles, valeurs, parts, strict=True):
        variables: dict[str, Valeur] = {
            "VD": valeur + part,
            "taux_dd": article.taux_dd,
            "taux_dc": article.taux_dc,
            "taux_tva": article.taux_tva,
            "quantite": article.quantite,
            "poids_net": article.poids_net,
            "fodec": article.fodec,
            "avance": article.avance,
            "assujetti": assujetti,
        }
        montants = []
        for taxe in taxes if exigible else ():
            due = taxe.si is None or evaluer_condition(taxe.si, variables)
            montant = arrondir(evaluer_nombre(taxe.formule, variables)) if due else Decimal(0)
            variables[taxe.code] = montant
            montants.append(
                MontantTaxe(
                    code=taxe.code,
                    libelle=taxe.libelle,
                    montant=montant,
                    a_verifier=taxe.a_verifier,
                )
            )
        lignes.append(
            CalculLigne(
                ligne_id=article.id,
                designation=article.designation,
                code_ngp=article.code_ngp,
                valeur_douane=valeur + part,
                taxes=montants,
                total=sum((m.montant for m in montants), Decimal()),
            )
        )
    totaux = [
        MontantTaxe(
            code=taxe.code,
            libelle=taxe.libelle,
            montant=sum((ligne.taxes[i].montant for ligne in lignes), Decimal()),
            a_verifier=taxe.a_verifier,
        )
        for i, taxe in enumerate(taxes if exigible else ())
    ]
    return ResultatCalcul(
        lignes=lignes,
        taxes=totaux,
        valeur_douane=sum((ligne.valeur_douane for ligne in lignes), Decimal()),
        total=sum((ligne.total for ligne in lignes), Decimal()),
        avertissements=avertissements,
    )
