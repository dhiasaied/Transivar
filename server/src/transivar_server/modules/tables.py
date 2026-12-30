"""Importe les modèles de chaque module pour que les migrations les connaissent."""

from transivar_server.modules.acces.modeles import SessionUtilisateur, Utilisateur
from transivar_server.modules.agences.modeles import Agence
from transivar_server.modules.declarations.modeles import Declaration
from transivar_server.modules.documents.modeles import Document
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.echeances.modeles import Echeance
from transivar_server.modules.extraction.modeles import Analyse, ReglageExtraction
from transivar_server.modules.facturation.modeles import Facture, Frais, Paiement
from transivar_server.modules.regles.modeles import JeuRegles
from transivar_server.modules.risques.modeles import EvaluationRisque
from transivar_server.modules.sauvegardes.modeles import Sauvegarde, ServiceSauvegarde
from transivar_server.modules.supervision.modeles import MesureRequetes
from transivar_server.modules.synchronisation.modeles import Changement, OperationRecue
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.audit import Audit

__all__ = [
    "Agence",
    "Analyse",
    "Audit",
    "Changement",
    "Declaration",
    "Document",
    "Dossier",
    "Echeance",
    "EvaluationRisque",
    "Facture",
    "Frais",
    "JeuRegles",
    "MesureRequetes",
    "OperationRecue",
    "Paiement",
    "ReglageExtraction",
    "Sauvegarde",
    "ServiceSauvegarde",
    "SessionUtilisateur",
    "Tiers",
    "Utilisateur",
]
