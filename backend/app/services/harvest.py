"""采收记录领域服务：校验地块已确认后才允许采收，校验种源存在。

经办人可以按产量差异核对表指认原称重，从采收编号直接提交称重更正请求；
更正单独立编号、独立审定，重复投递不改两次。
"""
from __future__ import annotations

from typing import Any

from app.services import annual_basis as basis
from app.services.base import BaseModuleService
from app.store import store


class HarvestService(BaseModuleService):
    MODULE = "harvest"
    ENTITY = "采收批次"
    OPERATION_TERM = "登记采收"
    LIST_FIELDS = ["采收日期", "采收部位", "鲜重公斤", "采收方法", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["采收日期", "采收部位", "鲜重公斤"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记采收": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    ACTION_HOLD = None

    def _validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors = []
        # 校验关联地块存在且为已确认状态
        plot_id = values.get("关联地块")
        if plot_id:
            plot = store.find_by_field("plot", "登记编号", plot_id)
            if plot is None:
                errors.append(f"地块编号 {plot_id} 不存在")
            elif plot.get("status") != "已确认":
                errors.append(f"地块 {plot_id} 状态为 {plot.get('status')}，需先确认地块")
        # 迟报以实际采收日归年并保留所属地块，登记时间用于识别跨年迟报
        year = basis.harvest_year(values)
        if values.get("采收日期") and not year:
            errors.append("采收日期无法识别统计年度")
        return errors

    def _extra_fields(self, values: dict[str, Any]) -> dict[str, Any]:
        stamp = values.get("登记时间") or basis.now_iso()
        return {"登记时间": stamptext(stamp), "归属年度": basis.harvest_year(values) or ""}

    def _validate_action(self, entry: dict[str, Any], action: str) -> str | None:
        if action in ("登记采收", "提交确认"):
            plot_id = entry.get("关联地块")
            if plot_id:
                plot = store.find_by_field("plot", "登记编号", plot_id)
                if plot and plot.get("status") != "已确认":
                    return f"地块 {plot_id} 状态为 {plot.get('status')}，无法{action}"
        return None

    # ---- 年报核对视图：采收编号 → 原称重与更正/补刊 ----
    def yearly_weights(self, year: str) -> dict[str, Any] | None:
        normalized = basis.normalize_year(year)
        if not normalized:
            return None
        summary = basis.compute_breakdown(normalized)
        rows = []
        for item in summary["计算明细"]:
            batch_no = item["采收编号"]
            corrections = basis.corrections_for(batch_no, year=normalized, include_withdrawn=True)
            supplements = [
                row for row in store.rows("yield_supplement")
                if str(row.get("关联采收批次", "")) == batch_no
                and row.get("status") != "已撤回"
            ]
            rows.append({
                **item,
                "更正": [
                    {
                        "更正单号": row.get("更正单号"),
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
                    {"补刊编号": row.get("补刊编号"), "结算公斤": row.get("结算公斤"),
                     "状态": row.get("status")}
                    for row in supplements
                ],
            })
        return {
            "统计年度": normalized,
            "总产量公斤": summary["总产量公斤"],
            "采信批次数": summary["采信批次数"],
            "未采信批次数": summary["未采信批次数"],
            "差异公斤": summary["差异公斤"],
            "批次": rows,
        }

    def correction(self, entry_id: int) -> dict[str, Any] | None:
        """按采收编号（或记录 id）取该批次的称重依据与更正轨迹。"""
        entry = self.get_entry(entry_id) or store.find_by_field(
            "harvest", "登记编号", str(entry_id))
        if entry is None:
            return None
        batch_no = str(entry.get("登记编号") or "")
        year = basis.harvest_year(entry) or ""
        sheet = next(
            (row for row in store.rows("yield_reconciliation")
             if basis.normalize_year(row.get("统计年度")) == year
             and row.get("status") != "已撤回"),
            None,
        )
        return {
            "entry": entry,
            "采收编号": batch_no,
            "采收日期": basis.harvest_date(entry),
            "原称重公斤": basis.clean_number(basis.to_number(entry.get("鲜重公斤"))),
            "统计年度": year,
            "核对表编号": (sheet or {}).get("核对表编号", ""),
            "地块编号": str(entry.get("关联地块", "")),
            "迟报标记": "是" if basis.is_late_report(entry) else "否",
            "称重审定状态": "已审定" if basis.batch_is_adopted(entry) else "待审定",
            "更正": [
                {
                    "更正单号": row.get("更正单号"),
                    "更正公斤": row.get("更正公斤"),
                    "更正后公斤": row.get("更正后公斤"),
                    "状态": row.get("status"),
                    "是否本轮采用": row.get("是否本轮采用", ""),
                    "补刊编号": row.get("补刊编号", ""),
                }
                for row in basis.corrections_for(batch_no, year=year or None,
                                                 include_withdrawn=True)
            ],
        }

    def submit_correction(self, entry_id: int,
                          values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """以采收记录为入口提交称重更正，交给更正单独立编号办理。"""
        entry = self.get_entry(entry_id) or store.find_by_field(
            "harvest", "登记编号", str(entry_id))
        if entry is None:
            return None, f"采收批次 {entry_id} 不存在或已归档"
        payload = dict(values or {})
        payload["关联采收批次"] = entry.get("登记编号")
        payload.setdefault("原称重公斤", entry.get("鲜重公斤"))
        from app.services.weight_correction import weight_correction_service
        correction, errors = weight_correction_service.create_entry(payload)
        if errors:
            return None, "；".join(errors)
        if correction.get("重复提交"):
            return correction, (
                f"该更正已提交过，沿用原单 {correction.get('更正单号')}，未重复计入；"
                f"当前状态 {correction.get('status')}")
        return correction, (
            f"更正单 {correction.get('更正单号')} 已提交，待称重负责人审定；"
            f"原称重 {correction.get('原称重公斤')} 公斤，本次更正 "
            f"{correction.get('更正公斤')} 公斤"
        )


def stamptext(value: Any) -> str:
    return str(value or "").strip()
