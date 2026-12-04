"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。

支持跨模块关联查询 /api/cross/{source}/{source_id}/{target}。
"""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult
from app.services import service_for
from app.store import store
from app.chain import trace_full_chain, check_all_chains

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


def _filter_values(service, request: Request) -> dict[str, str]:
    return {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }


def _csv_rows(service, items: list[dict[str, Any]]) -> str:
    output = io.StringIO()
    output.write("﻿")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return output.getvalue()



@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = _filter_values(service, request)
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    snapshot: str | None = Query(default=None),
    download: bool = Query(default=True),
) -> Any:
    """\u5bfc\u51fa\u6e05\u5355\uff1b\u540c\u4e00\u6b21\u5bfc\u51fa\u53ef\u7528 snapshot \u6216 --download=false \u91cd\u65b0\u53d6\u5f97\u76f8\u540c\u5185\u5bb9\u3002"""
    service = require_service(module)
    filters = _filter_values(service, request)
    filters_text = "&".join(f"{key}={value}" for key, value in sorted(filters.items()))

    if snapshot:
        saved = store.load_export(snapshot)
        if saved is None or saved["module"] != module:
            raise HTTPException(status_code=404, detail=f"\u5bfc\u51fa\u5feb\u7167 {snapshot} \u4e0d\u5b58\u5728")
        content = saved["content"]
        snapshot_id = saved["snapshot"]
    else:
        items, _ = service.list_entries(
            filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
        content = _csv_rows(service, items)
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
        snapshot_id = f"{module}-{digest}"
        existing = store.load_export(snapshot_id)
        if existing is None:
            store.save_export(snapshot_id, module, filters_text, content,
                              datetime.now().isoformat(timespec="seconds"))

    if not download:
        return {
            "ok": True,
            "module": module,
            "snapshot": snapshot_id,
            "filters": filters_text,
            "content": content,
        }
    headers = {
        "Content-Disposition": f'attachment; filename="{module}-{snapshot_id}.csv"',
        "X-Export-Snapshot": snapshot_id,
    }
    return StreamingResponse(
        iter([content]), media_type="text/csv; charset=utf-8", headers=headers,
    )


@router.get("/annual_output/{entry_id}/statement")
def annual_statement(entry_id: int) -> dict[str, Any]:
    """年报对账单：本轮采用多少、差额去哪张补刊结算。"""
    service = require_service("annual_output")
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"年报 {entry_id} 不存在或已归档")
    year = str(entry.get("统计年度") or "").strip()
    statement = service.statement(year)
    if statement is None:
        raise HTTPException(status_code=400, detail=f"年报 {entry_id} 统计年度无效")
    statement["entry_id"] = entry_id
    return statement


@router.get("/annual_output/statement")
def annual_statement_by_year(year: str = Query(...)) -> dict[str, Any]:
    """按统计年度对账，不必先取某一条年报。"""
    service = require_service("annual_output")
    statement = service.statement(year)
    if statement is None:
        raise HTTPException(status_code=400, detail=f"统计年度 {year} 无效")
    return statement


@router.get("/harvest/{entry_id}/correction")
def harvest_correction(entry_id: str) -> dict[str, Any]:
    """采收编号 → 原称重、更正单号、补刊与后续办理。"""
    service = require_service("harvest")
    detail = service.correction(entry_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"采收批次 {entry_id} 不存在或已归档")
    return detail


@router.post("/harvest/{entry_id}/correction", response_model=ActionResult)
def submit_harvest_correction(entry_id: str, payload: EntryPayload) -> ActionResult:
    """经办人按核对表指认原称重，从采收记录提交称重更正。"""
    service = require_service("harvest")
    entry, message = service.submit_correction(entry_id, payload.values)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.get("/harvest/weights")
def harvest_weights(year: str = Query(...)) -> dict[str, Any]:
    """统计年度内逐批称重依据，供年报确认与合作社对账。"""
    service = require_service("harvest")
    result = service.yearly_weights(year)
    if result is None:
        raise HTTPException(status_code=400, detail=f"统计年度 {year} 无效")
    return result


@router.get("/yield_reconciliation/{entry_id}/detail")
def reconciliation_detail(entry_id: int) -> dict[str, Any]:
    """核对表逐批明细与更正/补刊轨迹。"""
    service = require_service("yield_reconciliation")
    detail = service.detail(entry_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"核对表 {entry_id} 不存在或已归档")
    return detail


@router.get("/cross/{source_module}/{source_id}/{target_module}")
def cross_module_query(
    source_module: str,
    source_id: int,
    target_module: str,
    link_field: str = Query(default="关联地块"),
) -> dict[str, Any]:
    """跨模块关联查询：查询 target_module 中引用 source_module 中 source_id 的记录。

    例如: GET /api/cross/plot/1/harvest?link_field=关联地块
    返回地块 1 关联的所有采收记录。
    """
    target_service = service_for(target_module)
    if target_service is None:
        raise HTTPException(status_code=404, detail=f"未知目标模块：{target_module}")
    items = store.query_cross_module(source_module, source_id, target_module, link_field)
    source_entry = store.find(source_module, source_id)
    return {
        "source": {"module": source_module, "id": source_id, "entry": source_entry},
        "target_module": target_module,
        "link_field": link_field,
        "items": items,
        "count": len(items),
    }


@router.get("/refs/{module}")
def module_references(module: str) -> dict[str, Any]:
    """查看指定模块的跨模块引用关系。

    返回：该模块引用了哪些模块，以及哪些模块引用了该模块。
    """
    service = require_service(module)
    refs_out = store.get_cross_ref_targets(module)
    refs_in = store.get_referencing_modules(module)
    return {
        "module": module,
        "entity": service.ENTITY,
        "references_out": {field: target for field, target in refs_out.items()},
        "referenced_by": [{"module": m, "via_field": f} for m, f in refs_in],
    }


@router.get("/trace/{module}/{entry_id}")
def trace_entry_chain(module: str, entry_id: int) -> dict[str, Any]:
    """全程链路追踪：从任意模块的记录出发，向上追溯所有上游依赖，向下查找所有下游引用。

    例如: GET /api/trace/harvest/1 可看到采收批次1的完整上下游链路。
    """
    require_service(module)
    result = trace_full_chain(module, entry_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.get("/chains/check")
def check_chains() -> dict[str, Any]:
    """全链路完整性校验：检查所有三条业务链路的跨模块引用是否都有效。

    返回每个品种的链路状态、缺失项和汇总信息。
    """
    return check_all_chains()


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"{service.ENTITY} {entry_id} 不存在或已归档")
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, errors = service.create_entry(payload.values)
    if errors:
        return ActionResult(ok=False, message=f"登记未通过：{'；'.join(errors)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    entry, message = service.run_action(entry_id, payload.action.strip())
    return ActionResult(ok=entry is not None, message=message, entry=entry)
