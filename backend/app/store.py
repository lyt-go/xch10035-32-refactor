"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import copy
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_ROWS
from app.seed_handover import build_seed_handover_state


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )
            # 土检交接等跨记录聚合文档：每个 collection 一个 JSON 文档，
            # 与 modules 表同库，可在同一个 BEGIN IMMEDIATE 事务内一起更新。
            db.execute(
                "CREATE TABLE IF NOT EXISTS json_collections "
                "(name TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )
            db.execute(
                "INSERT OR IGNORE INTO json_collections VALUES (?,?)",
                (
                    "soil_handover",
                    json.dumps(build_seed_handover_state(), ensure_ascii=False),
                ),
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records = self.read(db, module)
            token = self.active.set((db, module, records))
            try:
                yield
                db.execute(
                    "UPDATE modules SET records=? WHERE name=?",
                    (json.dumps(records, ensure_ascii=False), module),
                )
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    @staticmethod
    def write_module(db, module, records):
        """在已有事务连接上写回模块记录（供聚合事务复用同一把写锁）。"""
        db.execute(
            "UPDATE modules SET records=? WHERE name=?",
            (json.dumps(records, ensure_ascii=False), module),
        )

    def read_collection(self, name):
        """读取一个 JSON 聚合文档；不存在时返回 None。"""
        with closing(self.connect()) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS json_collections "
                "(name TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )
            row = db.execute(
                "SELECT payload FROM json_collections WHERE name=?", (name,)
            ).fetchone()
        return json.loads(row[0]) if row else None

    @contextmanager
    def edit_collection(self, name, default=None):
        """对单个 JSON 聚合文档加写锁；yield (db, data)，退出时 upsert。

        调用方可以用 ``Store.read(db, module)`` / ``Store.write_module`` 在同一
        事务内联动修改 modules 表，保证交接回执与原登记、施肥方案同成败。
        """
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS json_collections "
                "(name TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT payload FROM json_collections WHERE name=?", (name,)
            ).fetchone()
            if row:
                data = json.loads(row[0])
            elif default is not None:
                data = copy.deepcopy(default)
            else:
                data = {"handovers": []}
            token = self.active.set((db, f"__collection__:{name}", data))
            try:
                yield db, data
                db.execute(
                    "INSERT INTO json_collections(name,payload) VALUES(?,?) "
                    "ON CONFLICT(name) DO UPDATE SET payload=excluded.payload",
                    (name, json.dumps(data, ensure_ascii=False)),
                )
            finally:
                self.active.reset(token)

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            db, current, records = active
            return records if module == current else self.read(db, module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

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
