"""Dossiers passés et dossiers à risque, tous fictifs, pour montrer chaque facteur."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session
from transivar_shared.declarations import Couloir, StatutDeclaration, TypeDeclaration
from transivar_shared.dossiers import Incoterm, Mode, Sens, StatutDossier

from transivar_server.modules.declarations.modeles import Declaration, Historique
from transivar_server.modules.dossiers.modeles import Dossier, Expedition, Marchandise
from transivar_server.modules.dossiers.service import ajouter_evenement, numeroter
from transivar_server.noyau.modeles import maintenant

REFERENCES = ("CMD-DEMO-201", "CMD-DEMO-202", "CMD-DEMO-203")
AUTEUR = "Démonstration"
S = StatutDeclaration
# Jours écoulés depuis le dépôt à chaque changement d'état d'un dossier ordinaire.
PARCOURS = ((S.DEPOSEE, 0), (S.CONTROLE, 1), (S.LIQUIDEE, 3), (S.PAYEE, 5), (S.BAE, 6))


def _declarer(
    session: Session,
    dossier: Dossier,
    numero: str,
    couloir: Couloir,
    etats: list[tuple[StatutDeclaration, date]],
) -> None:
    declaration = Declaration(
        dossier_id=dossier.id,
        type=TypeDeclaration.DDM,
        regime="CONSOMMATION",
        bureau="Radès Port",
        numero=numero,
        couloir=couloir,
        statut=etats[-1][0],
        date_reference=etats[0][1],
        taux_change=Decimal("3.1"),
        fret=Decimal(0),
        assurance=Decimal(0),
        autres_frais=Decimal(0),
    )
    session.add(declaration)
    session.flush()
    for rang, (statut, jour) in enumerate(etats):
        session.add(
            Historique(
                declaration_id=declaration.id,
                statut=statut,
                date_effet=jour,
                auteur=AUTEUR,
                enregistre_le=datetime.combine(jour, time(9, rang)).astimezone(),
            )
        )


def creer_risques(session: Session) -> int:
    modele = session.scalar(
        select(Dossier).where(Dossier.sens == Sens.IMPORT).order_by(Dossier.cree_le.desc()).limit(1)
    )
    deja = select(Dossier.id).where(Dossier.reference_client.in_(REFERENCES)).limit(1)
    if modele is None or session.scalar(deja):
        return 0
    jour = date.today()

    passes = session.scalars(
        select(Dossier)
        .where(
            Dossier.sens == Sens.IMPORT,
            Dossier.statut == StatutDossier.CLOTURE,
            Dossier.id.not_in(select(Declaration.dossier_id)),
        )
        .order_by(Dossier.cree_le.desc())
        .limit(8)
    ).all()
    for i, passe in enumerate(passes, start=1):
        depot = passe.cree_le.astimezone().date() + timedelta(days=3)
        etats = [(statut, depot + timedelta(days=ecart)) for statut, ecart in PARCOURS]
        _declarer(session, passe, f"D-DEMO-{i:03d}", Couloir.VERT, etats)

    def ouvrir(
        reference: str, arrivee: date, arrivee_reelle: bool, **marchandise: object
    ) -> Dossier:
        serie = f"{modele.agence.code}-IMP-{jour.year}"
        dossier = Dossier(
            numero=f"{serie}-{numeroter(session, serie):05d}",
            agence_id=modele.agence_id,
            sens=Sens.IMPORT,
            mode=Mode.MARITIME,
            client_id=modele.client_id,
            statut=StatutDossier.EN_COURS,
            devise="EUR",
            incoterm=Incoterm.FOB,
            reference_client=reference,
            cree_le=maintenant(),
        )
        session.add(dossier)
        session.flush()
        ajouter_evenement(session, dossier, "Dossier de démonstration créé")
        session.add_all(
            [
                Expedition(
                    dossier_id=dossier.id,
                    mode=Mode.MARITIME,
                    lieu_depart="Marseille",
                    lieu_arrivee="Radès",
                    arrivee_prevue=arrivee,
                    arrivee_reelle=arrivee if arrivee_reelle else None,
                ),
                Marchandise(
                    **{
                        "dossier_id": dossier.id,
                        "quantite": Decimal(200),
                        "unite": "PCE",
                        "valeur": Decimal(18000),
                        "controle_technique": False,
                        "autorisation_importation": False,
                        "dangereuse": False,
                    }
                    | marchandise
                ),
            ]
        )
        session.flush()
        return dossier

    ouvrir(
        REFERENCES[0],
        jour + timedelta(days=4),
        False,
        designation="Radiateurs électriques",
        code_ngp="85162900",
        controle_technique=True,
    )
    bloque = ouvrir(
        REFERENCES[1],
        jour - timedelta(days=12),
        True,
        designation="Pièces de pompes",
        code_ngp="84139100",
    )
    _declarer(
        session,
        bloque,
        "D-DEMO-202",
        Couloir.ROUGE,
        [(S.DEPOSEE, jour - timedelta(days=11)), (S.CONTROLE, jour - timedelta(days=9))],
    )
    ouvrir(
        REFERENCES[2],
        jour + timedelta(days=30),
        False,
        designation="Papier d'emballage",
        code_ngp="48043900",
    )
    session.flush()
    return len(REFERENCES)
