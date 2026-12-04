"""测试辅助：向隔离内存仓库追加一条模块记录。"""
from __future__ import annotations


def seed_row(module: str, **fields):
    """Append a row to a module, persisting via edit context."""
    from app.store import store
    with store.edit(module):
        rows = store.rows(module)
        nid = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        entry = {"id": nid, "pending": False, "abnormal": False}
        entry.update(fields)
        rows.append(entry)
    return nid
