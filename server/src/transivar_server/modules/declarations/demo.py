"""Tarif fictif et déclaration calculée, à valider par l'utilisateur."""

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session
from transivar_shared.declarations import DeclarationSaisie, EtapeFaite
from transivar_shared.dossiers import Sens

from transivar_server.modules.declarations.etapes import cocher
from transivar_server.modules.declarations.modeles import Declaration, Tarif
from transivar_server.modules.declarations.service import creer, lancer_calcul
from transivar_server.modules.dossiers.modeles import Dossier

# Taux inventés pour la démonstration : ils ne viennent pas du tarif officiel.
TAUX = (
    ("52081100", "Tissu de coton (taux fictif)", "15", "19", True),
    ("84139100", "Pièces de pompes (taux fictif)", "0", "19", False),
    ("15092000", "Huile d'olive vierge extra (taux fictif)", "36", "19", False),
)


def creer_declarations(session: Session) -> int:
    if not session.scalar(select(Tarif.id).limit(1)):
        for code, libelle, taux_dd, taux_tva, fodec in TAUX:
            session.add(
                Tarif(
                    code=code,
                    libelle=libelle,
                    taux_dd=Decimal(taux_dd),
                    taux_dc=Decimal(0),
                    taux_tva=Decimal(taux_tva),
                    fodec=fodec,
                    avance=False,
                )
            )
        session.flush()
    dossier = session.scalar(
        select(Dossier).where(Dossier.sens == Sens.IMPORT).order_by(Dossier.cree_le).limit(1)
    )
    if dossier is None or session.scalar(select(Declaration.id).limit(1)):
        return 0
    donnees = DeclarationSaisie(
        regime="CONSOMMATION",
        bureau="Radès Port",
        date_reference=date.today(),
        # Taux de change fictif.
        taux_change=Decimal("3.1"),
        fret=Decimal(6200),
        assurance=Decimal(480),
    )
    declaration = creer(session, dossier, donnees)
    session.refresh(declaration)
    lancer_calcul(session, dossier, declaration)
    cocher(session, dossier, "DOMICILIATION", EtapeFaite(fait_le=date.today()))
    return 1
