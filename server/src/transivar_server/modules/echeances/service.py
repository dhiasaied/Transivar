"""Recherche et suivi des échéances."""

from collections.abc import Sequence
from datetime import date
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, func, or_, select
from sqlalchemy.orm import Session, contains_eager, selectinload
from transivar_shared.acces import Role
from transivar_shared.echeances import (
    CompteAlertes,
    EcheanceLecture,
    EcheanceSaisie,
    Gravite,
    Origine,
    Personne,
    SuiviEcheance,
)

from transivar_server.modules.acces.autorisation import Acteur
from transivar_server.modules.acces.modeles import Utilisateur
from transivar_server.modules.agences.modeles import Agence
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.echeances.calcul import OUVERTS
from transivar_server.modules.echeances.conteneurs import (
    Periode,
    charger_tarifs,
    periodes,
    transporteur_de,
)
from transivar_server.modules.echeances.modeles import Echeance
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.audit import noter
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


def filtre_gravite(gravite: Gravite) -> ColumnElement[bool]:
    jour = date.today()
    ouverte = Echeance.faite_le.is_(None)
    debut_alerte = Echeance.date_limite - Echeance.rappel
    match gravite:
        case Gravite.FAITE:
            return Echeance.faite_le.is_not(None)
        case Gravite.DEPASSEE:
            return and_(ouverte, Echeance.date_limite < jour)
        case Gravite.PROCHE:
            return and_(ouverte, Echeance.date_limite >= jour, debut_alerte <= jour)
        case Gravite.A_VENIR:
            return and_(ouverte, debut_alerte > jour)


def _visibles(acteur: Acteur, agence_id: UUID | None = None) -> list[ColumnElement[bool]]:
    filtres = [
        Echeance.supprime_le.is_(None),
        Dossier.supprime_le.is_(None),
        Dossier.statut.in_(OUVERTS),
        acteur.filtre_agences(Dossier.agence_id),
    ]
    return [*filtres, Dossier.agence_id == agence_id] if agence_id else filtres


def chercher(
    acteur: Acteur,
    q: str = "",
    gravites: Sequence[Gravite] = (),
    origine: Origine | None = None,
    a_moi: bool = False,
    agence_id: UUID | None = None,
    client_id: UUID | None = None,
    du: date | None = None,
    au: date | None = None,
) -> Select[Echeance]:
    """Échéances des dossiers ouverts, les plus urgentes d'abord."""
    requete = (
        select(Echeance)
        .join(Dossier, Dossier.id == Echeance.dossier_id)
        .where(*_visibles(acteur, agence_id))
        .options(
            contains_eager(Echeance.dossier).selectinload(Dossier.client),
            selectinload(Echeance.responsable),
        )
        .order_by(Echeance.date_limite, Echeance.id)
    )
    ouvertes = [g for g in Gravite if g is not Gravite.FAITE]
    requete = requete.where(or_(*(filtre_gravite(g) for g in gravites or ouvertes)))
    if origine:
        requete = requete.where(Echeance.origine == origine)
    if a_moi:
        requete = requete.where(Echeance.responsable_id == acteur.utilisateur.id)
    if client_id:
        requete = requete.where(Dossier.client_id == client_id)
    if du:
        requete = requete.where(Echeance.date_limite >= du)
    if au:
        requete = requete.where(Echeance.date_limite <= au)
    if q.strip():
        clients = select(Tiers.id).where(contient(Tiers.recherche, q))
        requete = requete.where(
            or_(
                contient(Dossier.recherche, q),
                Dossier.client_id.in_(clients),
                Echeance.libelle.icontains(q.strip(), autoescape=True),
            )
        )
    return requete


def compter(session: Session, acteur: Acteur, agence_id: UUID | None = None) -> CompteAlertes:
    depassee, proche = filtre_gravite(Gravite.DEPASSEE), filtre_gravite(Gravite.PROCHE)
    ligne = session.execute(
        select(
            func.count().filter(depassee),
            func.count().filter(proche),
            func.count().filter(or_(depassee, proche), Echeance.responsable_id.is_(None)),
        )
        .select_from(Echeance)
        .join(Dossier, Dossier.id == Echeance.dossier_id)
        .where(*_visibles(acteur, agence_id))
    ).one()
    return CompteAlertes(depassees=ligne[0], proches=ligne[1], sans_responsable=ligne[2])


def periodes_des_dossiers(
    session: Session, dossiers: Sequence[Dossier]
) -> dict[tuple[str, str], Periode]:
    """Périodes facturables par conteneur et par nature."""
    transporteurs = {
        e.transporteur_id for d in dossiers for e in d.expeditions if e.transporteur_id
    }
    tarifs = charger_tarifs(session, transporteurs)
    return {
        (str(c.id), p.nature.value.upper()): p
        for d in dossiers
        for c in d.conteneurs
        for p in periodes(c, transporteur_de(c, d.expeditions), tarifs)
    }


def lectures(session: Session, echeances: Sequence[Echeance]) -> list[EcheanceLecture]:
    dossiers = {e.dossier_id: e.dossier for e in echeances if e.origine is Origine.CONTENEUR}
    if dossiers:
        # Charge en deux requêtes les expéditions et les conteneurs de toute la page.
        session.scalars(
            select(Dossier)
            .where(Dossier.id.in_(dossiers))
            .options(selectinload(Dossier.expeditions), selectinload(Dossier.conteneurs))
        ).all()
    frais = periodes_des_dossiers(session, list(dossiers.values()))
    resultat = []
    for e in echeances:
        periode = frais.get((e.cle, e.code or ""))
        montant = periode.montant() if periode else None
        directes = {
            champ: getattr(e, champ)
            for champ in EcheanceLecture.model_fields
            if champ not in ("dossier_numero", "client", "responsable", "montant", "devise")
        }
        resultat.append(
            EcheanceLecture(
                **directes,
                dossier_numero=e.dossier.numero,
                client=e.dossier.client.raison_sociale,
                responsable=Personne.model_validate(e.responsable) if e.responsable else None,
                montant=montant or None,
                devise=periode.tarif.devise if periode and periode.tarif and montant else None,
            )
        )
    return resultat


def du_dossier(session: Session, dossier: Dossier) -> list[EcheanceLecture]:
    requete = (
        select(Echeance)
        .where(Echeance.dossier_id == dossier.id, Echeance.supprime_le.is_(None))
        .order_by(Echeance.faite_le.is_not(None), Echeance.date_limite, Echeance.id)
        .execution_options(populate_existing=True)
    )
    return lectures(session, session.scalars(requete).all())


def equipe(session: Session, dossier: Dossier) -> list[Utilisateur]:
    """Personnes qui peuvent suivre une échéance de ce dossier."""
    return list(
        session.scalars(
            select(Utilisateur)
            .where(
                Utilisateur.actif,
                Utilisateur.supprime_le.is_(None),
                or_(
                    Utilisateur.role == Role.ADMINISTRATEUR,
                    Utilisateur.liste_agences.any(Agence.id == dossier.agence_id),
                ),
            )
            .order_by(Utilisateur.nom)
        )
    )


def _verifier_responsable(session: Session, dossier: Dossier, id_: UUID | None) -> None:
    if id_ and id_ not in {p.id for p in equipe(session, dossier)}:
        raise champ_refuse("responsable_id", "Choisissez une personne de l'agence.")


def ouvrir(session: Session, dossier: Dossier, id_: UUID, version: int) -> Echeance:
    echeance = charger(session, Echeance, id_)
    if echeance.dossier_id != dossier.id:
        raise introuvable()
    verifier_version(echeance, version)
    return echeance


def exiger_saisie(echeance: Echeance) -> None:
    if echeance.origine is not Origine.MANUELLE:
        raise refus("Cette échéance est calculée : elle suit les dates du dossier.")


def enregistrer(
    session: Session, dossier: Dossier, echeance: Echeance, donnees: EcheanceSaisie
) -> None:
    _verifier_responsable(session, dossier, donnees.responsable_id)
    if donnees.faite_le and donnees.faite_le > date.today():
        raise champ_refuse("faite_le", "Cette date est dans le futur.")
    appliquer(echeance, donnees)
    session.flush()


def creer(session: Session, dossier: Dossier, donnees: EcheanceSaisie) -> Echeance:
    echeance = Echeance(dossier_id=dossier.id, origine=Origine.MANUELLE)
    _verifier_responsable(session, dossier, donnees.responsable_id)
    session.add(echeance)
    with session.no_autoflush:
        enregistrer(session, dossier, echeance, donnees)
    return echeance


def suivre(session: Session, dossier: Dossier, echeance: Echeance, donnees: SuiviEcheance) -> None:
    _verifier_responsable(session, dossier, donnees.responsable_id)
    avant = {"responsable_id": echeance.responsable_id, "remarque": echeance.remarque}
    appliquer(echeance, donnees)
    if not echeance.audite and avant != donnees.model_dump():
        noter(session, "modification", "echeance", echeance.id, avant, donnees.model_dump())
    session.flush()


def effacer(echeance: Echeance, version: int) -> None:
    exiger_saisie(echeance)
    supprimer(echeance, version)
