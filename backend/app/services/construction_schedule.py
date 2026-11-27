"""施工排期领域服务：排期制定与变更签证、工序编排联动，发布时用开工清单核验资格。

发布排期会固化一份「开工核验依据」到 start_work_release 表：现场打开排期发布单
时可以照原依据复查，不会被之后补签的交底悄悄改写。
"""
from __future__ import annotations

import copy
import time
from typing import Any

from app.services.base import BaseModuleService
from app.services.start_work_obstacle import (
    TYPE_BRIEFING,
    missing_message,
    obstacle_service,
)
from app.store import store

RELEASE_TABLE = "start_work_release"


def _norm(value: Any) -> str:
    return str(value if value is not None else "").strip()


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


class ConstructionScheduleService(BaseModuleService):
    MODULE = "construction_schedule"
    ENTITY = "排期计划"
    OPERATION_TERM = "发布排期"
    LIST_FIELDS = ["计划工序", "施工区域", "开始日期", "结束日期", "资源配置", "里程碑节点", "编制人", "计划版本", "备注说明"]
    EXTRA_FIELDS = ["开工待办", "开工受阻", "开工资格", "核验结论"]
    REQUIRED_FIELDS = ["计划工序", "开始日期", "结束日期"]
    STATUS_ORDER = ["编制中", "已发布", "执行中", "已延期"]
    ACTION_RULES = {"发布排期": "已发布", "启动执行": "执行中", "申请延期": "已延期"}
    NEGATIVE_ACTIONS = []

    def action_resource_keys(self, entry_id: int, action: str, entry: dict[str, Any]) -> list[str]:
        if action == "发布排期":
            process = _norm(entry.get("计划工序"))
            return [f"开工流程:{process}"] if process else []
        return []

    # ── 列表读取：编制中的排期实时带出开工待办 ──
    def _enrich(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        if _norm(row.get("status")) != "编制中":
            return item
        try:
            checklist = obstacle_service.checklist_for_schedule(row)
        except ValueError:
            item["开工资格"] = "待指定区域"
            item["开工待办"] = ["工序存在多个施工区域，需先指定施工区域"]
            return item
        item["开工待办"] = [missing["说明"] for missing in checklist["缺项"]]
        item["开工受阻"] = not checklist["可开工"]
        item["开工资格"] = "可发布" if checklist["可开工"] else "缺项待补"
        return item

    def list_entries(self, **kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(**kwargs)
        return [self._enrich(row) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = store.find(self.MODULE, entry_id)
        if row is None:
            return None
        if _norm(row.get("status")) == "编制中":
            return self._enrich(row)
        return row

    def cross_module_verify(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> tuple[bool, str]:
        process = entry.get("计划工序", "")
        if action == "发布排期":
            # 已发布/执行中的排期不允许重新发布，避免覆盖已固化的核验依据
            if _norm(entry.get("status")) != "编制中":
                return False, (
                    f"排期当前状态「{_norm(entry.get('status'))}」，"
                    "已发布过的排期不能重新发布")
            # 对应工序必须存在且已发布
            ws_rows = store.query_by_field("work_sequence", "工序名称", process)
            region = _norm(entry.get("施工区域"))
            if region:
                ws_rows = [r for r in ws_rows if _norm(r.get("施工区域")) == region]
            if not ws_rows:
                return False, f"对应工序「{process}」在工序编排中不存在"
            if all(r.get("status") == "待排期" for r in ws_rows):
                return False, f"对应工序「{process}」尚未发布，无法发布排期"
            # 用开工清单核验资格：前置工序、签认交底、当班工匠
            try:
                checklist = obstacle_service.checklist_for_schedule(entry)
            except ValueError as exc:
                return False, str(exc)
            if not checklist["可开工"]:
                return False, missing_message(checklist)
        if action == "启动执行":
            # 检查是否有关联变更签证未处理
            cs = store.query_by_field("change_order", "影响工序", process)
            pending_changes = [c for c in cs if c.get("status") == "已提出"]
            if pending_changes:
                return False, f"工序「{process}」有{len(pending_changes)}条待签认变更"
        if action == "申请延期":
            # 检查是否有变更签证支撑延期
            cs = store.query_by_field("change_order", "影响工序", process)
            if not any(c.get("status") == "已签认" for c in cs):
                return False, "延期需要已签认的变更签证支撑"
        return True, ""

    def cross_module_effect(
        self, entry_id: int, action: str, entry: dict[str, Any]
    ) -> list[dict]:
        effects = []
        if action == "发布排期":
            process = entry.get("计划工序", "")
            checklist = obstacle_service.checklist_for_schedule(entry)
            late = self._late_supplements(checklist)
            release = {
                "id": max((_int(r.get("id")) for r in store.rows(RELEASE_TABLE)), default=0) + 1,
                "status": "已核验",
                "pending": False,
                "abnormal": False,
                "排期id": entry_id,
                "工序名称": process,
                "施工区域": checklist.get("施工区域", ""),
                "核验时间": _now(),
                "核验依据": copy.deepcopy(checklist),
                "缺项数量": 0,
                "迟到补签": late,
                "结论": "开工资格核验通过",
            }
            store.rows(RELEASE_TABLE).append(release)
            entry["核验依据id"] = release["id"]
            entry["核验时间"] = release["核验时间"]
            entry["核验结论"] = self._release_summary(release)
            entry["开工资格"] = "已核验"
            entry["开工待办"] = []
            entry["开工受阻"] = False
            # 排期发布后更新关联工序
            for ws_row in store.rows("work_sequence"):
                if ws_row.get("工序名称", "") == process and ws_row.get("status") == "已发布":
                    ws_row["排期已就绪"] = True
                    effects.append(dict(ws_row))
        elif action == "已延期":
            process = entry.get("计划工序", "")
            for ws_row in store.rows("work_sequence"):
                if ws_row.get("工序名称", "") == process:
                    ws_row["abnormal"] = True
                    effects.append(dict(ws_row))
        return effects

    # ── 迟到补签与核验依据复查 ──
    def _late_supplements(self, checklist: dict[str, Any]) -> list[dict[str, Any]]:
        """列出与本次发布相关、曾走补办流程的交底，记录是否被本次发布采纳。"""
        process = checklist.get("工序名称", "")
        region = checklist.get("施工区域", "")
        task_rows = [
            t for t in store.rows("start_work_obstacle")
            if _norm(t.get("工序名称")) == process
            and _norm(t.get("施工区域")) == region
            and _norm(t.get("缺项类型")) == TYPE_BRIEFING
        ]
        linked_ids = {_int(t.get("关联交底id")) for t in task_rows}
        candidates: list[dict[str, Any]] = []
        seen: set[int] = set()
        for briefing in store.rows("safety_briefing"):
            if _norm(briefing.get("交底工序")) != process:
                continue
            briefing_region = _norm(briefing.get("施工区域"))
            if briefing_region and briefing_region != region:
                continue
            briefing_id = _int(briefing.get("id"))
            in_flight = _norm(briefing.get("status")) != "已签认"
            if not (in_flight or briefing_id in linked_ids):
                continue
            if briefing_id in seen:
                continue
            seen.add(briefing_id)
            adopted = _norm(briefing.get("status")) == "已签认"
            task_ids = sorted(
                _int(t.get("id")) for t in task_rows if _int(t.get("关联交底id")) == briefing_id)
            candidates.append({
                "交底id": briefing_id,
                "交底状态": _norm(briefing.get("status")),
                "是否采纳": adopted,
                "说明": (
                    f"交底#{briefing_id}在本次核验时已签认，纳入本次发布依据"
                    if adopted else
                    f"交底#{briefing_id}在本次核验时仍为「{_norm(briefing.get('status'))}」，未纳入本次发布"
                ),
                "关联补办事项": task_ids,
            })
        return candidates

    @staticmethod
    def _release_summary(release: dict[str, Any]) -> str:
        parts = [release.get("结论", "")]
        late = release.get("迟到补签", [])
        if late:
            adopted = [str(x["交底id"]) for x in late if x.get("是否采纳")]
            not_adopted = [str(x["交底id"]) for x in late if not x.get("是否采纳")]
            if adopted:
                parts.append(f"采纳迟到补签：交底#{'、交底#'.join(adopted)}")
            if not_adopted:
                parts.append(f"未采纳迟到补签：交底#{'、交底#'.join(not_adopted)}")
        return "；".join(parts)

    def action_success_message(self, entry_id: int, action: str, entry: dict[str, Any], default: str) -> str:
        if action == "发布排期" and entry.get("核验结论"):
            return f"{default}；{entry['核验结论']}"
        return default

    def action_idempotent_message(self, entry_id: int, action: str, entry: dict[str, Any], default: str) -> str:
        if action == "发布排期" and entry.get("核验结论"):
            return f"{default}；{entry['核验结论']}"
        return default

    def release_record(self, schedule_id: int) -> dict[str, Any] | None:
        rows = [
            r for r in store.rows(RELEASE_TABLE)
            if _int(r.get("排期id")) == _int(schedule_id)
        ]
        if not rows:
            return None
        rows.sort(key=lambda r: (_int(r.get("id")), _norm(r.get("核验时间"))))
        return copy.deepcopy(rows[-1])

    @staticmethod
    def _fallback_state(key: str, basis: dict[str, Any]) -> str:
        """清单里不再出现的槽位：已签认交底消失视为依据失效，其余按已满足处理。"""
        signed_ids = {
            f"交底:{r.get('id')}" for r in basis.get("签认交底", {}).get("已签认", [])
        }
        if key in signed_ids:
            return "依据失效"
        return "已满足"

    def review_release(self, schedule_id: int) -> dict[str, Any] | None:
        """照原核验依据复查：返回原依据、当前清单和差异，不改动任何业务状态。"""
        record = self.release_record(schedule_id)
        if record is None:
            return None
        basis = record.get("核验依据", {})
        current = obstacle_service.checklist(
            basis.get("工序名称", ""), basis.get("施工区域", ""))
        basis_items = {i["标识"]: i for i in basis.get("清单", [])}
        current_items = {i["标识"]: i for i in current.get("清单", [])}
        drift = []
        for key in sorted(set(basis_items) | set(current_items)):
            before = basis_items.get(key)
            after = current_items.get(key)
            before_state = before["状态"] if before else "不存在"
            after_state = after["状态"] if after else self._fallback_state(key, basis)
            if before_state != after_state:
                drift.append({
                    "标识": key,
                    "名称": (after or before)["名称"],
                    "原核验状态": before_state,
                    "当前状态": after_state,
                })
        return {
            "排期id": schedule_id,
            "核验依据": record,
            "当前清单": current,
            "差异": drift,
            "仍符合原依据": not drift,
            "复查说明": (
                "当前状态与发布时依据一致" if not drift
                else f"有{len(drift)}项状态已变化，现场应按原依据复查"
            ),
        }

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        # 返回关键路径
        all_rows = store.rows(self.MODULE)
        base["timeline"] = [
            {"工序": r.get("计划工序"), "开始": r.get("开始日期"), "结束": r.get("结束日期"),
             "里程碑": r.get("里程碑节点"), "状态": r.get("status")}
            for r in all_rows
        ]
        return base
