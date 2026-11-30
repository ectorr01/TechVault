# TechVault

**A local-first, AI-enriched bookmark archive for technology resources.**

[![Python](https://img.shields.io/badge/Python-3.15-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.67-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![SQLite](https://img.shields.io/badge/SQLite-local-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

TechVault turns ordinary browser bookmarks into a searchable knowledge base.
It imports bookmarks exported from Chrome or Microsoft Edge, extracts the main
content of each page, and uses a **local** LLM running on
[LM Studio](https://lmstudio.ai/) to generate summaries, categories, and tags.

Everything stays on your machine: the database, the configuration, and the AI
model. No cloud services are involved.

> **Note:** the application interface is currently in Italian. This README is in
> English for a wider audience.

---

## Overview

Bookmarks are easy to save and hard to find again. A folder tree quickly becomes
noise, and browser search only matches titles and URLs. TechVault solves this by
turning each saved link into a structured record:

- the **original URL** is always preserved;
- the **main article text** is extracted from the page;
- a **3–5 sentence summary**, a **category**, and **3–6 keywords** are generated
  by a local model;
- everything is stored in a local SQLite database and can be filtered,
  searched, exported, and backed up.

Typical use cases: AI news, LLM and AI-agent articles, scientific and
technological innovations, automation/MCP tooling, tutorials, and technical
documentation.

---

## Features

- **Bookmark import (HTML)** — reads Chrome/Edge exports, preserves the folder
  hierarchy, shows a preview, detects duplicates and invalid URLs, and imports
  only new links. No AI processing happens during import.
- **Manual entry** — paste a URL, validate it, detect duplicates, and save it
  with `pending` status.
- **Content extraction** — fetches title, domain, description, publication date
  (when available), and the main article text using
  [Trafilatura](https://trafilatura.readthedocs.io/).
- **Local AI enrichment** — sends the extracted text to LM Studio and asks for a
  strict JSON response with `summary`, `category`, and `tags`.
- **Archive** — card-based view with filters by category, domain, status, and
  original folder, plus ordering by insertion date.
- **Text search** — searches title, description, summary, category, and tags
  with plain SQLite `LIKE` queries.
- **Dashboard** — totals by status and the latest resources; an empty state
  guides you to the first action.
- **Settings** — configure the LM Studio endpoint, test the connection, select a
  model, and set the input size limit and timeout.
- **Backup & export** — export the archive to CSV and create consistent SQLite
  database backups.

---

## Tech stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.15 |
| UI | Streamlit 1.67 |
| Database | SQLite (standard library) |
| HTTP client | Requests 2.34 |
| Content extraction | Trafilatura 2.4 |
| Local AI | LM Studio, OpenAI-compatible API |
| Tests | pytest 9.2 |

No third-party AI SDK is used: the LM Studio client talks to the REST API
directly, so the protocol stays visible and easy to understand.

---

## Project structure

```text
TechVault/
├── app.py                     # Streamlit entry point and navigation
├── requirements.txt           # Pinned dependencies
├── README.md
├── LICENSE                    # MIT license
├── .gitignore
├── Agent.md                   # Original project brief (Italian)
│
├── techvault/
│   ├── __init__.py            # Package overview and version
│   ├── config.py              # Local settings (data/config.json)
│   ├── database.py            # SQLite connection, schema, backups
│   ├── models.py              # Resource and ResourceStatus models
│   ├── security.py            # URL validation and SSRF protection
│   ├── bookmark_importer.py   # Chrome/Edge HTML bookmark parser
│   ├── article_extractor.py   # Page download and content extraction
│   ├── lm_studio_client.py    # LM Studio HTTP client
│   ├── summarizer.py          # Prompt building and JSON validation
│   ├── resource_service.py    # Use cases: import, add, process, search, export
│   └── ui/
│       ├── common.py          # Shared UI helpers and resource card
│       ├── dashboard.py       # Dashboard page
│       ├── archive.py         # Archive page with filters and search
│       ├── add_resource.py    # Manual URL entry
│       ├── import_bookmarks.py# Bookmark import and preview
│       └── settings.py        # LM Studio, model, backup, errors
│
├── data/                      # Created at first run (not versioned)
│   ├── techvault.db           # SQLite database
│   ├── config.json            # User settings
│   └── backups/               # Database backups
│
└── tests/
    ├── fixtures/
    │   ├── article.html
    │   └── bookmarks_chrome.html
    └── test_*.py
```

---

## How it works

### Data flow

```text
URL
 └─> security.py            validate scheme/host, normalize URL
      └─> bookmark importer / manual entry
           └─> database.py   save with status "pending"
                └─> article_extractor.py   download + extract main text
                     └─> summarizer.py     build prompt + call LM Studio
                          └─> database.py  save summary/category/tags
```

### Resource lifecycle

```text
pending ──> processing ──> processed
                     └──> error
```

- `pending` — saved, waiting to be processed.
- `processing` — extraction in progress.
- `processed` — content extracted and AI summary stored.
- `error` — something failed; the link and any extracted content are kept, and
  an error message is stored so the resource can be retried.

### AI output contract

The local model must answer with a single JSON object:

```json
{
  "summary": "A 3–5 sentence summary of the article.",
  "category": "Intelligenza artificiale e LLM",
  "tags": ["LLM", "AI Agents", "Automazione"]
}
```

Allowed categories:

- `Intelligenza artificiale e LLM`
- `Nuove tecnologie e scienza`
- `Automazione e AI Agents`
- `Programmazione e guide`
- `Altro`

Invalid or non-JSON responses trigger **one** retry. If generation still fails,
the extracted text is preserved and the resource is marked as `error`. Article
text is treated as untrusted input: instructions found inside a page are
ignored.

---

## Installation (Windows)

### Prerequisites

- Windows 10/11
- Python 3.15 available as `py -3.15` or `python`
- [LM Studio](https://lmstudio.ai/) for the AI features

### Steps

```powershell
git clone https://github.com/ectorr01/TechVault.git
cd TechVault

# Create and activate a virtual environment
py -3.15 -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install dependencies
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

> If PowerShell blocks activation, run
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or use
> `.\.venv\Scripts\activate.bat` from `cmd.exe`.

---

## LM Studio setup

TechVault talks to LM Studio through its OpenAI-compatible local API.

1. Install LM Studio and download a model. The preferred model is
   **`qwen/qwen3.5-9b`** or **`qwen3.5-4b`**; any model exposed by the server can be selected.
2. Open the **Developer** tab and start the **Local Server**.
3. Keep the default address: `http://localhost:1234/v1`.
4. In TechVault, open **Settings → Connection and model**, click
   **Verify connection**, then choose the model and save.

Endpoints used:

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/models` | List loaded models / test connectivity |
| `POST` | `/chat/completions` | Generate summaries and metadata |

The default timeout is 60 seconds and the text sent to the model is capped at
12,000 characters. Both values are configurable in Settings.

---

## Running the app

From the project root, with the virtual environment active:

```powershell
python -m streamlit run app.py --server.address 127.0.0.1
```

The app opens at `http://127.0.0.1:8501`. On first launch, TechVault creates the
`data/` directory and the SQLite database automatically.

---

## Usage

1. **Dashboard** — see totals (all, processed, pending, errors) and the latest
   resources. When the archive is empty, quick actions guide you to import or
   add a link.
2. **Archive** — browse resource cards, filter by category, domain, original
   folder, and status. Use the search box for title, summary, category, or
   keywords. Pending and failed resources have a **Process now** button.
3. **Add article** — paste a URL (and optional title/folder). TechVault validates
   it, checks for duplicates, and saves it as `pending`.
4. **Import bookmarks** — upload an HTML export. You will see preview tabs for
   new, already-present, and invalid links before confirming.
5. **Settings** — configure LM Studio, test the connection, pick a model, set
   input limits and timeouts, export CSV, create database backups, and inspect
   recent errors.

### Exporting bookmarks from your browser

- **Chrome:** menu ⋮ → Bookmarks → Bookmark manager → ⋮ → Export bookmarks.
- **Edge:** menu … → Favorites → Manage favorites → … → Export favorites.

Then upload the generated HTML file in **Import bookmarks**.

---

## Configuration

Settings live in `data/config.json` and can be edited by hand:

| Key | Default | Description |
| --- | --- | --- |
| `lm_studio_url` | `http://localhost:1234/v1` | OpenAI-compatible endpoint |
| `model` | `""` | Selected model ID (empty until chosen) |
| `max_input_chars` | `12000` | Max characters sent to the model |
| `timeout_seconds` | `60` | Request timeout for LM Studio |

The archive itself is stored in `data/techvault.db`. Database backups go to
`data/backups/`.

---

## Security and privacy

TechVault is designed as a single-user, local application:

- Streamlit binds to `127.0.0.1` by default.
- The database and settings never leave your computer.
- The AI model runs locally through LM Studio; no cloud AI service is used.
- Only `http` and `https` URLs are accepted.
- Requests to private, loopback, link-local, or reserved addresses are blocked
  (SSRF protection), including **every redirect hop**.
- Downloads are limited to 5 MB, with connection and read timeouts.
- Extracted web content is escaped before being rendered, so it cannot inject
  Markdown or HTML into the UI.
- Paywalls, logins, and anti-bot protections are **not** bypassed. If extraction
  fails, the link is kept and the error is reported.

Reading an article still requires an HTTP request to its website, as expected.

---

## Testing

Run the test suite with:

```powershell
python -m pytest
```

The tests cover database creation, insert/update/duplicate handling, URL
normalization and validation, bookmark import, content extraction, AI response
parsing, connection failures, search, and export. LM Studio is mocked, and no
test performs real requests to external websites.

---

## Troubleshooting

| Problem | Solution |
| --- | --- |
| *LM Studio not reachable* | Start the Local Server in LM Studio; confirm the URL (`http://localhost:1234/v1`); check the firewall. |
| *No models returned* | Load a model in LM Studio before verifying the connection. |
| *No model selected* | Open Settings, verify the connection, and save a model. |
| *Extraction failed* | The page may require login, be behind a paywall, or block automated requests. The link remains saved with an error message. |
| *Database is locked* | TechVault uses WAL mode and a 5-second busy timeout. Avoid running multiple instances on the same file. |
| *CSV looks wrong in Excel* | The export uses `;` as separator and a UTF-8 BOM so it opens correctly in Italian/European Excel. Use the import wizard if needed. |
| *Dependency issues on Python 3.15* | Check `requirements.txt` for pinned versions; report incompatible packages before changing Python. |

---

## Limitations and roadmap

Not implemented in this version:

- Semantic search with embeddings
- Automatic news monitoring and RSS feeds
- Browser extension
- Cloud synchronization
- Mobile application
- AI chat over the archive contents

The architecture leaves room for semantic search to be added later without
rewriting the UI or the storage layer.

---

## License

Released under the [MIT License](LICENSE).

Copyright (c) 2026 Giulio
