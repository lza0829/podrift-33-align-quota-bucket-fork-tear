#!/usr/bin/env python3
"""Manual acceptance replay for the overage truth-source arms.

Run:
  python3 scripts/verify_overage_truth.py

The script uses an isolated temporary SQLite database, creates the
"projection says 3 / occupancy replay says 2" fixture, replays it under both
truth-source arms, and prints the newest 差额碑 row for comparison.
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

_TMP = tempfile.TemporaryDirectory(prefix="verify-overage-")
os.environ["PODRIFT_DB"] = str(Path(_TMP.name) / "verify.db")

from app.db import db  # noqa: E402
from app.services import overage as svc  # noqa: E402
from tests import fixtures_overage as fixtures  # noqa: E402


def run_arm(arm: str) -> dict:
    fixtures.reset_overage_tables()
    with db() as conn:
        expected = fixtures.projection_three_details_two(conn)

    with db() as conn:
        state = svc.reconcile(conn, arm)

    with db() as conn:
        stele = svc.list_stele(conn, limit=1)[0]
        stored_card = conn.execute(
            "SELECT overage_count FROM overage_projection WHERE id = 1"
        ).fetchone()["overage_count"]

    result = {
        "arm": arm,
        "truth_source": state["真源"],
        "fixture": expected,
        "page_overage_count": state["超额家数"],
        "stored_card_count_after_replay": stored_card,
        "detail_replay_count": state["重放超额家数"],
        "raw_divergence_remains": state["账实不符"],
        "dual_authority": state["双账"],
        "difference_stele": {
            "before_card": stele["before_card_count"],
            "after_card": stele["after_card_count"],
            "detail": stele["detail_count"],
            "delta": stele["delta"],
            "residual_delta": stele["residual_delta"],
            "outcome": stele["outcome"],
        },
    }

    assert result["dual_authority"] is False
    if arm == svc.TRUTH_CARD:
        assert result["page_overage_count"] == 3
        assert result["stored_card_count_after_replay"] == 3
        assert result["raw_divergence_remains"] is True
    else:
        assert result["page_overage_count"] == 2
        assert result["stored_card_count_after_replay"] == 2
        assert result["raw_divergence_remains"] is False
    return result


def main() -> int:
    results = [run_arm(svc.TRUTH_CARD), run_arm(svc.TRUTH_DETAIL)]
    print(json.dumps(results, ensure_ascii=False, indent=2))
    print("\n核验通过：两臂均只有一个权威超额家数；差额碑已记录 3 对 2 的差额去向。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
