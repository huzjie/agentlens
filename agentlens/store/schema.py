"""SQLite schema 与版本化迁移（PRAGMA user_version）。

迁移原则：
  1. `user_version` 从 0 开始，逐级往上跑；
  2. 每个版本一个纯 DDL 函数，幂等（IF NOT EXISTS）；
  3. 迁移中途异常立即回滚整个事务，**不允许半迁移状态**；
  4. 新版 schema 字段加了新列时，旧数据要能读（列可空 / 默认值）。

表设计（三张）：
  traces(trace_id PK, start_ns, end_ns, span_count, service)
  spans(id PK, trace_id, span_id, parent_span_id, name, kind, operation,
        start_ns, end_ns, duration_ns, status_code, error_type,
        service, scope, attributes_json, events_json, resource_json,
        digest)  -- digest 唯一索引用于幂等导入
  imports(id PK, source, imported_at, spans, duplicates, note)
"""
from __future__ import annotations

import sqlite3
from typing import Sequence

SCHEMA_VERSION = 2

_V1_STATEMENTS: Sequence[str] = (
    """
    CREATE TABLE IF NOT EXISTS traces (
        trace_id TEXT PRIMARY KEY,
        start_ns INTEGER NOT NULL DEFAULT 0,
        end_ns INTEGER NOT NULL DEFAULT 0,
        span_count INTEGER NOT NULL DEFAULT 0,
        service TEXT NOT NULL DEFAULT ''
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS spans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trace_id TEXT NOT NULL,
        span_id TEXT NOT NULL,
        parent_span_id TEXT NOT NULL DEFAULT '',
        name TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL DEFAULT 'internal',
        operation TEXT NOT NULL DEFAULT '',
        start_ns INTEGER NOT NULL DEFAULT 0,
        end_ns INTEGER NOT NULL DEFAULT 0,
        duration_ns INTEGER NOT NULL DEFAULT 0,
        status_code TEXT NOT NULL DEFAULT 'unset',
        error_type TEXT NOT NULL DEFAULT '',
        service TEXT NOT NULL DEFAULT '',
        scope TEXT NOT NULL DEFAULT '',
        attributes_json TEXT NOT NULL DEFAULT '{}',
        events_json TEXT NOT NULL DEFAULT '[]',
        resource_json TEXT NOT NULL DEFAULT '{}',
        digest TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_spans_trace ON spans(trace_id)",
    "CREATE INDEX IF NOT EXISTS idx_spans_operation ON spans(operation)",
    "CREATE INDEX IF NOT EXISTS idx_spans_start ON spans(start_ns)",
)

_V2_STATEMENTS: Sequence[str] = (
    """
    CREATE TABLE IF NOT EXISTS imports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source TEXT NOT NULL DEFAULT '',
        imported_at TEXT NOT NULL DEFAULT '',
        spans INTEGER NOT NULL DEFAULT 0,
        duplicates INTEGER NOT NULL DEFAULT 0,
        note TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_spans_digest ON spans(digest)",
    "CREATE INDEX IF NOT EXISTS idx_spans_service ON spans(service)",
)


def _user_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0]) if row else 0


def apply_migrations(conn: sqlite3.Connection) -> int:
    """把库升级到 SCHEMA_VERSION，返回升级前的版本号。"""
    current = _user_version(conn)
    if current >= SCHEMA_VERSION:
        return current
    try:
        conn.execute("BEGIN IMMEDIATE")
        if current < 1:
            for stmt in _V1_STATEMENTS:
                conn.execute(stmt)
        if current < 2:
            for stmt in _V2_STATEMENTS:
                conn.execute(stmt)
        conn.execute("PRAGMA user_version = %d" % SCHEMA_VERSION)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return current


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None
