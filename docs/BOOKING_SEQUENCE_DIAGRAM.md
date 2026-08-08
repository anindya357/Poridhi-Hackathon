# CinemaSeat booking sequence

The primary sequence includes seat contention, OTP verification, asynchronous payment, callback processing, polling, and the late-success refund path.

```mermaid
sequenceDiagram
    autonumber
    actor User as Customer
    participant UI as React frontend
    participant Proxy as Nginx
    participant API as FastAPI
    participant Cache as Redis
    participant DB as PostgreSQL
    participant Worker as Job worker
    participant Gateway as OTP/payment gateway

    User->>UI: Browse movies and showtimes
    UI->>Proxy: GET /api/v1/movies and showtimes
    Proxy->>API: Forward API requests
    API->>Cache: Read cached response
    alt Cache hit
        Cache-->>API: Cached catalog data
    else Cache miss or Redis unavailable
        API->>DB: Query catalog/showtimes
        DB-->>API: Authoritative data
        API->>Cache: Store response with TTL if available
    end
    API-->>UI: Movies and showtimes

    loop Every 2-3 seconds while visible
        UI->>Proxy: GET /api/v1/showtimes/{id}/seats
        Proxy->>API: Forward seat-map request
        API->>Cache: Read short-lived seat map
        alt Seat-map cache miss
            API->>DB: Read show seats using database time
            DB-->>API: Seat state, price, held_until
            API->>Cache: Cache seat map briefly
        else Seat-map cache hit
            Cache-->>API: Cached seat map
        end
        API-->>UI: Seats plus server_time
    end

    User->>UI: Select one seat
    UI->>Proxy: POST /api/v1/showtimes/{id}/holds
    Proxy->>API: Forward hold request
    API->>DB: Conditional UPDATE ... RETURNING and INSERT booking in one transaction
    alt This request wins the seat
        DB-->>API: Commit HELD seat and booking
        API->>Cache: Invalidate this showtime seat map
        API-->>UI: 201 booking_ref, amount, expiry, server_time
    else Another request won first
        DB-->>API: No row claimed
        API-->>UI: 409 SEAT_UNAVAILABLE
        UI->>Proxy: Refresh seat map
    end

    User->>UI: Submit phone number
    UI->>Proxy: POST /bookings/{id}/otp/send
    Proxy->>API: Forward OTP send
    API->>DB: Validate active owned hold and save PENDING challenge
    API->>Gateway: POST /otp/send with phone and unique ref
    Gateway-->>API: Accepted
    API->>DB: Mark challenge SENT and save phone
    API-->>UI: 202 OTP accepted

    User->>UI: Submit OTP code
    UI->>Proxy: POST /bookings/{id}/otp/verify
    Proxy->>API: Forward OTP verification
    API->>DB: Validate hold and load active challenge
    API->>Gateway: POST /otp/verify with ref and code
    alt Valid OTP and hold still active
        Gateway-->>API: verified=true
        API->>DB: Mark challenge verified and booking OTP_VERIFIED
        API-->>UI: 200 OTP_VERIFIED
    else Invalid OTP, timeout, or expired hold
        Gateway-->>API: Error or invalid result
        API-->>UI: Controlled 4xx or 5xx error
    end

    User->>UI: Pay
    UI->>Proxy: POST /bookings/{id}/pay
    Proxy->>API: Forward payment request
    API->>DB: Lock booking/seat, validate OTP_VERIFIED, read DB price
    API->>DB: Create payment attempt, set PAYMENT_PENDING, enqueue CHARGE
    DB-->>API: Transaction committed
    API-->>UI: 202 PAYMENT_PENDING

    Worker->>DB: Claim CHARGE using FOR UPDATE SKIP LOCKED
    DB-->>Worker: Leased job and payment data
    Worker->>Gateway: POST /charge with idempotency key and callback URL

    par Gateway acceptance can race its callback
        Gateway-->>Worker: PENDING plus gateway payment_id
        Worker->>DB: Persist payment_id and complete job
    and Asynchronous result
        Gateway->>Proxy: POST /api/v1/payments/callback
        Proxy->>API: Forward authenticated callback
        API->>DB: INSERT payment event ON CONFLICT DO NOTHING
        API->>DB: Lock booking, payment attempt, and show seat
        alt Duplicate event_id
            API-->>Gateway: 200 duplicate, no side effects
        else FAILED
            API->>DB: Set payment and booking PAYMENT_FAILED
            API-->>Gateway: 200 received
        else SUCCEEDED and valid owned hold
            API->>DB: Set seat BOOKED and booking CONFIRMED
            API->>Cache: Invalidate seat map
            API-->>Gateway: 200 received
        else SUCCEEDED after hold loss or expiry
            API->>DB: Set REFUND_PENDING and enqueue one REFUND job
            API-->>Gateway: 200 received
            Worker->>DB: Claim REFUND job
            Worker->>Gateway: POST /refund with idempotency key
            Gateway-->>Worker: Refund accepted or already refunded
            Worker->>DB: Mark payment and booking REFUNDED
        end
    end

    loop Every 1-2 seconds after pay
        UI->>Proxy: GET /api/v1/bookings/{id}
        Proxy->>API: Forward booking poll
        API->>DB: Apply lazy expiry and read current status
        DB-->>API: Booking state
        API-->>UI: PAYMENT_PENDING, CONFIRMED, FAILED, EXPIRED, or refund state
    end

    alt Booking confirmed
        UI-->>User: Show final confirmation
    else Payment failed or expired
        UI-->>User: Explain failure and next action
    else Refund pending or refunded
        UI-->>User: Show refund progress/result
    end
```

## Timing rule

All expiry decisions use PostgreSQL `NOW()`. The browser countdown is presentation only and is corrected using `server_time` returned by the API.
