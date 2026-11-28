#!/usr/bin/env python3
"""配额对齐收口核验：齐绿宣称必须能由 占用明细 ∪ 超额投影 ∪ 事件旁读 同命运重放。

Run:
  python3 scripts/verify_quota_align.py

使用独立临时 SQLite 库，复现「水位顶格 + 投影卡被摘」的假绿现场，
验证一次读取同事务退回两侧、旁读事件与差额碑钉住齐绿，
并验证纯旁读（repair=False）只报缺口不写库。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

_TMP = tempfile.TemporaryDirectory(prefix="verify-quota-align-")
os.environ["PODRIFT_DB"] = str(Path(_TMP.name) / "verify.db")

from app.db import db  # noqa: E402
from app.services import overage as svc  # noqa: E402
from app.services import quota_align as qa  # noqa: E402
from tests import fixtures_overage as fixtures  # noqa: E402


def main() -> int:
    fixtures.reset_overage_tables()
    with db() as conn:
        conn.execute("UPDATE quotas SET cpu_used = 0, mem_used_mb = 0 WHERE id = 1")
        conn.execute("DELETE FROM events")
        conn.execute("DELETE FROM settings WHERE key = ?", (qa.LAST_VERDICT_KEY,))
        fixtures.insert_over_detail(conn, owner_name="核验户甲", cpu_used=1.0, cpu_entitlement=0.5)
        fixtures.insert_over_detail(conn, owner_name="核验户乙", cpu_used=1.0, cpu_entitlement=0.5)
        conn.execute("UPDATE quotas SET cpu_used = 2.0, mem_used_mb = 2048 WHERE id = 1")
        # 假绿现场：水位被偷刷顶格、投影卡被摘。
        conn.execute(
            "UPDATE quotas SET cpu_used = cpu_limit, mem_used_mb = mem_limit_mb WHERE id = 1"
        )
        conn.execute("DELETE FROM overage_projection")

    with db() as conn:
        side_read = qa.evaluate_quota_alignment(conn, svc.TRUTH_DETAIL, repair=False, record=False)

    with db() as conn:
        verdict = qa.evaluate_quota_alignment(conn, svc.TRUTH_DETAIL, trigger="核验脚本")
        again = qa.evaluate_quota_alignment(conn, svc.TRUTH_DETAIL)
        events = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM events WHERE kind = ? ORDER BY id", (qa.ALIGN_EVENT_KIND,)
            ).fetchall()
        ]
        stele = svc.list_stele(conn, limit=5)

    report = {
        "纯旁读_不写库": {
            "配额齐": side_read["配额齐"],
            "缺口": side_read["缺口"],
        },
        "同命运重放": {
            "配额齐": verdict["配额齐"],
            "已退回": verdict["已退回"],
            "证据": verdict["证据"],
        },
        "复读": {"配额齐": again["配额齐"], "已退回": again["已退回"], "outcome": again["outcome"]},
        "旁读事件": [e["detail"] for e in events],
        "差额碑": [
            {"trigger": s["trigger"], "outcome": s["outcome"], "residual_delta": s["residual_delta"]}
            for s in stele
        ],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))

    assert side_read["配额齐"] is False and len(side_read["缺口"]) == 2
    assert verdict["配额齐"] is True
    assert sorted(verdict["已退回"]) == ["投影卡", "配额水位"]
    assert verdict["证据"]["投影家数"] == verdict["证据"]["重放家数"] == 2
    assert verdict["证据"]["配额水位"]["cpu_used"] == verdict["证据"]["明细汇总"]["cpu_used"]
    assert again["outcome"] == "aligned" and again["已退回"] == []
    assert events and "配额齐=绿" in events[-1]["detail"]
    assert {s["trigger"] for s in stele} >= {"read_repair", "quota_align_replay"}
    print("\n核验通过：齐绿由占用明细 ∪ 超额投影 ∪ 事件旁读同命运重放得出，缺口与退回均已落审计。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
