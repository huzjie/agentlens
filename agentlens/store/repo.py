"""SpanStore：对 spans / traces 表的一切读写。

线程模型：ThreadingHTTPServer 每请求一线程共用一条连接，所以
  - `check_same_thread=False`
  - `isolation_level=None`（自己显式 BEGIN/COMMIT，不用 sqlite3 的隐式事务）
  - 写操作包在 `_Locked` 的锁里（SQLite 单写者）。
"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from ..contract.errors import StoreError
from ..contract.model import Span, SpanKind, StatusCode, Trace, make_trace
from .codec import canonical_span_json, decode_attrs, encode_attrs
from .schema import SCHEMA_VERSION, apply_migrations, table_exists

_SPAN_COLS = (
    "trace_id", "span_id", "parent_span_id", "name", "kind", "operation",
    "start_ns", "end_ns", "duration_ns", "status_code", "error_type",
    "service", "scope", "attributes_json", "events_json", "resource_json",
    "digest",
)


class SpanStore:
    def __init__(self, path: str = ":memory:") -> None:
        self.path = path
        if path != ":memory:" and os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False,
                                    isolation_level=None, timeout=30.0)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        with self._lock:
            apply_migrations(self.conn)

    # ------------------------------------------------------------------ 事务
    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    # ------------------------------------------------------------------ 写入
    def insert_spans(self, spans: Iterable[Span], *,
                     source: str = "", note: str = "") -> Tuple[int, int]:
        """幂等写入，返回 (新增条数, 重复条数)。

        去重键是 `digest`（规范化后的整条 span 哈希），而不是
        (trace_id, span_id)：同一 span 补报了更多属性（例如第二次上报
        带了 token 数）时**应该**被存成更新后的那一条，而不是静默丢弃
        也不该变成两条。
        """
        items = list(spans)
        if not items:
            return 0, 0
        inserted = duplicates = 0
        with self._tx() as conn:
            for span in items:
                digest = canonical_span_json(span)
                exists = conn.execute(
                    "SELECT 1 FROM spans WHERE digest=?", (digest,)).fetchone()
                if exists:
                    duplicates += 1
                    continue
                # 同 (trace, span) 但内容变了 —— 更新原行（补报属性）
                old = conn.execute(
                    "SELECT id FROM spans WHERE trace_id=? AND span_id=?",
                    (span.trace_id, span.span_id)).fetchone()
                row = _span_row(span, digest)
                if old is not None:
                    assignments = ", ".join("%s=?" % c for c in _SPAN_COLS if c != "digest")
                    values = [row[c] for c in _SPAN_COLS if c != "digest"]
                    values.append(old["id"])
                    conn.execute("UPDATE spans SET %s WHERE id=?" % assignments, values)
                else:
                    placeholders = ",".join("?" * len(_SPAN_COLS))
                    conn.execute(
                        "INSERT INTO spans (%s) VALUES (%s)" % (
                            ",".join(_SPAN_COLS), placeholders),
                        [row[c] for c in _SPAN_COLS])
                inserted += 1
            self._refresh_traces(conn, {s.trace_id for s in items})
            conn.execute(
                "INSERT INTO imports(source, imported_at, spans, duplicates, note) "
                "VALUES (?,?,?,?,?)",
                (source, _now_iso(), inserted, duplicates, note))
        return inserted, duplicates

    def _refresh_traces(self, conn: sqlite3.Connection, trace_ids: Iterable[str]) -> None:
        for tid in set(trace_ids):
            agg = conn.execute(
                "SELECT MIN(start_ns), MAX(end_ns), COUNT(*), "
                "COALESCE(MAX(service),'') FROM spans WHERE trace_id=?",
                (tid,)).fetchone()
            conn.execute(
                "INSERT INTO traces(trace_id, start_ns, end_ns, span_count, service) "
                "VALUES (?,?,?,?,?) "
                "ON CONFLICT(trace_id) DO UPDATE SET "
                "start_ns=excluded.start_ns, end_ns=excluded.end_ns, "
                "span_count=excluded.span_count, service=excluded.service",
                (tid, agg[0] or 0, agg[1] or 0, agg[2] or 0, agg[3] or ""))

    # ------------------------------------------------------------------ 读取
    def span_count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM spans").fetchone()[0])

    def trace_count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM traces").fetchone()[0])

    def list_traces(self, *, since_ns: int = 0, until_ns: int = 0,
                    service: str = "", limit: int = 0,
                    offset: int = 0) -> List[Dict[str, Any]]:
        sql = ["SELECT t.*, (SELECT COUNT(*) FROM spans s WHERE s.trace_id=t.trace_id "
               "AND s.status_code='error') AS error_spans FROM traces t WHERE 1=1"]
        args: List[Any] = []
        if since_ns:
            sql.append("AND t.end_ns >= ?")
            args.append(since_ns)
        if until_ns:
            sql.append("AND t.start_ns <= ?")
            args.append(until_ns)
        if service:
            sql.append("AND EXISTS (SELECT 1 FROM spans s WHERE s.trace_id=t.trace_id "
                       "AND s.service=?)")
            args.append(service)
        sql.append("ORDER BY t.start_ns DESC")
        if limit:
            sql.append("LIMIT ? OFFSET ?")
            args.extend([limit, offset])
        return [dict(r) for r in self.conn.execute(" ".join(sql), args).fetchall()]

    def trace_spans(self, trace_id: str) -> List[Span]:
        rows = self.conn.execute(
            "SELECT * FROM spans WHERE trace_id=? ORDER BY start_ns ASC, id ASC",
            (trace_id,)).fetchall()
        return [_row_span(r) for r in rows]

    def get_trace(self, trace_id: str) -> Optional[Trace]:
        spans = self.trace_spans(trace_id)
        if not spans:
            return None
        return make_trace(trace_id, spans)

    def all_spans(self, *, operation: str = "", service: str = "",
                  since_ns: int = 0, until_ns: int = 0,
                  trace_id: str = "") -> List[Span]:
        sql = ["SELECT * FROM spans WHERE 1=1"]
        args: List[Any] = []
        if operation:
            sql.append("AND operation=?")
            args.append(operation)
        if service:
            sql.append("AND service=?")
            args.append(service)
        if since_ns:
            sql.append("AND end_ns >= ?")
            args.append(since_ns)
        if until_ns:
            sql.append("AND start_ns <= ?")
            args.append(until_ns)
        if trace_id:
            sql.append("AND trace_id=?")
            args.append(trace_id)
        sql.append("ORDER BY start_ns ASC")
        return [_row_span(r) for r in self.conn.execute(" ".join(sql), args).fetchall()]

    def iter_traces(self, *, since_ns: int = 0, until_ns: int = 0,
                    service: str = "", trace_id: str = "") -> Iterator[Trace]:
        for row in self.list_traces(since_ns=since_ns, until_ns=until_ns,
                                    service=service):
            if trace_id and row["trace_id"] != trace_id:
                continue
            trace = self.get_trace(row["trace_id"])
            if trace is not None:
                yield trace

    def imports(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM imports ORDER BY id DESC").fetchall()]

    # ------------------------------------------------------------------ 结构校验
    def schema_version(self) -> int:
        row = self.conn.execute("PRAGMA user_version").fetchone()
        return int(row[0]) if row else 0

    def table_columns(self, table: str) -> List[str]:
        if not table_exists(self.conn, table):
            return []
        rows = self.conn.execute("PRAGMA table_info(%s)" % table).fetchall()
        return [r["name"] for r in rows]

    def tables(self) -> List[str]:
        rows = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()
        return [r["name"] for r in rows]


# ---------------------------------------------------------------------- 行映射

def _span_row(span: Span, digest: str = "") -> Dict[str, Any]:
    return {
        "trace_id": span.trace_id,
        "span_id": span.span_id,
        "parent_span_id": span.parent_span_id,
        "name": span.name,
        "kind": span.kind.value if isinstance(span.kind, SpanKind) else str(span.kind),
        "operation": span.operation,
        "start_ns": span.start_ns,
        "end_ns": span.end_ns,
        "duration_ns": span.duration_ns,
        "status_code": span.status_code.value if isinstance(
            span.status_code, StatusCode) else str(span.status_code),
        "error_type": span.error_type,
        "service": span.service,
        "scope": span.scope,
        "attributes_json": encode_attrs(span.attributes),
        "events_json": __import__("json").dumps(span.events, ensure_ascii=False,
                                                default=str),
        "resource_json": encode_attrs(span.resource),
        "digest": digest,
    }


def _row_span(row: sqlite3.Row) -> Span:
    import json

    def _loads(text: Any, fallback: Any) -> Any:
        if not text:
            return fallback
        try:
            return json.loads(text)
        except (TypeError, ValueError):
            return fallback

    return Span(
        trace_id=row["trace_id"],
        span_id=row["span_id"],
        parent_span_id=row["parent_span_id"] or "",
        name=row["name"] or "",
        kind=SpanKind.from_otlp(row["kind"]),
        start_ns=int(row["start_ns"] or 0),
        end_ns=int(row["end_ns"] or 0),
        status_code=StatusCode.from_otlp(row["status_code"]),
        status_message="",
        attributes=decode_attrs(row["attributes_json"]),
        events=_loads(row["events_json"], []),
        resource=decode_attrs(row["resource_json"]),
        scope=row["scope"] or "",
    )


def trace_as_spans(trace: Trace) -> List[Span]:
    return list(trace.spans)


def list_trace_ids(store: SpanStore, limit: int = 0) -> List[str]:
    sql = "SELECT trace_id FROM traces ORDER BY start_ns DESC"
    if limit:
        sql += " LIMIT %d" % int(limit)
    return [r[0] for r in store.conn.execute(sql).fetchall()]


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
