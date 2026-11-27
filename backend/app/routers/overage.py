from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.db import db
from app.services import overage as svc

router = APIRouter(tags=["超额投影真源"])


class OccupancyIn(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    owner_name: str | None = None
    name: str | None = None
    占用方: str | None = None
    户主: str | None = None
    pod_id: int | None = None
    舱体_id: int | None = None
    cpu_used: float = 0
    mem_used_mb: int = 0
    cpu_entitlement: float = 0
    mem_entitlement_mb: int = 0
    已用cpu: float | None = None
    已用内存mb: int | None = None
    cpu配额: float | None = None
    内存配额mb: int | None = None
    note: str | None = None
    备注: str | None = None
    truth_source: str | None = None
    真源: str | None = None
    fail_after_write: bool = False


class SupplementIn(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    cpu_delta: float = 0
    mem_delta_mb: int = 0
    cpu_used: float | None = None
    mem_used_mb: int | None = None
    cpu_entitlement: float | None = None
    mem_entitlement_mb: int | None = None
    补cpu: float | None = None
    补内存mb: int | None = None
    truth_source: str | None = None
    真源: str | None = None
    note: str | None = None
    备注: str | None = None
    fail_after_write: bool = False


class ManualCardIn(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    overage_count: int | None = None
    count: int | None = None
    超额家数: int | None = None
    expected_version: int | None = None
    期望版本: int | None = None
    truth_source: str | None = None
    真源: str | None = None
    note: str | None = None
    备注: str | None = None


class ReplayIn(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    truth_source: str | None = None
    真源: str | None = None
    expected_version: int | None = None
    期望版本: int | None = None
    note: str | None = None
    备注: str | None = None


class TruthIn(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    truth_source: str | None = None
    真源: str | None = None


def _arm(*values: str | None) -> str | None:
    for value in values:
        if value is not None and str(value).strip():
            return value
    return None


def _conflict(exc: svc.OverageConflict) -> HTTPException:
    return HTTPException(status_code=409, detail={"错误": str(exc), "当前": exc.current})


@router.get("/占用明细")
@router.get("/配额/占用明细")
@router.get("/配额条/占用明细")
@router.get("/overage/occupancies")
@router.get("/quota/occupancies")
def get_occupancies():
    with db() as conn:
        return {"占用明细": svc.list_occupancies(conn), "items": svc.list_occupancies(conn)}


@router.post("/占用明细")
@router.post("/配额/占用明细")
@router.post("/配额条/占用明细")
@router.post("/overage/occupancies")
@router.post("/quota/occupancies")
def create_occupancy(body: OccupancyIn):
    owner = body.owner_name or body.name or body.占用方 or body.户主
    if not owner:
        raise HTTPException(status_code=422, detail={"错误": "owner_name/占用方 不能为空"})
    cpu_used = body.已用cpu if body.已用cpu is not None else body.cpu_used
    mem_used = body.已用内存mb if body.已用内存mb is not None else body.mem_used_mb
    cpu_ent = body.cpu配额 if body.cpu配额 is not None else body.cpu_entitlement
    mem_ent = body.内存配额mb if body.内存配额mb is not None else body.mem_entitlement_mb
    arm = _arm(body.truth_source, body.真源)
    try:
        with db() as conn:
            state = svc.add_occupancy(
                conn,
                owner_name=owner,
                pod_id=body.pod_id or body.舱体_id,
                cpu_used=cpu_used,
                mem_used_mb=mem_used,
                cpu_entitlement=cpu_ent,
                mem_entitlement_mb=mem_ent,
                note=body.note or body.备注,
                truth_source=arm,
                fail_after_write=body.fail_after_write,
            )
            return {"ok": True, "超额投影": state}
    except svc.OverageConflict as exc:
        raise _conflict(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"错误": str(exc)}) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail={"错误": str(exc)}) from exc


@router.post("/占用明细/{occupancy_id}/补占用")
@router.patch("/占用明细/{occupancy_id}")
@router.post("/overage/occupancies/{occupancy_id}/supplement")
def supplement_occupancy(occupancy_id: int, body: SupplementIn):
    arm = _arm(body.truth_source, body.真源)
    cpu_delta = body.cpu_delta + (body.补cpu or 0)
    mem_delta = body.mem_delta_mb + (body.补内存mb or 0)
    try:
        with db() as conn:
            state = svc.supplement_occupancy(
                conn,
                occupancy_id,
                cpu_delta=cpu_delta,
                mem_delta_mb=mem_delta,
                cpu_used=body.cpu_used,
                mem_used_mb=body.mem_used_mb,
                cpu_entitlement=body.cpu_entitlement,
                mem_entitlement_mb=body.mem_entitlement_mb,
                note=body.note or body.备注,
                truth_source=arm,
                fail_after_write=body.fail_after_write,
            )
            return {"ok": True, "超额投影": state}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail={"错误": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"错误": str(exc)}) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail={"错误": str(exc)}) from exc


@router.post("/占用明细/纠偏")
@router.post("/overage/occupancies/repair-flags")
def repair_occupancy_flags(body: ReplayIn | None = None):
    body = body or ReplayIn()
    arm = _arm(body.truth_source, body.真源)
    with db() as conn:
        repaired = svc.repair_detail_flags(conn)
        state = svc.reconcile(conn, arm, note=body.note or "纠正占用明细标记并重放")
        return {"ok": True, "明细纠偏": repaired, "超额投影": state}


@router.get("/超额投影")
@router.get("/对读/超额投影")
@router.get("/overage/projection")
@router.get("/align/overage")
def get_overage_projection(
    arm: str | None = None,
    source: str | None = None,
    truth_source: str | None = None,
    zhen_source: str | None = Query(default=None, alias="真源"),
    repair: bool = True,
    read_repair: bool | None = Query(default=None, alias="读时纠偏"),
):
    selected = _arm(zhen_source, truth_source, source, arm)
    should_repair = repair if read_repair is None else read_repair
    try:
        with db() as conn:
            return svc.read_state(conn, selected, repair=should_repair)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"错误": str(exc)}) from exc


@router.get("/超额投影/跟卡")
@router.get("/overage/projection/follow-card")
def get_card_arm_projection(repair: bool = False):
    with db() as conn:
        return svc.read_state(conn, svc.TRUTH_CARD, repair=repair)


@router.get("/超额投影/跟明细")
@router.get("/overage/projection/follow-detail")
def get_detail_arm_projection(repair: bool = True):
    with db() as conn:
        return svc.read_state(conn, svc.TRUTH_DETAIL, repair=repair)


@router.post("/超额投影/手改")
@router.post("/对读/超额投影/手改")
@router.patch("/超额投影")
@router.post("/overage/projection/manual")
def manual_edit_projection(body: ManualCardIn):
    count = body.overage_count if body.overage_count is not None else body.count
    count = body.超额家数 if body.超额家数 is not None else count
    if count is None:
        raise HTTPException(status_code=422, detail={"错误": "必须提供 overage_count/超额家数"})
    expected = body.expected_version if body.expected_version is not None else body.期望版本
    arm = _arm(body.truth_source, body.真源)
    try:
        with db() as conn:
            state = svc.manually_set_card(
                conn,
                count,
                expected_version=expected,
                truth_source=arm,
                note=body.note or body.备注,
            )
            return {"ok": True, "超额投影": state}
    except svc.OverageConflict as exc:
        raise _conflict(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"错误": str(exc)}) from exc


@router.post("/超额投影/重放")
@router.post("/超额投影/对账")
@router.post("/对读/超额投影/重放")
@router.post("/overage/projection/replay")
def replay_projection(body: ReplayIn | None = None):
    body = body or ReplayIn()
    arm = _arm(body.truth_source, body.真源)
    expected = body.expected_version if body.expected_version is not None else body.期望版本
    try:
        with db() as conn:
            state = svc.reconcile(
                conn,
                arm,
                note=body.note or body.备注 or "手改投影卡后按占用明细重放",
                expected_version=expected,
            )
            return {"ok": True, "超额投影": state}
    except svc.OverageConflict as exc:
        raise _conflict(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"错误": str(exc)}) from exc


@router.get("/差额碑")
@router.get("/overage/diff-stele")
def get_diff_stele(limit: int = 50):
    with db() as conn:
        return {"差额碑": svc.list_stele(conn, limit=limit), "items": svc.list_stele(conn, limit=limit)}


@router.get("/超额真源")
def get_truth_source():
    with db() as conn:
        arm = svc.resolve_truth_source(None, conn)
        return {"arm": arm, "真源": svc.truth_label(arm)}


@router.post("/超额真源")
def update_truth_source(body: TruthIn):
    arm = _arm(body.truth_source, body.真源)
    if not arm:
        raise HTTPException(status_code=422, detail={"错误": "必须提供 truth_source/真源"})
    try:
        with db() as conn:
            result = svc.set_truth_source(conn, arm)
            return {"ok": True, **result}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"错误": str(exc)}) from exc
