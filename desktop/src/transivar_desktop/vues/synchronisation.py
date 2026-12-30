"""Travail hors ligne : bandeau, saisies en attente et règlement des conflits."""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter, ValidationError
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QGridLayout,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from transivar_shared.synchronisation import Action, ChampEnConflit, Objet

from transivar_desktop import theme
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.copie import TIERS_CITES, Bilan, CopieLocale, Saisie
from transivar_desktop.noyau.formats import jour, moment, quantite
from transivar_desktop.vues.composants import bouton, confirmer, rangee, texte
from transivar_desktop.vues.dossier import (
    CHAMPS_EXPEDITION,
    CHAMPS_MARCHANDISE,
    champs_conteneur,
    champs_dossier,
)
from transivar_desktop.vues.formulaire import Champ
from transivar_desktop.vues.tableau import Colonne, Tableau
from transivar_desktop.vues.tiers import CHAMPS as CHAMPS_TIERS

CHAMPS_DOCUMENT = (
    Champ("type", "Type"),
    Champ("libelle", "Libellé"),
    Champ("reference", "Référence"),
    Champ("date_document", "Date du document"),
    Champ("expire_le", "Valable jusqu'au"),
    Champ("remarque", "Remarque"),
)
LIBELLES: dict[Objet, dict[str, str]] = {
    objet: {c.nom: c.libelle for c in champs}
    for objet, champs in {
        Objet.DOSSIER: champs_dossier([]),
        Objet.TIERS: CHAMPS_TIERS,
        Objet.MARCHANDISE: (*CHAMPS_MARCHANDISE, Champ("conteneurs", "Conteneurs")),
        Objet.EXPEDITION: CHAMPS_EXPEDITION,
        Objet.CONTENEUR: champs_conteneur([]),
        Objet.DOCUMENT: CHAMPS_DOCUMENT,
        Objet.NOTE: (Champ("texte", "Note"),),
    }.items()
}


def accorder(nombre: int, mots: str) -> str:
    if nombre > 1:
        mots = " ".join(f"{mot}s" for mot in mots.split())
    return f"{nombre} {mots}"


def presenter(copie: CopieLocale, saisie: Saisie, champ: str, valeur: Any) -> str:
    """Une valeur enregistrée, telle que l'utilisateur l'a saisie."""
    if valeur in (None, "", []):
        return "Vide"
    try:
        annotation: Any = saisie.operation.objet.saisie.model_fields[champ].annotation
        lue = TypeAdapter(annotation).validate_python(valeur)
    except ValidationError:
        return str(valeur)
    if isinstance(lue, bool):
        return "Oui" if lue else "Non"
    if isinstance(lue, date):
        return jour(lue)
    if isinstance(lue, Decimal):
        return quantite(lue)
    if isinstance(lue, StrEnum):
        return str(getattr(lue, "libelle", lue.value))
    if isinstance(lue, UUID | list):
        cites = lue if isinstance(lue, list) else [lue]
        return ", ".join(_nommer(copie, saisie, champ, id_) for id_ in cites)
    return str(lue)


def _nommer(copie: CopieLocale, saisie: Saisie, champ: str, id_: UUID) -> str:
    if champ in TIERS_CITES:
        tiers = copie.element("tiers", id_)
        return tiers["raison_sociale"] if tiers else "Fiche non copiée"
    if champ == "agence_id":
        return next((a.nom for a in copie.agences if a.id == id_), "Agence inconnue")
    paquet = copie.element("dossier", saisie.operation.dossier_id or saisie.operation.id)
    liste, nom = ("conteneurs", "numero") if champ == "conteneurs" else ("expeditions", "titre")
    elements = paquet["dossier"][liste] if paquet else []
    trouve = next((e for e in elements if e["id"] == str(id_)), None)
    return (trouve and trouve[nom]) or "Élément sans titre"


def detailler(copie: CopieLocale, saisie: Saisie) -> str:
    operation = saisie.operation
    libelles = LIBELLES[operation.objet]
    lignes = [saisie.message] if saisie.message else []
    for champ, valeur in operation.valeurs.items():
        nouvelle = presenter(copie, saisie, champ, valeur)
        if operation.action is Action.CREER:
            if nouvelle not in ("Vide", "Non"):
                lignes.append(f"{libelles.get(champ, champ)} : {nouvelle}")
        else:
            ancienne = presenter(copie, saisie, champ, operation.base.get(champ))
            lignes.append(f"{libelles.get(champ, champ)} : {ancienne} → {nouvelle}")
    if saisie.nom_fichier:
        lignes.append(f"Fichier : {saisie.nom_fichier}")
    return "\n".join(lignes)


def _etat(saisie: Saisie) -> str:
    if saisie.bloquee:
        return "Attend une autre saisie"
    return {"attente": "À envoyer", "conflit": "Conflit à régler", "refus": "Refusée"}[saisie.etat]


def _couleur(saisie: Saisie) -> str | None:
    return {"conflit": theme.ORANGE, "refus": theme.ROUGE}.get(saisie.etat)


class Bandeau(QFrame):
    """Une ligne au-dessus des écrans, visible seulement quand il y a quelque chose à savoir."""

    def __init__(
        self, contexte: Contexte, voir: Callable[[], object], reconnecter: Callable[[], object]
    ) -> None:
        super().__init__()
        self.setObjectName("bandeau")
        self._synchro = contexte.synchronisation
        self._voir, self._reconnecter = voir, reconnecter
        self._bilan = ""
        self.message = texte()
        self.action = QPushButton()
        self.action.clicked.connect(self._agir)
        self._geste: Callable[[], object] = voir
        ligne = rangee(self.message, self.action)
        ligne.setContentsMargins(36, 8, 36, 8)
        self.setLayout(ligne)
        self.hide()
        if self._synchro:
            self._synchro.etat_change.connect(self.actualiser)
            self._synchro.terminee.connect(self._retenir)
            self.actualiser()

    def _agir(self) -> None:
        self._geste()

    def _retenir(self, bilan: Bilan) -> None:
        phrases = []
        if bilan.envoyees:
            phrases.append(f"{accorder(bilan.envoyees, 'saisie envoyée')}.")
        phrases += [f"{provisoire} devient {numero}." for provisoire, numero in bilan.numeros[:3]]
        if len(bilan.numeros) > 3:
            phrases.append(f"{len(bilan.numeros) - 3} autres dossiers ont reçu leur numéro.")
        self._bilan = " ".join(phrases)
        self.actualiser()

    def _effacer_bilan(self) -> None:
        self._bilan = ""
        self.actualiser()

    def _montrer(self, message: str, action: str, geste: Callable[[], object]) -> None:
        self.message.setText(message)
        self.action.setText(action)
        self.action.setVisible(bool(action))
        self._geste = geste
        self.show()

    def actualiser(self) -> None:
        synchro = self._synchro
        if synchro is None:
            return
        attente = [s for s in synchro.saisies if s.etat == "attente"]
        arretees = [s for s in synchro.saisies if s.etat != "attente"]
        en_attente = f"{accorder(len(attente), 'saisie')} à envoyer." if attente else ""
        if synchro.a_reconnecter:
            self._montrer(
                f"Le serveur répond de nouveau. Reconnectez-vous pour continuer. {en_attente}",
                "Se reconnecter",
                self._reconnecter,
            )
        elif synchro.local and not (synchro.en_cours and synchro.serveur_pret):
            self._montrer(
                f"Hors ligne : vous travaillez sur la copie du {moment(synchro.copie_du)}. "
                f"{en_attente}",
                "Voir les saisies" if synchro.saisies else "",
                self._voir,
            )
        elif synchro.local:
            self._montrer("Connexion rétablie, envoi de vos saisies…", "", self._voir)
        elif arretees:
            conflits = sum(s.etat == "conflit" for s in arretees)
            refus = len(arretees) - conflits
            parties = [accorder(conflits, "conflit")] if conflits else []
            if refus:
                parties.append(accorder(refus, "saisie refusée"))
            self._montrer(
                f"{self._bilan} À régler : {' et '.join(parties)}.".strip(), "Régler", self._voir
            )
        elif self._bilan:
            self._montrer(self._bilan, "Fermer", self._effacer_bilan)
        else:
            self.hide()


class VueSynchronisation(QWidget):
    """Saisies faites sur ce poste et pas encore enregistrées par le serveur."""

    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte, self._synchro = contexte, contexte.synchronisation
        self.situation = texte(nom="discret")
        self.maintenant = bouton("Synchroniser maintenant", self._synchroniser)
        self.table = Tableau(
            [
                Colonne("Saisie", lambda s: s.libelle),
                Colonne(
                    "Action",
                    lambda s: "Ajout" if s.operation.action is Action.CREER else "Modification",
                    110,
                ),
                Colonne("Faite le", lambda s: moment(s.operation.fait_le), 140),
                Colonne("État", _etat, 180, couleur=_couleur),
            ]
        )
        self.table.choisi.connect(self._choisir)
        self.table.ouvert.connect(lambda s: self._regler() if s.etat == "conflit" else None)
        self.vide = texte("Toutes vos saisies sont enregistrées sur le serveur.", "discret")
        self.detail = texte()
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.regler = bouton("Régler le conflit", self._regler, "principal")
        self.reessayer = bouton("Réessayer", self._reessayer)
        self.abandonner = bouton("Abandonner la saisie", self._abandonner)

        panneau = QFrame()
        panneau.setObjectName("panneau")
        colonne = QVBoxLayout(panneau)
        colonne.setContentsMargins(18, 14, 18, 14)
        zone = QScrollArea()
        zone.setWidgetResizable(True)
        zone.setFrameShape(QFrame.Shape.NoFrame)
        contenu = QWidget()
        interieur = QVBoxLayout(contenu)
        interieur.setContentsMargins(0, 0, 0, 0)
        interieur.addWidget(self.detail)
        interieur.addStretch(1)
        zone.setWidget(contenu)
        colonne.addWidget(zone, 1)
        colonne.addLayout(rangee(None, self.abandonner, self.reessayer, self.regler))
        self.panneau = panneau

        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        page.addLayout(rangee(texte("Synchronisation", "titre"), self.maintenant))
        page.addWidget(self.situation)
        page.addWidget(self.vide)
        page.addWidget(self.table, 3)
        page.addWidget(panneau, 2)
        page.addStretch()
        if self._synchro:
            self._synchro.etat_change.connect(self.actualiser)
        self.actualiser()

    def actualiser(self) -> None:
        synchro = self._synchro
        saisies = synchro.saisies if synchro else []
        choisie = self.table.selection
        self.table.remplir(saisies)
        self.table.setVisible(bool(saisies))
        self.vide.setVisible(not saisies)
        self.panneau.setVisible(bool(saisies))
        if saisies:
            cles = [s.operation.cle for s in saisies]
            cle = choisie.operation.cle if choisie else None
            self.table.selectRow(cles.index(cle) if cle in cles else 0)
        self.maintenant.setEnabled(
            synchro is not None and not synchro.en_cours and synchro.client is not None
        )
        self.situation.setText(self._situation())

    def _situation(self) -> str:
        synchro = self._synchro
        if synchro is None or synchro.client is None:
            return "Le travail sans connexion n'est pas disponible sur ce poste."
        if synchro.en_cours:
            return "Synchronisation en cours…"
        if synchro.erreur:
            return f"La dernière synchronisation a échoué. {synchro.erreur}"
        if synchro.copie_du is None:
            return "Aucune copie sur ce poste : le travail sans connexion n'est pas possible."
        return f"Copie de ce poste mise à jour le {moment(synchro.copie_du)}."

    def _choisir(self, saisie: Saisie | None) -> None:
        self.detail.setText("")
        for action, etats in (
            (self.regler, ("conflit",)),
            (self.reessayer, ("refus",)),
            (self.abandonner, ("attente", "conflit", "refus")),
        ):
            action.setVisible(saisie is not None and saisie.etat in etats)
        if saisie is None or self._synchro is None:
            return

        def montrer(detail: str) -> None:
            if self.table.selection is saisie:
                self.detail.setText(detail)

        self._synchro.avec_copie(lambda copie: detailler(copie, saisie), montrer)

    def _synchroniser(self) -> None:
        if self._synchro:
            self._synchro.synchroniser()

    def _reessayer(self) -> None:
        saisie = self.table.selection
        if saisie and self._synchro:
            self._synchro.changer(lambda copie: copie.reessayer(saisie.operation))

    def _abandonner(self) -> None:
        saisie, synchro = self.table.selection, self._synchro
        if saisie is None or synchro is None:
            return

        def demander(autres: int) -> None:
            suite = " Une autre saisie qui en dépend sera perdue aussi." if autres else ""
            if autres > 1:
                suite = f" Les {autres} saisies qui en dépendent seront perdues aussi."
            if confirmer(
                self,
                f"Abandonner « {saisie.libelle} » ? Elle sera effacée de ce poste sans être "
                f"enregistrée sur le serveur.{suite}",
                "Abandonner",
            ):
                synchro.changer(lambda copie: copie.abandonner(saisie.operation))

        synchro.avec_copie(lambda copie: len(copie.dependantes(saisie.operation)), demander)

    def _regler(self) -> None:
        saisie, synchro = self.table.selection, self._synchro
        if saisie is None or synchro is None:
            return

        def lire(copie: CopieLocale) -> list[tuple[ChampEnConflit, str, str, str]]:
            return [
                (
                    c,
                    presenter(copie, saisie, c.champ, c.base),
                    presenter(copie, saisie, c.champ, c.serveur),
                    presenter(copie, saisie, c.champ, c.poste),
                )
                for c in saisie.conflits
            ]

        def ouvrir(valeurs: list[tuple[ChampEnConflit, str, str, str]]) -> None:
            dialogue = DialogueConflit(saisie, valeurs, self)
            dialogue.accepted.connect(
                lambda: synchro.changer(lambda copie: copie.trancher(saisie, dialogue.garder))
            )
            dialogue.open()

        synchro.avec_copie(lire, ouvrir)


class DialogueConflit(QDialog):
    """Montre les deux valeurs de chaque champ ; aucun choix n'est fait d'avance."""

    def __init__(
        self,
        saisie: Saisie,
        valeurs: list[tuple[ChampEnConflit, str, str, str]],
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Régler le conflit")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumWidth(680)
        self.choix: dict[str, QButtonGroup] = {}
        contenu = QWidget()
        colonne = QVBoxLayout(contenu)
        colonne.setContentsMargins(0, 0, 10, 0)
        colonne.setSpacing(14)
        libelles = LIBELLES[saisie.operation.objet]
        for conflit, base, serveur, poste in valeurs:
            auteur = f" par {conflit.auteur}" if conflit.auteur else ""
            quand = f", le {moment(conflit.date)}" if conflit.date else ""
            colonne.addWidget(
                self._champ(
                    conflit.champ,
                    libelles.get(conflit.champ, conflit.champ),
                    base,
                    (serveur, f"Enregistrée sur le serveur{auteur}{quand}"),
                    (poste, f"Votre saisie du {moment(saisie.operation.fait_le)}"),
                )
            )
        colonne.addStretch(1)
        defilement = QScrollArea()
        defilement.setWidgetResizable(True)
        defilement.setWidget(contenu)
        defilement.setMinimumHeight(min(contenu.sizeHint().height() + 6, 460))

        self.valider = QPushButton("Enregistrer ces choix")
        self.valider.setObjectName("principal")
        self.valider.setEnabled(False)
        self.valider.clicked.connect(self.accept)
        annuler = QPushButton("Plus tard")
        annuler.setAutoDefault(False)
        annuler.clicked.connect(self.reject)
        page = QVBoxLayout(self)
        page.setContentsMargins(24, 20, 24, 20)
        page.setSpacing(12)
        page.addWidget(texte(saisie.libelle, "constat"))
        page.addWidget(
            texte(
                "Cette information a changé sur le serveur pendant que vous travailliez hors "
                "ligne. Choisissez la valeur à garder. Rien n'est remplacé avant votre choix.",
                "discret",
            )
        )
        page.addWidget(defilement, 1)
        page.addLayout(rangee(None, annuler, self.valider))

    def _champ(
        self,
        champ: str,
        libelle: str,
        base: str,
        serveur: tuple[str, str],
        poste: tuple[str, str],
    ) -> QFrame:
        cadre = QFrame()
        cadre.setObjectName("panneau")
        grille = QGridLayout(cadre)
        grille.setContentsMargins(18, 14, 18, 14)
        grille.setHorizontalSpacing(24)
        grille.addWidget(texte(libelle, "section"), 0, 0)
        depart = texte(f"Au départ : {base}", "discret")
        depart.setAlignment(Qt.AlignmentFlag.AlignRight)
        grille.addWidget(depart, 0, 1)
        groupe = QButtonGroup(cadre)
        for i, (nom, (valeur, origine)) in enumerate(
            (("Garder la valeur du serveur", serveur), ("Garder ma saisie", poste))
        ):
            grille.setColumnStretch(i, 1)
            bloc = QVBoxLayout()
            contenu = texte(valeur, "constat")
            contenu.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            bloc.addWidget(contenu)
            bloc.addWidget(texte(origine, "discret"))
            option = QRadioButton(nom)
            option.setAccessibleName(f"{libelle} : {nom.lower()}, {valeur}")
            groupe.addButton(option, i)
            bloc.addWidget(option)
            bloc.addStretch(1)
            grille.addLayout(bloc, 1, i)
        groupe.idClicked.connect(lambda _: self._controler())
        self.choix[champ] = groupe
        return cadre

    def _controler(self) -> None:
        self.valider.setEnabled(all(g.checkedId() >= 0 for g in self.choix.values()))

    def garder(self, champ: str) -> bool:
        return self.choix[champ].checkedId() == 1
