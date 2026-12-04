"""Database connections.

user_conn(user_id)  -> runtime role, RLS active, identity set for this transaction only.
anon_conn()         -> runtime role with no identity (login/session lookups; sees no content).
owner_conn()        -> owner role, used only by setup and ingestion scripts.

The API reuses a small pool of runtime-role connections. This matters with the cloud database
(Neon): opening a new TLS connection for every query would add a network round trip each time.
The identity is set with set_config(..., is_local => true), so it ends with the transaction and
can never leak to the next request that reuses the same pooled connection.
"""
import threading
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()


def _get_pool() -> ConnectionPool:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ConnectionPool(
                conninfo=config.dsn(config.PG_APP_USER, config.PG_APP_PASSWORD),
                min_size=1,
                max_size=int(config.get("DB_POOL_MAX", "10")),  # concurrent requests sharing connections
                kwargs={"row_factory": dict_row},
                check=ConnectionPool.check_connection,  # Neon suspends idle computes: test before use
                max_idle=240,
                timeout=30,
                open=True,
            )
    return _pool


@contextmanager
def user_conn(user_id: int | None):
    """Runtime-role connection with the user's identity set for this transaction only."""
    with _get_pool().connection() as conn:
        with conn.transaction():
            conn.execute(
                "SELECT set_config('app.user_id', %s, true)",
                ("" if user_id is None else str(int(user_id)),),
            )
            yield conn


@contextmanager
def anon_conn():
    """Runtime role with NO identity: can read users/sessions for login, sees no content."""
    with user_conn(None) as conn:
        yield conn


@contextmanager
def owner_conn():
    with psycopg.connect(
        config.dsn(config.PG_OWNER_USER, config.PG_OWNER_PASSWORD), row_factory=dict_row
    ) as conn:
        yield conn


def vec_literal(vec: list[float]) -> str:
    """pgvector text format: '[0.1,0.2,...]'."""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
