# perfTrack

**perfTrack** is a sandboxed software performance benchmarking and regression-detection platform. Developers can upload ZIP archives of different software versions—whether or not they include a `benchmark` folder or `benchmark.py`—run isolated multi-iteration benchmarks inside Docker containers, track CPU/RAM/execution-time trends live, and export run-specific CSV and PDF reports.

---

## Features

- **Any-Project ZIP Benchmarking**: Automatically detects and benchmarks Python (FastAPI, Flask, Starlette, Django, pytest suites, CLI scripts, library modules), Node.js / TypeScript (web servers, `npm test`, `npm start`, `npm run build`, standalone scripts), Java (Maven, Gradle, standalone `.java`), static web (`index.html`), shell scripts, or generic projects—as well as explicit `benchmark.py` or `benchmark/` subfolders.
- **Isolated Docker Sandbox**: Runs dependency installation in a network-enabled install container and executes benchmarks in a network-disabled (`--network=none`), resource-bounded container with CPU and peak-RSS sampling.
- **Automated Regression Detection**: Compares baseline vs. candidate median execution time across configurable iterations and regression thresholds (`Completed` vs. `Regression Detected`).
- **Live Analytics & Per-Run Reports**: Updates Execution Time, CPU%, and RAM charts automatically when runs finish, and exports per-benchmark-run **CSV** and **PDF** reports with run-specific summary analytics and per-iteration telemetry.
- **Developer Authentication & Isolation**: `bcrypt` password hashing, HS256 JWT + database-backed revocable sessions (`user_sessions`), and per-developer project/run/analytics isolation.

---

## Tech Stack

- **Backend**: FastAPI, SQLAlchemy, PyMySQL, `bcrypt`, `python-jose`, `psutil`
- **Database**: MySQL
- **Sandbox**: Docker (`python:3.15-slim` with Node.js/npm and OpenJDK/Maven)
- **Frontend**: React, Vite, Recharts, `jspdf`, `jspdf-autotable`

---

## Prerequisites

- **Python** 3.11+ (tested with Python 3.15)
- **Node.js** 18+ and **npm**
- **MySQL** server running locally or remotely
- **Docker** (Docker Desktop on Windows/macOS or Docker Engine on Linux)

---

## Setup & Installation

### 1. Create the MySQL Database

```sql
CREATE DATABASE perftrack;
```

### 2. Configure Environment Variables

Copy the example environment files and update them with your local credentials:

```powershell
Copy-Item .env.example .env
Copy-Item frontend\.env.example frontend\.env
```

Edit `.env` at the project root:
- Set `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, and `DB_NAME` (or `DATABASE_URL`).
- Set `PERFTRACK_SECRET_KEY` to a strong random string:
  ```powershell
  python -c "import secrets; print(secrets.token_urlsafe(48))"
  ```

### 3. Build the Sandbox Docker Image

Make sure Docker is running, then build `perftrack-sandbox`:

```powershell
docker build -t perftrack-sandbox backend/sandbox
```

### 4. Set Up and Start the Backend

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

On startup, the backend automatically creates all required tables (`users`, `user_sessions`, `projects`, `project_versions`, `benchmark_runs`, `benchmark_results`).

### 5. Set Up and Start the Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser, create a developer account, and start benchmarking.

---

## Project Structure

```text
perfTrack/
├── .env.example                # Backend environment variable template
├── .gitignore                  # Excludes .env, venvs, node_modules, uploads, dist
├── requirements.txt            # Python dependencies
├── backend/
│   ├── requirements.txt        # Synced backend Python dependencies
│   ├── app/
│   │   ├── auth.py             # bcrypt hashing, JWT & DB session validation
│   │   ├── config.py           # Zero-dependency .env loader
│   │   ├── database.py         # SQLAlchemy engine & session setup
│   │   ├── main.py             # FastAPI routes, upload validation & run orchestrator
│   │   ├── models.py           # ORM models (User, UserSession, Project, etc.)
│   │   └── runner.py           # Host-side ZIP extractor, detector & Docker orchestrator
│   └── sandbox/
│       ├── Dockerfile          # Sandbox image definition
│       ├── runner.py           # Container-side auto-detection & workload runner
│       └── legacy_runner.py    # Container-side runner for explicit benchmark.py
└── frontend/
    ├── .env.example            # Frontend API base URL template
    ├── package.json
    └── src/
        ├── api.js              # Authenticated API client & session token helpers
        ├── App.jsx             # Auth UI, dashboard, runs, analytics & CSV/PDF reports
        └── App.css             # Responsive dashboard and auth styles
```
