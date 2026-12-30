"""Read and write a workbench project folder (YAML + Markdown)."""
from __future__ import annotations

import datetime as _dt
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import yaml

_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # the C parser is several times faster

DEFAULTS: dict[str, Any] = {
    "title": "論文工作台",
    "titleEn": "",
    "owner": "",
    "start": "",
    "end": "",
    "writingDaysPerWeek": 5,
    "fixedDays": 0,
    "revisionDaysPerUnit": 2,
    "steps": ["證據表", "現代研究", "寫作指引", "成稿", "核對與格式", "投出", "審查回覆", "刊出"],
    "stepStatus": ["提案", "架構中", "架構中", "寫作中", "寫作中", "待投", "審查中", "修改中", "已刊"],
    "statuses": ["提案", "架構中", "寫作中", "待投", "審查中", "修改中", "已接受", "已刊", "延後"],
    "doneStatuses": ["待投", "審查中", "修改中", "已接受", "已刊"],
    "kinds": {"短稿": 3, "中文長文": 7, "西文長文": 10},
    "principles": [],
    "pipelines": [],
    "production": [],
    "routine": [],
    "calibration": {},
    "autoCommit": False,
    # 槽位配對：有空槽就投。rules 依單位標籤決定可投的期刊等級與優先順序（比對槽位 level 欄位的文字）
    "slotPolicy": {"rules": [], "default": []},
    # 研究輪廓：AI 發想題目時參考（見 pool_context）
    "research": {"focus": "", "field": "", "languages": ["中"], "tools": ""},
    # 題目池每題的說明欄位
    "topicTemplate": ["問題", "材料", "空隙"],
}

UNIT_FILES = ("unit.yaml", "evidence.yaml", "literature.yaml", "files.yaml", "journal.md")


def strip_front(text: str) -> str:
    """Drop a leading YAML front-matter block."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end >= 0:
            return text[end + 5:].lstrip("\n")
    return text


def today() -> str:
    return _dt.date.today().isoformat()


def now() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def _dump(data: Any) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100000, default_flow_style=False)


class WorkbenchError(Exception):
    pass


class Store:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        if not (self.root / "workbench.yaml").exists():
            raise WorkbenchError(f"{self.root} 不是工作台專案（找不到 workbench.yaml）。可先執行 init。")

    # ---------- low level ----------
    def read(self, rel: str, default: Any = None) -> Any:
        p = self.root / rel
        if not p.exists():
            return default
        data = yaml.load(p.read_text(encoding="utf-8"), Loader=_Loader)
        return default if data is None else data

    def write(self, rel: str, data: Any) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(_dump(data), encoding="utf-8")
        tmp.replace(p)

    def log(self, by: str, kind: str, target: str, label: str, before: dict | None = None, after: dict | None = None) -> None:
        entry = {"at": now(), "by": by, "kind": kind, "target": target, "label": label,
                 "before": before or {}, "after": after or {}}
        with open(self.root / "log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def recent_log(self, n: int = 30, target: str | None = None) -> list[dict]:
        p = self.root / "log.jsonl"
        if not p.exists():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if target is None or e.get("target") == target:
                out.append(e)
        return out[-n:]

    def commit(self, message: str) -> str:
        if not (self.root / ".git").exists():
            return "不是 git repo，未提交"
        try:
            subprocess.run(["git", "add", "-A"], cwd=self.root, check=True, capture_output=True, stdin=subprocess.DEVNULL)
            r = subprocess.run(["git", "commit", "-m", message], cwd=self.root, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
            if r.returncode != 0:
                return "沒有新的改動" if "nothing to commit" in (r.stdout + r.stderr) else (r.stderr or r.stdout).strip()
            return "已提交：" + message
        except (OSError, subprocess.CalledProcessError) as e:
            return f"git 提交失敗：{e}"

    def after_write(self, message: str) -> None:
        if self.project().get("autoCommit"):
            self.commit(message)

    # ---------- project ----------
    def project(self) -> dict:
        p = dict(DEFAULTS)
        p.update(self.read("workbench.yaml", {}) or {})
        return p

    def update_project(self, fields: dict, by: str = "AI") -> dict:
        raw = self.read("workbench.yaml", {}) or {}
        before = {k: raw.get(k) for k in fields}
        raw.update(fields)
        self.write("workbench.yaml", raw)
        self.log(by, "project", "workbench", "專案設定", before, fields)
        self.after_write("更新專案設定")
        return raw

    def rules(self) -> str:
        p = self.root / "rules.md"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    # ---------- workflows (project-specific procedures) and the toolbox they draw on ----------
    @staticmethod
    def _split_front(text: str) -> tuple[dict, str]:
        meta: dict = {}
        if text.startswith("---\n"):
            end = text.find("\n---\n", 4)
            if end > 0:
                try:
                    meta = yaml.safe_load(text[4:end]) or {}
                except yaml.YAMLError:
                    meta = {}
        return meta, strip_front(text)

    def workflows(self) -> list[dict]:
        """All workflows in working order: 全部, 發想, then the production steps, then the rest, 收工 last."""
        d = self.root / "workflows"
        if not d.exists():
            return []
        steps = list(self.project()["steps"])
        rank = {"全部": -2, "發想": -1, **{x: i for i, x in enumerate(steps)}, "收工": len(steps) + 1}
        out = []
        for p in sorted(d.glob("*.md")):
            meta, _ = self._split_front(p.read_text(encoding="utf-8"))
            when = meta.get("when") or []
            when = [when] if isinstance(when, str) else list(when)
            tools = meta.get("tools") or []
            out.append({"name": meta.get("name") or p.stem, "file": p.relative_to(self.root).as_posix(), "when": when,
                        "tools": [tools] if isinstance(tools, str) else list(tools),
                        "summary": meta.get("summary", ""), "out": meta.get("out", "")})
        out.sort(key=lambda w: min((rank.get(x, len(steps)) for x in w["when"]), default=len(steps)))
        return out

    def workflow(self, name: str) -> dict:
        for w in self.workflows():
            if name in (w["name"], Path(w["file"]).stem):
                content = strip_front((self.root / w["file"]).read_text(encoding="utf-8"))
                box = [{k: v for k, v in t.items() if k not in ("id", "order")} for t in self.table("tools")
                       if t.get("name") in w["tools"] or str(t.get("name")) in content]
                return {**w, "content": content, "toolDetails": box}
        raise WorkbenchError(f"沒有工作流程：{name}")

    def workflows_for(self, *keys: str) -> list[dict]:
        keys_ = {k for k in keys if k}
        return [{k: w[k] for k in ("name", "summary", "tools")} for w in self.workflows()
                if keys_ & set(w["when"]) or "全部" in w["when"]]

    def save_workflow(self, name: str, fields: dict, by: str = "AI") -> dict:
        """Create a workflow, or change only the given fields (content, when, tools, summary, out) of an existing one."""
        name = str(name).strip()
        if not name or re.search(r'[\\/:*?"<>|]', name) or name.startswith("."):
            raise WorkbenchError("流程名稱不可空白，也不可含 \\ / : * ? \" < > |")
        bad = set(fields) - {"content", "when", "tools", "summary", "out"}
        if bad:
            raise WorkbenchError(f"不認得的欄位：{sorted(bad)}")
        cur = next((w for w in self.workflows() if name in (w["name"], Path(w["file"]).stem)), None)
        rel = cur["file"] if cur else f"workflows/{name}.md"
        p = self.root / rel
        meta, body = self._split_front(p.read_text(encoding="utf-8")) if cur else ({"name": name}, "")
        if not cur and not str(fields.get("content") or "").strip():
            raise WorkbenchError("新增流程需要 content")
        before = {k: (body if k == "content" else meta.get(k)) for k in fields} if cur else {}
        meta.update({k: v for k, v in fields.items() if k != "content"})
        body = fields.get("content", body)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\n" + _dump(meta) + "---\n\n" + body.strip() + "\n", encoding="utf-8")
        self.log(by, "workflow", rel, ("工作流程：" if cur else "新增工作流程：") + name, before, fields)
        self.after_write(f"工作流程：{name}")
        return next(w for w in self.workflows() if w["file"] == rel)

    def toolbox(self) -> list[dict]:
        """tools.yaml with, for each tool, the workflows that list or mention it."""
        flows = [(w, strip_front((self.root / w["file"]).read_text(encoding="utf-8"))) for w in self.workflows()]
        return [{**t, "usedIn": [w["name"] for w, text in flows if t.get("name") in w["tools"] or str(t.get("name")) in text]}
                for t in self.table("tools")]

    def upsert_tool(self, key: str | None, fields: dict, by: str = "AI") -> dict:
        if not key and not str(fields.get("name") or "").strip():
            raise WorkbenchError("新增工具需要 name")
        old = self.find_in("tools", key).get("name") if key else None
        new = fields.get("name")
        if new and new != old and any(t.get("name") == new for t in self.table("tools")):
            raise WorkbenchError(f"工具已存在：{new}")
        item = self.upsert("tools", key, fields, by=by, prefix="g")
        if old and new and new != old:  # keep the workflows' tool lists in step
            for w in self.workflows():
                if old in w["tools"]:
                    self.save_workflow(w["name"], {"tools": [new if t == old else t for t in w["tools"]]}, by=by)
        return item

    # ---------- units ----------
    def unit_ids(self) -> list[str]:
        d = self.root / "units"
        if not d.exists():
            return []
        return sorted(x.name for x in d.iterdir() if (x / "unit.yaml").exists())

    def units(self, include_deleted: bool = False) -> list[dict]:
        out = []
        for uid in self.unit_ids():
            u = self.read(f"units/{uid}/unit.yaml", {}) or {}
            u["id"] = uid
            if u.get("deleted") and not include_deleted:
                continue
            out.append(u)
        out.sort(key=lambda u: (u.get("order", 999), u["id"]))
        return out

    def find_unit(self, code: str) -> dict:
        code = str(code).strip()
        for u in self.units(include_deleted=True):
            if u["id"] == code or str(u.get("code", "")).strip() == code:
                return u
        norm = re.sub(r"\s", "", code)
        for u in self.units():
            if re.sub(r"\s", "", str(u.get("code", ""))) == norm:
                return u
        raise WorkbenchError(f"找不到寫作單位：{code}")

    def new_unit_id(self) -> str:
        n = 0
        for uid in self.unit_ids():
            m = re.match(r"u(\d+)$", uid)
            if m:
                n = max(n, int(m.group(1)))
        return f"u{n + 1:02d}"

    def save_unit(self, uid: str, data: dict) -> None:
        data = {k: v for k, v in data.items() if k != "id"}
        self.write(f"units/{uid}/unit.yaml", data)

    def update_unit(self, code: str, fields: dict, by: str = "AI", label: str | None = None) -> dict:
        u = self.find_unit(code)
        uid = u["id"]
        before, after = {}, {}
        for k, v in fields.items():
            if k == "id":
                continue
            if u.get(k) != v:
                before[k] = u.get(k)
                after[k] = v
        if not after:
            return u
        p = self.project()
        if "status" in after and after["status"] in p["doneStatuses"] and not u.get("doneAt"):
            after["doneAt"] = today()
            before["doneAt"] = None
        if "title" in after and before.get("title"):
            u["formerTitles"] = list(u.get("formerTitles") or []) + [{"title": before["title"], "until": today()}]
        u.update(after)
        u["updated"] = now()
        self.save_unit(uid, u)
        self.log(by, "unit", uid, label or str(u.get("code", uid)), before, after)
        if "title" in after:
            u["titleFollowed"] = self._follow_title(u, before.get("title") or "", after["title"], by)
        self.after_write(f"{u.get('code', uid)}：" + "、".join(after))
        return u

    def _follow_title(self, u: dict, old: str, new: str, by: str) -> list[str]:
        """After a unit's title changes: update the slot that holds it and its submission history,
        and the pool topic when that topic belongs to this unit alone."""
        code = str(u.get("code"))
        followed = []
        venues = self.read("venues.yaml", []) or []
        hit = False
        for v in venues:
            if v.get("currentUnit") == code:
                v["current"] = f"{code} {new}"
                hit = True
                followed.append(f"槽位 {v.get('name')}")
            for h in v.get("history") or []:
                if h.get("unit") == code and not h.get("closed"):
                    h["title"] = new
                    hit = True
        if hit:
            self.write("venues.yaml", venues)
        topics = u.get("topics") or []
        if len(topics) == 1:
            t = topics[0]
            sharing = [x for x in self.units() if t in (x.get("topics") or [])]
            for kind in ("topics", "series"):
                data = self.read(f"pool/{kind}.yaml", {}) or {}
                if t in data and len(sharing) == 1:
                    key = "name" if kind == "series" and "name" in data[t] else "title"
                    if data[t].get(key) != new:
                        data[t].setdefault("formerTitles", []).append({"title": data[t].get(key), "until": today()})
                        data[t][key] = new
                        self.write(f"pool/{kind}.yaml", data)
                        followed.append(f"題目池 {t}")
                    break
        if followed:
            self.log(by, "unit", u["id"], f"{code}：題目連動（{'、'.join(followed)}）", {"title": old}, {"title": new})
        return followed

    def add_unit(self, fields: dict, by: str = "AI") -> dict:
        if not fields.get("code") or not fields.get("title"):
            raise WorkbenchError("新增單位需要 code 與 title")
        try:
            self.find_unit(fields["code"])
            raise WorkbenchError(f"代號已存在：{fields['code']}")
        except WorkbenchError as e:
            if "已存在" in str(e):
                raise
        p = self.project()
        kind = fields.get("kind", "中文長文")
        u = {"code": fields["code"], "title": fields["title"], "status": "提案", "steps": [],
             "quarter": "", "baseQuarter": fields.get("quarter", ""), "lang": "中", "kind": kind,
             "days": p["kinds"].get(kind, 7), "venue": "", "pipeline": "單篇", "topics": [], "after": [],
             "group": "", "handoff": "", "notes": "", "order": 500}
        u.update({k: v for k, v in fields.items() if k != "id"})
        u["created"] = today()
        uid = self.new_unit_id()
        self.save_unit(uid, u)
        self.log(by, "unit", uid, "新增單位 " + u["code"], {}, {"code": u["code"]})
        self.after_write("新增單位 " + u["code"])
        u["id"] = uid
        return u

    def rename_unit(self, old: str, new: str, by: str = "AI") -> dict:
        """Change a unit code and every reference to it: other units' `after`, series papers,
        tasks, venues (next, current, currentUnit, history)."""
        u = self.find_unit(old)
        old = str(u.get("code"))
        new = str(new).strip()
        if not new:
            raise WorkbenchError("需要新代號")
        if any(str(x.get("code")) == new for x in self.units(include_deleted=True)):
            raise WorkbenchError(f"代號已存在：{new}")
        touched: dict[str, list] = {"units": [], "series": [], "tasks": [], "venues": []}
        raw = self.read(f"units/{u['id']}/unit.yaml", {}) or {}
        raw["code"] = new
        self.save_unit(u["id"], raw)
        for x in self.units(include_deleted=True):
            if old in (x.get("after") or []):
                r = self.read(f"units/{x['id']}/unit.yaml", {}) or {}
                r["after"] = [new if a == old else a for a in r.get("after") or []]
                self.save_unit(x["id"], r)
                touched["units"].append(x.get("code"))
        series = self.read("pool/series.yaml", {}) or {}
        for sc, sv in series.items():
            papers = sv.get("papers") or {}
            if old in papers:
                sv["papers"] = {(new if k == old else k): v for k, v in papers.items()}
                touched["series"].append(sc)
        if touched["series"]:
            self.write("pool/series.yaml", series)
        tasks = self.read("tasks.yaml", []) or []
        for t in tasks:
            if old in (t.get("units") or []):
                t["units"] = [new if c == old else c for c in t["units"]]
                touched["tasks"].append(t.get("id"))
        if touched["tasks"]:
            self.write("tasks.yaml", tasks)
        venues = self.read("venues.yaml", []) or []
        swap = lambda text: re.sub(rf"(^|[\s、，]){re.escape(old)}(?=$|[\s、，（(])", lambda m: m.group(1) + new, str(text))
        for v in venues:
            hit = False
            if v.get("currentUnit") == old:
                v["currentUnit"] = new
                hit = True
            for k in ("next", "current"):
                if v.get(k) and swap(v[k]) != v[k]:
                    v[k] = swap(v[k])
                    hit = True
            for h in v.get("history") or []:
                if h.get("unit") == old:
                    h["unit"] = new
                    hit = True
            if hit:
                touched["venues"].append(v.get("name"))
        if touched["venues"]:
            self.write("venues.yaml", venues)
        self.log(by, "unit", u["id"], f"代號 {old} 改為 {new}", {"code": old}, {"code": new, **touched})
        self.after_write(f"代號 {old} 改為 {new}")
        return {"old": old, "new": new, "updated": touched}

    # ---------- unit materials ----------
    def _list(self, uid: str, name: str) -> list[dict]:
        return self.read(f"units/{uid}/{name}.yaml", []) or []

    def _next_id(self, items: list[dict], prefix: str) -> str:
        n = 0
        for it in items:
            m = re.match(prefix + r"(\d+)$", str(it.get("id", "")))
            if m:
                n = max(n, int(m.group(1)))
        return f"{prefix}{n + 1:03d}"

    def add_items(self, code: str, name: str, items: list[dict], by: str = "AI") -> list[dict]:
        u = self.find_unit(code)
        uid = u["id"]
        cur = self._list(uid, name)
        prefix = {"evidence": "e", "literature": "l"}[name]
        added = []
        for it in items:
            it = dict(it)
            it["id"] = self._next_id(cur, prefix)
            it.setdefault("added", today())
            if name == "evidence":
                it.setdefault("status", "待核")
            cur.append(it)
            added.append(it)
        self.write(f"units/{uid}/{name}.yaml", cur)
        lab = {"evidence": "引文", "literature": "文獻筆記"}[name]
        self.log(by, name, uid, f"{u.get('code')}：新增{len(added)}則{lab}", {}, {"ids": [a["id"] for a in added]})
        self.after_write(f"{u.get('code')}：新增{len(added)}則{lab}")
        return added

    def update_item(self, code: str, name: str, item_id: str, fields: dict, by: str = "AI") -> dict:
        u = self.find_unit(code)
        uid = u["id"]
        cur = self._list(uid, name)
        for it in cur:
            if it.get("id") == item_id:
                before = {k: it.get(k) for k in fields}
                it.update({k: v for k, v in fields.items() if k != "id"})
                self.write(f"units/{uid}/{name}.yaml", cur)
                self.log(by, name, uid, f"{u.get('code')}：{item_id}", before, fields)
                self.after_write(f"{u.get('code')}：更新{item_id}")
                return it
        raise WorkbenchError(f"{u.get('code')} 沒有 {item_id}")

    def list_items(self, code: str, name: str) -> list[dict]:
        return self._list(self.find_unit(code)["id"], name)

    def files(self, code: str) -> dict:
        u = self.find_unit(code)
        f = self.read(f"units/{u['id']}/files.yaml", {}) or {}
        for k in ("manuscripts", "notebooks", "slides", "links", "submissions", "reviews", "folders", "edits"):
            f.setdefault(k, [])
        return f

    def add_file_entry(self, code: str, section: str, entry: dict, by: str = "AI") -> dict:
        if section not in ("manuscripts", "notebooks", "slides", "links", "submissions", "reviews"):
            raise WorkbenchError("section 只能是 manuscripts、notebooks、slides、links、submissions、reviews")
        u = self.find_unit(code)
        f = self.files(code)
        entry = dict(entry)
        entry.setdefault("date", today())
        f[section].append(entry)
        self.write(f"units/{u['id']}/files.yaml", f)
        self.log(by, "files", u["id"], f"{u.get('code')}：{section}", {}, entry)
        self.after_write(f"{u.get('code')}：新增{section}")
        return entry

    # frameworks
    def frameworks(self, code: str) -> list[dict]:
        u = self.find_unit(code)
        d = self.root / "units" / u["id"] / "frameworks"
        if not d.exists():
            return []
        out = []
        for p in d.glob("*.md"):
            text = p.read_text(encoding="utf-8")
            m = re.search(r"(?m)^created:\s*(.+)$", text[:400])
            created = (m.group(1).strip().strip("'\"") if m else p.stem[:10])
            n = re.search(r"-(\d+)$", p.stem)
            out.append({"version": p.stem, "path": p.relative_to(self.root).as_posix(), "chars": len(text),
                        "created": created, "_k": (created, int(n.group(1)) if n else 1)})
        out.sort(key=lambda f: f.pop("_k"))
        return out

    def read_framework(self, code: str, version: str | None = None) -> dict:
        fws = self.frameworks(code)
        if not fws:
            raise WorkbenchError(f"{code} 還沒有架構")
        fw = fws[-1] if not version else next((f for f in fws if f["version"] == version), None)
        if not fw:
            raise WorkbenchError(f"{code} 沒有版本 {version}")
        text = (self.root / fw["path"]).read_text(encoding="utf-8")
        return {**fw, "content": text}

    def save_framework(self, code: str, kind: str, content: str, by: str = "AI", note: str = "") -> dict:
        u = self.find_unit(code)
        d = self.root / "units" / u["id"] / "frameworks"
        d.mkdir(parents=True, exist_ok=True)
        base = f"{today()}-{kind}"
        name, i = base, 2
        while (d / f"{name}.md").exists():
            name = f"{base}-{i}"
            i += 1
        head = f"---\nunit: {u.get('code')}\nkind: {kind}\ncreated: {_dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\nby: {by}\nnote: {json.dumps(note, ensure_ascii=False)}\n---\n\n"
        (d / f"{name}.md").write_text(head + content.strip() + "\n", encoding="utf-8")
        self.log(by, "framework", u["id"], f"{u.get('code')}：{kind}（{name}）", {}, {"version": name})
        self.after_write(f"{u.get('code')}：{kind} {name}")
        return {"version": name, "path": f"units/{u['id']}/frameworks/{name}.md"}

    # journal
    def journal(self, code: str) -> str:
        u = self.find_unit(code)
        p = self.root / "units" / u["id"] / "journal.md"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def journal_entries(self, code: str, n: int = 5) -> list[str]:
        text = self.journal(code)
        parts = re.split(r"(?m)^## ", text)
        entries = ["## " + x.strip() for x in parts if x.strip() and re.match(r"\d{4}-\d{2}-\d{2}", x.strip())]
        return entries[-n:]

    def write_journal(self, code: str, entry: str, handoff: str = "", by: str = "AI") -> dict:
        u = self.find_unit(code)
        p = self.root / "units" / u["id"] / "journal.md"
        text = p.read_text(encoding="utf-8") if p.exists() else f"# {u.get('code')}　{u.get('title')}　工作日誌\n"
        block = f"\n## {now()}\n\n{entry.strip()}\n"
        if handoff:
            block += f"\n- 交接：{handoff.strip()}\n"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text.rstrip("\n") + "\n" + block, encoding="utf-8")
        if handoff:
            u2 = self.read(f"units/{u['id']}/unit.yaml", {}) or {}
            u2["handoff"] = handoff.strip()
            u2["handoffAt"] = now()
            self.save_unit(u["id"], u2)
        self.log(by, "journal", u["id"], f"{u.get('code')}：工作日誌", {}, {"handoff": handoff})
        self.after_write(f"{u.get('code')}：工作日誌")
        return {"ok": True, "handoff": handoff}

    # ---------- lists ----------
    def table(self, name: str, include_deleted: bool = False) -> list[dict]:
        items = self.read(f"{name}.yaml", []) or []
        if not include_deleted:
            items = [x for x in items if not x.get("deleted")]
        return items

    def find_in(self, name: str, key: str) -> dict:
        key = str(key).strip()
        norm = lambda s: re.sub(r"[《》〈〉*\s]", "", str(s or ""))
        for it in self.table(name):
            if it.get("id") == key or norm(it.get("name") or it.get("title")) == norm(key):
                return it
        raise WorkbenchError(f"{name} 裡找不到 {key}")

    def upsert(self, name: str, key: str | None, fields: dict, by: str = "AI", prefix: str = "x") -> dict:
        items = self.read(f"{name}.yaml", []) or []
        fields = {k: v for k, v in fields.items() if k != "id"}
        if key:
            norm = lambda s: re.sub(r"[《》〈〉*\s]", "", str(s or ""))
            idx = next((i for i, it in enumerate(items) if it.get("id") == key), None)
            if idx is None:
                idx = next((i for i, it in enumerate(items) if norm(it.get("name") or it.get("title")) == norm(key)), None)
            if idx is None:
                raise WorkbenchError(f"{name} 裡找不到 {key}")
            it = items[idx]
            if name == "venues" and "status" in fields and fields["status"] != it.get("status") and "since" not in fields:
                fields = {**fields, "since": today()}
            before = {k: it.get(k) for k in fields}
            it.update(fields)
            self.write(f"{name}.yaml", items)
            label = str(it.get("name") or it.get("title"))
            self.log(by, name, it.get("id") or label, label, before, fields)
            self.after_write(f"{name}：{label}")
            return it
        new = dict(fields)
        new["id"] = self._next_id(items, prefix)
        new.setdefault("order", len(items) + 1)
        items.append(new)
        self.write(f"{name}.yaml", items)
        self.log(by, name, new["id"], "新增 " + str(new.get("name") or new.get("title")), {}, fields)
        self.after_write(f"{name}：新增 {new.get('name') or new.get('title')}")
        return new


def init_project(path: str | Path, title: str = "論文工作台", owner: str = "", start: str = "", end: str = "") -> Path:
    root = Path(path).expanduser().resolve()
    if (root / "workbench.yaml").exists():
        raise WorkbenchError(f"{root} 已經是工作台專案")
    root.mkdir(parents=True, exist_ok=True)
    proj = dict(DEFAULTS)
    proj.update({"title": title, "owner": owner, "start": start or today(), "end": end})
    (root / "workbench.yaml").write_text(_dump(proj), encoding="utf-8")
    (root / "rules.md").write_text(RULES_TEMPLATE, encoding="utf-8")
    (root / "guides").mkdir(exist_ok=True)
    for t in (Path(__file__).parent / "templates" / "guides").glob("*.yaml"):  # blank forms to fill in
        dst = root / "guides" / t.name
        if not dst.exists():
            dst.write_text(t.read_text(encoding="utf-8"), encoding="utf-8")
    for name in ("venues", "tasks", "milestones"):
        (root / f"{name}.yaml").write_text("[]\n", encoding="utf-8")
    (root / "units").mkdir(exist_ok=True)
    (root / "pool").mkdir(exist_ok=True)
    (root / "pool" / "topics.yaml").write_text("{}\n", encoding="utf-8")
    (root / ".gitignore").write_text("site/\n*.tmp\nguides/style/*/\n", encoding="utf-8")
    return root


RULES_TEMPLATE = """# 寫作規範

AI 產出論文架構、寫作指引或改稿時，會先讀這份規範。請依自己的習慣改寫。

## 行文
- （例）每段先寫主旨句。
- （例）各節標題層級一致。

## 引文與註腳
- （例）不確定的卷頁一律標「待核」，不可編造頁碼。
- （例）引文註明所用版本。

## 用詞
- （例）避免的詞：……
"""
