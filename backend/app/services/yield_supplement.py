"""产量补刊：本轮正式轮已按原称重结算后，按原更正单补结算差额。

补刊只能由称重负责人核准、且本轮未采用的更正生成，金额与公斤数取更正单，
不会被重复投递的更正重复生成。
"""
from __future__ import annotations

from typing import Any

from app.services import annual_basis as basis
from app.services.base import BaseModuleService
from app.store import store


class YieldSupplementService(BaseModuleService):
    MODULE = "yield_supplement"
    ENTITY = "产量补刊"
    OPERATION_TERM = "登记补刊"
    LIST_FIELDS = [
        "统计年度", "补刊编号", "关联更正单", "原单号", "关联采收批次",
        "结算公斤", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联更正单", "结算公斤"]
    STATUS_ORDER = ["待结算", "已结算", "已撤回"]
    ACTION_RULES = {"登记补刊": "待结算", "提交确认": "待结算", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
    ACTION_HOLD = None

    def _extra_fields(self, values: dict[str, Any]) -> dict[str, Any]:
        year = basis.normalize_year(values.get("统计年度"))
        return {"补刊编号": values.get("补刊编号") or values.get("登记编号") or "", "统计年度": year or ""}

    def _validate_entry(self, values: dict[str, Any]) -> list[str]:
        correction_no = str(values.get("关联更正单") or "").strip()
        correction = store.find_by_field("weight_correction", "登记编号", correction_no)
        if correction is None:
            return [f"更正单 {correction_no} 不存在"]
        if correction.get("status") != "已核准":
            return [f"更正单 {correction_no} 状态为 {correction.get('status')}，未核准不能补刊"]
        if str(correction.get("是否本轮采用", "")) == "是":
            return [f"更正单 {correction_no} 已进入本轮年报，不需要补刊"]
        if basis.to_number(values.get("结算公斤")) != basis.to_number(correction.get("更正公斤")):
            return [f"结算公斤必须与更正单 {correction_no} 的更正公斤一致"]
        if any(
            str(row.get("关联更正单", "")) == correction_no
            and row.get("status") != "已撤回"
            for row in store.rows(self.MODULE)
        ):
            return [f"更正单 {correction_no} 已生成补刊，不重复登记"]
        return []

    def _validate_action(self, entry: dict[str, Any], action: str) -> str | None:
        if action == "提交确认" and entry.get("status") == "已结算":
            return "补刊已结算"
        return None
