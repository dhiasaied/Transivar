"""Tarif, conteneur en retard, échéance saisie et activité passée, tous fictifs."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session
from transivar_shared.dossiers import Incoterm, Mode, Sens, StatutDossier, TypeConteneur
from transivar_shared.echeances import EcheanceSaisie, NatureFrais

from transivar_server.modules.dossiers.modeles import Conteneur, Dossier, Expedition, Marchandise
from transivar_server.modules.dossiers.service import ajouter_evenement, numeroter
from transivar_server.modules.echeances.calcul import ajouter_mois, recalculer_perimes
from transivar_server.modules.echeances.modeles import Echeance, TarifConteneur
from transivar_server.modules.echeances.service import creer
from transivar_server.modules.tiers.modeles import Tiers

# Dossiers d'import et d'export pour chacun des mois passés, du plus récent au plus ancien.
ACTIVITE = ((5, 3), (4, 4), (6, 2), (3, 3), (4, 1))


def creer_echeances(session: Session) -> int:
    modele = session.scalar(
        select(Dossier).where(Dossier.sens == Sens.IMPORT).order_by(Dossier.cree_le).limit(1)
    )
    transporteur = session.scalar(
        select(Tiers).where(Tiers.raison_sociale == "Compagnie Maritime Démo")
    )
    if modele is None or transporteur is None or session.scalar(select(TarifConteneur.id).limit(1)):
        return 0
    jour = date.today()
    session.add(
        TarifConteneur(
            transporteur_id=transporteur.id,
            nature=NatureFrais.COMBINE,
            type_conteneur=None,
            debut=date(jour.year - 1, 1, 1),
            franchise=7,
            premier_jour_compte=True,
            devise="USD",
            tranches=[{"jours": 5, "montant": "40"}, {"jours": None, "montant": "80"}],
        )
    )

    def dossier(sens: Sens, cree_le: datetime, statut: StatutDossier, **autres: object) -> Dossier:
        serie = f"{modele.agence.code}-{'IMP' if sens is Sens.IMPORT else 'EXP'}-{cree_le.year}"
        nouveau = Dossier(
            numero=f"{serie}-{numeroter(session, serie):05d}",
            agence_id=modele.agence_id,
            sens=sens,
            mode=Mode.MARITIME,
            client_id=modele.client_id,
            statut=statut,
            devise="USD",
            cree_le=cree_le,
            **autres,
        )
        session.add(nouveau)
        session.flush()
        ajouter_evenement(session, nouveau, "Dossier de démonstration créé")
        return nouveau

    for recul, (imports, exports) in enumerate(ACTIVITE, start=1):
        debut = ajouter_mois(jour.replace(day=1), -recul)
        for i in range(imports + exports):
            instant = datetime.combine(debut + timedelta(days=3 * i), time(9)).astimezone()
            dossier(
                Sens.IMPORT if i < imports else Sens.EXPORT,
                instant,
                StatutDossier.CLOTURE,
                modifie_le=instant + timedelta(days=12),
            )

    retard = dossier(
        Sens.IMPORT,
        datetime.now().astimezone(),
        StatutDossier.EN_COURS,
        incoterm=Incoterm.CFR,
        reference_client="CMD-DEMO-104",
    )
    voyage = Expedition(
        dossier_id=retard.id,
        mode=Mode.MARITIME,
        transporteur_id=transporteur.id,
        titre="DEMOBL0002",
        lieu_depart="Izmir",
        lieu_arrivee="Radès",
        depart_reel=jour - timedelta(days=24),
        arrivee_reelle=jour - timedelta(days=16),
    )
    session.add(voyage)
    session.flush()
    session.add_all(
        [
            Conteneur(
                dossier_id=retard.id,
                numero="MSCU6639870",
                type=TypeConteneur.HC40,
                expedition_id=voyage.id,
                dechargement=jour - timedelta(days=15),
            ),
            Marchandise(
                dossier_id=retard.id,
                designation="Fil de coton",
                code_ngp="52081100",
                origine="TR",
                quantite=Decimal(5000),
                unite="KG",
                valeur=Decimal(14500),
                controle_technique=False,
                autorisation_importation=False,
                dangereuse=False,
            ),
        ]
    )
    session.flush()
    creer(
        session,
        retard,
        EcheanceSaisie(libelle="Rappeler le client pour le paiement", date_limite=jour),
    )
    while recalculer_perimes(session):
        session.flush()
        session.expire_all()
    return len(session.scalars(select(Echeance.id)).all())
