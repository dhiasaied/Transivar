# Transivar

Application de bureau pour gérer le transit et les opérations douanières. Premier pays : Tunisie.

## État du projet

Les modules 0 à 12 sont en place : connexion et rôles, agences, audit, partenaires, dossiers,
marchandises, transport, documents, pièces attendues, déclarations, étapes, droits et taxes,
échéances et alertes, frais de conteneurs, tableau de bord, rapports PDF et Excel,
travail hors ligne et règlement des conflits, lecture des documents (OCR, règles locales et IA Claude
en option) avec vérification avant tout enregistrement, risques de retard avec causes et actions,
frais, factures, avoirs et paiements, sauvegardes chiffrées avec essai de restauration, supervision, installateur Windows.

Pas encore disponible : transmission des factures à la plateforme El Fatoora.

| Vous voulez | Lisez |
|---|---|
| Utiliser Transivar | [docs/GUIDE.md](docs/GUIDE.md) |
| Installer ou mettre à jour les postes, créer l'installateur | [docs/POSTE.md](docs/POSTE.md) |
| Installer, sauvegarder ou restaurer le serveur | [docs/INSTALLATION.md](docs/INSTALLATION.md) |
| Mettre en route et suivre Transivar | [docs/ADMINISTRATION.md](docs/ADMINISTRATION.md) |
| Connaître les choix et ce qui reste à vérifier | [docs/PROPOSITION.md](docs/PROPOSITION.md) |

## Démarrer sur un poste de développement

Il faut [uv](https://docs.astral.sh/uv/) et Python 3.13. Docker n'est pas nécessaire : un
PostgreSQL 18 portable est installé avec les outils de développement.

```powershell
uv sync
uv run python outils/dev.py langues
uv run python outils/dev.py demarrer
uv run python outils/dev.py serveur
```

Puis, dans un second terminal :

```powershell
uv run transivar
```

La commande `langues` télécharge les fichiers de l'OCR (6,7 Mo, depuis github.com) et contrôle leur
empreinte. Sans eux, seuls les documents qui contiennent déjà du texte sont lus.

La première commande `demarrer` crée la base dans `.dev/`, des mots de passe aléatoires dans `.env`,
puis des données fictives : agences, comptes, partenaires, dossiers, documents, tarif, déclarations,
échéances, dossiers à risque, factures et paiements.
Les comptes sont `admin`, `agent`, `declarant`, `comptable` et `consultation`, suivis de `@demo.tn`.
Leur mot de passe est la valeur `TRANSIVAR_DEMO_MOT_DE_PASSE` du fichier `.env`.

Pour arrêter la base : `uv run python outils/dev.py arreter`.

| Service | Adresse |
|---|---|
| API | http://127.0.0.1:8010 |
| Documentation de l'API | http://127.0.0.1:8010/docs |
| PostgreSQL | 127.0.0.1:5436 |

Pour essayer les sauvegardes sur la base de développement (dossier `.dev/sauvegardes`) :

```powershell
uv run transivar-sauvegardes copier
uv run transivar-sauvegardes verifier
```

Le service continu ne tourne pas sur un poste de développement : l'écran Supervision signale donc
« Archivage continu ». Pour l'essayer, lancez `uv run transivar-sauvegardes service`. Tant que son
emplacement de réplication `transivar_sauvegarde` existe, PostgreSQL garde ses journaux : supprimez-le
après l'essai avec `SELECT pg_drop_replication_slot('transivar_sauvegarde')`.

## Vérifier le code

```powershell
uv run pytest server/tests -n 3
uv run pytest desktop/tests
uv run ruff check .
uv run ruff format --check .
uv run mypy shared/src server/src desktop/src outils
```

Les tests du serveur utilisent une vraie base PostgreSQL, créée puis supprimée à chaque lancement.
Ceux des sauvegardes démarrent en plus leur propre serveur PostgreSQL et le restaurent.

`uv run python outils/charge.py` mesure le serveur avec 50 utilisateurs, sur une base à part. Les
résultats sont dans [docs/CHARGE.md](docs/CHARGE.md).

## Organisation

| Dossier | Contenu |
|---|---|
| `shared/` | Formats échangés entre le serveur et le poste |
| `server/` | API FastAPI, modèles, migrations |
| `desktop/` | Interface PySide6 |
| `deploy/` | Docker Compose, proxy HTTPS, comptes de la base, installateur Windows |
| `outils/` | Environnement de développement, test de charge, installateur |

### Ajouter une table

1. Créer le modèle avec `EntiteSynchronisee` et `Base`, puis l'importer dans `modules/tables.py`.
2. Créer la migration : `uv run python outils/migration.py 0013 nom`, puis la relire.
3. Lancer les tests : l'un d'eux échoue si le modèle et la migration diffèrent.

Le compte de l'application peut lire, ajouter et modifier. Il n'efface que des liens entre tables et
des facteurs de risque recalculés : toute autre suppression renseigne `supprime_le`. Il ne
peut pas modifier une facture émise ; d'un paiement, il peut seulement enregistrer l'annulation.
