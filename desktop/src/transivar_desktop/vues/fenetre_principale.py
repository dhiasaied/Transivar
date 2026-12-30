"""Fenêtre principale : connexion, puis espace de travail."""

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from transivar_shared import NOM_APPLICATION
from transivar_shared.acces import Permission, Profil
from transivar_shared.echeances import CompteAlertes
from transivar_shared.extraction import CompteAnalyses
from transivar_shared.facturation import CompteFactures
from transivar_shared.risques import CompteRisques
from transivar_shared.supervision import CompteAnomalies

from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.preferences import Preferences
from transivar_desktop.noyau.surveillance import Constat, Surveillance
from transivar_desktop.noyau.synchronisation import Synchronisation
from transivar_desktop.noyau.taches import Executant
from transivar_desktop.vues.administration import VueAgences, VueAudit, VueUtilisateurs
from transivar_desktop.vues.composants import Pastille, bouton, confirmer, informer, rangee, texte
from transivar_desktop.vues.compte import VueCompte, formulaire_mot_de_passe
from transivar_desktop.vues.connexion import VueConnexion
from transivar_desktop.vues.connexion_serveur import VueConnexionServeur
from transivar_desktop.vues.dossiers import VueDossiers
from transivar_desktop.vues.echeances import VueEcheances
from transivar_desktop.vues.etat_systeme import COULEURS, VueEtatSysteme
from transivar_desktop.vues.factures import VueFactures
from transivar_desktop.vues.rapports import VueRapports
from transivar_desktop.vues.reglages_facturation import VueReglagesFacturation
from transivar_desktop.vues.reglages_lecture import VueReglagesLecture
from transivar_desktop.vues.regles import VueRegles
from transivar_desktop.vues.risques import VueRisques
from transivar_desktop.vues.supervision import CHEMIN as SUPERVISION
from transivar_desktop.vues.supervision import VueSupervision
from transivar_desktop.vues.synchronisation import Bandeau, VueSynchronisation, accorder
from transivar_desktop.vues.tableau_bord import VueTableauBord
from transivar_desktop.vues.tarif import VueTarif
from transivar_desktop.vues.tarifs_conteneurs import VueTarifsConteneurs
from transivar_desktop.vues.tiers import VueTiers
from transivar_desktop.vues.verification import VueVerifications

INTERVALLE_ALERTES = 5 * 60 * 1000

# Écrans métier, dans l'ordre du menu : titre, fabrique, permission nécessaire.
ECRANS: list[tuple[str, Callable[[Contexte], QWidget], Permission]] = [
    ("Tableau de bord", VueTableauBord, Permission.LIRE),
    ("Dossiers", VueDossiers, Permission.LIRE),
    ("Échéances", VueEcheances, Permission.LIRE),
    ("Risques de retard", VueRisques, Permission.LIRE),
    ("Données à vérifier", VueVerifications, Permission.DOCUMENTS_MODIFIER),
    ("Factures", VueFactures, Permission.LIRE),
    ("Rapports", VueRapports, Permission.LIRE),
    ("Clients et partenaires", VueTiers, Permission.LIRE),
    ("Tarifs de conteneurs", VueTarifsConteneurs, Permission.LIRE),
    ("Tarif douanier", VueTarif, Permission.LIRE),
    ("Règles douanières", VueRegles, Permission.LIRE),
    ("Utilisateurs", VueUtilisateurs, Permission.ADMINISTRER),
    ("Agences", VueAgences, Permission.ADMINISTRER),
    ("Lecture et IA", VueReglagesLecture, Permission.ADMINISTRER),
    ("Réglages de facturation", VueReglagesFacturation, Permission.ADMINISTRER),
    ("Journal d'audit", VueAudit, Permission.AUDIT_LIRE),
    ("Supervision", VueSupervision, Permission.ADMINISTRER),
    ("Synchronisation", VueSynchronisation, Permission.LIRE),
    ("Mon compte", VueCompte, Permission.LIRE),
]


class Espace(QWidget):
    """Menu et écrans de l'utilisateur connecté."""

    def __init__(
        self,
        contexte: Contexte,
        surveillance: Surveillance,
        deconnecter: Callable[[], None],
        reconnecter: Callable[[], None],
    ) -> None:
        super().__init__()
        profil = contexte.profil
        assert profil is not None  # noqa: S101
        self.ecrans = QStackedWidget()
        self.ecrans.setObjectName("contenu")
        self.groupe = QButtonGroup(self)
        self.groupe.idClicked.connect(self.ecrans.setCurrentIndex)
        self._menu = QVBoxLayout()
        self._menu.setSpacing(2)
        self.pastille = Pastille()
        self.resume = texte()

        barre = QWidget()
        barre.setObjectName("barre")
        barre.setFixedWidth(236)
        colonne = QVBoxLayout(barre)
        colonne.setContentsMargins(14, 22, 14, 16)
        marque = texte(NOM_APPLICATION, "marque")
        marque.setContentsMargins(12, 0, 0, 0)
        colonne.addWidget(marque)
        colonne.addSpacing(16)
        entrees = QWidget()
        entrees.setObjectName("menu")
        self._menu.setContentsMargins(0, 0, 0, 0)
        entrees.setLayout(self._menu)
        # Dans une petite fenêtre, le menu défile au lieu de se tasser.
        defilement = QScrollArea()
        defilement.setObjectName("menu")
        defilement.setWidgetResizable(True)
        defilement.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        defilement.setFrameShape(QFrame.Shape.NoFrame)
        defilement.setWidget(entrees)
        colonne.addWidget(defilement, 1)
        self._menu.setAlignment(Qt.AlignmentFlag.AlignTop)
        etat = rangee(self.pastille, self.resume)
        etat.setContentsMargins(12, 0, 0, 0)
        etat.setStretch(1, 1)
        colonne.addSpacing(8)
        colonne.addLayout(etat)
        colonne.addSpacing(8)
        personne = texte(profil.nom, "personne")
        personne.setContentsMargins(12, 0, 0, 0)
        role = texte(profil.role.libelle)
        role.setContentsMargins(12, 0, 0, 0)
        colonne.addWidget(personne)
        colonne.addWidget(role)
        colonne.addWidget(bouton("Se déconnecter", deconnecter))

        cadre = QHBoxLayout(self)
        cadre.setContentsMargins(0, 0, 0, 0)
        cadre.setSpacing(0)
        cadre.addWidget(barre)
        self.bandeau = Bandeau(contexte, lambda: self.aller("Synchronisation"), reconnecter)
        droite = QVBoxLayout()
        droite.setSpacing(0)
        droite.addWidget(self.bandeau)
        droite.addWidget(self.ecrans, 1)
        cadre.addLayout(droite, 1)

        for titre, fabrique, permission in ECRANS:
            if profil.peut(permission):
                self._ajouter(titre, fabrique(contexte))
        self.vue_etat = VueEtatSysteme(surveillance)
        self._ajouter("État du système", self.vue_etat)
        self.groupe.button(0).setChecked(True)
        contexte.dossier_demande.connect(self._ouvrir_dossier)
        contexte.ecran_demande.connect(self.aller)
        self._contexte = contexte
        self._rappel = QTimer(self, interval=INTERVALLE_ALERTES)
        self._rappel.timeout.connect(self.compter_alertes)
        self._rappel.start()
        self.groupe.idClicked.connect(lambda _: self.compter_alertes())
        self.compter_alertes()
        if contexte.synchronisation:
            contexte.synchronisation.etat_change.connect(self._compter_saisies)
            contexte.synchronisation.terminee.connect(self._relire)
            self._compter_saisies()
        surveillance.constat_change.connect(self._resumer)
        self._resumer(surveillance.constat)

    def _ajouter(self, titre: str, vue: QWidget) -> None:
        choix = QPushButton(titre)
        choix.setCheckable(True)
        choix.setProperty("titre", titre)
        self._menu.addWidget(choix)
        self.groupe.addButton(choix, self.ecrans.addWidget(vue))

    def aller(self, titre: str) -> QWidget | None:
        choix = next(b for b in self.groupe.buttons() if b.property("titre") == titre)
        choix.click()
        return self.ecrans.currentWidget()

    def _ouvrir_dossier(self, id_: object, onglet: str) -> None:
        vue = self.aller("Dossiers")
        if isinstance(vue, VueDossiers):
            vue.ouvrir(id_, onglet)

    def compter_alertes(self) -> None:
        """Montre dans le menu ce qui attend l'utilisateur."""

        def montrer(compte: CompteAlertes) -> None:
            self._annoter("Échéances", compte.depassees + compte.proches)

        # Un échec n'interrompt pas le travail : l'état du serveur est déjà affiché.
        self._contexte.executer(
            lambda client: client.lire("/echeances/compte", CompteAlertes), montrer, lambda _: None
        )
        self._contexte.executer(
            lambda client: client.lire("/risques/compte", CompteRisques),
            lambda compte: self._annoter("Risques de retard", compte.eleves),
            lambda _: None,
        )
        if self._contexte.peut(Permission.FACTURER):
            self._contexte.executer(
                lambda client: client.lire("/factures/compte", CompteFactures),
                lambda compte: self._annoter("Factures", compte.en_retard),
                lambda _: None,
            )
        if self._contexte.peut(Permission.ADMINISTRER):
            self._contexte.executer(
                lambda client: client.lire(f"{SUPERVISION}/compte", CompteAnomalies),
                lambda compte: self._annoter("Supervision", compte.anomalies),
                lambda _: None,
            )
        if self._contexte.peut(Permission.DOCUMENTS_MODIFIER):
            self._contexte.executer(
                lambda client: client.lire("/analyses/compte", CompteAnalyses),
                lambda compte: self._annoter("Données à vérifier", compte.a_verifier),
                lambda _: None,
            )

    def _annoter(self, titre: str, nombre: int) -> None:
        for choix in self.groupe.buttons():
            if choix.property("titre") == titre:
                choix.setText(f"{titre} ({nombre})" if nombre else titre)

    def _compter_saisies(self) -> None:
        synchro = self._contexte.synchronisation
        self._annoter("Synchronisation", len(synchro.saisies) if synchro else 0)

    def _relire(self, _: object) -> None:
        """Montre l'état du serveur après l'envoi, sans déranger une saisie en cours."""
        if QApplication.activeModalWidget() is None:
            # Même masqué, un dossier resté ouvert a pu recevoir son numéro définitif.
            for vue in self.ecrans.findChildren(VueDossiers):
                vue.relire()

    def _resumer(self, constat: Constat) -> None:
        self.pastille.colorer(COULEURS[constat.situation])
        self.resume.setText(constat.titre)


class FenetrePrincipale(QMainWindow):
    def __init__(
        self,
        preferences: Preferences,
        surveillance: Surveillance,
        executant: Executant,
        fabrique: Callable[[str], ClientApi] = ClientApi,
    ) -> None:
        super().__init__()
        self._surveillance, self._executant, self._fabrique = surveillance, executant, fabrique
        self.contexte = Contexte(fabrique(preferences.adresse_serveur), executant)
        self.synchronisation = Synchronisation(self.contexte, surveillance)
        self.contexte.session_expiree.connect(self._revenir_a_la_connexion)
        self.contexte.erreur.connect(lambda message: informer(self, message))
        self.setWindowTitle(NOM_APPLICATION)
        self.setMinimumSize(980, 620)
        self.resize(1240, 780)

        self.vue_connexion = VueConnexion(self.contexte, surveillance)
        self.vue_connexion.connecte.connect(self._accueillir)
        self.vue_connexion.adresse_demandee.connect(self._ouvrir_adresse)
        self.racine = QStackedWidget()
        self.racine.addWidget(self.vue_connexion)
        self.setCentralWidget(self.racine)
        self.espace: Espace | None = None

        self.vue_adresse = VueConnexionServeur(preferences, surveillance, executant, fabrique)
        self.vue_adresse.adresse_changee.connect(self._changer_serveur)
        self.dialogue_adresse = QDialog(self)
        self.dialogue_adresse.setWindowTitle("Adresse du serveur")
        self.dialogue_adresse.resize(620, 360)
        cadre = QVBoxLayout(self.dialogue_adresse)
        cadre.addWidget(self.vue_adresse)
        cadre.addLayout(rangee(None, bouton("Fermer", self.dialogue_adresse.accept)))

    def _ouvrir_adresse(self) -> None:
        self.dialogue_adresse.open()

    def _changer_serveur(self, adresse: str) -> None:
        self.contexte.client = self._fabrique(adresse)

    def _accueillir(self, profil: Profil) -> None:
        if not profil.doit_changer_mot_de_passe:
            self.ouvrir_espace(profil)
            return
        dialogue = formulaire_mot_de_passe(
            self.contexte, self, "Votre mot de passe est provisoire. Choisissez le vôtre."
        )
        dialogue.reussi.connect(self.ouvrir_espace)
        dialogue.rejected.connect(self.deconnecter)
        dialogue.open()

    def ouvrir_espace(self, profil: Profil) -> None:
        self.contexte.definir_profil(profil)
        self.espace = Espace(
            self.contexte, self._surveillance, self._demander_deconnexion, self._reconnecter
        )
        self.racine.addWidget(self.espace)
        self.racine.setCurrentWidget(self.espace)

    def _peut_partir(self, action: str) -> bool:
        attente = len(self.synchronisation.saisies) if self.espace else 0
        return not attente or confirmer(
            self,
            f"{accorder(attente, 'saisie')} de ce poste à envoyer ou à régler. Tout est gardé ici, "
            "chiffré, et reprendra à votre prochaine connexion.",
            action,
        )

    def _demander_deconnexion(self) -> None:
        if self._peut_partir("Se déconnecter"):
            self.deconnecter()

    def _reconnecter(self) -> None:
        self.deconnecter()
        self.vue_connexion.message.setText("Saisissez votre mot de passe pour reprendre.")

    def deconnecter(self) -> None:
        self.contexte.profil = None
        self.contexte.executer(lambda client: client.deconnecter(), lambda _: None)
        self._revenir_a_la_connexion("")

    def _revenir_a_la_connexion(self, message: str) -> None:
        for dialogue in self.findChildren(QDialog):
            if dialogue is not self.dialogue_adresse:
                dialogue.close()
        if self.espace:
            self.racine.removeWidget(self.espace)
            self.espace.deleteLater()
            self.espace = None
        self.racine.setCurrentWidget(self.vue_connexion)
        self.vue_connexion.reinitialiser(message)

    def closeEvent(self, evenement: QCloseEvent) -> None:
        if not self._peut_partir("Fermer"):
            evenement.ignore()
            return
        self._surveillance.arreter()
        self.hide()
        self._executant.terminer()
        self.contexte.client.deconnecter()
        evenement.accept()
