"""Track the files a unit lives in: manuscripts, notebooks, slides, linked folders, and every edit.

Other MCP servers (a Word editor, a Jupyter server) change files; this module records which
file was changed, when, by which tool, and notices files that changed without being recorded.
The workbench server runs on the user's computer, so paths are the user's own paths.

files.yaml keys used here:
    folders:   [{path, patterns, note}]          folders that belong to the unit
    manuscripts / notebooks / slides: [{path, version, note, mtime, size}]
    edits:     [{at, path, tool, summary, mtime, size}]
"""
from __future__ import annotations

import datetime as _dt
import fnmatch
import os
from pathlib import Path, PureWindowsPath

from .store import Store, WorkbenchError, now

DEFAULT_PATTERNS = ["*.docx", "*.doc", "*.ipynb", "*.pptx", "*.tex", "*.md", "*.pdf", "*.xlsx"]
SECTION_BY_EXT = {".ipynb": "notebooks", ".pptx": "slides", ".key": "slides"}
SKIP_PREFIX = ("~$", ".~", "._")


def _norm(p: str) -> str:
    """Comparable form of a path: forward slashes, case-folded (Windows paths are case-insensitive)."""
    return str(p).replace("\\", "/").rstrip("/").casefold()


def _stat(path: str) -> dict:
    try:
        st = os.stat(path)
    except OSError:
        return {"exists": False}
    return {"exists": True, "mtime": _dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "size": st.st_size, "isDir": os.path.isdir(path)}


def _section_for(path: str) -> str:
    return SECTION_BY_EXT.get(PureWindowsPath(path).suffix.lower()) or SECTION_BY_EXT.get(Path(path).suffix.lower()) or "manuscripts"


def _files(store: Store, uid: str) -> dict:
    f = store.read(f"units/{uid}/files.yaml", {}) or {}
    for k in ("manuscripts", "notebooks", "slides", "links", "submissions", "reviews", "folders", "edits"):
        f.setdefault(k, [])
    return f


def unit_for_path(store: Store, path: str) -> dict | None:
    """Which unit a file belongs to: an exact file entry first, then the longest linked folder that contains it."""
    target = _norm(path)
    best, best_len = None, -1
    for u in store.units():
        f = _files(store, u["id"])
        for sec in ("manuscripts", "notebooks", "slides"):
            for e in f[sec]:
                if _norm(e.get("path", "")) == target:
                    return u
        for d in f["folders"]:
            dp = _norm(d.get("path", ""))
            if dp and (target == dp or target.startswith(dp + "/")) and len(dp) > best_len:
                best, best_len = u, len(dp)
    return best


def link_folder(store: Store, code: str, path: str, patterns: list[str] | None = None, note: str = "", by: str = "AI") -> dict:
    u = store.find_unit(code)
    f = _files(store, u["id"])
    st = _stat(path)
    if any(_norm(d.get("path")) == _norm(path) for d in f["folders"]):
        return {"unit": u.get("code"), "folder": path, "note": "已經連結過", "exists": st["exists"]}
    f["folders"].append({"path": path, **({"patterns": patterns} if patterns else {}), **({"note": note} if note else {})})
    store.write(f"units/{u['id']}/files.yaml", f)
    store.log(by, "files", u["id"], f"{u.get('code')}：連結資料夾", {}, {"folder": path})
    store.after_write(f"{u.get('code')}：連結資料夾")
    return {"unit": u.get("code"), "folder": path, "exists": st["exists"],
            "warning": "" if st["exists"] else "目前找不到這個資料夾（若工作台伺服器不在這台電腦上，路徑無法檢查）"}


def record_edit(store: Store, path: str, code: str = "", tool: str = "", summary: str = "", version: str = "",
                by: str = "AI") -> dict:
    """Record that a file was created or changed (e.g. right after editing it through a Word or Jupyter MCP)."""
    u = store.find_unit(code) if code else unit_for_path(store, path)
    if u is None:
        raise WorkbenchError(f"找不到這個檔案屬於哪個寫作單位：{path}。請給 code，或先用 link_folder 連結它所在的資料夾。")
    f = _files(store, u["id"])
    st = _stat(path)
    sec = _section_for(path)
    entry = next((e for s_ in ("manuscripts", "notebooks", "slides") for e in f[s_] if _norm(e.get("path", "")) == _norm(path)), None)
    added = entry is None
    if added:
        entry = {"path": path, "date": now()[:10]}
        f[sec].append(entry)
    if version:
        entry["version"] = version
    if st["exists"]:
        entry["mtime"], entry["size"] = st["mtime"], st["size"]
    entry["lastEdit"] = now()
    f["edits"].append({"at": now(), "path": path, **({"tool": tool} if tool else {}), **({"summary": summary} if summary else {}),
                       **({"mtime": st["mtime"], "size": st["size"]} if st["exists"] else {"missing": True})})
    store.write(f"units/{u['id']}/files.yaml", f)
    store.log(by, "files", u["id"], f"{u.get('code')}：{'新增' if added else '修改'} {PureWindowsPath(path).name}",
              {}, {"path": path, "tool": tool, "summary": summary})
    store.after_write(f"{u.get('code')}：{'新增' if added else '修改'} {PureWindowsPath(path).name}")
    return {"unit": u.get("code"), "path": path, "section": sec, "added": added, "exists": st["exists"],
            **({"mtime": st["mtime"]} if st["exists"] else {})}


def _walk(folder: str, patterns: list[str], depth: int = 2) -> list[str]:
    out = []
    base = folder.rstrip("\\/")
    try:
        for root, dirs, names in os.walk(base):
            level = root[len(base):].count(os.sep)
            if level >= depth:
                dirs[:] = []
            dirs[:] = [d for d in dirs if not d.startswith((".", "__"))]
            for n in names:
                if n.startswith(SKIP_PREFIX):
                    continue
                if any(fnmatch.fnmatch(n.lower(), p.lower()) for p in patterns):
                    out.append(os.path.join(root, n))
    except OSError:
        pass
    return out


def scan(store: Store, code: str = "", record: bool = False, by: str = "AI") -> dict:
    """Compare files on disk with what the unit has recorded.
    Reports new files in linked folders, files changed since their last record, and recorded files that are missing.
    With record=True, new and changed files are written into files.yaml (edits marked tool=偵測)."""
    units = [store.find_unit(code)] if code else store.units()
    report = []
    for u in units:
        f = _files(store, u["id"])
        known = {_norm(e.get("path", "")): e for s_ in ("manuscripts", "notebooks", "slides") for e in f[s_]}
        new, changed, missing = [], [], []
        for key, e in known.items():
            st = _stat(e.get("path", ""))
            if not st["exists"]:
                missing.append(e.get("path"))
            elif st.get("isDir"):
                continue
            elif e.get("mtime") and st["mtime"] > e["mtime"]:
                changed.append({"path": e["path"], "recorded": e["mtime"], "now": st["mtime"]})
            elif not e.get("mtime"):
                changed.append({"path": e["path"], "recorded": None, "now": st["mtime"]})
        for d in f["folders"]:
            for p in _walk(d.get("path", ""), d.get("patterns") or DEFAULT_PATTERNS):
                if _norm(p) not in known:
                    new.append({"path": p, "now": _stat(p).get("mtime")})
        if record and (new or changed):
            for item in new + changed:
                record_edit(store, item["path"], code=u["id"], tool="偵測",
                            summary="新出現的檔案" if item in new else "檔案在工作台外被修改", by=by)
        if new or changed or missing:
            report.append({"unit": u.get("code"), "new": new, "changed": changed, "missing": missing})
    return {"checked": len(units), "changes": report, "recorded": bool(record)}


def status(store: Store, uid: str, check_disk: bool = True) -> dict:
    """Current state of a unit's files for the continuity briefing.
    check_disk=False lists what is recorded without looking at the disk (for pages built on another machine)."""
    f = _files(store, uid)
    files = []
    for sec in ("manuscripts", "notebooks", "slides"):
        for e in f[sec]:
            st = _stat(e.get("path", "")) if check_disk else {"exists": None}
            files.append({"section": sec, "path": e.get("path"), "version": e.get("version"), "note": e.get("note"),
                          "recorded": e.get("mtime"), "onDisk": st.get("mtime"), "exists": st["exists"],
                          "changedSinceRecord": bool(st["exists"] and e.get("mtime") and st.get("mtime", "") > e["mtime"])})
    return {"files": files, "folders": f["folders"], "recentEdits": f["edits"][-8:]}
