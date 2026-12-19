# Running and deploying SENTRY

> SENTRY is a hackathon prototype that runs on synthetic data. It has **no authentication**, and it is **not deployed**
> anywhere. This page explains how to run it locally and what would need to change before any hosted deployment.

## 1. Local run (recommended for judges)

Follow [Installation](../README.md#installation) in the main README. In short:

| Part | Command (from its folder) | URL |
|---|---|---|
| Backend | `python -m uvicorn app.main:app --reload` | http://127.0.0.1:8000 (Swagger at `/docs`) |
| Frontend | `npm run dev` | http://localhost:5173 |

The frontend needs `VITE_API_BASE_URL` (see `frontend/.env.example`). The backend allows browser requests from ports
5173 and 3000 on `localhost` and `127.0.0.1` by default; change `FIN06_CORS_ORIGINS` for other origins.

## 2. Production build of the frontend

```bash
cd frontend
npm ci
npm run build      # type check, then Vite build into frontend/dist
npm run preview    # serve the build locally on port 4173
```

`VITE_API_BASE_URL` is read **at build time**, so set it before `npm run build`. `frontend/vercel.json` contains
single-page-app rewrites for static hosting; it does not deploy anything by itself.

## 3. Backend configuration

All settings use the `FIN06_` prefix and can be set in `backend/.env` or as environment variables. See
`backend/.env.example` and the [environment variable table](../README.md#installation).

| Setting | Local default | Before any shared or hosted use |
|---|---|---|
| `FIN06_PSEUDONYM_SECRET` | development value | Set a long random secret and keep it out of Git |
| `FIN06_DATABASE_URL` | SQLite file in `backend/data/` | A managed database; the SQLite audit triggers do not exist on other databases |
| `FIN06_CORS_ORIGINS` | localhost ports 5173 and 3000 | Only the real frontend origin |
| `FIN06_AUTO_GENERATE_ON_STARTUP` | `true` | Decide whether a fresh instance should generate data |

## 4. What a hosted deployment would still need

These are not implemented:

- Authentication and authorisation for analysts and API clients (the analyst identity is simulated).
- HTTPS, rate limiting and request size limits in front of the API.
- A detection worker outside the web process (today one background thread runs inside the API process).
- A database with backups, migrations and database-level protection for the audit tables.
- Monitoring and log retention.

## 5. Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request:

- **Backend:** installs `backend/requirements.txt` on Python 3.13 and runs `python -m pytest`.
- **Frontend:** installs with `npm ci` on Node.js 22, then runs the type check, ESLint and the production build.

The workflow uses no secrets and deploys nothing.

## 6. Files that are never committed

`.gitignore` excludes local environment files (`.env`, `.env.local`), SQLite databases (`*.db`, `backend/data/`),
virtual environments, `node_modules/`, build output (`dist/`), caches, logs and editor files. A fresh clone generates
its own synthetic dataset on first start.
