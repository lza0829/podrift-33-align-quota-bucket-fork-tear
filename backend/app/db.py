from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS images (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          tag TEXT NOT NULL,
          pull_state TEXT NOT NULL,
          layers_done INTEGER NOT NULL DEFAULT 0,
          layers_total INTEGER NOT NULL DEFAULT 4,
          ready_at TEXT
        );
        CREATE TABLE IF NOT EXISTS pods (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          image_id INTEGER,
          run_state TEXT NOT NULL,
          sidecar TEXT,
          cpu_quota REAL NOT NULL DEFAULT 1.0,
          mem_quota_mb INTEGER NOT NULL DEFAULT 512,
          FOREIGN KEY(image_id) REFERENCES images(id)
        );
        CREATE TABLE IF NOT EXISTS start_orders (
          id INTEGER PRIMARY KEY,
          pod_id INTEGER NOT NULL,
          action TEXT NOT NULL,
          target_image_id INTEGER,
          status TEXT NOT NULL,
          note TEXT,
          created_at TEXT NOT NULL,
          FOREIGN KEY(pod_id) REFERENCES pods(id)
        );
        CREATE TABLE IF NOT EXISTS probes (
          id INTEGER PRIMARY KEY,
          pod_id INTEGER NOT NULL UNIQUE,
          color TEXT NOT NULL,
          fail_streak INTEGER NOT NULL DEFAULT 0,
          updated_at TEXT,
          FOREIGN KEY(pod_id) REFERENCES pods(id)
        );
        CREATE TABLE IF NOT EXISTS quotas (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          cpu_used REAL NOT NULL,
          cpu_limit REAL NOT NULL,
          mem_used_mb INTEGER NOT NULL,
          mem_limit_mb INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS restart_policy (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          mode TEXT NOT NULL,
          backoff_sec INTEGER NOT NULL DEFAULT 5
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          ref TEXT,
          detail TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS quota_occupancies (
          id INTEGER PRIMARY KEY,
          quota_id INTEGER NOT NULL DEFAULT 1,
          pod_id INTEGER UNIQUE,
          owner_name TEXT NOT NULL,
          cpu_used REAL NOT NULL DEFAULT 0,
          mem_used_mb INTEGER NOT NULL DEFAULT 0,
          cpu_entitlement REAL NOT NULL DEFAULT 0,
          mem_entitlement_mb INTEGER NOT NULL DEFAULT 0,
          is_over INTEGER NOT NULL DEFAULT 0,
          note TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          FOREIGN KEY(quota_id) REFERENCES quotas(id),
          FOREIGN KEY(pod_id) REFERENCES pods(id)
        );
        CREATE TABLE IF NOT EXISTS overage_projection (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          overage_count INTEGER NOT NULL DEFAULT 0,
          truth_source TEXT NOT NULL DEFAULT 'detail',
          version INTEGER NOT NULL DEFAULT 1,
          manually_edited INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS overage_diff_stele (
          id INTEGER PRIMARY KEY,
          at TEXT NOT NULL,
          arm TEXT NOT NULL,
          trigger TEXT NOT NULL,
          before_card_count INTEGER NOT NULL,
          after_card_count INTEGER NOT NULL,
          detail_count INTEGER NOT NULL,
          delta INTEGER NOT NULL,
          residual_delta INTEGER NOT NULL DEFAULT 0,
          authoritative_source TEXT NOT NULL,
          authoritative_count INTEGER NOT NULL,
          outcome TEXT NOT NULL,
          expected_version INTEGER,
          actual_version INTEGER,
          note TEXT
        );
        """
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO overage_projection
          (id, overage_count, truth_source, version, manually_edited, created_at, updated_at)
        VALUES (1, 0, 'detail', 1, 0, datetime('now'), datetime('now'))
        """
    )
