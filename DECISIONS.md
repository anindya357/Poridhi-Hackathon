# Architecture Decisions

This document records decisions that materially affect correctness, delivery speed, and operability. Detailed consequences and validation evidence will be added as implementation proceeds.

## ADR-001 — Modular monolith with a separate worker

Status: Accepted

Use one modular FastAPI codebase for domain logic and run asynchronous gateway jobs in a separate worker process. This keeps transactions local while isolating unreliable external calls.

## ADR-002 — PostgreSQL is the seat-state authority

Status: Accepted

Seat holds and bookings will use atomic PostgreSQL state transitions. In-memory or process-local locks cannot protect multiple API processes and are not authoritative.

## ADR-003 — PostgreSQL-backed job queue

Status: Accepted

Use a `jobs` table with transactional enqueueing and `FOR UPDATE SKIP LOCKED` claims. This avoids adding Redis or RabbitMQ during the hackathon while retaining retries and multiple-worker safety.

## ADR-004 — Idempotent callbacks and compensating refunds

Status: Accepted

Persist callback event IDs with `ON CONFLICT DO NOTHING`, then serialize business effects by
locking the booking, payment attempt, and show seat. Locate callbacks by `booking_ref` to tolerate
delivery before the charge response. A payment that succeeds without a valid owned hold never
claims a seat; it creates one PostgreSQL-backed refund job as a compensating action.

## ADR-005 — One public Nginx origin and one migration owner

Status: Accepted

Expose only Nginx as the browser-facing application origin. Nginx serves the production frontend
and proxies API and health traffic to the backend, so browser requests remain relative and avoid
cross-origin configuration. The backend runs the idempotent migration-and-seed bootstrap before
serving traffic; the worker waits for backend health and does not run bootstrap concurrently.

## ADR-006 — Redis accelerates reads but never owns booking state

Status: Accepted

Use Redis cache-aside for movies, movie showtimes, and short-lived seat maps. Coalesce cold misses
with a bounded distributed lock and invalidate seat maps after committed seat-state changes.
PostgreSQL remains authoritative for every hold, booking, payment, callback, expiration, and job.
Redis is non-persistent and failure is handled by a short circuit breaker followed by direct
PostgreSQL reads, so cache loss or eviction cannot oversell a seat or make the API unavailable.
