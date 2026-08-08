# CinemaSeat system architecture

This diagram shows the deployed runtime architecture. PostgreSQL is the source of truth; Redis is a disposable read cache and is never used to decide seat ownership.

```mermaid
flowchart LR
    User([Cinema customer])

    subgraph Public[Public entry point]
        Nginx[Nginx reverse proxy<br/>port 8080]
    end

    subgraph App[CinemaSeat application]
        Frontend[React + TypeScript SPA<br/>static Nginx container]
        API[FastAPI modular monolith<br/>catalog, showtimes, bookings,<br/>OTP, payments, health]
        Worker[Background worker<br/>job polling, retries,<br/>hold cleanup]
    end

    subgraph Data[Data services]
        Postgres[(PostgreSQL<br/>authoritative state)]
        Redis[(Redis<br/>read-through cache)]
    end

    subgraph External[External integration]
        Gateway[OTP and payment gateway<br/>send, verify, charge, refund]
    end

    User -->|HTTP| Nginx
    Nginx -->|/| Frontend
    Nginx -->|/api/* and /health| API
    Frontend -->|relative /api/v1 requests| Nginx

    API -->|SQLAlchemy transactions| Postgres
    API <-->|catalog and seat-map cache| Redis
    API -->|synchronous OTP send and verify| Gateway

    Worker -->|claim durable jobs with<br/>FOR UPDATE SKIP LOCKED| Postgres
    Worker -->|expire abandoned holds| Postgres
    Worker -->|invalidate changed seat maps| Redis
    Worker -->|asynchronous charge and refund| Gateway

    Gateway -->|authenticated, idempotent<br/>payment callback| API

    classDef edge fill:#e8f1ff,stroke:#2563eb,color:#172554;
    classDef app fill:#ecfdf5,stroke:#059669,color:#064e3b;
    classDef store fill:#fff7ed,stroke:#ea580c,color:#7c2d12;
    classDef external fill:#faf5ff,stroke:#9333ea,color:#581c87;
    class Nginx edge;
    class Frontend,API,Worker app;
    class Postgres,Redis store;
    class Gateway external;
```

## Correctness and fault boundaries

- A conditional PostgreSQL `UPDATE ... RETURNING` atomically selects the winner when users contend for one seat.
- The API transaction creates a payment attempt and durable `CHARGE` job before returning `202`; the API never waits for the charge outcome.
- Workers claim jobs with leases, retry transient failures with backoff, and recover stale `RUNNING` jobs.
- A unique gateway `event_id` makes callbacks idempotent. Successful late payments enqueue a `REFUND` instead of stealing a seat.
- Redis caches movie, showtime, and seat-map reads with short TTLs and invalidation. Cache failure falls through to PostgreSQL.
- `/health`, browsing, seat holds, and already-enqueued work remain independent of gateway availability.
