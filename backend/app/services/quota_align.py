"""配额对齐收口：以占用明细 ∪ 超额投影 ∪ 事件旁读同命运重放为准。

选定臂（全仓唯一口径，不再并存互斥第二套）：

- 「配额齐」齐绿宣称必须能由 配额条占用明细 ∪ 超额投影卡 ∪ 事件旁读
  在同一笔读取事务里重放出来：投影卡家数 == 占用明细重放家数，
  且配额条水位 == 占用明细汇总水位。
- 缺一侧（投影卡被摘、水位被偷刷、明细被改）就在同事务内把刷投影/
  刷水位退回：投影卡与配额条都按占用明细重放纠偏，退回写入差额碑审计。
- 任何纠偏与灯态翻转都写入事件旁读（events，kind=配额对齐），
  齐绿宣称因此可由旁读与审计重放，不得只改投影色块。
- 跟卡臂仍保留手改卡权威，但只要卡与明细重放存在残余差额，
  配额齐就不得亮绿；缺口随证据一起返回，直到重放收束。
"""
from __future__ import annotations

from typing import Any

from app.services import overage as svc
from app.services.common import now_iso

LAST_VERDICT_KEY = "quota_align_last_verdict"
ALIGN_EVENT_KIND = "配额对齐"

_CPU_EPS = 1e-6


def _record_event(conn, *, ref: str, detail: str) -> int:
    cur = conn.execute(
        "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
        (ALIGN_EVENT_KIND, ref, detail, now_iso()),
    )
    return int(cur.lastrowid)


def _last_verdict(conn) -> str | None:
    row = conn.execute(
        "SELECT value FROM settings WHERE key = ?", (LAST_VERDICT_KEY,)
    ).fetchone()
    return row["value"] if row else None


def _store_verdict(conn, verdict: str) -> None:
    conn.execute(
        """
        INSERT INTO settings(key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (LAST_VERDICT_KEY, verdict),
    )


def evaluate_quota_alignment(
    conn,
    truth_source: Any = None,
    *,
    repair: bool = True,
    record: bool = True,
    trigger: str = "read",
    note: str | None = None,
) -> dict[str, Any]:
    """同命运重放配额对齐，返回「配额齐」判定与全部证据。

    repair=True 时投影卡与配额条水位在同一事务内按占用明细重放退回；
    纠偏与灯态翻转写入事件旁读与差额碑审计。repair=False 为纯旁读：
    不写库，只返回缺口。record=False 只跳过旁读/审计落笔。
    """
    record = record and repair
    arm = svc.resolve_truth_source(truth_source, conn)

    # 投影卡与占用明细同命运：跟明细臂缺一侧即在同事务把刷投影退回。
    state = svc.read_state(conn, arm, repair=repair)
    card_count = int(state["投影超额家数"])
    detail_count = int(state["重放超额家数"])
    before_card = int(state["before_card_count"])

    # 配额条水位与占用明细同命运：水位被偷刷即在同事务退回。
    usage = svc.replay_quota_usage(conn)
    quota_row = conn.execute("SELECT * FROM quotas WHERE id = 1").fetchone()
    quota_before = dict(quota_row) if quota_row is not None else {
        "cpu_used": 0.0,
        "mem_used_mb": 0,
        "cpu_limit": 0.0,
        "mem_limit_mb": 0,
    }
    water_diverged = (
        abs(float(quota_before.get("cpu_used") or 0) - usage["cpu_used"]) > _CPU_EPS
        or int(quota_before.get("mem_used_mb") or 0) != usage["mem_used_mb"]
    )

    rolled_back: list[str] = []
    if state.get("已纠偏"):
        rolled_back.append("投影卡")

    gaps: list[str] = []
    stele_ids: list[int] = []
    if state.get("stele_id"):
        stele_ids.append(int(state["stele_id"]))

    water_after = usage
    if water_diverged:
        if repair:
            sync = svc.sync_quota_bar_from_details(conn)
            water_after = sync["after"]
            rolled_back.append("配额水位")
            stele_ids.append(
                svc.record_diff_stele(
                    conn,
                    arm=arm,
                    trigger="quota_align_replay",
                    before_card_count=before_card,
                    after_card_count=card_count,
                    detail_count=detail_count,
                    authoritative_source=svc.truth_label(arm),
                    authoritative_count=int(state["权威超额家数"]),
                    outcome="quota_bar_realigned_to_detail",
                    note=(
                        "配额条水位按占用明细重放退回："
                        f"cpu {quota_before.get('cpu_used')}→{usage['cpu_used']}，"
                        f"mem {quota_before.get('mem_used_mb')}→{usage['mem_used_mb']}"
                    ),
                )
            )
        else:
            gaps.append("配额条水位与占用明细汇总分叉")

    if card_count != detail_count:
        # 跟卡臂保留手改卡、或纯旁读看到的未收束残余差额。
        gaps.append("超额投影卡与占用明细重放差额未收束")

    aligned = not gaps
    verdict = "绿" if aligned else "红"

    event_id: int | None = None
    if record:
        last = _last_verdict(conn)
        flipped = last is not None and last != verdict
        _store_verdict(conn, verdict)
        if last is None or flipped or rolled_back:
            event_id = _record_event(
                conn,
                ref="1",
                detail=(
                    f"配额对齐同命运重放[{trigger}]：投影卡 {before_card}→{card_count} 家，"
                    f"占用明细重放 {detail_count} 家，"
                    f"配额水位 {quota_before.get('cpu_used')}c/{quota_before.get('mem_used_mb')}MB"
                    f"→{water_after['cpu_used']}c/{water_after['mem_used_mb']}MB，"
                    f"配额齐={verdict}"
                    + (f"；缺口：{'、'.join(gaps)}" if gaps else "")
                    + (f"；备注：{note}" if note else "")
                ),
            )
        if not aligned and (flipped or last is None):
            # 审计：缺口打开时钉一行差额碑，差额未收束前齐绿不得宣称。
            stele_ids.append(
                svc.record_diff_stele(
                    conn,
                    arm=arm,
                    trigger="quota_align_gap",
                    before_card_count=before_card,
                    after_card_count=card_count,
                    detail_count=detail_count,
                    authoritative_source=svc.truth_label(arm),
                    authoritative_count=int(state["权威超额家数"]),
                    outcome="gap_open",
                    note=note or "配额对齐缺口打开：齐绿宣称冻结，待重放收束",
                )
            )

    outcome = "aligned" if aligned and not rolled_back else ("realigned" if aligned else "gap_open")
    return {
        "arm": arm,
        "真源": svc.truth_label(arm),
        "配额齐": aligned,
        "aligned": aligned,
        "灯": verdict,
        "缺口": list(gaps),
        "gaps": list(gaps),
        "已退回": list(rolled_back),
        "rolled_back": list(rolled_back),
        "证据": {
            "投影家数": card_count,
            "重放家数": detail_count,
            "配额水位": {
                "cpu_used": float(water_after["cpu_used"]),
                "mem_used_mb": int(water_after["mem_used_mb"]),
                "cpu_limit": float(quota_before.get("cpu_limit") or 0),
                "mem_limit_mb": int(quota_before.get("mem_limit_mb") or 0),
            },
            "明细汇总": {
                "cpu_used": usage["cpu_used"],
                "mem_used_mb": usage["mem_used_mb"],
                "超额家数": detail_count,
            },
            "旁读事件_id": event_id,
            "差额碑_ids": stele_ids,
        },
        "outcome": outcome,
        "结果": outcome,
        "at": now_iso(),
        "note": note,
        "超额投影": state,
    }
