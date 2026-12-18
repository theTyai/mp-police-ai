"""Database connections.

user_conn(user_id)  -> runtime role, RLS active, identity set for this transaction only.
anon_conn()         -> runtime role with no identity (login/session lookups; sees no content).
owner_conn()        -> owner role, used only by setup and ingestion scripts.

The API reuses a small pool of runtime-role connections. This matters with the cloud database
(Neon): opening a new TLS connection for every query would add a network round trip each time.
The identity is set with set_config(..., is_local => true), so it ends with the transaction and
can never leak to the next request that reuses the same pooled connection.

Speed (every round trip to Neon costs ~110 ms from India/Nepal):
  * a pooled connection is tested only if it sat idle for a while (Neon may have closed it), not on every use;
  * BEGIN and setting the identity go to the server in one round trip.
"""
import threading
import time
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()
_last_used: dict[int, float] = {}     # id(connection) -> when it was last given back to the pool
RECHECK_AFTER = 30                    # seconds idle before a connection is tested again


def _check_if_idle(conn: psycopg.Connection) -> None:
    if time.monotonic() - _last_used.get(id(conn), 0) > RECHECK_AFTER:
        ConnectionPool.check_connection(conn)


def _mark_used(conn: psycopg.Connection) -> None:
    _last_used[id(conn)] = time.monotonic()


def _get_pool() -> ConnectionPool:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ConnectionPool(
                conninfo=config.dsn(config.PG_APP_USER, config.PG_APP_PASSWORD),
                min_size=1,
                max_size=int(config.get("DB_POOL_MAX", "10")),  # concurrent requests sharing connections
                kwargs={"row_factory": dict_row, "autocommit": True},     # transactions are opened by user_conn
                check=_check_if_idle,                   # Neon suspends idle computes: test a connection that sat idle
                reset=_mark_used,
                max_idle=240,
                timeout=30,
                open=True,
            )
    return _pool


@contextmanager
def user_conn(user_id: int | None):
    """Runtime-role connection with the user's identity set for this transaction only."""
    uid = "" if user_id is None else str(int(user_id))      # an int: safe to put in the SQL text
    with _get_pool().connection() as conn:
        conn.execute(f"BEGIN; SELECT set_config('app.user_id', '{uid}', true)")   # one round trip
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")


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
