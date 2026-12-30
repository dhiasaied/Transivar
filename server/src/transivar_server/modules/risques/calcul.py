"""Règles du score de risque : chacune donne un poids, une cause et une action, ou rien."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session
from transivar_shared.declarations import Couloir, StatutDeclaration
from transivar_shared.dossiers import Sens
from transivar_shared.echeances import Origine
from transivar_shared.regles import Condition, Repere, applicables
from transivar_shared.risques import (
    JOURS_DECLARATION,
    JOURS_PIECES,
    LENTEUR_FACTEUR,
    LENTEUR_JOURS,
    PIECES_COMPTEES,
    CodeFacteur,
)

from transivar_server.modules.declarations.modeles import Declaration
from transivar_server.modules.documents.service import a_fournir
from transivar_server.modules.dossiers.modeles import Dossier
from transivar_server.modules.echeances.calcul import Attendue, Reperes
from transivar_server.modules.regles.service import contenu_applicable, situer
from transivar_server.modules.risques.habitudes import durees_habituelles

S = StatutDeclaration
AVANT_BAE = (S.DEPOSEE, S.CONTROLE, S.LIQUIDEE, S.PAYEE)
SUITES = {
    S.DEPOSEE: "Demander au bureau de douane où en est la déclaration.",
    S.CONTROLE: "Relancer le bureau de douane et préparer les réponses au vérificateur.",
    S.LIQUIDEE: "Obtenir du client le paiement des droits et taxes.",
    S.PAYEE: "Réclamer le bon à enlever au bureau de douane.",
    S.BAE: "Organiser l'enlèvement de la marchandise.",
}


@dataclass(frozen=True)
class Facteur:
    code: CodeFacteur
    poids: int
    cause: str
    action: str


@dataclass(frozen=True)
class Passage:
    """Arrivée d'un import, ou départ d'un export."""

    nom: str
    jour: date | None
    reel: bool = False

    @property
    def dans(self) -> int | None:
        """Jours restants, négatifs une fois la date passée."""
        return (self.jour - date.today()).days if self.jour else None

    def __str__(self) -> str:
        return f"{self.nom} {'du' if self.reel else 'prévu' + self._accord + ' le'} {_j(self.jour)}"

    @property
    def _accord(self) -> str:
        return "e" if self.nom == "arrivée" else ""


def _j(jour: date | None) -> str:
    return f"{jour:%d/%m/%Y}" if jour else ""


def _s(nombre: float) -> str:
    return "s" if nombre >= 2 else ""


def passage(dossier: Dossier) -> Passage:
    """Premier passage attendu parmi les expéditions."""
    importe = dossier.sens is Sens.IMPORT
    dates = [
        (reelle or prevue, reelle is not None)
        for reelle, prevue in (
            (e.arrivee_reelle, e.arrivee_prevue) if importe else (e.depart_reel, e.depart_prevu)
            for e in dossier.expeditions
        )
        if reelle or prevue
    ]
    nom = "arrivée" if importe else "départ"
    if not dates:
        return Passage(nom, None)
    jour, reel = min(dates, key=lambda d: d[0] or date.max)
    return Passage(nom, jour, reel)


def _pieces(
    session: Session, dossier: Dossier, reperes: Reperes, voyage: Passage
) -> Facteur | None:
    if reperes.fin(Repere.PIECES):
        return None
    absentes = a_fournir(session, dossier, avant_depot=True)
    regle, dans = CodeFacteur.PIECES.regle, voyage.dans
    proche = dans is not None and dans <= JOURS_PIECES
    nombre = len(absentes)
    noms = ", ".join(p.libelle + (" (expirée)" if p.expiree else "") for p in absentes)
    debut = "1 pièce manque" if nombre == 1 else f"{nombre} pièces manquent"
    return Facteur(
        CodeFacteur.PIECES,
        min(nombre, PIECES_COMPTEES) * (regle.fort if proche else regle.simple),
        f"{debut} avant le dépôt{f', {voyage}' if proche else ''} : {noms}.",
        "Demander ces pièces au client, puis les ajouter au dossier.",
    )


def _declaration(declarations: Sequence[Declaration], voyage: Passage) -> Facteur | None:
    deposee = any(d.statut is not S.BROUILLON for d in declarations)
    if deposee or voyage.dans is None or voyage.dans > JOURS_DECLARATION:
        return None
    regle = CodeFacteur.DECLARATION.regle
    passe = voyage.dans < 0 or voyage.reel
    return Facteur(
        CodeFacteur.DECLARATION,
        regle.fort if passe else regle.simple,
        f"Aucune déclaration déposée, {voyage}.",
        "Terminer la déclaration commencée et la déposer."
        if declarations
        else "Créer la déclaration, calculer les droits et la déposer.",
    )


def _nommer(declarations: Iterable[Declaration]) -> str:
    noms = [d.numero or "sans numéro" for d in declarations]
    return f"Déclaration{_s(len(noms))} {', '.join(noms)}"


def _litige(declarations: Sequence[Declaration]) -> Facteur | None:
    concernees = [d for d in declarations if d.statut is S.LITIGE]
    if not concernees:
        return None
    debut = min(d.historique[-1].date_effet for d in concernees)
    return Facteur(
        CodeFacteur.LITIGE,
        CodeFacteur.LITIGE.regle.fort,
        f"{_nommer(concernees)} en litige depuis le {_j(debut)}.",
        "Répondre au bureau de douane avec les justificatifs, puis noter la réponse au dossier.",
    )


def _couloir(declarations: Sequence[Declaration]) -> Facteur | None:
    for couloir in (Couloir.ROUGE, Couloir.ORANGE):
        concernees = [d for d in declarations if d.couloir is couloir and d.statut in AVANT_BAE]
        if not concernees:
            continue
        regle, rouge = CodeFacteur.COULOIR.regle, couloir is Couloir.ROUGE
        return Facteur(
            CodeFacteur.COULOIR,
            regle.fort if rouge else regle.simple,
            f"{_nommer(concernees)} en couloir {couloir.value}, sans bon à enlever.",
            "Prendre rendez-vous pour la visite et préparer l'accès à la marchandise."
            if rouge
            else "Préparer les originaux pour le contrôle des documents.",
        )
    return None


def _controle(session: Session, dossier: Dossier, reperes: Reperes) -> Facteur | None:
    etapes = applicables(contenu_applicable(session).etapes, situer(dossier))
    en_attente = any(
        e.condition is Condition.CONTROLE_TECHNIQUE and reperes.fin(Repere.ETAPE, e.code) is None
        for e in etapes
    )
    if not en_attente:
        return None
    soumises = ", ".join(m.designation for m in dossier.marchandises if m.controle_technique)
    return Facteur(
        CodeFacteur.CONTROLE,
        CodeFacteur.CONTROLE.regle.fort,
        f"Contrôle technique pas encore terminé pour : {soumises}.",
        "Relancer l'organisme de contrôle, puis cocher l'étape quand il a répondu.",
    )


def _alertes(attendues: Iterable[Attendue]) -> list[Attendue]:
    """Échéances dépassées ou proches, la plus urgente d'abord."""
    jour = date.today()
    ouvertes = [
        a
        for a in attendues
        if a.faite_le is None and a.date_limite - timedelta(days=a.rappel) <= jour
    ]
    return sorted(ouvertes, key=lambda a: a.date_limite)


def _echeances(code: CodeFacteur, alertes: Sequence[Attendue], action: str) -> Facteur | None:
    if not alertes:
        return None
    depassee = alertes[0].date_limite < date.today()
    limites = " ; ".join(f"{a.libelle}, au plus tard le {_j(a.date_limite)}" for a in alertes)
    return Facteur(
        code,
        code.regle.fort if depassee else code.regle.simple,
        f"{'Délai dépassé' if depassee else 'Délai proche'} : {limites}.",
        action,
    )


def _lenteur(session: Session, declarations: Sequence[Declaration]) -> Facteur | None:
    lentes = []
    en_cours = [d for d in declarations if d.statut in SUITES and d.historique]
    # Cette lecture parcourt un an d'historique : inutile sans déclaration en cours.
    habitudes = durees_habituelles(session) if en_cours else {}
    for declaration in en_cours:
        habitude = habitudes.get(declaration.statut)
        debut = declaration.historique[-1].date_effet
        duree = (date.today() - debut).days
        if (
            habitude is not None
            and duree >= habitude * LENTEUR_FACTEUR
            and duree - habitude >= LENTEUR_JOURS
        ):
            lentes.append((duree - habitude, declaration, debut, habitude))
    if not lentes:
        return None
    _, pire, debut, habitude = max(lentes, key=lambda x: x[0])
    usuelle = f"{habitude:g}".replace(".", ",")
    return Facteur(
        CodeFacteur.LENTEUR,
        CodeFacteur.LENTEUR.regle.fort,
        f"{_nommer([pire])} dans l'état « {pire.statut.libelle} » depuis le {_j(debut)}, "
        f"contre {usuelle} jour{_s(habitude)} d'habitude.",
        SUITES[pire.statut],
    )


def evaluer(
    session: Session, dossier: Dossier, reperes: Reperes, attendues: Sequence[Attendue]
) -> list[Facteur]:
    """Facteurs du dossier. Aucun jour restant n'est écrit : une cause reste vraie demain."""
    if not dossier.statut.modifiable:
        return []
    voyage, declarations = passage(dossier), reperes.declarations
    alertes = _alertes(attendues)
    # Les pièces à réunir ont déjà leur propre règle.
    pieces = {d.code for d in contenu_applicable(session).delais if d.fin is Repere.PIECES}
    facteurs = (
        _pieces(session, dossier, reperes, voyage),
        _declaration(declarations, voyage),
        _litige(declarations),
        _couloir(declarations),
        _controle(session, dossier, reperes),
        _echeances(
            CodeFacteur.FRANCHISE,
            [a for a in alertes if a.origine is Origine.CONTENEUR],
            "Organiser la sortie ou la restitution, ou négocier une prolongation "
            "avec le transporteur.",
        ),
        _echeances(
            CodeFacteur.DELAI,
            [a for a in alertes if a.origine is not Origine.CONTENEUR and a.code not in pieces],
            "Faire la formalité ou demander une prorogation avant la date limite.",
        ),
        _lenteur(session, declarations),
    )
    return [f for f in facteurs if f]
