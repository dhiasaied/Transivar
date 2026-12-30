"""Société, frais, factures, avoir et paiements fictifs."""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session
from transivar_shared.dossiers import Mode, Sens, StatutDossier
from transivar_shared.facturation import (
    AvoirSaisie,
    Categorie,
    FactureSaisie,
    FraisSaisie,
    LigneAvoir,
    ModePaiement,
    PaiementSaisie,
    ReglageFacturationSaisie,
)

from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.dossiers.service import ajouter_evenement, numeroter
from transivar_server.modules.facturation import service
from transivar_server.modules.facturation.modeles import Facture, Frais
from transivar_server.modules.tiers.demo import TIERS
from transivar_server.modules.tiers.modeles import Tiers

REGLAGE = ReglageFacturationSaisie(
    raison_sociale="Transit Exemple (démo)",
    matricule_fiscal="1000009Z/A/M/000",
    adresse="1 rue du Port",
    code_postal="2040",
    ville="Radès",
    telephone="71 000 000",
    email="facturation@demo.tn",
    pied="Société fictive : document de démonstration sans valeur.",
)
D, H = Categorie.DEBOURS, Categorie.HONORAIRES
# Catégorie, libellé, quantité, prix, taux, justificatif.
MODELES = (
    (D, "Droits et taxes à l'importation", 1, "2450.000", 0, "Q-DEMO-01"),
    (D, "Magasinage au port", 1, "180.500", 0, "M-DEMO-01"),
    (H, "Honoraires de dédouanement", 1, "350.000", 19, None),
    (H, "Suivi de la visite douanière", 2, "60.000", 19, None),
)


def _ajouter_frais(session: Session, dossier: Dossier, jour: date, nombre: int) -> list[Frais]:
    return [
        service.enregistrer_frais(
            session,
            dossier,
            Frais(),
            FraisSaisie(
                categorie=categorie,
                libelle=libelle,
                date_frais=jour,
                quantite=Decimal(quantite),
                prix_unitaire=Decimal(prix),
                taux_tva=Decimal(taux),
                reference=reference,
            ),
        )
        for categorie, libelle, quantite, prix, taux, reference in MODELES[-nombre:]
    ]


def _completer_adresses(session: Session) -> dict[str, Tiers]:
    """Les clients fictifs créés avant la facturation n'avaient pas d'adresse."""
    adresses = {str(t["raison_sociale"]): t["adresse"] for t in TIERS if "adresse" in t}
    clients = {}
    for client in session.scalars(select(Tiers).where(Tiers.raison_sociale.in_(adresses))):
        if not client.adresse:
            client.adresse = str(adresses[client.raison_sociale])
        clients[client.raison_sociale] = client
    session.flush()
    return clients


def _dossier_cloture(session: Session, modele: Dossier, client: Tiers, rang: int) -> Dossier:
    serie = f"{modele.agence.code}-IMP-{date.today().year}"
    dossier = Dossier(
        numero=f"{serie}-{numeroter(session, serie):05d}",
        agence_id=modele.agence_id,
        sens=Sens.IMPORT,
        mode=Mode.MARITIME,
        client_id=client.id,
        statut=StatutDossier.CLOTURE,
        devise="EUR",
        reference_client=f"FACT-DEMO-{rang}",
    )
    session.add(dossier)
    session.flush()
    ajouter_evenement(session, dossier, "Dossier de démonstration créé")
    return dossier


def creer_factures(session: Session) -> int:
    ouverts = (StatutDossier.OUVERT, StatutDossier.EN_COURS)
    en_cours = list(
        session.scalars(
            select(Dossier).where(Dossier.statut.in_(ouverts)).order_by(Dossier.numero).limit(2)
        )
    )
    clients = _completer_adresses(session)
    if session.scalar(select(Facture.id).limit(1)) or not en_cours or len(clients) < 4:
        return 0
    if service.lire_reglage(session) is None:
        service.regler(session, 0, REGLAGE)

    # Même année pour tous : chaque série commence au 1 et suit l'ordre des dates.
    aujourdhui = date.today()
    premier = date(aujourdhui.year, 1, 1)
    factures = []
    reculs = zip(clients.values(), (70, 45, 12, 5), strict=False)
    for rang, (client, recul) in enumerate(reculs, start=1):
        dossier = _dossier_cloture(session, en_cours[0], client, rang)
        jour = max(premier, aujourdhui - timedelta(days=recul))
        frais = _ajouter_frais(session, dossier, jour, 4)
        demande = FactureSaisie(frais=[f.id for f in frais])
        factures.append(service.facturer(session, dossier, demande, jour))
    soldee, retard, partielle, corrigee = factures

    def payer(facture: Facture, montant: Decimal, mode: ModePaiement, reference: str) -> None:
        service.payer(
            session,
            facture,
            PaiementSaisie(
                montant=montant, date_paiement=aujourdhui, mode=mode, reference=reference
            ),
        )

    payer(soldee, soldee.total, ModePaiement.VIREMENT, "VIR-DEMO-01")
    payer(retard, Decimal(1000), ModePaiement.CHEQUE, "CHQ-DEMO-07")
    payer(partielle, Decimal(1500), ModePaiement.VIREMENT, "VIR-DEMO-02")
    visite = corrigee.lignes[-1]
    service.crediter(
        session,
        corrigee,
        AvoirSaisie(
            motif="Une seule visite a eu lieu.",
            lignes=[LigneAvoir(ligne_id=visite.id, montant_ht=Decimal(60))],
        ),
    )
    # Frais encore à facturer.
    for dossier in en_cours:
        _ajouter_frais(session, dossier, aujourdhui, 3)
    session.flush()
    return len(factures) + 1
