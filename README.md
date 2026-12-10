# ResolveIQ

Built by Brainy Bunch for the HCLTech Future Ready AI Engineer Hackathon.

<<<<<<< HEAD
ResolveIQ is an Intelligent IT Ticket Analysis and Resolution Assistant for the HCLTech Future Ready AI Engineer Hackathon. The React frontend provides employee and analyst workspaces backed by Express and SQLite. See [PROJECT_SPEC.md](PROJECT_SPEC.md) for the prototype requirements.
=======
ResolveIQ is an Intelligent IT Ticket Analysis and Resolution Assistant for the HCLTech Future Ready AI Engineer Hackathon. This initial scaffold runs a React status page, an Express API, and a local SQLite connection. The prototype's broader requirements are listed in [PROJECT_SPEC.md](PROJECT_SPEC.md).
>>>>>>> origin/main

## Local setup

Use Node.js 22.13+ within Node 22, or Node.js 24, and npm. Run the following commands from the repository root in two PowerShell terminals. Use `npm.cmd` on Windows and `npm` on macOS or Linux. The `.env` copies are optional with default settings.

Backend terminal

```powershell
cd backend
Copy-Item .env.example .env
npm.cmd ci
npm.cmd run dev
```

Frontend terminal

```powershell
cd frontend
Copy-Item .env.example .env
npm.cmd ci
npm.cmd run dev
```

Open `http://127.0.0.1:5173` and sign in with a provisioned employee or analyst account. Employees can select **New ticket** or use **My tickets** to track requests. Analysts use **Ticket queue** for ticket workflows and **Analytics** to review ticket counts, feedback, and resolution performance. Choose **Simulated demo** in Analytics to view labelled fixture metrics. From `frontend/`, `npm run build` writes the production bundle to `dist/`. From `backend/`, `npm start` runs Express without watch mode.

## Configuration and health checks

| Location | Variable | Default |
| --- | --- | --- |
| `frontend/.env` | `API_PROXY_TARGET` | `http://127.0.0.1:5000` |
| `backend/.env` | `HOST` | `127.0.0.1` |
| `backend/.env` | `PORT` | `5000` |
| `backend/.env` | `SQLITE_PATH` | `./data/resolveiq.sqlite`, relative to `backend/` |
| `backend/.env` | `AI_SERVICE_URL` | `http://127.0.0.1:8000` |
| `backend/.env` | `AI_MODE` | `real` |
| `backend/.env` | `AI_TIMEOUT_MS` | `30000` |

Use `SQLITE_PATH=:memory:` for an ephemeral run. If the backend's port changes, update `API_PROXY_TARGET` to match.

For local AI fixtures set `AI_MODE=mock` and `NODE_ENV=development` in `backend/.env`. Automated tests can use `NODE_ENV=test`. Ticket submission saves the ticket before attempting AI analysis. If the upstream service fails, the submission still returns the ticket with a `needs_review` state. Run `npm test` from `backend/` to check this workflow with mock and failure cases. See the [API contract](docs/API_CONTRACT.md) for request formats and retry behavior.

| Request | Expected result |
| --- | --- |
| `GET http://127.0.0.1:5000/api/health` | `200` with `status: ok` when Express is listening |
| `GET http://127.0.0.1:5000/api/health/ready` | `200` with `status: ready` after a successful SQLite query, or `503` if the query fails |
| `GET http://127.0.0.1:5173/api/health/ready` | The same readiness response through the Vite proxy |

## Architecture and trade-offs

React calls Express through a same-origin `/api` proxy. Express owns application state in SQLite and calls the teammate's standalone FastAPI service over REST. Health checks cover the application and SQLite, so both application packages can start independently of FastAPI. See [ARCHITECTURE.md](ARCHITECTURE.md) for boundaries and the ticket analysis flow.

## Application database

Run these commands from `backend/`:

```powershell
npm.cmd run db:init
npm.cmd run db:seed
npm.cmd test
```

Express applies schema migrations on startup. `db:init` runs the same migration on `SQLITE_PATH` without starting Express. `db:seed` creates or reuses `backend/data/resolveiq.synthetic.sqlite`, a separate demo database with labelled synthetic tickets and a disabled demo account. To use it with Express, set `SQLITE_PATH=./data/resolveiq.synthetic.sqlite` in `backend/.env`.

## Provision demo accounts

From `backend/`, run `npm.cmd run auth:create-user` for each account. Set `ACCOUNT_EMAIL`, `ACCOUNT_DISPLAY_NAME`, `ACCOUNT_ROLE` (`employee` or `analyst`), and `ACCOUNT_PASSWORD` (at least 12 characters) in the shell. Set `ACCOUNT_ASSIGNMENT_GROUP` for an analyst who needs access to a named queue. Analysts without a group can work the unassigned queue.

```powershell
$env:ACCOUNT_EMAIL = 'analyst@example.invalid'
$env:ACCOUNT_DISPLAY_NAME = 'Demo Analyst'
$env:ACCOUNT_ROLE = 'analyst'
$env:ACCOUNT_ASSIGNMENT_GROUP = 'Service desk'
$demoPassword = Read-Host 'Password for demo account' -AsSecureString
$env:ACCOUNT_PASSWORD = [System.Net.NetworkCredential]::new('', $demoPassword).Password
try { npm.cmd run auth:create-user } finally { Remove-Item Env:ACCOUNT_PASSWORD }
```

Log in with `POST /api/auth/login` and send the returned token in the `Authorization: Bearer <token>` header. See the [API contract](docs/API_CONTRACT.md) for ticket requests and role permissions.
