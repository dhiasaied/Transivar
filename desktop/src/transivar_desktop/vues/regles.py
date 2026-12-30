"""Écran « Règles douanières » : versions, consultation et modification d'un brouillon."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QComboBox, QTabWidget, QVBoxLayout, QWidget
from transivar_shared.acces import Permission
from transivar_shared.dossiers import Mode, Sens
from transivar_shared.regles import (
    VARIABLES,
    Condition,
    Delai,
    DuplicationJeu,
    Etape,
    Exigence,
    JeuLecture,
    JeuResume,
    JeuSaisie,
    Regime,
    Repere,
    SuiviEtape,
    Taxe,
    Unite,
)

from transivar_desktop import theme
from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.formats import jour
from transivar_desktop.vues.composants import bouton, confirmer, rangee, texte
from transivar_desktop.vues.dossier import Liste
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre
from transivar_desktop.vues.tableau import Colonne

CODE = Champ("code", "Code", aide="Lettres, chiffres et _, sans espace")
LIBELLE = Champ("libelle", "Libellé")
ORIGINE = (
    Champ("source", "Source"),
    Champ("a_verifier", "À vérifier", Genre.CASE),
)
CIBLE = (
    Champ("sens", "Sens", Genre.CHOIX, [(None, "Tous"), *((s, s.libelle) for s in Sens)]),
    Champ("mode", "Mode", Genre.CHOIX, [(None, "Tous"), *((m, m.libelle) for m in Mode)]),
    Champ("condition", "Condition", Genre.CHOIX, [(c, c.libelle) for c in Condition]),
    Champ("codes_ngp", "Débuts de code NGP", Genre.LISTE, aide="Exemple : 06, 07, 0805"),
)


def _oui(valeur: bool) -> str:
    return "Oui" if valeur else ""


def _verification(regle: Any) -> str:
    return "À vérifier" if regle.a_verifier else (regle.source or "")


def _orange(regle: Any) -> str | None:
    return theme.ORANGE if regle.a_verifier else None


def _cas(regle: Any) -> str:
    parties = [p.libelle for p in (regle.sens, regle.mode) if p]
    if regle.condition is Condition.CODES_NGP:
        parties.append("NGP " + ", ".join(regle.codes_ngp))
    elif regle.condition is not Condition.TOUJOURS:
        parties.append(regle.condition.libelle)
    return ", ".join(parties) or "Toujours"


ORIGINE_COLONNE = Colonne("Source", _verification, 230, couleur=_orange)


REPERES = [(r, r.libelle) for r in Repere]


def _repere(repere: Repere, code: str | None) -> str:
    return f"{repere.libelle} {code}" if code else repere.libelle


@dataclass(frozen=True)
class Section:
    nom: str
    titre: str
    modele: type[Any]
    champs: Sequence[Champ]
    colonnes: Sequence[Colonne]


SECTIONS = (
    Section(
        "exigences",
        "Documents attendus",
        Exigence,
        (
            CODE,
            LIBELLE,
            *CIBLE,
            Champ("obligatoire", "Obligatoire", Genre.CASE),
            Champ("avant_depot", "Nécessaire avant le dépôt", Genre.CASE),
            *ORIGINE,
        ),
        (
            Colonne("Document", lambda r: r.libelle),
            Colonne("Cas", _cas, 220),
            Colonne("Obligatoire", lambda r: _oui(r.obligatoire), 100),
            ORIGINE_COLONNE,
        ),
    ),
    Section(
        "etapes",
        "Étapes",
        Etape,
        (
            CODE,
            LIBELLE,
            *CIBLE,
            Champ("suivi", "Marquée faite par", Genre.CHOIX, [(s, s.libelle) for s in SuiviEtape]),
            *ORIGINE,
        ),
        (
            Colonne("Étape", lambda r: r.libelle),
            Colonne("Cas", _cas, 200),
            Colonne("Marquée faite par", lambda r: r.suivi.libelle, 180),
            ORIGINE_COLONNE,
        ),
    ),
    Section(
        "delais",
        "Délais",
        Delai,
        (
            CODE,
            LIBELLE,
            *CIBLE,
            Champ("depart", "À partir de", Genre.CHOIX, REPERES),
            Champ("depart_code", "Code de l'étape ou du document de départ"),
            Champ("duree", "Durée", Genre.NOMBRE),
            Champ("unite", "Unité", Genre.CHOIX, [(u, u.value) for u in Unite]),
            Champ("fin", "Terminé par", Genre.CHOIX, REPERES),
            Champ("fin_code", "Code de l'étape ou du document de fin"),
            Champ("rappel", "Alerte, en jours avant la date", Genre.NOMBRE),
            *ORIGINE,
        ),
        (
            Colonne("Échéance", lambda r: r.libelle),
            Colonne("Cas", _cas, 170),
            Colonne("À partir de", lambda r: _repere(r.depart, r.depart_code), 200),
            Colonne("Durée", lambda r: f"{r.duree} {r.unite.value}", 80),
            ORIGINE_COLONNE,
        ),
    ),
    Section(
        "regimes",
        "Régimes",
        Regime,
        (
            CODE,
            LIBELLE,
            Champ("sens", "Sens", Genre.CHOIX, [(s, s.libelle) for s in Sens]),
            Champ("suspensif", "Suspend les droits et taxes", Genre.CASE),
            *ORIGINE,
        ),
        (
            Colonne("Régime", lambda r: r.libelle),
            Colonne("Sens", lambda r: r.sens.libelle, 90),
            Colonne("Suspensif", lambda r: _oui(r.suspensif), 90),
            ORIGINE_COLONNE,
        ),
    ),
    Section(
        "taxes",
        "Droits et taxes",
        Taxe,
        (
            CODE,
            LIBELLE,
            Champ(
                "formule",
                "Formule",
                large=True,
                aide=f"Variables : {', '.join(VARIABLES)}, et les codes des lignes précédentes. "
                "Fonctions : min, max.",
            ),
            Champ("si", "Seulement si", large=True, aide="Exemple : not assujetti"),
            *ORIGINE,
        ),
        (
            Colonne("Droit ou taxe", lambda r: r.libelle, 270),
            Colonne("Formule", lambda r: r.formule),
            Colonne("Seulement si", lambda r: r.si or "", 120),
            ORIGINE_COLONNE,
        ),
    ),
)


class VueRegles(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self._admin = contexte.peut(Permission.ADMINISTRER)
        self._jeu: JeuLecture | None = None
        self.versions = QComboBox()
        self.versions.setAccessibleName("Version")
        self.versions.setMinimumWidth(330)
        self.versions.currentIndexChanged.connect(lambda _: self._ouvrir())
        self.etat = texte(nom="discret")
        self.nouvelle = bouton("Nouvelle version", self._dupliquer, visible=self._admin)
        self.publier = bouton("Publier", self._publier, "principal", False)
        self.modifier = bouton("Nom et date", self._renommer, visible=False)
        self.effacer = bouton("Supprimer le brouillon", self._effacer, visible=False)
        self.onglets = QTabWidget()
        self.onglets.setDocumentMode(True)
        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        page.addLayout(rangee(texte("Règles douanières", "titre"), self.versions))
        page.addLayout(rangee(self.etat, self.effacer, self.modifier, self.nouvelle, self.publier))
        page.addWidget(self.onglets, 1)

    def showEvent(self, evenement: QShowEvent) -> None:
        super().showEvent(evenement)
        if self._jeu is None:
            self.actualiser()

    def actualiser(self, choisir: UUID | None = None) -> None:
        def recevoir(jeux: list[JeuResume]) -> None:
            self.versions.blockSignals(True)
            self.versions.clear()
            for jeu in jeux:
                statut = f"dès le {jour(jeu.debut)}" if jeu.publie_le else "brouillon"
                self.versions.addItem(f"{jeu.pays} {jeu.numero}, {jeu.libelle} ({statut})", jeu.id)
            self.versions.setCurrentIndex(max(0, self.versions.findData(choisir)))
            self.versions.blockSignals(False)
            if jeux:
                self._ouvrir()
            else:
                self.etat.setText("Aucune règle installée.")

        self._contexte.executer(lambda client: client.lire("/regles", list[JeuResume]), recevoir)

    def _ouvrir(self) -> None:
        id_ = self.versions.currentData()
        self._contexte.executer(
            lambda client: client.lire(f"/regles/{id_}", JeuLecture), self._afficher
        )

    def _afficher(self, jeu: JeuLecture) -> None:
        self._jeu = jeu
        brouillon = jeu.publie_le is None
        for element in (self.publier, self.modifier, self.effacer):
            element.setVisible(brouillon and self._admin)
        self.nouvelle.setVisible(self._admin and not brouillon)
        a_verifier = sum(r.a_verifier for s in SECTIONS for r in getattr(jeu.contenu, s.nom))
        nature = (
            "Brouillon, sans effet avant sa publication."
            if brouillon
            else "Version publiée : elle ne change plus."
        )
        self.etat.setText(f"{nature} Règles à faire vérifier : {a_verifier}.")
        choisi = max(0, self.onglets.currentIndex())
        while self.onglets.count():
            ancien = self.onglets.widget(0)
            self.onglets.removeTab(0)
            if ancien:
                ancien.deleteLater()
        for section in SECTIONS:
            liste = Liste(
                section.titre,
                section.colonnes,
                "Aucune règle.",
                "Ajouter",
                self._editeur(section),
                self._supprimeur(section),
                brouillon and self._admin,
            )
            liste.remplir(getattr(jeu.contenu, section.nom))
            self.onglets.addTab(liste, section.titre)
        self.onglets.setCurrentIndex(choisi)

    def _envoyer(self, client: ClientApi, section: Section, regles: list[Any]) -> JeuLecture:
        jeu = self._jeu
        assert jeu is not None  # noqa: S101
        contenu = jeu.contenu.model_copy(update={section.nom: regles})
        saisie = JeuSaisie.model_construct(libelle=jeu.libelle, debut=jeu.debut, contenu=contenu)
        return client.envoyer("PUT", f"/regles/{jeu.id}", JeuLecture, saisie, version=jeu.version)

    def _editeur(self, section: Section) -> Callable[[Any | None], None]:
        def editer(regle: Any | None) -> None:
            assert self._jeu is not None  # noqa: S101
            regles = list(getattr(self._jeu.contenu, section.nom))

            def envoyer(client: ClientApi, donnees: Any) -> JeuLecture:
                if regle is None:
                    return self._envoyer(client, section, [*regles, donnees])
                remplacees = [donnees if r is regle else r for r in regles]
                return self._envoyer(client, section, remplacees)

            depart = {"obligatoire": True, "avant_depot": True}
            dialogue = Formulaire(
                self._contexte,
                "Modifier la règle" if regle else "Nouvelle règle",
                section.modele,
                section.champs,
                envoyer,
                regle.model_dump() if regle else depart,
                parent=self,
            )
            dialogue.reussi.connect(self._afficher)
            dialogue.open()

        return editer

    def _supprimeur(self, section: Section) -> Callable[[Any], None]:
        def retirer(regle: Any) -> None:
            assert self._jeu is not None  # noqa: S101
            restantes = [r for r in getattr(self._jeu.contenu, section.nom) if r is not regle]
            if confirmer(self, f"Supprimer « {regle.libelle} » ?", "Supprimer"):
                self._contexte.executer(
                    lambda client: self._envoyer(client, section, restantes), self._afficher
                )

        return retirer

    def _identite(self, titre: str, modele: type[Any], envoyer: Any, valeurs: Any) -> None:
        champs = (LIBELLE, Champ("debut", "Applicable à partir du", Genre.DATE))
        dialogue = Formulaire(self._contexte, titre, modele, champs, envoyer, valeurs, parent=self)
        dialogue.reussi.connect(lambda jeu: self.actualiser(jeu.id))
        dialogue.open()

    def _dupliquer(self) -> None:
        jeu = self._jeu
        if jeu:
            self._identite(
                "Nouvelle version",
                DuplicationJeu,
                lambda client, donnees: client.envoyer(
                    "POST", f"/regles/{jeu.id}/dupliquer", JeuLecture, donnees
                ),
                {"libelle": jeu.libelle, "debut": date.today()},
            )

    def _renommer(self) -> None:
        jeu = self._jeu
        if jeu:
            self._identite(
                "Nom et date",
                DuplicationJeu,
                lambda client, donnees: client.envoyer(
                    "PUT",
                    f"/regles/{jeu.id}",
                    JeuLecture,
                    JeuSaisie(libelle=donnees.libelle, debut=donnees.debut, contenu=jeu.contenu),
                    version=jeu.version,
                ),
                {"libelle": jeu.libelle, "debut": jeu.debut},
            )

    def _publier(self) -> None:
        jeu = self._jeu
        if jeu and confirmer(
            self,
            f"Publier la version {jeu.numero} ? Elle s'appliquera à partir du {jour(jeu.debut)} "
            "et ne pourra plus être modifiée.",
            "Publier",
        ):
            self._contexte.executer(
                lambda client: client.envoyer(
                    "POST", f"/regles/{jeu.id}/publier", JeuLecture, version=jeu.version
                ),
                lambda resultat: self.actualiser(resultat.id),
            )

    def _effacer(self) -> None:
        jeu = self._jeu
        if jeu and confirmer(self, f"Supprimer le brouillon {jeu.numero} ?", "Supprimer"):
            self._contexte.executer(
                lambda client: client.envoyer(
                    "DELETE", f"/regles/{jeu.id}", type(None), version=jeu.version
                ),
                lambda _: self.actualiser(),
            )
