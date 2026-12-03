"""Optional PostgreSQL checkpointer, so paused workflows survive a backend restart.

Enabled with ``WORKFLOW_CHECKPOINTER=postgres``. LangGraph's own tables are created in a
separate ``langgraph`` schema of the existing database (not managed by Alembic).

Privacy: checkpoints hold the workflow state, including consultation text, the patient
record, and drafts. They are stored in the same database as the clinical records and
are not deleted automatically. Use synthetic data only.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from typing import Any

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy.engine import make_url

CHECKPOINT_SCHEMA = "langgraph"


class ThreadedPostgresSaver(PostgresSaver):
    """PostgresSaver whose async methods run its sync methods in a worker thread.

    psycopg's async mode cannot use the default Windows event loop, so the async calls
    LangGraph makes are served by the sync saver over a thread-safe connection pool.
    """

    async def aget_tuple(self, config):
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(self, config, *, filter=None, before=None, limit=None) -> AsyncIterator[Any]:
        items = await asyncio.to_thread(
            lambda: list(self.list(config, filter=filter, before=before, limit=limit))
        )
        for item in items:
            yield item

    async def aput(self, config, checkpoint, metadata, new_versions):
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config, writes: Sequence[tuple[str, Any]], task_id, task_path=""):
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        await asyncio.to_thread(self.delete_thread, thread_id)


def libpq_url(sqlalchemy_url: str) -> str:
    """``postgresql+psycopg://...`` (SQLAlchemy) → ``postgresql://...`` (psycopg)."""
    url = make_url(sqlalchemy_url).set(drivername="postgresql")
    return url.render_as_string(hide_password=False)


def open_postgres_checkpointer(sqlalchemy_url: str) -> tuple[ThreadedPostgresSaver, ConnectionPool]:
    """Create the checkpoint schema and tables if needed, and return the saver and its pool.

    The caller closes the pool on shutdown.
    """
    conninfo = libpq_url(sqlalchemy_url)
    pool = ConnectionPool(
        conninfo,
        min_size=1,
        max_size=4,
        open=True,
        # PostgresSaver needs autocommit and dict rows; search_path keeps its tables in
        # their own schema, away from the application tables.
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": f"-c search_path={CHECKPOINT_SCHEMA}",
        },
    )
    try:
        with pool.connection() as connection:
            connection.execute(f"CREATE SCHEMA IF NOT EXISTS {CHECKPOINT_SCHEMA}")
        saver = ThreadedPostgresSaver(pool)
        saver.setup()  # idempotent: applies LangGraph's own table migrations
    except Exception:
        pool.close()
        raise
    return saver, pool
