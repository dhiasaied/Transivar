"""Un import et un export fictifs."""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session
from transivar_shared.dossiers import Incoterm, Mode, Sens, StatutDossier, TypeConteneur

from transivar_server.modules.agences.modeles import Agence
from transivar_server.modules.dossiers.modeles import Conteneur, Dossier, Expedition, Marchandise
from transivar_server.modules.dossiers.service import ajouter_evenement, numeroter
from transivar_server.modules.tiers.modeles import Tiers


def _marchandise(dossier: Dossier, **valeurs: object) -> Marchandise:
    base = {"controle_technique": False, "autorisation_importation": False, "dangereuse": False}
    return Marchandise(**{**base, "dossier_id": dossier.id, "unite": "KG", **valeurs})


def creer_dossiers(session: Session) -> int:
    if session.scalar(select(Dossier.id).limit(1)):
        return 0
    tiers = {t.raison_sociale: t.id for t in session.scalars(select(Tiers))}
    agence = session.scalars(select(Agence).order_by(Agence.code.desc()).limit(1)).one()
    jour = date.today()

    def dossier(
        sens: Sens, mode: Mode, client: str, correspondant: str, **autres: object
    ) -> Dossier:
        serie = f"{agence.code}-{'IMP' if sens is Sens.IMPORT else 'EXP'}-{jour.year}"
        nouveau = Dossier(
            numero=f"{serie}-{numeroter(session, serie):05d}",
            agence_id=agence.id,
            sens=sens,
            mode=mode,
            client_id=tiers[client],
            correspondant_id=tiers[correspondant],
            statut=StatutDossier.OUVERT,
            **autres,
        )
        session.add(nouveau)
        session.flush()
        ajouter_evenement(session, nouveau, "Dossier de démonstration créé")
        return nouveau

    achat = dossier(
        Sens.IMPORT,
        Mode.MARITIME,
        "Textiles du Golfe (démo)",
        "Ningbo Textile Demo Co.",
        incoterm=Incoterm.FOB,
        devise="USD",
        reference_client="CMD-DEMO-118",
    )
    traversee = Expedition(
        dossier_id=achat.id,
        mode=Mode.MARITIME,
        transporteur_id=tiers["Compagnie Maritime Démo"],
        titre="DEMOBL0001",
        moyen="Navire Démo",
        voyage="014W",
        lieu_depart="Ningbo",
        lieu_arrivee="Radès",
        depart_reel=jour - timedelta(days=32),
        arrivee_prevue=jour + timedelta(days=3),
    )
    session.add(traversee)
    session.flush()
    conteneur = Conteneur(
        dossier_id=achat.id,
        numero="CSQU3054383",
        type=TypeConteneur.HC40,
        expedition_id=traversee.id,
        plomb="DEMO-7781",
        franchise_jours=7,
    )
    tissu = _marchandise(
        achat,
        designation="Tissu de coton, écru",
        code_ngp="52081100",
        origine="CN",
        quantite=Decimal(8200),
        colis=410,
        poids_brut=Decimal(8600),
        poids_net=Decimal(8200),
        valeur=Decimal(31160),
        controle_technique=True,
    )
    tissu.liste_conteneurs = [conteneur]
    session.add_all([conteneur, tissu])

    vente = dossier(
        Sens.EXPORT,
        Mode.ROUTIER,
        "Oliveraies Zitouna (démo)",
        "Épicerie Rhône (démo)",
        incoterm=Incoterm.DAP,
        devise="EUR",
        reference_client="EXP-DEMO-042",
    )
    session.add(
        _marchandise(
            vente,
            designation="Huile d'olive vierge extra, bouteilles",
            code_ngp="15092000",
            origine="TN",
            quantite=Decimal(3600),
            colis=600,
            poids_brut=Decimal(5100),
            poids_net=Decimal(3300),
            valeur=Decimal(27900),
        )
    )
    session.add(
        Expedition(
            dossier_id=vente.id,
            mode=Mode.ROUTIER,
            transporteur_id=tiers["Transports Routiers Démo"],
            lieu_depart="Sousse",
            lieu_arrivee="Lyon",
            depart_prevu=jour + timedelta(days=6),
            arrivee_prevue=jour + timedelta(days=11),
        )
    )
    return 2
