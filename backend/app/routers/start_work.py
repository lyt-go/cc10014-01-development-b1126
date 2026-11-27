"""开工障碍视图路由：清单、补办派发和排期发布依据复查。

这些路径都是固定前缀 /api/start-work，必须比通用资源路由 /api/{module}/...
先注册，否则会被动态路径抢占。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.schemas import ActionResult, EntryPayload
from app.services import service_for
from app.services.start_work_obstacle import obstacle_service
from app.store import store

router = APIRouter(prefix="/api", tags=["开工障碍"])


@router.get("/start-work/checklist")
def start_work_checklist(
    process: str = Query(alias="工序名称", default=""),
    region: str | None = Query(alias="施工区域", default=None),
) -> dict[str, Any]:
    """选中工序的开工清单：前置工序、签认交底、当班工匠。"""
    process = process.strip()
    if not process:
        raise HTTPException(status_code=422, detail="缺少工序名称")
    return obstacle_service.checklist(process, region)


@router.get("/start-work/checklist/{entry_id}")
def start_work_checklist_by_entry(entry_id: int) -> dict[str, Any]:
    """按工序卡 id 打开开工清单，同名工序按该卡的施工区域定位。"""
    entry = store.find("work_sequence", entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"工序卡 {entry_id} 不存在或已归档")
    return obstacle_service.checklist(entry.get("工序名称", ""), entry.get("施工区域", ""))


@router.post("/start-work/dispatch")
def start_work_dispatch(payload: EntryPayload) -> ActionResult:
    """按缺项派发补交底 / 补到岗事项，结果写入缺项清单并同步排期开工待办。"""
    values = payload.values
    task, message = obstacle_service.dispatch(
        process=str(values.get("工序名称") or ""),
        region=values.get("施工区域"),
        item_type=str(values.get("缺项类型") or ""),
        item_key=str(values.get("缺项标识") or ""),
        assignee=str(values.get("责任人") or ""),
        remark=str(values.get("备注说明") or ""),
    )
    return ActionResult(ok=task is not None, message=message, entry=task)


@router.get("/start-work/release/{schedule_id}")
def start_work_release_review(schedule_id: int) -> dict[str, Any]:
    """排期发布单的核验依据复查：原依据、当前清单与差异。"""
    service = service_for("construction_schedule")
    if service is None:
        raise HTTPException(status_code=404, detail="施工排期模块不可用")
    result = service.review_release(schedule_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"排期 {schedule_id} 尚未发布，没有核验依据")
    return result
