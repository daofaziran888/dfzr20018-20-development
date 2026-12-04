"""称重更正单：由经办人按产量差异核对表指认原称重后提交，称重负责人审定。

状态的每一步都落在单号上：提交生成 CORR-{年度}-{序号}，核准后才可能进入
年报；重复投同一笔更正返回原单，不会重复计入。
"""
from __future__ import annotations

from typing import Any

from app.services import annual_basis as basis
from app.services.base import BaseModuleService
from app.store import split_refs, store


class WeightCorrectionService(BaseModuleService):
    MODULE = "weight_correction"
    ENTITY = "称重更正单"
    OPERATION_TERM = "提交更正"
    LIST_FIELDS = [
        "统计年度", "更正单号", "关联核对表", "关联采收批次", "采收日期",
        "地块编号", "原称重公斤", "更正公斤", "更正后公斤", "申请人",
        "审定人", "是否本轮采用", "补刊编号", "后续办理", "登记编号",
        "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联采收批次", "更正公斤"]
    STATUS_ORDER = ["待审定", "已核准", "未采信", "已撤回"]
    ACTION_RULES = {
        "提交更正": "待审定",
        "审定核准": "已核准",
        "审定驳回": "未采信",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["审定驳回", "撤回记录"]
    ACTION_HOLD = None

    # ---- 登记：从采收编号发起更正请求 ----
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        with store.edit(self.MODULE):
            return self._submit(values)

    def _submit(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing

        batch_no = str(values.get("关联采收批次")).strip()
        harvest = basis.find_harvest(batch_no)
        if harvest is None:
            return None, [f"采收批次 {batch_no} 不存在"]
        year = basis.harvest_year(harvest)
        if not year:
            return None, [f"采收批次 {batch_no} 缺少有效采收日期，无法归属统计年度"]
        requested_year = basis.normalize_year(values.get("统计年度"))
        if requested_year and requested_year != year:
            return None, [
                f"采收批次 {batch_no} 实际采收日 {basis.harvest_date(harvest)} "
                f"归属于 {year} 年度，不能在 {requested_year} 年度更正"
            ]

        delta = basis.to_number(values.get("更正公斤"), None)
        if delta is None:
            return None, ["更正公斤必须是数字"]
        if delta == 0:
            return None, ["更正公斤不能为 0"]
        original = basis.to_number(harvest.get("鲜重公斤"))
        stated_original = basis.to_number(values.get("原称重公斤"), None)
        if stated_original is not None and stated_original != original:
            return None, [
                f"表中原称重 {basis.number_text(stated_original)} 公斤与采收批次 "
                f"{batch_no} 的原称重 {basis.number_text(original)} 公斤不一致"
            ]
        after = original + delta
        if after < 0:
            return None, ["更正后公斤不能为负数"]

        sheet_no = str(values.get("关联核对表") or "").strip()
        if sheet_no:
            sheet = store.find_by_field("yield_reconciliation", "登记编号", sheet_no)
            if sheet is None:
                return None, [f"核对表 {sheet_no} 不存在"]
            if basis.normalize_year(sheet.get("统计年度")) != year:
                return None, [
                    f"核对表 {sheet_no} 属于 {sheet.get('统计年度')} 年度，"
                    f"与采收批次归属年度 {year} 不一致"
                ]
            if batch_no not in split_refs(sheet.get("关联采收批次")):
                return None, [f"采收批次 {batch_no} 不在核对表 {sheet_no} 的年度范围内"]
        else:
            # 未指定核对表时，按年度取一张；年度内没有则即时生成。
            from app.services.yield_reconciliation import yield_reconciliation_service
            sheet = yield_reconciliation_service.ensure_sheet(year)
            sheet_no = str(sheet.get("登记编号"))

        # 重复投同一笔更正：返回原单，不新增、不重复计入。
        duplicate = self._find_duplicate(batch_no, original, delta)
        if duplicate is not None:
            duplicate = dict(duplicate)
            duplicate["重复提交"] = True
            return duplicate, []

        rows = store.rows(self.MODULE)
        entry = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "统计年度": year,
            "更正单号": self._next_number(year, rows),
            "关联核对表": sheet_no,
            "关联采收批次": batch_no,
            "采收日期": basis.harvest_date(harvest),
            "地块编号": str(harvest.get("关联地块", "")),
            "原称重公斤": basis.number_text(original),
            "更正公斤": basis.number_text(delta),
            "更正后公斤": basis.number_text(after),
            "申请人": str(values.get("申请人") or "经办人").strip(),
            "审定人": "",
            "是否本轮采用": "",
            "补刊编号": "",
            "后续办理": "待称重负责人审定",
            "登记编号": "",
            "负责人": str(values.get("负责人") or "称重负责人-周成").strip(),
            "生效版本": "V1.0",
            "备注说明": str(values.get("备注说明") or "").strip(),
            "登记时间": basis.now_iso(),
            "status": "待审定",
            "pending": True,
            "abnormal": False,
        }
        entry["登记编号"] = entry["更正单号"]
        rows.append(entry)
        return entry, []

    def _find_duplicate(self, batch_no: str, original: float, delta: float) -> dict[str, Any] | None:
        for row in store.rows(self.MODULE):
            if row.get("status") == "已撤回":
                continue
            if str(row.get("关联采收批次", "")) != batch_no:
                continue
            if basis.to_number(row.get("原称重公斤")) != original:
                continue
            if basis.to_number(row.get("更正公斤")) != delta:
                continue
            return row
        return None

    @staticmethod
    def _next_number(year: str, rows: list[dict[str, Any]]) -> str:
        used = {
            int(str(row.get("更正单号", "")).rsplit("-", 1)[-1])
            for row in rows
            if str(row.get("更正单号", "")).startswith(f"CORR-{year}-")
            and str(row.get("更正单号", "")).rsplit("-", 1)[-1].isdigit()
        }
        sequence = max(used, default=0) + 1
        return f"CORR-{year}-{sequence:03d}"

    # ---- 动作：审定核准 / 驳回 / 撤回 ----
    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE, "annual_output", "yield_supplement"):
            return self._run_action(entry_id, action)

    def _validate_action(self, entry: dict[str, Any], action: str) -> str | None:
        status = entry.get("status")
        if action == "审定核准":
            if status != "待审定":
                return f"更正单 {entry.get('更正单号')} 状态为 {status}，只有待审定更正可以核准"
        elif action == "审定驳回":
            if status != "待审定":
                return f"更正单 {entry.get('更正单号')} 状态为 {status}，只有待审定更正可以驳回"
        elif action == "撤回记录":
            if status == "已撤回":
                return f"更正单 {entry.get('更正单号')} 已撤回"
        elif action == "提交更正":
            return "提交更正请在采收记录中按核对表发起"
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

        if action == "审定核准":
            return self._approve(entry)
        if action == "审定驳回":
            entry["status"] = "未采信"
            entry["pending"] = False
            entry["abnormal"] = True
            entry["是否本轮采用"] = "否"
            entry["审定人"] = str(entry.get("审定人") or "称重负责人-周成")
            entry["后续办理"] = "未采信更正，保留原称重；如仍有异议可凭原单复核"
            entry["审定时间"] = basis.now_iso()
            return entry, f"称重更正单已审定驳回（{entry.get('更正单号')} 未采信）"

        entry["status"] = "已撤回"
        entry["pending"] = False
        entry["abnormal"] = True
        entry["是否本轮采用"] = "否"
        entry["后续办理"] = "更正已撤回，按原称重采用"
        return entry, "称重更正单已撤回"

    def _approve(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        year = basis.normalize_year(entry.get("统计年度"))
        if not year:
            return None, "更正单缺少有效统计年度，无法审定"
        target = basis.correction_target(entry)
        entry["status"] = "已核准"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["审定人"] = str(entry.get("审定人") or "称重负责人-周成")
        entry["审定时间"] = basis.now_iso()

        if target.get("阶段") == "年报办理中":
            entry["是否本轮采用"] = "是"
            entry["后续办理"] = "年报确认仍在进行，本次更正计入本轮"
            basis.refresh_open_annuals(year)
            return entry, (
                f"更正单 {entry.get('更正单号')} 已核准，年报确认仍在进行，"
                f"本轮按 {entry.get('更正后公斤')} 公斤采用")

        entry["是否本轮采用"] = "否"
        supplement = self._create_supplement(entry, year)
        entry["补刊编号"] = supplement.get("补刊编号")
        entry["后续办理"] = (
            f"本轮年报已办结，按原单 {entry.get('更正单号')} "
            f"生成补刊 {supplement.get('补刊编号')} 结算 {entry.get('更正公斤')} 公斤")
        return entry, (
            f"更正单 {entry.get('更正单号')} 已核准，本轮正式轮仍按 "
            f"{entry.get('原称重公斤')} 公斤；补刊 {supplement.get('补刊编号')} "
            f"可结算 {entry.get('更正公斤')} 公斤")

        if target.get("阶段") == "年报办理中":
            entry["是否本轮采用"] = "是"
            entry["后续办理"] = "年报确认仍在进行，本次更正计入本轮"
            basis.refresh_open_annuals(year)
            return entry, (
                f"更正单 {entry.get('更正单号')} 已核准，年报确认仍在进行，"
                f"本轮按 {entry.get('更正后公斤')} 公斤采用")

        entry["是否本轮采用"] = "否"
        supplement = self._create_supplement(entry, year)
        entry["补刊编号"] = supplement.get("补刊编号")
        entry["后续办理"] = (
            f"本轮年报已办结，按原单 {entry.get('更正单号')} "
            f"生成补刊 {supplement.get('补刊编号')} 结算 {entry.get('更正公斤')} 公斤")
        return entry, (
            f"更正单 {entry.get('更正单号')} 已核准，本轮正式轮仍按 "
            f"{entry.get('原称重公斤')} 公斤；补刊 {supplement.get('补刊编号')} "
            f"可结算 {entry.get('更正公斤')} 公斤")

    def _create_supplement(self, correction: dict[str, Any], year: str) -> dict[str, Any]:
        rows = store.rows("yield_supplement")
        existing = next(
            (row for row in rows
             if str(row.get("关联更正单", "")) == str(correction.get("更正单号"))
             and row.get("status") != "已撤回"),
            None,
        )
        if existing is not None:
            return existing
        used = {
            int(str(row.get("补刊编号", "")).rsplit("-", 1)[-1])
            for row in rows
            if str(row.get("补刊编号", "")).startswith(f"SUPP-{year}-")
            and str(row.get("补刊编号", "")).rsplit("-", 1)[-1].isdigit()
        }
        sequence = max(used, default=0) + 1
        number = f"SUPP-{year}-{sequence:03d}"
        entry = {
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
                f"{correction.get('更正单号')} 补结算 {correction.get('更正公斤')} 公斤"
            ),
            "登记时间": basis.now_iso(),
            "status": "待结算",
            "pending": True,
            "abnormal": False,
        }
        rows.append(entry)
        return entry


weight_correction_service = WeightCorrectionService()
