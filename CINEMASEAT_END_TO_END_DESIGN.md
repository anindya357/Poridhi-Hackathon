# CinemaSeat — End-to-End Hackathon Web App Design

> **Stack**: FastAPI + React/Vite + PostgreSQL + Docker Compose + Nginx + GitHub Actions + Poridhi VM
>
> **Scope philosophy**: Build the smallest system that is easy to explain, hard to double-book, reproducible from a clean clone, and demonstrably resilient to the provided unreliable payment/OTP gateway.
>
> **Note**: This plan interprets “React + Vite for backend” as **React + Vite for the frontend** and **FastAPI for the backend**.

---

## 1. Goal

Build a cinema ticket booking system that can:

- Browse movies, theatres, and showtimes.
- Show a live-enough seat map for a showtime.
- Hold a seat for a configurable TTL.
- Send and verify OTP using the provided gateway.
- Start payment asynchronously using the provided gateway.
- Process delayed, failed, duplicated, timed-out, and racing gateway callbacks safely.
- Automatically release abandoned holds.
- Guarantee **zero double-booking** under concurrent requests.
- Run from a clean clone with `docker compose up`.
- Pass CI, deploy to a public URL, and produce clear load-test evidence.

The hackathon explicitly prioritizes the core booking path, correctness under concurrency, containerization, tests, and deployment over feature count or UI polish.

---

## 2. Recommended Architecture

Use a **modular monolith + separate worker process + PostgreSQL**.

Do **not** split the domain into many microservices during the hackathon. The problem allows service boundaries to be your choice, and a modular monolith is the most practical way to keep transactions simple while still meeting the Engineering Expectations for separation of concerns.

```mermaid
flowchart LR
    U[Browser] --> N[Nginx]
    N --> F[React + Vite Frontend]
    N --> A[FastAPI API]

    A --> P[(PostgreSQL)]
    W[Python Worker] --> P

    W --> G[Provided Payment + OTP Gateway]
    A --> G
    G --> A

    subgraph FastAPI Codebase
      A1[Catalog]
      A2[Showtimes / Seats]
      A3[Holds / Bookings]
      A4[OTP]
      A5[Payments]
      A6[Callbacks]
      A7[Health]
    end
```

### Why this architecture

- **PostgreSQL is the source of truth** for seat ownership.
- **FastAPI is stateless**, so another API replica can be added later.
- **Worker is isolated** from user-facing requests and handles unreliable gateway calls.
- **No Redis/RabbitMQ is required**; use a PostgreSQL-backed jobs table to reduce moving parts.
- **Nginx exposes one public base URL** to the browser.
- **React polls** seat/booking state instead of using WebSockets; this is sufficient for a hackathon and much simpler.

---

## 3. Practical Hackathon Invariants

These are the rules the implementation must never violate.

### Invariant 1 — One authoritative row per showtime seat

For every `(showtime_id, seat_id)`, there is exactly one `show_seats` row.

```text
UNIQUE(showtime_id, seat_id)
```

Never represent multiple holds by inserting multiple seat-state rows.

### Invariant 2 — A seat can have at most one current owner

A show seat is one of:

```text
AVAILABLE
HELD
BOOKED
```

Only the database may decide the transition.

### Invariant 3 — Holding a seat is atomic

The hold operation must be one atomic database update that succeeds only when the seat is:

- `AVAILABLE`, or
- `HELD` but already expired.

Exactly one request wins a race for the same seat.

### Invariant 4 — BOOKED is terminal for this hackathon

Once a show seat becomes `BOOKED`, no normal hold-expiration logic may make it `AVAILABLE` again.

### Invariant 5 — Hold TTL is configuration, not code

`HOLD_TTL_SECONDS` comes from the environment.

### Invariant 6 — Payment initiation is asynchronous

The browser-facing `/pay` request must not wait for the final gateway result.

### Invariant 7 — Gateway callbacks are idempotent

`event_id` is unique. Reprocessing the same callback must not:

- confirm twice,
- create a second payment,
- double-count revenue,
- enqueue duplicate refunds.

### Invariant 8 — A late success cannot steal an expired seat

If payment succeeds after the original hold is no longer valid, do **not** confirm the booking. Queue a refund instead.

### Invariant 9 — Money is calculated server-side

Never trust `amount` from the frontend. Read the authoritative seat/showtime price from PostgreSQL.

### Invariant 10 — Health is independent of the gateway

`GET /health` must remain fast and return `200` even while the provided gateway is unavailable.

### Invariant 11 — Errors are clean business outcomes

Expected contention is not a server error.

Example:

```text
Seat already held/booked -> 409 Conflict
```

not `500`.

### Invariant 12 — Clean-clone reproducibility

Everything required to run the stack must live in the repository or be pulled by Docker Compose.

---

## 4. Domain State Machines

### 4.1 Seat state

```mermaid
stateDiagram-v2
    [*] --> AVAILABLE
    AVAILABLE --> HELD: hold succeeds
    HELD --> AVAILABLE: TTL expires
    HELD --> BOOKED: payment success while hold is valid
    BOOKED --> BOOKED: terminal for hackathon scope
```

### 4.2 Booking state

Recommended states:

```text
HELD
OTP_VERIFIED
PAYMENT_PENDING
CONFIRMED
PAYMENT_FAILED
EXPIRED
REFUND_PENDING
REFUNDED
```

Recommended transitions:

```mermaid
stateDiagram-v2
    [*] --> HELD
    HELD --> OTP_VERIFIED: OTP verified
    HELD --> EXPIRED: hold expires
    OTP_VERIFIED --> PAYMENT_PENDING: pay requested
    OTP_VERIFIED --> EXPIRED: hold expires
    PAYMENT_PENDING --> CONFIRMED: callback SUCCEEDED + hold still owned
    PAYMENT_PENDING --> PAYMENT_FAILED: callback FAILED
    PAYMENT_PENDING --> REFUND_PENDING: callback SUCCEEDED but hold no longer valid
    REFUND_PENDING --> REFUNDED: refund callback/status
```

Keep the state machine explicit and centralized.

---

## 5. Repository Layout

```text
cinemaseat/
├── README.md
├── DECISIONS.md
├── .env.example
├── .gitignore
├── docker-compose.yml
├── Makefile                         # optional but helpful
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt             # or pyproject.toml
│   ├── alembic.ini
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── common/
│   │   │   ├── errors.py
│   │   │   ├── logging.py
│   │   │   └── request_id.py
│   │   ├── catalog/
│   │   │   ├── models.py
│   │   │   ├── schemas.py
│   │   │   ├── service.py
│   │   │   └── router.py
│   │   ├── showtimes/
│   │   ├── bookings/
│   │   ├── otp/
│   │   ├── payments/
│   │   ├── jobs/
│   │   └── health/
│   ├── worker.py
│   ├── migrations/
│   ├── scripts/
│   │   └── seed.py
│   └── tests/
│       ├── unit/
│       └── integration/
├── frontend/
│   ├── Dockerfile
│   ├── package.json
│   ├── vite.config.ts
│   └── src/
│       ├── api/
│       ├── components/
│       ├── pages/
│       ├── hooks/
│       └── types/
├── nginx/
│   └── nginx.conf
├── load-tests/
│   ├── scenario-a-one-seat.js
│   ├── scenario-b-expiry.md
│   └── scenario-c-ramp.js
└── .github/
    └── workflows/
        ├── ci.yml
        └── deploy.yml
```

This directly addresses the Engineering Expectations requirement for modular, well-organized code instead of a single-file monolith.

---

## 6. PostgreSQL Data Model

Use UUIDs or compact string IDs. UUIDs are easy and safe.

### 6.1 `movies`

```text
id UUID PK
title VARCHAR NOT NULL
duration_minutes INT
poster_url VARCHAR NULL
created_at TIMESTAMPTZ
```

### 6.2 `theatres`

```text
id UUID PK
name VARCHAR NOT NULL
location VARCHAR NOT NULL
```

### 6.3 `screens`

```text
id UUID PK
theatre_id UUID FK -> theatres.id
name VARCHAR NOT NULL
```

### 6.4 `seats`

Physical seat definition for a screen.

```text
id UUID PK
screen_id UUID FK -> screens.id
row_label VARCHAR NOT NULL
seat_number INT NOT NULL

UNIQUE(screen_id, row_label, seat_number)
```

### 6.5 `showtimes`

```text
id UUID PK
movie_id UUID FK -> movies.id
screen_id UUID FK -> screens.id
starts_at TIMESTAMPTZ NOT NULL
created_at TIMESTAMPTZ
```

### 6.6 `show_seats`

This is the critical concurrency table.

```text
id UUID PK
showtime_id UUID FK -> showtimes.id
seat_id UUID FK -> seats.id
price_minor INT NOT NULL               # e.g. 45000 paisa or agreed unit
currency VARCHAR NOT NULL DEFAULT 'BDT'
status VARCHAR NOT NULL                 # AVAILABLE | HELD | BOOKED
held_until TIMESTAMPTZ NULL
booking_id UUID NULL
updated_at TIMESTAMPTZ NOT NULL

UNIQUE(showtime_id, seat_id)
```

Recommended indexes:

```sql
CREATE INDEX idx_show_seats_showtime
ON show_seats(showtime_id);

CREATE INDEX idx_show_seats_expired_holds
ON show_seats(held_until)
WHERE status = 'HELD';
```

### 6.7 `bookings`

```text
id UUID PK
booking_ref VARCHAR UNIQUE NOT NULL
showtime_id UUID FK
seat_id UUID FK
phone VARCHAR NULL
status VARCHAR NOT NULL
hold_expires_at TIMESTAMPTZ NOT NULL
otp_verified_at TIMESTAMPTZ NULL
created_at TIMESTAMPTZ NOT NULL
updated_at TIMESTAMPTZ NOT NULL
```

### 6.8 `payment_attempts`

```text
id UUID PK
booking_id UUID FK
payment_ref VARCHAR UNIQUE NOT NULL      # your internal ref
gateway_payment_id VARCHAR UNIQUE NULL
amount_minor INT NOT NULL
currency VARCHAR NOT NULL
status VARCHAR NOT NULL                  # CREATED/PENDING/SUCCEEDED/FAILED/etc.
created_at TIMESTAMPTZ
updated_at TIMESTAMPTZ
```

### 6.9 `payment_events`

Used for callback idempotency.

```text
id UUID PK
event_id VARCHAR UNIQUE NOT NULL
gateway_payment_id VARCHAR
booking_ref VARCHAR
status VARCHAR NOT NULL
amount_minor INT NULL
payload JSONB NOT NULL
processed_at TIMESTAMPTZ
created_at TIMESTAMPTZ
```

### 6.10 `otp_challenges`

```text
id UUID PK
booking_id UUID FK
phone VARCHAR NOT NULL
ref VARCHAR UNIQUE NOT NULL
verified BOOLEAN NOT NULL DEFAULT FALSE
created_at TIMESTAMPTZ
verified_at TIMESTAMPTZ NULL
```

### 6.11 `jobs`

A very small PostgreSQL-backed queue.

```text
id UUID PK
type VARCHAR NOT NULL                    # CHARGE / REFUND / EXPIRE_HOLDS
payload JSONB NOT NULL
status VARCHAR NOT NULL                  # PENDING/RUNNING/DONE/FAILED
attempts INT NOT NULL DEFAULT 0
next_attempt_at TIMESTAMPTZ NOT NULL
last_error TEXT NULL
created_at TIMESTAMPTZ
updated_at TIMESTAMPTZ
```

Claim jobs with:

```sql
SELECT id
FROM jobs
WHERE status = 'PENDING'
  AND next_attempt_at <= NOW()
ORDER BY created_at
FOR UPDATE SKIP LOCKED
LIMIT 1;
```

This lets you run one or more workers without adding Redis.

---

## 7. Atomic Seat Hold Design

This is the single most important function.

### 7.1 API behavior

```http
POST /api/v1/showtimes/{showtime_id}/holds
Content-Type: application/json

{
  "seat_id": "<uuid>"
}
```

### 7.2 Transaction

1. Create a booking ID/ref in application memory.
2. Run one atomic `UPDATE ... RETURNING` against `show_seats`.
3. If zero rows return, return `409`.
4. If one row returns, insert the corresponding `bookings` row in the same transaction.
5. Commit.

Conceptual SQL:

```sql
UPDATE show_seats
SET
    status = 'HELD',
    held_until = NOW() + (:hold_ttl_seconds * INTERVAL '1 second'),
    booking_id = :booking_id,
    updated_at = NOW()
WHERE showtime_id = :showtime_id
  AND seat_id = :seat_id
  AND (
        status = 'AVAILABLE'
        OR (
            status = 'HELD'
            AND held_until <= NOW()
        )
      )
RETURNING id, price_minor, currency, held_until;
```

### 7.3 Why this beats an app-level lock

Do not do:

```text
SELECT seat
if available:
    UPDATE seat
```

Two requests can both observe `AVAILABLE` before either writes.

Do not use an in-memory Python lock because it breaks as soon as there is more than one API process/container.

PostgreSQL already provides the coordination point.

---

## 8. Hold Expiration Strategy

Use **two layers**.

### Layer A — Lazy correctness

Every operation that cares about availability treats:

```text
status = HELD AND held_until <= NOW()
```

as logically expired.

The atomic hold SQL can immediately reclaim it.

### Layer B — Cleanup worker

Every few seconds:

```sql
UPDATE show_seats
SET
    status = 'AVAILABLE',
    held_until = NULL,
    booking_id = NULL,
    updated_at = NOW()
WHERE status = 'HELD'
  AND held_until <= NOW();
```

Then mark matching non-confirmed bookings as `EXPIRED`.

**Important:** correctness must not depend exclusively on the cleanup worker running exactly on time.

---

## 9. Seat Map Design

### Endpoint

```http
GET /api/v1/showtimes/{showtime_id}/seats
```

Response:

```json
{
  "showtime_id": "...",
  "server_time": "2026-08-08T10:30:00Z",
  "seats": [
    {
      "seat_id": "...",
      "label": "F12",
      "price_minor": 450,
      "currency": "BDT",
      "status": "AVAILABLE",
      "held_until": null
    }
  ]
}
```

For an expired `HELD` row, return `AVAILABLE` even if cleanup has not yet persisted the transition.

### Frontend freshness

Poll every **2–3 seconds** while the user is on the seat map.

Why not WebSockets first:

- not required by the statement,
- more failure modes,
- more code,
- polling is sufficient for judging the required concurrency behavior.

WebSockets are a post-core bonus only.

---

## 10. OTP Integration

Provided gateway endpoints:

```text
POST http://gateway:9000/otp/send
POST http://gateway:9000/otp/verify
```

Recommended product flow:

```text
Hold seat
  -> collect phone
  -> send OTP
  -> verify OTP
  -> enable Pay button
```

### API

```http
POST /api/v1/bookings/{booking_id}/otp/send
```

Body:

```json
{
  "phone": "01712345678"
}
```

Backend:

- validate booking exists and is not expired,
- generate a gateway `ref`,
- persist challenge,
- call `gateway:9000/otp/send`,
- return `202`.

Verification:

```http
POST /api/v1/bookings/{booking_id}/otp/verify
```

```json
{
  "code": "123456"
}
```

Backend:

- find active challenge,
- call `gateway:9000/otp/verify`,
- if successful mark challenge verified and booking `OTP_VERIFIED`,
- return `200`,
- invalid code -> `400`.

Keep OTP integration thin. Do not build a full account system unless all required milestones are complete.

---

## 11. Payment Integration

Provided payment endpoints:

```text
POST http://gateway:9000/charge
POST http://gateway:9000/refund
```

Gateway callback goes to your FastAPI service.

### 11.1 Pay endpoint

```http
POST /api/v1/bookings/{booking_id}/pay
```

The frontend does **not** send the amount.

Transaction:

1. Load booking and its `show_seat`.
2. Verify booking state allows payment.
3. Verify hold is still valid and belongs to this booking.
4. Read `price_minor` and `currency` from DB.
5. Insert `payment_attempts` row.
6. Set booking to `PAYMENT_PENDING`.
7. Insert `CHARGE` job.
8. Commit.
9. Return `202 Accepted` immediately.

Response:

```json
{
  "booking_id": "...",
  "status": "PAYMENT_PENDING"
}
```

### 11.2 Worker sends `/charge`

Worker payload:

```json
{
  "amount": 450,
  "currency": "BDT",
  "booking_ref": "bk_001",
  "callback_url": "http://backend:8000/api/v1/payments/callback"
}
```

Use container DNS name `backend`, not `localhost`, for gateway-to-backend callbacks inside Docker Compose.

### 11.3 Charge response

The gateway may return:

```json
{
  "payment_id": "pay_xyz",
  "status": "PENDING"
}
```

Persist `gateway_payment_id` when available.

If `/charge` times out or returns 500:

- do not break browsing/holds,
- mark/retry the job with exponential backoff,
- keep booking/payment state recoverable.

A practical retry schedule:

```text
attempt 1 -> immediate
attempt 2 -> +2s
attempt 3 -> +5s
attempt 4 -> +10s
attempt 5 -> +30s
```

Cap attempts for the demo and log the final failure clearly.

---

## 12. Payment Callback Design

### Endpoint

```http
POST /api/v1/payments/callback
```

Example gateway payload:

```json
{
  "event_id": "evt_001",
  "payment_id": "pay_xyz",
  "booking_ref": "bk_001",
  "status": "SUCCEEDED",
  "amount": 450
}
```

### Hard rule

Return `200` for validly-shaped duplicate events as well as newly processed events.

### Safe transaction

Pseudo-flow:

```text
BEGIN

INSERT payment_events(event_id, ...)
ON CONFLICT(event_id) DO NOTHING

if inserted == false:
    COMMIT
    return 200

find booking by booking_ref
lock booking row
lock show_seat row

if status == FAILED:
    payment -> FAILED
    booking -> PAYMENT_FAILED
    COMMIT
    return 200

if status == SUCCEEDED:
    if show_seat is HELD
       and show_seat.booking_id == booking.id
       and show_seat.held_until > NOW():

        show_seat -> BOOKED
        booking -> CONFIRMED
        payment -> SUCCEEDED

    else:
        payment -> SUCCEEDED
        booking -> REFUND_PENDING
        enqueue REFUND job

COMMIT
return 200
```

### Duplicate callback

The unique `payment_events.event_id` makes the handler idempotent.

### Race callback

The gateway can send the callback before `/charge` returns.

Therefore the internal payment attempt and booking state must be committed **before** the worker calls `/charge`.

The callback should primarily locate the booking by `booking_ref`; it must not require the worker to have already persisted `gateway_payment_id`.

---

## 13. Late Success and Refund Design

Example:

```text
10:00:00 User A holds F12
10:00:20 A's hold expires
10:00:21 User B holds F12
10:00:24 A's payment succeeds late
```

The callback for A must **not** reclaim F12.

Instead:

```text
A -> REFUND_PENDING
worker -> POST /refund {payment_id}
```

This protects the no-double-booking invariant.

---

## 14. FastAPI API Contract

Keep the API intentionally small.

### Health

```text
GET /health
```

### Catalog

```text
GET /api/v1/movies
GET /api/v1/movies/{movie_id}/showtimes
```

### Seat map

```text
GET /api/v1/showtimes/{showtime_id}/seats
```

### Hold

```text
POST /api/v1/showtimes/{showtime_id}/holds
```

### Booking

```text
GET /api/v1/bookings/{booking_id}
```

### OTP

```text
POST /api/v1/bookings/{booking_id}/otp/send
POST /api/v1/bookings/{booking_id}/otp/verify
```

### Payment

```text
POST /api/v1/bookings/{booking_id}/pay
POST /api/v1/payments/callback
```

Optional internal/admin-free endpoint for testing:

```text
GET /api/v1/bookings/{booking_id}/payment
```

Avoid adding endpoints that are not used by the product/demo.

---

## 15. API Response Conventions

### Success

Use resource-shaped JSON.

### Error envelope

```json
{
  "error": {
    "code": "SEAT_UNAVAILABLE",
    "message": "The selected seat is no longer available.",
    "request_id": "req_..."
  }
}
```

### Status codes

```text
200 OK                 successful read/update or duplicate callback
201 Created            hold created
202 Accepted           OTP send / payment queued / refund queued
400 Bad Request        invalid OTP or malformed business input
404 Not Found          movie/showtime/booking does not exist
409 Conflict           seat unavailable or invalid booking state
422 Unprocessable      FastAPI schema validation
500 Internal Error     genuinely unexpected server failure only
```

This satisfies the Engineering Expectations for predictable endpoints, sensible status codes, and consistent response shapes.

---

## 16. Input Validation Rules

Validate every entry point.

At minimum:

- UUID/path IDs parse correctly.
- Showtime exists.
- Seat exists.
- Seat belongs to the screen used by that showtime.
- Phone format is reasonable.
- Booking exists.
- Booking/hold has not expired where required.
- Pay is not allowed on `CONFIRMED`, `EXPIRED`, or incompatible state.
- Callback contains all required gateway fields.
- Callback amount matches the authoritative expected payment amount before marking revenue as successful.
- Frontend never controls authoritative price.

Use Pydantic schemas and centralized exception mapping.

---

## 17. Configuration

`.env.example`:

```env
APP_ENV=development
APP_PORT=8000
DATABASE_URL=postgresql+psycopg://cinemaseat:cinemaseat@postgres:5432/cinemaseat
HOLD_TTL_SECONDS=120
GATEWAY_URL=http://gateway:9000
PUBLIC_BASE_URL=http://localhost
LOG_LEVEL=INFO
PAYMENT_MAX_RETRIES=5
WORKER_POLL_SECONDS=1
```

Do not commit `.env`.

Do not hardcode:

- hold TTL,
- database URL,
- gateway URL,
- deployment URL,
- secrets/credentials.

---

## 18. FastAPI Implementation Notes

Recommended libraries:

```text
fastapi
uvicorn[standard]
sqlalchemy 2.x
psycopg
alembic
pydantic-settings
httpx
pytest
pytest-asyncio
```

### SQLAlchemy

Use explicit transactions for booking/payment transitions.

For the critical seat hold, using SQLAlchemy `text()` with the atomic SQL is completely reasonable in a hackathon. Correctness is more important than making every query ORM-pure.

### HTTP client

Use `httpx.AsyncClient` in FastAPI routes that directly call OTP gateway endpoints.

The worker can use async or sync HTTP, but keep one clear approach.

### Worker

Run a separate process:

```bash
python -m app.worker
```

The worker imports the same services/models as the API but has its own process lifecycle.

---

## 19. React + Vite Frontend

Keep the UI minimal and demo-friendly.

### Routes/pages

```text
/                         Movie list
/movies/:movieId          Showtime list
/showtimes/:showtimeId    Seat map
/bookings/:bookingId      Hold + OTP + payment progress
/confirmation/:bookingId  Confirmation
```

### Components

```text
MovieCard
ShowtimeCard
SeatGrid
SeatButton
HoldCountdown
OtpForm
PaymentStatus
ErrorBanner
```

### Client state

Do not introduce Redux unless the team already knows it well.

Use:

- React hooks,
- small API client,
- optionally TanStack Query if already familiar.

### Seat map behavior

1. Fetch seat map.
2. Poll every 2–3 seconds.
3. User selects one seat.
4. POST hold.
5. If `201`, navigate to booking page.
6. If `409`, show “Seat was just taken” and refresh map.

### Hold countdown

Use `expires_at` returned by the backend plus `server_time` where useful.

The backend/database is authoritative; the frontend countdown is only presentation.

### Payment status

After `/pay` returns `202`, poll:

```text
GET /api/v1/bookings/{booking_id}
```

every 1–2 seconds until:

```text
CONFIRMED
PAYMENT_FAILED
REFUND_PENDING
REFUNDED
EXPIRED
```

This avoids WebSocket complexity.

---

## 20. Docker Compose

Services:

```text
nginx
frontend
backend
worker
postgres
gateway
```

Conceptual `docker-compose.yml`:

```yaml
services:
  postgres:
    image: postgres:16
    environment:
      POSTGRES_DB: cinemaseat
      POSTGRES_USER: cinemaseat
      POSTGRES_PASSWORD: cinemaseat
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U cinemaseat"]

  gateway:
    image: asifmahmoud414/mock-gateway:latest
    ports:
      - "9000:9000"

  backend:
    build: ./backend
    env_file: .env
    depends_on:
      postgres:
        condition: service_healthy

  worker:
    build: ./backend
    command: python -m app.worker
    env_file: .env
    depends_on:
      postgres:
        condition: service_healthy

  frontend:
    build: ./frontend

  nginx:
    image: nginx:alpine
    ports:
      - "80:80"
    volumes:
      - ./nginx/nginx.conf:/etc/nginx/conf.d/default.conf:ro
    depends_on:
      - frontend
      - backend
```

For a clean-clone experience, automate migrations and seeding safely.

Practical options:

- an entrypoint that runs `alembic upgrade head`, then starts API,
- a seed function that is **idempotent** (`insert if missing`).

Do not require manual database setup.

---

## 21. Nginx Routing

Expose one public URL.

```text
/         -> frontend
/api/     -> backend:8000
/health   -> backend:8000
```

The browser should call relative URLs such as:

```text
/api/v1/movies
```

This avoids CORS complexity in production.

---

## 22. Health and Fault Isolation

Required behavior:

```http
GET /health
```

must return under one second and remain green even when the gateway is stopped.

Do not call the gateway from `/health`.

Response:

```json
{
  "status": "ok"
}
```

Optional:

```text
GET /ready
```

may check PostgreSQL readiness, but keep `/health` simple and independent.

When gateway is unavailable:

- catalog still works,
- seat map still works,
- holds still work,
- `/health` still works,
- payment work remains pending/retriable.

This is both good architecture and a stated bonus direction.

---

## 23. Logging and Observability

Minimum practical observability:

### Structured logs

Include:

```text
request_id
booking_id where known
payment_id where known
event
status
latency_ms
error details
```

Example:

```json
{
  "level": "INFO",
  "request_id": "req_123",
  "event": "seat_hold_created",
  "booking_id": "bk_001",
  "seat": "F12"
}
```

Important event names:

```text
seat_hold_created
seat_hold_rejected
hold_expired
otp_send_requested
otp_verified
payment_job_created
charge_requested
charge_retry_scheduled
callback_received
duplicate_callback_ignored
booking_confirmed
refund_job_created
refund_completed
```

### Metrics endpoint — optional bonus

If time allows expose:

```text
GET /metrics
```

using Prometheus client, but do not delay core functionality for it.

---

## 24. Testing Strategy

The Engineering Expectations prefer a handful of meaningful tests over many trivial ones.

### 24.1 Unit tests

High-value tests:

1. Booking status transitions reject invalid paths.
2. Expired hold is considered unavailable to its original booking.
3. Successful callback on valid hold confirms booking.
4. Successful callback after expiration queues refund.
5. Failed callback does not confirm booking.
6. Duplicate callback is a no-op and returns success.
7. Client cannot control payment amount.
8. Booked seat never becomes available through hold cleanup.

### 24.2 Integration tests against PostgreSQL

Do not use SQLite for concurrency tests.

Critical integration tests:

1. Two concurrent hold requests for one seat -> exactly one wins.
2. 100 concurrent hold requests -> one success, 99 conflicts.
3. Expired hold -> second booking can acquire seat.
4. Duplicate callback -> one confirmation only.
5. Race callback -> callback works even before worker stores gateway response.
6. Gateway down -> `/health`, browse, seat map, and holds still work.

### 24.3 Gateway force-mode matrix

Test all judgeable conditions:

| Mode | Expected result |
|---|---|
| deterministic | normal success path |
| success | booking confirms |
| fail | booking does not confirm |
| duplicate | one confirmation only |
| timeout | API remains healthy, retry path works |
| race | callback is processed safely |

Do not consider payment integration complete after deterministic mode alone.

---

## 25. Required Load-Test Evidence

### Scenario A — One Seat, Many Buyers

Use k6 from laptop/host, not from the application VM.

Target one exact seat, e.g. F12:

```text
100 concurrent requests
same showtime
same seat
same burst
```

Expected:

```text
requests sent:      100
successful holds:     1
rejections:          99
oversells:            0
```

Then fetch the seat map and show F12 is held exactly once.

### Scenario B — Abandoned Hold

Set for demo:

```env
HOLD_TTL_SECONDS=20
```

Evidence timeline:

```text
T+0s   User A holds F12
T+20s  hold expires
T+22s  seat map shows F12 available
T+25s  User B holds F12
T+30s  User B starts payment
T+35s  User B becomes confirmed
```

### Scenario C — Bonus breakpoint test

Ramp users against:

```text
GET seat map
POST hold
```

Capture:

- p50/p95/p99 latency,
- error rate,
- CPU,
- memory,
- DB connections,
- likely lock/contention behavior.

The explanation of the bottleneck matters more than the raw RPS number.

---

## 26. CI Pipeline

`.github/workflows/ci.yml`

Trigger on:

```text
pull_request
push to main/default branch
```

Stages:

```mermaid
flowchart LR
    A[Checkout] --> B[Backend lint]
    B --> C[Frontend lint]
    C --> D[Unit tests]
    D --> E[Integration tests]
    E --> F[Frontend build]
    F --> G[Docker build]
```

Practical CI tasks:

```text
ruff/flake8
pytest
npm ci
npm run lint
npm run build
docker compose build
```

Use a PostgreSQL service/container for integration tests.

If branch protection setup is feasible, require CI before merge.

---

## 27. CD / Deployment Plan

Choose **Poridhi VM first** because the problem states it is fully acceptable and simpler than AWS.

### Deployment architecture

```mermaid
flowchart TD
    I[Internet] --> N[Nginx :80]
    N --> F[Frontend]
    N --> A[FastAPI]
    A --> P[(PostgreSQL)]
    W[Worker] --> P
    W --> G[Mock Gateway]
    G --> A
```

### Practical CD flow

On push to default branch:

1. CI must pass.
2. SSH to deployment VM.
3. Pull latest repository state.
4. `docker compose build` or pull built images.
5. `docker compose up -d --remove-orphans`.
6. Verify `GET /health`.

For an 8-hour event, this is acceptable if automated through GitHub Actions and documented.

### Deployment discipline

Deploy very early when only these work:

```text
GET /health
GET seat map
POST hold
```

Do not wait until all product features are finished before discovering infrastructure problems.

---

## 28. Frontend User Journey

### Journey 1 — Successful booking

```text
Movie list
-> choose movie
-> choose showtime
-> see seat map
-> select F12
-> hold succeeds
-> countdown starts
-> enter phone
-> OTP send
-> OTP verify
-> pay
-> PAYMENT_PENDING
-> poll booking
-> CONFIRMED
```

### Journey 2 — Seat lost to concurrency

```text
select F12
-> POST hold
-> 409 SEAT_UNAVAILABLE
-> show clear toast/message
-> refresh seat map
```

### Journey 3 — Payment fails

```text
held + OTP verified
-> pay
-> PAYMENT_PENDING
-> callback FAILED
-> show PAYMENT_FAILED
-> seat remains held only until TTL
```

### Journey 4 — Late success after expiration

```text
hold expires
-> payment callback succeeds late
-> booking REFUND_PENDING
-> seat remains with current owner / available state
-> worker requests refund
```

---

## 29. Security Basics — Only After Core Is Solid

Useful bonus-level items:

- Pydantic input validation.
- Basic rate limit on OTP send and hold endpoints if quick to implement.
- Do not expose DB/gateway publicly in production unless needed.
- Verify callback signature **if the provided gateway actually supplies/signs one**. The problem statement mentions signature verification as a bonus idea but does not provide a concrete signature contract in the supplied statement, so do not invent one.
- Avoid full user auth unless the core path is already complete.

---

## 30. Seed Data

The problem specifically says to pre-populate data instead of building an admin portal.

Seed enough for a realistic demo:

```text
3 movies
2 theatres
2 screens per theatre
several showtimes
~60 seats per screen
```

Make one showtime clearly named as the premiere/load-test target.

Example seat layout:

```text
Rows A-H
Seats 1-10
```

Make F12 only if the screen has at least 12 seats per row; otherwise choose a seat label that actually exists. Keep README/load scripts aligned with the seeded data.

---

## 31. README Checklist

Your README is part of the judged submission.

Include:

```text
# CinemaSeat

## What We Built
## What Works
## Known Limitations
## Architecture Diagram
## Booking / Payment State Design
## Concurrency Strategy
## Local Setup
## Environment Variables
## Exact Seat Map Request
## Exact Hold Request
## Gateway Test Modes
## Testing
## Scenario A Results
## Scenario B Results
## Scenario C Results (if done)
## CI/CD Pipeline Diagram
## Deployment Instructions
## Public Deployed URL
```

### Exact request examples

Seat map:

```bash
curl http://localhost/api/v1/showtimes/<SHOWTIME_ID>/seats
```

Hold:

```bash
curl -X POST http://localhost/api/v1/showtimes/<SHOWTIME_ID>/holds \
  -H 'Content-Type: application/json' \
  -d '{"seat_id":"<SEAT_ID>"}'
```

Replace placeholders with a real seeded ID or provide a short discovery sequence in the README.

---

## 32. DECISIONS.md

Document three real tradeoffs.

### Decision 1 — Modular monolith vs microservices

**Chosen:** modular monolith + separate worker.

**Why:**

- simpler transactions,
- faster implementation,
- one deployment unit for domain logic,
- less network/debugging overhead.

**Tradeoff:** less independent scaling/isolation than real microservices.

### Decision 2 — PostgreSQL atomic transitions vs Redis lock

**Chosen:** PostgreSQL.

**Why:**

- seat inventory already lives there,
- one source of truth,
- fewer components,
- database concurrency semantics are enough for required test.

**Tradeoff:** extremely hot seats become hot DB rows at very high scale.

### Decision 3 — DB-backed jobs vs Redis/RabbitMQ/Celery

**Chosen:** PostgreSQL jobs table + Python worker.

**Why:**

- removes infrastructure dependencies,
- adequate retry semantics,
- easy to run from Docker Compose.

**Tradeoff:** lower queue sophistication/throughput than a dedicated broker.

---

## 33. Engineering Expectations Mapping

| Engineering expectation | Concrete implementation |
|---|---|
| Design | Modular FastAPI packages; React separated from backend; worker isolated from API process |
| APIs | Versioned endpoints, standard error envelope, sensible HTTP status codes |
| Reliability | Atomic holds, DB transactions, idempotent callbacks, validation, retries, logs |
| Configuration | `.env.example`, `HOLD_TTL_SECONDS`, `GATEWAY_URL`, `DATABASE_URL` |
| Testing | Focused unit tests + real PostgreSQL concurrency tests + gateway force modes |
| Containerization | Dockerfile per app + root Compose bringing up full stack |
| CI | GitHub Actions lint/test/build on PR and default branch |
| Deployment | Public Poridhi VM URL behind Nginx |
| Documentation | README architecture/setup/deployment/API/test evidence + DECISIONS.md |
| Version control | Small meaningful commits and PRs where practical |

---

## 34. Implementation Order

Do not build in visual/product order. Build in **risk order**.

### Phase 0 — Repository and contracts

1. Create GitHub repo.
2. Add directory structure.
3. Add `.env.example`.
4. Add Compose skeleton with PostgreSQL + gateway.
5. Add README/DECISIONS skeletons.
6. Write API route list and state enums.

### Phase 1 — Database and concurrency core

1. SQLAlchemy models.
2. Alembic migration.
3. Seed data.
4. Seat-map endpoint.
5. Atomic hold endpoint.
6. Hold-expiration logic.
7. Concurrent integration test.

**Exit condition:** 100 local simultaneous hold requests produce one winner and zero oversells.

### Phase 2 — OTP

1. Send OTP endpoint.
2. Verify OTP endpoint.
3. Persist verification state.
4. Add validation/error handling.

### Phase 3 — Payment correctness

1. Payment-attempt table/service.
2. Jobs table + worker.
3. `/pay` -> enqueue charge.
4. Worker -> `/charge`.
5. Callback endpoint.
6. Duplicate event idempotency.
7. FAILED callback.
8. Late-success refund path.
9. Race callback support.
10. Force-mode tests.

**Exit condition:** success/fail/duplicate/timeout/race all behave predictably.

### Phase 4 — Minimal React frontend

1. Movie list.
2. Showtimes.
3. Seat map.
4. Hold countdown.
5. OTP form.
6. Pay action.
7. Booking-status polling.
8. Confirmation/error states.

### Phase 5 — Containers and Nginx

1. Backend Dockerfile.
2. Frontend Dockerfile.
3. Worker service.
4. Nginx route config.
5. Full Compose.
6. Clean-clone rehearsal.

### Phase 6 — CI/CD and early deployment

1. CI workflow.
2. Deploy to Poridhi.
3. Verify public `/health`.
4. Verify hold endpoint remotely.
5. Add CD.

### Phase 7 — Prove it

1. Scenario A.
2. Scenario B.
3. Record results in README.
4. Scenario C only if required work is solid.
5. Add structured logs/metrics if time remains.

### Phase 8 — Finalization

1. Clean clone test.
2. Fresh `docker compose up` test.
3. Public URL test.
4. README exact requests verified.
5. DECISIONS.md completed.
6. Commit history clean and meaningful.
7. Stop pushing after code freeze.

---

## 35. Suggested 8-Hour Hackathon Schedule

| Time | Goal |
|---|---|
| 09:00–09:25 | Repo, architecture, contracts, Compose skeleton |
| 09:25–10:20 | DB schema, seed, seat map, atomic hold |
| 10:20–10:45 | Concurrency test and fix until 1/99/0 |
| 10:45–11:20 | Expiration + booking states |
| 11:20–11:50 | OTP integration |
| 11:50–12:50 | Payment job, worker, callback, idempotency |
| 12:50–13:30 | Gateway fail/duplicate/timeout/race cases |
| 13:30–14:15 | Minimal React UI |
| 14:15–14:45 | Docker/Nginx full-stack cleanup |
| 14:45–15:15 | CI + deploy early |
| 15:15–15:50 | Scenario A + Scenario B on deployed system |
| 15:50–16:15 | Fixes + fault-isolation demo |
| 16:15–16:35 | Scenario C / logs if core is solid |
| 16:35–16:50 | README + DECISIONS + diagrams |
| 16:50–17:00 | Final clean-clone/public-URL verification |

Parallelize frontend, CI/deployment, testing, and documentation across team members instead of waiting for backend completion.

---

## 36. Team Split — Example for 4 People

### Person A — Booking/DB owner

- schema/migrations,
- seat map,
- atomic holds,
- expiration,
- concurrency tests.

### Person B — Payment/OTP owner

- gateway integration,
- job worker,
- callback idempotency,
- refund path,
- force-mode tests.

### Person C — Frontend owner

- React pages,
- seat grid,
- countdown,
- OTP/payment flow,
- polling/error states.

### Person D — Infrastructure/quality owner

- Docker Compose,
- Nginx,
- CI/CD,
- Poridhi deployment,
- k6 scripts,
- README/DECISIONS evidence.

Everyone commits frequently and reviews critical concurrency/payment code.

---

## 37. Scope Cuts If Time Runs Out

### Never cut

1. Atomic one-seat hold correctness.
2. Hold expiration.
3. Gateway payment integration.
4. Idempotent callback handling.
5. Docker Compose.
6. Meaningful tests.
7. Deployed URL.
8. README exact requests.
9. CI.

### Cut first

1. Fancy UI.
2. WebSockets.
3. Full authentication.
4. Multi-seat group booking.
5. Admin portal.
6. Redis.
7. Kafka/RabbitMQ.
8. Microservices.
9. Advanced dashboards.
10. AWS unless the required system is already complete.

---

## 38. Definition of Done

The project is hackathon-ready when all of these are true:

```text
[ ] docker compose up works from a clean clone
[ ] GET /health returns 200 quickly with gateway stopped
[ ] movies/showtimes/seat map are browsable
[ ] HOLD_TTL_SECONDS comes from env
[ ] one atomic hold wins for one seat
[ ] 100-request collision test -> 1 success / 99 rejects / 0 oversells
[ ] expired hold becomes available again
[ ] OTP uses the provided gateway
[ ] /pay returns quickly with 202
[ ] worker calls the provided /charge endpoint
[ ] duplicate callback is idempotent and returns 200
[ ] failed payment does not confirm booking
[ ] race callback is handled
[ ] late payment success cannot steal a seat and queues refund
[ ] core unit/integration tests pass
[ ] GitHub Actions runs on PR/default branch
[ ] public deployment is reachable
[ ] README contains architecture, setup, exact hold + seat-map requests, deployed URL
[ ] DECISIONS.md contains three genuine tradeoffs
[ ] commit history is frequent and meaningful
```

---

## 39. Final Recommendation

For this hackathon, optimize for **correctness, proof, and reproducibility**, not architectural novelty.

The best practical implementation is:

```text
React/Vite
   -> Nginx
      -> FastAPI modular monolith
         -> PostgreSQL as seat-state authority

FastAPI / DB jobs
   -> separate Python worker
      -> unreliable provided gateway

Gateway callback
   -> FastAPI idempotent callback transaction
```

The system should be easy to defend in one sentence:

> **PostgreSQL makes the seat decision atomically, the API never waits for an unreliable payment result, and every payment callback is safe to process more than once.**

That architecture directly targets the hackathon's highest-risk requirements while staying realistic to build, test, containerize, document, and deploy within one day.
