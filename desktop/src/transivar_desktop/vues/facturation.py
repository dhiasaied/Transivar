"""Onglet « Facturation » d'un dossier : frais à facturer et factures émises."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QListWidget, QVBoxLayout
from transivar_shared.acces import Permission
from transivar_shared.dossiers import StatutDossier
from transivar_shared.facturation import (
    DEVISE,
    TAUX_TVA,
    Categorie,
    FacturationDossier,
    FactureLecture,
    FactureSaisie,
    FraisLecture,
    FraisSaisie,
    calculer_totaux,
)

from transivar_desktop import theme
from transivar_desktop.noyau.contexte import message_erreur
from transivar_desktop.noyau.formats import jour, nombre, quantite
from transivar_desktop.vues.composants import bouton, informer, texte
from transivar_desktop.vues.dossier import Liste, Onglet, reference
from transivar_desktop.vues.facture import ETAT, montant, ouvrir_facture, solde
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre
from transivar_desktop.vues.tableau import Colonne, Tableau
from transivar_desktop.vues.tiers import chercher_tiers

CHAMPS_FRAIS = [
    Champ("categorie", "Nature", Genre.CHOIX, [(c, c.libelle) for c in Categorie]),
    Champ("date_frais", "Date", Genre.DATE),
    Champ("libelle", "Désignation", large=True),
    Champ("quantite", "Quantité", Genre.NOMBRE),
    Champ("prix_unitaire", f"Prix unitaire hors taxes ({DEVISE})", Genre.NOMBRE),
    Champ(
        "taux_tva",
        "TVA",
        Genre.CHOIX,
        [(t, f"{t} %") for t in TAUX_TVA],
        aide="Un débours est refacturé à l'identique : choisissez 0 %.",
    ),
    Champ("reference", "Justificatif", aide="Numéro de quittance ou de facture reçue."),
    Champ(
        "fournisseur_id",
        "Payé à",
        Genre.RECHERCHE,
        source=chercher_tiers(None),
        large=True,
    ),
]


class OngletFacturation(Onglet):
    def afficher(self) -> None:
        self._attente = texte("Chargement…", "discret")
        self.page.addWidget(self._attente)
        self.page.addStretch(1)
        chemin = f"/dossiers/{self.dossier.id}/facturation"
        self.contexte.executer(
            lambda client: client.lire(chemin, FacturationDossier),
            self._montrer,
            lambda erreur: self._attente.setText(message_erreur(erreur)),
        )

    def _montrer(self, donnees: FacturationDossier) -> None:
        self._attente.hide()
        self.page.takeAt(self.page.count() - 1)
        self.donnees = donnees
        # Des frais arrivent souvent après la clôture : seul un dossier annulé est fermé.
        actif = self.dossier.statut is not StatutDossier.ANNULE
        libres = [f for f in donnees.frais if f.facture_numero is None]
        comptable = self.contexte.peut(Permission.FACTURER)
        facturer = bouton(
            "Facturer…", self._facturer, "principal", visible=comptable and bool(libres)
        )
        self.frais = Liste(
            "Frais",
            [
                Colonne("Date", lambda f: jour(f.date_frais), 95),
                Colonne("Nature", lambda f: f.categorie.libelle, 100),
                Colonne("Désignation", lambda f: f.libelle),
                Colonne("Justificatif", lambda f: f.reference or "", 120),
                Colonne("TVA", lambda f: f"{quantite(f.taux_tva)} %", 60, True),
                Colonne(f"Montant HT ({DEVISE})", lambda f: nombre(f.montant_ht), 145, True),
                Colonne(
                    "Facture",
                    lambda f: f.facture_numero or "À facturer",
                    170,
                    couleur=lambda f: None if f.facture_numero else theme.ORANGE,
                ),
            ],
            "Aucun frais pour l'instant. Saisissez ce que vous avancez pour le client et vos "
            "honoraires.",
            "Ajouter un frais",
            self._editer,
            self._supprimer,
            actif and self.contexte.peut(Permission.FRAIS_MODIFIER),
            [facturer],
        )
        self.frais.remplir(donnees.frais)
        self.page.addWidget(self.frais, 3)
        self.page.addWidget(texte("Factures et avoirs", "section"))
        if not donnees.factures:
            self.page.addWidget(texte("Aucune facture pour l'instant.", "discret"))
            self.page.addStretch(1)
            return
        self.factures = Tableau(
            [
                Colonne("Numéro", lambda f: f.numero, 175),
                Colonne("Émission", lambda f: jour(f.date_emission), 100),
                Colonne("Échéance", lambda f: jour(f.echeance), 100),
                Colonne("Corrige", lambda f: f.origine_numero or ""),
                ETAT,
                Colonne(f"Total ({DEVISE})", lambda f: nombre(f.total), 120, True),
                Colonne("Reste dû", solde, 110, True),
            ]
        )
        self.factures.remplir(donnees.factures)
        self.factures.ouvert.connect(
            lambda f: ouvrir_facture(self.contexte, self, f.id, self.vue.recharger)
        )
        self.page.addWidget(self.factures, 2)

    def _bloque(self, frais: FraisLecture) -> bool:
        if frais.facture_numero:
            informer(
                self,
                f"Ce frais figure sur la facture {frais.facture_numero}. "
                "Pour le corriger, faites un avoir sur cette facture.",
            )
        return frais.facture_numero is not None

    def _editer(self, frais: FraisLecture | None) -> None:
        if frais and self._bloque(frais):
            return
        valeurs: dict[str, Any] = {
            "categorie": Categorie.HONORAIRES,
            "date_frais": date.today(),
            "quantite": Decimal(1),
            "taux_tva": self.donnees.taux_defaut,
        }
        if frais:
            valeurs = dict(frais) | {"fournisseur_id": reference(frais.fournisseur)}
        titre = "Modifier le frais" if frais else "Ajouter un frais"
        self.saisir(titre, FraisSaisie, CHAMPS_FRAIS, "frais", frais, valeurs)
        dialogue = self.findChildren(Formulaire)[-1]
        categorie: Any = dialogue.lignes["categorie"].element
        taux: Any = dialogue.lignes["taux_tva"].element

        def suivre() -> None:
            debours = categorie.currentData() == Categorie.DEBOURS
            # Qt ne sait pas retrouver un nombre décimal dans une liste.
            voulu = Decimal(0) if debours else self.donnees.taux_defaut
            taux.setCurrentIndex(TAUX_TVA.index(voulu))
            taux.setEnabled(not debours)

        categorie.currentIndexChanged.connect(lambda _: suivre())
        taux.setEnabled(categorie.currentData() != Categorie.DEBOURS)

    def _supprimer(self, frais: FraisLecture) -> None:
        if not self._bloque(frais):
            self.supprimer("frais", frais, f"« {frais.libelle} »")

    def _facturer(self) -> None:
        donnees = self.donnees
        if donnees.obstacles:
            informer(self, "Avant d'émettre une facture :\n\n" + "\n".join(donnees.obstacles))
            return
        libres = {f.id: f for f in donnees.frais if f.facture_numero is None}
        cle, base = uuid4(), f"/dossiers/{self.dossier.id}/factures"
        dialogue = Formulaire(
            self.contexte,
            "Émettre une facture",
            FactureSaisie,
            [
                Champ(
                    "frais",
                    "Frais à facturer",
                    Genre.MULTIPLE,
                    [(f.id, f"{f.libelle} : {nombre(f.montant_ht)} HT") for f in libres.values()],
                ),
                Champ("echeance", "À payer avant le", Genre.DATE),
                Champ(
                    "mention",
                    "Mention",
                    Genre.LONG,
                    aide="Facultative : exonération, suspension de TVA, bon de commande…",
                ),
            ],
            lambda client, saisie: client.envoyer(
                "POST", base, FactureLecture, saisie.model_copy(update={"id": cle})
            ),
            {
                "frais": list(libres),
                "echeance": date.today() + timedelta(days=donnees.delai_paiement),
            },
            "Émettre la facture",
            "Le numéro est attribué à l'émission. Une facture émise ne se modifie plus : "
            "elle se corrige par un avoir.",
            self,
        )
        apercu = texte(nom="intitule")
        page = dialogue.layout()
        assert isinstance(page, QVBoxLayout)  # noqa: S101
        page.insertWidget(page.count() - 2, apercu)
        cases = dialogue.lignes["frais"].element
        assert isinstance(cases, QListWidget)  # noqa: S101

        def calculer() -> None:
            coches = [cases.item(i) for i in range(cases.count())]
            choisis = [
                libres[c.data(Qt.ItemDataRole.UserRole)]
                for c in coches
                if c.checkState() is Qt.CheckState.Checked
            ]
            totaux = calculer_totaux(
                [(f.categorie, f.taux_tva, f.montant_ht) for f in choisis], donnees.timbre
            )
            apercu.setText(
                f"Total : {montant(totaux.total)}, dont TVA {nombre(totaux.tva)} "
                f"et timbre {nombre(totaux.timbre)}"
                if choisis
                else "Cochez au moins un frais."
            )

        cases.itemChanged.connect(lambda _: calculer())
        calculer()
        dialogue.reussi.connect(self._emise)
        dialogue.open()

    def _emise(self, facture: FactureLecture) -> None:
        vue, contexte = self.vue, self.contexte
        vue.recharger()
        # Ouverte depuis le dossier : cet onglet vient d'être remplacé.
        ouvrir_facture(contexte, vue, facture.id, vue.recharger)
