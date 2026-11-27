"""开工障碍领域服务：把选中工序的前置工序、签认交底、当班工匠汇成开工清单。

业务约束
--------
1. 清单按「工序名称 + 施工区域」定位，同名工序分布在北廊、南廊时互不放行。
2. 签认交底只有「已签认」才能抵扣缺项；正在补办（待交底/已交底）只代表
   补办进度，不能和已签认交底重复抵扣同一个缺项。
3. 主管可以按缺项派发「补交底」「补到岗」事项，办结结果同步到关联排期的
   「开工待办」；已经办结的到岗事项不得重复派发。
4. 排期发布时固化一份不可变的核验依据；发布时仍在途的迟到补签记录为
   「未采纳」，现场可照原依据复查。
"""
from __future__ import annotations

import time
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

TYPE_PREREQ = "前置工序"
TYPE_BRIEFING = "签认交底"
TYPE_CRAFTSMAN = "当班工匠"

BRIEFING_KEY = "交底:签认"
CRAFTSMAN_UNASSIGNED_KEY = "到岗:未分配"
PREREQ_NONE_KEY = "前置:无"

STATUS_PENDING = "待补办"
STATUS_DOING = "补办中"
STATUS_DONE = "已办结"
STATUS_CANCELLED = "已取消"
ACTIVE_TASK_STATUSES = (STATUS_PENDING, STATUS_DOING)

STATE_OK = "已满足"
STATE_MISSING = "缺项"
STATE_NA = "无需"

TASK_TABLE = "start_work_obstacle"


def now_text() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _norm(value: Any) -> str:
    return str(value if value is not None else "").strip()


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def region_matches(record_region: Any, target_region: Any) -> bool:
    """未填写区域的历史记录视为通用记录，其它情况必须同区域。"""
    record = _norm(record_region)
    target = _norm(target_region)
    if not record:
        return True
    return record == target


def process_work_rows(process: str, region: str) -> list[dict[str, Any]]:
    """取同区域工序；区域为空时退回未填区域的工序，绝不跨区域匹配。"""
    rows = [r for r in store.rows("work_sequence") if _norm(r.get("工序名称")) == process]
    exact = [r for r in rows if _norm(r.get("施工区域")) == _norm(region)]
    if exact:
        return exact
    if not _norm(region):
        return [r for r in rows if not _norm(r.get("施工区域"))]
    return []


def resolve_region(process: str, region: Any = None) -> tuple[str, list[str]]:
    """返回 (目标区域, 该工序出现过的全部区域)。"""
    target = _norm(region)
    rows = [r for r in store.rows("work_sequence") if _norm(r.get("工序名称")) == process]
    regions = sorted({_norm(r.get("施工区域")) for r in rows})
    if target:
        return target, regions
    if len(regions) == 1:
        return regions[0], regions
    return target, regions


def _work_row(process: str, region: str) -> dict[str, Any] | None:
    rows = process_work_rows(process, region)
    return rows[0] if rows else None


def _latest_task(process: str, region: str, item_type: str, item_key: str) -> dict[str, Any] | None:
    matched = [
        row for row in store.rows(TASK_TABLE)
        if _norm(row.get("工序名称")) == process
        and _norm(row.get("施工区域")) == _norm(region)
        and _norm(row.get("缺项类型")) == item_type
        and _norm(row.get("缺项标识")) == item_key
    ]
    if not matched:
        return None
    matched.sort(key=lambda r: (_int(r.get("id")), _norm(r.get("创建时间"))))
    return matched[-1]


def _tasks_for(process: str, region: str) -> list[dict[str, Any]]:
    return [
        row for row in store.rows(TASK_TABLE)
        if _norm(row.get("工序名称")) == process
        and _norm(row.get("施工区域")) == _norm(region)
    ]


def _briefings(process: str, region: str) -> list[dict[str, Any]]:
    return [
        row for row in store.rows("safety_briefing")
        if _norm(row.get("交底工序")) == process
        and region_matches(row.get("施工区域"), region)
    ]


def _craftsmen(process: str, region: str) -> list[dict[str, Any]]:
    return [
        row for row in store.rows("craftsman_assign")
        if _norm(row.get("分配工序")) == process
        and region_matches(row.get("施工区域"), region)
    ]


def _task_view(task: dict[str, Any] | None) -> dict[str, Any] | None:
    if task is None:
        return None
    return {
        "id": task.get("id"),
        "状态": task.get("status"),
        "责任人": task.get("责任人", ""),
        "关联交底id": task.get("关联交底id"),
        "关联工匠id": task.get("关联工匠id"),
        "创建时间": task.get("创建时间", ""),
        "办结时间": task.get("办结时间", ""),
        "结果说明": task.get("结果说明", ""),
    }


def _item(
    item_type: str,
    item_key: str,
    label: str,
    state: str,
    detail: str,
    *,
    task: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "类型": item_type,
        "标识": item_key,
        "名称": label,
        "状态": state,
        "说明": detail,
        "补办事项": _task_view(task),
    }
    if extra:
        payload.update(extra)
    return payload


def build_checklist(process: str, region: Any = None) -> dict[str, Any]:
    """按工序名称和施工区域生成开工障碍清单（纯读取，不改变业务状态）。"""
    target_region, known_regions = resolve_region(process, region)
    work_row = _work_row(process, target_region)

    # ── 前置工序 ──
    prereq_items: list[dict[str, Any]] = []
    prereq = _norm(work_row.get("前置工序")) if work_row else ""
    if not prereq or prereq == "无":
        prereq_items.append(_item(
            TYPE_PREREQ, PREREQ_NONE_KEY, "前置工序", STATE_NA, "无前置工序"))
    else:
        key = f"前置:{prereq}"
        candidates = [
            r for r in store.rows("work_sequence")
            if _norm(r.get("工序名称")) == prereq
            and (not work_row or _int(r.get("id")) != _int(work_row.get("id")))
        ]
        same_region = [r for r in candidates if _norm(r.get("施工区域")) == target_region]
        chosen = same_region or candidates
        task = _latest_task(process, target_region, TYPE_PREREQ, key)
        if not chosen:
            state, detail = STATE_MISSING, f"前置工序「{prereq}」在系统中不存在"
        elif any(_norm(r.get("status")) == "已完成" for r in chosen):
            state, detail = STATE_OK, f"前置工序「{prereq}」已完成"
        else:
            statuses = "、".join(sorted({_norm(r.get("status")) for r in chosen}))
            state, detail = STATE_MISSING, f"前置工序「{prereq}」当前状态「{statuses}」"
        prereq_items.append(_item(TYPE_PREREQ, key, prereq, state, detail, task=task))

    # ── 签认交底 ──
    briefings = _briefings(process, target_region)
    signed = [r for r in briefings if _norm(r.get("status")) == "已签认"]
    in_progress = [r for r in briefings if _norm(r.get("status")) != "已签认"]
    briefing_task = _latest_task(process, target_region, TYPE_BRIEFING, BRIEFING_KEY)
    if signed:
        briefing_state = STATE_OK
        signed_ids = "、".join(f"交底#{r.get('id')}" for r in signed)
        briefing_detail = f"{signed_ids} 已签认"
    else:
        briefing_state = STATE_MISSING
        if in_progress:
            labels = "、".join(
                f"交底#{r.get('id')}（{_norm(r.get('status')) or '未知状态'}）" for r in in_progress)
            briefing_detail = f"{labels} 尚未签认，补办中的交底不能抵扣该缺项"
        else:
            briefing_detail = "尚无签认交底记录"
    briefing_item = _item(
        TYPE_BRIEFING, BRIEFING_KEY, "签认交底", briefing_state, briefing_detail,
        task=briefing_task)
    briefing_items = [briefing_item]
    for row in in_progress:
        briefing_items.append(_item(
            TYPE_BRIEFING, f"交底:{row.get('id')}", f"交底#{row.get('id')}", "补办中",
            f"{_norm(row.get('status')) or '待交底'}，尚未签认",
            extra={"交底id": row.get("id")}))

    # ── 当班工匠 ──
    craftsman_items: list[dict[str, Any]] = []
    craftsmen = _craftsmen(process, target_region)
    if craftsmen:
        for row in craftsmen:
            key = f"到岗:{row.get('id')}"
            task = _latest_task(process, target_region, TYPE_CRAFTSMAN, key)
            status = _norm(row.get("status"))
            if status == "已到岗":
                state, detail = STATE_OK, "当前状态「已到岗」"
            else:
                state, detail = STATE_MISSING, f"当前状态「{status or '未知'}」，尚未到岗"
            craftsman_items.append(_item(
                TYPE_CRAFTSMAN, key, _norm(row.get("工匠姓名")) or f"工匠#{row.get('id')}",
                state, detail, task=task,
                extra={"工匠id": row.get("id"), "班组编号": row.get("班组编号", "")}))
    else:
        task = _latest_task(process, target_region, TYPE_CRAFTSMAN, CRAFTSMAN_UNASSIGNED_KEY)
        craftsman_items.append(_item(
            TYPE_CRAFTSMAN, CRAFTSMAN_UNASSIGNED_KEY, "当班工匠", STATE_NA,
            "尚未登记当班工匠分配", task=task))

    items = [*prereq_items, *briefing_items, *craftsman_items]
    missing = [item for item in items if item["状态"] == STATE_MISSING]
    pending_tasks = [
        t for t in _tasks_for(process, target_region) if _norm(t.get("status")) in ACTIVE_TASK_STATUSES
    ]

    return {
        "工序id": work_row.get("id") if work_row else None,
        "工序名称": process,
        "施工区域": target_region,
        "工序状态": work_row.get("status") if work_row else "",
        "已知施工区域": known_regions,
        "前置工序": prereq_items,
        "签认交底": {
            "已签认": [dict(r) for r in signed],
            "补办中": [dict(r) for r in in_progress],
            "是否需要": True,
            "状态": briefing_state,
            "说明": briefing_detail,
            "补办事项": _task_view(briefing_task),
        },
        "当班工匠": craftsman_items,
        "清单": items,
        "缺项": missing,
        "缺项数量": len(missing),
        "在途补办事项": [_task_view(t) for t in pending_tasks],
        "可开工": not missing,
        "结论": "可开工" if not missing else "存在开工障碍",
    }


def missing_message(checklist: dict[str, Any]) -> str:
    """把缺项整理成主管能直接看懂的一句话，交底缺项始终排在最前。"""
    parts: list[str] = []
    for item in checklist.get("缺项", []):
        if item["类型"] == TYPE_BRIEFING:
            parts.append(f"缺签认交底（{item['说明']}）")
    for item in checklist.get("缺项", []):
        if item["类型"] == TYPE_PREREQ:
            parts.append(f"前置工序未完成（{item['名称']}：{item['说明']}）")
    for item in checklist.get("缺项", []):
        if item["类型"] == TYPE_CRAFTSMAN:
            parts.append(f"当班工匠未到岗（{item['名称']}：{item['说明']}）")
    process = checklist.get("工序名称", "")
    region = checklist.get("施工区域", "")
    where = f"{process}/{region}" if region else process
    return f"开工清单未通过：{where} {'；'.join(parts)}"


def _sync_schedules(process: str, region: str) -> list[dict[str, Any]]:
    """把清单结果同步到编制中排期的「开工待办」。"""
    effects: list[dict[str, Any]] = []
    for schedule in store.rows("construction_schedule"):
        if _norm(schedule.get("计划工序")) != process:
            continue
        schedule_region = _norm(schedule.get("施工区域"))
        if schedule_region and region and schedule_region != region:
            continue
        if not schedule_region and region:
            # 未指定区域的排期只在工序仅有一个区域时同步
            _, regions = resolve_region(process)
            if len(regions) > 1:
                continue
        if _norm(schedule.get("status")) != "编制中":
            continue
        checklist = build_checklist(process, schedule_region or region)
        schedule["开工待办"] = [item["说明"] for item in checklist["缺项"]]
        schedule["开工受阻"] = not checklist["可开工"]
        schedule["开工资格"] = "可发布" if checklist["可开工"] else "缺项待补"
        effects.append(dict(schedule))
    return effects


class StartWorkObstacleService(BaseModuleService):
    MODULE = TASK_TABLE
    ENTITY = "开工待办"
    OPERATION_TERM = "开始补办"
    LIST_FIELDS = [
        "工序名称", "施工区域", "缺项类型", "缺项标识", "责任人", "关联交底id",
        "关联工匠id", "创建时间", "办结时间", "结果说明", "备注说明",
    ]
    REQUIRED_FIELDS = ["工序名称", "施工区域", "缺项类型"]
    STATUS_ORDER = [STATUS_PENDING, STATUS_DOING, STATUS_DONE, STATUS_CANCELLED]
    ACTION_RULES = {"开始补办": STATUS_DOING, "办结补办": STATUS_DONE, "取消补办": STATUS_CANCELLED}
    NEGATIVE_ACTIONS = ["取消补办"]
    EXTRA_FIELDS = ["工序id"]

    # ── 清单与派发（供路由和其它服务调用） ──
    def checklist(self, process: str, region: Any = None) -> dict[str, Any]:
        return build_checklist(process, region)

    def checklist_for_schedule(self, schedule: dict[str, Any]) -> dict[str, Any]:
        process = _norm(schedule.get("计划工序"))
        region = _norm(schedule.get("施工区域"))
        target_region, regions = resolve_region(process, region)
        if not region and len(regions) > 1:
            raise ValueError(
                f"工序「{process}」存在多个施工区域（{'、'.join(regions)}），"
                "排期需指定施工区域后才能核验开工资格")
        return build_checklist(process, target_region)

    def dispatch(
        self,
        *,
        process: str,
        region: Any = None,
        item_type: str = "",
        item_key: str = "",
        assignee: str = "",
        remark: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        process = _norm(process)
        if not process:
            return None, "缺少工序名称"
        target_region, known_regions = resolve_region(process, region)
        if not _norm(region) and len([r for r in known_regions if r]) > 1:
            return None, (
                f"工序「{process}」存在多个施工区域（{'、'.join(known_regions)}），"
                "派发前需指定施工区域")
        if not known_regions:
            return None, f"工序「{process}」在工序编排中不存在，无法派发开工缺项"
        # 同一开工流程的派发串行，避免并发请求重复建单
        lock_key = f"开工流程:{process}"
        if not store.acquire_resource(lock_key):
            return None, "该工序的开工补办正在被其他操作处理，请稍后重试"
        try:
            checklist = build_checklist(process, target_region)
            items = checklist["清单"]
            item = None
            if item_key:
                item = next((i for i in items if i["标识"] == item_key), None)
            if item is None and item_type:
                item = next((i for i in items if i["类型"] == item_type), None)
            if item is None:
                return None, "未找到对应的开工缺项"

            item_type = item["类型"]
            item_key = item["标识"]
            existing = _latest_task(process, target_region, item_type, item_key)
            if existing and _norm(existing.get("status")) in ACTIVE_TASK_STATUSES:
                return existing, (
                    f"该缺项已有在途补办事项#{existing.get('id')}（{existing.get('status')}），"
                    "未重复派发")
            if existing and _norm(existing.get("status")) == STATUS_DONE:
                if item_type == TYPE_CRAFTSMAN:
                    return None, f"该到岗事项#{existing.get('id')}已办结，不得重复派发"
                if item["状态"] != STATE_MISSING:
                    return None, f"该缺项补办事项#{existing.get('id')}已办结，当前无需再派"
                # 补交底办结后交底又失效（如过期/重新交底），允许重新派发
            if item["状态"] == STATE_OK:
                return None, f"{item_type}「{item['名称']}」已满足，无需派发补办"
            if item["状态"] == STATE_NA and item_type != TYPE_CRAFTSMAN:
                return None, f"{item_type}「{item['名称']}」无需补办"

            task = self._create_task(process, target_region, item_type, item_key, assignee, remark)
            _sync_schedules(process, target_region)
            return task, f"已派发{item_type}补办事项#{task['id']}"
        finally:
            store.release_resource(lock_key)

    def _create_task(
        self, process: str, region: str, item_type: str, item_key: str,
        assignee: str, remark: str,
    ) -> dict[str, Any]:
        rows = store.rows(TASK_TABLE)
        task: dict[str, Any] = {
            "id": max((_int(r.get("id")) for r in rows), default=0) + 1,
            "status": STATUS_PENDING,
            "pending": True,
            "abnormal": False,
            "工序名称": process,
            "施工区域": region,
            "缺项类型": item_type,
            "缺项标识": item_key,
            "责任人": _norm(assignee),
            "创建时间": now_text(),
            "办结时间": "",
            "结果说明": "",
            "备注说明": _norm(remark),
        }
        work_row = _work_row(process, region)
        if work_row:
            task["工序id"] = work_row.get("id")

        if item_type == TYPE_BRIEFING:
            briefing = next(
                (r for r in _briefings(process, region)
                 if _norm(r.get("status")) != "已签认"
                 and region_matches(r.get("施工区域"), region)),
                None,
            )
            if briefing is None:
                brief_rows = store.rows("safety_briefing")
                briefing = {
                    "id": max((_int(r.get("id")) for r in brief_rows), default=0) + 1,
                    "status": "待交底",
                    "pending": True,
                    "abnormal": False,
                    "交底工序": process,
                    "施工区域": region,
                    "危险源": "待补录",
                    "防护措施": "待补录",
                    "应急方案": "待补录",
                    "交底人": "",
                    "接受人": "",
                    "交底日期": "",
                    "备注说明": f"由开工障碍补办事项#{task['id']}生成",
                }
                brief_rows.append(briefing)
            task["关联交底id"] = briefing.get("id")
        elif item_type == TYPE_CRAFTSMAN:
            craftsman = None
            if ":" in item_key:
                craftsman_id = _int(item_key.split(":", 1)[1])
                craftsman = store.find("craftsman_assign", craftsman_id)
            if craftsman is None:
                craft_rows = store.rows("craftsman_assign")
                craftsman = {
                    "id": max((_int(r.get("id")) for r in craft_rows), default=0) + 1,
                    "status": "待分配",
                    "pending": True,
                    "abnormal": False,
                    "工匠姓名": "待定",
                    "技艺类别": _norm(work_row.get("所需工匠")) if work_row else "",
                    "资质等级": "待核",
                    "分配工序": process,
                    "施工区域": region,
                    "到岗日期": "",
                    "分配人": "",
                    "班组编号": "",
                    "备注说明": f"由开工障碍补办事项#{task['id']}生成",
                }
                craft_rows.append(craftsman)
            if _norm(craftsman.get("status")) == "待分配":
                craftsman["status"] = "已分配"
            task["关联工匠id"] = craftsman.get("id")
            # 未分配槽位派发后会落到具体工匠，标识同步更新，便于清单回挂补办事项
            if item_key == CRAFTSMAN_UNASSIGNED_KEY:
                task["缺项标识"] = f"到岗:{craftsman.get('id')}"
        rows.append(task)
        return task

    # ── 跨模块联动：交底签认、工匠到岗、前置工序完成 ──
    def on_briefing_signed(self, briefing: dict[str, Any]) -> list[dict[str, Any]]:
        process = _norm(briefing.get("交底工序"))
        region = _norm(briefing.get("施工区域"))
        return self._complete_tasks(
            process, region, TYPE_BRIEFING, "关联交底id", briefing.get("id"),
            f"交底#{briefing.get('id')}已签认")

    def on_craftsman_onboarded(self, craftsman: dict[str, Any]) -> list[dict[str, Any]]:
        process = _norm(craftsman.get("分配工序"))
        region = _norm(craftsman.get("施工区域"))
        return self._complete_tasks(
            process, region, TYPE_CRAFTSMAN, "关联工匠id", craftsman.get("id"),
            f"工匠「{_norm(craftsman.get('工匠姓名'))}」已到岗")

    def on_work_completed(self, work_row: dict[str, Any]) -> list[dict[str, Any]]:
        """前置工序完成后，办结等待该前置工序的补办事项。"""
        name = _norm(work_row.get("工序名称"))
        region = _norm(work_row.get("施工区域"))
        if not name:
            return []
        effects: list[dict[str, Any]] = []
        for task in store.rows(TASK_TABLE):
            if _norm(task.get("缺项类型")) != TYPE_PREREQ:
                continue
            if _norm(task.get("缺项标识")) != f"前置:{name}":
                continue
            if _norm(task.get("status")) not in ACTIVE_TASK_STATUSES:
                continue
            task["status"] = STATUS_DONE
            task["pending"] = False
            task["办结时间"] = now_text()
            task["结果说明"] = f"前置工序「{name}」已完成"
            effects.append(dict(task))
        if effects:
            _sync_schedules(effects[0].get("工序名称", ""), effects[0].get("施工区域", ""))
        _sync_schedules(_norm(work_row.get("工序名称")), region)
        return effects

    def _complete_tasks(
        self, process: str, region: str, item_type: str, link_field: str,
        link_value: Any, result: str,
    ) -> list[dict[str, Any]]:
        effects: list[dict[str, Any]] = []
        for task in store.rows(TASK_TABLE):
            if _norm(task.get("缺项类型")) != item_type:
                continue
            if _norm(task.get(link_field)) != _norm(link_value):
                continue
            if _norm(task.get("status")) not in ACTIVE_TASK_STATUSES:
                continue
            task["status"] = STATUS_DONE
            task["pending"] = False
            task["办结时间"] = now_text()
            task["结果说明"] = result
            effects.append(dict(task))
        # 记录交底/工匠区域为空时，按任务自身区域同步关联排期
        sync_keys = {
            (_norm(t.get("工序名称")), _norm(t.get("施工区域"))) for t in effects
        }
        if not sync_keys:
            sync_keys = {(process, region)}
        for task_process, task_region in sync_keys:
            _sync_schedules(task_process, task_region)
        return effects

    # ── 动作扩展：共享开工流程锁 ──
    def action_resource_keys(self, entry_id: int, action: str, entry: dict[str, Any]) -> list[str]:
        process = _norm(entry.get("工序名称"))
        return [f"开工流程:{process}"] if process else []

    def cross_module_verify(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> tuple[bool, str]:
        if action == "办结补办":
            item_type = _norm(entry.get("缺项类型"))
            if item_type == TYPE_BRIEFING:
                briefing = store.find("safety_briefing", _int(entry.get("关联交底id")))
                if briefing is None:
                    return False, "关联交底记录不存在，无法办结"
                if _norm(briefing.get("status")) != "已签认":
                    return False, "关联交底尚未签认，不能办结补交底事项"
            elif item_type == TYPE_CRAFTSMAN:
                craftsman = store.find("craftsman_assign", _int(entry.get("关联工匠id")))
                if craftsman is None:
                    return False, "关联工匠分配单不存在，无法办结"
                if _norm(craftsman.get("status")) != "已到岗":
                    return False, "关联工匠尚未到岗，不能办结补到岗事项"
        return True, ""

    def cross_module_effect(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> list[dict]:
        if action == "办结补办":
            entry["办结时间"] = now_text()
            entry["结果说明"] = entry.get("结果说明") or f"{entry.get('缺项类型')}补办完成"
            return _sync_schedules(
                _norm(entry.get("工序名称")), _norm(entry.get("施工区域")))
        if action == "取消补办":
            entry["结果说明"] = entry.get("结果说明") or "补办事项已取消"
            return _sync_schedules(
                _norm(entry.get("工序名称")), _norm(entry.get("施工区域")))
        return []

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        base["open_tasks"] = [
            {"id": r.get("id"), "工序": r.get("工序名称"), "区域": r.get("施工区域"),
             "类型": r.get("缺项类型"), "状态": r.get("status")}
            for r in store.rows(TASK_TABLE)
            if _norm(r.get("status")) in ACTIVE_TASK_STATUSES
        ]
        return base


obstacle_service = StartWorkObstacleService()
