"""产量年报领域服务：按统计年度逐批核对采收与称重更正，确认后生成本轮对账单。

确认年报要同时核对统计年度和关联批次，参与计算的实际重量都能从明细回算；
未采信的更正、未核准的迟报会留在计算明细里继续追踪后续办理。
"""
from __future__ import annotations

from typing import Any

from app.services import annual_basis as basis
from app.services.base import BaseModuleService
from app.store import split_refs, store

STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]


class AnnualOutputService(BaseModuleService):
    MODULE = "annual_output"
    ENTITY = "年报统计"
    OPERATION_TERM = "生成年报"
    LIST_FIELDS = [
        "统计年度", "年报轮次", "总产量公斤", "平均亩产", "主要品种",
        "关联采收批次", "关联核对表", "采信批次数", "未采信批次数",
        "已核准更正公斤", "未采信公斤", "差异公斤", "登记编号", "负责人",
        "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["统计年度", "总产量公斤", "平均亩产"]
    STATUS_ORDER = STATUS_ORDER
    ACTION_RULES = {
        "生成年报": "已确认",
        "提交确认": "待确认",
        "确认年报": "已确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]
    ACTION_HOLD = None

    # ---- 登记：按年度口径自动填统计值 ----
    def _extra_fields(self, values: dict[str, Any]) -> dict[str, Any]:
        year = basis.normalize_year(values.get("统计年度"))
        if not year:
            return {}
        batch_nos = split_refs(values.get("关联采收批次")) or [
            item["采收编号"] for item in basis.compute_breakdown(year)["计算明细"]
        ]
        summary = basis.compute_breakdown(year, batch_nos)
        result: dict[str, Any] = {
            "年报轮次": basis.next_round(year),
            "关联采收批次": "、".join(it["采收编号"] for it in summary["计算明细"]),
            "采信批次数": str(summary["采信批次数"]),
            "未采信批次数": str(summary["未采信批次数"]),
            "已核准更正公斤": str(summary["已核准更正公斤"]),
            "未采信公斤": str(summary["未采信公斤"]),
            "差异公斤": str(summary["差异公斤"]),
            "计算明细": summary["计算明细"],
        }
        for field in ("总产量公斤", "平均亩产", "主要品种"):
            result[field] = summary[field]
        return result

    def _validate_entry(self, values: dict[str, Any]) -> list[str]:
        year = basis.normalize_year(values.get("统计年度"))
        if not year:
            return ["统计年度必须是四位年份"]
        errors: list[str] = []
        for batch_no in split_refs(values.get("关联采收批次")):
            harvest = basis.find_harvest(batch_no)
            if harvest is None:
                errors.append(f"关联批次 {batch_no} 不存在")
            elif basis.harvest_year(harvest) != year:
                errors.append(
                    f"关联批次 {batch_no} 实际采收日 {basis.harvest_date(harvest)} "
                    f"不属于统计年度 {year}")
        sheet_no = str(values.get("关联核对表") or "").strip()
        if sheet_no:
            sheet = store.find_by_field("yield_reconciliation", "登记编号", sheet_no)
            if sheet is None:
                errors.append(f"核对表 {sheet_no} 不存在")
            elif basis.normalize_year(sheet.get("统计年度")) != year:
                errors.append(f"核对表 {sheet_no} 不属于统计年度 {year}")
        return errors

    # ---- 确认：同时核对统计年度和关联批次 ----
    def _validate_action(self, entry: dict[str, Any], action: str) -> str | None:
        if action not in ("确认年报", "生成年报", "提交确认"):
            return None
        year = basis.normalize_year(entry.get("统计年度"))
        if not year:
            return "统计年度必须是四位年份，无法确认"
        batch_nos = split_refs(entry.get("关联采收批次"))
        if not batch_nos:
            return "年报没有关联采收批次，无法逐批核对"
        for batch_no in batch_nos:
            harvest = basis.find_harvest(batch_no)
            if harvest is None:
                return f"关联批次 {batch_no} 不存在"
            if basis.harvest_year(harvest) != year:
                return (
                    f"关联批次 {batch_no} 实际采收日 {basis.harvest_date(harvest)} "
                    f"不属于统计年度 {year}，不能参与确认")
            sheet_no = str(entry.get("关联核对表") or "").strip()
            if sheet_no and basis.normalize_year(entry.get("统计年度")) != year:
                return f"核对表 {sheet_no} 与统计年度 {year} 不一致"
        return None

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        error = self._validate_action(entry, action)
        if error:
            return None, error

        if action in ("确认年报", "生成年报"):
            return self._confirm(entry)

        entry["status"] = target
        entry["pending"] = target in ("待确认",)
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        if action == "提交确认":
            entry["登记时间"] = basis.now_iso()
        return entry, f"{self.ENTITY}已{action}"

    def _confirm(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        year = basis.normalize_year(entry.get("统计年度"))
        batch_nos = split_refs(entry.get("关联采收批次"))
        if not batch_nos:
            batch_nos = [
                item["采收编号"] for item in basis.compute_breakdown(year)["计算明细"]
            ]
        summary = basis.compute_breakdown(year, batch_nos)
        for field in ("总产量公斤", "平均亩产", "主要品种", "采信批次数", "未采信批次数",
                      "已核准更正公斤", "未采信公斤", "差异公斤", "计算明细"):
            entry[field] = summary[field]
        entry["关联采收批次"] = "、".join(
            item["采收编号"] for item in summary["计算明细"])

        round_no = str(entry.get("年报轮次") or "").strip() or basis.next_round(year)
        entry["年报轮次"] = round_no
        entry["登记编号"] = f"ANNU-{year}-R{round_no}"
        entry["生效版本"] = "V1.0"
        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["确认时间"] = basis.now_iso()

        created = self._supplement_unadopted(entry, year, batch_nos)
        message = (
            f"年报 {entry.get('登记编号')} 已确认：{year} 年度采用 "
            f"{entry.get('总产量公斤')} 公斤，采信 {entry.get('采信批次数')} 批，"
            f"未采信 {entry.get('未采信批次数')} 批")
        if created:
            message += "；未进入本轮的已核准更正按原单生成补刊：" + "、".join(created)
        else:
            message += "；未采信部分保留后续办理"
        return entry, message

    def _supplement_unadopted(self, entry: dict[str, Any], year: str,
                              batch_nos: list[str]) -> list[str]:
        """本轮已办结：凡已核准但未进入本轮的更正，按原单生成补刊。"""
        created: list[str] = []
        for correction in store.rows("weight_correction"):
            if basis.normalize_year(correction.get("统计年度")) != year:
                continue
            if correction.get("status") != "已核准":
                continue
            if str(correction.get("关联采收批次")) not in batch_nos:
                continue
            if str(correction.get("是否本轮采用", "")) == "是":
                continue
            if correction.get("补刊编号"):
                continue
            correction["是否本轮采用"] = "否"
            number = self._supplement_for(correction, year)
            correction["补刊编号"] = number
            correction["后续办理"] = (
                f"本轮年报已按原称重办结，按原单 {correction.get('关联采收批次')} "
                f"生成补刊 {number}，结算 {correction.get('更正公斤')} 公斤")
            created.append(number)
        return created

    def _supplement_for(self, correction: dict[str, Any], year: str) -> str:
        rows = store.rows("yield_supplement")
        existing = next(
            (row for row in rows
             if str(row.get("关联更正单", "")) == str(correction.get("更正单号"))
             and row.get("status") != "已撤回"),
            None,
        )
        if existing is not None:
            return str(existing.get("补刊编号"))
        used = {
            int(str(row.get("补刊编号", "")).rsplit("-", 1)[-1])
            for row in rows
            if str(row.get("补刊编号", "")).startswith(f"SUPP-{year}-")
            and str(row.get("补刊编号", "")).rsplit("-", 1)[-1].isdigit()
        }
        number = f"SUPP-{year}-{max(used, default=0) + 1:03d}"
        rows.append({
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "统计年度": year,
            "补刊编号": number,
            "关联更正单": str(correction.get("更正单号")),
            "原单号": str(correction.get("关联采收批次")),
            "关联采收批次": str(correction.get("关联采收批次")),
            "结算公斤": str(correction.get("更正公斤")),
            "登记编号": number,
            "负责人": "统计员-赵磊",
            "生效版本": "V1.0",
            "备注说明": (
                f"按原单 {correction.get('关联采收批次')} 的更正 "
                f"{correction.get('更正单号')} 补结算 {correction.get('更正公斤')} 公斤"),
            "登记时间": basis.now_iso(),
            "status": "待结算",
            "pending": True,
            "abnormal": False,
        })
        return number

    # ---- 对账与计算 ----
    def statement(self, year: str) -> dict[str, Any] | None:
        year = basis.normalize_year(year)
        if not year:
            return None
        return basis.statement(year)

    def compute_summary(self, year: str) -> dict[str, Any]:
        return basis.compute_breakdown(str(year))
