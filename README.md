# CinemaSeat

[![CI](https://github.com/anindya357/CinemaSeat-Project/actions/workflows/ci.yml/badge.svg)](https://github.com/anindya357/CinemaSeat-Project/actions/workflows/ci.yml)

CinemaSeat is Team OMA's concurrency-safe cinema ticket booking system for the Poridhi hackathon. PostgreSQL makes seat ownership decisions atomically, FastAPI exposes a stateless API, and a separate worker isolates unreliable OTP/payment gateway work.

## Current status

Phases 0–9 are complete, and Phase 10 CI/CD automation is implemented. The application supports catalog browsing, atomic seat holds, expiry,
OTP verification, asynchronous payments, idempotent callbacks and refunds, a responsive React
booking flow, a production-style container stack behind Nginx, Redis read caching, and isolated automated
quality gates.

## Stack

- FastAPI and Python 3.10+
- React 18, TypeScript, and Vite
- PostgreSQL 16
- Redis 7.4
- Docker Compose and Nginx
- GitHub Actions

## Architecture overview

```mermaid
flowchart LR
    Browser[Browser] -->|one public origin| Nginx[Nginx]
    Nginx -->|static application| Frontend[React frontend]
    Nginx -->|/api and /health| API[FastAPI backend]
    API -->|catalog and seat-map cache| Redis[(Redis)]
    API -->|authoritative transactions| Postgres[(PostgreSQL)]
    API -->|OTP send and verify| Gateway[OTP/payment gateway]
    Worker[Background worker] -->|claim jobs and expire holds| Postgres
    Worker -->|charge and refund| Gateway
    Gateway -->|signed payment callback| API
```

PostgreSQL is the system of record. Seat holds use one conditional database update, so concurrent
buyers cannot oversell a seat. Redis only accelerates read-heavy catalog and seat-map requests and
fails open to PostgreSQL. Payment initiation stores a durable job before returning; the worker
performs gateway calls and retries independently. Gateway callbacks are authenticated and
idempotent, including late-success refund handling.

The complete component, state, and failure-mode design is in
[`CINEMASEAT_END_TO_END_DESIGN.md`](CINEMASEAT_END_TO_END_DESIGN.md), with implementation choices
recorded in [`DECISIONS.md`](DECISIONS.md).

## Local setup

Prerequisites:

- Git.
- Docker Desktop, or Docker Engine with the Compose v2 plugin.
- Available local ports `8080`, `5433`, `6379`, and `9000`.

From a clean machine:

```bash
git clone https://github.com/anindya357/CinemaSeat-Project.git
cd CinemaSeat-Project
cp .env.example .env  # Optional for local overrides
docker compose up -d --build
docker compose ps
curl --fail http://localhost:8080/health
```

On PowerShell, use `Copy-Item .env.example .env` instead of `cp`. Open
`http://localhost:8080`; the deterministic local gateway accepts OTP `123456`. Migrations and
idempotent seed data run automatically before the API starts.

Stop the stack with:

```bash
docker compose down
```

PostgreSQL data survives a normal shutdown. Use `docker compose down --volumes` only when you
intentionally want to delete local database data.

### Complete-stack operations

For subsequent foreground starts, run:

```bash
docker compose up --build
```

Open `http://localhost:8080`. Nginx is the only public application origin: it serves the frontend
and proxies `/api/` and `/health` to the backend. The stack contains PostgreSQL, Redis, the supplied
mock gateway, the FastAPI backend, the background worker, the production frontend, and Nginx. Database
migrations and idempotent seed data are applied automatically before the API starts. In the default
deterministic gateway mode, use OTP `123456`.

Useful operations:

```bash
docker compose ps
docker compose logs -f backend worker nginx
docker compose stop gateway
docker compose start gateway
docker compose down
```

Stopping only `gateway` does not affect health, catalog, seat-map, or hold endpoints. Persistent
PostgreSQL data is retained by `docker compose down`; add `--volumes` only when you intentionally
want to delete local database data.

## Redis read cache

Redis reduces repeated PostgreSQL reads during browsing and seat-map polling. It is strictly an
accelerator: PostgreSQL remains the sole authority for seat claims, booking states, OTP, payments,
callbacks, and jobs.

Default cache policy:

- Movie list: 60 seconds.
- Movie showtimes: 30 seconds.
- Seat map: 1 second, with immediate invalidation after a hold, lazy/worker expiration, or seat
  confirmation.
- Cold concurrent misses: coalesced with a short Redis lock so one request loads PostgreSQL while
  peers reuse the result.
- Redis errors: fail open to PostgreSQL after a 50 ms socket budget, with a five-second circuit
  breaker to prevent retry/log storms.

The Redis container is non-persistent, capped at 128 MB, and uses `allkeys-lru`; losing the entire
cache is safe. Stop it with `docker compose stop redis` to exercise fallback behavior, then restart
it with `docker compose start redis`. Configure TTLs, timeouts, pool size, and key prefix using the
`CACHE_*` and `REDIS_*` values in `.env.example`.

## Local development

### Configuration

Copy `.env.example` to `.env` and adjust values when necessary. The checked-in defaults are suitable for local development; never commit the generated `.env` file.

### Infrastructure for host development

```bash
docker compose up -d postgres redis gateway
```

This starts PostgreSQL on host port `5433`, Redis on `6379`, and the supplied mock gateway on
`9000`. PostgreSQL still listens on `5432` inside the Compose network.

### Backend

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate
python -m pip install -e ".[dev]"
python -m scripts.bootstrap
uvicorn app.main:app --reload
```

`scripts.bootstrap` upgrades the database to the latest Alembic revision and safely inserts any
missing seed rows. It is designed to be run repeatedly. To validate the Phase 1 schema and seed
invariants, run `python -m scripts.verify_phase1` from `backend/`.

Stable load-test target:

```text
Showtime: a55dbb5e-f3e8-516c-8d6e-bafcdda41da1
Seat F12: 3839a8d5-3016-577f-94d2-af93595e64d2
```

Verify:

```bash
curl http://localhost:8000/health
```

Expected response:

```json
{"status":"ok"}
```

### Implemented booking API

```text
GET  /api/v1/movies
GET  /api/v1/movies/{movie_id}/showtimes
GET  /api/v1/showtimes/{showtime_id}/seats
POST /api/v1/showtimes/{showtime_id}/holds
GET  /api/v1/bookings/{booking_id}
POST /api/v1/bookings/{booking_id}/otp/send
POST /api/v1/bookings/{booking_id}/otp/verify
POST /api/v1/bookings/{booking_id}/pay
GET  /api/v1/bookings/{booking_id}/payment
```

The local gateway defaults to deterministic mode, where the OTP is `123456`. Set
`GATEWAY_MOCK_MODE` to an empty value to exercise its normal randomized/chaos behavior.

The seeded load-test target is listed below. Discover its seat map with:

```bash
curl http://localhost:8000/api/v1/showtimes/a55dbb5e-f3e8-516c-8d6e-bafcdda41da1/seats
```

Run all current backend tests with:

```bash
cd backend
.venv/Scripts/python -m pytest tests -q
```

Run the hold-expiration worker locally in a separate terminal:

```bash
cd backend
.venv/Scripts/python -m app.worker
```

`HOLD_TTL_SECONDS` controls hold duration and `HOLD_CLEANUP_INTERVAL_SECONDS` controls how often
the worker persists cleanup. Correctness does not depend on the worker: seat maps, new claims,
booking polling, OTP/payment guards, and callback guards all apply lazy database-time expiry rules.

Payment initiation only writes a payment attempt and `CHARGE` job transactionally, so `/pay`
returns `202` without contacting the gateway. The worker claims jobs with
`FOR UPDATE SKIP LOCKED`, uses the payment reference as the gateway idempotency key, and applies
the configured retry delays. `GET /api/v1/bookings/{booking_id}/payment` exposes job attempts,
next retry time, and the latest error for demo/operational inspection.

Payment callbacks are idempotent at both the gateway-event and business-state layers. A valid
owned hold becomes `BOOKED`; a late success becomes `REFUND_PENDING` and queues one retryable
refund without taking the seat from its current owner. Gateway callbacks are authenticated using
the raw-body HMAC in `X-Signature`; keep `GATEWAY_SECRET` equal on both services. To run the live
gateway-mode verification, start the API on port `8010`, then run:

```bash
cd backend
.venv/Scripts/python -m scripts.verify_phase6
```

During host-based backend development, `PAYMENT_CALLBACK_URL` uses `host.docker.internal`, which
is reachable from the gateway container. In the complete Compose stack it is configured as
`http://backend:8000/api/v1/payments/callback`, using internal Docker DNS rather than `localhost`.

### Frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` for the Vite development server. The production container build is
available through Nginx at `http://localhost:8080`.

## Automated quality gates

Run every backend and frontend gate against a fresh, disposable PostgreSQL database and a
deterministic gateway from the repository root:

```powershell
.\scripts\quality.ps1
```

On macOS or Linux:

```bash
sh ./scripts/quality.sh
```

The command builds dedicated test targets, applies all migrations and seed data to a PostgreSQL
`tmpfs`, starts an isolated Redis cache, and runs Ruff lint/format checks, Mypy, the complete
PostgreSQL/Redis pytest suite, Alembic drift
detection, ESLint, strict TypeScript checking, Vitest component tests, and the Vite production
build. The isolated `cinemaseat-quality` containers and database are removed on success or failure;
the normal development database is never used. The concurrency suite also asserts the active
driver is `postgresql+asyncpg`, so SQLite or an in-memory substitute cannot silently pass it.

For a faster check using already-installed host dependencies, run:

```bash
cd backend
.venv/Scripts/python -m ruff check app tests scripts
.venv/Scripts/python -m ruff format --check app tests scripts
.venv/Scripts/python -m mypy app
.venv/Scripts/python -m pytest tests -q -ra
cd ../frontend
npm run check
```

## Continuous integration

GitHub Actions runs backend linting, type checks, unit tests, PostgreSQL/Redis integration tests,
Alembic drift detection, frontend lint/type/test/build checks, and a complete Compose image build
for every push and pull request. See [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

## Version control and repository hygiene

The project is version-controlled in the
[`anindya357/CinemaSeat-Project`](https://github.com/anindya357/CinemaSeat-Project) Git repository.
The local `main` branch tracks `origin/main`, and CI validates pushes and pull requests.

- `.gitignore` excludes `.env*` except `.env.example`, private-key formats, virtual environments,
  dependency directories, caches, logs, coverage, and generated builds.
- `.gitattributes` preserves Linux-compatible line endings for shell scripts, workflows,
  Dockerfiles, and Python files.
- Production configuration is injected from GitHub secrets and is never added to release archives
  from the working tree; deployment archives contain tracked files only.
- Feature work should use a branch and pull request, with CI required before merge. Configure a
  GitHub `main` branch protection rule requiring the `Backend checks`, `Frontend checks`, and
  `Build Compose stack` jobs to enforce this at the hosting layer.

Useful checks before committing:

```bash
git status --short
git diff --check
git check-ignore -v .env frontend/node_modules backend/.venv
```

## Deployment guide

After CI succeeds on `main`, [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) can
deploy that exact verified commit to a Poridhi VM. CD remains safely disabled until the repository
variable `PORIDHI_DEPLOY_ENABLED=true` and the documented production secrets are configured. It
uses versioned releases, keeps `.env` outside Git, verifies `/health` locally and from a
GitHub-hosted runner, and rolls back when verification fails.

Deployment setup, required secrets, public verification, and the rollback procedure are documented
in [`DEPLOYMENT.md`](DEPLOYMENT.md).

Deployment summary:

1. Provision an Ubuntu/Debian Poridhi VM with
   [`scripts/provision-poridhi-vm.sh`](scripts/provision-poridhi-vm.sh).
2. Create the protected GitHub `production` environment for SSH and production `.env` secrets.
   Add deployment paths, ports, public URL, and the enable flag as repository-level Actions
   variables, as detailed in [`DEPLOYMENT.md`](DEPLOYMENT.md).
3. Set the repository variable `PORIDHI_DEPLOY_ENABLED=true`. A successful CI run on `main` then
   deploys its exact commit.
4. The deployment is successful only after local and public `/health` checks pass. Failure requests
   rollback to the preceding healthy release using [`scripts/rollback.sh`](scripts/rollback.sh).

**Public demo:** pending Poridhi VM credentials, DNS/IP, and GitHub production-environment
configuration. Replace this line with the deployed URL after the first verified deployment.

## Known limitations

- No tests are intentionally skipped. Both the isolated pytest and Vitest runs currently complete
  with zero skips.
- Frontend coverage is component-level for the server-synchronized hold timer and every visible
  payment/refund state. Full browser automation is deferred; `scripts.verify_phase7` provides the
  current HTTP end-to-end booking-flow check.
- As of 2026-08-08, `npm audit --omit=dev` reports zero production vulnerabilities. The complete
  audit reports five advisories in the Vite/Vitest development toolchain; npm's proposed fix is a
  breaking Vite major upgrade, so it is deferred instead of being force-applied. Node dependencies
  are not copied into the production Nginx image.

## API documentation

All domain endpoints use JSON under `/api/v1`. Money values are integer minor units and timestamps
are timezone-aware ISO 8601 values. Errors use the standard envelope
`{"error":{"code":"...","message":"...","details":{}}}`.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Fast health check independent of Redis and the gateway |
| `GET` | `/api/v1/movies` | List movies |
| `GET` | `/api/v1/movies/{movie_id}/showtimes` | List a movie's future showtimes |
| `GET` | `/api/v1/showtimes/{showtime_id}/seats` | Read prices and logical seat availability |
| `POST` | `/api/v1/showtimes/{showtime_id}/holds` | Atomically hold one seat |
| `GET` | `/api/v1/bookings/{booking_id}` | Poll booking state |
| `POST` | `/api/v1/bookings/{booking_id}/otp/send` | Send an OTP challenge |
| `POST` | `/api/v1/bookings/{booking_id}/otp/verify` | Verify the active OTP challenge |
| `POST` | `/api/v1/bookings/{booking_id}/pay` | Enqueue asynchronous payment |
| `GET` | `/api/v1/bookings/{booking_id}/payment` | Inspect payment/job progress |
| `POST` | `/api/v1/payments/callback` | Receive an authenticated, idempotent gateway event |

Request/response bodies, status codes, state values, callback authentication, caching semantics,
and the complete error contract are documented in
[`backend/API_CONTRACT.md`](backend/API_CONTRACT.md).

## Documentation still planned

- Public deployed URL after Poridhi infrastructure access is configured.
