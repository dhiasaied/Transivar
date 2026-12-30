"""Copie locale chiffrée : dossiers récents, tiers et saisies à envoyer.

``contenu`` garde ce que le serveur a envoyé, ``affiche`` y ajoute les saisies en attente.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import UUID

import sqlcipher3
from transivar_shared.acces import AgenceLecture, Profil
from transivar_shared.commun import normaliser
from transivar_shared.documents import FORMATS
from transivar_shared.dossiers import StatutDossier
from transivar_shared.regles import JeuLecture
from transivar_shared.synchronisation import (
    Action,
    ChampEnConflit,
    Changements,
    EtatOperation,
    Objet,
    Operation,
    ResultatOperation,
)
from transivar_shared.tiers import TiersLecture

from transivar_desktop.noyau.client_api import SessionExpiree
from transivar_desktop.noyau.protection import ProtectionIndisponible, proteger, rendre

journal = logging.getLogger("transivar.copie")

STRUCTURE = """
CREATE TABLE IF NOT EXISTS reglage (nom TEXT PRIMARY KEY, valeur TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS element (
    genre TEXT NOT NULL,
    id TEXT NOT NULL,
    contenu TEXT,
    affiche TEXT,
    recherche TEXT NOT NULL DEFAULT '',
    ordre TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (genre, id)
);
CREATE INDEX IF NOT EXISTS ix_element_ordre ON element (genre, ordre);
CREATE TABLE IF NOT EXISTS operation (
    rang INTEGER PRIMARY KEY AUTOINCREMENT,
    cle TEXT NOT NULL UNIQUE,
    objet TEXT NOT NULL,
    id TEXT NOT NULL,
    dossier_id TEXT,
    contenu TEXT NOT NULL,
    libelle TEXT NOT NULL,
    etat TEXT NOT NULL DEFAULT 'attente',
    message TEXT NOT NULL DEFAULT '',
    conflits TEXT NOT NULL DEFAULT '[]',
    essais INTEGER NOT NULL DEFAULT 0,
    nom_fichier TEXT,
    fichier BLOB
);
"""
LISTES = {
    Objet.MARCHANDISE: "marchandises",
    Objet.EXPEDITION: "expeditions",
    Objet.CONTENEUR: "conteneurs",
}
# Champ saisi, puis champ affiché avec le nom du tiers.
TIERS_CITES = {
    "client_id": "client",
    "correspondant_id": "correspondant",
    "transporteur_id": "transporteur",
}
ESSAIS_CONNEXION = 5
JOURS_CLOTURES = 30
MASQUE = "•••• "


@dataclass(frozen=True)
class Saisie:
    """Une saisie en attente, avec ce que l'écran doit en montrer."""

    operation: Operation
    libelle: str
    etat: str
    message: str = ""
    conflits: Sequence[ChampEnConflit] = ()
    essais: int = 0
    nom_fichier: str | None = None
    # Autre saisie qui doit partir d'abord.
    bloquee: bool = False


@dataclass
class Bilan:
    """Résultat d'une synchronisation, à montrer à l'utilisateur."""

    envoyees: int = 0
    fusionnees: int = 0
    # Référence provisoire et numéro définitif.
    numeros: list[tuple[str, str]] = field(default_factory=list)


def reference_provisoire(id_: UUID | str) -> str:
    return f"Provisoire-{UUID(str(id_)).hex[:6].upper()}"


def _hacher(mot_de_passe: str, sel: bytes) -> bytes:
    return hashlib.scrypt(
        mot_de_passe.encode(), salt=sel, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024
    )


def dossier_du_serveur(racine: Path, adresse: str) -> Path:
    return racine / "copies" / hashlib.sha256(adresse.encode()).hexdigest()[:16]


class CopieLocale:
    def __init__(self, fichier: Path) -> None:
        self.fichier = fichier
        self.verrou = RLock()
        self._ouverte = True
        fichier.parent.mkdir(parents=True, exist_ok=True)
        fichier_cle = fichier.with_suffix(".cle")
        if fichier_cle.exists():
            cle = rendre(fichier_cle.read_bytes())
        else:
            cle = secrets.token_bytes(32)
            fichier_cle.write_bytes(proteger(cle))
        self._base = sqlcipher3.connect(str(fichier), check_same_thread=False, timeout=10)
        try:
            self._base.execute(f"PRAGMA key = \"x'{cle.hex()}'\"")
            self._base.execute("PRAGMA temp_store = MEMORY")
            self._base.executescript(STRUCTURE)
        except sqlcipher3.DatabaseError:
            self._base.close()
            raise
        self._base.row_factory = sqlcipher3.Row

    @classmethod
    def ouvrir(cls, dossier: Path, utilisateur_id: UUID) -> "CopieLocale":
        """Ouvre la copie d'un utilisateur ; une copie illisible est mise de côté."""
        fichier = dossier / f"{utilisateur_id}.db"
        try:
            return cls(fichier)
        except (ProtectionIndisponible, sqlcipher3.DatabaseError):
            if not fichier.exists():
                raise
            journal.exception("copie locale illisible, mise de côté : %s", fichier)
            suffixe = f"{datetime.now():.%Y%m%d%H%M%S}.illisible"
            for ancien in (fichier, fichier.with_suffix(".cle")):
                if ancien.exists():
                    ancien.rename(ancien.with_name(ancien.name + suffixe))
            return cls(fichier)

    @classmethod
    def chercher(cls, dossier: Path, email: str) -> "CopieLocale | None":
        """Retrouve la copie d'un utilisateur sans interroger le serveur."""
        for fichier in sorted(dossier.glob("*.db")):
            try:
                copie = cls(fichier)
            except (ProtectionIndisponible, sqlcipher3.DatabaseError):
                journal.exception("copie locale illisible : %s", fichier)
                continue
            profil = copie.profil
            if profil and profil.email.casefold() == email.casefold():
                return copie
            copie.fermer()
        return None

    def fermer(self) -> None:
        with self.verrou:
            self._ouverte = False
            self._base.close()

    def _exiger_ouverte(self) -> None:
        if not self._ouverte:
            # L'utilisateur s'est déconnecté pendant ce travail.
            raise SessionExpiree("Connectez-vous pour continuer.")

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        with self.verrou:
            self._exiger_ouverte()
            if self._base.in_transaction:
                # Étape d'une transaction plus large, qui validera ou annulera l'ensemble.
                yield
            else:
                with self._base:
                    self._base.execute("BEGIN IMMEDIATE")
                    yield

    def _un(self, requete: str, *valeurs: Any) -> Any:
        with self.verrou:
            self._exiger_ouverte()
            return self._base.execute(requete, valeurs).fetchone()

    def _tous(self, requete: str, *valeurs: Any) -> list[Any]:
        with self.verrou:
            self._exiger_ouverte()
            return list(self._base.execute(requete, valeurs))

    # Réglages et compte

    def lire(self, nom: str) -> str | None:
        ligne = self._un("SELECT valeur FROM reglage WHERE nom = ?", nom)
        return ligne["valeur"] if ligne else None

    def noter(self, **valeurs: str | None) -> None:
        with self._transaction():
            for nom, valeur in valeurs.items():
                if valeur is None:
                    self._base.execute("DELETE FROM reglage WHERE nom = ?", (nom,))
                else:
                    self._base.execute(
                        "INSERT OR REPLACE INTO reglage (nom, valeur) VALUES (?, ?)", (nom, valeur)
                    )

    @property
    def profil(self) -> Profil | None:
        contenu = self.lire("profil")
        return Profil.model_validate_json(contenu) if contenu else None

    def retenir_compte(self, profil: Profil, mot_de_passe: str) -> None:
        sel = secrets.token_bytes(16)
        self.noter(
            profil=profil.model_dump_json(),
            sel=base64.b64encode(sel).decode(),
            empreinte=base64.b64encode(_hacher(mot_de_passe, sel)).decode(),
            echecs="0",
        )

    @property
    def bloquee(self) -> bool:
        return int(self.lire("echecs") or 0) >= ESSAIS_CONNEXION

    def verifier(self, mot_de_passe: str) -> bool:
        sel, empreinte = self.lire("sel"), self.lire("empreinte")
        if self.bloquee or not sel or not empreinte:
            return False
        # Compté avant le calcul : fermer l'application n'annule pas l'essai.
        self.noter(echecs=str(int(self.lire("echecs") or 0) + 1))
        essai = _hacher(mot_de_passe, base64.b64decode(sel))
        juste = hmac.compare_digest(essai, base64.b64decode(empreinte))
        if juste:
            self.noter(echecs="0")
        return juste

    @property
    def synchronisee_le(self) -> datetime | None:
        valeur = self.lire("synchronisee_le")
        return datetime.fromisoformat(valeur) if valeur else None

    @property
    def utilisable(self) -> bool:
        """Complète et assez récente pour travailler sans le serveur."""
        derniere, jours = self.synchronisee_le, int(self.lire("jours") or 0)
        if derniere is None:
            return False
        age = datetime.now(UTC) - derniere
        # Un âge négatif trahit une horloge reculée.
        return timedelta(minutes=-5) <= age <= timedelta(days=jours)

    # Réception

    def recevoir(self, lot: Changements) -> None:
        with self._transaction():
            if lot.repartir:
                self._base.execute("UPDATE element SET contenu = NULL")
                self.noter(synchronisee_le=None)
            for paquet in lot.dossiers:
                self._garder("dossier", str(paquet.dossier.id), paquet.model_dump_json())
            for tiers in lot.tiers:
                self._garder("tiers", str(tiers.id), _masquer(tiers).model_dump_json())
            self._base.executemany(
                "UPDATE element SET contenu = NULL WHERE id = ?", [(str(i),) for i in lot.supprimes]
            )
            for id_ in lot.supprimes:
                self._oublier_envoyees(str(id_))
            if lot.repartir:
                agences = [a.model_dump(mode="json") for a in lot.agences]
                self.noter(
                    agences=json.dumps(agences),
                    regles=lot.regles.model_dump_json() if lot.regles else None,
                )
                for ligne in self._tous("SELECT genre, id FROM element WHERE contenu IS NULL"):
                    self._afficher(ligne["genre"], ligne["id"])
            for id_ in lot.supprimes:
                for genre in ("dossier", "tiers"):
                    self._afficher(genre, str(id_))
            self.noter(perimetre=lot.perimetre, repere=str(lot.repere), jours=str(lot.jours))

    def terminer(self) -> None:
        """Marque la copie comme complète et retire ce qui n'est plus récent."""
        limite = (datetime.now(UTC) - timedelta(days=JOURS_CLOTURES)).isoformat()
        with self._transaction():
            # Toutes les saisies : les fiches qu'elles citent viennent peut-être d'arriver.
            touches = self._tous("SELECT DISTINCT objet, id, dossier_id FROM operation")
            self._base.execute("DELETE FROM operation WHERE etat = 'envoyee'")
            for ligne in touches:
                self._afficher_cible(ligne)
            self._base.execute(
                "DELETE FROM element WHERE genre = 'dossier' "
                "AND contenu ->> '$.dossier.statut' IN ('cloture', 'annule') "
                "AND contenu ->> '$.dossier.modifie_le' < ?",
                (limite,),
            )
            self.noter(synchronisee_le=datetime.now(UTC).isoformat())

    def retenir(self, chemin: str, resultat: Any) -> None:
        """Met à jour la copie avec ce que l'utilisateur vient de lire en ligne."""
        morceaux = chemin.strip("/").split("/")
        if morceaux[0] == "tiers":
            lus = getattr(resultat, "elements", [resultat])
            with self._transaction():
                for tiers in lus:
                    if isinstance(tiers, TiersLecture):
                        self._garder("tiers", str(tiers.id), _masquer(tiers).model_dump_json())
        elif morceaux[0] == "dossiers" and len(morceaux) == 2:
            self._completer(morceaux[1], "dossier", resultat.model_dump(mode="json"))
        elif morceaux[0] == "dossiers" and len(morceaux) == 3 and morceaux[2] in PARTIES:
            partie = (
                [e.model_dump(mode="json") for e in resultat]
                if isinstance(resultat, list)
                else resultat.model_dump(mode="json")
            )
            self._completer(morceaux[1], morceaux[2], partie)

    def _completer(self, id_: str, partie: str, valeur: Any) -> None:
        with self._transaction():
            ligne = self._un("SELECT contenu FROM element WHERE genre = 'dossier' AND id = ?", id_)
            paquet = json.loads(ligne["contenu"]) if ligne and ligne["contenu"] else {}
            if partie != "dossier" and not paquet:
                return
            paquet[partie] = valeur
            self._garder("dossier", id_, json.dumps(paquet))

    def _garder(self, genre: str, id_: str, contenu: str) -> None:
        self._base.execute(
            "INSERT INTO element (genre, id, contenu) VALUES (?, ?, ?) "
            "ON CONFLICT (genre, id) DO UPDATE SET contenu = excluded.contenu",
            (genre, id_, contenu),
        )
        # Le serveur vient de renvoyer l'élément : les saisies déjà reçues y figurent.
        self._oublier_envoyees(id_)
        self._afficher(genre, id_)

    def _oublier_envoyees(self, id_: str) -> None:
        self._base.execute(
            "DELETE FROM operation WHERE etat = 'envoyee' AND (id = ? OR dossier_id = ?)",
            (id_, id_),
        )

    # Affichage : contenu du serveur et saisies en attente

    def _afficher_cible(self, ligne: Any) -> None:
        if ligne["objet"] == Objet.TIERS:
            self._afficher("tiers", ligne["id"])
        else:
            self._afficher("dossier", ligne["dossier_id"] or ligne["id"])

    def _afficher(self, genre: str, id_: str) -> None:
        ligne = self._un("SELECT contenu FROM element WHERE genre = ? AND id = ?", genre, id_)
        contenu = json.loads(ligne["contenu"]) if ligne and ligne["contenu"] else None
        saisies = [
            Operation.model_validate_json(o["contenu"])
            for o in self._tous(
                "SELECT contenu FROM operation WHERE etat <> 'refus' AND (id = ? OR dossier_id = ?)"
                " ORDER BY rang",
                id_,
                id_,
            )
        ]
        if genre == "tiers":
            for operation in saisies:
                contenu = _superposer_tiers(contenu, operation)
        else:
            for operation in saisies:
                contenu = self._superposer_dossier(contenu, operation)
        if contenu is None:
            self._base.execute("DELETE FROM element WHERE genre = ? AND id = ?", (genre, id_))
            return
        if genre == "tiers":
            recherche = ordre = normaliser(contenu["raison_sociale"])
            autres = ("ville", "contact_nom", "matricule_fiscal")
            recherche += " " + normaliser(" ".join(contenu[c] or "" for c in autres))
        else:
            d = contenu["dossier"]
            ordre = d["cree_le"]
            mots = [d["numero"], d["client"]["raison_sociale"], d["reference_client"]]
            mots += [c["numero"] for c in d["conteneurs"]] + [e["titre"] for e in d["expeditions"]]
            recherche = normaliser(" ".join(m for m in mots if m))
        self._base.execute(
            "INSERT INTO element (genre, id, affiche, recherche, ordre) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (genre, id) DO UPDATE SET affiche = excluded.affiche, "
            "recherche = excluded.recherche, ordre = excluded.ordre",
            (genre, id_, json.dumps(contenu), recherche, ordre),
        )

    def _citer(self, id_: str | None) -> dict[str, Any] | None:
        if not id_:
            return None
        tiers = self.element("tiers", id_)
        if tiers is None:
            return {"id": id_, "raison_sociale": "Fiche non copiée", "pays": "??"}
        return {c: tiers[c] for c in ("id", "raison_sociale", "pays")}

    def _affichables(self, valeurs: dict[str, Any]) -> dict[str, Any]:
        return {
            TIERS_CITES.get(champ, champ): self._citer(v) if champ in TIERS_CITES else v
            for champ, v in valeurs.items()
        }

    def _superposer_dossier(
        self, paquet: dict[str, Any] | None, operation: Operation
    ) -> dict[str, Any] | None:
        valeurs = self._affichables(operation.valeurs)
        moment = operation.fait_le.isoformat()
        entite = {"id": str(operation.id), "version": 0, "modifie_le": moment}
        if operation.objet is Objet.DOSSIER:
            if paquet is None and operation.action is Action.CREER:
                return self._dossier_provisoire(entite, valeurs, moment)
            if paquet and operation.action is Action.MODIFIER:
                paquet["dossier"] |= valeurs
            return paquet
        if paquet is None:
            return None
        dossier = paquet["dossier"]
        if operation.objet is Objet.NOTE:
            note = {"date": moment, "auteur": self._auteur(), "texte": valeurs["texte"]}
            dossier["evenements"].insert(0, note)
        elif operation.objet is Objet.DOCUMENT:
            self._superposer_document(paquet, entite | valeurs, operation)
        else:
            liste = dossier[LISTES[operation.objet]]
            present = next((e for e in liste if e["id"] == entite["id"]), None)
            if operation.action is Action.CREER and present is None:
                liste.append(entite | valeurs)
            elif operation.action is Action.MODIFIER and present:
                present |= valeurs
        return paquet

    def _auteur(self) -> str:
        profil = self.profil
        return profil.nom if profil else ""

    def _dossier_provisoire(
        self, entite: dict[str, Any], valeurs: dict[str, Any], moment: str
    ) -> dict[str, Any]:
        codes = {str(a.id): a.code for a in self.agences}
        regles = self.regles
        exigences = regles.contenu.exigences if regles else []
        return {
            "dossier": entite
            | {
                "numero": reference_provisoire(entite["id"]),
                "agence_code": codes.get(valeurs["agence_id"], ""),
                "statut": StatutDossier.OUVERT.value,
                "cree_le": moment,
                "marchandises": [],
                "expeditions": [],
                "conteneurs": [],
                "evenements": [],
            }
            | valeurs,
            "documents": {
                "documents": [],
                "regles_id": None,
                "provisoire": True,
                "pieces": [
                    {
                        "code": e.code,
                        "libelle": e.libelle,
                        "obligatoire": False,
                        "avant_depot": e.avant_depot,
                        "fournie": False,
                        "expiree": False,
                        "source": None,
                        "a_verifier": False,
                    }
                    for e in exigences
                ],
            },
            "declarations": [],
            "etapes": [],
            "echeances": [],
        }

    def _superposer_document(
        self, paquet: dict[str, Any], document: dict[str, Any], operation: Operation
    ) -> None:
        etat = paquet.get("documents")
        ligne = self._un(
            "SELECT nom_fichier, length(fichier) AS taille FROM operation WHERE cle = ?",
            str(operation.cle),
        )
        if etat is None or any(d["id"] == document["id"] for d in etat["documents"]):
            return
        nom = ligne["nom_fichier"]
        piece = next((p for p in etat["pieces"] if p["code"] == document["type"]), None)
        libelle = document["libelle"] or (piece["libelle"] if piece else document["type"])
        version = {
            "numero": 1,
            "nom_fichier": nom,
            "mime": FORMATS.get(Path(nom).suffix.lower().lstrip("."), ""),
            "taille": ligne["taille"],
            "sha256": "",
            "auteur": self._auteur(),
            "depose_le": document["modifie_le"],
        }
        etat["documents"].append(document | {"libelle": libelle, "versions": [version]})
        if piece:
            piece["fournie"] = True

    # Lecture

    @property
    def agences(self) -> list[AgenceLecture]:
        return [AgenceLecture.model_validate(a) for a in json.loads(self.lire("agences") or "[]")]

    @property
    def regles(self) -> JeuLecture | None:
        contenu = self.lire("regles")
        return JeuLecture.model_validate_json(contenu) if contenu else None

    def element(self, genre: str, id_: UUID | str) -> dict[str, Any] | None:
        ligne = self._un(
            "SELECT affiche FROM element WHERE genre = ? AND id = ? AND affiche IS NOT NULL",
            genre,
            str(id_),
        )
        return json.loads(ligne["affiche"]) if ligne else None

    def chercher_elements(
        self, genre: str, q: str, egalites: dict[str, Any], page: int, taille: int
    ) -> tuple[list[dict[str, Any]], int]:
        """``egalites`` associe un chemin JSON à la valeur attendue."""
        conditions, valeurs = ["genre = ?", "affiche IS NOT NULL"], [genre]
        for mot in normaliser(q).split():
            conditions.append("instr(recherche, ?) > 0")
            valeurs.append(mot)
        for chemin, valeur in egalites.items():
            conditions.append("affiche ->> ? = ?")
            valeurs += [chemin, valeur]
        ou = " AND ".join(conditions)
        sens = "DESC" if genre == "dossier" else "ASC"
        total = self._un(f"SELECT count(*) AS n FROM element WHERE {ou}", *valeurs)["n"]  # noqa: S608
        lignes = self._tous(
            f"SELECT affiche FROM element WHERE {ou} ORDER BY ordre {sens}, id LIMIT ? OFFSET ?",  # noqa: S608
            *valeurs,
            taille,
            (page - 1) * taille,
        )
        return [json.loads(ligne["affiche"]) for ligne in lignes], total

    # Saisies en attente

    def ajouter(
        self, operation: Operation, libelle: str, fichier: tuple[str, bytes] | None = None
    ) -> None:
        nom, octets = fichier or (None, None)
        with self._transaction():
            self._base.execute(
                "INSERT INTO operation (cle, objet, id, dossier_id, contenu, libelle, nom_fichier,"
                " fichier) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(operation.cle),
                    operation.objet.value,
                    str(operation.id),
                    str(operation.dossier_id) if operation.dossier_id else None,
                    operation.model_dump_json(),
                    libelle,
                    nom,
                    octets,
                ),
            )
            self._rafraichir(operation)

    def modifier(self, operation: Operation, libelle: str) -> None:
        """Ajoute une modification, ou complète la saisie du même élément si rien n'est parti."""
        with self._transaction():
            ligne = self._un(
                "SELECT cle, contenu, etat, essais FROM operation WHERE id = ? AND objet = ?"
                " AND etat <> 'envoyee' ORDER BY rang DESC LIMIT 1",
                str(operation.id),
                operation.objet.value,
            )
            if ligne is None or ligne["etat"] != "attente" or ligne["essais"]:
                self.ajouter(operation, libelle)
                return
            precedente = Operation.model_validate_json(ligne["contenu"])
            precedente.valeurs |= operation.valeurs
            if precedente.action is Action.MODIFIER:
                precedente.base = operation.base | precedente.base
                for champ, depart in list(precedente.base.items()):
                    if precedente.valeurs[champ] == depart:
                        del precedente.valeurs[champ], precedente.base[champ]
            if precedente.valeurs:
                self._remplacer(precedente)
            else:
                self._base.execute("DELETE FROM operation WHERE cle = ?", (ligne["cle"],))
            self._rafraichir(precedente)

    def _remplacer(self, operation: Operation) -> None:
        self._base.execute(
            "UPDATE operation SET contenu = ? WHERE cle = ?",
            (operation.model_dump_json(), str(operation.cle)),
        )

    def _rafraichir(self, operation: Operation) -> None:
        if operation.objet is Objet.TIERS:
            self._afficher("tiers", str(operation.id))
        else:
            self._afficher("dossier", str(operation.dossier_id or operation.id))

    def saisies(self) -> list[Saisie]:
        """Dans l'ordre d'envoi, avec celles qui en attendent une autre."""
        resultat = []
        # Une création arrêtée retient tout ce qui la cite ; une modification, le même élément.
        creations: set[str] = set()
        modifications: set[str] = set()
        for ligne in self._tous(
            "SELECT contenu, libelle, etat, message, conflits, essais, nom_fichier FROM operation"
            " WHERE etat <> 'envoyee' ORDER BY rang"
        ):
            operation = Operation.model_validate_json(ligne["contenu"])
            id_ = str(operation.id)
            cites = {id_, str(operation.dossier_id)}
            for valeur in operation.valeurs.values():
                cites |= {str(v) for v in (valeur if isinstance(valeur, list) else [valeur])}
            bloquee = bool(cites & creations) or id_ in modifications
            if bloquee or ligne["etat"] != "attente":
                creation = operation.action is Action.CREER
                (creations if creation else modifications).add(id_)
            resultat.append(
                Saisie(
                    operation,
                    ligne["libelle"],
                    ligne["etat"],
                    ligne["message"],
                    [ChampEnConflit.model_validate(c) for c in json.loads(ligne["conflits"])],
                    ligne["essais"],
                    ligne["nom_fichier"],
                    bloquee and ligne["etat"] == "attente",
                )
            )
        return resultat

    def suivante(self) -> Saisie | None:
        """Prochaine saisie à envoyer ; elle ne sera plus complétée."""
        with self._transaction():
            prete = next((s for s in self.saisies() if s.etat == "attente" and not s.bloquee), None)
            if prete:
                self._base.execute(
                    "UPDATE operation SET essais = essais + 1 WHERE cle = ?",
                    (str(prete.operation.cle),),
                )
            return prete

    def fichier_de(self, cle: UUID) -> tuple[str, bytes] | None:
        ligne = self._un("SELECT nom_fichier, fichier FROM operation WHERE cle = ?", str(cle))
        return (ligne["nom_fichier"], ligne["fichier"]) if ligne and ligne["fichier"] else None

    def fichier_du_document(self, document_id: str) -> bytes | None:
        ligne = self._un("SELECT fichier FROM operation WHERE id = ?", document_id)
        return ligne["fichier"] if ligne else None

    def enregistrer_resultat(self, operation: Operation, resultat: ResultatOperation) -> None:
        with self._transaction():
            if resultat.etat is EtatOperation.CONFLIT:
                self._base.execute(
                    "UPDATE operation SET etat = 'conflit', conflits = ? WHERE cle = ?",
                    (
                        json.dumps([c.model_dump(mode="json") for c in resultat.conflits]),
                        str(operation.cle),
                    ),
                )
                return
            self._base.execute(
                "UPDATE operation SET etat = 'envoyee' WHERE cle = ?", (str(operation.cle),)
            )
            # Les saisies suivantes du même élément partent de la version obtenue.
            for ligne in self._tous(
                "SELECT contenu FROM operation WHERE id = ? AND etat = 'attente'",
                str(operation.id),
            ):
                suivante = Operation.model_validate_json(ligne["contenu"])
                suivante.version = resultat.version
                self._remplacer(suivante)

    def refuser(self, operation: Operation, message: str) -> None:
        with self._transaction():
            self._base.execute(
                "UPDATE operation SET etat = 'refus', message = ? WHERE cle = ?",
                (message, str(operation.cle)),
            )
            self._rafraichir(operation)

    def reessayer(self, operation: Operation) -> None:
        with self._transaction():
            self._base.execute(
                "UPDATE operation SET etat = 'attente', message = '' WHERE cle = ?",
                (str(operation.cle),),
            )
            self._rafraichir(operation)

    def dependantes(self, operation: Operation) -> list[Saisie]:
        """Saisies qui n'auraient plus de sens sans celle-ci."""
        if operation.action is not Action.CREER:
            return []
        id_ = str(operation.id)
        return [
            s
            for s in self.saisies()
            if s.operation.cle != operation.cle
            and (id_ == str(s.operation.id) or id_ == str(s.operation.dossier_id))
        ]

    def abandonner(self, operation: Operation) -> None:
        with self._transaction():
            retirees = [operation, *(s.operation for s in self.dependantes(operation))]
            for retiree in retirees:
                self._base.execute("DELETE FROM operation WHERE cle = ?", (str(retiree.cle),))
            for retiree in retirees:
                self._rafraichir(retiree)

    def trancher(self, saisie: Saisie, garder: Callable[[str], bool]) -> None:
        """Applique les choix : ``garder(champ)`` est vrai pour la valeur du poste."""
        operation = saisie.operation.model_copy(deep=True)
        for conflit in saisie.conflits:
            if garder(conflit.champ):
                operation.base[conflit.champ] = conflit.serveur
            else:
                operation.valeurs.pop(conflit.champ, None)
                operation.base.pop(conflit.champ, None)
        operation.resolution = True
        with self._transaction():
            if operation.valeurs:
                self._remplacer(operation)
                self._base.execute(
                    "UPDATE operation SET etat = 'attente', conflits = '[]' WHERE cle = ?",
                    (str(operation.cle),),
                )
            else:
                self._base.execute("DELETE FROM operation WHERE cle = ?", (str(operation.cle),))
            self._rafraichir(operation)


# Parties d'un dossier copiées à part.
PARTIES = ("documents", "declarations", "etapes", "echeances", "risque")


def _masquer(tiers: TiersLecture) -> TiersLecture:
    if tiers.rib and not tiers.rib.startswith(MASQUE):
        return tiers.model_copy(update={"rib": MASQUE + tiers.rib[-4:]})
    return tiers


def _superposer_tiers(
    contenu: dict[str, Any] | None, operation: Operation
) -> dict[str, Any] | None:
    if operation.objet is not Objet.TIERS:
        return contenu
    if contenu is None and operation.action is Action.CREER:
        entite = {
            "id": str(operation.id),
            "version": 0,
            "modifie_le": operation.fait_le.isoformat(),
        }
        return entite | operation.valeurs
    if contenu and operation.action is Action.MODIFIER:
        contenu |= operation.valeurs
    return contenu
