import asyncio
import uuid

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import SessionFactory, engine
from scripts.seed import LOAD_TEST_SEAT_ID, LOAD_TEST_SHOWTIME_ID

EXPECTED_COUNTS = {
    "movies": 3,
    "theatres": 2,
    "screens": 4,
    "seats": 288,
    "showtimes": 6,
    "show_seats": 432,
}

REQUIRED_INDEXES = {
    "ix_bookings_booking_ref",
    "ix_jobs_claimable",
    "ix_jobs_stale_running",
    "ix_otp_challenges_ref",
    "ix_payment_attempts_gateway_payment_id",
    "ix_payment_attempts_payment_ref",
    "ix_payment_events_event_id",
    "ix_show_seats_expired_holds",
    "ix_show_seats_showtime",
}

REQUIRED_CONSTRAINTS = {
    "ck_bookings_status_valid",
    "ck_jobs_attempts_nonnegative",
    "ck_jobs_lock_consistent",
    "ck_jobs_status_valid",
    "ck_jobs_type_valid",
    "ck_otp_challenges_send_status_valid",
    "ck_payment_attempts_amount_positive",
    "ck_payment_attempts_currency_format",
    "ck_payment_attempts_status_valid",
    "ck_seats_row_label_format",
    "ck_seats_seat_number_positive",
    "ck_show_seats_currency_format",
    "ck_show_seats_ownership_consistent",
    "ck_show_seats_price_positive",
    "ck_show_seats_status_valid",
    "uq_seats_screen_row_number",
    "uq_show_seats_showtime_seat",
}


async def expect_integrity_error(session, statement: str, parameters: dict) -> None:
    try:
        async with session.begin_nested():
            await session.execute(text(statement), parameters)
    except IntegrityError:
        return
    raise AssertionError("Database accepted data that should violate an integrity constraint")


async def verify() -> None:
    async with SessionFactory() as session:
        actual_counts = {}
        for table_name in EXPECTED_COUNTS:
            actual_counts[table_name] = await session.scalar(
                text(f"SELECT count(*) FROM {table_name}")
            )
        assert actual_counts == EXPECTED_COUNTS, (actual_counts, EXPECTED_COUNTS)

        coverage_failures = await session.scalar(
            text(
                """
                SELECT count(*)
                FROM (
                    SELECT st.id
                    FROM showtimes AS st
                    JOIN seats AS s ON s.screen_id = st.screen_id
                    LEFT JOIN show_seats AS ss
                      ON ss.showtime_id = st.id AND ss.seat_id = s.id
                    GROUP BY st.id
                    HAVING count(ss.id) <> count(s.id)
                ) AS incomplete_showtimes
                """
            )
        )
        assert coverage_failures == 0, f"{coverage_failures} showtimes have incomplete seat maps"

        duplicate_show_seats = await session.scalar(
            text(
                """
                SELECT count(*)
                FROM (
                    SELECT showtime_id, seat_id
                    FROM show_seats
                    GROUP BY showtime_id, seat_id
                    HAVING count(*) > 1
                ) AS duplicates
                """
            )
        )
        assert duplicate_show_seats == 0

        load_target = (
            await session.execute(
                text(
                    """
                    SELECT s.row_label, s.seat_number, st.starts_at > now() AS is_future
                    FROM show_seats AS ss
                    JOIN seats AS s ON s.id = ss.seat_id
                    JOIN showtimes AS st ON st.id = ss.showtime_id
                    WHERE ss.showtime_id = :showtime_id AND ss.seat_id = :seat_id
                    """
                ),
                {"showtime_id": LOAD_TEST_SHOWTIME_ID, "seat_id": LOAD_TEST_SEAT_ID},
            )
        ).one()
        assert (load_target.row_label, load_target.seat_number) == ("F", 12)
        assert load_target.is_future

        indexes = set(
            await session.scalars(
                text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
            )
        )
        assert REQUIRED_INDEXES <= indexes, REQUIRED_INDEXES - indexes

        constraints = set(
            await session.scalars(
                text(
                    """
                    SELECT conname
                    FROM pg_constraint
                    WHERE connamespace = 'public'::regnamespace
                    """
                )
            )
        )
        assert REQUIRED_CONSTRAINTS <= constraints, REQUIRED_CONSTRAINTS - constraints

        revision = await session.scalar(text("SELECT version_num FROM alembic_version"))
        assert revision is not None

        existing_show_seat = (
            await session.execute(
                text(
                    """
                    SELECT showtime_id, seat_id, price_minor, currency
                    FROM show_seats
                    LIMIT 1
                    """
                )
            )
        ).one()
        await expect_integrity_error(
            session,
            """
            INSERT INTO show_seats
                (id, showtime_id, seat_id, price_minor, currency, status)
            VALUES
                (:id, :showtime_id, :seat_id, :price_minor, :currency, 'AVAILABLE')
            """,
            {
                "id": uuid.uuid4(),
                "showtime_id": existing_show_seat.showtime_id,
                "seat_id": existing_show_seat.seat_id,
                "price_minor": existing_show_seat.price_minor,
                "currency": existing_show_seat.currency,
            },
        )

        duplicate_event_id = f"phase1-check-{uuid.uuid4()}"
        await expect_integrity_error(
            session,
            """
            INSERT INTO payment_events (id, event_id, status, payload)
            VALUES
                (:first_id, :event_id, 'SUCCEEDED', '{}'::jsonb),
                (:second_id, :event_id, 'SUCCEEDED', '{}'::jsonb)
            """,
            {
                "first_id": uuid.uuid4(),
                "second_id": uuid.uuid4(),
                "event_id": duplicate_event_id,
            },
        )

        screen_id = await session.scalar(text("SELECT id FROM screens LIMIT 1"))
        await expect_integrity_error(
            session,
            """
            INSERT INTO seats (id, screen_id, row_label, seat_number)
            VALUES (:id, :screen_id, 'a', 0)
            """,
            {"id": uuid.uuid4(), "screen_id": screen_id},
        )

    print("Phase 1 database verification passed:", actual_counts)
    print(f"Verified load-test showtime: {LOAD_TEST_SHOWTIME_ID}")
    print(f"Verified load-test seat F12: {LOAD_TEST_SEAT_ID}")


async def main() -> None:
    try:
        await verify()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
