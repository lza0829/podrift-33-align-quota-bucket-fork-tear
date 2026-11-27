from __future__ import annotations
from fastapi import APIRouter, HTTPException, Query
from app.services import quota_bucket_veil
from app.services import quota_bucket_veil_panel
from app.services import quota_bucket_veil_ledger

from app.db import db
from app.services.common import rows
from app.services.overage import read_state

router = APIRouter(tags=["对读屏"])


def _surface_align_impl(
    arm: str | None = None,
    source: str | None = None,
    truth_source: str | None = None,
    zhen_source: str | None = Query(default=None, alias="真源"),
    repair: bool = True,
):
    selected_arm = zhen_source or truth_source or source or arm
    with db() as conn:
        pods = rows(
            conn.execute(
                """
                SELECT p.id, p.name, p.run_state, pr.color AS probe_color, pr.fail_streak,
                       i.pull_state, o.status AS last_order_status, o.note AS last_order_note
                FROM pods p
                LEFT JOIN probes pr ON pr.pod_id = p.id
                LEFT JOIN images i ON i.id = p.image_id
                LEFT JOIN start_orders o ON o.id = (
                  SELECT MAX(id) FROM start_orders WHERE pod_id = p.id
                )
                ORDER BY p.id
                """
            )
        )
        quota = dict(conn.execute("SELECT * FROM quotas WHERE id=1").fetchone())
        policy = dict(conn.execute("SELECT * FROM restart_policy WHERE id=1").fetchone())
        try:
            overage = read_state(conn, selected_arm, repair=repair)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"错误": str(exc)}) from exc
        return {
            "舱体投影": pods,
            "配额": quota,
            "重启策": policy,
            "超额投影卡": overage,
            "超额家数": overage["超额家数"],
            "超额真源": overage["真源"],
        }

@router.get("/对读")
def align_view(
    arm: str | None = None,
    source: str | None = None,
    truth_source: str | None = None,
    zhen_source: str | None = Query(default=None, alias="真源"),
    repair: bool = True,
):
    out = _surface_align_impl(arm, source, truth_source, zhen_source, alias, repair)
    with db() as _sc:
        return quota_bucket_veil_panel.panel_align_overlay(quota_bucket_veil.overlay_overview(out, _sc), _sc)

