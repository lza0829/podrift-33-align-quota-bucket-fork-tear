from __future__ import annotations

from fastapi import APIRouter, Query

from app.db import db
from app.services.common import row_dict
from app.services.overage import list_occupancies, read_state

router = APIRouter(tags=["配额条"])


@router.get("/配额")
def get_quota():
    with db() as conn:
        return row_dict(conn.execute("SELECT * FROM quotas WHERE id=1").fetchone())


@router.get("/配额条")
def get_quota_bar(
    arm: str | None = None,
    source: str | None = None,
    truth_source: str | None = None,
    zhen_source: str | None = Query(default=None, alias="真源"),
    repair: bool = True,
):
    selected_arm = zhen_source or truth_source or source or arm
    with db() as conn:
        quota = row_dict(conn.execute("SELECT * FROM quotas WHERE id=1").fetchone())
        details = list_occupancies(conn)
        overage = read_state(conn, selected_arm, repair=repair)
        return {
            "配额": quota,
            "占用明细": details,
            "items": details,
            "超额投影": overage,
            "超额家数": overage["超额家数"],
            "超额真源": overage["真源"],
        }
