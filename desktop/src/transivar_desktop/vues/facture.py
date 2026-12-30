"""Une facture ou un avoir émis : lignes, paiements et corrections."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Self
from uuid import UUID, uuid4

from pydantic import Field, create_model, model_validator
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout, QWidget
from transivar_shared.acces import Permission
from transivar_shared.commun import Long, Saisie
from transivar_shared.facturation import (
    DEVISE,
    AnnulationPaiement,
    AvoirSaisie,
    EtatFacture,
    FactureLecture,
    LigneAvoir,
    ModePaiement,
    PaiementLecture,
    PaiementSaisie,
    Partie,
)

from transivar_desktop import theme
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.formats import jour, nombre, quantite
from transivar_desktop.vues.composants import bouton, rangee, texte
from transivar_desktop.vues.dossier import panneau
from transivar_desktop.vues.fichiers import enregistrer
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre
from transivar_desktop.vues.tableau import Colonne, Tableau

COULEURS = {
    EtatFacture.EN_RETARD: theme.ROUGE,
    EtatFacture.A_REMBOURSER: theme.ORANGE,
    EtatFacture.SOLDEE: theme.VERT,
    EtatFacture.AVOIR: theme.ENCRE_DOUCE,
}
ETAT = Colonne("État", lambda f: f.etat.libelle, 105, couleur=lambda f: COULEURS.get(f.etat))


def montant(valeur: Decimal) -> str:
    return f"{nombre(valeur)} {DEVISE}"


def solde(facture: Any) -> str:
    return "" if facture.etat is EtatFacture.AVOIR else nombre(facture.solde)


class _Avoir(Saisie):
    """Un champ ``ligne_n`` s'y ajoute pour chaque ligne encore à reprendre."""

    motif: Long
    timbre: bool = False

    @property
    def montants(self) -> list[Decimal | None]:
        return [v for nom, v in self if nom.startswith("ligne_")]

    @model_validator(mode="after")
    def _verifier(self) -> Self:
        if not self.timbre and not any(self.montants):
            raise ValueError("Indiquez au moins un montant à reprendre.")
        return self


def _texte_partie(partie: Partie) -> str:
    ville = " ".join(p for p in (partie.code_postal, partie.ville) if p)
    return ", ".join(p for p in (partie.raison_sociale, partie.adresse, ville) if p)


def _statut_paiement(paiement: PaiementLecture) -> str:
    if paiement.annule_le:
        return f"Annulé : {paiement.motif_annulation}"
    return "Remboursement" if paiement.remboursement else "Encaissement"


class DetailFacture(QDialog):
    """Se relit après chaque opération, puis prévient l'écran qui l'a ouvert."""

    change = Signal()

    def __init__(self, contexte: Contexte, facture: FactureLecture, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.contexte = contexte
        self.resize(880, 680)
        self._page = QVBoxLayout(self)
        self._page.setContentsMargins(24, 20, 24, 20)
        self._corps: QWidget | None = None
        self._montrer(facture)

    @property
    def _chemin(self) -> str:
        return f"/factures/{self.facture.id}"

    def _montrer(self, facture: FactureLecture) -> None:
        self.facture = f = facture
        self.setWindowTitle(f"{f.genre.libelle} {f.numero}")
        if self._corps:
            self._page.removeWidget(self._corps)
            self._corps.setParent(None)
            self._corps.deleteLater()
        self._corps = QWidget()
        self._page.addWidget(self._corps)
        page = QVBoxLayout(self._corps)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(10)

        avoir = f.etat is EtatFacture.AVOIR
        comptable = self.contexte.peut(Permission.FACTURER) and not avoir
        etat = texte(f.etat.libelle, "intitule")
        if couleur := COULEURS.get(f.etat):
            etat.setStyleSheet(f"color: {couleur}")
        page.addLayout(
            rangee(
                texte(f"{f.genre.libelle} {f.numero}", "constat"), etat, bouton("PDF", self._pdf)
            )
        )
        cotes = QHBoxLayout()
        cotes.setSpacing(16)
        cotes.addWidget(panneau(self._identite()), 3, Qt.AlignmentFlag.AlignTop)
        cotes.addWidget(panneau(self._totaux()), 2, Qt.AlignmentFlag.AlignTop)
        page.addLayout(cotes)

        page.addWidget(texte("Lignes", "section"))
        self.lignes = Tableau(
            [
                Colonne("Désignation", lambda x: x.libelle),
                Colonne("Nature", lambda x: x.categorie.libelle, 105),
                Colonne("Quantité", lambda x: quantite(x.quantite), 85, True),
                Colonne("Prix unitaire", lambda x: nombre(x.prix_unitaire), 110, True),
                Colonne("TVA", lambda x: f"{quantite(x.taux_tva)} %", 65, True),
                Colonne("Montant HT", lambda x: nombre(x.montant_ht), 115, True),
            ]
        )
        self.lignes.remplir(f.lignes)
        page.addWidget(self.lignes, 3)
        if not avoir:
            self._paiements(page, comptable)
        page.addLayout(
            rangee(
                None,
                bouton("Faire un avoir", self._crediter, visible=comptable and self._a_reprendre()),
                bouton(
                    "Enregistrer un remboursement",
                    lambda: self._payer(True),
                    visible=comptable and f.solde < 0,
                ),
                bouton(
                    "Enregistrer un paiement",
                    lambda: self._payer(False),
                    "principal",
                    visible=comptable and f.solde > 0,
                ),
                bouton("Fermer", self.accept),
            )
        )

    def _identite(self) -> list[tuple[str, str]]:
        f = self.facture
        lignes = [
            ("Client", _texte_partie(f.destinataire)),
            ("Dossier", f.dossier_numero),
            ("Émission", f"{jour(f.date_emission)}, par {f.auteur}"),
        ]
        if f.echeance:
            lignes.append(("Échéance", jour(f.echeance)))
        if f.origine_numero:
            lignes.append(("Facture corrigée", f.origine_numero))
        for libelle, valeur in (("Motif", f.motif), ("Mention", f.mention)):
            if valeur:
                lignes.append((libelle, valeur))
        if f.avoirs:
            lignes.append(
                ("Avoirs", "\n".join(f"{a.numero} : {nombre(a.total)}" for a in f.avoirs))
            )
        return lignes

    def _totaux(self) -> list[tuple[str, str]]:
        t = self.facture.totaux
        lignes = [("Débours", nombre(t.debours)), ("Honoraires HT", nombre(t.honoraires))]
        lignes += [(f"TVA {quantite(x.taux)} %", nombre(x.montant)) for x in t.taxes]
        lignes += [("Timbre", nombre(t.timbre)), ("Total", montant(t.total))]
        if self.facture.etat is not EtatFacture.AVOIR:
            lignes.append(("Reste dû", montant(self.facture.solde)))
        return lignes

    def _paiements(self, page: QVBoxLayout, comptable: bool) -> None:
        annuler = bouton("Annuler ce paiement", self._annuler_paiement, visible=comptable)
        annuler.setEnabled(False)
        page.addLayout(rangee(texte("Paiements", "section"), annuler))
        paiements = self.facture.paiements
        if not paiements:
            page.addWidget(texte("Aucun paiement pour l'instant.", "discret"))
        self.paiements = Tableau(
            [
                Colonne("Date", lambda p: jour(p.date_paiement), 100),
                Colonne("Mode", lambda p: p.mode.libelle, 140),
                Colonne("Référence", lambda p: p.reference or "", 130),
                Colonne(
                    "Sens",
                    _statut_paiement,
                    couleur=lambda p: theme.ENCRE_DOUCE if p.annule_le else None,
                ),
                Colonne("Saisi par", lambda p: p.auteur, 120),
                Colonne(f"Montant ({DEVISE})", lambda p: nombre(p.montant), 125, True),
            ]
        )
        self.paiements.remplir(paiements)
        self.paiements.setVisible(bool(paiements))
        self.paiements.choisi.connect(
            lambda p: annuler.setEnabled(p is not None and p.annule_le is None)
        )
        page.addWidget(self.paiements, 2)

    def _a_reprendre(self) -> bool:
        f = self.facture
        timbre = f.totaux.timbre > 0 and not f.timbre_repris
        return timbre or any(ligne.reste_ht for ligne in f.lignes)

    def _pdf(self) -> None:
        chemin = f"{self._chemin}/pdf"
        nom = f"{self.facture.numero}.pdf"
        enregistrer(self, self.contexte, nom, lambda client: client.telecharger(chemin))

    def _relire(self, facture: FactureLecture) -> None:
        self._montrer(facture)
        self.change.emit()

    def _ouvrir(self, dialogue: Formulaire) -> None:
        dialogue.reussi.connect(self._relire)
        dialogue.open()

    def _payer(self, remboursement: bool) -> None:
        # Un seul identifiant par formulaire : un second essai ne compte pas deux fois.
        base, cle = f"{self._chemin}/paiements", uuid4()
        fixes = {"id": cle, "remboursement": remboursement}
        reste = abs(self.facture.solde)
        titre = "Enregistrer un remboursement" if remboursement else "Enregistrer un paiement"
        self._ouvrir(
            Formulaire(
                self.contexte,
                titre,
                PaiementSaisie,
                [
                    Champ("montant", f"Montant ({DEVISE})", Genre.NOMBRE),
                    Champ("date_paiement", "Date", Genre.DATE),
                    Champ("mode", "Mode", Genre.CHOIX, [(m, m.libelle) for m in ModePaiement]),
                    Champ(
                        "reference",
                        "Référence",
                        aide="Numéro du chèque, du virement ou du certificat de retenue.",
                    ),
                ],
                lambda client, donnees: client.envoyer(
                    "POST", base, FactureLecture, donnees.model_copy(update=fixes)
                ),
                {"montant": reste, "date_paiement": date.today()},
                introduction=f"{self.facture.numero} : reste {montant(reste)}.",
                parent=self,
            )
        )

    def _annuler_paiement(self) -> None:
        paiement: PaiementLecture | None = self.paiements.selection
        if paiement is None:
            return
        chemin = f"{self._chemin}/paiements/{paiement.id}/annuler"
        self._ouvrir(
            Formulaire(
                self.contexte,
                "Annuler ce paiement",
                AnnulationPaiement,
                [Champ("motif", "Motif", Genre.LONG, aide="Le paiement reste visible, annulé.")],
                lambda client, donnees: client.envoyer(
                    "POST", chemin, FactureLecture, donnees, version=paiement.version
                ),
                bouton="Annuler le paiement",
                parent=self,
            )
        )

    def _crediter(self) -> None:
        f = self.facture
        restantes = [ligne for ligne in f.lignes if ligne.reste_ht]
        plafonds: dict[str, Any] = {
            f"ligne_{i}": (
                Annotated[
                    Decimal | None,
                    Field(ge=0, le=ligne.reste_ht, max_digits=14, decimal_places=3),
                ],
                None,
            )
            for i, ligne in enumerate(restantes)
        }
        champs = [
            Champ(
                f"ligne_{i}",
                f"{ligne.libelle} (HT)",
                Genre.NOMBRE,
                aide=f"Au plus {nombre(ligne.reste_ht)}",
            )
            for i, ligne in enumerate(restantes)
        ]
        valeurs: dict[str, Any] = {f"ligne_{i}": x.reste_ht for i, x in enumerate(restantes)}
        if f.totaux.timbre and not f.timbre_repris:
            aide = "Sinon le client doit encore le timbre. À décider avec votre comptable."
            champs.append(
                Champ("timbre", "Reprendre le droit de timbre", Genre.CASE, aide=aide, large=True)
            )
        champs.append(Champ("motif", "Motif", Genre.LONG, aide="Il figure sur l'avoir."))
        cle, base = uuid4(), f"{self._chemin}/avoirs"

        def envoyer(client: Any, donnees: _Avoir) -> FactureLecture:
            corps = composer_avoir(cle, donnees, [x.id for x in restantes])
            client.envoyer("POST", base, FactureLecture, corps)
            relue: FactureLecture = client.lire(self._chemin, FactureLecture)
            return relue

        self._ouvrir(
            Formulaire(
                self.contexte,
                f"Avoir sur la facture {f.numero}",
                create_model("_AvoirLignes", __base__=_Avoir, **plafonds),
                champs,
                envoyer,
                valeurs,
                "Émettre l'avoir",
                "Videz les lignes à ne pas reprendre. La TVA suit. Un avoir émis est définitif.",
                parent=self,
            )
        )


def composer_avoir(cle: UUID, donnees: _Avoir, lignes: list[UUID]) -> AvoirSaisie:
    return AvoirSaisie(
        id=cle,
        motif=donnees.motif,
        timbre=donnees.timbre,
        lignes=[
            LigneAvoir(ligne_id=id_, montant_ht=m)
            for id_, m in zip(lignes, donnees.montants, strict=True)
            if m
        ],
    )


def ouvrir_facture(
    contexte: Contexte, parent: QWidget, id_: UUID, apres: Any = lambda: None
) -> None:
    def montrer(facture: FactureLecture) -> None:
        dialogue = DetailFacture(contexte, facture, parent)
        dialogue.change.connect(apres)
        dialogue.open()

    contexte.executer(lambda client: client.lire(f"/factures/{id_}", FactureLecture), montrer)
