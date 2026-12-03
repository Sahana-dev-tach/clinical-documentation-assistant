"""Reusable synchronous SQLAlchemy engine and session configuration."""

import logging
import os
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from config.settings import load_environment

logger = logging.getLogger(__name__)


class DatabaseConfigurationError(RuntimeError):
    """Raised when DATABASE_URL is missing or invalid."""


class DatabaseConnectionError(RuntimeError):
    """Raised when PostgreSQL cannot be reached or queried."""


def get_database_url() -> str:
    """Return DATABASE_URL without exposing it in errors or logs."""
    load_environment()
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise DatabaseConfigurationError(
            "DATABASE_URL is not configured in the MCP server environment."
        )
    return database_url


def create_database_engine(database_url: str) -> Engine:
    """Create an engine for the existing PostgreSQL database."""
    try:
        url = make_url(database_url)
    except (ArgumentError, TypeError):
        raise DatabaseConfigurationError("DATABASE_URL is invalid.") from None

    if (
        url.get_backend_name() != "postgresql"
        or url.get_driver_name() != "psycopg"
    ):
        raise DatabaseConfigurationError(
            "DATABASE_URL must use PostgreSQL with the psycopg 3 driver."
        )

    try:
        return create_engine(url, pool_pre_ping=True)
    except SQLAlchemyError:
        logger.error("Could not configure the MCP database engine.")
        raise DatabaseConfigurationError("The database configuration is invalid.") from None


@lru_cache(maxsize=1)
def get_database_engine() -> Engine:
    """Return the process-wide engine, creating it lazily."""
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
