"""Thin, explicit data-access layer over SQLite (stdlib) or PostgreSQL (psycopg 3).

Usage::

    with database.session() as db:            # commits on success, rolls back on error
        user = db.insert("users", {"email": "a@b.c", "password_hash": "..."})
        rows = db.all("SELECT * FROM jobs WHERE source = ? ORDER BY posted_at DESC LIMIT ?", ["remoteok", 20])

SQL is written with ``?`` placeholders; they are translated for psycopg.
Never inline boolean/JSON literals in SQL — pass them as parameters.
Result rows are plain ``dict`` objects; JSON columns are decoded and boolean
columns converted based on :data:`app.db.schema.COLUMN_TYPES`.
"""
from __future__ import annotations

import json
import logging
import queue
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

from app.core.config import settings
from app.db.schema import COLUMN_TYPES, TABLE_MAP, Table

log = logging.getLogger(__name__)


# ── Time helpers ────────────────────────────────────────────────────────────
def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_iso() -> str:
    return iso(utcnow())  # type: ignore[return-value]


def parse_dt(value: Any) -> Optional[datetime]:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    s = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        try:
            dt = datetime.fromisoformat(s[:10])
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


# ── Value adaptation ────────────────────────────────────────────────────────
def _adapt_param(v: Any) -> Any:
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, datetime):
        return iso(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (dict, list)):
        return json.dumps(v, default=str)
    return v


def encode_value(col_type: Optional[str], v: Any) -> Any:
    if v is None:
        return None
    if col_type == "json":
        return json.dumps(v, default=str) if not isinstance(v, str) else v
    if col_type == "bool":
        return 1 if v else 0
    if col_type == "datetime":
        if isinstance(v, datetime):
            return iso(v)
        dt = parse_dt(v)
        return iso(dt) if dt else None
    if col_type == "date":
        if isinstance(v, datetime):
            return v.date().isoformat()
        if isinstance(v, date):
            return v.isoformat()
        s = str(v).strip()
        return s[:10] if s else None
    return _adapt_param(v)


def decode_value(col_type: Optional[str], v: Any) -> Any:
    if v is None:
        return None
    if col_type == "json":
        if isinstance(v, (dict, list)):
            return v
        try:
            return json.loads(v)
        except (TypeError, ValueError):
            return v
    if col_type == "bool":
        return bool(v)
    return v


def decode_row(row: Mapping[str, Any], extra_types: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in row.items():
        t = (extra_types or {}).get(k) or COLUMN_TYPES.get(k)
        out[k] = decode_value(t, v)
    return out


# ── Connection handling ─────────────────────────────────────────────────────
class _Dialect:
    sqlite = "sqlite"
    postgres = "postgres"


def _sqlite_path(url: str) -> str:
    # sqlite:///relative/or/absolute  ·  sqlite:////abs/path  ·  sqlite:///:memory:
    path = url.split("sqlite:///", 1)[1] if "sqlite:///" in url else url.split("sqlite://", 1)[1]
    return path


class Database:
    def __init__(self, url: str):
        self.url = url
        self.dialect = _Dialect.sqlite if url.startswith("sqlite") else _Dialect.postgres
        self._pool: "queue.LifoQueue" = queue.LifoQueue(maxsize=20)
        self._lock = threading.Lock()
        self._memory_conn: Optional[sqlite3.Connection] = None
        if self.dialect == _Dialect.sqlite:
            path = _sqlite_path(url)
            if path != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)

    # -- raw connections --------------------------------------------------
    def _new_connection(self):
        if self.dialect == _Dialect.sqlite:
            path = _sqlite_path(self.url)
            if path == ":memory:":
                # Shared in-memory database (tests). Serialised via self._lock.
                if self._memory_conn is None:
                    self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
                    self._memory_conn.row_factory = sqlite3.Row
                    self._memory_conn.execute("PRAGMA foreign_keys=ON")
                return self._memory_conn
            conn = sqlite3.connect(path, timeout=30, check_same_thread=False, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=30000")
            return conn
        try:
            import psycopg  # type: ignore
            from psycopg.rows import dict_row  # type: ignore
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("PostgreSQL support requires `pip install psycopg[binary]`") from exc
        return psycopg.connect(self.url, row_factory=dict_row, autocommit=False)

    def _acquire(self):
        if self.dialect == _Dialect.postgres:
            try:
                conn = self._pool.get_nowait()
                if conn.closed:
                    return self._new_connection()
                return conn
            except queue.Empty:
                return self._new_connection()
        return self._new_connection()

    def _release(self, conn, broken: bool = False) -> None:
        if self.dialect == _Dialect.postgres:
            if broken or conn.closed:
                try:
                    conn.close()
                except Exception:
                    pass
                return
            try:
                self._pool.put_nowait(conn)
            except queue.Full:
                conn.close()
        else:
            if conn is not self._memory_conn:
                conn.close()

    @contextmanager
    def session(self) -> Iterator["Session"]:
        is_memory = self.dialect == _Dialect.sqlite and _sqlite_path(self.url) == ":memory:"
        if is_memory:
            self._lock.acquire()
        conn = self._acquire()
        sess = Session(self, conn)
        broken = False
        try:
            sess.begin()
            yield sess
            sess.commit()
        except BaseException:
            broken = True
            try:
                sess.rollback()
            except Exception:
                pass
            raise
        finally:
            self._release(conn, broken=broken and self.dialect == _Dialect.postgres and getattr(conn, "closed", False))
            if is_memory:
                self._lock.release()


class Session:
    """A unit of work bound to one connection/transaction."""

    def __init__(self, database: Database, conn):
        self.database = database
        self.conn = conn
        self.dialect = database.dialect
        self._in_tx = False

    # -- transactions -----------------------------------------------------
    def begin(self) -> None:
        if self.dialect == _Dialect.sqlite and not self._in_tx:
            self.conn.execute("BEGIN")
        self._in_tx = True

    def commit(self) -> None:
        if not self._in_tx:
            return
        if self.dialect == _Dialect.sqlite:
            self.conn.execute("COMMIT")
        else:
            self.conn.commit()
        self._in_tx = False

    def rollback(self) -> None:
        if not self._in_tx:
            return
        if self.dialect == _Dialect.sqlite:
            self.conn.execute("ROLLBACK")
        else:
            self.conn.rollback()
        self._in_tx = False

    def checkpoint(self) -> None:
        """Commit current work and immediately start a new transaction (long-running jobs)."""
        self.commit()
        self.begin()

    # -- SQL execution ----------------------------------------------------
    def _translate(self, sql: str) -> str:
        if self.dialect == _Dialect.postgres:
            return sql.replace("%", "%%").replace("?", "%s")
        return sql

    def _exec(self, sql: str, params: Optional[Sequence[Any]] = None):
        params = [_adapt_param(p) for p in (params or [])]
        sql_t = self._translate(sql)
        if self.dialect == _Dialect.sqlite:
            return self.conn.execute(sql_t, params)
        cur = self.conn.cursor()
        cur.execute(sql_t, params)
        return cur

    def execute(self, sql: str, params: Optional[Sequence[Any]] = None) -> int:
        cur = self._exec(sql, params)
        return cur.rowcount if cur.rowcount is not None else 0

    def all(self, sql: str, params: Optional[Sequence[Any]] = None, types: Optional[Mapping[str, str]] = None) -> List[Dict[str, Any]]:
        cur = self._exec(sql, params)
        rows = cur.fetchall()
        return [decode_row(dict(r), types) for r in rows]

    def one(self, sql: str, params: Optional[Sequence[Any]] = None, types: Optional[Mapping[str, str]] = None) -> Optional[Dict[str, Any]]:
        cur = self._exec(sql, params)
        row = cur.fetchone()
        return decode_row(dict(row), types) if row is not None else None

    def scalar(self, sql: str, params: Optional[Sequence[Any]] = None) -> Any:
        cur = self._exec(sql, params)
        row = cur.fetchone()
        if row is None:
            return None
        if isinstance(row, sqlite3.Row):
            return row[0]
        if isinstance(row, dict):
            return next(iter(row.values()))
        return row[0]

    # -- table helpers ----------------------------------------------------
    @staticmethod
    def _table(name: str) -> Table:
        try:
            return TABLE_MAP[name]
        except KeyError as exc:
            raise ValueError(f"Unknown table {name}") from exc

    def _prepare(self, table: Table, values: Mapping[str, Any], *, for_insert: bool) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for k, v in values.items():
            col = table.by_name.get(k)
            if col is None:
                continue  # silently ignore unknown keys (e.g. API extras)
            out[k] = encode_value(col.type, v)
        if for_insert:
            ts = now_iso()
            for col in table.cols:
                if col.name in out:
                    continue
                if col.primary_key and col.type == "id":
                    out[col.name] = new_id()
                elif col.name in ("created_at", "updated_at") or (col.name == "started_at" and table.name == "automation_runs"):
                    out[col.name] = ts
                elif col.default is not None:
                    dv = col.default() if callable(col.default) else col.default
                    out[col.name] = encode_value(col.type, dv)
        elif "updated_at" in table.by_name and "updated_at" not in out:
            out["updated_at"] = now_iso()
        return out

    def insert(self, table_name: str, values: Mapping[str, Any], *, on_conflict: Optional[Sequence[str]] = None) -> Optional[Dict[str, Any]]:
        """Insert a row and return it. With ``on_conflict`` → ``ON CONFLICT DO NOTHING`` (returns None if skipped)."""
        table = self._table(table_name)
        data = self._prepare(table, values, for_insert=True)
        cols = list(data.keys())
        sql = f"INSERT INTO {table.name} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})"
        if on_conflict:
            sql += f" ON CONFLICT ({', '.join(on_conflict)}) DO NOTHING"
        sql += " RETURNING *"
        return self.one(sql, [data[c] for c in cols])

    def update(self, table_name: str, row_id: Any, values: Mapping[str, Any], *, user_id: Optional[str] = None, pk: str = "id") -> Optional[Dict[str, Any]]:
        table = self._table(table_name)
        data = self._prepare(table, values, for_insert=False)
        data.pop(pk, None)
        data.pop("user_id", None) if user_id else None
        if not data:
            return self.get(table_name, row_id, user_id=user_id, pk=pk)
        sets = ", ".join(f"{k} = ?" for k in data)
        params: List[Any] = list(data.values()) + [row_id]
        sql = f"UPDATE {table.name} SET {sets} WHERE {pk} = ?"
        if user_id is not None:
            sql += " AND user_id = ?"
            params.append(user_id)
        return self.one(sql + " RETURNING *", params)

    def get(self, table_name: str, row_id: Any, *, user_id: Optional[str] = None, pk: str = "id") -> Optional[Dict[str, Any]]:
        table = self._table(table_name)
        sql = f"SELECT * FROM {table.name} WHERE {pk} = ?"
        params: List[Any] = [row_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            params.append(user_id)
        return self.one(sql, params)

    def delete(self, table_name: str, row_id: Any, *, user_id: Optional[str] = None, pk: str = "id") -> bool:
        table = self._table(table_name)
        sql = f"DELETE FROM {table.name} WHERE {pk} = ?"
        params: List[Any] = [row_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            params.append(user_id)
        return self.execute(sql, params) > 0

    def _where(self, table: Table, where: Optional[Mapping[str, Any]]) -> Tuple[str, List[Any]]:
        if not where:
            return "", []
        clauses: List[str] = []
        params: List[Any] = []
        for k, v in where.items():
            col = table.by_name.get(k)
            if col is None:
                raise ValueError(f"Unknown column {table.name}.{k}")
            if v is None:
                clauses.append(f"{k} IS NULL")
            elif isinstance(v, (list, tuple, set)):
                vals = list(v)
                if not vals:
                    clauses.append("1 = 0")
                else:
                    clauses.append(f"{k} IN ({', '.join('?' for _ in vals)})")
                    params.extend(encode_value(col.type, x) for x in vals)
            else:
                clauses.append(f"{k} = ?")
                params.append(encode_value(col.type, v))
        return " WHERE " + " AND ".join(clauses), params

    def find(
        self,
        table_name: str,
        where: Optional[Mapping[str, Any]] = None,
        *,
        order_by: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        table = self._table(table_name)
        clause, params = self._where(table, where)
        sql = f"SELECT * FROM {table.name}{clause}"
        if order_by:
            sql += f" ORDER BY {order_by}"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        if offset:
            sql += " OFFSET ?"
            params.append(int(offset))
        return self.all(sql, params)

    def find_one(self, table_name: str, where: Mapping[str, Any], *, order_by: Optional[str] = None) -> Optional[Dict[str, Any]]:
        rows = self.find(table_name, where, order_by=order_by, limit=1)
        return rows[0] if rows else None

    def count(self, table_name: str, where: Optional[Mapping[str, Any]] = None) -> int:
        table = self._table(table_name)
        clause, params = self._where(table, where)
        return int(self.scalar(f"SELECT COUNT(*) FROM {table.name}{clause}", params) or 0)

    def update_where(self, table_name: str, where: Mapping[str, Any], values: Mapping[str, Any]) -> int:
        table = self._table(table_name)
        data = self._prepare(table, values, for_insert=False)
        clause, wparams = self._where(table, where)
        sets = ", ".join(f"{k} = ?" for k in data)
        return self.execute(f"UPDATE {table.name} SET {sets}{clause}", list(data.values()) + wparams)

    def delete_where(self, table_name: str, where: Mapping[str, Any]) -> int:
        table = self._table(table_name)
        clause, params = self._where(table, where)
        if not clause:
            raise ValueError("delete_where requires a condition")
        return self.execute(f"DELETE FROM {table.name}{clause}", params)

    # -- dialect helpers --------------------------------------------------
    def ilike(self, column: str) -> str:
        """SQL fragment for a case-insensitive LIKE on ``column`` (use with a ``?`` param)."""
        return f"LOWER({column}) LIKE LOWER(?)"

    @property
    def is_postgres(self) -> bool:
        return self.dialect == _Dialect.postgres


# ── Global database & FastAPI dependency ────────────────────────────────────
class _Holder:
    database: Optional[Database] = None


_holder = _Holder()


def get_database() -> Database:
    if _holder.database is None:
        _holder.database = Database(settings.database_url)
    return _holder.database


def configure_database(url: str) -> Database:
    """Point the process at a different database URL (tests / CLI)."""
    _holder.database = Database(url)
    return _holder.database


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional session for workers, scripts and services."""
    with get_database().session() as db:
        yield db


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one transaction per request."""
    with get_database().session() as db:
        yield db


def paginate_params(page: int, page_size: int, max_size: int = 100) -> Tuple[int, int]:
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 20), max_size))
    return page_size, (page - 1) * page_size


def chunks(seq: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for i in range(0, len(seq), size):
        yield seq[i : i + size]
