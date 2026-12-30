"""Environnement de développement Transivar, sans Docker.

uv run python outils/dev.py demarrer   prépare et démarre PostgreSQL, migre, ajoute la démo
uv run python outils/dev.py langues    télécharge les langues de l'OCR (6,7 Mo, github.com)
uv run python outils/dev.py serveur    lance l'API
uv run python outils/dev.py arreter    arrête PostgreSQL
uv run python outils/dev.py etat       indique si PostgreSQL fonctionne
"""

import base64
import hashlib
import importlib.util
import os
import subprocess
import sys
import urllib.request
from pathlib import Path
from secrets import token_bytes, token_urlsafe
from urllib.parse import urlsplit

RACINE = Path(__file__).resolve().parent.parent
DEV = RACINE / ".dev"
DONNEES = DEV / "postgres"
ENV = RACINE / ".env"
TESSDATA = DEV / "tessdata"
SOURCE_LANGUES = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0"
# Empreintes attendues : un fichier différent n'est jamais installé.
LANGUES = {
    "fra": "ced037562e8c80c13122dece28dd477d399af80911a28791a66a63ac1e3445ca",
    "ara": "e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729",
    "eng": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
}
PORT_BASE = 5436
PORT_API = 8010
EXE = ".exe" if os.name == "nt" else ""


def binaire(nom: str) -> str:
    """Trouve un programme PostgreSQL 18 : dossier choisi, sinon paquet portable."""
    if dossier := os.environ.get("TRANSIVAR_PG_BIN"):
        return str(Path(dossier) / f"{nom}{EXE}")
    paquet = importlib.util.find_spec("pixeltable_pgserver")
    if paquet is None or paquet.origin is None:
        sys.exit("PostgreSQL portable absent : lancez « uv sync ».")
    return str(Path(paquet.origin).parent / "pginstall18" / "bin" / f"{nom}{EXE}")


def lancer(*commande: str, **options: object) -> None:
    resultat = subprocess.run(commande, cwd=RACINE, **options)  # type: ignore[call-overload]
    if resultat.returncode:
        sys.exit(f"Échec de {Path(commande[0]).stem} (code {resultat.returncode}).")


def base_active() -> bool:
    if not (DONNEES / "PG_VERSION").exists():
        return False
    commande = [binaire("pg_ctl"), "status", "-D", str(DONNEES)]
    return subprocess.run(commande, capture_output=True).returncode == 0


def demarrer_base() -> None:
    if base_active():
        return
    # Sorties redirigées : le serveur hériterait sinon du terminal et le bloquerait.
    lancer(
        binaire("pg_ctl"),
        "start",
        "-w",
        "-D",
        str(DONNEES),
        "-l",
        str(DEV / "postgres.log"),
        "-o",
        f"-p {PORT_BASE} -c listen_addresses=127.0.0.1",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def premiere_installation() -> None:
    DEV.mkdir(exist_ok=True)
    proprietaire, applicatif = token_urlsafe(24), token_urlsafe(24)
    fichier = DEV / "mot_de_passe.tmp"
    fichier.write_text(proprietaire, encoding="utf-8")
    try:
        lancer(
            binaire("initdb"),
            "-D",
            str(DONNEES),
            "-U",
            "transivar",
            f"--pwfile={fichier}",
            "--auth=scram-sha-256",
            "--encoding=UTF8",
            "--locale-provider=builtin",
            "--builtin-locale=C.UTF-8",
            "--locale=C",
            stdout=subprocess.DEVNULL,
        )
    finally:
        fichier.unlink()
    adresse = f"127.0.0.1:{PORT_BASE}/transivar"
    ENV.write_text(
        "# Créé par outils/dev.py. Développement uniquement.\n"
        "TRANSIVAR_ENVIRONNEMENT=developpement\n"
        f"TRANSIVAR_BASE_URL=postgresql+psycopg://transivar_app:{applicatif}@{adresse}\n"
        f"TRANSIVAR_BASE_MIGRATION_URL=postgresql+psycopg://transivar:{proprietaire}@{adresse}\n",
        encoding="utf-8",
    )
    demarrer_base()
    acces = {**os.environ, "PGPASSWORD": proprietaire}
    serveur = ("-h", "127.0.0.1", "-p", str(PORT_BASE), "-U", "transivar")
    lancer(binaire("createdb"), *serveur, "transivar", env=acces)


def completer_env() -> None:
    """Ajoute au fichier .env les réglages apparus depuis sa création."""
    contenu = ENV.read_text(encoding="utf-8")
    adresse = f"127.0.0.1:{PORT_BASE}/transivar"
    reglages = {
        "TRANSIVAR_BASE_SAUVEGARDE_URL": (
            f"postgresql+psycopg://transivar_sauvegarde:{token_urlsafe(24)}@{adresse}"
        ),
        "TRANSIVAR_PG_BIN": Path(binaire("psql")).parent.as_posix(),
        "TRANSIVAR_CLE_MAITRESSE": base64.b64encode(token_bytes(32)).decode(),
        "TRANSIVAR_DOCUMENTS_DOSSIER": (DEV / "documents").as_posix(),
        "TRANSIVAR_DEMO_MOT_DE_PASSE": token_urlsafe(12),
    }
    manquants = [f"{nom}={v}\n" for nom, v in reglages.items() if f"{nom}=" not in contenu]
    ENV.write_text(contenu + "".join(manquants), encoding="utf-8")


def creer_comptes() -> None:
    """Crée les comptes de la base décrits par le fichier .env ; sans effet s'ils existent."""
    reglages = dict(
        ligne.split("=", 1)
        for ligne in ENV.read_text(encoding="utf-8").splitlines()
        if "=" in ligne and not ligne.startswith("#")
    )

    def mot_de_passe(nom: str) -> str:
        return urlsplit(reglages[nom]).password or ""

    lancer(
        binaire("psql"),
        *("-h", "127.0.0.1", "-p", str(PORT_BASE), "-U", "transivar", "-d", "transivar", "-q"),
        *("-v", "ON_ERROR_STOP=1", "-v", "base=transivar"),
        *("-v", f"mot_de_passe_app={mot_de_passe('TRANSIVAR_BASE_URL')}"),
        *("-v", f"mot_de_passe_sauvegarde={mot_de_passe('TRANSIVAR_BASE_SAUVEGARDE_URL')}"),
        *("-f", str(RACINE / "deploy" / "creer_roles.sql")),
        env={**os.environ, "PGPASSWORD": mot_de_passe("TRANSIVAR_BASE_MIGRATION_URL")},
        stdout=subprocess.DEVNULL,
    )


def langues() -> None:
    TESSDATA.mkdir(parents=True, exist_ok=True)
    for langue, empreinte in LANGUES.items():
        fichier = TESSDATA / f"{langue}.traineddata"
        if fichier.exists() and hashlib.sha256(fichier.read_bytes()).hexdigest() == empreinte:
            continue
        adresse = f"{SOURCE_LANGUES}/{fichier.name}"
        with urllib.request.urlopen(adresse, timeout=60) as reponse:  # noqa: S310  (adresse fixe)
            octets = reponse.read()
        if hashlib.sha256(octets).hexdigest() != empreinte:
            sys.exit(f"Le fichier {fichier.name} reçu n'est pas celui attendu.")
        fichier.write_bytes(octets)
    print("Langues de l'OCR installées : français, arabe, anglais.")


def demarrer() -> None:
    if not (DONNEES / "PG_VERSION").exists():
        premiere_installation()
    completer_env()
    demarrer_base()
    creer_comptes()
    lancer(sys.executable, "-c", "from transivar_server.commandes import migrer; migrer()")
    lancer(sys.executable, "-c", "from transivar_server.commandes import demo; demo()")
    print("Comptes fictifs : admin@demo.tn, agent@demo.tn, declarant@demo.tn…")
    print("Leur mot de passe : TRANSIVAR_DEMO_MOT_DE_PASSE dans le fichier .env.")
    if any(not (TESSDATA / f"{langue}.traineddata").exists() for langue in LANGUES):
        print("Documents scannés non lus : lancez « outils/dev.py langues ».")
    print(f"PostgreSQL est prêt sur le port {PORT_BASE}.")


def serveur() -> None:
    import uvicorn

    os.chdir(RACINE)
    uvicorn.run(
        "transivar_server.application:creer_application",
        factory=True,
        host="127.0.0.1",
        port=PORT_API,
        log_config=None,
    )


def arreter() -> None:
    if base_active():
        lancer(binaire("pg_ctl"), "stop", "-w", "-m", "fast", "-D", str(DONNEES))


def etat() -> None:
    print("PostgreSQL fonctionne." if base_active() else "PostgreSQL est arrêté.")


ACTIONS = {
    "demarrer": demarrer,
    "langues": langues,
    "serveur": serveur,
    "arreter": arreter,
    "etat": etat,
}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ACTIONS:
        sys.exit(__doc__)
    ACTIONS[sys.argv[1]]()
