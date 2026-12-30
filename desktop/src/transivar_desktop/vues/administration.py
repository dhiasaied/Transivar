"""Écrans réservés aux administrateurs : utilisateurs, agences et journal d'audit."""

from typing import Any

from PySide6.QtWidgets import QComboBox, QVBoxLayout, QWidget
from transivar_shared.acces import (
    AgenceLecture,
    AgenceSaisie,
    AuditLecture,
    MotDePasseProvisoire,
    Role,
    UtilisateurLecture,
    UtilisateurSaisie,
    VerificationAudit,
)
from transivar_shared.commun import Page

from transivar_desktop import theme
from transivar_desktop.noyau.client_api import ClientApi
from transivar_desktop.noyau.contexte import Contexte
from transivar_desktop.noyau.formats import moment
from transivar_desktop.vues.composants import bouton, confirmer, informer, rangee, texte
from transivar_desktop.vues.formulaire import Champ, Formulaire, Genre
from transivar_desktop.vues.tableau import Colonne, TableauPagine

ACTIONS = {
    "creation": "Création",
    "modification": "Modification",
    "suppression": "Suppression",
    "connexion": "Connexion",
    "connexion_refusee": "Connexion refusée",
    "deconnexion": "Déconnexion",
    "session_revoquee": "Session révoquée",
    "import": "Import",
    "calcul": "Calcul des droits",
    "validation_calcul": "Validation du calcul",
    "publication": "Publication",
    "export": "Édition d'un rapport",
    "telechargement": "Téléchargement",
    "consultation": "Consultation d'une page",
    "envoi_ia": "Envoi à l'IA",
    "validation_lecture": "Vérification de données lues",
    "fusion": "Fusion de saisies",
    "conflit_resolu": "Conflit réglé",
    "copie_locale": "Copie sur un poste",
    "agences_autorisees": "Agences autorisées",
    "demande_copie": "Demande de copie complète",
}


class VueUtilisateurs(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self.liste = TableauPagine(
            contexte,
            [
                Colonne("Nom", lambda u: u.nom),
                Colonne("Adresse électronique", lambda u: u.email),
                Colonne("Rôle", lambda u: u.role.libelle, 150),
                Colonne(
                    "Compte",
                    lambda u: "Actif" if u.actif else "Désactivé",
                    100,
                    couleur=lambda u: None if u.actif else theme.ROUGE,
                ),
                Colonne("Dernière connexion", lambda u: moment(u.derniere_connexion), 160),
            ],
            lambda client, page, taille: client.lire(
                "/utilisateurs", Page[UtilisateurLecture], page=page, taille=taille
            ),
            "Aucun utilisateur.",
        )
        self.reinitialiser = bouton("Nouveau mot de passe provisoire", self._reinitialiser)
        self.reinitialiser.setEnabled(False)
        self.liste.table.choisi.connect(lambda u: self.reinitialiser.setEnabled(u is not None))
        self.liste.table.ouvert.connect(self._editer)
        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.addLayout(
            rangee(
                texte("Utilisateurs", "titre"),
                self.reinitialiser,
                bouton("Nouvel utilisateur", lambda: self._editer(None), "principal"),
            )
        )
        page.addWidget(self.liste, 1)

    def _editer(self, utilisateur: UtilisateurLecture | None) -> None:
        self._contexte.executer(
            lambda client: client.lire("/agences", list[AgenceLecture]),
            lambda agences: self._ouvrir(utilisateur, agences),
        )

    def _ouvrir(self, utilisateur: UtilisateurLecture | None, agences: list[AgenceLecture]) -> None:
        champs = [
            Champ("nom", "Nom"),
            Champ("email", "Adresse électronique"),
            Champ("role", "Rôle", Genre.CHOIX, [(r, r.libelle) for r in Role]),
            Champ(
                "agences",
                "Agences",
                Genre.MULTIPLE,
                [(a.id, f"{a.code}, {a.nom}") for a in agences],
                aide="Un administrateur voit toutes les agences.",
            ),
            Champ("actif", "Compte actif", Genre.CASE),
        ]

        def envoyer(client: ClientApi, donnees: UtilisateurSaisie) -> Any:
            if utilisateur is None:
                return client.envoyer("POST", "/utilisateurs", MotDePasseProvisoire, donnees)
            return client.envoyer(
                "PUT",
                f"/utilisateurs/{utilisateur.id}",
                UtilisateurLecture,
                donnees,
                version=utilisateur.version,
            )

        dialogue = Formulaire(
            self._contexte,
            "Modifier l'utilisateur" if utilisateur else "Nouvel utilisateur",
            UtilisateurSaisie,
            champs,
            envoyer,
            utilisateur.model_dump() if utilisateur else {"role": Role.AGENT, "actif": True},
            parent=self,
        )
        dialogue.reussi.connect(self._apres)
        dialogue.open()

    def _apres(self, resultat: Any) -> None:
        self.liste.actualiser()
        if isinstance(resultat, MotDePasseProvisoire):
            informer(
                self,
                f"Mot de passe provisoire de {resultat.utilisateur.nom} :\n\n"
                f"{resultat.mot_de_passe}\n\n"
                "Transmettez-le maintenant : il ne sera plus affiché. "
                "Il devra être changé à la première connexion.",
            )

    def _reinitialiser(self) -> None:
        utilisateur = self.liste.table.selection
        if utilisateur and confirmer(
            self,
            f"Créer un nouveau mot de passe provisoire pour {utilisateur.nom} ? "
            "Ses sessions seront fermées et sa double authentification désactivée.",
            "Créer",
        ):
            chemin = f"/utilisateurs/{utilisateur.id}/reinitialiser"
            self._contexte.executer(
                lambda client: client.envoyer("POST", chemin, MotDePasseProvisoire), self._apres
            )


class VueAgences(QWidget):
    CHAMPS = (Champ("code", "Code"), Champ("nom", "Nom"), Champ("ville", "Ville"))

    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte

        def charger(client: ClientApi, page: int, taille: int) -> Page[AgenceLecture]:
            agences = client.lire("/agences", list[AgenceLecture])
            return Page(elements=agences, total=len(agences), page=1, taille=max(1, len(agences)))

        self.liste = TableauPagine(
            contexte,
            [
                Colonne("Code", lambda a: a.code, 120),
                Colonne("Nom", lambda a: a.nom),
                Colonne("Ville", lambda a: a.ville),
            ],
            charger,
            "Aucune agence.",
        )
        self.liste.table.ouvert.connect(self._editer)
        self.supprimer = bouton("Supprimer", self._supprimer)
        self.supprimer.setEnabled(False)
        self.liste.table.choisi.connect(lambda a: self.supprimer.setEnabled(a is not None))
        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.addLayout(
            rangee(
                texte("Agences", "titre"),
                self.supprimer,
                bouton("Nouvelle agence", lambda: self._editer(None), "principal"),
            )
        )
        page.addWidget(self.liste, 1)

    def _editer(self, agence: AgenceLecture | None) -> None:
        def envoyer(client: ClientApi, donnees: AgenceSaisie) -> AgenceLecture:
            if agence is None:
                return client.envoyer("POST", "/agences", AgenceLecture, donnees)
            return client.envoyer(
                "PUT", f"/agences/{agence.id}", AgenceLecture, donnees, version=agence.version
            )

        dialogue = Formulaire(
            self._contexte,
            "Modifier l'agence" if agence else "Nouvelle agence",
            AgenceSaisie,
            self.CHAMPS,
            envoyer,
            agence.model_dump() if agence else {},
            parent=self,
        )
        dialogue.reussi.connect(lambda _: self.liste.actualiser())
        dialogue.open()

    def _supprimer(self) -> None:
        agence = self.liste.table.selection
        if agence and confirmer(self, f"Supprimer l'agence {agence.nom} ?", "Supprimer"):
            chemin = f"/agences/{agence.id}"
            self._contexte.executer(
                lambda client: client.envoyer("DELETE", chemin, type(None), version=agence.version),
                lambda _: self.liste.actualiser(),
            )


def _decrire(ligne: AuditLecture) -> str:
    avant = ligne.avant or {}
    apres = {c: v for c, v in (ligne.apres or {}).items() if c != "id"}
    if ligne.action in ("modification", "suppression", "agences_autorisees"):
        return "; ".join(f"{c} : {avant.get(c, 'vide') or 'vide'} → {v}" for c, v in apres.items())
    return "; ".join(f"{c} : {v}" for c, v in apres.items())


class VueAudit(QWidget):
    def __init__(self, contexte: Contexte) -> None:
        super().__init__()
        self._contexte = contexte
        self.action = QComboBox()
        self.action.setAccessibleName("Type d'action")
        self.action.addItem("Toutes les actions", None)
        for code, libelle in ACTIONS.items():
            self.action.addItem(libelle, code)
        self.resultat = texte()
        self.resultat.hide()
        self.liste = TableauPagine(
            contexte,
            [
                Colonne("Date", lambda a: moment(a.date), 135),
                Colonne("Auteur", lambda a: a.auteur, 150),
                Colonne("Action", lambda a: ACTIONS.get(a.action, a.action), 150),
                Colonne("Élément", lambda a: a.objet_type.replace("_", " "), 130),
                Colonne("Détail", _decrire),
                Colonne("Poste", lambda a: a.poste or "", 120),
            ],
            self._charger,
            "Aucune opération pour ce filtre.",
        )
        self.liste.table.ouvert.connect(
            lambda a: informer(self, _decrire(a).replace("; ", "\n") or "Aucun détail.")
        )
        self.action.currentIndexChanged.connect(lambda _: self.liste.actualiser(1))
        page = QVBoxLayout(self)
        page.setContentsMargins(36, 30, 36, 24)
        page.addLayout(
            rangee(
                texte("Journal d'audit", "titre"),
                self.action,
                bouton("Vérifier l'intégrité", self._verifier),
            )
        )
        page.addWidget(self.resultat)
        page.addWidget(self.liste, 1)

    def _charger(self, client: ClientApi, page: int, taille: int) -> Page[AuditLecture]:
        return client.lire(
            "/audit", Page[AuditLecture], page=page, taille=taille, action=self.action.currentData()
        )

    def _verifier(self) -> None:
        def recevoir(verification: VerificationAudit) -> None:
            if verification.integre:
                message = f"Journal intact : {verification.lignes} lignes contrôlées."
            else:
                message = f"Altération détectée à la ligne {verification.premiere_anomalie}."
            self.resultat.setObjectName("succes" if verification.integre else "erreur")
            self.resultat.style().polish(self.resultat)
            self.resultat.setText(message)
            self.resultat.show()

        self._contexte.executer(
            lambda client: client.lire("/audit/verification", VerificationAudit), recevoir
        )
