import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection, pool
from sqlalchemy.ext.asyncio import create_async_engine

from app.db.config import DatabaseSettings
from app.db.model_registry import metadata

config = context.config


if config.config_file_name is not None and config.attributes.get(
    "configure_logging", True
):
    fileConfig(
        config.config_file_name,
        disable_existing_loggers=False,
    )


target_metadata = metadata


def run_migrations_offline() -> None:
    """Generate PostgreSQL migration SQL without a database connection."""

    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(
    connection: Connection,
) -> None:
    """Execute migrations using an established database connection."""

    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create and dispose of the dedicated migration engine."""

    settings: DatabaseSettings = (
        config.attributes.get("database_settings") or DatabaseSettings()
    )

    engine = create_async_engine(
        url=settings.database_url,
        poolclass=pool.NullPool,
        echo=False,
        hide_parameters=True,
        connect_args={
            "connect_timeout": settings.connect_timeout,
        },
    )

    try:
        async with engine.connect() as connection:
            await connection.run_sync(do_run_migrations)

    finally:
        await engine.dispose()


def run_migrations_online() -> None:
    """Execute asynchronous migrations."""

    asyncio.run(
        run_async_migrations(),
        loop_factory=asyncio.SelectorEventLoop,
    )


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
