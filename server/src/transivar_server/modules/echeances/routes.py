"""Routes des échéances, des tarifs de conteneurs et du tableau de bord."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from transivar_shared.acces import Permission
from transivar_shared.commun import Page
from transivar_shared.echeances import (
    CompteAlertes,
    EcheanceLecture,
    EcheanceSaisie,
    Gravite,
    Origine,
    Personne,
    SuiviEcheance,
    TableauBord,
    TarifConteneurLecture,
    TarifConteneurSaisie,
)

from transivar_server.modules.acces.autorisation import Acteur, Lecteur, exiger
from transivar_server.modules.acces.routes import NumeroPage, TaillePage
from transivar_server.modules.declarations.routes import Lisible
from transivar_server.modules.dossiers.routes import Exploitable
from transivar_server.modules.dossiers.service import verifier_tiers
from transivar_server.modules.echeances import bord, service
from transivar_server.modules.echeances.modeles import TarifConteneur
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.base import Transaction
from transivar_server.noyau.depot import (
    charger,
    paginer,
    repondre_page,
    supprimer,
    verifier_version,
)

routes = APIRouter()
Gestionnaire = Annotated[Acteur, Depends(exiger(Permission.DOSSIERS_MODIFIER))]
DU_DOSSIER = "/dossiers/{id_}/echeances"
UNE = DU_DOSSIER + "/{echeance_id}"


@routes.get("/tableau-de-bord", tags=["Tableau de bord"])
def tableau_de_bord(
    acteur: Lecteur, session: Transaction, agence_id: UUID | None = None
) -> TableauBord:
    return bord.tableau(session, acteur, agence_id)


@routes.get("/echeances", tags=["Échéances"])
def lister(
    acteur: Lecteur,
    session: Transaction,
    q: Annotated[str, Query(max_length=100)] = "",
    gravite: Gravite | None = None,
    alertes: bool = False,
    origine: Origine | None = None,
    a_moi: bool = False,
    page: NumeroPage = 1,
    taille: TaillePage = 50,
) -> Page[EcheanceLecture]:
    """``alertes`` garde les échéances dépassées ou proches."""
    urgentes = [Gravite.DEPASSEE, Gravite.PROCHE] if alertes else []
    gravites = [gravite] if gravite else urgentes
    requete = service.chercher(acteur, q, gravites, origine, a_moi)
    elements, total = paginer(session, requete, page, taille)
    return Page(elements=service.lectures(session, elements), total=total, page=page, taille=taille)


@routes.get("/echeances/compte", tags=["Échéances"])
def compter(acteur: Lecteur, session: Transaction) -> CompteAlertes:
    return service.compter(session, acteur)


@routes.get(DU_DOSSIER, tags=["Échéances"])
def lister_dossier(dossier: Lisible, session: Transaction) -> list[EcheanceLecture]:
    return service.du_dossier(session, dossier)


@routes.get("/dossiers/{id_}/equipe", tags=["Échéances"])
def equipe(dossier: Lisible, session: Transaction) -> list[Personne]:
    return [Personne.model_validate(p) for p in service.equipe(session, dossier)]


@routes.post(DU_DOSSIER, status_code=201, tags=["Échéances"])
def creer(
    donnees: EcheanceSaisie, dossier: Exploitable, session: Transaction
) -> list[EcheanceLecture]:
    service.creer(session, dossier, donnees)
    return service.du_dossier(session, dossier)


@routes.put(UNE, tags=["Échéances"])
def modifier(
    echeance_id: UUID,
    version: int,
    donnees: EcheanceSaisie,
    dossier: Exploitable,
    session: Transaction,
) -> list[EcheanceLecture]:
    echeance = service.ouvrir(session, dossier, echeance_id, version)
    service.exiger_saisie(echeance)
    service.enregistrer(session, dossier, echeance, donnees)
    return service.du_dossier(session, dossier)


@routes.put(UNE + "/suivi", tags=["Échéances"])
def suivre(
    echeance_id: UUID,
    version: int,
    donnees: SuiviEcheance,
    dossier: Exploitable,
    session: Transaction,
) -> list[EcheanceLecture]:
    echeance = service.ouvrir(session, dossier, echeance_id, version)
    service.suivre(session, dossier, echeance, donnees)
    return service.du_dossier(session, dossier)


@routes.delete(UNE, status_code=204, tags=["Échéances"])
def effacer(echeance_id: UUID, version: int, dossier: Exploitable, session: Transaction) -> None:
    service.effacer(service.ouvrir(session, dossier, echeance_id, version), version)


def _enregistrer_tarif(
    session: Transaction, tarif: TarifConteneur, donnees: TarifConteneurSaisie
) -> TarifConteneurLecture:
    verifier_tiers(session, "transporteur_id", donnees.transporteur_id, "transporteur")
    valeurs = donnees.model_dump(exclude={"tranches"})
    valeurs["tranches"] = [t.model_dump(mode="json") for t in donnees.tranches]
    for champ, valeur in valeurs.items():
        if getattr(tarif, champ) != valeur:
            setattr(tarif, champ, valeur)
    session.add(tarif)
    session.flush()
    session.refresh(tarif)
    return TarifConteneurLecture.model_validate(tarif)


@routes.get("/tarifs-conteneurs", tags=["Tarifs de conteneurs"])
def lister_tarifs(
    _: Lecteur, session: Transaction, page: NumeroPage = 1, taille: TaillePage = 50
) -> Page[TarifConteneurLecture]:
    requete = (
        select(TarifConteneur)
        .join(Tiers, Tiers.id == TarifConteneur.transporteur_id)
        .where(TarifConteneur.supprime_le.is_(None))
        .order_by(Tiers.recherche, TarifConteneur.nature, TarifConteneur.debut.desc())
    )
    return repondre_page(session, requete, TarifConteneurLecture, page, taille)


@routes.post("/tarifs-conteneurs", status_code=201, tags=["Tarifs de conteneurs"])
def creer_tarif(
    donnees: TarifConteneurSaisie, _: Gestionnaire, session: Transaction
) -> TarifConteneurLecture:
    return _enregistrer_tarif(session, TarifConteneur(), donnees)


@routes.put("/tarifs-conteneurs/{id_}", tags=["Tarifs de conteneurs"])
def modifier_tarif(
    id_: UUID, version: int, donnees: TarifConteneurSaisie, _: Gestionnaire, session: Transaction
) -> TarifConteneurLecture:
    tarif = charger(session, TarifConteneur, id_)
    verifier_version(tarif, version)
    return _enregistrer_tarif(session, tarif, donnees)


@routes.delete("/tarifs-conteneurs/{id_}", status_code=204, tags=["Tarifs de conteneurs"])
def effacer_tarif(id_: UUID, version: int, _: Gestionnaire, session: Transaction) -> None:
    supprimer(charger(session, TarifConteneur, id_), version)
