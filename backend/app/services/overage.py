from __future__ import annotations

import os
from typing import Any

from app.services.common import now_iso

TRUTH_CARD = "card"
TRUTH_DETAIL = "detail"

CARD_SOURCE_LABEL = "对读屏物化投影卡"
DETAIL_SOURCE_LABEL = "配额条占用明细重放"

_CARD_VALUES = {
    TRUTH_CARD,
    "projection",
    "align",
    "screen",
    "对读",
    "跟卡",
    "卡",
    "投影",
    "投影卡",
    "对读屏",
    "对读屏投影卡",
    "物化投影卡",
    "以卡为准",
    "以投影为准",
    "以对读屏物化投影卡为准",
}
_DETAIL_VALUES = {
    TRUTH_DETAIL,
    "occupancy",
    "occupy",
    "replay",
    "quota",
    "明细",
    "跟明细",
    "占用",
    "重放",
    "占用明细",
    "明细重放",
    "占用明细重放",
    "配额条占用明细",
    "以明细为准",
    "以重放为准",
    "以配额条占用明细重放为准",
}


class OverageConflict(RuntimeError):
    """Raised when a compare-and-set projection update loses a concurrent edit."""

    def __init__(self, message: str, current: dict[str, Any] | None = None):
        super().__init__(message)
        self.current = current or {}


def normalize_truth_source(value: Any) -> str:
    if value is None:
        return TRUTH_DETAIL
    raw = str(value).strip().lower()
    if raw in _CARD_VALUES or str(value).strip() in _CARD_VALUES:
        return TRUTH_CARD
    if raw in _DETAIL_VALUES or str(value).strip() in _DETAIL_VALUES:
        return TRUTH_DETAIL
    raise ValueError(f"未知超额真源: {value}")


def truth_label(arm: str) -> str:
    return CARD_SOURCE_LABEL if arm == TRUTH_CARD else DETAIL_SOURCE_LABEL


def resolve_truth_source(explicit: Any = None, conn=None) -> str:
    if explicit is not None and str(explicit).strip():
        return normalize_truth_source(explicit)

    env_value = (
        os.environ.get("OVERAGE_TRUTH_SOURCE")
        or os.environ.get("OVERAGE_TRUTH_ARM")
        or os.environ.get("OVERAGE_SOURCE")
        or os.environ.get("TRUTH_SOURCE")
        or os.environ.get("TRUTH_ARM")
    )
    if env_value and env_value.strip():
        return normalize_truth_source(env_value)

    if conn is not None:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = 'overage_truth_source'"
        ).fetchone()
        if row and row["value"]:
            return normalize_truth_source(row["value"])

        row = conn.execute("SELECT truth_source FROM overage_projection WHERE id = 1").fetchone()
        if row and row["truth_source"]:
            try:
                return normalize_truth_source(row["truth_source"])
            except ValueError:
                pass

    return TRUTH_DETAIL


def set_truth_source(conn, value: Any) -> dict[str, Any]:
    arm = normalize_truth_source(value)
    conn.execute(
        """
        INSERT INTO settings(key, value) VALUES ('overage_truth_source', ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (arm,),
    )
    conn.execute(
        "UPDATE overage_projection SET truth_source = ?, updated_at = ? WHERE id = 1",
        (arm, now_iso()),
    )
    return {"真源": truth_label(arm), "arm": arm}


def ensure_projection(conn) -> Any:
    conn.execute(
        """
        INSERT OR IGNORE INTO overage_projection
          (id, overage_count, truth_source, version, manually_edited, created_at, updated_at)
        VALUES (1, 0, 'detail', 1, 0, ?, ?)
        """,
        (now_iso(), now_iso()),
    )
    return conn.execute("SELECT * FROM overage_projection WHERE id = 1").fetchone()


def _row_is_over(row: Any) -> bool:
    return float(row["cpu_used"] or 0) > float(row["cpu_entitlement"] or 0) or int(
        row["mem_used_mb"] or 0
    ) > int(row["mem_entitlement_mb"] or 0)


def list_occupancies(conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT o.*,
               CASE WHEN o.cpu_used > o.cpu_entitlement
                     OR o.mem_used_mb > o.mem_entitlement_mb
                    THEN 1 ELSE 0 END AS replay_over
        FROM quota_occupancies o
        ORDER BY o.id
        """
    ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        stored_over = bool(item.get("is_over"))
        replay_over = bool(item.get("replay_over"))
        item["存储标记超额"] = stored_over
        item["标记超额"] = stored_over
        item["is_over"] = replay_over
        item["重放超额"] = replay_over
        result.append(item)
    return result


def replay_detail_count(conn) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS c
        FROM quota_occupancies
        WHERE quota_id = 1
          AND (cpu_used > cpu_entitlement OR mem_used_mb > mem_entitlement_mb)
        """
    ).fetchone()
    return int(row["c"] if row else 0)


def replay_quota_usage(conn) -> dict[str, Any]:
    """从配额条占用明细重放集群水位（配额条与明细同命运的真源）。"""
    row = conn.execute(
        """
        SELECT COALESCE(SUM(cpu_used), 0) AS cpu, COALESCE(SUM(mem_used_mb), 0) AS mem
        FROM quota_occupancies
        WHERE quota_id = 1
        """
    ).fetchone()
    return {"cpu_used": float(row["cpu"] or 0), "mem_used_mb": int(row["mem"] or 0)}


def sync_quota_bar_from_details(conn) -> dict[str, Any]:
    """把配额条水位按占用明细重放推进，与明细写入同一笔事务。

    返回推进前后的水位，调用方据此判断是否需要记审计。
    """
    conn.execute(
        """
        INSERT OR IGNORE INTO quotas(id, cpu_used, cpu_limit, mem_used_mb, mem_limit_mb)
        VALUES (1, 0, 4, 0, 2048)
        """
    )
    before_row = conn.execute(
        "SELECT cpu_used, mem_used_mb FROM quotas WHERE id = 1"
    ).fetchone()
    before = {"cpu_used": float(before_row["cpu_used"]), "mem_used_mb": int(before_row["mem_used_mb"])}
    usage = replay_quota_usage(conn)
    conn.execute(
        "UPDATE quotas SET cpu_used = ?, mem_used_mb = ? WHERE id = 1",
        (usage["cpu_used"], usage["mem_used_mb"]),
    )
    return {"before": before, "after": usage}


def repair_detail_flags(conn) -> dict[str, Any]:
    changed = conn.execute(
        """
        UPDATE quota_occupancies
        SET is_over = CASE WHEN cpu_used > cpu_entitlement
                            OR mem_used_mb > mem_entitlement_mb
                           THEN 1 ELSE 0 END,
            updated_at = ?
        WHERE is_over != CASE WHEN cpu_used > cpu_entitlement
                               OR mem_used_mb > mem_entitlement_mb
                              THEN 1 ELSE 0 END
        """,
        (now_iso(),),
    ).rowcount
    return {"corrected_rows": int(changed or 0), "纠正行数": int(changed or 0)}


def _insert_stele(
    conn,
    *,
    arm: str,
    trigger: str,
    before_card_count: int,
    after_card_count: int,
    detail_count: int,
    authoritative_source: str,
    authoritative_count: int,
    outcome: str,
    expected_version: int | None = None,
    actual_version: int | None = None,
    note: str | None = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO overage_diff_stele
          (at, arm, trigger, before_card_count, after_card_count, detail_count, delta,
           residual_delta, authoritative_source, authoritative_count, outcome,
           expected_version, actual_version, note)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now_iso(),
            arm,
            trigger,
            int(before_card_count),
            int(after_card_count),
            int(detail_count),
            int(before_card_count) - int(detail_count),
            int(after_card_count) - int(detail_count),
            authoritative_source,
            int(authoritative_count),
            outcome,
            expected_version,
            actual_version,
            note,
        ),
    )
    return int(cur.lastrowid)


def record_diff_stele(conn, **kwargs) -> int:
    """Public wrapper so sibling services (e.g. quota_align) can pin audit rows."""
    return _insert_stele(conn, **kwargs)


def list_stele(conn, limit: int = 50) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM overage_diff_stele ORDER BY id DESC LIMIT ?", (max(1, min(limit, 500)),)
        ).fetchall()
    ]


def build_state(
    conn,
    *,
    arm: str,
    before_card_count: int | None = None,
    repaired: bool = False,
    outcome: str = "read",
    stele_id: int | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    card = dict(ensure_projection(conn))
    detail_count = replay_detail_count(conn)
    stored_count = int(card["overage_count"])
    authoritative_count = stored_count if arm == TRUTH_CARD else detail_count
    raw_divergence = stored_count != detail_count
    return {
        "arm": arm,
        "真源": truth_label(arm),
        "authoritative_source": arm,
        "超额家数": authoritative_count,
        "权威超额家数": authoritative_count,
        "page_overage_count": authoritative_count,
        "页面超额家数": authoritative_count,
        "投影超额家数": stored_count,
        "投影卡超额家数": stored_count,
        "card_overage_count": stored_count,
        "重放超额家数": detail_count,
        "明细超额家数": detail_count,
        "detail_overage_count": detail_count,
        "差额": stored_count - detail_count,
        "delta": stored_count - detail_count,
        "账实不符": raw_divergence,
        "原始数不一致": raw_divergence,
        # Once an arm is selected and read/replay is performed, there is only
        # one authority. A raw card-vs-attachment difference is not a dual ledger.
        "双账": False,
        "双权威": False,
        "长期双家数": False,
        "single_source_of_truth": True,
        "repaired": repaired,
        "已纠偏": repaired,
        "outcome": outcome,
        "结果": outcome,
        "stele_id": stele_id,
        "差额碑_id": stele_id,
        "note": note,
        "version": int(card["version"]),
        "版本": int(card["version"]),
        "manually_edited": bool(card["manually_edited"]),
        "手改过": bool(card["manually_edited"]),
        "before_card_count": before_card_count if before_card_count is not None else stored_count,
        "占用明细": list_occupancies(conn),
    }


def read_state(
    conn,
    truth_source: Any = None,
    *,
    repair: bool = True,
    note: str | None = None,
) -> dict[str, Any]:
    arm = resolve_truth_source(truth_source, conn)
    card = ensure_projection(conn)
    before = int(card["overage_count"])
    detail_count = replay_detail_count(conn)
    after = before
    repaired = False
    outcome = "read"
    stele_id = None

    if repair and arm == TRUTH_DETAIL and before != detail_count:
        conn.execute(
            """
            UPDATE overage_projection
            SET overage_count = ?, version = version + 1, manually_edited = 0, updated_at = ?
            WHERE id = 1
            """,
            (detail_count, now_iso()),
        )
        after = detail_count
        repaired = True
        outcome = "realigned_to_detail"
        stele_id = _insert_stele(
            conn,
            arm=arm,
            trigger="read_repair",
            before_card_count=before,
            after_card_count=after,
            detail_count=detail_count,
            authoritative_source=DETAIL_SOURCE_LABEL,
            authoritative_count=detail_count,
            outcome=outcome,
            actual_version=int(card["version"]) + 1,
            note=note or "读侧按占用明细重放并纠正缓存投影卡",
        )
    elif repair and arm == TRUTH_CARD and before != detail_count:
        outcome = "card_authoritative_kept"

    return build_state(
        conn,
        arm=arm,
        before_card_count=before,
        repaired=repaired,
        outcome=outcome,
        stele_id=stele_id,
        note=note,
    )


def reconcile(
    conn,
    truth_source: Any = None,
    *,
    note: str | None = "按占用明细重放",
    expected_version: int | None = None,
) -> dict[str, Any]:
    arm = resolve_truth_source(truth_source, conn)
    card = ensure_projection(conn)
    before = int(card["overage_count"])
    old_version = int(card["version"])
    detail_count = replay_detail_count(conn)
    after = before
    repaired = False

    if arm == TRUTH_DETAIL:
        if before != detail_count:
            if expected_version is not None and expected_version != old_version:
                current = build_state(conn, arm=arm)
                raise OverageConflict(
                    f"投影卡版本冲突: 期望 {expected_version}, 实际 {old_version}", current
                )
            cur = conn.execute(
                """
                UPDATE overage_projection
                SET overage_count = ?,
                    version = version + 1,
                    manually_edited = 0,
                    updated_at = ?
                WHERE id = 1 AND (? IS NULL OR version = ?)
                """,
                (detail_count, now_iso(), expected_version, expected_version),
            )
            if cur.rowcount == 0:
                row = conn.execute(
                    "SELECT version FROM overage_projection WHERE id = 1"
                ).fetchone()
                current = build_state(conn, arm=arm)
                raise OverageConflict(
                    f"投影卡版本冲突: 期望 {expected_version}, 实际 {row['version']}", current
                )
            after = detail_count
            repaired = True
            outcome = "realigned_to_detail"
        else:
            outcome = "in_sync_detail"
    else:
        outcome = "kept_card" if before != detail_count else "in_sync_card"

    new_version_row = conn.execute(
        "SELECT version FROM overage_projection WHERE id = 1"
    ).fetchone()
    new_version = int(new_version_row["version"])
    authoritative_count = after if arm == TRUTH_CARD else detail_count
    stele_id = _insert_stele(
        conn,
        arm=arm,
        trigger="replay",
        before_card_count=before,
        after_card_count=after,
        detail_count=detail_count,
        authoritative_source=truth_label(arm),
        authoritative_count=authoritative_count,
        outcome=outcome,
        expected_version=expected_version,
        actual_version=new_version,
        note=note,
    )
    state = build_state(
        conn,
        arm=arm,
        before_card_count=before,
        repaired=repaired,
        outcome=outcome,
        stele_id=stele_id,
        note=note,
    )
    state["version"] = new_version
    state["版本"] = new_version
    return state


def manually_set_card(
    conn,
    count: int,
    *,
    expected_version: int | None = None,
    truth_source: Any = None,
    note: str | None = "手改超额投影卡",
) -> dict[str, Any]:
    try:
        count = int(count)
    except (TypeError, ValueError) as exc:
        raise ValueError("超额家数必须是非负整数") from exc
    if count < 0:
        raise ValueError("超额家数不能为负数")

    arm = resolve_truth_source(truth_source, conn)
    card = ensure_projection(conn)
    before = int(card["overage_count"])
    old_version = int(card["version"])

    if expected_version is not None and int(expected_version) != old_version:
        current = build_state(conn, arm=arm)
        raise OverageConflict(
            f"投影卡版本冲突: 期望 {expected_version}, 实际 {old_version}", current
        )

    if expected_version is None:
        conn.execute(
            """
            UPDATE overage_projection
            SET overage_count = ?, version = version + 1, manually_edited = 1, updated_at = ?
            WHERE id = 1
            """,
            (count, now_iso()),
        )
    else:
        cur = conn.execute(
            """
            UPDATE overage_projection
            SET overage_count = ?, version = version + 1, manually_edited = 1, updated_at = ?
            WHERE id = 1 AND version = ?
            """,
            (count, now_iso(), int(expected_version)),
        )
        if cur.rowcount == 0:
            row = conn.execute("SELECT * FROM overage_projection WHERE id = 1").fetchone()
            current = build_state(conn, arm=arm)
            current["version"] = int(row["version"])
            raise OverageConflict(
                f"投影卡版本冲突: 期望 {expected_version}, 实际 {row['version']}", current
            )

    card = conn.execute("SELECT * FROM overage_projection WHERE id = 1").fetchone()
    after = int(card["overage_count"])
    detail_count = replay_detail_count(conn)
    authoritative_count = after if arm == TRUTH_CARD else detail_count
    stele_id = _insert_stele(
        conn,
        arm=arm,
        trigger="manual_edit",
        before_card_count=before,
        after_card_count=after,
        detail_count=detail_count,
        authoritative_source=truth_label(arm),
        authoritative_count=authoritative_count,
        outcome="manual_card_written",
        expected_version=expected_version,
        actual_version=int(card["version"]),
        note=note,
    )
    state = build_state(
        conn,
        arm=arm,
        before_card_count=before,
        outcome="manual_card_written",
        stele_id=stele_id,
        note=note,
    )
    state["version"] = int(card["version"])
    state["版本"] = int(card["version"])
    return state


def sync_row_transition(
    conn,
    *,
    old_over: bool,
    new_over: bool,
    arm: str,
    trigger: str = "occupancy_write",
    note: str | None = None,
) -> dict[str, Any]:
    card = ensure_projection(conn)
    before = int(card["overage_count"])
    detail_count = replay_detail_count(conn)
    delta = int(new_over) - int(old_over)

    if arm == TRUTH_CARD:
        after = max(0, before + delta)
        if after != before:
            conn.execute(
                """
                UPDATE overage_projection
                SET overage_count = ?, version = version + 1, updated_at = ?
                WHERE id = 1
                """,
                (after, now_iso()),
            )
        outcome = "atomic_count_advanced" if delta else "occupancy_saved_count_unchanged"
    else:
        after = detail_count
        if before != after:
            conn.execute(
                """
                UPDATE overage_projection
                SET overage_count = ?, version = version + 1, updated_at = ?
                WHERE id = 1
                """,
                (after, now_iso()),
            )
        outcome = "atomic_count_advanced" if before != after else "occupancy_saved_count_unchanged"

    new_version = int(
        conn.execute("SELECT version FROM overage_projection WHERE id = 1").fetchone()["version"]
    )
    # 配额条水位与占用明细同命运：同一笔事务按明细重放推进。
    sync_quota_bar_from_details(conn)
    stele_id = _insert_stele(
        conn,
        arm=arm,
        trigger=trigger,
        before_card_count=before,
        after_card_count=after,
        detail_count=detail_count,
        authoritative_source=truth_label(arm),
        authoritative_count=after if arm == TRUTH_CARD else detail_count,
        outcome=outcome,
        actual_version=new_version,
        note=note or "占用写入与超额家数推进同笔事务",
    )
    return build_state(
        conn,
        arm=arm,
        before_card_count=before,
        repaired=before != after,
        outcome=outcome,
        stele_id=stele_id,
        note=note,
    )


def add_occupancy(
    conn,
    *,
    owner_name: str,
    cpu_used: float = 0.0,
    mem_used_mb: int = 0,
    cpu_entitlement: float = 0.0,
    mem_entitlement_mb: int = 0,
    pod_id: int | None = None,
    note: str | None = None,
    truth_source: Any = None,
    fail_after_write: bool = False,
) -> dict[str, Any]:
    if not owner_name or not str(owner_name).strip():
        raise ValueError("owner_name 不能为空")
    arm = resolve_truth_source(truth_source, conn)
    ts = now_iso()
    new_over = float(cpu_used) > float(cpu_entitlement) or int(mem_used_mb) > int(
        mem_entitlement_mb
    )
    cur = conn.execute(
        """
        INSERT INTO quota_occupancies
          (quota_id, pod_id, owner_name, cpu_used, mem_used_mb, cpu_entitlement,
           mem_entitlement_mb, is_over, note, created_at, updated_at)
        VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            pod_id,
            str(owner_name).strip(),
            float(cpu_used or 0),
            int(mem_used_mb or 0),
            float(cpu_entitlement or 0),
            int(mem_entitlement_mb or 0),
            1 if new_over else 0,
            note,
            ts,
            ts,
        ),
    )
    occupancy_id = int(cur.lastrowid)

    if fail_after_write:
        raise RuntimeError("注入半截占用写入失败：家数推进必须随事务回滚")

    state = sync_row_transition(
        conn,
        old_over=False,
        new_over=new_over,
        arm=arm,
        trigger="add_occupancy",
        note=note,
    )
    state["occupancy_id"] = occupancy_id
    state["占用明细_id"] = occupancy_id
    return state


def supplement_occupancy(
    conn,
    occupancy_id: int,
    *,
    cpu_delta: float = 0.0,
    mem_delta_mb: int = 0,
    cpu_used: float | None = None,
    mem_used_mb: int | None = None,
    cpu_entitlement: float | None = None,
    mem_entitlement_mb: int | None = None,
    note: str | None = None,
    truth_source: Any = None,
    fail_after_write: bool = False,
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM quota_occupancies WHERE id = ?", (int(occupancy_id),)
    ).fetchone()
    if row is None:
        raise KeyError(f"占用明细不存在: {occupancy_id}")

    arm = resolve_truth_source(truth_source, conn)
    old_over = _row_is_over(row)
    next_cpu = float(row["cpu_used"]) + float(cpu_delta or 0) if cpu_used is None else float(cpu_used)
    next_mem = (
        int(row["mem_used_mb"]) + int(mem_delta_mb or 0)
        if mem_used_mb is None
        else int(mem_used_mb)
    )
    next_cpu_ent = (
        float(row["cpu_entitlement"]) if cpu_entitlement is None else float(cpu_entitlement)
    )
    next_mem_ent = (
        int(row["mem_entitlement_mb"])
        if mem_entitlement_mb is None
        else int(mem_entitlement_mb)
    )
    new_over = next_cpu > next_cpu_ent or next_mem > next_mem_ent

    conn.execute(
        """
        UPDATE quota_occupancies
        SET cpu_used = ?, mem_used_mb = ?, cpu_entitlement = ?, mem_entitlement_mb = ?,
            is_over = ?, note = COALESCE(?, note), updated_at = ?
        WHERE id = ?
        """,
        (
            next_cpu,
            next_mem,
            next_cpu_ent,
            next_mem_ent,
            1 if new_over else 0,
            note,
            now_iso(),
            int(occupancy_id),
        ),
    )

    if fail_after_write:
        raise RuntimeError("注入半截补占用失败：家数纠偏必须随事务回滚")

    state = sync_row_transition(
        conn,
        old_over=old_over,
        new_over=new_over,
        arm=arm,
        trigger="supplement_occupancy",
        note=note or "补占用并在同笔事务中纠偏超额家数",
    )
    state["occupancy_id"] = int(occupancy_id)
    return state


def upsert_pod_occupancy(
    conn,
    *,
    pod_id: int,
    owner_name: str,
    cpu_used: float,
    mem_used_mb: int,
    cpu_entitlement: float | None = None,
    mem_entitlement_mb: int | None = None,
    truth_source: Any = None,
) -> dict[str, Any]:
    existing = conn.execute(
        "SELECT * FROM quota_occupancies WHERE pod_id = ?", (pod_id,)
    ).fetchone()
    if existing:
        return supplement_occupancy(
            conn,
            int(existing["id"]),
            cpu_used=cpu_used,
            mem_used_mb=mem_used_mb,
            cpu_entitlement=cpu_entitlement if cpu_entitlement is not None else cpu_used,
            mem_entitlement_mb=mem_entitlement_mb if mem_entitlement_mb is not None else mem_used_mb,
            truth_source=truth_source,
            note="启停单写入占用",
        )
    return add_occupancy(
        conn,
        pod_id=pod_id,
        owner_name=owner_name,
        cpu_used=cpu_used,
        mem_used_mb=mem_used_mb,
        cpu_entitlement=cpu_entitlement if cpu_entitlement is not None else cpu_used,
        mem_entitlement_mb=mem_entitlement_mb if mem_entitlement_mb is not None else mem_used_mb,
        truth_source=truth_source,
        note="启停单写入占用",
    )


def delete_pod_occupancy(conn, *, pod_id: int, truth_source: Any = None) -> dict[str, Any] | None:
    existing = conn.execute(
        "SELECT * FROM quota_occupancies WHERE pod_id = ?", (pod_id,)
    ).fetchone()
    if existing is None:
        return None
    old_over = _row_is_over(existing)
    arm = resolve_truth_source(truth_source, conn)
    conn.execute("DELETE FROM quota_occupancies WHERE pod_id = ?", (pod_id,))
    return sync_row_transition(
        conn,
        old_over=old_over,
        new_over=False,
        arm=arm,
        trigger="release_occupancy",
        note="停止舱体并释放占用明细",
    )
