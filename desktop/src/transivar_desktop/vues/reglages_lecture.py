"""Réglages de la lecture des documents et de l'IA, réservés aux administrateurs."""

from decimal import Decimal

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget
from transivar_shared.extraction import ModeleIA, ReglageLecture, ReglageSaisie

from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.formats import nombre, quantite
from transivar_desktop.vues.composants import bouton, informer, rangee, texte
from transivar_desktop.vues.dossier import panneau
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre

CHEMIN = "/administration/extraction"
LANGUES = {"fra": "français", "eng": "anglais", "ara": "arabe"}
MILLION = Decimal(1_000_000)
AVERTISSEMENT = (
    "Activer l'IA envoie le texte des documents, et l'image des pages mal lues, à la société "
    "Anthropic, hors de Tunisie. Faites d'abord valider ce transfert de données par votre "
    "conseil juridique (loi 2004-63, INPDP) et informez vos clients. Sans IA, les documents "
    "sont lus sur votre serveur par des règles locales."
)


def _prix(modele: ModeleIA) -> str:
    entree, sortie = (quantite(p) for p in modele.prix)
    return f"{modele.libelle} ({entree} $ et {sortie} $ par million de jetons)"


def _cout(reglage: ReglageLecture) -> str:
    entree, sortie = reglage.modele.prix
    total = (reglage.jetons_entree * entree + reglage.jetons_sortie * sortie) / MILLION
    return f"environ {nombre(total, 2)} $ au tarif du modèle choisi"


class VueReglagesLecture(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self.reglage: ReglageLecture | None = None
        self.modifier = bouton("Modifier les réglages", self._editer, "principal")
        self.essayer = bouton("Essayer la clé", self._essayer)
        self.modifier.setEnabled(False)
        self.essayer.setEnabled(False)
        self._contenu = QVBoxLayout()
        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.setSpacing(14)
        page.addLayout(rangee(texte("Lecture et IA", "titre"), self.essayer, self.modifier))
        page.addLayout(self._contenu)
        page.addWidget(texte(AVERTISSEMENT, "discret"))
        page.addStretch(1)
        contexte.executer(lambda client: client.lire(CHEMIN, ReglageLecture), self._montrer)

    def _montrer(self, reglage: ReglageLecture) -> None:
        self.reglage = reglage
        self.modifier.setEnabled(True)
        self.essayer.setEnabled(reglage.cle_presente)
        while element := self._contenu.takeAt(0):
            if ancien := element.widget():
                ancien.deleteLater()
        langues = ", ".join(LANGUES.get(code, code) for code in reglage.langues_ocr)
        self._contenu.addWidget(
            panneau(
                [
                    (
                        "Lecture des fichiers",
                        "Dès leur dépôt" if reglage.automatique else "Sur demande",
                    ),
                    (
                        "Documents scannés",
                        langues.capitalize() or "Aucune langue installée sur le serveur",
                    ),
                    (
                        "Intelligence artificielle",
                        "Activée" if reglage.ia_active else "Désactivée : règles locales seules",
                    ),
                    ("Modèle", _prix(reglage.modele)),
                    ("Clé", "Enregistrée et chiffrée" if reglage.cle_presente else "Absente"),
                    (
                        "Envois ce mois-ci",
                        f"{reglage.envoyes} document{'s' if reglage.envoyes > 1 else ''} "
                        f"sur {reglage.plafond} permis",
                    ),
                    ("Coût du mois", _cout(reglage)),
                ]
            ),
            0,
            Qt.AlignmentFlag.AlignTop,
        )

    def _editer(self) -> None:
        reglage = self.reglage
        if reglage is None:
            return
        aide_cle = "Laissez vide pour garder la clé." if reglage.cle_presente else ""
        champs = [
            Champ("automatique", "Lire chaque fichier dès son dépôt", Genre.CASE, large=True),
            Champ("ia_active", "Utiliser l'IA de Claude", Genre.CASE, large=True),
            Champ(
                "transfert_autorise",
                "L'envoi des documents à Anthropic est autorisé",
                Genre.CASE,
                aide="À confirmer avec votre conseil juridique avant d'activer l'IA.",
                large=True,
            ),
            Champ("modele", "Modèle", Genre.CHOIX, [(m, _prix(m)) for m in ModeleIA], large=True),
            Champ("cle", "Clé du service", Genre.SECRET, aide=aide_cle),
            Champ("plafond", "Documents envoyés par mois, au plus", Genre.NOMBRE),
        ]
        if reglage.cle_presente:
            champs.append(Champ("effacer_cle", "Effacer la clé enregistrée", Genre.CASE))
        dialogue = Formulaire(
            self._contexte,
            "Lecture et IA",
            ReglageSaisie,
            champs,
            lambda client, donnees: client.envoyer(
                "PUT", CHEMIN, ReglageLecture, donnees, version=reglage.version
            ),
            reglage.model_dump(),
            introduction=AVERTISSEMENT,
            parent=self,
        )
        dialogue.reussi.connect(self._montrer)
        dialogue.open()

    def _essayer(self) -> None:
        self._contexte.executer(
            lambda client: client.envoyer("POST", f"{CHEMIN}/essai", type(None)),
            lambda _: informer(self, "La clé et le modèle sont acceptés."),
        )
