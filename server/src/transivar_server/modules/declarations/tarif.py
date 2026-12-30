"""Tarif NGP : recherche et import Excel."""

from pydantic import ValidationError
from sqlalchemy import Select, select
from sqlalchemy.orm import Session
from transivar_shared.commun import details_validation
from transivar_shared.declarations import TarifSaisie
from transivar_shared.tiers import ErreurLigne, ResultatImport

from transivar_server.modules.declarations.modeles import Tarif
from transivar_server.noyau.audit import noter
from transivar_server.noyau.depot import appliquer, contient
from transivar_server.noyau.excel import lire_classeur, lire_oui_non

COLONNES = {
    "Code NGP": "code",
    "Libellé": "libelle",
    "Origine": "origine",
    "Droit de douane %": "taux_dd",
    "Droit de consommation %": "taux_dc",
    "TVA %": "taux_tva",
    "FODEC": "fodec",
    "Avance": "avance",
}


def chercher(q: str) -> Select[Tarif]:
    requete = select(Tarif).where(Tarif.supprime_le.is_(None))
    if q.strip():
        requete = requete.where(contient(Tarif.recherche, q))
    return requete.order_by(Tarif.code, Tarif.origine.nulls_first())


def importer(session: Session, octets: bytes, simulation: bool) -> ResultatImport:
    """Ajoute les nouveaux codes et met à jour les autres, seulement si tout est correct."""
    lignes = lire_classeur(octets, COLONNES)
    valides: dict[tuple[str, str | None], TarifSaisie] = {}
    erreurs: list[ErreurLigne] = []
    for numero, valeurs in lignes:
        for champ in ("fodec", "avance"):
            if champ in valeurs:
                valeurs[champ] = lire_oui_non(valeurs[champ])
        for champ in ("taux_dd", "taux_dc", "taux_tva"):
            if champ in valeurs:
                valeurs[champ] = str(valeurs[champ]).replace(",", ".")
        if len(str(valeurs.get("code", ""))) == 7:
            # Excel supprime le zéro initial d'un code enregistré comme nombre.
            valeurs["code"] = f"0{valeurs['code']}"
        try:
            donnees = TarifSaisie.model_validate(valeurs)
        except ValidationError as erreur:
            details = details_validation(erreur.errors())
            erreurs += [ErreurLigne(ligne=numero, **d.model_dump()) for d in details]
            continue
        cle = (donnees.code, donnees.origine)
        if cle in valides:
            message = "Ce code est présent deux fois pour la même origine."
            erreurs.append(ErreurLigne(ligne=numero, champ="code", message=message))
        valides[cle] = donnees
    enregistrement = not simulation and not erreurs
    if enregistrement:
        existants = {
            (t.code, t.origine): t
            for t in session.scalars(select(Tarif).where(Tarif.supprime_le.is_(None)))
        }
        for cle, donnees in valides.items():
            tarif = existants.get(cle)
            if tarif is None:
                tarif = Tarif()
                session.add(tarif)
            appliquer(tarif, donnees)
        noter(session, "import", "tarif_ngp", apres={"lignes": len(valides)})
    return ResultatImport(lignes=len(lignes), erreurs=erreurs, enregistre=enregistrement)
