# Transivar

Desktop application for managing freight transit and customs operations. Its first supported country is
Tunisia.

## Table of Contents

- [Project Name](#project-name)
- [Overview](#overview)
- [Project Objectives](#project-objectives)
- [Features](#features)
- [Technologies Used](#technologies-used)
- [UI/UX Design](#uiux-design)
- [Project Architecture](#project-architecture)
- [Installation](#installation)
- [Getting Started](#getting-started)
- [Project Structure](#project-structure)
- [Configuration](#configuration)
- [Screenshots & Preview](#screenshots--preview)
- [Video Presentation](#video-presentation)
- [Performance & Optimization](#performance--optimization)
- [Responsive Design](#responsive-design)
- [Security](#security)
- [Future Improvements](#future-improvements)
- [Author](#author)
- [License](#license)

## Project Name

**Transivar**, version 0.1.0.

## Overview

Transivar brings the daily work of a customs brokerage into one Windows application: partners, shipment
files, goods, containers, documents, declarations, duties, deadlines and invoices. Several agencies share
one central server, and each user sees only the files of their own agencies.

The application keeps working when the server cannot be reached. An encrypted local copy lets users
continue on their files, and their changes are sent when the connection returns.

The interface and the detailed guides are written in French.

> **Before real use.** Customs rules marked « À vérifier » in the application, VAT treatment and stamp duty
> have not been confirmed against official texts. The demo tariff rates are fictional and no official
> tariff is included. Calculated duties are estimates.

## Project Objectives

- Follow each shipment from its creation to its closure in a single place.
- Show missing documents, approaching deadlines and delay risks early, with the action to take.
- Calculate duties and taxes from versioned rules, so that past calculations stay explainable.
- Keep people in control: no value read from a document is saved without a user's decision.
- Let teams work through a network outage without silently overwriting a colleague's changes.
- Protect sensitive data and keep a verifiable history of operations.

## Features

| Area | What it does |
|---|---|
| Accounts and agencies | Five roles (administrator, transit agent, declarant, accountant, read-only), agency-based access, optional two-factor authentication |
| Partners | Clients, suppliers and carriers, with import from an Excel workbook |
| Shipment files | Automatic numbering, goods, shipments, containers with number validation, notes and status tracking |
| Documents | Expected document list based on rules, file versions, PDF, JPEG, PNG, XLSX and DOCX up to 25 MB |
| Document reading | Native PDF text or OCR in French, Arabic and English, local extraction rules, optional analysis with Claude |
| Declarations | Regimes, inspection lanes, status workflow, duty and tax calculation, validation before filing |
| Rules and tariff | Versioned customs rules and an importable customs tariff |
| Deadlines | Regulatory deadlines, container return dates, document expiry and manual reminders |
| Delay risks | Rule-based score out of 100, showing each cause, its points and the recommended action |
| Container fees | Free days and daily rates per carrier, with estimated charges |
| Invoicing | Expenses, invoices, credit notes and payments, with continuous numbering per agency and year |
| Dashboard and reports | Key figures, PDF and Excel reports |
| Offline work | Encrypted local copy, queue of pending changes, automatic merging and a conflict screen |
| Administration | Audit log with integrity check, server monitoring, encrypted backups and restore trials |

**Known limits**

- Customs data is entered by hand. There is no connection to the Tunisian customs portals.
- Invoices are not transmitted to the El Fatoora platform.
- Alerts appear in the application only. No e-mail is sent.
- Arabic names do not display correctly in PDF reports. They are correct in Excel.

## Technologies Used

| Layer | Technologies |
|---|---|
| Language | Python 3.13 |
| Desktop | PySide6 (Qt Widgets), httpx, SQLCipher, Segno |
| API | FastAPI, Uvicorn, Pydantic 2 |
| Database | PostgreSQL 18, SQLAlchemy 2, Alembic, psycopg 3 |
| Documents and AI | Tesseract through tesserocr, pypdfium2, Anthropic SDK (optional) |
| Reports | ReportLab, openpyxl |
| Security | Argon2, AES-GCM through cryptography |
| Deployment | Docker Compose, Caddy, PyInstaller, Inno Setup 7 |
| Quality | pytest, pytest-qt, pytest-xdist, Ruff, mypy in strict mode |
| Tooling | uv workspace |

## UI/UX Design

- **Role-based navigation.** A side menu shows only the screens available to the signed-in user, with
  counters for items that need attention.
- **Sober palette.** Dark navy navigation, light surfaces and a blue accent. Green, orange and red are
  reserved for statuses and inspection lanes.
- **Readable charts.** The second chart colour was chosen to stay distinct for colour-blind users.
- **Clear guidance.** Monitoring issues and delay risks are displayed with the action that resolves them.
- **Visible connection state.** A banner explains when the user is offline.
- **Side-by-side verification.** Extracted values appear next to the source page. Nothing is preselected.
- **Accessibility details.** Visible keyboard focus in the menu and accessible names on form fields.

## Project Architecture

```mermaid
flowchart LR
    subgraph PC["Windows workstation"]
        UI["PySide6 interface"] --> SYNC["Synchronisation"]
        SYNC --> LOCAL[("Encrypted SQLCipher copy")]
    end
    subgraph SRV["Server"]
        PROXY["Caddy"] --> API["FastAPI"]
        API --> DB[("PostgreSQL")]
        API --> FILES[("Encrypted documents")]
        BACKUP["Backup service"] --> DB
        BACKUP --> FILES
    end
    SYNC -->|HTTPS| PROXY
    API -.->|optional| AI["Claude API"]
```

- `shared` holds the data contracts and pure calculations used by both sides.
- `server` is divided into business modules. A module uses another module's service, not its tables.
- `desktop` never connects to PostgreSQL. All central data goes through the API.
- Every synchronised record has a UUID, a version number and a deletion marker.

The full reasoning, in French, is in [docs/PROPOSITION.md](docs/PROPOSITION.md).

## Installation

### Development environment

Requirements: Windows, [uv](https://docs.astral.sh/uv/) and Python 3.13. Docker is not needed, because a
portable PostgreSQL 18 is installed with the development tools.

From the project root:

```powershell
uv sync
uv run python outils/dev.py langues
uv run python outils/dev.py demarrer
```

| Command | Purpose |
|---|---|
| `langues` | Downloads the OCR language files (6.7 MB, from github.com) and verifies their checksums |
| `demarrer` | Creates and starts the database, applies migrations and adds fictional demo data |

Without the language files, only documents that already contain text can be read.

### Server

```bash
bash deploy/preparer.sh
docker compose -f deploy/docker-compose.yml up -d --build
```

Domain and backup settings are required first. Follow [docs/INSTALLATION.md](docs/INSTALLATION.md).

> The Docker deployment has been written but **not yet tested**. Try it on a test server first.

### Windows installer

Requires [Inno Setup 7](https://jrsoftware.org/isdl.php).

```powershell
uv run --group installateur python outils/installateur.py construire
uv run --group installateur python outils/installateur.py emballer
```

The installer is created in `dist/`. It is not code-signed and has not been tried on a clean computer.
See [docs/POSTE.md](docs/POSTE.md) for manual and silent installation.

## Getting Started

Start the API:

```powershell
uv run python outils/dev.py serveur
```

Then open the application from a second terminal:

```powershell
uv run transivar
```

Sign in with a demo account: `admin`, `agent`, `declarant`, `comptable` or `consultation`, followed by
`@demo.tn`. Their shared password is generated locally and stored as `TRANSIVAR_DEMO_MOT_DE_PASSE` in the
`.env` file.

| Local service | Address |
|---|---|
| API | `http://127.0.0.1:8010` |
| API documentation | `http://127.0.0.1:8010/docs` |
| PostgreSQL | `127.0.0.1:5436` |

Stop the database when you have finished:

```powershell
uv run python outils/dev.py arreter
```

### Checks

With the development database running:

```powershell
uv run pytest server/tests -n 3
uv run pytest desktop/tests
uv run ruff check .
uv run ruff format --check .
uv run mypy shared/src server/src desktop/src outils
```

Server tests use a real PostgreSQL database, created and removed for each run. Backup tests start and
restore their own PostgreSQL server.

### Backups in development

```powershell
uv run transivar-sauvegardes copier
uv run transivar-sauvegardes verifier
```

The continuous service does not run in development, so the monitoring screen reports it. If you try it
with `uv run transivar-sauvegardes service`, remove its replication slot afterwards. Otherwise PostgreSQL
keeps its log files:

```sql
SELECT pg_drop_replication_slot('transivar_sauvegarde');
```

### Adding a table

1. Create the model with `EntiteSynchronisee` and `Base`, then import it in `modules/tables.py`.
2. Create the migration with `uv run python outils/migration.py 0013 name`, then review it.
3. Run the tests. One of them fails if the model and the migration differ.

## Project Structure

```text
transivar/
├── desktop/
│   ├── src/transivar_desktop/
│   │   ├── noyau/          API client, local copy, synchronisation
│   │   ├── ressources/     Application icons
│   │   └── vues/           Screens and dialogs
│   └── tests/
├── server/
│   ├── src/transivar_server/
│   │   ├── migrations/     Alembic migrations
│   │   ├── modules/        Business modules
│   │   └── noyau/          Database, security, audit, logging
│   └── tests/
├── shared/                 Shared contracts and calculations
├── deploy/                 Docker Compose, Caddy, Windows installer
├── docs/                   Guides in French
├── outils/                 Development, load test and build scripts
├── pyproject.toml          Workspace and quality settings
└── uv.lock                 Locked dependencies
```

| Guide | Content |
|---|---|
| [GUIDE.md](docs/GUIDE.md) | Using Transivar |
| [ADMINISTRATION.md](docs/ADMINISTRATION.md) | First setup and routine administration |
| [INSTALLATION.md](docs/INSTALLATION.md) | Server installation, backup and restoration |
| [POSTE.md](docs/POSTE.md) | Workstation installation and updates |
| [CHARGE.md](docs/CHARGE.md) | Load test and its limits |
| [PROPOSITION.md](docs/PROPOSITION.md) | Architecture, data model and decisions |

## Configuration

In development, `outils/dev.py` creates `.env` with random credentials. The file is ignored by Git and must
never be published. In production, credentials are read from Docker secrets.

| Variable | Purpose | Default |
|---|---|---|
| `TRANSIVAR_BASE_URL` | PostgreSQL address for the restricted application account | Required |
| `TRANSIVAR_BASE_MIGRATION_URL` | PostgreSQL address for the migration account | Not set |
| `TRANSIVAR_CLE_MAITRESSE` | Master encryption key, 32 bytes in Base64 | Required |
| `TRANSIVAR_ENVIRONNEMENT` | `developpement`, `test` or `production` | `production` |
| `TRANSIVAR_PAYS` | Country whose rules apply | `TN` |
| `TRANSIVAR_DOCUMENTS_DOSSIER` | Encrypted document folder | `.dev/documents` |
| `TRANSIVAR_HORS_LIGNE_JOURS` | Days of offline use, or `0` to disable it | `7` |
| `TRANSIVAR_EXTRACTION_INTERVALLE` | Seconds between document reading checks | `5` |
| `TRANSIVAR_SAUVEGARDES_HEURE` | Hour of the daily full backup | `2` |
| `TRANSIVAR_SAUVEGARDES_JOURS` | Backup retention in days | `30` |

Docker Compose also reads `TRANSIVAR_DOMAINE`, `TRANSIVAR_SAUVEGARDES`, `TRANSIVAR_TLS` and
`TRANSIVAR_PROCESSUS` from `deploy/.env`.

External AI analysis is disabled by default. An administrator enables it and enters the API key inside the
application. Usage is billed by Anthropic.

> Keep a copy of the master key away from the server. Without it, encrypted data and backups cannot be
> recovered.

## Screenshots & Preview

No screenshots are included in the repository yet. To preview the interface with fictional data, follow
[Getting Started](#getting-started).

## Video Presentation

No video presentation is available yet.

## Performance & Optimization

A one-minute load test simulated 50 simultaneous users on a database of 24,000 shipment files, with four
API processes:

| Measure | Result |
|---|---:|
| Requests | 4,691 |
| Errors | 0 |
| Median response time | 58 ms |
| 95th percentile | 375 ms |
| 99th percentile | 2,118 ms |

The API, the database and the simulated users ran on one laptop. The network, HTTPS proxy, Docker, OCR and
reports were not measured. Full conditions are in [docs/CHARGE.md](docs/CHARGE.md).

- Large tables are paginated by the server.
- Customs rules are loaded once per transaction.
- Network requests run in the background to keep the interface responsive.
- Workstations receive only what has changed since their last synchronisation.

Run the test again on a separate, temporary database:

```powershell
uv run python outils/charge.py --serveurs 4
```

## Responsive Design

Transivar is a Windows desktop application, not a website. It has no mobile or tablet version.

- The main window opens at 1240 × 780 and can be reduced to 980 × 620.
- Qt layouts adapt the content to the window size.
- The menu, long forms and detailed screens scroll when space is limited.

## Security

- **Passwords** are hashed with Argon2. Repeated failures temporarily block the account.
- **Two-factor authentication** uses time-based codes. Offline sign-in requires only the password.
- **Access control** is based on roles and agencies.
- **Documents and bank details** are encrypted on the server with AES-GCM.
- **The local copy** uses SQLCipher. Its key is protected by the user's Windows session.
- **Transport** requires HTTPS, except for a server on the same computer.
- **The audit log** has an integrity check available to administrators.
- **Database privileges** are separated. The application account cannot modify an issued invoice.
- **AI proposals** cannot become business data without a recorded user decision.
- **Backups** are encrypted. A complete restore trial is scheduled every week.

An independent security audit has not been carried out.

## Future Improvements

- Test the installer on a clean computer, then sign it.
- Test the Docker deployment and a full restoration on a real server.
- Have customs rules and accounting treatment reviewed by qualified professionals.
- Decide how invoices will be transmitted to El Fatoora.
- Support Arabic text in PDF reports.
- Consider S3-compatible storage for documents.

## Author

Dhia Eddine Saied - Full Stack Developer and UI/UX Designer

* GitHub: [@dhiasaied](https://github.com/dhiasaied)
* LinkedIn: [saied-dhia](https://www.linkedin.com/in/saied-dhia)
* TikTok: [@devdhia](https://www.tiktok.com/@devdhia)

## License

© Dhia Eddine Saied — All Rights Reserved.
