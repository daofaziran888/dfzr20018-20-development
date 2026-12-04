"""产量差异核对表：按统计年度和采收编号给出逐批称重依据，供合作社发起更正。

核对表本身是只读依据，冻结一次导出内容；更正由核对表指认的采收批次进入
weight_correction 办理。
"""
from __future__ import annotations

from typing import Any

from app.services import annual_basis as basis
from app.services.base import BaseModuleService
from app.store import split_refs, store


class YieldReconciliationService(BaseModuleService):
    MODULE = "yield_reconciliation"
    ENTITY = "产量差异核对表"
    OPERATION_TERM = "生成核对表"
    LIST_FIELDS = [
        "统计年度", "核对表编号", "关联采收批次", "关联地块",
        "采收公斤合计", "更正合计公斤", "采用公斤合计", "未采信公斤",
        "差异公斤", "采信批次数", "未采信批次数", "导出次数", "登记编号",
        "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["统计年度"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"生成核对表": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    ACTION_HOLD = None

    def _extra_fields(self, values: dict[str, Any]) -> dict[str, Any]:
        return {"导出次数": "0"}

    def _validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors = []
        year = basis.normalize_year(values.get("统计年度"))
        if not year:
            errors.append("统计年度必须是四位年份")
            return errors
        batch_nos = split_refs(values.get("关联采收批次"))
        for batch_no in batch_nos:
            harvest = basis.find_harvest(batch_no)
            if harvest is None:
                errors.append(f"采收批次 {batch_no} 不存在")
            elif basis.harvest_year(harvest) != year:
                errors.append(
                    f"采收批次 {batch_no} 实际采收日 {basis.harvest_date(harvest)} "
                    f"不属于统计年度 {year}")
        plot_nos = split_refs(values.get("关联地块"))
        for plot_no in plot_nos:
            if store.find_by_field("plot", "登记编号", plot_no) is None:
                errors.append(f"地块 {plot_no} 不存在")
        return errors

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        if filters and filters.get("统计年度"):
            year = str(filters["统计年度"]).strip()
            if not self._has_year_sheet(year):
                self.ensure_sheet(year)
        return super().list_entries(filters=filters, keyword=keyword, status=status,
                                    page=page, size=size)

    def _has_year_sheet(self, year: str) -> bool:
        return any(
            basis.normalize_year(row.get("统计年度")) == year
            for row in store.rows(self.MODULE)
            if row.get("status") != "已撤回"
        )

    def ensure_sheet(self, year: str) -> dict[str, Any]:
        """按年度取得核对表；没有就按当前口径生成一张。"""
        with store.edit(self.MODULE):
            existing = next(
                (row for row in store.rows(self.MODULE)
                 if basis.normalize_year(row.get("统计年度")) == year
                 and row.get("status") != "已撤回"),
                None,
            )
            if existing is not None:
                return existing
            summary = basis.compute_breakdown(year)
            rows = store.rows(self.MODULE)
            detail = summary["计算明细"]
            batches = [item["采收编号"] for item in detail]
            plots = sorted({str(item["地块编号"]) for item in detail if item["地块编号"]})
            entry = {
                "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
                "统计年度": year,
                "核对表编号": f"RECON-{year}-01",
                "关联采收批次": "、".join(batches),
                "关联地块": "、".join(plots),
                "采收公斤合计": basis.number_text(
                    sum(basis.to_number(item["原称重公斤"]) for item in detail)),
                "更正合计公斤": str(summary["已核准更正公斤"]),
                "采用公斤合计": str(summary["总产量公斤"]),
                "未采信公斤": str(summary["未采信公斤"]),
                "差异公斤": str(summary["差异公斤"]),
                "采信批次数": str(summary["采信批次数"]),
                "未采信批次数": str(summary["未采信批次数"]),
                "导出次数": "0",
                "登记编号": f"RECON-{year}-01",
                "负责人": "统计员-赵磊",
                "生效版本": "V1.0",
                "备注说明": f"{year} 年度逐批称重依据，导出后内容固定",
                "status": "已确认",
                "pending": False,
                "abnormal": False,
                "生成时间": basis.now_iso(),
            }
            rows.append(entry)
            return entry

    def _validate_action(self, entry: dict[str, Any], action: str) -> str | None:
        year = basis.normalize_year(entry.get("统计年度"))
        if action == "生成核对表" and not year:
            return "统计年度必须是四位年份"
        return None

    def detail(self, entry_id: int) -> dict[str, Any] | None:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        year = basis.normalize_year(entry.get("统计年度"))
        batch_nos = split_refs(entry.get("关联采收批次"))
        breakdown = basis.compute_breakdown(year, batch_nos or None) if year else {}
        return {
            "entry": entry,
            "统计年度": year,
            "批次明细": breakdown.get("计算明细", []),
            "未采信明细": breakdown.get("未采信明细", []),
            "待审定更正": breakdown.get("待审定更正", []),
            "更正": [
                row for row in store.rows("weight_correction")
                if basis.normalize_year(row.get("统计年度")) == year
                and row.get("status") != "已撤回"
            ],
            "补刊": [
                row for row in store.rows("yield_supplement")
                if basis.normalize_year(row.get("统计年度")) == year
                and row.get("status") != "已撤回"
            ],
            "可回算": True,
        }

    def note_export(self, entry: dict[str, Any]) -> None:
        """每次导出读取同一份内容，只累计导出次数。"""
        entry["导出次数"] = str(int(basis.to_number(entry.get("导出次数"), 0)) + 1)

    def record_export_guard(self, entry_id: int) -> None:
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is not None:
                self.note_export(entry)


yield_reconciliation_service = YieldReconciliationService()
