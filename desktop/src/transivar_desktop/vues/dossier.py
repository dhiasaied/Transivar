"""Un dossier ouvert : résumé, marchandises, transport, et onglets des autres modules."""

from collections.abc import Callable, Sequence
from decimal import Decimal
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from transivar_shared.acces import AgenceLecture, Permission
from transivar_shared.commun import Saisie
from transivar_shared.dossiers import (
    ChangementStatut,
    ConteneurSaisie,
    DossierLecture,
    DossierSaisie,
    ExpeditionLecture,
    ExpeditionSaisie,
    Incoterm,
    MarchandiseSaisie,
    Mode,
    Note,
    Sens,
    StatutDossier,
    TypeConteneur,
)
from transivar_shared.tiers import GenreTiers, TiersResume

from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.formats import jour, moment, nombre, quantite
from transivar_desktop.vues.composants import bouton, confirmer, rangee, texte
from transivar_desktop.vues.fichiers import enregistrer
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre, Reference
from transivar_desktop.vues.risques import PanneauRisque
from transivar_desktop.vues.tableau import Colonne, Tableau
from transivar_desktop.vues.tiers import chercher_tiers


def reference(tiers: TiersResume | None) -> Reference | None:
    return Reference(tiers.id, f"{tiers.raison_sociale} ({tiers.pays})") if tiers else None


def champs_dossier(agences: Sequence[AgenceLecture]) -> list[Champ]:
    return [
        Champ("agence_id", "Agence", Genre.CHOIX, [(a.id, a.nom) for a in agences]),
        Champ("sens", "Sens", Genre.CHOIX, [(s, s.libelle) for s in Sens]),
        Champ("mode", "Mode de transport", Genre.CHOIX, [(m, m.libelle) for m in Mode]),
        Champ("client_id", "Client", Genre.RECHERCHE, source=chercher_tiers(GenreTiers.CLIENT)),
        Champ(
            "correspondant_id",
            "Fournisseur ou acheteur étranger",
            Genre.RECHERCHE,
            source=chercher_tiers(None),
        ),
        Champ("incoterm", "Incoterm", Genre.CHOIX, [(None, ""), *((i, i.value) for i in Incoterm)]),
        Champ("devise", "Devise", aide="Code à trois lettres : EUR, USD, TND…"),
        Champ("reference_client", "Référence du client"),
        Champ("observations", "Observations", Genre.LONG),
    ]


CHAMPS_MARCHANDISE = (
    Champ("designation", "Désignation", large=True),
    Champ("code_ngp", "Code NGP", aide="De 8 à 11 chiffres"),
    Champ("origine", "Pays d'origine", aide="Code à deux lettres"),
    Champ("quantite", "Quantité", Genre.NOMBRE),
    Champ("unite", "Unité"),
    Champ("valeur", "Valeur, en devise du dossier", Genre.NOMBRE),
    Champ("colis", "Nombre de colis", Genre.NOMBRE),
    Champ("poids_brut", "Poids brut (kg)", Genre.NOMBRE),
    Champ("poids_net", "Poids net (kg)", Genre.NOMBRE),
    Champ("controle_technique", "Contrôle technique à l'importation", Genre.CASE),
    Champ("autorisation_importation", "Autorisation d'importation nécessaire", Genre.CASE),
    Champ("dangereuse", "Marchandise dangereuse", Genre.CASE),
)
CHAMPS_EXPEDITION = (
    Champ("mode", "Mode", Genre.CHOIX, [(m, m.libelle) for m in Mode]),
    Champ(
        "transporteur_id",
        "Transporteur",
        Genre.RECHERCHE,
        source=chercher_tiers(GenreTiers.TRANSPORTEUR),
    ),
    Champ("titre", "Titre de transport", aide="Numéro de connaissement, LTA ou CMR"),
    Champ("moyen", "Navire, vol ou véhicule"),
    Champ("voyage", "Numéro de voyage"),
    Champ("lieu_depart", "Lieu de départ"),
    Champ("lieu_arrivee", "Lieu d'arrivée"),
    Champ("depart_prevu", "Départ prévu", Genre.DATE),
    Champ("depart_reel", "Départ réel", Genre.DATE),
    Champ("arrivee_prevue", "Arrivée prévue", Genre.DATE),
    Champ("arrivee_reelle", "Arrivée réelle", Genre.DATE),
)


def champs_conteneur(expeditions: Sequence[tuple[Any, str]]) -> list[Champ]:
    return [
        Champ("numero", "Numéro", aide="Exemple : MSCU 663987 0"),
        Champ("type", "Type", Genre.CHOIX, [(t, t.libelle) for t in TypeConteneur]),
        Champ("expedition_id", "Expédition", Genre.CHOIX, [(None, "Non précisée"), *expeditions]),
        Champ("plomb", "Plomb"),
        Champ("franchise_jours", "Jours de franchise", Genre.NOMBRE),
        Champ("dechargement", "Déchargement", Genre.DATE),
        Champ("sortie", "Sortie du port", Genre.DATE),
        Champ("restitution", "Restitution à vide", Genre.DATE),
    ]


class Liste(QWidget):
    """Liste d'éléments du dossier avec ajout, modification et suppression."""

    def __init__(
        self,
        titre: str,
        colonnes: Sequence[Colonne],
        vide: str,
        ajout: str,
        editer: Callable[[Any | None], None],
        supprimer: Callable[[Any], None],
        modifiable: bool,
        autres: Sequence[QWidget] = (),
    ) -> None:
        super().__init__()
        self.table = Tableau(colonnes)
        self._vide = texte(vide, "discret")
        retirer = bouton("Supprimer", lambda: supprimer(self.table.selection), visible=modifiable)
        retirer.setEnabled(False)
        self.table.choisi.connect(lambda e: retirer.setEnabled(e is not None))
        if modifiable:
            self.table.ouvert.connect(editer)
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 14, 0, 0)
        page.addLayout(
            rangee(
                texte(titre, "section"),
                *autres,
                retirer,
                bouton(ajout, lambda: editer(None), visible=modifiable),
            )
        )
        page.addWidget(self._vide)
        page.addWidget(self.table, 1)

    def remplir(self, elements: Sequence[Any]) -> None:
        self.table.remplir(elements)
        self._vide.setVisible(not elements)
        self.table.setVisible(bool(elements))


def panneau(lignes: Sequence[tuple[str, str]]) -> QFrame:
    cadre = QFrame()
    cadre.setObjectName("panneau")
    grille = QGridLayout(cadre)
    grille.setContentsMargins(18, 14, 18, 14)
    grille.setVerticalSpacing(8)
    grille.setColumnStretch(1, 1)
    grille.setHorizontalSpacing(24)
    for i, (libelle, valeur) in enumerate(lignes):
        grille.addWidget(texte(libelle, "discret"), i, 0, Qt.AlignmentFlag.AlignTop)
        grille.addWidget(texte(valeur or "Non renseigné"), i, 1)
    return cadre


class Onglet(QWidget):
    """Base des onglets : reçoit le dossier à chaque changement."""

    def __init__(self, vue: "VueDossier") -> None:
        super().__init__()
        self.vue, self.contexte = vue, vue.contexte
        self.page = QVBoxLayout(self)
        self.page.setContentsMargins(0, 4, 0, 0)

    @property
    def dossier(self) -> DossierLecture:
        return self.vue.dossier

    def peut(self, permission: Permission) -> bool:
        return self.contexte.peut(permission) and self.dossier.statut.modifiable

    def afficher(self) -> None:
        raise NotImplementedError

    def saisir(
        self,
        titre: str,
        modele: type[Saisie],
        champs: Sequence[Champ],
        chemin: str,
        element: Any | None,
        valeurs: dict[str, Any],
    ) -> None:
        """Formulaire d'ajout ou de modification d'un élément du dossier."""

        def envoyer(client: ClientApi, donnees: Any) -> Any:
            base = f"/dossiers/{self.dossier.id}/{chemin}"
            if element is None:
                return client.envoyer("POST", base, dict[str, Any], donnees)
            return client.envoyer(
                "PUT", f"{base}/{element.id}", dict[str, Any], donnees, version=element.version
            )

        dialogue = Formulaire(self.contexte, titre, modele, champs, envoyer, valeurs, parent=self)
        dialogue.reussi.connect(lambda _: self.vue.recharger())
        dialogue.open()

    def supprimer(self, chemin: str, element: Any, nom: str) -> None:
        if confirmer(self, f"Supprimer {nom} ?", "Supprimer"):
            self.contexte.executer(
                lambda client: client.envoyer(
                    "DELETE",
                    f"/dossiers/{self.dossier.id}/{chemin}/{element.id}",
                    type(None),
                    version=element.version,
                ),
                lambda _: self.vue.recharger(),
            )


class OngletResume(Onglet):
    def afficher(self) -> None:
        d = self.dossier
        contenu = QWidget()
        colonnes = QHBoxLayout(contenu)
        colonnes.setContentsMargins(0, 14, 0, 0)
        colonnes.setSpacing(28)
        gauche = QVBoxLayout()
        gauche.setSpacing(14)
        if d.statut.modifiable:
            gauche.addWidget(PanneauRisque(self.contexte, d.id, self.vue.montrer_onglet))
        gauche.addWidget(
            panneau(
                [
                    ("Client", d.client.raison_sociale),
                    ("Correspondant", d.correspondant.raison_sociale if d.correspondant else ""),
                    ("Référence du client", d.reference_client or ""),
                    ("Incoterm", d.incoterm or ""),
                    ("Devise", d.devise),
                    ("Agence", d.agence_code),
                    ("Observations", d.observations or ""),
                ]
            )
        )
        gauche.addStretch(1)
        droite = QVBoxLayout()
        droite.setSpacing(4)
        droite.addLayout(
            rangee(
                texte("Suivi", "section"),
                bouton(
                    "Ajouter une note",
                    self._noter,
                    visible=self.peut(Permission.MARCHANDISES_MODIFIER),
                ),
            )
        )
        for evenement in d.evenements:
            droite.addSpacing(8)
            droite.addWidget(texte(f"{moment(evenement.date)}, {evenement.auteur}", "discret"))
            droite.addWidget(texte(evenement.texte))
        droite.addStretch(1)
        colonnes.addLayout(gauche, 1)
        colonnes.addLayout(droite, 1)
        defilement = QScrollArea()
        defilement.setWidgetResizable(True)
        defilement.setWidget(contenu)
        self.page.addWidget(defilement)

    def _noter(self) -> None:
        chemin = f"/dossiers/{self.dossier.id}/notes"
        dialogue = Formulaire(
            self.contexte,
            "Ajouter une note",
            Note,
            [Champ("texte", "Note", Genre.LONG)],
            lambda client, donnees: client.envoyer("POST", chemin, type(None), donnees),
            parent=self,
        )
        dialogue.reussi.connect(lambda _: self.vue.recharger())
        dialogue.open()


class OngletMarchandises(Onglet):
    def afficher(self) -> None:
        d = self.dossier
        liste = Liste(
            "Marchandises",
            [
                Colonne("Désignation", lambda m: m.designation),
                Colonne("Code NGP", lambda m: m.code_ngp or "", 120),
                Colonne("Origine", lambda m: m.origine or "", 70),
                Colonne("Quantité", lambda m: f"{quantite(m.quantite)} {m.unite}", 120, True),
                Colonne("Poids brut", lambda m: quantite(m.poids_brut), 95, True),
                Colonne(f"Valeur ({d.devise})", lambda m: nombre(m.valeur), 130, True),
            ],
            "Aucune marchandise pour l'instant.",
            "Ajouter une marchandise",
            self._editer,
            lambda m: self.supprimer("marchandises", m, m.designation),
            self.peut(Permission.MARCHANDISES_MODIFIER),
        )
        liste.remplir(d.marchandises)
        self.page.addWidget(liste, 1)
        if d.marchandises:
            total = sum((m.valeur for m in d.marchandises), Decimal())
            poids = sum((m.poids_brut or Decimal() for m in d.marchandises), Decimal())
            somme = texte(
                f"Valeur totale : {nombre(total)} {d.devise}, poids brut : {quantite(poids)} kg",
                "intitule",
            )
            somme.setWordWrap(False)
            self.page.addWidget(somme, 0, Qt.AlignmentFlag.AlignRight)

    def _editer(self, element: Any | None) -> None:
        champs = list(CHAMPS_MARCHANDISE)
        if self.dossier.conteneurs:
            champs.append(
                Champ(
                    "conteneurs",
                    "Conteneurs",
                    Genre.MULTIPLE,
                    [(c.id, c.numero) for c in self.dossier.conteneurs],
                )
            )
        valeurs = element.model_dump() if element else {"unite": "KG"}
        titre = "Modifier la marchandise" if element else "Ajouter une marchandise"
        self.saisir(titre, MarchandiseSaisie, champs, "marchandises", element, valeurs)


def _trajet(expedition: ExpeditionLecture) -> str:
    lieux = [lieu for lieu in (expedition.lieu_depart, expedition.lieu_arrivee) if lieu]
    return " → ".join(lieux)


def _transporteur(expedition: ExpeditionLecture) -> str:
    return expedition.transporteur.raison_sociale if expedition.transporteur else ""


class OngletTransport(Onglet):
    def afficher(self) -> None:
        d = self.dossier
        modifiable = self.peut(Permission.DOSSIERS_MODIFIER)
        expeditions = Liste(
            "Expéditions",
            [
                Colonne("Mode", lambda e: e.mode.libelle, 90),
                Colonne("Titre", lambda e: e.titre or "", 150),
                Colonne("Transporteur", _transporteur),
                Colonne("Trajet", _trajet),
                Colonne("Départ", lambda e: jour(e.depart_reel or e.depart_prevu), 100),
                Colonne(
                    "Arrivée",
                    lambda e: (
                        jour(e.arrivee_reelle)
                        or (f"{jour(e.arrivee_prevue)} (prévue)" if e.arrivee_prevue else "")
                    ),
                    150,
                ),
            ],
            "Aucune expédition pour l'instant.",
            "Ajouter une expédition",
            self._editer_expedition,
            lambda e: self.supprimer("expeditions", e, "cette expédition"),
            modifiable,
        )
        expeditions.remplir(d.expeditions)
        self.page.addWidget(expeditions, 1)
        if d.mode is Mode.AERIEN and not any(e.mode is not Mode.AERIEN for e in d.expeditions):
            self.page.addStretch(1)
            return
        conteneurs = Liste(
            "Conteneurs",
            [
                Colonne("Numéro", lambda c: c.numero, 140),
                Colonne("Type", lambda c: c.type.libelle),
                Colonne("Plomb", lambda c: c.plomb or "", 130),
                Colonne("Franchise", _franchise, 100),
                Colonne("Déchargement", lambda c: jour(c.dechargement), 120),
                Colonne("Sortie", lambda c: jour(c.sortie), 110),
                Colonne("Restitution", lambda c: jour(c.restitution), 110),
            ],
            "Aucun conteneur pour l'instant.",
            "Ajouter un conteneur",
            self._editer_conteneur,
            lambda c: self.supprimer("conteneurs", c, f"le conteneur {c.numero}"),
            modifiable,
        )
        conteneurs.remplir(d.conteneurs)
        self.page.addWidget(conteneurs, 1)

    def _editer_expedition(self, element: ExpeditionLecture | None) -> None:
        valeurs: dict[str, Any] = {"mode": self.dossier.mode}
        if element:
            valeurs = dict(element) | {"transporteur_id": reference(element.transporteur)}
        titre = "Modifier l'expédition" if element else "Ajouter une expédition"
        self.saisir(titre, ExpeditionSaisie, CHAMPS_EXPEDITION, "expeditions", element, valeurs)

    def _editer_conteneur(self, element: Any | None) -> None:
        expeditions = [
            (e.id, e.titre or _trajet(e) or e.mode.libelle)
            for e in self.dossier.expeditions
            if e.mode is not Mode.AERIEN
        ]
        champs = champs_conteneur(expeditions)
        valeurs = element.model_dump() if element else {}
        titre = "Modifier le conteneur" if element else "Ajouter un conteneur"
        self.saisir(titre, ConteneurSaisie, champs, "conteneurs", element, valeurs)


def _franchise(conteneur: Any) -> str:
    jours = conteneur.franchise_jours
    return "" if jours is None else f"{jours} jour{'s' if jours > 1 else ''}"


# Les autres modules ajoutent ici leur onglet.
ONGLETS: list[tuple[str, type[Onglet]]] = [
    ("Résumé", OngletResume),
    ("Marchandises", OngletMarchandises),
    ("Transport", OngletTransport),
]


class VueDossier(QWidget):
    retour = Signal()

    def __init__(self, contexte: Contexte, dossier: DossierLecture) -> None:
        super().__init__()
        self.contexte, self.dossier = contexte, dossier
        # Ce que chaque onglet veut retrouver après une actualisation.
        self.choix: dict[str, Any] = {}
        self.titre = texte(nom="titre")
        self.sous_titre = texte(nom="discret")
        self.boutons = QHBoxLayout()
        self.onglets = QTabWidget()
        self.onglets.setDocumentMode(True)
        entete = QHBoxLayout()
        entete.addWidget(self.titre, 1)
        entete.addLayout(self.boutons)
        page = QVBoxLayout(self)
        page.setContentsMargins(36, 18, 36, 24)
        page.setSpacing(4)
        page.addLayout(rangee(bouton("‹ Tous les dossiers", self.retour.emit, "lien"), None))
        page.addLayout(entete)
        page.addWidget(self.sous_titre)
        page.addSpacing(10)
        page.addWidget(self.onglets, 1)
        self._afficher(dossier)

    def montrer_onglet(self, nom: str) -> None:
        noms = [n for n, _ in ONGLETS]
        if nom in noms:
            self.onglets.setCurrentIndex(noms.index(nom))

    def recharger(self) -> None:
        chemin = f"/dossiers/{self.dossier.id}"
        self.contexte.executer(lambda client: client.lire(chemin, DossierLecture), self._afficher)

    def _afficher(self, dossier: DossierLecture) -> None:
        self.dossier = dossier
        self.titre.setText(dossier.numero)
        self.sous_titre.setText(
            f"{dossier.statut.libelle}, {dossier.sens.libelle.lower()} "
            f"{dossier.mode.libelle.lower()} pour {dossier.client.raison_sociale}"
        )
        while (ancienne := self.boutons.takeAt(0)) is not None:
            if element := ancienne.widget():
                element.deleteLater()
        self.boutons.addWidget(bouton("Fiche PDF", self._editer_fiche))
        if self.contexte.peut(Permission.DOSSIERS_MODIFIER):
            if dossier.statut.modifiable:
                self.boutons.addWidget(bouton("Modifier", self._modifier))
            self.boutons.addWidget(bouton("Changer le statut", self._changer_statut))

        choisi = max(0, self.onglets.currentIndex())
        self.onglets.setUpdatesEnabled(False)
        while self.onglets.count():
            ancien = self.onglets.widget(0)
            self.onglets.removeTab(0)
            if ancien:
                ancien.deleteLater()
        for nom, fabrique in ONGLETS:
            onglet = fabrique(self)
            onglet.afficher()
            self.onglets.addTab(onglet, nom)
        self.onglets.setCurrentIndex(choisi)
        self.onglets.setUpdatesEnabled(True)

    def _editer_fiche(self) -> None:
        chemin = f"/dossiers/{self.dossier.id}/fiche"
        nom = f"Dossier-{self.dossier.numero}.pdf"
        enregistrer(self, self.contexte, nom, lambda client: client.telecharger(chemin))

    def _modifier(self) -> None:
        self.contexte.executer(
            lambda client: client.lire("/agences", list[AgenceLecture]), self._saisir
        )

    def _saisir(self, agences: list[AgenceLecture]) -> None:
        d = self.dossier
        # L'agence et le sens font partie du numéro : une seule valeur est proposée.
        champs = [
            Champ("agence_id", "Agence", Genre.CHOIX, [(d.agence_id, d.agence_code)]),
            Champ("sens", "Sens", Genre.CHOIX, [(d.sens, d.sens.libelle)]),
            *champs_dossier(agences)[2:],
        ]
        valeurs = dict(d) | {
            "client_id": reference(d.client),
            "correspondant_id": reference(d.correspondant),
        }
        dialogue = Formulaire(
            self.contexte,
            "Modifier le dossier",
            DossierSaisie,
            champs,
            lambda client, donnees: client.envoyer(
                "PUT", f"/dossiers/{d.id}", DossierLecture, donnees, version=d.version
            ),
            valeurs,
            parent=self,
        )
        dialogue.reussi.connect(self._afficher)
        dialogue.open()

    def _changer_statut(self) -> None:
        d = self.dossier
        dialogue = Formulaire(
            self.contexte,
            "Changer le statut",
            ChangementStatut,
            [
                Champ("statut", "Nouveau statut", Genre.CHOIX, _choix_statut(d.statut)),
                Champ(
                    "motif",
                    "Motif",
                    Genre.LONG,
                    aide="Obligatoire pour annuler, rouvrir ou clôturer un dossier incomplet.",
                ),
            ],
            lambda client, donnees: client.envoyer(
                "POST", f"/dossiers/{d.id}/statut", DossierLecture, donnees, version=d.version
            ),
            bouton="Changer le statut",
            parent=self,
        )
        dialogue.reussi.connect(self._afficher)
        dialogue.open()


def _choix_statut(statut: StatutDossier) -> list[tuple[StatutDossier, str]]:
    return [(s, s.libelle) for s in statut.suivants]
