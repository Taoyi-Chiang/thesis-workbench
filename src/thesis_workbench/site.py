"""Build the static, offline viewer from project data."""
from __future__ import annotations

import json
from pathlib import Path

from . import filetrack, pool
from .logic import View
from .store import Store, now, strip_front

TEMPLATE = Path(__file__).with_name("viewer.html")


def payload(store: Store, check_disk: bool = True) -> dict:
    v = View(store)
    units = []
    for u in v.units:
        uid = u["id"]
        fws = store.frameworks(uid)
        latest = ""
        if fws:
            latest = strip_front(store.read_framework(uid)["content"])
        units.append({
            **u,
            "late": v.late(u),
            "tags": v.tags(u),
            "blockers": v.blockers(u, all_=True),
            "blocked": bool(v.blockers(u)),
            "evidence": store.list_items(uid, "evidence"),
            "literature": store.list_items(uid, "literature"),
            "files": store.files(uid),
            "fileStatus": filetrack.status(store, uid, check_disk=check_disk),
            "journal": store.journal(uid),
            "frameworks": [{"version": f["version"]} for f in fws],
            "latestFramework": latest,
        })
    p = v.p
    return {
        "built": now(),
        "project": {k: p.get(k) for k in ("title", "titleEn", "owner", "start", "end", "steps", "principles", "pipelines", "production",
                                          "routine", "writingDaysPerWeek", "fixedDays", "revisionDaysPerUnit", "calibration")},
        "overview": v.overview(),
        "quarters": v.Q,
        "burn": v.burn(),
        "units": units,
        "venues": v.venues,
        "tasks": v.tasks,
        "milestones": v.miles,
        "pool": pool.grouped(store, v.units),
        "flows": [store.workflow(w["name"]) for w in store.workflows()],
        "tools": store.toolbox(),
        "log": store.recent_log(300),
    }


def build(store: Store, output: str | None = None, check_disk: bool = True) -> Path:
    data = json.dumps(payload(store, check_disk=check_disk), ensure_ascii=False, default=str).replace("</", "<\\/")
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/", data)
    out = Path(output) if output else store.root / "site" / "index.html"
    if not out.is_absolute():
        out = store.root / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out
