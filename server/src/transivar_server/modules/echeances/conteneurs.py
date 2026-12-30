"""Franchise et frais de conteneurs, selon le tarif du transporteur."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session
from transivar_shared.echeances import NatureFrais, Tranche

from transivar_server.modules.dossiers.modeles import Conteneur, Expedition
from transivar_server.modules.echeances.modeles import TarifConteneur

N = NatureFrais


@dataclass(frozen=True)
class Periode:
    nature: NatureFrais
    debut: date
    fin: date | None
    dernier_jour_franc: date
    # Vide si seule la franchise est connue.
    tarif: TarifConteneur | None

    def jours_dus(self, jour: date | None = None) -> int:
        return max(0, ((self.fin or jour or date.today()) - self.dernier_jour_franc).days)

    def montant(self, jour: date | None = None) -> Decimal | None:
        if self.tarif is None:
            return None
        tranches = [Tranche.model_validate(t) for t in self.tarif.tranches]
        return facturer(self.jours_dus(jour), tranches)


def facturer(jours: int, tranches: Sequence[Tranche]) -> Decimal:
    total = Decimal(0)
    for tranche in tranches:
        pris = jours if tranche.jours is None else min(jours, tranche.jours)
        total += pris * tranche.montant
        jours -= pris
    return total


def charger_tarifs(session: Session, transporteurs: set[UUID]) -> list[TarifConteneur]:
    if not transporteurs:
        return []
    requete = select(TarifConteneur).where(
        TarifConteneur.transporteur_id.in_(transporteurs), TarifConteneur.supprime_le.is_(None)
    )
    return list(session.scalars(requete))


def transporteur_de(conteneur: Conteneur, expeditions: Sequence[Expedition]) -> UUID | None:
    """Transporteur de son expédition ; sans précision, celui de l'unique expédition."""
    liees = [e for e in expeditions if e.id == conteneur.expedition_id]
    if not conteneur.expedition_id and len(expeditions) == 1:
        liees = list(expeditions)
    return liees[0].transporteur_id if liees else None


def _tarif(
    tarifs: Sequence[TarifConteneur],
    conteneur: Conteneur,
    transporteur: UUID | None,
    nature: NatureFrais,
    jour: date,
) -> TarifConteneur | None:
    """Tarif en vigueur au début de la période ; un type précis l'emporte."""
    possibles = [
        t
        for t in tarifs
        if t.transporteur_id == transporteur
        and t.nature is nature
        and t.type_conteneur in (None, conteneur.type)
        and t.debut <= jour
    ]
    return max(possibles, key=lambda t: (t.type_conteneur is not None, t.debut), default=None)


def periodes(
    conteneur: Conteneur, transporteur: UUID | None, tarifs: Sequence[TarifConteneur]
) -> list[Periode]:
    """Périodes facturables déjà commencées.

    La franchise saisie sur le conteneur remplace celle du tarif au déchargement.
    """
    resultat = []

    def ajouter(
        nature: NatureFrais, debut: date, fin: date | None, franchise: int | None
    ) -> Periode | None:
        tarif = _tarif(tarifs, conteneur, transporteur, nature, debut)
        jours = franchise if franchise is not None else tarif.franchise if tarif else None
        if jours is None:
            return None
        compte = tarif.premier_jour_compte if tarif else True
        limite = debut + timedelta(days=jours - compte)
        resultat.append(Periode(nature, debut, fin, limite, tarif))
        return resultat[-1]

    c = conteneur
    if c.dechargement is None:
        return []
    connues = {
        n: _tarif(tarifs, c, transporteur, n, c.dechargement) for n in (N.COMBINE, N.SURESTARIES)
    }
    detention = _tarif(tarifs, c, transporteur, N.DETENTION, c.sortie or date.today())
    if connues[N.COMBINE] or (not connues[N.SURESTARIES] and not detention):
        ajouter(N.COMBINE, c.dechargement, c.restitution, c.franchise_jours)
        return resultat
    ajouter(N.SURESTARIES, c.dechargement, c.sortie or c.restitution, c.franchise_jours)
    if c.sortie:
        ajouter(N.DETENTION, c.sortie, c.restitution, None)
    return resultat
