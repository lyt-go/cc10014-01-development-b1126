"""开工障碍视图测试：清单口径、补办派发、排期核验、并发与迟到补签。

覆盖需求里的关键业务差异：
- 同名工序分北廊/南廊时补办结果互不放行；
- 补办中的交底不能与已签认交底抵扣同一个缺项；
- 已办结的到岗事项不得重复派发；
- 排期发布固化核验依据，现场可照原依据复查；
- 先办到岗再提交发布，排期仍需指出缺交底；
- 交底签认与发布并发时只公布一份核验结论。
"""
from __future__ import annotations

import concurrent.futures

import pytest

from app.services.construction_schedule import ConstructionScheduleService
from app.services.craftsman_assign import CraftsmanAssignService
from app.services.safety_briefing import SafetyBriefingService
from app.services.start_work_obstacle import obstacle_service
from app.services.work_sequence import WorkSequenceService
from app.store import store


@pytest.fixture(autouse=True)
def reset_store():
    store._idempotent_log.clear()
    store._resource_locks.clear()
    from app.seed import SEED_ROWS
    for name in list(store._tables.keys()):
        if name in SEED_ROWS:
            store._tables[name] = [dict(row) for row in SEED_ROWS[name]]
        else:
            store._tables[name] = []
    yield


work_service = WorkSequenceService()
schedule_service = ConstructionScheduleService()
safety_service = SafetyBriefingService()
craftsman_service = CraftsmanAssignService()


def make_work(name: str, region: str, prereq: str = "无", craft: str = "泥瓦工") -> dict:
    entry, missing = work_service.create_entry({
        "工序名称": name,
        "前置工序": prereq,
        "所需工匠": craft,
        "施工区域": region,
    })
    assert missing == [], missing
    return entry


def make_briefing(name: str, region: str) -> dict:
    entry, missing = safety_service.create_entry({
        "交底工序": name,
        "施工区域": region,
        "危险源": "粉尘",
        "防护措施": "口罩",
    })
    assert missing == [], missing
    return entry


def sign_briefing(entry: dict) -> None:
    safety_service.run_action(entry["id"], "执行交底")
    _, msg = safety_service.run_action(entry["id"], "签认确认")
    assert msg and "已签认确认" in msg, msg


def make_schedule(name: str, region: str) -> dict:
    entry, missing = schedule_service.create_entry({
        "计划工序": name,
        "施工区域": region,
        "开始日期": "2026-12-01",
        "结束日期": "2026-12-02",
    })
    assert missing == [], missing
    return entry


def items_by_key(checklist: dict) -> dict[str, dict]:
    return {item["标识"]: item for item in checklist["清单"]}


# ── 清单口径 ─────────────────────────────────────────────────────

def test_checklist_lists_prereq_briefing_and_craftsmen():
    make_work("试补灰", "北廊", prereq="试铲空鼓")
    make_work("试铲空鼓", "北廊")
    make_schedule("试补灰", "北廊")
    craftsman, _ = craftsman_service.create_entry({
        "工匠姓名": "赵瓦匠", "技艺类别": "泥瓦", "资质等级": "高级",
        "分配工序": "试补灰", "施工区域": "北廊",
    })

    checklist = obstacle_service.checklist("试补灰", "北廊")

    assert checklist["工序名称"] == "试补灰"
    assert checklist["施工区域"] == "北廊"
    keys = items_by_key(checklist)
    assert keys["前置:试铲空鼓"]["状态"] == "缺项"
    assert keys["交底:签认"]["状态"] == "缺项"
    assert keys[f"到岗:{craftsman['id']}"]["状态"] == "缺项"
    assert checklist["可开工"] is False
    assert checklist["缺项数量"] == 3


def test_checklist_passes_when_all_obstacles_cleared():
    make_work("试补灰", "北廊")
    sign_briefing(make_briefing("试补灰", "北廊"))
    craftsman, _ = craftsman_service.create_entry({
        "工匠姓名": "赵瓦匠", "技艺类别": "泥瓦", "资质等级": "高级",
        "分配工序": "试补灰", "施工区域": "北廊",
    })
    store.find("craftsman_assign", craftsman["id"])["status"] = "已到岗"

    checklist = obstacle_service.checklist("试补灰", "北廊")
    assert checklist["可开工"] is True
    assert checklist["缺项"] == []


def test_in_progress_briefing_cannot_offset_signed_one():
    """补办中的交底只代表进度，不能和已签认交底一起抵扣同一个缺项。"""
    make_work("试补灰", "北廊")
    signed = make_briefing("试补灰", "北廊")
    sign_briefing(signed)
    pending = make_briefing("试补灰", "北廊")
    safety_service.run_action(pending["id"], "执行交底")

    checklist = obstacle_service.checklist("试补灰", "北廊")
    keys = items_by_key(checklist)
    assert keys["交底:签认"]["状态"] == "已满足"
    assert keys[f"交底:{pending['id']}"]["状态"] == "补办中"
    assert checklist["签认交底"]["状态"] == "已满足"
    assert checklist["签认交底"]["补办中"][0]["id"] == pending["id"]


def test_only_in_progress_briefing_still_counts_as_missing():
    make_work("试补灰", "北廊")
    pending = make_briefing("试补灰", "北廊")
    safety_service.run_action(pending["id"], "执行交底")

    checklist = obstacle_service.checklist("试补灰", "北廊")
    assert checklist["签认交底"]["状态"] == "缺项"
    assert "不能抵扣" in checklist["签认交底"]["说明"]
    assert any(item["类型"] == "签认交底" for item in checklist["缺项"])


# ── 施工区域隔离 ─────────────────────────────────────────────────

def test_same_name_process_in_other_region_does_not_release():
    """北廊的补办交底签认后，不能放行南廊同名工序。"""
    north = make_work("试补灰", "北廊")
    south = make_work("试补灰", "南廊")

    north_signed = make_briefing("试补灰", "北廊")
    sign_briefing(north_signed)

    assert obstacle_service.checklist("试补灰", "北廊")["签认交底"]["状态"] == "已满足"
    south_checklist = obstacle_service.checklist("试补灰", "南廊")
    assert south_checklist["签认交底"]["状态"] == "缺项"
    assert south_checklist["可开工"] is False

    # 北廊工序能发布，南廊仍因缺交底被拦
    assert work_service.run_action(north["id"], "发布工序")[0] is not None
    blocked, msg = work_service.run_action(south["id"], "发布工序")
    assert blocked is None
    assert "安全交底" in msg


def test_region_isolation_on_schedule_release():
    # 南廊工序先凭自己的交底发布，随后交底过期形成缺项
    south = make_work("试补灰", "南廊")
    south_briefing = make_briefing("试补灰", "南廊")
    sign_briefing(south_briefing)
    work_service.run_action(south["id"], "发布工序")
    store.find("safety_briefing", south_briefing["id"])["status"] = "已过期"

    # 北廊走补交底并签认，只解决北廊的缺项
    north = make_work("试补灰", "北廊")
    task, _ = obstacle_service.dispatch(process="试补灰", region="北廊", item_type="签认交底")
    sign_briefing(store.find("safety_briefing", task["关联交底id"]))
    work_service.run_action(north["id"], "发布工序")

    north_schedule = make_schedule("试补灰", "北廊")
    south_schedule = make_schedule("试补灰", "南廊")

    assert schedule_service.run_action(north_schedule["id"], "发布排期")[0] is not None
    blocked, msg = schedule_service.run_action(south_schedule["id"], "发布排期")
    assert blocked is None
    assert "南廊" in msg
    assert "签认交底" in msg


def test_schedule_without_region_and_ambiguous_process_rejected():
    for region in ("北廊", "南廊"):
        work = make_work("试补灰", region)
        sign_briefing(make_briefing("试补灰", region))
        work_service.run_action(work["id"], "发布工序")

    entry, missing = schedule_service.create_entry({
        "计划工序": "试补灰",
        "开始日期": "2026-12-01",
        "结束日期": "2026-12-02",
    })
    assert missing == []
    blocked, msg = schedule_service.run_action(entry["id"], "发布排期")
    assert blocked is None
    assert "多个施工区域" in msg


# ── 派发与办结 ───────────────────────────────────────────────────

def test_dispatch_task_completion_syncs_schedule_todo():
    make_work("试补灰", "北廊")
    schedule = make_schedule("试补灰", "北廊")

    task, msg = obstacle_service.dispatch(
        process="试补灰", region="北廊", item_type="签认交底", assignee="李工")
    assert task is not None, msg
    assert task["status"] == "待补办"
    assert schedule["开工受阻"] is True
    assert schedule["开工待办"], "派发后应写入排期开工待办"

    briefing_id = task["关联交底id"]
    safety_service.run_action(briefing_id, "执行交底")
    safety_service.run_action(briefing_id, "签认确认")

    assert store.find("start_work_obstacle", task["id"])["status"] == "已办结"
    assert all("签认交底" not in todo for todo in schedule["开工待办"])
    assert schedule["开工资格"] == "可发布"


def test_dispatch_is_idempotent_while_task_in_flight():
    make_work("试补灰", "北廊")
    first, _ = obstacle_service.dispatch(process="试补灰", region="北廊", item_type="签认交底")
    second, msg = obstacle_service.dispatch(process="试补灰", region="北廊", item_type="签认交底")
    assert second["id"] == first["id"]
    assert "未重复派发" in msg
    assert len(store.rows("start_work_obstacle")) == 1


def test_completed_onboard_task_cannot_be_dispatched_again():
    make_work("试补灰", "北廊")
    make_briefing("试补灰", "北廊")
    craftsman, _ = craftsman_service.create_entry({
        "工匠姓名": "赵瓦匠", "技艺类别": "泥瓦", "资质等级": "高级",
        "分配工序": "试补灰", "施工区域": "北廊",
    })
    task, msg = obstacle_service.dispatch(
        process="试补灰", region="北廊", item_type="当班工匠",
        item_key=f"到岗:{craftsman['id']}")
    assert task is not None, msg

    # 交底先签认，再确认到岗，补到岗事项办结
    sign_briefing(make_briefing("试补灰", "北廊"))
    okay = craftsman_service.run_action(craftsman["id"], "确认到岗")[0]
    assert okay is not None

    again, message = obstacle_service.dispatch(
        process="试补灰", region="北廊", item_type="当班工匠",
        item_key=f"到岗:{craftsman['id']}")
    assert again is None
    assert "不得重复派发" in message


def test_onboard_before_publish_still_reports_missing_briefing():
    """先办完到岗再回到排期提交发布，排期仍需指出缺哪份交底。"""
    work = make_work("试补灰", "北廊")
    briefing = make_briefing("试补灰", "北廊")
    sign_briefing(briefing)
    work_service.run_action(work["id"], "发布工序")
    craftsman, _ = craftsman_service.create_entry({
        "工匠姓名": "赵瓦匠", "技艺类别": "泥瓦", "资质等级": "高级",
        "分配工序": "试补灰", "施工区域": "北廊",
    })
    assert craftsman_service.run_action(craftsman["id"], "确认到岗")[0] is not None

    # 交底随后失效（例如过期需要重新交底），到岗仍有效
    store.find("safety_briefing", briefing["id"])["status"] = "已过期"

    schedule = make_schedule("试补灰", "北廊")
    blocked, msg = schedule_service.run_action(schedule["id"], "发布排期")
    assert blocked is None
    assert "签认交底" in msg
    checklist = obstacle_service.checklist("试补灰", "北廊")
    assert checklist["当班工匠"][0]["状态"] == "已满足"
    assert checklist["签认交底"]["状态"] == "缺项"


# ── 排期发布核验依据 ─────────────────────────────────────────────

def test_release_record_is_stable_after_late_signature():
    work = make_work("试补灰", "北廊")
    signed = make_briefing("试补灰", "北廊")
    sign_briefing(signed)
    work_service.run_action(work["id"], "发布工序")
    schedule = make_schedule("试补灰", "北廊")

    assert schedule_service.run_action(schedule["id"], "发布排期")[0] is not None
    record = schedule_service.release_record(schedule["id"])
    assert record is not None
    assert record["核验依据"]["可开工"] is True

    # 发布后补签一条迟到的交底，原依据不应被改写
    late = make_briefing("试补灰", "北廊")
    sign_briefing(late)
    assert schedule_service.release_record(schedule["id"])["核验依据"] == record["核验依据"]

    review = schedule_service.review_release(schedule["id"])
    assert review is not None
    # 发布依据保持原样：迟到补签交底不在原依据的清单里
    basis_ids = {
        item["标识"] for item in review["核验依据"]["核验依据"]["清单"]
    }
    assert f"交底:{late['id']}" not in basis_ids
    assert review["仍符合原依据"] is True
    assert review["复查说明"] == "当前状态与发布时依据一致"


def test_in_flight_late_sign_reported_as_not_adopted():
    work = make_work("试补灰", "北廊")
    signed = make_briefing("试补灰", "北廊")
    sign_briefing(signed)
    work_service.run_action(work["id"], "发布工序")
    in_flight = make_briefing("试补灰", "北廊")
    safety_service.run_action(in_flight["id"], "执行交底")

    schedule = make_schedule("试补灰", "北廊")
    entry, msg = schedule_service.run_action(schedule["id"], "发布排期")
    assert entry is not None, msg
    assert "未采纳迟到补签" in msg

    record = schedule_service.release_record(schedule["id"])
    late = {item["交底id"]: item for item in record["迟到补签"]}
    assert late[in_flight["id"]]["是否采纳"] is False
    # 发布时已签认的交底属于原依据本身，不是迟到补签
    signed_ids = {row["id"] for row in record["核验依据"]["签认交底"]["已签认"]}
    assert signed["id"] in signed_ids
    assert signed["id"] not in late


def test_release_review_rejects_unpublished_schedule():
    make_work("试补灰", "北廊")
    schedule = make_schedule("试补灰", "北廊")
    assert schedule_service.review_release(schedule["id"]) is None


# ── 并发 ─────────────────────────────────────────────────────────

def test_concurrent_sign_and_publish_yields_single_conclusion():
    """交底签认与发布并发：只产生一份核验依据，且结论自洽。"""
    work = make_work("试补灰", "北廊")
    signed = make_briefing("试补灰", "北廊")
    sign_briefing(signed)
    work_service.run_action(work["id"], "发布工序")
    schedule = make_schedule("试补灰", "北廊")
    pending = make_briefing("试补灰", "北廊")
    safety_service.run_action(pending["id"], "执行交底")
    store._idempotent_log.clear()

    results = []

    def sign():
        results.append(("sign",) + safety_service.run_action(pending["id"], "签认确认"))

    def publish():
        results.append(("publish",) + schedule_service.run_action(schedule["id"], "发布排期"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(sign), pool.submit(publish)]
        concurrent.futures.wait(futures, timeout=20)

    assert len(store.rows("start_work_release")) == 1, "并发下只能有一份核验依据"
    record = schedule_service.release_record(schedule["id"])
    assert record is not None
    # 核验依据里的迟到补签结论与发布时清单一致
    checklist = record["核验依据"]
    assert checklist["签认交底"]["状态"] == "已满足"
    for late in record["迟到补签"]:
        if late["是否采纳"]:
            assert late["交底状态"] == "已签认"


def test_concurrent_dispatch_creates_single_task():
    """并发派发同一缺项只建一张补办单。"""
    make_work("试补灰", "北廊")
    results = []

    def dispatch():
        results.append(obstacle_service.dispatch(
            process="试补灰", region="北廊", item_type="签认交底"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(dispatch) for _ in range(2)]
        concurrent.futures.wait(futures, timeout=20)

    assert len(store.rows("start_work_obstacle")) == 1
    assert len({task["id"] for task, _ in results}) == 1


def test_duplicate_publish_returns_recorded_conclusion():
    work = make_work("试补灰", "北廊")
    sign_briefing(make_briefing("试补灰", "北廊"))
    work_service.run_action(work["id"], "发布工序")
    schedule = make_schedule("试补灰", "北廊")
    assert schedule_service.run_action(schedule["id"], "发布排期")[0] is not None
    entry, msg = schedule_service.run_action(schedule["id"], "发布排期")
    assert entry is not None
    assert "已执行过" in msg
    assert "核验通过" in msg
    assert len(store.rows("start_work_release")) == 1
