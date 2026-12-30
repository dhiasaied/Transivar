"""Règles des tiers et import Excel."""

from pydantic import ValidationError
from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session
from transivar_shared.commun import details_validation
from transivar_shared.tiers import (
    ErreurLigne,
    GenreTiers,
    ResultatImport,
    TiersLecture,
    TiersSaisie,
    normaliser_matricule,
)

from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.audit import noter
from transivar_server.noyau.depot import appliquer, contient
from transivar_server.noyau.excel import lire_classeur, lire_oui_non
from transivar_server.noyau.securite import empreinte

COLONNES = {
    "Raison sociale": "raison_sociale",
    "Client": "est_client",
    "Fournisseur": "est_fournisseur",
    "Transporteur": "est_transporteur",
    "Pays": "pays",
    "Matricule fiscal": "matricule_fiscal",
    "Assujetti TVA": "assujetti_tva",
    "Code douane": "code_douane",
    "RIB ou IBAN": "rib",
    "Adresse": "adresse",
    "Code postal": "code_postal",
    "Ville": "ville",
    "Téléphone": "telephone",
    "Email": "email",
}


def _empreinte(matricule: str | None) -> str | None:
    return empreinte(matricule, "tiers.matricule") if matricule else None


def enregistrer(session: Session, tiers: Tiers, donnees: TiersSaisie) -> Tiers:
    appliquer(tiers, donnees)
    valeur = _empreinte(donnees.matricule_fiscal)
    if tiers.matricule_empreinte != valeur:
        tiers.matricule_empreinte = valeur
    session.add(tiers)
    session.flush()
    return tiers


def lecture(tiers: Tiers, banque: bool) -> TiersLecture:
    resultat = TiersLecture.model_validate(tiers)
    if resultat.rib and not banque:
        resultat.rib = f"•••• {resultat.rib[-4:]}"
    return resultat


def chercher(
    q: str = "", genre: GenreTiers | None = None, pays: str | None = None
) -> Select[Tiers]:
    requete = select(Tiers).where(Tiers.supprime_le.is_(None))
    if q.strip():
        requete = requete.where(
            or_(
                contient(Tiers.recherche, q),
                Tiers.matricule_empreinte == _empreinte(normaliser_matricule(q)),
            )
        )
    if genre:
        colonne = {
            GenreTiers.CLIENT: Tiers.est_client,
            GenreTiers.FOURNISSEUR: Tiers.est_fournisseur,
            GenreTiers.TRANSPORTEUR: Tiers.est_transporteur,
        }[genre]
        requete = requete.where(colonne)
    if pays:
        requete = requete.where(Tiers.pays == pays.upper())
    return requete.order_by(Tiers.recherche, Tiers.id)


def importer(session: Session, octets: bytes, simulation: bool) -> ResultatImport:
    """Contrôle toutes les lignes ; n'enregistre que si aucune n'est en erreur."""
    lignes = lire_classeur(octets, COLONNES)
    connus: dict[str, int | None] = {
        e: None
        for e in session.scalars(
            select(Tiers.matricule_empreinte).where(Tiers.supprime_le.is_(None))
        )
        if e
    }
    valides: list[TiersSaisie] = []
    erreurs: list[ErreurLigne] = []
    for numero, valeurs in lignes:
        for champ in ("est_client", "est_fournisseur", "est_transporteur", "assujetti_tva"):
            if champ in valeurs:
                valeurs[champ] = lire_oui_non(valeurs[champ])
        try:
            donnees = TiersSaisie.model_validate(valeurs)
        except ValidationError as erreur:
            details = details_validation(erreur.errors())
            erreurs += [ErreurLigne(ligne=numero, **d.model_dump()) for d in details]
            continue
        cle = _empreinte(donnees.matricule_fiscal)
        if cle and cle in connus:
            precedente = connus[cle]
            message = (
                f"Matricule déjà présent à la ligne {precedente}."
                if precedente
                else "Ce matricule est déjà enregistré."
            )
            erreurs.append(ErreurLigne(ligne=numero, champ="matricule_fiscal", message=message))
            continue
        if cle:
            connus[cle] = numero
        valides.append(donnees)

    enregistrement = not simulation and not erreurs
    if enregistrement:
        for donnees in valides:
            enregistrer(session, Tiers(), donnees)
        noter(session, "import", "tiers", apres={"lignes": len(valides)})
    return ResultatImport(lignes=len(lignes), erreurs=erreurs, enregistre=enregistrement)
