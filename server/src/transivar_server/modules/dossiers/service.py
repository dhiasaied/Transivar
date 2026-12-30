"""Règles des dossiers."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy import Select, exists, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from transivar_shared.dossiers import (
    ChangementStatut,
    ConteneurSaisie,
    DossierCreation,
    DossierSaisie,
    ExpeditionSaisie,
    MarchandiseSaisie,
    Mode,
    Sens,
    StatutDossier,
)

from transivar_server.modules.acces.autorisation import Acteur
from transivar_server.modules.agences.modeles import Agence
from transivar_server.modules.dossiers.modeles import (
    Compteur,
    Conteneur,
    Dossier,
    Evenement,
    Expedition,
    Marchandise,
)
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.audit import Auteur
from transivar_server.noyau.depot import (
    appliquer,
    champ_refuse,
    charger,
    contient,
    introuvable,
    refus,
    supprimer,
    verifier_version,
)
from transivar_server.noyau.modeles import maintenant

# Chaque module y ajoute ce qui empêche de clôturer un dossier.
CONTROLES_CLOTURE: list[Callable[[Session, Dossier], list[str]]] = []


def ajouter_evenement(session: Session, dossier: Dossier, texte: str) -> None:
    auteur: Auteur = session.info.get("auteur", Auteur())
    session.add(Evenement(dossier_id=dossier.id, auteur=auteur.nom, texte=texte))


def ouvrir(session: Session, acteur: Acteur, id_: UUID) -> Dossier:
    """Dossier en lecture, limité aux agences de l'utilisateur."""
    dossier = charger(session, Dossier, id_)
    acteur.exiger_agence(dossier.agence_id)
    return dossier


def ouvrir_pour_modifier(session: Session, acteur: Acteur, id_: UUID) -> Dossier:
    """Verrouille le dossier : il ne peut pas être clôturé pendant l'écriture."""
    dossier = session.scalar(
        select(Dossier)
        .where(Dossier.id == id_)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if dossier is None:
        raise introuvable()
    acteur.exiger_agence(dossier.agence_id)
    if not dossier.statut.modifiable:
        raise refus(f"Ce dossier est {dossier.statut.libelle.lower()} : rouvrez-le d'abord.")
    return dossier


def numeroter(session: Session, serie: str) -> int:
    """Numéro suivant, sans trou ni doublon même si plusieurs postes créent ensemble."""
    ajout = insert(Compteur).values(serie=serie, valeur=1)
    valeur: int | None = session.scalar(
        ajout.on_conflict_do_update(
            index_elements=[Compteur.serie], set_={"valeur": Compteur.valeur + 1}
        ).returning(Compteur.valeur)
    )
    assert valeur is not None  # noqa: S101
    return valeur


def verifier_tiers(session: Session, champ: str, id_: UUID | None, role: str | None) -> None:
    if id_ is None:
        return
    tiers = session.get(Tiers, id_)
    if tiers is None or tiers.supprime_le or (role and not getattr(tiers, f"est_{role}")):
        nom = {"client": "un client", "transporteur": "un transporteur"}.get(
            role or "", "un partenaire"
        )
        raise champ_refuse(champ, f"Choisissez {nom} de la liste.")


def _verifier_dossier(session: Session, donnees: DossierSaisie) -> None:
    verifier_tiers(session, "client_id", donnees.client_id, "client")
    verifier_tiers(session, "correspondant_id", donnees.correspondant_id, None)


def creer(session: Session, acteur: Acteur, donnees: DossierCreation) -> Dossier:
    if not acteur.voit_agence(donnees.agence_id):
        raise champ_refuse("agence_id", "Choisissez une agence de la liste.")
    agence = charger(session, Agence, donnees.agence_id)
    _verifier_dossier(session, donnees)
    sens = "IMP" if donnees.sens is Sens.IMPORT else "EXP"
    serie = f"{agence.code}-{sens}-{maintenant().astimezone().year}"
    valeurs = donnees.model_dump()
    if donnees.id is None:
        del valeurs["id"]
    dossier = Dossier(
        **valeurs, numero=f"{serie}-{numeroter(session, serie):05d}", statut=StatutDossier.OUVERT
    )
    session.add(dossier)
    session.flush()
    ajouter_evenement(session, dossier, "Dossier créé")
    return dossier


def modifier(
    session: Session, acteur: Acteur, id_: UUID, version: int, donnees: DossierSaisie
) -> Dossier:
    dossier = ouvrir_pour_modifier(session, acteur, id_)
    verifier_version(dossier, version)
    if (donnees.agence_id, donnees.sens) != (dossier.agence_id, dossier.sens):
        raise refus("L'agence et le sens font partie du numéro : ils ne peuvent pas changer.")
    if donnees.mode is Mode.AERIEN and dossier.conteneurs:
        raise champ_refuse("mode", "Ce dossier contient des conteneurs.")
    _verifier_dossier(session, donnees)
    appliquer(dossier, donnees)
    return dossier


def changer_statut(
    session: Session, acteur: Acteur, id_: UUID, version: int, demande: ChangementStatut
) -> Dossier:
    dossier = session.scalar(
        select(Dossier)
        .where(Dossier.id == id_)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if dossier is None:
        raise introuvable()
    acteur.exiger_agence(dossier.agence_id)
    verifier_version(dossier, version)
    ancien, nouveau = dossier.statut, demande.statut
    if nouveau not in ancien.suivants:
        raise refus(f"Passage impossible de « {ancien.libelle} » à « {nouveau.libelle} ».")
    if not demande.motif and (nouveau is StatutDossier.ANNULE or not ancien.modifiable):
        raise champ_refuse("motif", "Indiquez un motif.")
    texte = f"Statut : {ancien.libelle} → {nouveau.libelle}"
    if nouveau is StatutDossier.CLOTURE:
        obstacles = [o for controle in CONTROLES_CLOTURE for o in controle(session, dossier)]
        if obstacles and not demande.motif:
            raise refus("Le dossier n'est pas prêt à être clôturé.", obstacles)
        if obstacles:
            texte += " par dérogation. Points restants : " + " ".join(obstacles)
    if demande.motif:
        texte += f"\nMotif : {demande.motif}"
    dossier.statut = nouveau
    ajouter_evenement(session, dossier, texte)
    return dossier


def demarrer(session: Session, dossier: Dossier) -> None:
    if dossier.statut is StatutDossier.OUVERT:
        dossier.statut = StatutDossier.EN_COURS


def chercher(
    acteur: Acteur,
    q: str = "",
    sens: Sens | None = None,
    mode: Mode | None = None,
    statut: StatutDossier | None = None,
    agence_id: UUID | None = None,
    client_id: UUID | None = None,
) -> Select[Dossier]:
    requete = select(Dossier).where(
        Dossier.supprime_le.is_(None), acteur.filtre_agences(Dossier.agence_id)
    )
    for colonne, valeur in (
        (Dossier.sens, sens),
        (Dossier.mode, mode),
        (Dossier.statut, statut),
        (Dossier.agence_id, agence_id),
        (Dossier.client_id, client_id),
    ):
        if valeur is not None:
            requete = requete.where(colonne == valeur)
    if q.strip():
        code = "".join(q.split()).upper()
        requete = requete.where(
            or_(
                contient(Dossier.recherche, q),
                Dossier.client_id.in_(select(Tiers.id).where(contient(Tiers.recherche, q))),
                exists().where(
                    Conteneur.dossier_id == Dossier.id,
                    Conteneur.supprime_le.is_(None),
                    Conteneur.numero.startswith(code, autoescape=True),
                ),
                exists().where(
                    Expedition.dossier_id == Dossier.id,
                    Expedition.supprime_le.is_(None),
                    Expedition.titre.startswith(q.strip().upper(), autoescape=True),
                ),
            )
        )
    return requete.order_by(Dossier.cree_le.desc(), Dossier.id)


type Element = Marchandise | Expedition | Conteneur


def _conteneurs(session: Session, dossier: Dossier, ids: list[UUID]) -> list[Conteneur]:
    connus = {c.id: c for c in dossier.conteneurs}
    if not set(ids) <= connus.keys():
        raise champ_refuse("conteneurs", "Choisissez des conteneurs de ce dossier.")
    return [connus[i] for i in dict.fromkeys(ids)]


def enregistrer_element(
    session: Session, dossier: Dossier, element: Element, donnees: Any
) -> Element:
    """Ajoute ou modifie un élément après avoir contrôlé ses liens avec le dossier."""
    match donnees:
        case MarchandiseSaisie():
            assert isinstance(element, Marchandise)  # noqa: S101
            conteneurs = _conteneurs(session, dossier, donnees.conteneurs)
            appliquer(element, donnees, sauf={"conteneurs"})
            if {c.id for c in element.liste_conteneurs} != set(donnees.conteneurs):
                element.liste_conteneurs = conteneurs
                # Une liaison seule ne change pas la ligne : on force une nouvelle version.
                element.modifie_le = maintenant()
        case ExpeditionSaisie():
            verifier_tiers(session, "transporteur_id", donnees.transporteur_id, "transporteur")
            if donnees.mode is Mode.AERIEN and any(
                c.expedition_id == element.id for c in dossier.conteneurs if element.id
            ):
                raise champ_refuse("mode", "Cette expédition contient des conteneurs.")
            appliquer(element, donnees)
        case ConteneurSaisie():
            connues = {e.id: e for e in dossier.expeditions}
            expedition = connues.get(donnees.expedition_id) if donnees.expedition_id else None
            if donnees.expedition_id and expedition is None:
                raise champ_refuse("expedition_id", "Choisissez une expédition de ce dossier.")
            if (expedition.mode if expedition else dossier.mode) is Mode.AERIEN:
                raise refus("Le transport aérien n'utilise pas ces conteneurs.")
            appliquer(element, donnees)
    element.dossier_id = dossier.id
    session.add(element)
    session.flush()
    return element


def charger_element[T: (Marchandise, Expedition, Conteneur)](
    session: Session, dossier: Dossier, modele: type[T], id_: UUID, version: int
) -> T:
    element = charger(session, modele, id_)
    if element.dossier_id != dossier.id:
        raise introuvable()
    verifier_version(element, version)
    return element


def supprimer_element(element: Element, version: int) -> None:
    if isinstance(element, Conteneur):
        element.marchandises = []
    elif isinstance(element, Marchandise):
        element.liste_conteneurs = []
    supprimer(element, version)
