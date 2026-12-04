"""Durable module records; a write transaction holds its snapshot through validation.

Provides cross-module reference checking for data integrity across the 18 business modules.
"""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any

from app.seed import SEED_ROWS

# 关联批次字段允许一次登记多个批次（逗号、顿号、分号分隔）。
_REF_SEPARATORS = re.compile(r"[、,，;；\s]+")


def split_refs(value: Any) -> list[str]:
    if value is None:
        return []
    text = str(value).strip()
    if not text:
        return []
    return [item for item in _REF_SEPARATORS.split(text) if item]

# Cross-module reference integrity map: (source_module, ref_field) -> target_module
_CROSS_REFS: dict[str, dict[str, str]] = {
    "cultivation": {"关联地块": "plot"},
    "pesticide": {"关联地块": "plot"},
    "fertilizer": {"关联地块": "plot"},
    "irrigation": {"关联地块": "plot"},
    "growth": {"关联地块": "plot"},
    "harvest": {"关联地块": "plot", "种源编号": "seed_source"},
    "processing": {"关联采收批次": "harvest"},
    "quality_test": {"关联采收批次": "harvest", "关联加工批次": "processing"},
    "warehouse": {"关联检测报告": "quality_test"},
    "trace_code": {"关联仓储批次": "warehouse", "关联检测报告": "quality_test"},
    "purchase": {"关联仓储批次": "warehouse"},
    "shipment": {"关联订单": "purchase", "关联仓储批次": "warehouse"},
    "return_order": {"关联发运单": "shipment", "关联订单": "purchase"},
    "annual_output": {
        "关联采收批次": "harvest",
        "关联地块": "plot",
        "关联核对表": "yield_reconciliation",
    },
    "yield_reconciliation": {"关联采收批次": "harvest", "关联地块": "plot"},
    "weight_correction": {
        "关联采收批次": "harvest",
        "关联核对表": "yield_reconciliation",
    },
}


class _Transaction:
    """一次写事务：共享连接、模块快照与回写集合。"""

    def __init__(self, db, records):
        self.db = db
        self.records = records
        self.dirty: set[str] = set(records)

    def load(self, modules):
        for name in modules:
            if name not in self.records:
                self.records[name] = Store.read(self.db, name)
            self.dirty.add(name)

    def flush(self):
        for name in self.dirty:
            self.db.execute(
                "UPDATE modules SET records=? WHERE name=?",
                (json.dumps(self.records[name], ensure_ascii=False), name),
            )


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 事务内可同时改写多个模块，快照以模块名为键保存。
        # 嵌套调用（服务之间互调）复用同一连接，避免 SQLite 重入锁。
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS exports "
                "(snapshot TEXT PRIMARY KEY, module TEXT NOT NULL, filters TEXT NOT NULL, "
                "created TEXT NOT NULL, content TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, *modules):
        """在同一个写事务里读取并回写若干模块，供跨模块状态流转使用。

        事务内再调用 edit 时沿用外层连接与快照，新增模块并入回写集合，
        由最外层退出时统一落库。
        """
        modules = tuple(dict.fromkeys(modules))
        outer = self.active.get()
        if outer is not None:
            outer.load(modules)
            yield outer.records
            return

        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records: dict[str, list[dict[str, Any]]] = {}
            txn = _Transaction(db, records)
            txn.load(modules)
            token = self.active.set(txn)
            try:
                yield records
                txn.flush()
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            if module not in active.records:
                active.load([module])
            return active.records[module]
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def find_by_field(self, module: str, field: str, value: str) -> dict[str, Any] | None:
        """Find a record in a module by a specific field value."""
        rows = self.rows(module)
        for row in rows:
            if str(row.get(field, "")) == str(value):
                return row
        return None

    def validate_cross_ref(self, module: str, values: dict[str, Any]) -> list[str]:
        """Validate that cross-module reference fields point to existing records."""
        errors = []
        refs = _CROSS_REFS.get(module, {})
        for field, target_module in refs.items():
            ref_value = values.get(field)
            if ref_value and isinstance(ref_value, str) and ref_value.strip():
                # 关联批次字段允许同时登记多个登记编号。
                if field.startswith("关联") and target_module in (
                    "harvest", "yield_reconciliation", "weight_correction"
                ):
                    refs_value = split_refs(ref_value)
                else:
                    refs_value = [ref_value]
                for ref in refs_value:
                    target = self.find_by_field(target_module, "登记编号", ref)
                    if target is None:
                        errors.append(
                            f"{field}={ref} 在 {target_module} 模块中不存在")
        return errors

    def get_cross_ref_targets(self, module: str) -> dict[str, str]:
        """Get the cross-reference targets for a given module."""
        return _CROSS_REFS.get(module, {})

    def get_referencing_modules(self, target_module: str) -> list[tuple[str, str]]:
        """Find all modules and fields that reference the given target module."""
        result = []
        for src_module, refs in _CROSS_REFS.items():
            for field, tgt in refs.items():
                if tgt == target_module:
                    result.append((src_module, field))
        return result

    def modules_exist(self, *names: str) -> dict[str, bool]:
        """Check whether each named module has any records."""
        result = {}
        for name in names:
            result[name] = len(self.rows(name)) > 0
        return result

    def query_cross_module(self, source_module: str, source_id: int,
                           target_module: str, link_field: str) -> list[dict[str, Any]]:
        """Query records in target_module that reference the given source entry via link_field.

        For example: find all harvest records that reference a specific plot.
        关联批次类字段可登记多个编号，按拆分后的集合包含关系匹配。
        """
        source_entry = self.find(source_module, source_id)
        if source_entry is None:
            return []
        source_id_value = source_entry.get("登记编号") or str(source_entry.get("id", ""))
        target_rows = self.rows(target_module)
        return [row for row in target_rows
                if source_id_value in split_refs(row.get(link_field, ""))]

    # ---- 导出快照：同一次导出可重复取得相同内容 ----
    def save_export(self, snapshot: str, module: str, filters: str, content: str,
                    created: str) -> None:
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO exports (snapshot, module, filters, created, content) "
                "VALUES (?,?,?,?,?)",
                (snapshot, module, filters, created, content),
            )

    def load_export(self, snapshot: str) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT snapshot, module, filters, created, content FROM exports "
                "WHERE snapshot=?", (snapshot,),
            ).fetchone()
        if row is None:
            return None
        keys = ("snapshot", "module", "filters", "created", "content")
        return dict(zip(keys, row))

    def find_export_by_content(self, module: str, filters: str, content: str) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT snapshot, module, filters, created, content FROM exports "
                "WHERE module=? AND filters=? AND content=? ORDER BY created, snapshot LIMIT 1",
                (module, filters, content),
            ).fetchone()
        if row is None:
            return None
        keys = ("snapshot", "module", "filters", "created", "content")
        return dict(zip(keys, row))

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
