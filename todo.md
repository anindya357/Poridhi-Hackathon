# CinemaSeat Development TODO

Source: `CINEMASEAT_END_TO_END_DESIGN.md`
Stack: FastAPI, React/Vite, PostgreSQL, Docker Compose, Nginx, GitHub Actions
Delivery strategy: build in risk order, keep the core path small, and prove correctness before adding polish.

## Definition of the core booking path

`Browse movies -> choose showtime -> view seats -> hold one seat -> verify OTP -> start payment -> process callback -> confirm or refund`

## Working rules

- [ ] Keep PostgreSQL as the only authority for seat ownership.
- [ ] Keep the API stateless; run gateway work in a separate worker process.
- [ ] Calculate price on the server from `show_seats`; never accept a client-supplied amount.
- [ ] Make hold TTL configurable with `HOLD_TTL_SECONDS`.
- [ ] Treat expected seat contention as `409 Conflict`, not `500`.
- [ ] Make payment callbacks idempotent by enforcing a unique gateway `event_id`.
- [ ] Never let cleanup or a late callback change a `BOOKED` seat back to available.
- [ ] Keep `/health` independent of the payment/OTP gateway.
- [ ] Do not add authentication, WebSockets, multi-seat booking, an admin portal, Redis, or microservices until every core acceptance check passes.

---

## Phase 0 — Repository, contracts, and local skeleton

Goal: establish the project shape and shared contracts before feature work.

- [x] Create the repository structure:
  - [x] `backend/app/` with `common`, `catalog`, `showtimes`, `bookings`, `otp`, `payments`, `jobs`, and `health` packages.
  - [x] `backend/tests/unit/` and `backend/tests/integration/`.
  - [x] `backend/migrations/` and `backend/scripts/`.
  - [x] `frontend/src/api`, `components`, `hooks`, `pages`, and `types`.
  - [x] `nginx/`, `load-tests/`, and `.github/workflows/`.
- [x] Add root `.gitignore`, `.env.example`, `README.md`, and `DECISIONS.md` skeletons.
- [x] Add backend dependency management (`requirements.txt` or `pyproject.toml`).
- [x] Initialize the React + TypeScript Vite application.
- [x] Define shared backend enums:
  - [x] Seat: `AVAILABLE`, `HELD`, `BOOKED`.
  - [x] Booking: `HELD`, `OTP_VERIFIED`, `PAYMENT_PENDING`, `CONFIRMED`, `PAYMENT_FAILED`, `EXPIRED`, `REFUND_PENDING`, `REFUNDED`.
  - [x] Job: `PENDING`, `RUNNING`, `DONE`, `FAILED`.
- [x] Write the initial API contract and error envelope (`code`, `message`, `details`).
- [x] Add configuration for `DATABASE_URL`, `GATEWAY_URL`, `HOLD_TTL_SECONDS`, callback URL, job polling, and retry limits.
- [x] Add an initial `docker-compose.yml` containing PostgreSQL and the supplied mock gateway.
- [x] Add `GET /health` returning a fast, gateway-independent `200` response.

Exit checks:

- [x] Backend starts locally and `/health` responds.
- [x] Frontend development server starts.
- [x] PostgreSQL and gateway start through Docker Compose.
- [x] No secrets are committed; all required variables appear in `.env.example`.

---

## Phase 1 — PostgreSQL schema, migrations, and seed data

Goal: create the authoritative model needed for safe booking.

- [x] Configure SQLAlchemy and PostgreSQL sessions/transactions.
- [x] Configure Alembic.
- [x] Implement models and the first migration for:
  - [x] `movies`.
  - [x] `theatres`.
  - [x] `screens`.
  - [x] `seats`, unique on `(screen_id, row_label, seat_number)`.
  - [x] `showtimes`.
  - [x] `show_seats`, unique on `(showtime_id, seat_id)`.
  - [x] `bookings`, with unique `booking_ref`.
  - [x] `otp_challenges`, with unique gateway `ref`.
  - [x] `payment_attempts`, with unique internal `payment_ref` and nullable unique `gateway_payment_id`.
  - [x] `payment_events`, with unique `event_id`.
  - [x] `jobs`.
- [x] Add indexes for seat-map lookup, expired holds, booking references, and claimable jobs.
- [x] Add database constraints for valid statuses, positive prices, and valid seat identifiers where practical.
- [x] Create an idempotent seed script with:
  - [x] 3 movies.
  - [x] 2 theatres.
  - [x] 2 screens per theatre.
  - [x] Several future showtimes.
  - [x] About 60–80 seats per screen.
  - [x] One clearly identified load-test showtime and seat.
- [x] Ensure every seeded showtime has exactly one `show_seats` row per physical screen seat.
- [x] Automate migrations and safe seeding for a clean-clone startup.

Exit checks:

- [x] A fresh database migrates successfully.
- [x] Running the seed twice creates no duplicates.
- [x] Unique constraints prevent duplicate showtime-seat rows and callback event IDs.

---

## Phase 2 — Catalog, seat map, and atomic seat hold

Goal: finish and prove the highest-risk concurrency path first.

- [x] Implement `GET /api/v1/movies`.
- [x] Implement `GET /api/v1/movies/{movie_id}/showtimes`.
- [x] Implement `GET /api/v1/showtimes/{showtime_id}/seats`.
- [x] Include `server_time`, price, currency, seat label, status, and `held_until` in the seat-map response.
- [x] Return an expired `HELD` row as logically `AVAILABLE`, even before cleanup persists it.
- [x] Implement `POST /api/v1/showtimes/{showtime_id}/holds`.
- [x] Create the booking ID/ref before executing the hold transaction.
- [x] Perform the seat claim with one conditional `UPDATE ... RETURNING` that accepts only:
  - [x] `AVAILABLE`, or
  - [x] `HELD` with `held_until <= NOW()`.
- [x] Insert the booking in the same transaction as the successful seat update.
- [x] Return `201` with booking ID/ref, authoritative amount, currency, `server_time`, and expiration time.
- [x] Return `409 SEAT_UNAVAILABLE` when no row is claimed.
- [x] Add request validation and consistent `404` responses for missing resources.
- [x] Add structured logs for accepted and rejected hold attempts.
- [x] Implement `GET /api/v1/bookings/{booking_id}` for later polling.

Tests:

- [x] Unit-test logical seat availability around the expiration boundary.
- [x] Integration-test two simultaneous requests for the same seat: one `201`, one `409`.
- [x] Integration-test 100 simultaneous requests for the same seat: one winner, 99 conflicts, zero oversells.
- [x] Verify concurrency tests run against PostgreSQL, not SQLite.
- [x] Verify the client cannot set or alter the price.

Exit checks:

- [x] The 100-request collision test consistently reports `1 success / 99 rejected / 0 oversold`.
- [x] The winning booking and `show_seat.booking_id` agree.
- [x] No application-level or in-memory lock is used.

---

## Phase 3 — Hold expiration and booking state rules

Goal: make abandoned holds recover safely without relying on perfect worker timing.

- [x] Centralize allowed booking state transitions in one service/module.
- [x] Implement lazy expiration checks in hold, OTP, pay, seat-map, and callback flows.
- [x] Implement cleanup logic that:
  - [x] Releases only expired `HELD` seats.
  - [x] Clears `held_until` and `booking_id`.
  - [x] Marks matching nonterminal bookings `EXPIRED`.
  - [x] Never releases `BOOKED` seats.
- [x] Schedule cleanup from the worker every few seconds.
- [x] Use database time (`NOW()`) for authoritative expiry decisions.
- [x] Add an environment-friendly short TTL for demos/tests without hardcoding it.

Tests:

- [x] An expired seat can be claimed by a new booking even if cleanup has not run.
- [x] Cleanup releases an expired hold and marks its booking expired.
- [x] Cleanup never changes a booked seat.
- [x] The original booking cannot continue OTP/payment after its hold expires.

Exit checks:

- [x] Scenario B works with a 20-second demo TTL: hold, expire, become available, and re-hold.

---

## Phase 4 — OTP gateway integration

Goal: require verified OTP before payment without building user accounts.

- [x] Implement `POST /api/v1/bookings/{booking_id}/otp/send`.
- [x] Validate phone format, booking ownership/state, and unexpired hold.
- [x] Generate and persist a unique gateway reference before sending.
- [x] Call `POST {GATEWAY_URL}/otp/send` with explicit connect/read timeouts.
- [x] Return `202` for an accepted send request.
- [x] Implement `POST /api/v1/bookings/{booking_id}/otp/verify`.
- [x] Resolve the active challenge and call `/otp/verify`.
- [x] On success, persist `verified_at` and transition the booking to `OTP_VERIFIED`.
- [x] Return a clean `400` for an invalid code and a suitable unavailable/timeout error for gateway failure.
- [x] Prevent verification of expired or terminal bookings.
- [x] Add basic repeat-send protection if time permits, without delaying the core flow.

Tests:

- [x] Successful send and verify transition the booking correctly.
- [x] Invalid OTP does not change booking state.
- [x] Expired bookings cannot send or verify OTP.
- [x] Gateway timeout produces a controlled response and does not corrupt state.

Exit checks:

- [x] Only an `OTP_VERIFIED` booking can proceed to payment.

---

## Phase 5 — Asynchronous payment jobs and worker

Goal: make `/pay` fast and isolate users from an unreliable gateway.

- [x] Implement transactional job enqueueing in PostgreSQL.
- [x] Implement worker job claiming with `FOR UPDATE SKIP LOCKED`.
- [x] Add worker recovery for stale `RUNNING` jobs.
- [x] Implement retry metadata, capped attempts, `last_error`, and exponential backoff (for example 0s, 2s, 5s, 10s, 30s).
- [x] Implement `POST /api/v1/bookings/{booking_id}/pay`.
- [x] Within one transaction:
  - [x] Lock/load the booking and show-seat record.
  - [x] Require `OTP_VERIFIED` and a valid, still-owned hold.
  - [x] Read amount/currency from `show_seats`.
  - [x] Create a `payment_attempts` row.
  - [x] Transition booking to `PAYMENT_PENDING`.
  - [x] Enqueue a `CHARGE` job.
- [x] Commit before any gateway call can occur.
- [x] Return `202` immediately with `PAYMENT_PENDING`.
- [x] Implement the worker's `/charge` request using internal Docker DNS callback URLs.
- [x] Persist `gateway_payment_id` when the charge response provides it.
- [x] Treat gateway timeout/500 as retryable without affecting browse, seat map, hold, or health endpoints.
- [x] Prevent duplicate payment initiation for repeated `/pay` requests.

Tests:

- [x] `/pay` rejects unverified, expired, wrong-owner, and terminal bookings.
- [x] Payment amount always equals the database price.
- [x] `/pay` returns before the final gateway result.
- [x] A charge timeout is retried and keeps recoverable state.
- [x] Multiple workers cannot claim the same job simultaneously.

Exit checks:

- [x] Stopping the gateway does not break `/health`, catalog, seat map, or holds.
- [x] Payment work remains inspectable and retriable while the gateway is down.

---

## Phase 6 — Idempotent callbacks, races, and refunds

Goal: handle every unreliable gateway behavior without double-booking or duplicate side effects.

- [x] Implement `POST /api/v1/payments/callback` with strict payload validation.
- [x] Insert `payment_events` using `ON CONFLICT(event_id) DO NOTHING`.
- [x] Return `200` for valid duplicate callbacks without reprocessing side effects.
- [x] Locate the booking primarily by `booking_ref` so callbacks can race the `/charge` response.
- [x] Lock the booking and show-seat rows in one callback transaction.
- [x] Handle `FAILED`:
  - [x] Mark payment failed.
  - [x] Transition booking to `PAYMENT_FAILED`.
  - [x] Do not confirm the seat.
- [x] Handle `SUCCEEDED` with a valid, unexpired, still-owned hold:
  - [x] Mark payment succeeded.
  - [x] Set show seat to `BOOKED`.
  - [x] Transition booking to `CONFIRMED`.
- [x] Handle late `SUCCEEDED` without a valid owned hold:
  - [x] Never take the seat from its current owner.
  - [x] Transition booking to `REFUND_PENDING`.
  - [x] Enqueue exactly one `REFUND` job.
- [x] Implement the worker's gateway `/refund` request and retry handling.
- [x] Mark successful refunds `REFUNDED` and keep duplicate refund events safe.
- [x] Add structured event logs for callbacks, duplicates, confirmation, retries, and refunds.

Gateway mode tests:

- [x] Deterministic/normal mode completes the happy path.
- [x] Forced success confirms exactly once.
- [x] Forced failure never confirms.
- [x] Duplicate callback confirms/refunds at most once and always returns `200`.
- [x] Timeout keeps the API healthy and exercises retry behavior.
- [x] Race callback succeeds even before `gateway_payment_id` is persisted.
- [x] Late success after expiry/current-owner change queues a refund and never steals the seat.

Exit checks:

- [x] All gateway force modes behave predictably.
- [x] Exactly-once business effects are achieved even when callback delivery is at least once.

---

## Phase 7 — Minimal React frontend

Goal: expose the proven backend flow in a clear, demo-friendly interface.

- [x] Create a typed API client using relative `/api/v1/...` URLs.
- [x] Add routes/pages:
  - [x] `/` movie list.
  - [x] `/movies/:movieId` showtime list.
  - [x] `/showtimes/:showtimeId` seat map.
  - [x] `/bookings/:bookingId` hold, OTP, and payment progress.
  - [x] `/confirmation/:bookingId` final confirmation.
- [x] Implement `MovieCard`, `ShowtimeCard`, `SeatGrid`, `SeatButton`, `HoldCountdown`, `OtpForm`, `PaymentStatus`, and `ErrorBanner`.
- [x] Poll seat state every 2–3 seconds while the seat map is visible.
- [x] Support selecting one seat only.
- [x] On hold `201`, navigate to the booking page.
- [x] On hold `409`, show “Seat was just taken” and refresh the map.
- [x] Show a countdown based on backend expiration/server time; never treat the browser timer as authoritative.
- [x] Enable payment only after OTP verification.
- [x] After `/pay` returns `202`, poll booking status every 1–2 seconds.
- [x] Handle `CONFIRMED`, `PAYMENT_FAILED`, `EXPIRED`, `REFUND_PENDING`, and `REFUNDED` visibly.
- [x] Add loading, empty, network-error, and retry states.
- [x] Make the seat grid and booking flow usable on laptop and mobile widths.
- [x] Keep styling simple until the full path passes end to end.

Exit checks:

- [x] A user can complete the happy path without using curl or database tools.
- [x] Two browser sessions contending for one seat get one winner and a clear loser message.
- [x] Expiration and payment/refund states are understandable in the UI.

---

## Phase 8 — Full container stack and Nginx

Goal: run the complete application from a clean clone with one public origin.

- [x] Add a backend Dockerfile shared by the API and worker services.
- [x] Add a frontend production Dockerfile/build.
- [x] Add `postgres`, `gateway`, `backend`, `worker`, `frontend`, and `nginx` services to Compose.
- [x] Add PostgreSQL health checks and appropriate startup dependencies.
- [x] Configure Nginx routes:
  - [x] `/` -> frontend.
  - [x] `/api/` -> backend.
  - [x] `/health` -> backend.
- [x] Ensure gateway callbacks use the backend container hostname, not `localhost`.
- [x] Ensure the browser only uses relative API URLs.
- [x] Add graceful API/worker shutdown and sensible container restart policies.
- [x] Verify migration/seed startup is safe when API and worker start together.
- [x] Test gateway isolation by stopping only the gateway service.

Exit checks:

- [x] A clean clone starts with the documented `docker compose up --build` command.
- [x] The whole flow is reachable through the Nginx URL.
- [x] `/health` responds in under one second while the gateway is stopped.

---

## Phase 9 — Automated tests and quality gates

Goal: turn core invariants into repeatable checks.

- [x] Finish focused unit tests for state transitions and expiration decisions.
- [x] Finish PostgreSQL integration tests for holds, callbacks, races, and cleanup.
- [x] Add API tests for status codes and the standard error envelope.
- [x] Add backend formatting/linting (for example Ruff) and type checks if practical.
- [x] Add frontend linting and production-build checks.
- [x] Add at least one frontend flow/component test if time permits.
- [x] Ensure tests use isolated data and do not depend on seed ordering.
- [x] Add commands/scripts for one-step local lint and test runs.
- [x] Track any intentionally skipped test and its reason in README/Known Limitations.

Exit checks:

- [x] All core tests pass repeatedly from a fresh environment.
- [x] No concurrency test uses SQLite or an in-memory substitute.

---

## Phase 10 — CI, deployment, and CD

Goal: prove reproducibility and expose a stable public demo.

- [x] Add `.github/workflows/ci.yml` for pull requests and pushes to the default branch.
- [x] CI steps:
  - [x] Install backend dependencies.
  - [x] Backend lint/check.
  - [x] Run unit tests.
  - [x] Start/use PostgreSQL and run integration tests.
  - [x] Install frontend dependencies with `npm ci`.
  - [x] Run frontend lint and build.
  - [x] Build all Docker images/Compose services.
- [ ] Provision the Poridhi VM and Docker/Compose runtime.
- [ ] Configure deployment environment variables and secrets outside Git.
- [ ] Deploy early once health, seat map, and holds work.
- [x] Add `.github/workflows/deploy.yml` (or a deployment job gated on successful CI).
- [x] Automate SSH deployment, Compose update, and post-deploy `/health` verification.
- [ ] Record the public URL in README.
- [ ] Verify the public booking flow and gateway callback routing.
- [x] Define a rollback/redeploy procedure appropriate for the hackathon.

Exit checks:

- [x] CI is green on the submitted commit.
- [ ] The public URL works from a non-development machine/network.
- [x] A deployment is not marked successful unless the health check passes.

---

## Phase 11 — Load tests and evidence

Goal: produce judgeable proof of concurrency, expiration, and reliability.

- [ ] Create `load-tests/scenario-a-one-seat.js` using the seeded showtime/seat discovery flow.
- [ ] Run Scenario A from the host/laptop against one exact seat with 100 concurrent requests.
- [ ] Record requests, successful holds, conflicts, server errors, and oversells.
- [ ] Confirm expected result: `100 sent / 1 held / 99 rejected / 0 oversold`.
- [ ] Fetch the seat map and booking record after the test as corroborating evidence.
- [ ] Create `load-tests/scenario-b-expiry.md` with timestamps for hold, expiry, availability, second hold, and confirmation.
- [ ] Run Scenario B with `HOLD_TTL_SECONDS=20` on the deployed system.
- [ ] Save concise commands/results in README.
- [ ] If core work is solid, add Scenario C ramp test for seat-map and hold endpoints.
- [ ] For Scenario C, capture p50/p95/p99 latency, error rate, CPU, memory, and DB connections.
- [ ] Explain the first observed bottleneck; do not present raw RPS without interpretation.

Exit checks:

- [ ] Scenario A and B evidence is reproducible and included in the submission.
- [ ] Results show business outcomes, not only HTTP throughput.

---

## Phase 12 — Documentation, demo rehearsal, and submission

Goal: make the system easy to run, inspect, explain, and judge.

- [ ] Complete README sections:
  - [ ] What We Built / What Works / Known Limitations.
  - [ ] Architecture diagram.
  - [ ] Seat, booking, payment, and refund state design.
  - [ ] Atomic concurrency strategy.
  - [ ] Clean-clone local setup.
  - [ ] Environment-variable reference.
  - [ ] Exact seat-map and hold curl commands using discoverable or real seeded IDs.
  - [ ] Gateway force-mode instructions/results.
  - [ ] Test and load-test instructions/results.
  - [ ] CI/CD diagram and deployment instructions.
  - [ ] Public deployed URL.
- [ ] Complete `DECISIONS.md` with at least:
  - [ ] Modular monolith + separate worker vs microservices.
  - [ ] PostgreSQL atomic transitions vs distributed/in-memory locks.
  - [ ] PostgreSQL jobs vs Redis/RabbitMQ/Celery.
- [ ] Add concise operational troubleshooting for logs, migrations, worker jobs, and gateway downtime.
- [ ] Perform a fresh-clone/full-start rehearsal using only README instructions.
- [ ] Rehearse the demo:
  - [ ] Health and browsing.
  - [ ] One-seat contention.
  - [ ] Expiration and re-hold.
  - [ ] OTP and success/failure payment modes.
  - [ ] Duplicate/race callback behavior.
  - [ ] Gateway-down fault isolation.
- [ ] Freeze features and fix only release-blocking issues near submission time.
- [ ] Verify the final commit, CI status, public URL, and documented commands.

---

## Final acceptance checklist

- [ ] `docker compose up --build` works from a clean clone.
- [ ] `GET /health` is fast and stays green with the gateway stopped.
- [ ] Movies, showtimes, and the seat map are browsable.
- [ ] `HOLD_TTL_SECONDS` is environment-configured.
- [ ] One atomic hold wins for one seat.
- [ ] 100-request collision test yields 1 success, 99 conflicts, and 0 oversells.
- [ ] An abandoned/expired hold becomes available again.
- [ ] OTP uses the provided gateway and gates payment.
- [ ] `/pay` uses the database price and returns `202` quickly.
- [ ] A separate worker calls `/charge` and retries transient failures.
- [ ] Duplicate callbacks are idempotent and return `200`.
- [ ] Failed payment never confirms a booking.
- [ ] Race callbacks are safe.
- [ ] Late success never steals a seat and queues exactly one refund.
- [ ] `BOOKED` is terminal for seat cleanup.
- [ ] Core unit and PostgreSQL integration tests pass.
- [ ] GitHub Actions is green.
- [ ] Public deployment is reachable.
- [ ] README contains exact verified commands, evidence, and public URL.
- [ ] `DECISIONS.md` records three genuine engineering tradeoffs.

## Optional work only after all acceptance checks pass

- [ ] Prometheus `/metrics` endpoint and small dashboard.
- [ ] OTP/hold rate limiting.
- [ ] More polished responsive UI and accessibility pass.
- [ ] WebSocket seat updates.
- [ ] Multi-seat/group booking.
- [ ] Authentication or account history.
- [ ] Advanced queue/broker or horizontal scaling experiments.
