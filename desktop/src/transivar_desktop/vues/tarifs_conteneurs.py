"""Écran « Tarifs de conteneurs » : franchises et frais par transporteur."""

from decimal import Decimal
from typing import Annotated, Any, Self

from pydantic import Field, model_validator
from PySide6.QtWidgets import QVBoxLayout, QWidget
from transivar_shared.acces import Permission
from transivar_shared.commun import Montant, Page
from transivar_shared.dossiers import TypeConteneur
from transivar_shared.echeances import (
    NatureFrais,
    TarifConteneurLecture,
    TarifConteneurSaisie,
    Tranche,
)
from transivar_shared.tiers import GenreTiers

from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.formats import jour, quantite
from transivar_desktop.vues.composants import bouton, confirmer, rangee, texte
from transivar_desktop.vues.dossier import reference
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre
from transivar_desktop.vues.tableau import Colonne, TableauPagine
from transivar_desktop.vues.tiers import chercher_tiers

TRANCHES = 3
Duree = Annotated[int, Field(ge=1, le=365)]


class _Saisie(TarifConteneurSaisie):
    """Tarif dont les tranches sont saisies dans des champs séparés."""

    tranches: list[Tranche] = Field(default_factory=list)
    jours_1: Duree | None = None
    montant_1: Montant
    jours_2: Duree | None = None
    montant_2: Montant | None = None
    jours_3: Duree | None = None
    montant_3: Montant | None = None

    @model_validator(mode="after")
    def _verifier_tranches(self) -> Self:
        lignes: list[tuple[int | None, Decimal | None]] = [
            (self.jours_1, self.montant_1),
            (self.jours_2, self.montant_2),
            (self.jours_3, self.montant_3),
        ]
        while lignes[-1] == (None, None):
            lignes.pop()
        if any(m is None for _, m in lignes):
            raise ValueError("Chaque tranche doit avoir un montant par jour.")
        if any(j is None for j, _ in lignes[:-1]) or lignes[-1][0] is not None:
            raise ValueError(
                "Indiquez la durée de chaque tranche, sauf de la dernière : "
                "elle court jusqu'à la restitution."
            )
        return self

    def convertir(self) -> TarifConteneurSaisie:
        saisies = (
            (self.jours_1, self.montant_1),
            (self.jours_2, self.montant_2),
            (self.jours_3, self.montant_3),
        )
        tranches = [Tranche(jours=j, montant=m) for j, m in saisies if m is not None]
        valeurs = {c: getattr(self, c) for c in TarifConteneurSaisie.model_fields}
        return TarifConteneurSaisie.model_validate(valeurs | {"tranches": tranches})


CHAMPS = (
    Champ(
        "transporteur_id",
        "Transporteur",
        Genre.RECHERCHE,
        source=chercher_tiers(GenreTiers.TRANSPORTEUR),
    ),
    Champ("nature", "Frais", Genre.CHOIX, [(n, n.libelle) for n in NatureFrais]),
    Champ(
        "type_conteneur",
        "Type de conteneur",
        Genre.CHOIX,
        [(None, "Tous les types"), *((t, t.libelle) for t in TypeConteneur)],
    ),
    Champ("debut", "En vigueur depuis le", Genre.DATE),
    Champ("franchise", "Jours de franchise", Genre.NOMBRE),
    Champ("devise", "Devise", aide="Code à trois lettres : EUR, USD, TND…"),
    Champ(
        "premier_jour_compte",
        "Le premier jour compte dans la franchise",
        Genre.CASE,
        large=True,
    ),
    Champ("jours_1", "1re tranche, en jours", Genre.NOMBRE, aide="Vide : sans limite"),
    Champ("montant_1", "Montant par jour", Genre.NOMBRE),
    Champ("jours_2", "2e tranche, en jours", Genre.NOMBRE, aide="Vide : sans limite"),
    Champ("montant_2", "Montant par jour", Genre.NOMBRE),
    Champ("jours_3", "3e tranche, en jours", Genre.NOMBRE, aide="Vide : sans limite"),
    Champ("montant_3", "Montant par jour", Genre.NOMBRE),
)


def _tranches(tarif: TarifConteneurLecture) -> str:
    parties = [
        f"{t.jours} j à {quantite(t.montant)}" if t.jours else quantite(t.montant)
        for t in tarif.tranches
    ]
    return f"{', puis '.join(parties)} {tarif.devise} par jour"


class VueTarifsConteneurs(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        modifiable = contexte.peut(Permission.DOSSIERS_MODIFIER)
        self.liste = TableauPagine(
            contexte,
            [
                Colonne("Transporteur", lambda t: t.transporteur.raison_sociale),
                Colonne("Frais", lambda t: t.nature.court, 110),
                Colonne(
                    "Conteneurs",
                    lambda t: t.type_conteneur.libelle if t.type_conteneur else "Tous",
                    130,
                ),
                Colonne("Depuis le", lambda t: jour(t.debut), 105),
                Colonne("Franchise", lambda t: f"{t.franchise} j", 90, True),
                Colonne("Au-delà", _tranches, 260),
            ],
            self._charger,
            "Aucun tarif. Ajoutez celui du contrat de chaque transporteur.",
        )
        self.supprimer = bouton("Supprimer", self._supprimer, visible=modifiable)
        self.supprimer.setEnabled(False)
        self.liste.table.choisi.connect(lambda t: self.supprimer.setEnabled(t is not None))
        if modifiable:
            self.liste.table.ouvert.connect(self._editer)
        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(12)
        page.addLayout(
            rangee(
                texte("Tarifs de conteneurs", "titre"),
                self.supprimer,
                bouton("Nouveau", lambda: self._editer(None), "principal", modifiable),
            )
        )
        page.addWidget(
            texte(
                "Ils servent à calculer la date de restitution et à estimer les surestaries. "
                "La franchise saisie sur un conteneur remplace celle du tarif.",
                "discret",
            )
        )
        page.addWidget(self.liste, 1)

    def _charger(self, client: ClientApi, page: int, taille: int) -> Page[TarifConteneurLecture]:
        return client.lire(
            "/tarifs-conteneurs", Page[TarifConteneurLecture], page=page, taille=taille
        )

    def _editer(self, tarif: TarifConteneurLecture | None) -> None:
        def envoyer(client: ClientApi, donnees: _Saisie) -> TarifConteneurLecture:
            corps = donnees.convertir()
            if tarif is None:
                return client.envoyer("POST", "/tarifs-conteneurs", TarifConteneurLecture, corps)
            return client.envoyer(
                "PUT",
                f"/tarifs-conteneurs/{tarif.id}",
                TarifConteneurLecture,
                corps,
                version=tarif.version,
            )

        valeurs: dict[str, Any] = {"premier_jour_compte": True, "devise": "USD"}
        if tarif:
            valeurs = dict(tarif) | {"transporteur_id": reference(tarif.transporteur)}
            for i, tranche in enumerate(tarif.tranches[:TRANCHES], start=1):
                valeurs |= {f"jours_{i}": tranche.jours, f"montant_{i}": tranche.montant}
        dialogue = Formulaire(
            self._contexte,
            "Modifier le tarif" if tarif else "Nouveau tarif",
            _Saisie,
            CHAMPS,
            envoyer,
            valeurs,
            parent=self,
        )
        dialogue.reussi.connect(lambda _: self.liste.actualiser())
        dialogue.open()

    def _supprimer(self) -> None:
        tarif = self.liste.table.selection
        if tarif and confirmer(
            self, f"Supprimer ce tarif de {tarif.transporteur.raison_sociale} ?", "Supprimer"
        ):
            self._contexte.executer(
                lambda client: client.envoyer(
                    "DELETE", f"/tarifs-conteneurs/{tarif.id}", type(None), version=tarif.version
                ),
                lambda _: self.liste.actualiser(),
            )
