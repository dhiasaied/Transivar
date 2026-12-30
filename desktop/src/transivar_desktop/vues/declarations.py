"""Onglets « Déclarations » et « Étapes » d'un dossier."""

from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from typing import Any, cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox
from transivar_shared.acces import Permission
from transivar_shared.commun import Saisie
from transivar_shared.declarations import (
    CalculLecture,
    ChangementDeclaration,
    Couloir,
    DeclarationLecture,
    DeclarationSaisie,
    EtapeFaite,
    EtapeLecture,
    LigneSaisie,
    StatutDeclaration,
    TypeDeclaration,
    ValidationCalcul,
)
from transivar_shared.regles import JeuLecture

from transivar_desktop import theme
from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.formats import jour, moment, nombre, quantite
from transivar_desktop.vues.composants import bouton, confirmer, informer, rangee, texte
from transivar_desktop.vues.dossier import Onglet
from transivar_desktop.vues.fichiers import enregistrer
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre
from transivar_desktop.vues.tableau import Colonne, Tableau

BROUILLON = StatutDeclaration.BROUILLON
CHAMPS_TAUX = (
    Champ("taux_dd", "Droit de douane (%)", Genre.NOMBRE),
    Champ("taux_dc", "Droit de consommation (%)", Genre.NOMBRE),
    Champ("taux_tva", "TVA (%)", Genre.NOMBRE),
    Champ("fodec", "Soumis au FODEC", Genre.CASE),
    Champ("avance", "Soumis à l'avance sur impôt", Genre.CASE),
)


def _taux(valeur: Decimal | None) -> str:
    return "À saisir" if valeur is None else f"{quantite(valeur)} %"


def _manque(valeur: Decimal | None) -> str | None:
    return theme.ROUGE if valeur is None else None


def _nom(declaration: DeclarationLecture) -> str:
    numero = declaration.numero or "sans numéro"
    return f"{declaration.type.value.upper()} {numero}, {declaration.statut.libelle.lower()}"


class OngletDeclarations(Onglet):
    def afficher(self) -> None:
        self._attente = texte("Chargement…", "discret")
        self.page.addWidget(self._attente)
        self.page.addStretch(1)
        chemin = self._chemin()

        def charger(client: ClientApi) -> tuple[list[DeclarationLecture], JeuLecture | None]:
            return (
                client.lire(chemin, list[DeclarationLecture]),
                client.lire("/regles/applicables", cast(Any, JeuLecture | None)),
            )

        self.contexte.executer(charger, lambda resultat: self._montrer(*resultat))

    def _chemin(self) -> str:
        return f"/dossiers/{self.dossier.id}/declarations"

    def _montrer(self, declarations: list[DeclarationLecture], jeu: JeuLecture | None) -> None:
        self._attente.hide()
        self.page.takeAt(self.page.count() - 1)
        regimes = jeu.contenu.regimes if jeu else []
        self._regimes = [(r.code, r.libelle) for r in regimes if r.sens is self.dossier.sens]
        self.modifiable = self.peut(Permission.DECLARATIONS_MODIFIER)
        nouvelle = bouton("Nouvelle déclaration", self._creer, visible=self.modifiable)
        self.page.addSpacing(10)
        if not declarations:
            self.page.addLayout(rangee(texte("Déclarations", "section"), nouvelle))
            self.page.addWidget(texte("Aucune déclaration pour l'instant.", "discret"))
            self.page.addStretch(1)
            return
        choisie = self.vue.choix.get("declaration")
        self.declaration = next((d for d in declarations if d.id == choisie), declarations[-1])
        d = self.declaration
        selection = QComboBox()
        selection.setAccessibleName("Déclaration")
        for declaration in declarations:
            selection.addItem(_nom(declaration), declaration.id)
        selection.setCurrentIndex(declarations.index(d))
        selection.currentIndexChanged.connect(lambda _: self._choisir(selection.currentData()))

        brouillon = self.modifiable and d.statut is BROUILLON
        avancer = bool(d.statut.suivants) and self.modifiable
        self.page.addLayout(
            rangee(
                selection,
                None,
                bouton("Historique", self._historique),
                bouton("Détail PDF", self._editer_detail, visible=bool(d.calculs)),
                bouton("Modifier", self._modifier, visible=brouillon),
                bouton("Changer le statut", self._avancer, visible=avancer),
                nouvelle,
            )
        )
        self.page.addWidget(texte(self._resumer(), "discret"))
        self._lignes(brouillon)
        self._calcul(brouillon)

    def _resumer(self) -> str:
        d = self.declaration
        parties = [
            dict(self._regimes).get(d.regime, d.regime),
            f"bureau {d.bureau}" if d.bureau else "bureau à préciser",
            f"règles au {jour(d.date_reference)}",
            f"1 {self.dossier.devise} = {quantite_longue(d.taux_change)} TND",
            f"frais ajoutés {nombre(d.fret + d.assurance + d.autres_frais)} TND",
        ]
        if d.couloir:
            parties.append(f"couloir {d.couloir.libelle.lower()}")
        return ", ".join(parties)

    def _lignes(self, brouillon: bool) -> None:
        d = self.declaration
        reprendre = bouton(
            "Reprendre les marchandises",
            lambda: self._agir("reprendre"),
            visible=brouillon and d.a_reprendre,
        )
        self.page.addSpacing(8)
        self.page.addLayout(rangee(texte("Articles déclarés", "section"), reprendre))
        if d.a_reprendre:
            self.page.addWidget(
                texte("Les marchandises du dossier ont changé depuis leur reprise.", "alerte")
            )
        self.articles = Tableau(
            [
                Colonne("Désignation", lambda li: li.designation),
                Colonne("Code NGP", lambda li: li.code_ngp or "À saisir", 110),
                Colonne("Origine", lambda li: li.origine or "", 70),
                Colonne(f"Valeur ({self.dossier.devise})", lambda li: nombre(li.valeur), 120, True),
                Colonne(
                    "Droit",
                    lambda li: _taux(li.taux_dd),
                    85,
                    True,
                    couleur=lambda li: _manque(li.taux_dd),
                ),
                Colonne("Conso.", lambda li: _taux(li.taux_dc), 80, True),
                Colonne(
                    "TVA",
                    lambda li: _taux(li.taux_tva),
                    80,
                    True,
                    couleur=lambda li: _manque(li.taux_tva),
                ),
                Colonne("FODEC", lambda li: "Oui" if li.fodec else "Non", 70),
            ]
        )
        self.articles.remplir(d.lignes)
        if brouillon:
            self.articles.ouvert.connect(self._modifier_taux)
            self.page.addWidget(
                texte("Double-cliquez un article pour changer ses taux.", "discret")
            )
        self.page.addWidget(self.articles, 2)

    def _calcul(self, brouillon: bool) -> None:
        calculs = self.declaration.calculs
        dernier = calculs[0] if calculs else None
        valider = brouillon and dernier and not dernier.perime and not dernier.valide_le
        self.page.addSpacing(8)
        self.page.addLayout(
            rangee(
                texte("Droits et taxes, en dinars", "section"),
                bouton("Calculer", lambda: self._agir("calculer"), visible=brouillon),
                bouton("Valider le calcul", self._valider, "principal", bool(valider)),
            )
        )
        if dernier is None:
            self.page.addWidget(texte("Aucun calcul pour l'instant.", "discret"))
            self.page.addStretch(1)
            return
        self.page.addWidget(self._etat_calcul(dernier))
        for avertissement in dernier.resultat.avertissements:
            self.page.addWidget(texte(avertissement, "alerte"))
        resultat = dernier.resultat
        colonnes = [
            Colonne("Article", lambda li: li[0]),
            Colonne("Valeur en douane", lambda li: nombre(li[1]), 135, True),
        ]
        for i, taxe in enumerate(resultat.taxes):
            if taxe.montant:
                colonnes.append(_colonne_taxe(i, taxe.code))
        colonnes.append(Colonne("Total", lambda li: nombre(li[3]), 120, True))
        lignes = [(li.designation, li.valeur_douane, li.taxes, li.total) for li in resultat.lignes]
        total = ("Total", resultat.valeur_douane, resultat.taxes, resultat.total)
        self.montants = Tableau(colonnes)
        self.montants.remplir([*lignes, total] if len(lignes) > 1 else lignes)
        self.page.addWidget(self.montants, 2)
        somme = texte(f"À payer : {nombre(resultat.total)} TND", "intitule")
        somme.setWordWrap(False)
        self.page.addWidget(somme, 0, Qt.AlignmentFlag.AlignRight)

    def _etat_calcul(self, calcul: CalculLecture) -> Any:
        origine = (
            f"Calcul n° {calcul.numero} du {moment(calcul.calcule_le)}, "
            f"règles version {calcul.regles_numero}"
        )
        if calcul.valide_le and not calcul.perime:
            return texte(f"{origine}. Validé par {calcul.valide_par}.", "succes")
        if calcul.perime:
            return texte(f"{origine}. Les données ont changé : relancez le calcul.", "alerte")
        return texte(f"{origine}. À contrôler puis à valider.", "discret")

    def _choisir(self, id_: Any) -> None:
        self.vue.choix["declaration"] = id_
        self.vue.recharger()

    def _recevoir(self, declaration: DeclarationLecture) -> None:
        self._choisir(declaration.id)

    def _envoyer(
        self, client: ClientApi, methode: str, suite: str, corps: Saisie | None, **autres: Any
    ) -> DeclarationLecture:
        d = self.declaration
        return client.envoyer(
            methode,
            f"{self._chemin()}/{d.id}{suite}",
            DeclarationLecture,
            corps,
            version=d.version,
            **autres,
        )

    def _agir(self, action: str, corps: Saisie | None = None) -> None:
        self.contexte.executer(
            lambda client: self._envoyer(client, "POST", f"/{action}", corps), self._recevoir
        )

    def _formulaire(
        self,
        titre: str,
        modele: type[Saisie],
        champs: Sequence[Champ],
        envoyer: Callable[[ClientApi, Any], DeclarationLecture],
        valeurs: dict[str, Any],
        introduction: str = "",
    ) -> None:
        dialogue = Formulaire(
            self.contexte,
            titre,
            modele,
            champs,
            envoyer,
            valeurs,
            introduction=introduction,
            parent=self,
        )
        dialogue.reussi.connect(self._recevoir)
        dialogue.open()

    def _champs(self) -> list[Champ]:
        return [
            Champ("type", "Type", Genre.CHOIX, [(t, t.libelle) for t in TypeDeclaration]),
            Champ("regime", "Régime", Genre.CHOIX, self._regimes),
            Champ("bureau", "Bureau de douane"),
            Champ("date_reference", "Date des règles et des taux", Genre.DATE),
            Champ("taux_change", f"Taux de change, 1 {self.dossier.devise} en TND", Genre.NOMBRE),
            Champ("fret", "Fret, en TND", Genre.NOMBRE, aide="S'il n'est pas dans le prix"),
            Champ("assurance", "Assurance, en TND", Genre.NOMBRE),
            Champ("autres_frais", "Autres frais, en TND", Genre.NOMBRE),
            Champ("observations", "Observations", Genre.LONG),
        ]

    def _creer(self) -> None:
        chemin = self._chemin()
        valeurs: dict[str, Any] = {"date_reference": date.today()}
        if self.dossier.devise == "TND":
            valeurs["taux_change"] = Decimal(1)
        self._formulaire(
            "Nouvelle déclaration",
            DeclarationSaisie,
            self._champs(),
            lambda client, donnees: client.envoyer("POST", chemin, DeclarationLecture, donnees),
            valeurs,
            "Les marchandises du dossier seront reprises avec les taux du tarif.",
        )

    def _modifier(self) -> None:
        self._formulaire(
            "Modifier la déclaration",
            DeclarationSaisie,
            self._champs(),
            lambda client, donnees: self._envoyer(client, "PUT", "", donnees),
            dict(self.declaration),
        )

    def _modifier_taux(self, ligne: Any) -> None:
        self._formulaire(
            "Taux de l'article",
            LigneSaisie,
            CHAMPS_TAUX,
            lambda client, donnees: self._envoyer(
                client, "PUT", f"/lignes/{ligne.id}", donnees, version_ligne=ligne.version
            ),
            dict(ligne),
            f"{ligne.designation}, {ligne.code_ngp or 'code NGP à saisir dans le dossier'}",
        )

    def _valider(self) -> None:
        calcul = self.declaration.calculs[0]
        incertaines = calcul.resultat.regles_a_verifier
        question = f"Valider le calcul de {nombre(calcul.resultat.total)} TND ?"
        if incertaines:
            question += (
                "\n\nCes règles n'ont pas été vérifiées auprès d'une source officielle. "
                "En validant, vous confirmez leur montant :\n"
                + "\n".join(f"• {libelle}" for libelle in incertaines)
            )
        if confirmer(self, question, "Valider"):
            demande = ValidationCalcul(calcul=calcul.numero, regles_acceptees=bool(incertaines))
            self._agir("valider", demande)

    def _avancer(self) -> None:
        d = self.declaration
        depot = StatutDeclaration.DEPOSEE in d.statut.suivants
        suivants = [(s, s.libelle) for s in d.statut.suivants]
        champs = [
            Champ("statut", "Nouveau statut", Genre.CHOIX, suivants),
            Champ("date_effet", "Date", Genre.DATE),
            Champ("numero", "Numéro de la déclaration"),
            Champ(
                "couloir",
                "Couloir",
                Genre.CHOIX,
                [(None, "Non précisé"), *((c, c.libelle) for c in Couloir)],
            ),
            Champ(
                "motif",
                "Motif",
                Genre.LONG,
                aide="Nécessaire pour un litige, une annulation ou un dépôt sans toutes les pièces",
            ),
        ]
        self._formulaire(
            "Changer le statut",
            ChangementDeclaration,
            champs,
            lambda client, donnees: self._envoyer(client, "POST", "/statut", donnees),
            {"date_effet": date.today(), "numero": d.numero, "couloir": d.couloir},
            "Après le dépôt, la déclaration ne pourra plus être modifiée." if depot else "",
        )

    def _editer_detail(self) -> None:
        chemin = f"{self._chemin()}/{self.declaration.id}/detail"
        nom = f"Droits-et-taxes-{self.dossier.numero}.pdf"
        enregistrer(self, self.contexte, nom, lambda client: client.telecharger(chemin))

    def _historique(self) -> None:
        lignes = [
            f"{jour(h.date_effet)} : {h.statut.libelle}, par {h.auteur}"
            + (f"\n    {h.motif}" if h.motif else "")
            for h in self.declaration.historique
        ]
        informer(self, "\n".join(lignes))


def _colonne_taxe(rang: int, code: str) -> Colonne:
    titre = code.replace("_", " ").capitalize() if len(code) > 5 else code
    return Colonne(titre, lambda li: nombre(li[2][rang].montant), 118, True)


def quantite_longue(valeur: Decimal) -> str:
    """Taux de change : jusqu'à six décimales, sans zéros inutiles."""
    entier = nombre(valeur, 6)
    return entier.rstrip("0").rstrip(",")


class OngletEtapes(Onglet):
    def afficher(self) -> None:
        self.modifiable = self.peut(Permission.MARCHANDISES_MODIFIER)
        self.marquer = bouton("Marquer comme faite", self._marquer, visible=self.modifiable)
        self.annuler = bouton("Annuler l'étape", self._annuler, visible=self.modifiable)
        self.bilan = texte(nom="discret")
        self.table = Tableau(
            [
                Colonne("Étape", lambda e: e.libelle),
                Colonne(
                    "État",
                    lambda e: "Faite" if e.faite else "À faire",
                    100,
                    couleur=lambda e: theme.VERT if e.faite else None,
                ),
                Colonne("Date", lambda e: jour(e.fait_le), 110),
                Colonne("Mise à jour", lambda e: e.auteur or e.suivi, 240),
            ]
        )
        self.table.choisi.connect(self._selectionner)
        if self.modifiable:
            self.table.ouvert.connect(lambda _: self._marquer())
        self._selectionner(None)
        self.page.addSpacing(10)
        titre = texte("Étapes du dédouanement", "section")
        self.page.addLayout(rangee(titre, self.annuler, self.marquer))
        self.page.addWidget(self.bilan)
        self.page.addWidget(self.table, 1)
        self.contexte.executer(
            lambda client: client.lire(self._chemin(), list[EtapeLecture]), self._montrer
        )

    def _chemin(self) -> str:
        return f"/dossiers/{self.dossier.id}/etapes"

    def _montrer(self, etapes: list[EtapeLecture]) -> None:
        faites = sum(e.faite for e in etapes)
        self.bilan.setText(f"{faites} sur {len(etapes)} terminées")
        self.table.remplir(etapes)

    def _selectionner(self, etape: EtapeLecture | None) -> None:
        manuelle = etape is not None and etape.manuelle
        self.marquer.setEnabled(manuelle)
        self.annuler.setEnabled(manuelle and etape is not None and etape.faite)

    def _marquer(self) -> None:
        etape = self.table.selection
        if not etape or not etape.manuelle:
            return
        dialogue = Formulaire(
            self.contexte,
            "Marquer comme faite",
            EtapeFaite,
            [Champ("fait_le", "Faite le", Genre.DATE)],
            lambda client, donnees: client.envoyer(
                "PUT", f"{self._chemin()}/{etape.code}", list[EtapeLecture], donnees
            ),
            {"fait_le": etape.fait_le or date.today()},
            introduction=etape.libelle,
            parent=self,
        )
        dialogue.reussi.connect(lambda _: self.vue.recharger())
        dialogue.open()

    def _annuler(self) -> None:
        etape = self.table.selection
        if etape and confirmer(self, f"Annuler l'étape « {etape.libelle} » ?", "Annuler l'étape"):
            self.contexte.executer(
                lambda client: client.envoyer(
                    "DELETE", f"{self._chemin()}/{etape.code}", list[EtapeLecture]
                ),
                lambda _: self.vue.recharger(),
            )
