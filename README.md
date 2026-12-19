# FirstGear

FirstGear is a driving school management scaffold for the journey from student signup to driving licence issuance. The [MVP addendum](FIRSTGEAR_MVP_ADDENDUM.md) describes the intended workflows.

## Project structure

| Path | Purpose |
| --- | --- |
| `backend/app/main.py` | FastAPI entry point and process health check. |
| `backend/app/modules/` | Feature-level HTTP endpoints, schemas, business logic and PostgreSQL models. |
| `backend/app/api/`, `backend/app/core/`, `backend/app/db/` | Shared routing, access control, configuration and persistence. |
| `backend/app/integrations/` | Replaceable RTO, document storage, notification, telephony and map adapters. |
| `backend/migrations/` | Placeholders for Alembic setup and schema revisions. |
| `frontend/src/app/` and `frontend/src/api/` | React app shell, routing and shared API client. |
| `frontend/src/features/` | Student, instructor and staff screen placeholders grouped by feature. |
| `compose.yaml` and `.env.example` | Optional local PostgreSQL setup. |

The current scaffold exposes one API endpoint and a minimal React page. Feature files describe their intended responsibilities. Authentication, business workflows, database models and migrations are pending implementation. The API health endpoint checks the process only.

## Run locally

From the repository root, set up the API in a Python virtual environment.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ./backend
python -m uvicorn app.main:app --reload --reload-dir backend
```

Open `http://127.0.0.1:8000/health` for the health check or `http://127.0.0.1:8000/docs` for the API documentation.

In another terminal, start the web shell.

```sh
cd frontend
npm install
npm run dev
```

To start PostgreSQL when working on persistence, run `cp .env.example .env` once and then `docker compose up -d postgres` from the repository root. Update `DATABASE_URL` alongside any changes to the local PostgreSQL credentials or port. The API shell starts without PostgreSQL.
