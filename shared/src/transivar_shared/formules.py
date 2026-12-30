"""Calcule les formules des règles, sans jamais exécuter de code Python libre.

Autorisé : nombres, variables connues, + - * /, comparaisons, and, or, not, min et max.
"""

import ast
import operator
from collections.abc import Mapping
from decimal import Decimal, DivisionByZero, InvalidOperation
from typing import Any

LONGUEUR_MAXIMALE = 300
type Valeur = Decimal | bool

_OPERATIONS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
_COMPARAISONS: dict[type[ast.cmpop], Any] = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}
_FONCTIONS = {"min": min, "max": max}


class FormuleInvalide(ValueError):
    pass


def _nombre(valeur: Valeur) -> Decimal:
    if isinstance(valeur, bool):
        raise FormuleInvalide("La formule utilise un oui/non comme un nombre.")
    return valeur


def _logique(valeur: Valeur) -> bool:
    if not isinstance(valeur, bool):
        raise FormuleInvalide("La formule utilise un nombre comme un oui/non.")
    return valeur


def _calculer(noeud: ast.expr, variables: Mapping[str, Valeur]) -> Valeur:
    match noeud:
        case ast.Constant(value=int() | float()) if not isinstance(noeud.value, bool):
            return Decimal(str(noeud.value))
        case ast.Name(id=nom):
            if nom not in variables:
                raise FormuleInvalide(f"Variable inconnue : {nom}.")
            return variables[nom]
        case ast.BinOp(left=gauche, op=signe, right=droite) if type(signe) in _OPERATIONS:
            valeurs = [_nombre(_calculer(n, variables)) for n in (gauche, droite)]
            return _OPERATIONS[type(signe)](*valeurs)  # type: ignore[no-any-return]
        case ast.UnaryOp(op=ast.USub(), operand=valeur):
            return -_nombre(_calculer(valeur, variables))
        case ast.UnaryOp(op=ast.Not(), operand=valeur):
            return not _logique(_calculer(valeur, variables))
        case ast.BoolOp(op=signe, values=valeurs_bool):
            # Tout est calculé : une erreur ne reste pas cachée derrière un « or ».
            resultats = [_logique(_calculer(v, variables)) for v in valeurs_bool]
            return all(resultats) if isinstance(signe, ast.And) else any(resultats)
        case ast.Compare(left=gauche, ops=[signe], comparators=[droite]) if (
            type(signe) in _COMPARAISONS
        ):
            valeurs = [_nombre(_calculer(n, variables)) for n in (gauche, droite)]
            return bool(_COMPARAISONS[type(signe)](*valeurs))
        case ast.Call(func=ast.Name(id=nom), args=args, keywords=[]) if (
            nom in _FONCTIONS and len(args) >= 2
        ):
            return _FONCTIONS[nom](_nombre(_calculer(a, variables)) for a in args)
    raise FormuleInvalide("La formule contient un élément non autorisé.")


def evaluer(formule: str, variables: Mapping[str, Valeur]) -> Valeur:
    if len(formule) > LONGUEUR_MAXIMALE:
        raise FormuleInvalide("La formule est trop longue.")
    try:
        arbre = ast.parse(formule.strip(), mode="eval")
        return _calculer(arbre.body, variables)
    except (SyntaxError, RecursionError, MemoryError):
        raise FormuleInvalide("La formule est mal écrite.") from None
    except (DivisionByZero, InvalidOperation, ZeroDivisionError):
        raise FormuleInvalide("La formule divise par zéro.") from None


def evaluer_nombre(formule: str, variables: Mapping[str, Valeur]) -> Decimal:
    return _nombre(evaluer(formule, variables))


def evaluer_condition(formule: str, variables: Mapping[str, Valeur]) -> bool:
    return _logique(evaluer(formule, variables))
