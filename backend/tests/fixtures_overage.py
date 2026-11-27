"""Reusable fixtures for overage projection truth-source verification.

Importing this module points PODRIFT_DB at an isolated temporary SQLite file
unless the caller already supplied one. It intentionally imports the service
layer only, so the consistency fixtures can run without FastAPI/HTTP fixtures.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP_DIR = tempfile.TemporaryDirectory(prefix="overage-truth-")
_DEFAULT_DB = Path(_TMP_DIR.name) / "overage_fixtures.db"
os.environ.setdefault("PODRIFT_DB", str(_DEFAULT_DB))

from app.db import db, init_schema  # noqa: E402
from app.services.common import now_iso  # noqa: E402


def reset_overage_tables() -> None:
    """Reset only the tables owned by this feature."""
    with db() as conn:
        init_schema(conn)
        conn.execute(
            """
            INSERT OR IGNORE INTO quotas(id, cpu_used, cpu_limit, mem_used_mb, mem_limit_mb)
            VALUES (1, 0, 4, 0, 2048)
            """
        )
        conn.execute("DELETE FROM quota_occupancies")
        conn.execute("DELETE FROM overage_diff_stele")
        conn.execute("DELETE FROM settings WHERE key = 'overage_truth_source'")
        conn.execute(
            """
            UPDATE overage_projection
            SET overage_count = 0,
                truth_source = 'detail',
                version = 1,
                manually_edited = 0,
                created_at = ?,
                updated_at = ?
            WHERE id = 1
            """,
            (now_iso(), now_iso()),
        )
        conn.execute(
            "INSERT OR IGNORE INTO overage_projection(id, overage_count, truth_source, version, manually_edited, created_at, updated_at) "
            "VALUES (1, 0, 'detail', 1, 0, ?, ?)",
            (now_iso(), now_iso()),
        )


def insert_over_detail(
    conn,
    *,
    owner_name: str,
    cpu_used: float = 2.0,
    cpu_entitlement: float = 1.0,
    mem_used_mb: int = 1024,
    mem_entitlement_mb: int = 512,
) -> int:
    ts = now_iso()
    cur = conn.execute(
        """
        INSERT INTO quota_occupancies
          (quota_id, pod_id, owner_name, cpu_used, mem_used_mb, cpu_entitlement,
           mem_entitlement_mb, is_over, note, created_at, updated_at)
        VALUES (1, NULL, ?, ?, ?, ?, ?, 1, '夹具超额占用', ?, ?)
        """,
        (owner_name, cpu_used, mem_used_mb, cpu_entitlement, mem_entitlement_mb, ts, ts),
    )
    return int(cur.lastrowid)


def projection_three_details_two(conn) -> dict[str, int]:
    """Fixture: manually refreshed card says 3, replay sees only 2 over rows."""
    insert_over_detail(conn, owner_name="超额户甲")
    insert_over_detail(conn, owner_name="超额户乙")
    conn.execute(
        """
        UPDATE overage_projection
        SET overage_count = 3, version = 1, manually_edited = 1, updated_at = ?
        WHERE id = 1
        """,
        (now_iso(),),
    )
    return {"card_count": 3, "detail_count": 2}


def details_ready_card_zero(conn, count: int = 2) -> dict[str, int]:
    """Fixture: overage details are complete while materialized card is zero."""
    for i in range(1, count + 1):
        insert_over_detail(conn, owner_name=f"已齐占用{i}")
    conn.execute(
        """
        UPDATE overage_projection
        SET overage_count = 0, version = 1, manually_edited = 0, updated_at = ?
        WHERE id = 1
        """,
        (now_iso(),),
    )
    return {"card_count": 0, "detail_count": count}
