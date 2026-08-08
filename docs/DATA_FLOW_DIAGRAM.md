# CinemaSeat data flow

## Level 0 — System context

```mermaid
flowchart LR
    Customer[Customer]
    CinemaSeat((CinemaSeat system))
    Gateway[OTP and payment gateway]

    Customer -->|browse, seat choice, phone, OTP, pay request| CinemaSeat
    CinemaSeat -->|catalog, seat state, hold result, booking/payment status| Customer
    CinemaSeat -->|OTP send/verify, charge, refund| Gateway
    Gateway -->|OTP result, charge acceptance, payment callback, refund result| CinemaSeat
```

## Level 1 — Application and persistent data flows

```mermaid
flowchart TB
    Customer[Customer / browser]
    Gateway[OTP and payment gateway]

    P1((1. Browse catalog<br/>and seat map))
    P2((2. Atomically<br/>hold seat))
    P3((3. Send and<br/>verify OTP))
    P4((4. Initiate<br/>payment))
    P5((5. Process charge<br/>or refund job))
    P6((6. Process payment<br/>callback))
    P7((7. Poll booking<br/>and payment status))
    P8((8. Expire<br/>abandoned holds))

    D1[(D1 Catalog<br/>movies, theatres,<br/>screens, seats)]
    D2[(D2 Inventory<br/>showtimes, show_seats)]
    D3[(D3 Booking and OTP<br/>bookings, otp_challenges)]
    D4[(D4 Payment ledger<br/>payment_attempts,<br/>payment_events)]
    D5[(D5 Durable queue<br/>jobs)]
    D6[(D6 Redis read cache<br/>catalog and seat maps)]

    Customer -->|movie/showtime/seat queries| P1
    P1 -->|cache lookup| D6
    D6 -->|cached response or miss| P1
    P1 -->|catalog query on miss| D1
    D1 -->|movie, theatre, screen, seat data| P1
    P1 -->|showtime and logical seat-state query| D2
    D2 -->|price, currency, status, held_until| P1
    P1 -->|cache fill| D6
    P1 -->|catalog and seat map with server_time| Customer

    Customer -->|showtime_id and seat_id| P2
    P2 -->|conditional ownership update| D2
    P2 -->|new HELD booking| D3
    P2 -->|seat-map invalidation| D6
    P2 -->|201 hold or 409 conflict| Customer

    Customer -->|phone and OTP code| P3
    P3 -->|validate booking and hold| D3
    P3 -->|validate owned show seat| D2
    P3 -->|OTP send/verify request| Gateway
    Gateway -->|accepted or verified/error| P3
    P3 -->|challenge delivery/verification and OTP_VERIFIED state| D3
    P3 -->|OTP result| Customer

    Customer -->|pay booking_id| P4
    P4 -->|lock and validate OTP_VERIFIED booking| D3
    P4 -->|read authoritative price and owned hold| D2
    P4 -->|create payment attempt| D4
    P4 -->|enqueue CHARGE| D5
    P4 -->|202 PAYMENT_PENDING| Customer

    D5 -->|leased CHARGE or REFUND job| P5
    D4 -->|payment data| P5
    P5 -->|charge/refund with idempotency key| Gateway
    Gateway -->|accepted, retryable error, or refund result| P5
    P5 -->|payment_id/status| D4
    P5 -->|done, retry schedule, attempts, last_error| D5
    P5 -->|REFUNDED state| D3

    Gateway -->|authenticated callback event| P6
    P6 -->|deduplicate event_id and update attempt| D4
    P6 -->|lock/read booking| D3
    P6 -->|lock/read owned seat and confirm when valid| D2
    P6 -->|CONFIRMED, PAYMENT_FAILED, or REFUND_PENDING| D3
    P6 -->|enqueue one REFUND for late success| D5
    P6 -->|invalidate confirmed seat map| D6
    P6 -->|200 received or duplicate| Gateway

    Customer -->|booking/payment status query| P7
    P7 -->|read and lazily expire booking| D3
    P7 -->|read job/payment progress| D4
    P7 -->|read retry metadata| D5
    P7 -->|current state and progress| Customer

    P8 -->|find/release expired HELD seats only| D2
    P8 -->|mark matching nonterminal bookings EXPIRED| D3
    P8 -->|invalidate affected seat maps| D6
```

## Data ownership rules

- `show_seats` owns the authoritative seat status, hold deadline, current booking owner, and price.
- `bookings` owns the customer-visible lifecycle: `HELD`, `OTP_VERIFIED`, `PAYMENT_PENDING`, `CONFIRMED`, failure, expiration, and refund states.
- `payment_attempts` records server-calculated charge data; `payment_events.event_id` prevents duplicate callback effects.
- `jobs` is the durable asynchronous queue for `CHARGE` and `REFUND` work, including leases, attempts, retry time, and last error.
- Redis contains reconstructible response data only. A Redis miss or outage never changes booking correctness.
