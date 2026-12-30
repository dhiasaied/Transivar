"""Mesure le serveur avec 50 utilisateurs simultanés, sur une base à part, effacée ensuite.

uv run python outils/charge.py                        50 personnes, 24 000 dossiers, 60 secondes
uv run python outils/charge.py --utilisateurs 100     changer le nombre de personnes
uv run python outils/charge.py --serveurs 2           deux copies de l'API, comme en production

La base de développement n'est ni lue ni modifiée. PostgreSQL doit être démarré.
"""

import argparse
import base64
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from secrets import token_bytes, token_urlsafe
from uuid import uuid4

import httpx2 as httpx
from dotenv import dotenv_values
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.engine import URL

RACINE = Path(__file__).resolve().parent.parent
PORT = 8030
MOT_DE_PASSE = token_urlsafe(12)
# Une personne lit l'écran entre deux gestes.
PAUSE = (1.0, 4.0)
# Lectures faites par le poste quand un dossier s'ouvre.
ONGLETS = (
    *("", "/documents", "/declarations", "/etapes", "/echeances"),
    *("/equipe", "/facturation", "/risque"),
)
# Le poste contrôle le serveur toutes les 15 secondes.
CONTROLE = 15.0

# Un an de dossiers : 9 sur 10 clos, le reste en cours. Une table par instruction.
COMMUN = "(id, version, cree_le, modifie_le, "
REMPLISSAGE = [
    f"""INSERT INTO agence {COMMUN} code, nom, ville)
    SELECT gen_random_uuid(), 1, now(), now(), 'AG' || n, 'Agence ' || n, 'Ville ' || n
    FROM generate_series(1, 5) n""",
    f"""INSERT INTO tiers {COMMUN} raison_sociale, recherche, pays, est_client, est_fournisseur,
        est_transporteur, assujetti_tva)
    SELECT gen_random_uuid(), 1, now(), now(), 'Client de charge ' || n, 'client de charge ' || n,
        'TN', true, false, n % 20 = 0, true FROM generate_series(1, 800) n""",
    f"""INSERT INTO utilisateur {COMMUN} email, nom, role, actif, mot_de_passe,
        doit_changer_mot_de_passe, echecs, totp_actif)
    SELECT gen_random_uuid(), 1, now(), now(), 'charge' || n || '@test.tn', 'Agent ' || n,
        'agent', true, :hachage, false, 0, false FROM generate_series(1, :personnes) n""",
    """INSERT INTO utilisateur_agence (utilisateur_id, agence_id)
    SELECT u.id, a.id FROM (SELECT id, row_number() OVER () n FROM utilisateur) u
    JOIN (SELECT id, row_number() OVER () n FROM agence) a ON a.n = 1 + u.n % 5""",
    f"""INSERT INTO dossier {COMMUN} numero, agence_id, sens, mode, statut, client_id, devise,
        reference_client, recherche)
    SELECT gen_random_uuid(), 1, d.jour, d.jour, d.numero, a.id, 'import', 'maritime',
        CASE WHEN d.n > :dossiers * 0.9 THEN 'en_cours' ELSE 'cloture' END, c.id, 'EUR',
        'CMD ' || d.n, lower(d.numero || ' cmd ' || d.n)
    FROM (SELECT n, now() - (:dossiers - n) * interval '365 days' / :dossiers jour,
        'AG' || 1 + n % 5 || '-IMP-2026-' || to_char(n, 'FM00000') numero
        FROM generate_series(1, :dossiers) n) d
    JOIN (SELECT id, code FROM agence) a ON a.code = 'AG' || 1 + d.n % 5
    JOIN (SELECT id, row_number() OVER () n FROM tiers) c ON c.n = 1 + d.n % 800""",
    """INSERT INTO compteur (serie, valeur)
    SELECT 'AG' || n || '-IMP-' || extract(year FROM now()), 100000 FROM generate_series(1, 5) n""",
    f"""INSERT INTO marchandise {COMMUN} dossier_id, designation, code_ngp, quantite, unite, valeur,
        controle_technique, autorisation_importation, dangereuse)
    SELECT gen_random_uuid(), 1, cree_le, cree_le, id, 'Tissu de coton', '52081100', 100, 'pièce',
        1000, false, false, false FROM dossier, generate_series(1, 3)""",
    f"""INSERT INTO expedition {COMMUN} dossier_id, mode, titre, arrivee_prevue)
    SELECT gen_random_uuid(), 1, cree_le, cree_le, id, 'maritime', 'BL' || right(numero, 5),
        cree_le::date + 20 FROM dossier""",
    f"""INSERT INTO conteneur {COMMUN} dossier_id, numero, type)
    SELECT gen_random_uuid(), 1, cree_le, cree_le, id, 'MSCU' || right(numero, 5) || n, '40HC'
    FROM dossier, generate_series(1, 2) n""",
    """INSERT INTO dossier_evenement (id, dossier_id, date, auteur, texte)
    SELECT gen_random_uuid(), id, cree_le, 'Agent', 'Étape ' || n
    FROM dossier, generate_series(1, 5) n""",
    f"""INSERT INTO echeance {COMMUN} dossier_id, origine, code, cle, libelle, date_limite, rappel,
        a_verifier)
    SELECT gen_random_uuid(), 1, now(), now(), id, 'regle', 'CHARGE' || n, '', 'Étape ' || n,
        current_date + (random() * 60)::int - 10, 3, false
    FROM dossier, generate_series(1, 4) n WHERE statut = 'en_cours'""",
    """INSERT INTO calcul_echeances (dossier_id, calcule_le)
    SELECT id, now() FROM dossier WHERE statut = 'en_cours'""",
    """INSERT INTO changement (objet, objet_id, agence_id, numero, date)
    SELECT objet, id, agence_id, nextval('changement_numero'), modifie_le
    FROM (SELECT 'dossier' objet, id, agence_id, modifie_le FROM dossier
        UNION ALL SELECT 'tiers', id, NULL, modifie_le FROM tiers ORDER BY modifie_le) x""",
]


class Mesures:
    def __init__(self) -> None:
        self._verrou = threading.Lock()
        self.durees: dict[str, list[float]] = defaultdict(list)
        self.erreurs: dict[str, int] = defaultdict(int)
        self.refus: set[str] = set()

    def noter(self, action: str, duree: float, reussi: bool) -> None:
        with self._verrou:
            self.durees[action].append(duree)
            if not reussi:
                self.erreurs[action] += 1


def part(durees: list[float], fraction: float) -> float:
    rang = min(len(durees) - 1, int(len(durees) * fraction))
    return 1000 * sorted(durees)[rang]


class Personne:
    """Suit un parcours courant : tableau de bord, recherche, dossier, saisie."""

    def __init__(self, adresse: str, email: str, mesures: Mesures, dernier: int) -> None:
        self.client = httpx.Client(base_url=f"{adresse}/api/v1/", timeout=30)
        self.mesures, self.hasard = mesures, random.Random(email)  # noqa: S311
        self.email, self.dernier_changement = email, dernier
        self.agence = ""
        self.repere, self.perimetre = 0, ""

    def appeler(self, action: str, methode: str, chemin: str, **options: object) -> object:
        debut = time.perf_counter()
        try:
            reponse = self.client.request(methode, chemin, **options)  # type: ignore[arg-type]
            reussi = reponse.status_code < 400
            if not reussi:
                self.mesures.refus.add(f"{methode} {chemin} : {reponse.status_code}")
            contenu = reponse.json() if reussi and reponse.content else None
        except httpx.HTTPError:
            reussi, contenu = False, None
        self.mesures.noter(action, time.perf_counter() - debut, reussi)
        return contenu

    def connecter(self) -> None:
        demande = {"email": self.email, "mot_de_passe": MOT_DE_PASSE}
        jetons = self.appeler("Connexion", "POST", "connexion", json=demande)
        if isinstance(jetons, dict):
            self.client.headers["Authorization"] = f"Bearer {jetons['acces']}"
            self.agence = jetons["profil"]["agences"][0]

    def synchroniser(self) -> None:
        nom = "Synchronisation" if self.perimetre else "Premier lot de la copie"
        options = {"depuis": self.repere, "perimetre": self.perimetre}
        lot = self.appeler(nom, "GET", "synchronisation/changements", params=options)
        if isinstance(lot, dict):
            self.repere, self.perimetre = lot["repere"], lot["perimetre"]

    def suivre(self) -> None:
        self.appeler("Contrôle du serveur", "GET", "systeme/etat")

    def _dossiers(self, action: str, **parametres: object) -> list[dict[str, str]]:
        page = self.appeler(action, "GET", "dossiers", params=parametres)
        return page["elements"] if isinstance(page, dict) else []

    def tableau_de_bord(self) -> None:
        self.appeler("Tableau de bord", "GET", "tableau-de-bord")
        self.appeler("Compteurs du menu", "GET", "echeances/compte")
        self.appeler("Compteurs du menu", "GET", "risques/compte")

    def chercher(self) -> None:
        numero = f"{self.hasard.randint(1, 20_000):05}"
        self._dossiers("Recherche de dossier", q=numero)

    def ouvrir(self) -> None:
        dossiers = self._dossiers("Liste des dossiers", page=self.hasard.randint(1, 5))
        if not dossiers:
            return
        id_ = self.hasard.choice(dossiers)["id"]
        for morceau in ONGLETS:
            self.appeler("Ouverture d'un dossier", "GET", f"dossiers/{id_}{morceau}")

    def creer(self) -> None:
        clients = self.appeler("Recherche de client", "GET", "tiers", params={"q": "charge 12"})
        if not isinstance(clients, dict) or not clients["elements"]:
            return
        dossier = {
            "agence_id": self.agence,
            "sens": "import",
            "mode": "maritime",
            "client_id": self.hasard.choice(clients["elements"])["id"],
        }
        cree = self.appeler("Création de dossier", "POST", "dossiers", json=dossier)
        if isinstance(cree, dict):
            ligne = {
                "designation": "Tissu de coton",
                "quantite": "100",
                "valeur": "1000",
                "code_ngp": "52081100",
            }
            chemin = f"dossiers/{cree['id']}/marchandises"
            self.appeler("Ajout d'une marchandise", "POST", chemin, json=ligne)

    def echeances(self) -> None:
        self.appeler("Liste des échéances", "GET", "echeances")
        self.appeler("Liste des risques", "GET", "risques")

    def travailler(self, fin: float) -> None:
        gestes = [self.tableau_de_bord, self.chercher, self.ouvrir, self.creer, self.echeances]
        # Arrivées étalées : tout le monde n'ouvre pas l'application à la même seconde.
        time.sleep(self.hasard.uniform(0, 5))
        try:
            self._parcourir(gestes, fin)
        except Exception:
            # Un parcours interrompu fausserait la mesure sans se voir.
            self.mesures.noter("Parcours interrompu", 0, False)
            raise
        finally:
            self.client.close()

    def _parcourir(self, gestes: list[Callable[[], None]], fin: float) -> None:
        self.connecter()
        self.synchroniser()
        # La suite de la copie est supposée faite : le poste ne reçoit plus que les nouveautés.
        self.repere = self.dernier_changement
        controle = time.monotonic()
        synchronisation = controle + self.hasard.uniform(10, max(11, fin - controle))
        while time.monotonic() < fin:
            self.hasard.choices(gestes, weights=[2, 3, 5, 1, 1])[0]()
            if time.monotonic() > controle:
                self.suivre()
                controle += CONTROLE
            if time.monotonic() > synchronisation:
                self.synchroniser()
                synchronisation = fin + 1
            time.sleep(self.hasard.uniform(*PAUSE))


def remplir(adresse: URL, dossiers: int, personnes: int) -> int:
    from transivar_server.noyau.securite import hacher

    valeurs = {"dossiers": dossiers, "personnes": personnes, "hachage": hacher(MOT_DE_PASSE)}
    moteur = create_engine(adresse)
    with moteur.begin() as connexion:
        for requete in REMPLISSAGE:
            noms = {n: v for n, v in valeurs.items() if f":{n}" in requete}
            connexion.execute(text(requete), noms)
        connexion.execute(text("ANALYZE"))
        dernier = connexion.scalar(text("SELECT max(numero) FROM changement"))
    moteur.dispose()
    return int(dernier or 0)


def attendre(adresse: str, processus: subprocess.Popen[bytes]) -> None:
    for _ in range(240):
        if processus.poll() is not None:
            sys.exit("L'API s'est arrêtée : voir le journal ci-dessus.")
        try:
            if httpx.get(f"{adresse}/api/v1/systeme/pret", timeout=5).status_code == 204:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    sys.exit("L'API n'a pas démarré.")


def afficher(mesures: Mesures, duree: float) -> bool:
    toutes = [d for durees in mesures.durees.values() for d in durees]
    erreurs = sum(mesures.erreurs.values())
    print(f"\n{'Action':<26}{'Nombre':>8}{'Médiane':>10}{'95 %':>9}{'99 %':>9}{'Erreurs':>9}")
    for action, durees in [*sorted(mesures.durees.items()), ("Ensemble", toutes)]:
        nombre = erreurs if action == "Ensemble" else mesures.erreurs[action]
        temps = "".join(f"{part(durees, p):>{n}.0f}" for p, n in ((0.5, 10), (0.95, 9), (0.99, 9)))
        print(f"{action:<26}{len(durees):>8}{temps}{nombre:>9}")
    print(f"\nDurées en millisecondes. {len(toutes) / duree:.0f} demandes par seconde.")
    print("\n".join(sorted(mesures.refus)[:20]))
    return erreurs == 0


def mesurer(serveurs: list[str], personnes: int, duree: int, dernier: int) -> bool:
    mesures, debut = Mesures(), time.monotonic()
    fils = []
    for n in range(personnes):
        personne = Personne(serveurs[n % len(serveurs)], f"charge{n + 1}@test.tn", mesures, dernier)
        fils.append(threading.Thread(target=personne.travailler, args=(debut + duree,)))
    for fil in fils:
        fil.start()
    for fil in fils:
        fil.join()
    return afficher(mesures, time.monotonic() - debut)


def lancer_api(env: dict[str, str], port: int, journal: Path) -> subprocess.Popen[bytes]:
    commande = [sys.executable, "-m", "uvicorn", "--factory", "--port", str(port)]
    commande += ["--log-level", "warning", "transivar_server.application:creer_application"]
    with journal.open("wb") as sortie:
        return subprocess.Popen(commande, env=env, cwd=RACINE, stdout=sortie, stderr=sortie)


def main() -> None:
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--utilisateurs", type=int, default=50)
    analyseur.add_argument("--dossiers", type=int, default=24_000)
    analyseur.add_argument("--duree", type=int, default=60, help="en secondes")
    analyseur.add_argument("--serveurs", type=int, default=1, help="copies de l'API")
    choix = analyseur.parse_args()

    reglages = dotenv_values(RACINE / ".env")
    nom = f"transivar_charge_{uuid4().hex[:8]}"
    adresses = {
        cle: make_url(str(reglages[cle])).set(database=nom)
        for cle in ("TRANSIVAR_BASE_URL", "TRANSIVAR_BASE_MIGRATION_URL")
    }
    proprietaire = adresses["TRANSIVAR_BASE_MIGRATION_URL"]
    administration = create_engine(
        proprietaire.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    processus: list[subprocess.Popen[bytes]] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as dossier:
        os.environ |= {cle: a.render_as_string(hide_password=False) for cle, a in adresses.items()}
        os.environ |= {
            "TRANSIVAR_ENVIRONNEMENT": "test",
            "TRANSIVAR_CLE_MAITRESSE": base64.b64encode(token_bytes(32)).decode(),
            "TRANSIVAR_DOCUMENTS_DOSSIER": dossier,
        }
        with administration.connect() as connexion:
            connexion.execute(text(f'CREATE DATABASE "{nom}"'))
        try:
            from transivar_server.commandes import migrer

            migrer()
            dernier = remplir(proprietaire, choix.dossiers, choix.utilisateurs)
            print(f"{choix.dossiers} dossiers, {choix.utilisateurs} utilisateurs.", flush=True)
            serveurs = []
            for n in range(choix.serveurs):
                port, journal = PORT + n, Path(dossier) / f"api{n}.log"
                processus.append(lancer_api(dict(os.environ), port, journal))
                serveurs.append(f"http://127.0.0.1:{port}")
            for serveur, api in zip(serveurs, processus, strict=True):
                attendre(serveur, api)
            reussi = mesurer(serveurs, choix.utilisateurs, choix.duree, dernier)
            if not reussi:
                for journal in Path(dossier).glob("api*.log"):
                    lignes = journal.read_text(encoding="utf-8", errors="replace").splitlines()
                    erreurs = [ligne[-400:] for ligne in lignes if '"ERROR"' in ligne]
                    print(f"{len(erreurs)} erreurs internes.", *erreurs[:3], sep="\n")
        finally:
            for api in processus:
                api.terminate()
                api.wait(timeout=20)
            with administration.connect() as connexion:
                connexion.execute(text(f'DROP DATABASE IF EXISTS "{nom}" WITH (FORCE)'))
            administration.dispose()
    if not reussi:
        sys.exit(1)


if __name__ == "__main__":
    main()
