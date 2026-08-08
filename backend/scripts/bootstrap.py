import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.db import engine
from scripts.seed import seed_database

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def migrate() -> None:
    config = Config(BACKEND_ROOT / "alembic.ini")
    config.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    command.upgrade(config, "head")


def main() -> None:
    migrate()

    async def seed_and_close() -> None:
        try:
            await seed_database()
        finally:
            await engine.dispose()

    asyncio.run(seed_and_close())


if __name__ == "__main__":
    main()
