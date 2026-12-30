"""Règles de facturation.

Chaque écriture verrouille le dossier : un frais ne peut pas être facturé deux fois,
et un paiement ou un avoir ne peut pas dépasser ce qui reste.
"""

import json
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, case, func, or_, select
from sqlalchemy.orm import Session, aliased, selectinload
from transivar_shared.dossiers import StatutDossier
from transivar_shared.facturation import (
    AnnulationPaiement,
    AvoirSaisie,
    CompteFactures,
    EtatFacture,
    FacturationDossier,
    FactureLecture,
    FactureResume,
    FactureSaisie,
    FraisLecture,
    FraisSaisie,
    GenrePiece,
    LigneFacture,
    PaiementLecture,
    PaiementSaisie,
    Partie,
    ReglageFacturationSaisie,
    Totaux,
    arrondir,
    calculer_totaux,
)
from transivar_shared.tiers import TiersResume

from transivar_server.modules.acces.autorisation import Acteur
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.dossiers.service import (
    CONTROLES_CLOTURE,
    ajouter_evenement,
    numeroter,
    verifier_tiers,
)
from transivar_server.modules.facturation.modeles import (
    Facture,
    Frais,
    LigneFacturee,
    Paiement,
    ReglageFacturation,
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

REGLAGE_ID = UUID("00000000-0000-0000-0000-000000000010")
ZERO = Decimal("0.000")
SERIES = {GenrePiece.FACTURE: "FAC", GenrePiece.AVOIR: "AVO"}


def _auteur(session: Session) -> str:
    auteur: Auteur = session.info.get("auteur", Auteur())
    return auteur.nom


def ouvrir_pour_facturer(session: Session, acteur: Acteur, id_: UUID) -> Dossier:
    """Verrouille le dossier. Un dossier clôturé reste facturable : des frais arrivent après."""
    dossier = session.scalar(
        select(Dossier)
        .where(Dossier.id == id_, Dossier.supprime_le.is_(None))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if dossier is None:
        raise introuvable()
    acteur.exiger_agence(dossier.agence_id)
    return dossier


# Réglages


def lire_reglage(session: Session) -> ReglageFacturation | None:
    return session.get(ReglageFacturation, REGLAGE_ID)


def regler(session: Session, version: int, donnees: ReglageFacturationSaisie) -> ReglageFacturation:
    reglage = lire_reglage(session)
    if reglage is None:
        reglage = ReglageFacturation(id=REGLAGE_ID, version=0)
        verifier_version(reglage, version)
        reglage = ReglageFacturation(id=REGLAGE_ID)
    else:
        verifier_version(reglage, version)
    appliquer(reglage, donnees)
    session.add(reglage)
    session.flush()
    return reglage


def _obstacles(reglage: ReglageFacturation | None, client: Tiers) -> list[str]:
    """Mentions obligatoires qui manquent encore."""
    manques = []
    if reglage is None:
        manques.append("Un administrateur doit remplir l'écran « Réglages de facturation ».")
    if not client.adresse or not client.ville:
        manques.append(f"L'adresse et la ville de {client.raison_sociale} manquent dans sa fiche.")
    if client.pays == "TN" and client.assujetti_tva and not client.matricule_fiscal:
        manques.append(f"Le matricule fiscal de {client.raison_sociale} manque dans sa fiche.")
    return manques


# Frais


def _reprises(session: Session, lignes: Iterable[UUID]) -> dict[UUID, Decimal]:
    """Montant déjà repris par des avoirs, pour chaque ligne de facture."""
    requete = (
        select(LigneFacturee.origine_id, func.sum(LigneFacturee.montant_ht))
        .where(LigneFacturee.origine_id.in_(list(lignes)))
        .group_by(LigneFacturee.origine_id)
    )
    return {id_: montant for id_, montant in session.execute(requete) if id_}


def _factures_des_frais(session: Session, dossier: Dossier) -> dict[UUID, str]:
    """Frais facturés. Un frais entièrement repris par des avoirs peut être facturé de nouveau."""
    lignes = session.execute(
        select(LigneFacturee.id, LigneFacturee.frais_id, LigneFacturee.montant_ht, Facture.numero)
        .join(Facture, Facture.id == LigneFacturee.facture_id)
        .where(Facture.dossier_id == dossier.id, Facture.genre == GenrePiece.FACTURE)
    ).all()
    repris = _reprises(session, [ligne.id for ligne in lignes])
    return {
        ligne.frais_id: ligne.numero
        for ligne in lignes
        if repris.get(ligne.id, ZERO) < ligne.montant_ht
    }


def _frais(session: Session, dossier: Dossier) -> list[Frais]:
    requete = (
        select(Frais)
        .where(Frais.dossier_id == dossier.id, Frais.supprime_le.is_(None))
        .order_by(Frais.categorie, Frais.date_frais, Frais.cree_le)
    )
    return list(session.scalars(requete))


def ouvrir_frais(session: Session, dossier: Dossier, id_: UUID, version: int) -> Frais:
    frais = charger(session, Frais, id_)
    if frais.dossier_id != dossier.id:
        raise introuvable()
    verifier_version(frais, version)
    if numero := _factures_des_frais(session, dossier).get(frais.id):
        raise refus(f"Ce frais figure sur la facture {numero} : corrigez-la par un avoir.")
    return frais


def enregistrer_frais(
    session: Session, dossier: Dossier, frais: Frais, donnees: FraisSaisie
) -> Frais:
    if dossier.statut is StatutDossier.ANNULE:
        raise refus("Ce dossier est annulé : rouvrez-le d'abord.")
    verifier_tiers(session, "fournisseur_id", donnees.fournisseur_id, None)
    appliquer(frais, donnees)
    montant = arrondir(donnees.quantite * donnees.prix_unitaire)
    if frais.montant_ht != montant:
        frais.montant_ht = montant
    frais.dossier_id = dossier.id
    session.add(frais)
    session.flush()
    return frais


def effacer_frais(frais: Frais, version: int) -> None:
    supprimer(frais, version)


# Soldes


def _solde() -> ColumnElement[Decimal]:
    """Reste dû : total, moins les avoirs, moins les paiements valables."""
    avoir = aliased(Facture)
    avoirs = (
        select(func.coalesce(func.sum(avoir.total), 0))
        .where(avoir.origine_id == Facture.id)
        .correlate(Facture)
        .scalar_subquery()
    )
    signe = case((Paiement.remboursement, -Paiement.montant), else_=Paiement.montant)
    paiements = (
        select(func.coalesce(func.sum(signe), 0))
        .where(Paiement.facture_id == Facture.id, Paiement.annule_le.is_(None))
        .correlate(Facture)
        .scalar_subquery()
    )
    return case((Facture.genre == GenrePiece.AVOIR, 0), else_=Facture.total - avoirs - paiements)


SOLDE = _solde().label("solde")


def _resume(facture: Facture, solde: Decimal) -> FactureResume:
    return FactureResume(
        id=facture.id,
        numero=facture.numero,
        genre=facture.genre,
        dossier_id=facture.dossier_id,
        dossier_numero=facture.dossier.numero,
        client=facture.client_nom,
        date_emission=facture.date_emission,
        echeance=facture.echeance,
        total=facture.total,
        solde=solde,
        origine_numero=facture.origine.numero if facture.origine else None,
    )


def resumes(session: Session, requete: Select[Facture, Decimal]) -> list[FactureResume]:
    charge = requete.options(selectinload(Facture.dossier), selectinload(Facture.origine))
    return [_resume(facture, solde) for facture, solde in session.execute(charge)]


def chercher(
    acteur: Acteur,
    q: str = "",
    etat: EtatFacture | None = None,
    agence_id: UUID | None = None,
    client_id: UUID | None = None,
) -> Select[Facture, Decimal]:
    requete = (
        select(Facture, SOLDE)
        .join(Dossier, Dossier.id == Facture.dossier_id)
        .where(acteur.filtre_agences(Facture.agence_id))
    )
    if q.strip():
        requete = requete.where(or_(contient(Facture.recherche, q), contient(Dossier.recherche, q)))
    if agence_id:
        requete = requete.where(Facture.agence_id == agence_id)
    if client_id:
        requete = requete.where(Facture.client_id == client_id)
    if etat is not None:
        genre = GenrePiece.AVOIR if etat is EtatFacture.AVOIR else GenrePiece.FACTURE
        requete = requete.where(Facture.genre == genre)
    aujourdhui = date.today()
    match etat:
        case EtatFacture.EN_RETARD:
            requete = requete.where(SOLDE > 0, Facture.echeance < aujourdhui)
        case EtatFacture.A_ENCAISSER:
            requete = requete.where(SOLDE > 0, Facture.echeance >= aujourdhui)
        case EtatFacture.A_REMBOURSER:
            requete = requete.where(SOLDE < 0)
        case EtatFacture.SOLDEE:
            requete = requete.where(SOLDE == 0)
    return requete.order_by(Facture.date_emission.desc(), Facture.cree_le.desc(), Facture.id)


def compter(session: Session, acteur: Acteur) -> CompteFactures:
    soldes = (
        select(Facture.echeance, SOLDE)
        .where(Facture.genre == GenrePiece.FACTURE, acteur.filtre_agences(Facture.agence_id))
        .subquery()
    )
    retard = (soldes.c.solde > 0) & (soldes.c.echeance < date.today())
    nombre, en_retard, du, rendu = session.execute(
        select(
            func.count().filter(retard),
            func.coalesce(func.sum(soldes.c.solde).filter(retard), ZERO),
            func.coalesce(func.sum(soldes.c.solde).filter(soldes.c.solde > 0), ZERO),
            func.coalesce(-func.sum(soldes.c.solde).filter(soldes.c.solde < 0), ZERO),
        )
    ).one()
    return CompteFactures(
        en_retard=nombre, montant_en_retard=en_retard, a_encaisser=du, a_rembourser=rendu
    )


# Lecture


def du_dossier(session: Session, dossier: Dossier) -> FacturationDossier:
    reglage = lire_reglage(session)
    numeros = _factures_des_frais(session, dossier)
    requete = (
        select(Facture, SOLDE)
        .where(Facture.dossier_id == dossier.id)
        .order_by(Facture.date_emission, Facture.cree_le)
    )
    frais = []
    for ligne in _frais(session, dossier):
        lecture = FraisLecture.model_validate(ligne)
        lecture.fournisseur = (
            TiersResume.model_validate(ligne.fournisseur) if ligne.fournisseur else None
        )
        lecture.facture_numero = numeros.get(ligne.id)
        frais.append(lecture)
    return FacturationDossier(
        frais=frais,
        factures=resumes(session, requete),
        timbre=reglage.timbre if reglage else ZERO,
        taux_defaut=reglage.taux_defaut if reglage else Decimal(19),
        delai_paiement=reglage.delai_paiement if reglage else 30,
        obstacles=_obstacles(reglage, dossier.client),
    )


def trouver(session: Session, acteur: Acteur, id_: UUID) -> Facture:
    facture = charger(session, Facture, id_)
    acteur.exiger_agence(facture.agence_id)
    return facture


def ouvrir(session: Session, acteur: Acteur, id_: UUID) -> Facture:
    """Facture à payer ou à corriger ; verrouille son dossier."""
    facture = trouver(session, acteur, id_)
    ouvrir_pour_facturer(session, acteur, facture.dossier_id)
    if facture.genre is GenrePiece.AVOIR:
        raise refus("Cette opération porte sur une facture, pas sur un avoir.")
    return facture


def solde(session: Session, facture: Facture) -> Decimal:
    valeur = session.scalar(select(SOLDE).select_from(Facture).where(Facture.id == facture.id))
    assert valeur is not None  # noqa: S101
    return valeur


def _avoirs(session: Session, facture: Facture) -> list[Facture]:
    requete = select(Facture).where(Facture.origine_id == facture.id).order_by(Facture.rang)
    return list(session.scalars(requete))


def lire(session: Session, facture: Facture) -> FactureLecture:
    session.flush()
    avoirs = _avoirs(session, facture)
    repris = _reprises(session, [ligne.id for ligne in facture.lignes])
    avoir = facture.genre is GenrePiece.AVOIR
    paiements = session.scalars(
        select(Paiement)
        .where(Paiement.facture_id == facture.id)
        .order_by(Paiement.date_paiement, Paiement.cree_le)
    )
    parties = json.loads(facture.parties)
    return FactureLecture(
        **_resume(facture, solde(session, facture)).model_dump(),
        emetteur=Partie.model_validate(parties["emetteur"]),
        destinataire=Partie.model_validate(parties["client"]),
        totaux=Totaux(
            debours=facture.debours,
            honoraires=facture.honoraires,
            taxes=facture.taxes,
            tva=facture.tva,
            timbre=facture.timbre,
            total=facture.total,
        ),
        lignes=[
            LigneFacture(
                id=ligne.id,
                categorie=ligne.categorie,
                libelle=ligne.libelle,
                reference=ligne.reference,
                quantite=ligne.quantite,
                prix_unitaire=ligne.prix_unitaire,
                taux_tva=ligne.taux_tva,
                montant_ht=ligne.montant_ht,
                reste_ht=ZERO if avoir else ligne.montant_ht - repris.get(ligne.id, ZERO),
            )
            for ligne in facture.lignes
        ],
        paiements=[PaiementLecture.model_validate(p) for p in paiements],
        avoirs=[_resume(a, ZERO) for a in avoirs],
        timbre_repris=any(a.timbre for a in avoirs),
        mention=facture.mention,
        motif=facture.motif,
        auteur=facture.auteur,
    )


def pied(facture: Facture) -> str | None:
    """Texte de bas de page en vigueur le jour de l'émission."""
    texte: str | None = json.loads(facture.parties)["emetteur"].get("pied")
    return texte


# Émission


def _emettre(
    session: Session,
    dossier: Dossier,
    genre: GenrePiece,
    jour: date | None,
    totaux: Totaux,
    lignes: Sequence[LigneFacturee],
    parties: str,
    client: tuple[UUID, str],
    **valeurs: Any,
) -> Facture:
    annee = (jour or date.today()).year
    serie = f"{dossier.agence.code}-{SERIES[genre]}-{annee}"
    # Le compteur reste verrouillé jusqu'à la validation : le numéro suivant attend,
    # et un échec rend le numéro. Aucun trou n'est possible.
    rang = numeroter(session, serie)
    # Lue après l'attente : l'ordre des numéros suit toujours celui des dates.
    emission = jour or date.today()
    if emission.year != annee:
        raise refus("L'année vient de changer : recommencez l'opération.")
    if delai := valeurs.pop("delai", None):
        valeurs["echeance"] = emission + timedelta(days=delai)
    elif genre is GenrePiece.FACTURE and valeurs.get("echeance") is None:
        valeurs["echeance"] = emission
    facture = Facture(
        numero=f"{serie}-{rang:05d}",
        serie=serie,
        rang=rang,
        genre=genre,
        agence_id=dossier.agence_id,
        dossier_id=dossier.id,
        client_id=client[0],
        client_nom=client[1],
        date_emission=emission,
        debours=totaux.debours,
        honoraires=totaux.honoraires,
        tva=totaux.tva,
        timbre=totaux.timbre,
        total=totaux.total,
        taxes=[t.model_dump(mode="json") for t in totaux.taxes],
        parties=parties,
        auteur=_auteur(session),
        lignes=list(lignes),
        **valeurs,
    )
    session.add(facture)
    session.flush()
    return facture


def _deja_emise(session: Session, dossier: Dossier, id_: UUID, genre: GenrePiece) -> Facture | None:
    """Même demande reçue deux fois, par exemple après une coupure : rien de plus à émettre."""
    existante = session.get(Facture, id_)
    if existante and (existante.dossier_id, existante.genre) != (dossier.id, genre):
        raise refus("Cet identifiant est déjà utilisé.")
    return existante


def _figer(reglage: ReglageFacturation, client: Tiers) -> str:
    champs = [c for c in Partie.model_fields if c not in ("banque", "rib")]
    return json.dumps(
        {
            "emetteur": {c: getattr(reglage, c) for c in Partie.model_fields}
            | {"pied": reglage.pied},
            "client": {c: getattr(client, c) for c in champs},
        },
        ensure_ascii=False,
    )


def facturer(
    session: Session, dossier: Dossier, donnees: FactureSaisie, jour: date | None = None
) -> Facture:
    """``jour`` sert seulement aux données de démonstration."""
    if existante := _deja_emise(session, dossier, donnees.id, GenrePiece.FACTURE):
        return existante
    if donnees.echeance and donnees.echeance < (jour or date.today()):
        raise champ_refuse("echeance", "L'échéance précède la date de la facture.")
    reglage, client = lire_reglage(session), dossier.client
    if obstacles := _obstacles(reglage, client):
        raise refus("La facture ne peut pas être émise.", obstacles)
    assert reglage is not None  # noqa: S101
    connus = {f.id: f for f in _frais(session, dossier)}
    demandes = set(donnees.frais)
    if not demandes <= connus.keys():
        raise champ_refuse("frais", "Un frais a été supprimé : actualisez le dossier.")
    deja = _factures_des_frais(session, dossier)
    if pris := [f"{connus[i].libelle} : {deja[i]}" for i in demandes if i in deja]:
        raise refus("Des frais sont déjà facturés.", sorted(pris))
    # Débours d'abord, dans l'ordre affiché au dossier.
    choisis = [f for f in connus.values() if f.id in demandes]
    totaux = calculer_totaux(
        [(f.categorie, f.taux_tva, f.montant_ht) for f in choisis], reglage.timbre
    )
    lignes = [
        LigneFacturee(
            rang=rang,
            frais_id=f.id,
            **{
                c: getattr(f, c)
                for c in (
                    "categorie",
                    "libelle",
                    "reference",
                    "quantite",
                    "prix_unitaire",
                    "taux_tva",
                    "montant_ht",
                )
            },
        )
        for rang, f in enumerate(choisis, start=1)
    ]
    facture = _emettre(
        session,
        dossier,
        GenrePiece.FACTURE,
        jour,
        totaux,
        lignes,
        _figer(reglage, client),
        (client.id, client.raison_sociale),
        id=donnees.id,
        echeance=donnees.echeance,
        delai=None if donnees.echeance else reglage.delai_paiement,
        mention=donnees.mention,
    )
    ajouter_evenement(session, dossier, f"Facture {facture.numero} émise")
    return facture


def crediter(
    session: Session, facture: Facture, donnees: AvoirSaisie, jour: date | None = None
) -> Facture:
    """Corrige une facture. L'avoir reprend tout ou partie de ses lignes."""
    dossier = facture.dossier
    if existante := _deja_emise(session, dossier, donnees.id, GenrePiece.AVOIR):
        return existante
    origines = {ligne.id: ligne for ligne in facture.lignes}
    repris = _reprises(session, origines)
    lignes, montants, deja = [], [], []
    for rang, demande in enumerate(donnees.lignes, start=1):
        origine = origines.get(demande.ligne_id)
        if origine is None:
            raise champ_refuse("lignes", "Cette ligne n'appartient pas à la facture.")
        reste = origine.montant_ht - repris.get(origine.id, ZERO)
        if demande.montant_ht > reste:
            raise refus(f"« {origine.libelle} » : il reste {reste} dinars à reprendre au plus.")
        lignes.append(
            LigneFacturee(
                rang=rang,
                frais_id=origine.frais_id,
                origine_id=origine.id,
                categorie=origine.categorie,
                libelle=origine.libelle,
                reference=origine.reference,
                quantite=Decimal(1),
                prix_unitaire=demande.montant_ht,
                taux_tva=origine.taux_tva,
                montant_ht=demande.montant_ht,
            )
        )
        montants.append((origine.categorie, origine.taux_tva, demande.montant_ht))
    for id_, montant in repris.items():
        deja.append((origines[id_].categorie, origines[id_].taux_tva, montant))
    if donnees.timbre and any(a.timbre for a in _avoirs(session, facture)):
        raise refus("Le droit de timbre de cette facture est déjà repris.")
    if donnees.timbre and not facture.timbre:
        raise refus("Cette facture ne porte pas de droit de timbre.")
    totaux = calculer_totaux(montants, facture.timbre if donnees.timbre else ZERO, deja)
    avoir = _emettre(
        session,
        dossier,
        GenrePiece.AVOIR,
        jour,
        totaux,
        lignes,
        facture.parties,
        (facture.client_id, facture.client_nom),
        id=donnees.id,
        origine_id=facture.id,
        motif=donnees.motif,
    )
    ajouter_evenement(
        session, dossier, f"Avoir {avoir.numero} émis sur la facture {facture.numero}"
    )
    return avoir


# Paiements


def payer(session: Session, facture: Facture, donnees: PaiementSaisie) -> None:
    if existant := session.get(Paiement, donnees.id):
        if existant.facture_id != facture.id:
            raise refus("Cet identifiant est déjà utilisé.")
        return
    if donnees.date_paiement < facture.date_emission:
        # Un acompte reçu avant la facture se saisit à la date de celle-ci.
        raise champ_refuse("date_paiement", "Le paiement précède la date de la facture.")
    reste = solde(session, facture)
    maximum = -reste if donnees.remboursement else reste
    if maximum <= 0:
        raise refus(
            "Il n'y a rien à rembourser."
            if donnees.remboursement
            else "Cette facture est déjà soldée."
        )
    if donnees.montant > maximum:
        raise champ_refuse("montant", f"Le montant dépasse ce qui reste : {maximum} dinars.")
    session.add(Paiement(facture_id=facture.id, auteur=_auteur(session), **donnees.model_dump()))
    session.flush()


def annuler_paiement(
    session: Session, facture: Facture, id_: UUID, version: int, donnees: AnnulationPaiement
) -> None:
    paiement = charger(session, Paiement, id_)
    if paiement.facture_id != facture.id:
        raise introuvable()
    verifier_version(paiement, version)
    if paiement.annule_le:
        raise refus("Ce paiement est déjà annulé.")
    paiement.annule_le = maintenant()
    paiement.annule_par = _auteur(session)
    paiement.motif_annulation = donnees.motif
    session.flush()


# Clôture du dossier


def _controler_cloture(session: Session, dossier: Dossier) -> list[str]:
    factures = _factures_des_frais(session, dossier)
    restants = sum(f.id not in factures for f in _frais(session, dossier))
    return [f"Frais à facturer : {restants}."] if restants else []


CONTROLES_CLOTURE.append(_controler_cloture)


def par_taux(factures: Iterable[Facture]) -> dict[str, Decimal]:
    """TVA de plusieurs pièces, un avoir venant en déduction."""
    sommes: dict[str, Decimal] = defaultdict(Decimal)
    for facture in factures:
        signe = -1 if facture.genre is GenrePiece.AVOIR else 1
        for taxe in facture.taxes:
            sommes[taxe["taux"]] += signe * Decimal(taxe["montant"])
    return dict(sorted(sommes.items(), key=lambda t: -Decimal(t[0])))
