"""Rapports sur plusieurs dossiers."""

from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, selectinload
from transivar_shared.declarations import StatutDeclaration
from transivar_shared.dossiers import StatutDossier
from transivar_shared.echeances import NomRapport
from transivar_shared.facturation import GenrePiece

from transivar_server.modules.acces.autorisation import Acteur
from transivar_server.modules.agences.modeles import Agence
from transivar_server.modules.declarations.modeles import Declaration, Historique
from transivar_server.modules.dossiers.modeles import Conteneur, Dossier
from transivar_server.modules.dossiers.service import chercher as chercher_dossiers
from transivar_server.modules.echeances.bord import derniers_calculs
from transivar_server.modules.echeances.service import chercher as chercher_echeances
from transivar_server.modules.echeances.service import lectures, periodes_des_dossiers
from transivar_server.modules.facturation.modeles import Facture, Paiement
from transivar_server.modules.facturation.service import SOLDE, par_taux
from transivar_server.modules.rapports.modele import (
    Colonne,
    Genre,
    Rapport,
    Tableau,
    Valeur,
    montant,
    sans_zeros,
)
from transivar_server.modules.tiers.modeles import Tiers
from transivar_server.noyau.depot import refus

N, D = Genre.NOMBRE, Genre.DATE
ESTIMATION = (
    "Frais de conteneurs estimés à la date d'édition avec les tarifs enregistrés. "
    "Seule la facture du transporteur fait foi."
)


@dataclass(frozen=True)
class Filtres:
    du: date | None = None
    au: date | None = None
    agence_id: UUID | None = None
    client_id: UUID | None = None


@dataclass(frozen=True)
class Demande:
    session: Session
    acteur: Acteur
    filtres: Filtres
    maximum: int

    def lire(self, requete: Select[*tuple[Any, ...]]) -> list[Any]:
        """Refuse un rapport trop long plutôt que d'en rendre un incomplet."""
        lignes = self.session.execute(requete.limit(self.maximum + 1)).all()
        self.verifier(len(lignes))
        return list(lignes)

    def verifier(self, nombre: int) -> None:
        if nombre > self.maximum:
            limite = f"{self.maximum:,}".replace(",", " ")
            raise refus(
                f"Ce rapport dépasse {limite} lignes. "
                "Réduisez la période, ou choisissez une agence ou un client."
            )

    def restreindre(self, requete: Select[*tuple[Any, ...]]) -> Select[*tuple[Any, ...]]:
        f = self.filtres
        requete = requete.where(
            Dossier.supprime_le.is_(None), self.acteur.filtre_agences(Dossier.agence_id)
        )
        if f.agence_id:
            requete = requete.where(Dossier.agence_id == f.agence_id)
        if f.client_id:
            requete = requete.where(Dossier.client_id == f.client_id)
        return requete

    def periode(self, requete: Select[*tuple[Any, ...]], colonne: Any) -> Select[*tuple[Any, ...]]:
        if self.filtres.du:
            requete = requete.where(colonne >= self.filtres.du)
        if self.filtres.au:
            requete = requete.where(colonne <= self.filtres.au)
        return requete


def _criteres(demande: Demande, nom: NomRapport) -> list[tuple[str, str]]:
    f, session = demande.filtres, demande.session
    bornes = [f"du {f.du:%d/%m/%Y}" if f.du else "", f"au {f.au:%d/%m/%Y}" if f.au else ""]
    periode = " ".join(b for b in bornes if b) or "toutes les dates"
    agence = session.get(Agence, f.agence_id) if f.agence_id else None
    client = session.get(Tiers, f.client_id) if f.client_id else None
    return [
        ("Période", f"{periode} ({nom.periode})"),
        ("Agence", agence.nom if agence else "toutes les agences accessibles"),
        ("Client", client.raison_sociale if client else "tous"),
    ]


def _dossiers(demande: Demande) -> tuple[list[Tableau], list[tuple[str, Valeur]], list[str]]:
    f = demande.filtres
    requete = chercher_dossiers(demande.acteur, agence_id=f.agence_id, client_id=f.client_id)
    # Jours du calendrier local, alors que la création est enregistrée à la seconde.
    if f.du:
        requete = requete.where(Dossier.cree_le >= datetime.combine(f.du, time.min).astimezone())
    if f.au:
        fin = datetime.combine(f.au + timedelta(days=1), time.min).astimezone()
        requete = requete.where(Dossier.cree_le < fin)
    lignes = [ligne[0] for ligne in demande.lire(requete)]
    comptes: dict[StatutDossier, int] = defaultdict(int)
    for d in lignes:
        comptes[d.statut] += 1
    colonnes = [
        Colonne("Numéro", 1.7),
        Colonne("Client", 2),
        Colonne("Agence", 1.1),
        Colonne("Référence client", 1.3),
        Colonne("Sens", 0.7),
        Colonne("Mode", 0.8),
        Colonne("Statut", 0.8),
        Colonne("Créé le", 0.9, D),
    ]
    contenu = [
        [
            d.numero,
            d.client.raison_sociale,
            d.agence.nom,
            d.reference_client,
            d.sens.libelle,
            d.mode.libelle,
            d.statut.libelle,
            d.cree_le.astimezone().date(),
        ]
        for d in lignes
    ]
    totaux: list[tuple[str, Valeur]] = [("Dossiers", len(lignes))]
    totaux += [(s.libelle, comptes[s]) for s in StatutDossier if comptes[s]]
    return [Tableau(colonnes, contenu, vide="Aucun dossier.")], totaux, []


def _echeances(demande: Demande) -> tuple[list[Tableau], list[tuple[str, Valeur]], list[str]]:
    f = demande.filtres
    requete = chercher_echeances(
        demande.acteur, agence_id=f.agence_id, client_id=f.client_id, du=f.du, au=f.au
    )
    lignes = lectures(demande.session, [ligne[0] for ligne in demande.lire(requete)])
    comptes: dict[str, int] = defaultdict(int)
    for e in lignes:
        comptes[e.gravite.libelle] += 1
    colonnes = [
        Colonne("Date limite", 0.9, D),
        Colonne("État", 0.8),
        Colonne("Échéance", 2.4),
        Colonne("Dossier", 1.7),
        Colonne("Client", 1.7),
        Colonne("Responsable", 1.2),
        Colonne("Frais estimés", 1, N),
        Colonne("Devise", 0.6),
    ]
    contenu = [
        [
            e.date_limite,
            e.gravite.libelle,
            e.libelle,
            e.dossier_numero,
            e.client,
            e.responsable.nom if e.responsable else None,
            montant(e.montant),
            e.devise,
        ]
        for e in lignes
    ]
    notes = [ESTIMATION] if any(e.montant for e in lignes) else []
    if any(e.a_verifier for e in lignes):
        notes.append("Certains délais viennent de règles encore à vérifier.")
    totaux: list[tuple[str, Valeur]] = [("Échéances à faire", len(lignes)), *comptes.items()]
    return [Tableau(colonnes, contenu, vide="Aucune échéance à faire.")], totaux, notes


def _droits(demande: Demande) -> tuple[list[Tableau], list[tuple[str, Valeur]], list[str]]:
    calculs = derniers_calculs()
    requete = (
        select(Declaration, Dossier, Historique.date_effet, calculs.c.resultat)
        .join(Dossier, Dossier.id == Declaration.dossier_id)
        .join(Historique, Historique.declaration_id == Declaration.id)
        .join(calculs, calculs.c.declaration_id == Declaration.id)
        .where(
            Historique.statut == StatutDeclaration.DEPOSEE,
            Declaration.supprime_le.is_(None),
            Declaration.statut != StatutDeclaration.ANNULEE,
        )
        .order_by(Historique.date_effet, Dossier.numero)
    )
    requete = demande.periode(demande.restreindre(requete), Historique.date_effet)
    par_taxe: dict[str, Decimal] = defaultdict(Decimal)
    contenu: list[Sequence[Valeur]] = []
    total = valeur = Decimal("0.000")
    for declaration, dossier, depot, resultat in demande.lire(requete):
        for taxe in resultat["taxes"]:
            par_taxe[taxe["libelle"]] += Decimal(taxe["montant"])
        total += Decimal(resultat["total"])
        valeur += Decimal(resultat["valeur_douane"])
        contenu.append(
            [
                depot,
                declaration.numero,
                dossier.numero,
                dossier.client.raison_sociale,
                declaration.statut.libelle,
                Decimal(resultat["valeur_douane"]),
                Decimal(resultat["total"]),
            ]
        )
    colonnes = [
        Colonne("Déposée le", 0.9, D),
        Colonne("Déclaration", 1.2),
        Colonne("Dossier", 1.7),
        Colonne("Client", 2),
        Colonne("Statut", 1.1),
        Colonne("Valeur en douane (TND)", 1.3, N),
        Colonne("Droits et taxes (TND)", 1.3, N),
    ]
    totaux: list[tuple[str, Valeur]] = [("Valeur en douane (TND)", valeur)]
    totaux += [(nom, somme) for nom, somme in par_taxe.items() if somme]
    totaux.append(("Total des droits et taxes (TND)", total))
    notes = ["Montants du dernier calcul validé avant le dépôt, et non de la quittance."]
    return [Tableau(colonnes, contenu, vide="Aucune déclaration déposée.")], totaux, notes


def _conteneurs(demande: Demande) -> tuple[list[Tableau], list[tuple[str, Valeur]], list[str]]:
    requete = (
        select(Conteneur, Dossier)
        .join(Dossier, Dossier.id == Conteneur.dossier_id)
        .where(Conteneur.supprime_le.is_(None), Conteneur.dechargement.is_not(None))
        .options(selectinload(Dossier.expeditions), selectinload(Dossier.conteneurs))
        .order_by(Conteneur.dechargement, Conteneur.numero)
    )
    requete = demande.periode(demande.restreindre(requete), Conteneur.dechargement)
    lignes = demande.lire(requete)
    periodes = periodes_des_dossiers(demande.session, list({d.id: d for _, d in lignes}.values()))
    par_conteneur = defaultdict(list)
    for (conteneur_id, _), periode in periodes.items():
        par_conteneur[conteneur_id].append(periode)
    contenu: list[Sequence[Valeur]] = []
    sommes: dict[str, Decimal] = defaultdict(Decimal)
    for conteneur, dossier in lignes:
        debut = [conteneur.numero, conteneur.type.libelle, dossier.numero]
        debut.append(dossier.client.raison_sociale)
        connues = par_conteneur[str(conteneur.id)]
        if not connues:
            fin = conteneur.restitution
            contenu.append(
                [*debut, "Franchise inconnue", conteneur.dechargement, None, fin, None, None, None]
            )
        for p in connues:
            frais, devise = p.montant(), p.tarif.devise if p.tarif else None
            if frais and devise:
                sommes[devise] += frais
            contenu.append(
                [
                    *debut,
                    p.nature.court,
                    p.debut,
                    p.dernier_jour_franc,
                    p.fin,
                    p.jours_dus(),
                    montant(frais),
                    devise,
                ]
            )
    colonnes = [
        Colonne("Conteneur", 1.2),
        Colonne("Type", 0.9),
        Colonne("Dossier", 1.6),
        Colonne("Client", 1.6),
        Colonne("Frais", 1),
        Colonne("Début", 0.9, D),
        Colonne("Dernier jour franc", 0.9, D),
        Colonne("Fin", 0.9, D),
        Colonne("Jours dus", 0.6, N),
        Colonne("Montant estimé", 1, N),
        Colonne("Devise", 0.6),
    ]
    totaux: list[tuple[str, Valeur]] = [("Conteneurs", len(lignes))]
    totaux += [(f"Frais estimés ({d})", montant(somme)) for d, somme in sorted(sommes.items())]
    return [Tableau(colonnes, contenu, vide="Aucun conteneur déchargé.")], totaux, [ESTIMATION]


def _factures(demande: Demande) -> tuple[list[Tableau], list[tuple[str, Valeur]], list[str]]:
    requete = (
        select(Facture, Dossier.numero)
        .join(Dossier, Dossier.id == Facture.dossier_id)
        .order_by(Facture.date_emission, Facture.serie, Facture.rang)
    )
    requete = demande.periode(demande.restreindre(requete), Facture.date_emission)
    lignes = demande.lire(requete)
    contenu: list[Sequence[Valeur]] = []
    sommes: dict[str, Decimal] = defaultdict(lambda: Decimal("0.000"))
    for facture, numero in lignes:
        # Un avoir se lit en négatif : les totaux sont ceux de l'activité réelle.
        signe = -1 if facture.genre is GenrePiece.AVOIR else 1
        montants = {
            # Ajouter zéro évite d'écrire « -0,000 ».
            nom: signe * getattr(facture, champ) + 0
            for nom, champ in (
                ("Débours", "debours"),
                ("Honoraires hors taxes", "honoraires"),
                ("TVA", "tva"),
                ("Timbre", "timbre"),
                ("Total", "total"),
            )
        }
        for nom, valeur in montants.items():
            sommes[nom] += valeur
        contenu.append(
            [
                facture.date_emission,
                facture.numero,
                facture.genre.libelle,
                numero,
                facture.client_nom,
                *montants.values(),
            ]
        )
    colonnes = [
        Colonne("Date", 0.9, D),
        Colonne("Numéro", 1.6),
        Colonne("Type", 0.7),
        Colonne("Dossier", 1.6),
        Colonne("Client", 1.8),
        Colonne("Débours", 1, N),
        Colonne("Honoraires HT", 1, N),
        Colonne("TVA", 0.9, N),
        Colonne("Timbre", 0.7, N),
        Colonne("Total (TND)", 1.1, N),
    ]
    totaux: list[tuple[str, Valeur]] = [("Débours", sommes["Débours"])]
    totaux.append(("Honoraires hors taxes", sommes["Honoraires hors taxes"]))
    totaux += [
        (f"TVA {sans_zeros(Decimal(taux))} %", somme)
        for taux, somme in par_taux(facture for facture, _ in lignes).items()
    ]
    totaux += [("Droit de timbre", sommes["Timbre"]), ("Total (TND)", sommes["Total"])]
    notes = ["Les avoirs sont en négatif."]
    return [Tableau(colonnes, contenu, vide="Aucune facture.")], totaux, notes


def _paiements(demande: Demande) -> tuple[list[Tableau], list[tuple[str, Valeur]], list[str]]:
    requete = (
        select(Paiement, Facture)
        .join(Facture, Facture.id == Paiement.facture_id)
        .join(Dossier, Dossier.id == Facture.dossier_id)
        .where(Paiement.annule_le.is_(None))
        .order_by(Paiement.date_paiement, Facture.numero, Paiement.cree_le)
    )
    requete = demande.periode(demande.restreindre(requete), Paiement.date_paiement)
    sommes: dict[str, Decimal] = defaultdict(Decimal)
    contenu: list[Sequence[Valeur]] = []
    for paiement, facture in demande.lire(requete):
        montant_signe = -paiement.montant if paiement.remboursement else paiement.montant
        sommes[paiement.mode.libelle] += montant_signe
        contenu.append(
            [
                paiement.date_paiement,
                facture.numero,
                facture.client_nom,
                paiement.mode.libelle,
                paiement.reference,
                "Remboursement" if paiement.remboursement else "Encaissement",
                montant_signe,
            ]
        )
    colonnes = [
        Colonne("Date", 0.9, D),
        Colonne("Facture", 1.6),
        Colonne("Client", 2),
        Colonne("Mode", 1.2),
        Colonne("Référence", 1.4),
        Colonne("Sens", 1.1),
        Colonne("Montant (TND)", 1.2, N),
    ]
    totaux: list[tuple[str, Valeur]] = [*sorted(sommes.items())]
    totaux.append(("Total (TND)", sum(sommes.values(), Decimal("0.000"))))
    return [Tableau(colonnes, contenu, vide="Aucun paiement.")], totaux, []


def _creances(demande: Demande) -> tuple[list[Tableau], list[tuple[str, Valeur]], list[str]]:
    requete = (
        select(Facture, SOLDE)
        .join(Dossier, Dossier.id == Facture.dossier_id)
        .where(SOLDE > 0)
        .order_by(Facture.echeance, Facture.numero)
    )
    requete = demande.periode(demande.restreindre(requete), Facture.echeance)
    aujourdhui = date.today()
    tranches = dict.fromkeys(
        (
            "Non échu",
            "Retard de 1 à 30 jours",
            "Retard de 31 à 90 jours",
            "Retard de plus de 90 jours",
        ),
        Decimal("0.000"),
    )
    contenu: list[Sequence[Valeur]] = []
    for facture, reste in demande.lire(requete):
        retard = max(0, (aujourdhui - facture.echeance).days)
        rang = 0 if retard == 0 else 1 if retard <= 30 else 2 if retard <= 90 else 3
        tranches[list(tranches)[rang]] += reste
        contenu.append(
            [
                facture.client_nom,
                facture.numero,
                facture.date_emission,
                facture.echeance,
                retard or None,
                facture.total,
                reste,
            ]
        )
    colonnes = [
        Colonne("Client", 2.2),
        Colonne("Facture", 1.6),
        Colonne("Émise le", 0.9, D),
        Colonne("Échéance", 0.9, D),
        Colonne("Jours de retard", 0.9, N),
        Colonne("Total (TND)", 1.1, N),
        Colonne("Reste dû (TND)", 1.2, N),
    ]
    totaux: list[tuple[str, Valeur]] = [*tranches.items()]
    totaux.append(("Total dû (TND)", sum(tranches.values(), Decimal("0.000"))))
    notes = [f"Situation au {aujourdhui:%d/%m/%Y}, avoirs et paiements déduits."]
    return [Tableau(colonnes, contenu, vide="Aucune facture à encaisser.")], totaux, notes


type Contenu = tuple[list[Tableau], list[tuple[str, Valeur]], list[str]]
_CONTENUS: dict[NomRapport, Callable[[Demande], Contenu]] = {
    NomRapport.DOSSIERS: _dossiers,
    NomRapport.ECHEANCES: _echeances,
    NomRapport.DROITS: _droits,
    NomRapport.CONTENEURS: _conteneurs,
    NomRapport.FACTURES: _factures,
    NomRapport.PAIEMENTS: _paiements,
    NomRapport.CREANCES: _creances,
}


def etablir(demande: Demande, nom: NomRapport) -> Rapport:
    tableaux, totaux, notes = _CONTENUS[nom](demande)
    return Rapport(nom.libelle, _criteres(demande, nom), tableaux, totaux, notes)
