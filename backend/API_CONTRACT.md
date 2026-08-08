# CinemaSeat API Contract (Initial)

Base path for domain endpoints: `/api/v1`
Media type: `application/json`
Timestamps: ISO 8601 UTC with timezone information
Money: integer minor units plus a three-letter currency code

## Health

### `GET /health`

Returns `200 OK` without contacting PostgreSQL or the external gateway.

```json
{
  "status": "ok"
}
```

## Implemented domain routes

| Method | Route | Success |
|---|---|---|
| GET | `/api/v1/movies` | `200` |
| GET | `/api/v1/movies/{movie_id}/showtimes` | `200` |
| GET | `/api/v1/showtimes/{showtime_id}/seats` | `200` |
| POST | `/api/v1/showtimes/{showtime_id}/holds` | `201` |
| GET | `/api/v1/bookings/{booking_id}` | `200` |
| POST | `/api/v1/bookings/{booking_id}/otp/send` | `202` |
| POST | `/api/v1/bookings/{booking_id}/otp/verify` | `200` |
| POST | `/api/v1/bookings/{booking_id}/pay` | `202` |
| POST | `/api/v1/payments/callback` | `200` |

## Implemented catalog and booking resources

`GET /api/v1/movies` returns a `movies` array. Each movie contains `id`, `title`,
`duration_minutes`, and `poster_url`.

`GET /api/v1/movies/{movie_id}/showtimes` returns the movie plus its ordered showtimes,
including screen and theatre information.

`GET /api/v1/showtimes/{showtime_id}/seats` returns database `server_time` and seats with
`seat_id`, display `label`, row/number, authoritative minor-unit price, currency, effective status,
and `held_until`. An expired persisted `HELD` row is represented as `AVAILABLE` with a null
`held_until`.

Catalog, showtime, and seat-map GET responses may be served from Redis without changing their
schema. Seat maps use a one-second default TTL and are invalidated after authoritative seat-state
changes. Every hold and booking decision still executes against PostgreSQL; a Redis outage falls
back to the database and does not change API status or response conventions.

Create a one-seat hold:

```http
POST /api/v1/showtimes/{showtime_id}/holds
Content-Type: application/json

{"seat_id":"3839a8d5-3016-577f-94d2-af93595e64d2"}
```

Only `seat_id` is accepted. Amount and currency are always read from `show_seats`. A successful
claim returns `201` with booking identifiers, authoritative amount/currency, database server time,
and expiry. Active contention returns `409 SEAT_UNAVAILABLE`.

`GET /api/v1/bookings/{booking_id}` returns the booking state and authoritative seat price for
frontend polling. Polling an elapsed booking lazily persists `EXPIRED` and releases its seat when
that booking still owns the expired `HELD` row.

## OTP

Send an OTP to a Bangladeshi mobile number:

```http
POST /api/v1/bookings/{booking_id}/otp/send
Content-Type: application/json

{"phone":"01712345678"}
```

The endpoint validates active seat ownership, persists a unique challenge before contacting the
gateway, and returns `202` after the gateway accepts it. Repeated sends within
`OTP_RESEND_COOLDOWN_SECONDS` return `429 OTP_RESEND_TOO_SOON`.

Verify the latest active challenge:

```http
POST /api/v1/bookings/{booking_id}/otp/verify
Content-Type: application/json

{"code":"123456"}
```

Success transitions the booking from `HELD` to `OTP_VERIFIED`. Invalid codes return
`400 OTP_INVALID`; elapsed/terminal bookings cannot verify. Gateway timeouts return
`504 OTP_GATEWAY_TIMEOUT`, and unavailable gateway responses return `503` without advancing the
booking state.

## Asynchronous payment initiation

```http
POST /api/v1/bookings/{booking_id}/pay
```

The endpoint accepts no client amount. It requires an `OTP_VERIFIED` booking with an active,
still-owned hold, reads price/currency from `show_seats`, creates the payment attempt and `CHARGE`
job, transitions the booking to `PAYMENT_PENDING`, commits, and returns `202`. Repeated calls return
`409 PAYMENT_ALREADY_INITIATED`.

The worker calls `POST {GATEWAY_URL}/charge` with the internal `payment_ref` as
`Idempotency-Key` and `PAYMENT_CALLBACK_URL` as the callback. Timeouts, network errors, and gateway
5xx responses return the job to `PENDING` with bounded exponential backoff.

For a host-run API, the development callback URL is
`http://host.docker.internal:8000/api/v1/payments/callback`, so it is reachable from the gateway
container. The complete Compose stack uses the internal service URL
`http://backend:8000/api/v1/payments/callback`.

Inspect asynchronous progress:

```http
GET /api/v1/bookings/{booking_id}/payment
```

The response contains authoritative payment state, gateway payment ID when known, job state,
attempt count, next attempt time, and last error.

## Payment callback and refunds

```http
POST /api/v1/payments/callback
Content-Type: application/json

{
  "event_id": "evt_123",
  "payment_id": "pay_123",
  "booking_ref": "bk_123",
  "status": "SUCCEEDED",
  "amount": 45000,
  "currency": "BDT",
  "timestamp": "2026-08-08T12:00:00Z"
}
```

The schema forbids unknown fields and accepts only `SUCCEEDED`, `FAILED`, or `REFUNDED`.
Callbacks are located by `booking_ref`, so a race callback can persist `payment_id` before the
charge response. The handler inserts the event with `ON CONFLICT(event_id) DO NOTHING`, locks the
booking, payment attempt, and show seat, and returns `200` for valid duplicate delivery.

The callback must include `X-Signature`, the lowercase hexadecimal HMAC-SHA256 of the exact raw
request body using `GATEWAY_SECRET`. Missing or invalid signatures return
`401 INVALID_GATEWAY_SIGNATURE`. If `X-Gateway-Event` is supplied, it must match the payload's
`event_id`.

A success confirms only an unexpired hold still owned by the booking. A late success never changes
the current seat owner; it transitions to `REFUND_PENDING` and transactionally enqueues one
`REFUND` job. The worker calls `/refund` with retries, and the eventual `REFUNDED` callback advances
the payment and booking to `REFUNDED`.

## State values

- Seat: `AVAILABLE`, `HELD`, `BOOKED`.
- Booking: `HELD`, `OTP_VERIFIED`, `PAYMENT_PENDING`, `CONFIRMED`, `PAYMENT_FAILED`, `EXPIRED`, `REFUND_PENDING`, `REFUNDED`.
- Job: `PENDING`, `RUNNING`, `DONE`, `FAILED`.

## Error envelope

All expected API errors use:

```json
{
  "error": {
    "code": "SEAT_UNAVAILABLE",
    "message": "The selected seat is no longer available.",
    "details": null
  }
}
```

`details` may be an object, array, scalar, or `null`. Validation errors use the same envelope.

## Status conventions

- `400 Bad Request`: valid JSON but invalid business input.
- `404 Not Found`: resource does not exist.
- `409 Conflict`: expected concurrency/state conflict, including an unavailable seat.
- `422 Unprocessable Entity`: request schema validation failed.
- `502 Bad Gateway`: the external gateway returned an invalid/failing response.
- `503 Service Unavailable`: a required dependency is temporarily unavailable.
- `500 Internal Server Error`: unexpected server failure only.
