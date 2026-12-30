"""Fiche d'un dossier et détail d'une déclaration."""

from sqlalchemy.orm import Session
from transivar_shared.declarations import ResultatCalcul

from transivar_server.modules.declarations.modeles import Declaration
from transivar_server.modules.declarations.service import lister as lister_declarations
from transivar_server.modules.documents.service import manques
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.echeances.service import du_dossier
from transivar_server.modules.rapports.listes import ESTIMATION
from transivar_server.modules.rapports.modele import (
    Colonne,
    Genre,
    Rapport,
    Tableau,
    Valeur,
    sans_zeros,
)
from transivar_server.modules.rapports.modele import montant as arrondir
from transivar_server.modules.regles.service import contenu_applicable

N, D = Genre.NOMBRE, Genre.DATE


def _identite(dossier: Dossier) -> list[tuple[str, str]]:
    correspondant = dossier.correspondant
    lignes = [
        ("Client", dossier.client.raison_sociale),
        ("Correspondant", correspondant.raison_sociale if correspondant else ""),
        ("Agence", dossier.agence.nom),
        ("Nature", f"{dossier.sens.libelle}, {dossier.mode.libelle.lower()}"),
        ("Statut", dossier.statut.libelle),
        ("Référence client", dossier.reference_client or ""),
        ("Incoterm", dossier.incoterm.value if dossier.incoterm else ""),
        ("Devise", dossier.devise),
        ("Créé le", f"{dossier.cree_le.astimezone():%d/%m/%Y}"),
        ("Observations", dossier.observations or ""),
    ]
    return [(nom, valeur) for nom, valeur in lignes if valeur]


def fiche_dossier(session: Session, dossier: Dossier) -> Rapport:
    echeances = du_dossier(session, dossier)
    pieces = manques(session, dossier)
    tableaux = [
        Tableau(
            [
                Colonne("Désignation", 2.4),
                Colonne("Code NGP", 1),
                Colonne("Origine", 0.7),
                Colonne("Quantité", 1, N),
                Colonne("Unité", 0.7),
                Colonne("Poids net (kg)", 1, N),
                Colonne(f"Valeur ({dossier.devise})", 1.1, N),
            ],
            [
                [
                    m.designation,
                    m.code_ngp,
                    m.origine,
                    sans_zeros(m.quantite),
                    m.unite,
                    sans_zeros(m.poids_net),
                    arrondir(m.valeur),
                ]
                for m in dossier.marchandises
            ],
            "Marchandises",
            "Aucune marchandise.",
        ),
        Tableau(
            [
                Colonne("Titre de transport", 1.4),
                Colonne("Transporteur", 1.6),
                Colonne("Trajet", 2),
                Colonne("Départ", 1.2),
                Colonne("Arrivée", 1.2),
            ],
            [
                [
                    e.titre,
                    e.transporteur.raison_sociale if e.transporteur else None,
                    " - ".join(lieu for lieu in (e.lieu_depart, e.lieu_arrivee) if lieu),
                    _date_voyage(e.depart_reel, e.depart_prevu),
                    _date_voyage(e.arrivee_reelle, e.arrivee_prevue),
                ]
                for e in dossier.expeditions
            ],
            "Expéditions",
            "Aucune expédition.",
        ),
        Tableau(
            [
                Colonne("Numéro", 1.3),
                Colonne("Type", 1.2),
                Colonne("Plomb", 1),
                Colonne("Déchargé le", 1, D),
                Colonne("Sorti le", 1, D),
                Colonne("Restitué le", 1, D),
            ],
            [
                [c.numero, c.type.libelle, c.plomb, c.dechargement, c.sortie, c.restitution]
                for c in dossier.conteneurs
            ],
            "Conteneurs",
            "Aucun conteneur.",
        ),
        Tableau(
            [
                Colonne("Type", 1.6),
                Colonne("Numéro", 1.2),
                Colonne("Bureau", 1.2),
                Colonne("Statut", 1.2),
                Colonne("Droits et taxes (TND)", 1.3, N),
            ],
            [
                [d.type.libelle, d.numero, d.bureau, d.statut.libelle, _total(d)]
                for d in lister_declarations(session, dossier)
            ],
            "Déclarations",
            "Aucune déclaration.",
        ),
        Tableau(
            [
                Colonne("Date limite", 0.9, D),
                Colonne("État", 0.8),
                Colonne("Échéance", 2.8),
                Colonne("Responsable", 1.3),
                Colonne("Frais estimés", 1, N),
                Colonne("Devise", 0.7),
            ],
            [
                [
                    e.date_limite,
                    e.gravite.libelle,
                    e.libelle,
                    e.responsable.nom if e.responsable else None,
                    arrondir(e.montant),
                    e.devise,
                ]
                for e in echeances
            ],
            "Échéances",
            "Aucune échéance.",
        ),
        Tableau(
            [Colonne("Constat")],
            [[p] for p in pieces],
            "Pièces obligatoires",
            "Pièces complètes.",
        ),
    ]
    notes = [ESTIMATION] if any(e.montant for e in echeances) else []
    return Rapport(f"Dossier {dossier.numero}", _identite(dossier), tableaux, notes=notes)


def _date_voyage(reelle: Valeur, prevue: Valeur) -> str | None:
    valeur = reelle or prevue
    return f"{valeur:%d/%m/%Y}{'' if reelle else ' (prévu)'}" if valeur else None


def _retenu(declaration: Declaration) -> tuple[ResultatCalcul | None, bool]:
    """Calcul validé le plus récent ; sinon le dernier calcul, encore provisoire."""
    valides = [c for c in declaration.calculs if c.valide_le]
    calcul = next(iter(valides or declaration.calculs), None)
    return (ResultatCalcul.model_validate(calcul.resultat) if calcul else None), bool(valides)


def _total(declaration: Declaration) -> Valeur:
    resultat, valide = _retenu(declaration)
    return resultat.total if resultat and valide else None


def detail_declaration(session: Session, dossier: Dossier, declaration: Declaration) -> Rapport:
    resultat, valide = _retenu(declaration)
    regles = contenu_applicable(session, declaration.date_reference)
    regimes = {r.code: r.libelle for r in regles.regimes}
    criteres = [
        ("Dossier", dossier.numero),
        ("Client", dossier.client.raison_sociale),
        ("Régime", regimes.get(declaration.regime, declaration.regime)),
        ("Bureau", declaration.bureau or ""),
        ("Numéro", declaration.numero or "non attribué"),
        ("Statut", declaration.statut.libelle),
        ("Date de référence", f"{declaration.date_reference:%d/%m/%Y}"),
        ("Taux de change", f"1 {dossier.devise} = {sans_zeros(declaration.taux_change)} TND"),
    ]
    notes = ["Document de travail interne : il ne remplace ni la déclaration, ni la quittance."]
    tableaux, totaux = [], []
    if resultat is None:
        notes.append("Aucun calcul n'a été fait.")
    else:
        if not valide:
            notes.append("Calcul provisoire : il n'est pas encore validé.")
        if resultat.regles_a_verifier:
            notes.append("Règles à vérifier : " + ", ".join(resultat.regles_a_verifier) + ".")
        notes += resultat.avertissements
        utiles = [t for t in resultat.taxes if t.montant]
        for ligne in resultat.lignes:
            montants = {t.code: t.montant for t in ligne.taxes}
            tableaux.append(
                Tableau(
                    [Colonne("Droit ou taxe", 3), Colonne("Montant (TND)", 1, N)],
                    [
                        ["Valeur en douane", ligne.valeur_douane],
                        *([t.libelle, montants.get(t.code)] for t in utiles),
                        ["Total de la ligne", ligne.total],
                    ],
                    f"{ligne.designation} ({ligne.code_ngp})",
                )
            )
        totaux = [
            ("Valeur en douane (TND)", resultat.valeur_douane),
            *((t.libelle, t.montant) for t in utiles),
            ("Total des droits et taxes (TND)", resultat.total),
        ]
    titre = f"{declaration.type.libelle} : droits et taxes"
    return Rapport(titre, [c for c in criteres if c[1]], tableaux, totaux, notes)
