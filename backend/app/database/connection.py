"""Create synchronous SQLAlchemy engines, sessions, and connection checks."""

import logging
from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config.settings import Settings

logger = logging.getLogger(__name__)


class DatabaseConfigurationError(RuntimeError):
    """Raised when a database URL is missing or invalid."""


class DatabaseConnectionError(RuntimeError):
    """Raised when PostgreSQL cannot be reached."""


def get_database_url() -> str:
    """Return the configured URL without exposing it in error messages."""
    database_url = Settings().database_url
    if database_url is None:
        raise DatabaseConfigurationError(
            "DATABASE_URL is not configured. Set it in the environment or backend .env."
        )
    return database_url.get_secret_value()


def create_database_engine(database_url: str) -> Engine:
    """Create an engine for an explicitly supplied database URL."""
    try:
        url = make_url(database_url)
        if (
            url.get_backend_name() != "postgresql"
            or url.get_driver_name() != "psycopg"
        ):
            raise DatabaseConfigurationError(
                "DATABASE_URL must use PostgreSQL with the psycopg 3 driver."
            )
        return create_engine(url, pool_pre_ping=True)
    except SQLAlchemyError:
        logger.error("Could not configure the database engine; verify DATABASE_URL.")
        raise DatabaseConfigurationError("The database configuration is invalid.") from None


@lru_cache(maxsize=1)
def get_database_engine() -> Engine:
    """Return the process-wide engine, creating it only when first requested."""
    return create_database_engine(get_database_url())


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a session factory bound to an engine."""
    return sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """Return the process-wide session factory."""
    return create_session_factory(get_database_engine())


def get_database_session() -> Generator[Session, None, None]:
    """Yield one request-scoped session and always close it afterward."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def check_database_connection(engine: Engine | None = None) -> None:
    """Check PostgreSQL connectivity and raise a safe, credential-free error."""
    try:
        with (engine or get_database_engine()).connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.error("PostgreSQL connection failed; verify DATABASE_URL and server status.")
        raise DatabaseConnectionError("PostgreSQL is unavailable.") from None
