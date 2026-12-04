"""年度产量口径工具：按实际采收日归属统计年度，汇总原始称重与已核准更正。

这里只做纯计算，不写业务状态；年报、核对表、更正单都复用同一套口径，
保证“参与计算的实际重量可回算”。
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from app.store import split_refs, store


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def normalize_year(value: Any) -> str | None:
    """统计年度只接受四位年份；空值或非法值返回 None。"""
    text = str(value or "").strip()
    return text if len(text) == 4 and text.isdigit() else None


def harvest_date(row: dict[str, Any] | None) -> str:
    return str((row or {}).get("采收日期") or "").strip()


def harvest_year(row: dict[str, Any] | None) -> str | None:
    """批次归属年度取实际采收日，不看登记日期或年报年度。"""
    text = harvest_date(row)
    return text[:4] if len(text) >= 4 and text[:4].isdigit() else None


def to_number(value: Any, default: float = 0) -> float:
    if value is None or str(value).strip() == "":
        return default
    try:
        return float(str(value).replace("kg", "").replace("公斤", "").strip())
    except (TypeError, ValueError):
        return default


def clean_number(value: float) -> int | float:
    """整数公斤输出整数，避免 22.0 这类无意义小数。"""
    rounded = round(float(value), 4)
    return int(rounded) if rounded == int(rounded) else rounded


def number_text(value: float) -> str:
    return str(clean_number(value))


def find_harvest(batch_no: Any) -> dict[str, Any] | None:
    if not batch_no:
        return None
    return store.find_by_field("harvest", "登记编号", str(batch_no))


def _registration_stamp(row: dict[str, Any] | None) -> str:
    return str((row or {}).get("登记时间") or "").strip()


def is_late_report(row: dict[str, Any] | None) -> bool:
    """迟报：实际采收日跨过统计年末后才登记，或登记时间晚于采收日 30 天。"""
    if not row:
        return False
    harvested = harvest_date(row)
    registered = _registration_stamp(row)[:10]
    if not harvested or not registered:
        return False
    try:
        h = date.fromisoformat(harvested[:10])
        r = date.fromisoformat(registered[:10])
    except ValueError:
        return registered[:4] > harvested[:4]
    return r.year > h.year or (r - h).days > 30


def corrections_for(batch_no: str | None, *, year: str | None = None,
                    include_withdrawn: bool = False) -> list[dict[str, Any]]:
    """按提交单号顺序取该批次所有称重更正。"""
    if not batch_no:
        return []
    rows = [
        row for row in store.rows("weight_correction")
        if str(row.get("关联采收批次", "")) == str(batch_no)
        and (include_withdrawn or row.get("status") != "已撤回")
    ]
    if year:
        rows = [row for row in rows if normalize_year(row.get("统计年度")) == year]
    return sorted(rows, key=lambda row: str(row.get("更正单号", "")))


def approved_corrections(batch_no: str | None, *, year: str | None = None) -> list[dict[str, Any]]:
    return [
        row for row in corrections_for(batch_no, year=year)
        if row.get("status") == "已核准"
    ]


def pending_corrections(batch_no: str | None, *, year: str | None = None) -> list[dict[str, Any]]:
    return [
        row for row in corrections_for(batch_no, year=year)
        if row.get("status") == "待审定"
    ]


def rejected_corrections(batch_no: str | None, *, year: str | None = None) -> list[dict[str, Any]]:
    return [
        row for row in corrections_for(batch_no, year=year)
        if row.get("status") == "未采信"
    ]


def open_annuals(year: str) -> list[dict[str, Any]]:
    """本年尚未办结的年报轮次。"""
    return [
        row for row in store.rows("annual_output")
        if normalize_year(row.get("统计年度")) == year
        and row.get("status") in ("草稿", "待确认")
    ]


def submitted_annuals(year: str) -> list[dict[str, Any]]:
    """已报出但尚未办结的轮次（待确认），这些轮次仍接受已核准更正。"""
    return [
        row for row in open_annuals(year)
        if row.get("status") == "待确认"
    ]


def reversal_open(year: str) -> bool:
    """正式轮作废后是否已另行开出复审轮次。"""
    return any(
        row.get("status") in ("草稿", "待确认")
        and str(row.get("是否复审", "")) == "是"
        for row in store.rows("annual_output")
        if normalize_year(row.get("统计年度")) == year
    )


def correction_is_effective(correction: dict[str, Any], year: str | None = None) -> bool:
    """更正在本轮是否生效：已核准，且审定发生在年报办结之前。"""
    if correction.get("status") != "已核准":
        return False
    marker = str(correction.get("是否本轮采用", "")).strip()
    if marker == "否":
        return False
    if marker == "是":
        return True
    year = year or normalize_year(correction.get("统计年度"))
    if not year:
        return False
    return base_round_pending(year)


def base_round_pending(year: str | None) -> bool:
    """基础轮（非复审）尚未办结，已核准更正可计入。"""
    if not year:
        return False
    return any(
        row.get("status") == "待确认"
        and str(row.get("是否复审", "")) != "是"
        for row in store.rows("annual_output")
        if normalize_year(row.get("统计年度")) == year
    )


def effective_delta(batch_no: str | None, *, year: str | None = None) -> float:
    """本轮计入的已核准更正公斤。"""
    return sum(
        to_number(row.get("更正公斤"))
        for row in approved_corrections(batch_no, year=year)
        if correction_is_effective(row, year)
    )


def confirmed_annuals(year: str) -> list[dict[str, Any]]:
    return [
        row for row in store.rows("annual_output")
        if normalize_year(row.get("统计年度")) == year
        and row.get("status") == "已确认"
    ]


def official_annual(year: str) -> dict[str, Any] | None:
    """本年正式轮：已确认轮次中版本最高的一轮。"""
    rows = confirmed_annuals(year)
    if not rows:
        return None
    order = {"V1.0": 1, "V1.1": 2}
    return max(
        rows,
        key=lambda row: (
            order.get(str(row.get("生效版本", "V1.0")), 1),
            int(to_number(row.get("年报轮次"), 0)),
            int(row.get("id", 0)),
        ),
    ).copy()


def next_round(year: str) -> str:
    rounds = [
        int(to_number(row.get("年报轮次"), 0))
        for row in store.rows("annual_output")
        if normalize_year(row.get("统计年度")) == year and row.get("年报轮次")
    ]
    return str(max(rounds, default=0) + 1)


def official_statement(year: str) -> dict[str, Any]:
    """正式轮的确认口径；后续更正据此判断本轮是 20 还是 22。"""
    official = official_annual(year)
    if official is None:
        summary = compute_breakdown(year)
        return {
            "登记编号": "",
            "年报轮次": "",
            "生效版本": "",
            "总产量公斤": clean_number(summary["总产量公斤"]),
            "确认时间": "",
            "计算明细": summary["计算明细"],
        }
    details = official.get("计算明细")
    if not isinstance(details, list) or not details:
        summary = compute_breakdown(year, split_refs(official.get("关联采收批次")) or None)
        details = summary["计算明细"]
        total = summary["总产量公斤"]
    else:
        total = to_number(official.get("总产量公斤"))
    return {
        "登记编号": official.get("登记编号", ""),
        "年报轮次": official.get("年报轮次", ""),
        "生效版本": official.get("生效版本", ""),
        "总产量公斤": clean_number(total),
        "确认时间": official.get("确认时间", ""),
        "计算明细": details,
    }


def _official_batch(official: dict[str, Any], batch_no: str) -> dict[str, Any] | None:
    for item in official.get("计算明细", []):
        if str(item.get("采收编号", "")) == batch_no:
            return item
    return None


def correction_target(correction: dict[str, Any]) -> dict[str, Any]:
    """更正计入哪一轮：年报办理中则计入本轮，已办结则转补刊。"""
    year = normalize_year(correction.get("统计年度"))
    batch_no = str(correction.get("关联采收批次", ""))
    if year and base_round_pending(year):
        live = compute_breakdown(year)
        item = next((it for it in live["计算明细"]
                     if str(it.get("采收编号")) == batch_no), None)
        return {"阶段": "年报办理中",
                "本轮原采用公斤": (item or {}).get("本轮采用公斤", ""),
                "本轮是否采用": "是", "后续办理": "年报确认仍在进行，计入本轮"}
    official = official_statement(year) if year else {"计算明细": []}
    adopted = _official_batch(official, batch_no)
    return {"阶段": "正式轮已办结",
            "本轮原采用公斤": (adopted or {}).get("本轮采用公斤", ""),
            "本轮是否采用": "否", "后续办理": "按原单生成补刊结算差额"}


def statement(year: str) -> dict[str, Any]:
    """合作社对账口径：正式轮采用 20 还是 22，差额去补刊。"""
    year = normalize_year(year) or str(year)
    official = official_annual(year)
    statement_base = official_statement(year)
    details = statement_base["计算明细"]
    total = statement_base["总产量公斤"]
    supplements = [
        row for row in store.rows("yield_supplement")
        if normalize_year(row.get("统计年度")) == year
        and row.get("status") != "已撤回"
    ]
    supplements.sort(key=lambda row: str(row.get("补刊编号", "")))
    corrections = [
        row for row in store.rows("weight_correction")
        if normalize_year(row.get("统计年度")) == year
        and row.get("status") != "已撤回"
    ]
    corrections.sort(key=lambda row: str(row.get("更正单号", "")))
    not_adopted = [item for item in details if item.get("是否采信") != "是"]
    return {
        "统计年度": year,
        "核对表编号": f"RECON-{year}-01",
        "正式轮": {
            "登记编号": statement_base["登记编号"],
            "年报轮次": statement_base["年报轮次"],
            "生效版本": statement_base["生效版本"],
            "总产量公斤": total,
            "确认时间": statement_base["确认时间"],
        } if official else None,
        "本轮采用合计公斤": total,
        "批次": [
            {
                "采收编号": item.get("采收编号"),
                "采收日期": item.get("采收日期"),
                "地块编号": item.get("地块编号"),
                "原称重公斤": item.get("原称重公斤"),
                "已核准更正公斤": item.get("已核准更正公斤"),
                "本轮采用公斤": item.get("本轮采用公斤"),
                "迟报标记": item.get("迟报标记"),
                "后续办理": item.get("后续办理"),
            }
            for item in details
        ],
        "未采信": [
            {
                "采收编号": item.get("采收编号"),
                "原称重公斤": item.get("原称重公斤"),
                "未采信原因": item.get("未采信原因"),
                "后续办理": item.get("后续办理") or "待后续办理",
            }
            for item in not_adopted
        ],
        "更正": [
            {
                "更正单号": row.get("更正单号"),
                "关联采收批次": row.get("关联采收批次"),
                "原称重公斤": row.get("原称重公斤"),
                "更正公斤": row.get("更正公斤"),
                "更正后公斤": row.get("更正后公斤"),
                "状态": row.get("status"),
                "是否本轮采用": row.get("是否本轮采用", ""),
                "补刊编号": row.get("补刊编号", ""),
                "后续办理": row.get("后续办理", ""),
            }
            for row in corrections
        ],
        "补刊": [
            {
                "补刊编号": row.get("补刊编号"),
                "关联更正单": row.get("关联更正单"),
                "原单号": row.get("原单号"),
                "关联采收批次": row.get("关联采收批次"),
                "结算公斤": row.get("结算公斤"),
                "状态": row.get("status"),
                "备注说明": row.get("备注说明", ""),
            }
            for row in supplements
        ],
    }


def approved_delta(batch_no: str | None, *, year: str | None = None) -> float:
    """已核准更正公斤合计（含转入补刊的部分，用于差异展示）。"""
    return sum(to_number(row.get("更正公斤")) for row in approved_corrections(batch_no, year=year))


def batch_is_adopted(harvest: dict[str, Any] | None) -> bool:
    """只有已确认的采收批次才进入年报；未核准的迟报重量本次不采用。"""
    return bool(harvest) and harvest.get("status") == "已确认"


def adopted_weight(harvest: dict[str, Any] | None, *, year: str | None = None) -> float:
    """批次本轮采信重量 = 原称重 + 本轮生效的已核准更正；未确认批次为 0。"""
    if not harvest or not batch_is_adopted(harvest):
        return 0
    return to_number(harvest.get("鲜重公斤")) + effective_delta(
        harvest.get("登记编号"), year=year)


def harvests_in_year(year: str) -> list[dict[str, Any]]:
    """按实际采收日筛出年度内的采收批次，跨年批次按实际日期归年。"""
    rows = [row for row in store.rows("harvest") if harvest_year(row) == year]
    return sorted(rows, key=lambda row: (harvest_date(row), str(row.get("登记编号", ""))), reverse=True)


def plot_area(plot_no: str | None) -> float:
    plot = store.find_by_field("plot", "登记编号", str(plot_no)) if plot_no else None
    return to_number((plot or {}).get("面积亩数"))


def batch_corrections_state(batch_no: str, year: str) -> dict[str, Any]:
    approved = approved_corrections(batch_no, year=year)
    pending = pending_corrections(batch_no, year=year)
    rejected = rejected_corrections(batch_no, year=year)
    return {
        "approved": approved,
        "pending": pending,
        "rejected": rejected,
        "approved_delta": sum(to_number(row.get("更正公斤")) for row in approved),
        "effective_delta": sum(
            to_number(row.get("更正公斤")) for row in approved
            if correction_is_effective(row, year)
        ),
    }


def batch_detail(harvest: dict[str, Any], year: str) -> dict[str, Any]:
    """单个批次的逐批称重依据。"""
    batch_no = str(harvest.get("登记编号", ""))
    corrections = batch_corrections_state(batch_no, year)
    adopted = batch_is_adopted(harvest)
    original = to_number(harvest.get("鲜重公斤"))
    effective = corrections["effective_delta"]
    weight = original + effective if adopted else 0
    late = is_late_report(harvest)
    reason = ""
    if not adopted:
        status = str(harvest.get("status", "未审定"))
        reason = f"{'迟报批次' if late else '采收批次'}{status}，未审定不采用"
    if not reason:
        for correction in corrections["rejected"]:
            reason = f"存在未采信更正 {correction.get('更正单号')}，按原称重采用"
    follow_up = ""
    if not adopted:
        follow_up = "待称重审定后按补刊或下轮年报办理"
    elif corrections["pending"]:
        follow_up = "存在待审定更正，审定后按本轮或补刊办理"
    elif corrections["approved_delta"] and not effective:
        follow_up = "已核准更正未进入本轮，转补刊结算"
    plan = [
        {"更正单号": row.get("更正单号"), "更正公斤": row.get("更正公斤"),
         "状态": row.get("status"), "是否本轮采用": row.get("是否本轮采用", ""),
         "补刊编号": row.get("补刊编号", ""), "后续办理": row.get("后续办理", "")}
        for row in (*corrections["approved"], *corrections["pending"], *corrections["rejected"])
    ]
    return {
        "采收编号": batch_no,
        "采收日期": harvest_date(harvest),
        "归属年度": harvest_year(harvest) or "",
        "地块编号": harvest.get("关联地块", ""),
        "原称重公斤": clean_number(original),
        "已核准更正公斤": clean_number(corrections["approved_delta"]),
        "本轮生效更正公斤": clean_number(effective),
        "本轮采用公斤": clean_number(weight),
        "是否采信": "是" if adopted else "否",
        "未采信原因": reason,
        "迟报标记": "是" if late else "否",
        "称重审定状态": "已审定" if adopted else "待审定",
        "后续办理": follow_up,
        "更正明细": plan,
    }


def compute_breakdown(year: str, batch_nos: list[str] | None = None,
                      *, require_year_match: bool = False) -> dict[str, Any]:
    """按批次计算年度产量，明细里的原称重 + 更正 = 采用重量可逐项回算。"""
    if batch_nos:
        harvests = []
        for batch_no in batch_nos:
            harvest = find_harvest(batch_no)
            if harvest is None:
                continue
            if require_year_match and harvest_year(harvest) != year:
                continue
            harvests.append(harvest)
    else:
        harvests = harvests_in_year(year)
    details = [batch_detail(harvest, year) for harvest in harvests]
    adopted_details = [item for item in details if item["是否采信"] == "是"]
    total = sum(to_number(item["本轮采用公斤"]) for item in details)
    approved_total = sum(to_number(item["已核准更正公斤"]) for item in details)
    effective_total = sum(to_number(item["本轮生效更正公斤"]) for item in details)
    not_adopted_weight = sum(
        to_number(item["原称重公斤"]) for item in details if item["是否采信"] == "否"
    )
    late_weight = sum(
        to_number(item["原称重公斤"]) for item in details
        if item["是否采信"] == "否" and item["迟报标记"] == "是"
    )
    plots = {str(item["地块编号"]) for item in adopted_details if item["地块编号"]}
    total_area = sum(plot_area(plot) for plot in plots)
    avg_yield = total / total_area if total_area > 0 else 0
    varieties: list[str] = []
    for harvest in harvests:
        seed = store.find_by_field("seed_source", "登记编号",
                                   str(harvest.get("种源编号", ""))) if harvest.get("种源编号") else None
        name = str((seed or {}).get("品种名称", "")).strip()
        if name and name not in varieties:
            varieties.append(name)
    pending_plan = [
        correction for correction in store.rows("weight_correction")
        if normalize_year(correction.get("统计年度")) == year
        and correction.get("status") == "待审定"
    ]
    pending_plan.sort(key=lambda row: str(row.get("更正单号", "")))
    return {
        "统计年度": year,
        "总产量公斤": clean_number(total),
        "平均亩产": f"{avg_yield:.1f}kg/亩",
        "主要品种": "、".join(varieties[:3]) if varieties else "未指定",
        "采信批次数": len(adopted_details),
        "未采信批次数": len(details) - len(adopted_details),
        "已核准更正公斤": clean_number(approved_total),
        "本轮生效更正公斤": clean_number(effective_total),
        "未采信公斤": clean_number(not_adopted_weight),
        "迟报未采用公斤": clean_number(late_weight),
        "差异公斤": clean_number(approved_total),
        "采信地块面积亩": clean_number(total_area),
        "计算明细": details,
        "未采信明细": [item for item in details if item["是否采信"] == "否"],
        "待审定更正": [
            {
                "更正单号": row.get("更正单号"),
                "关联采收批次": row.get("关联采收批次"),
                "更正公斤": row.get("更正公斤"),
                "申请人": row.get("申请人", ""),
                "后续办理": row.get("后续办理", "待称重负责人审定"),
            }
            for row in pending_plan
        ],
    }


def refresh_open_annuals(year: str) -> None:
    """年报确认仍在进行时，把已生效更正同步进本轮计算。"""
    for row in open_annuals(year):
        batch_nos = split_refs(row.get("关联采收批次"))
        summary = compute_breakdown(year, batch_nos or None)
        for field in ("总产量公斤", "平均亩产", "主要品种", "采信批次数",
                      "未采信批次数", "已核准更正公斤", "未采信公斤",
                      "迟报未采用公斤", "差异公斤", "计算明细"):
            row[field] = summary[field]
