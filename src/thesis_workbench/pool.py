"""Topic pool (proposal pool) with free hashtags.

Every topic or series carries its own tags, written freely:

    pool/topics.yaml   代號: {title, tags: [唐代, 山水, 英文可寫], priority, gist, fields}
    pool/series.yaml   代號: {name, tags: [宋代], gist, papers: {單位代號: 說明}}

Series codes go by category: the first character of the main tag plus a number
(唐代 → 唐1, 唐2; 宋代 → 宋1), and papers add -1, -2, -3 (唐1-1).

A topic can have any number of tags; the list of tags follows from the topics.
pool/tags.yaml is optional and only sets the display order of tags and a
description for each:

    - name: 唐代
      lead: ''        # one line shown under the heading
      gap: 唐代       # key in pool/gaps.yaml (research gaps shown with the tag)

The first tag of a topic is its main tag: the overview lists each topic once,
under its main tag; filtering by any tag shows every topic that carries it.
Units inherit the tags of their topics (plus any `tags` of their own).

Older projects: a single `group` field, or `match` patterns in pool/groups.yaml,
are read as tags.
"""
from __future__ import annotations

import re

from .store import Store, WorkbenchError, today

UNTAGGED = "未加標籤"


def parse_tags(value) -> list[str]:
    """Accept a list or a string such as '#唐代 #山水' / '唐代、山水' and return clean tag names."""
    if value is None:
        return []
    if isinstance(value, str):
        value = re.split(r"[\s,，、#＃]+", value)
    out = []
    for t in value:
        t = str(t).strip().lstrip("#＃").strip()
        if t and t not in out:
            out.append(t)
    return out


def _meta(store: Store) -> list[dict]:
    cfg = store.read("pool/tags.yaml", None)
    if cfg is None:
        cfg = store.read("pool/groups.yaml", []) or []
    return cfg or []


def _files(store: Store):
    return (store.read("pool/topics.yaml", {}) or {}, store.read("pool/series.yaml", {}) or {},
            _meta(store), store.read("pool/gaps.yaml", {}) or {})


def tags_of(code: str, entry: dict, cfg: list) -> list[str]:
    tags = parse_tags(entry.get("tags"))
    if not tags and entry.get("group"):
        tags = [str(entry["group"])]
    if not tags:
        tags = [c["name"] for c in cfg if c.get("match") and re.search(c["match"], str(code))][:1]
    return tags


def topic_tags(store: Store) -> dict[str, list[str]]:
    topics, series, cfg, _ = _files(store)
    out = {}
    for code in {**series, **topics}:
        t, s_ = topics.get(code) or {}, series.get(code) or {}
        out[code] = parse_tags(tags_of(code, t, cfg) + tags_of(code, s_, cfg)) if t and s_ else tags_of(code, {**s_, **t}, cfg)
    return out


def unit_tags(unit: dict, ttags: dict[str, list[str]], series: dict | None = None) -> list[str]:
    tags = []
    for t in unit.get("topics") or []:
        tags += ttags.get(t, [])
    for scode, s in (series or {}).items():
        if unit.get("code") in (s.get("papers") or {}):
            tags += ttags.get(scode, [])
    tags += parse_tags(unit.get("tags"))
    return parse_tags(tags)


def grouped(store: Store, units: list[dict] | None = None) -> dict:
    """{'tags': [{name, count, lead, gap}], 'sections': [{name, lead, gap, items}], 'items': [...]}"""
    topics, series, cfg, gaps = _files(store)
    units = units if units is not None else store.units()
    by_code = {str(u.get("code")): u for u in units}

    def brief(u: dict) -> dict:
        return {"id": u["id"], "code": u.get("code"), "status": u.get("status"), "quarter": u.get("quarter"), "title": u.get("title")}

    def units_for(code: str) -> list[dict]:
        out = [u for u in units if code in (u.get("topics") or [])]
        if not out and code in by_code:
            out = [by_code[code]]
        return [brief(u) for u in out]

    items = []
    for code in list(topics) + [c for c in series if c not in topics]:
        t = topics.get(code) or {}
        s = series.get(code) or {}
        tags = parse_tags(tags_of(code, t, cfg) + tags_of(code, s, cfg)) if t and s else tags_of(code, {**s, **t}, cfg)
        tags = tags or [UNTAGGED]
        item = {
            "code": code, "kind": "series" if s else "topic", "tags": tags,
            "title": t.get("title") or s.get("name") or t.get("name") or "",
            "priority": t.get("priority", ""),
            "gist": t.get("gist") or s.get("gist") or s.get("question") or "",
            "fields": t.get("fields") or s.get("fields") or [],
            "from": parse_tags(t.get("from") or s.get("from")),
            "units": units_for(code),
            "papers": [{"code": pc, "text": text, "unit": brief(by_code[pc]) if pc in by_code else None}
                       for pc, text in (s.get("papers") or {}).items()],
        }
        if item["papers"]:
            item["units"] = []
        items.append(item)

    children: dict[str, list[str]] = {}
    for it in items:
        for parent in it["from"]:
            children.setdefault(parent, []).append(it["code"])
    for it in items:
        it["children"] = children.get(it["code"], [])

    def info(name: str) -> dict:
        m = next((c for c in cfg if c.get("name") == name), {})
        return {"name": name, "lead": m.get("lead", ""), "gap": gaps.get(m.get("gap") or name)}

    order = [c["name"] for c in cfg]
    for it in items:
        for tg in it["tags"]:
            if tg not in order:
                order.append(tg)
    tags = [{**info(n), "count": sum(1 for it in items if n in it["tags"])} for n in order]
    tags = [t for t in tags if t["count"]]
    sections = [{**info(n), "items": [it for it in items if it["tags"][0] == n]} for n in order]
    sections = [s for s in sections if s["items"]]
    return {"tags": tags, "sections": sections, "items": items}


# ---------------------------------------------------------------- editing
def _where(store: Store, code: str) -> str:
    topics, series, _, _ = _files(store)
    if code in series:
        return "series"
    if code in topics:
        return "topics"
    raise WorkbenchError(f"題目池沒有 {code}")


def upsert_topic(store: Store, code: str, fields: dict, series: bool = False, by: str = "AI") -> dict:
    code = str(code).strip()
    if not code:
        raise WorkbenchError("需要題目代號")
    try:
        kind = _where(store, code)
        new = False
    except WorkbenchError:
        kind, new = ("series" if series else "topics"), True
    fields = dict(fields)
    if "tags" in fields:
        fields["tags"] = parse_tags(fields["tags"])
    if kind == "series" and "title" in fields and "name" not in fields:
        fields["name"] = fields.pop("title")
    data = store.read(f"pool/{kind}.yaml", {}) or {}
    entry = data.get(code, {})
    before = {k: entry.get(k) for k in fields}
    tkey = "name" if kind == "series" else "title"
    old_title = entry.get(tkey) or entry.get("title") or ""
    if not new and tkey in fields and old_title and fields[tkey] != old_title:
        entry.setdefault("formerTitles", []).append({"title": old_title, "until": today()})
    entry.update(fields)
    entry.pop("group", None) if "tags" in fields else None
    data[code] = entry
    store.write(f"pool/{kind}.yaml", data)
    store.log(by, "pool", code, f"題目池：{'新增' if new else '修改'} {code}", before, fields)
    followed = []
    if not new and kind == "topics" and "title" in fields and old_title and fields["title"] != old_title:
        linked = [u for u in store.units() if code in (u.get("topics") or [])]
        if len(linked) == 1 and linked[0].get("title") == old_title:  # the unit still carries the topic's title
            store.update_unit(linked[0]["id"], {"title": fields["title"]}, by=by, label=f"{linked[0].get('code')}：隨題目池改題")
            followed.append(str(linked[0].get("code")))
    store.after_write(f"題目池：{'新增' if new else '修改'} {code}")
    return {"code": code, "kind": "series" if kind == "series" else "topic", **entry, **({"unitsRetitled": followed} if followed else {})}


def _tag_home(store: Store, code: str) -> str:
    """Where a topic's tags live: pool/topics.yaml when the code is there, else pool/series.yaml."""
    topics, series, _, _ = _files(store)
    if code in topics:
        return "topics"
    if code in series:
        return "series"
    raise WorkbenchError(f"題目池沒有 {code}")


def tag_topics(store: Store, codes: list[str], add=None, remove=None, by: str = "AI") -> dict:
    add, remove = parse_tags(add), parse_tags(remove)
    _, _, cfg, _ = _files(store)
    done = {}
    for code in codes:
        kind = _tag_home(store, code)
        data = store.read(f"pool/{kind}.yaml", {}) or {}
        e = data[code]
        before = tags_of(code, e, cfg)
        tags = [t for t in before if t not in remove] + [t for t in add if t not in before]
        e["tags"] = tags
        e.pop("group", None)
        store.write(f"pool/{kind}.yaml", data)
        store.log(by, "pool", code, f"題目池：{code} 標籤", {"tags": before}, {"tags": tags})
        done[code] = tags
    store.after_write("題目池：調整標籤 " + "、".join(done))
    return {"tags": done}


def update_tag(store: Store, name: str, new_name: str = "", lead: str | None = None, gap: str | None = None,
               position: int | None = None, by: str = "AI") -> dict:
    """Rename a tag everywhere (merging into new_name if it already exists), set its description or display order."""
    name = parse_tags(name)[0]
    new_name = (parse_tags(new_name) or [""])[0]
    topics, series, cfg, _ = _files(store)
    if new_name and new_name != name:
        for kind, data in (("topics", topics), ("series", series)):
            changed = False
            for code, e in data.items():
                tags = tags_of(code, e, cfg)
                if name in tags:
                    e["tags"] = parse_tags([new_name if t == name else t for t in tags])
                    e.pop("group", None)
                    changed = True
            if changed:
                store.write(f"pool/{kind}.yaml", data)
        for u in store.units(include_deleted=True):
            if name in parse_tags(u.get("tags")):
                raw = store.read(f"units/{u['id']}/unit.yaml", {}) or {}
                raw["tags"] = parse_tags([new_name if t == name else t for t in parse_tags(raw.get("tags"))])
                store.save_unit(u["id"], raw)
    meta = next((c for c in cfg if c.get("name") == name), None)
    target = next((c for c in cfg if c.get("name") == new_name), None) if new_name else None
    if meta is None and target is None:
        meta = {"name": new_name or name}
        cfg.append(meta)
    elif meta is not None and target is not None and meta is not target:
        for k in ("lead", "gap"):
            target.setdefault(k, meta.get(k))
        cfg.remove(meta)
        meta = target
    elif meta is None:
        meta = target
    if new_name:
        meta["name"] = new_name
    meta.pop("match", None)
    if lead is not None:
        meta["lead"] = lead
    if gap is not None:
        meta["gap"] = gap
    if position is not None:
        cfg.remove(meta)
        cfg.insert(max(0, min(int(position), len(cfg))), meta)
    store.write("pool/tags.yaml", cfg)
    store.log(by, "pool", "tags", f"標籤：{name}" + (f" 改為 {new_name}" if new_name and new_name != name else ""), {"name": name}, dict(meta))
    store.after_write(f"標籤：{meta['name']}")
    return {"tag": meta, "order": [c["name"] for c in cfg]}


def rename_topic(store: Store, old: str, new: str, by: str = "AI") -> dict:
    """Change a topic code; units that list it in `topics` follow. For a series, papers named after it
    (old-1, old-2 ...) and their units are renumbered too."""
    new = str(new).strip()
    if not new:
        raise WorkbenchError("需要新代號")
    _where(store, old)
    topics, series, _, _ = _files(store)
    if new in topics or new in series:
        raise WorkbenchError(f"代號已存在：{new}")
    papers = {str(p): new + str(p)[len(old):] for p in ((series.get(old) or {}).get("papers") or {})
              if str(p).startswith(old + "-")}
    unit_codes = {str(u.get("code")) for u in store.units(include_deleted=True)}
    clash = [n for n in papers.values() if n in unit_codes]
    if clash:
        raise WorkbenchError(f"代號已存在：{'、'.join(clash)}")
    for kind, data in (("topics", topics), ("series", series)):  # a series may also have an entry in topics.yaml
        if old not in data:
            continue
        data = {(new if k == old else k): v for k, v in data.items()}
        if "code" in data[new]:
            data[new]["code"] = new
        if kind == "series" and papers:
            data[new]["papers"] = {papers.get(str(k), k): v for k, v in data[new]["papers"].items()}
        store.write(f"pool/{kind}.yaml", data)
    touched = []
    for u in store.units(include_deleted=True):
        if old in (u.get("topics") or []):
            raw = store.read(f"units/{u['id']}/unit.yaml", {}) or {}
            raw["topics"] = [new if t == old else t for t in raw.get("topics") or []]
            store.save_unit(u["id"], raw)
            touched.append(u.get("code"))
    for p, n in papers.items():
        if p in unit_codes:
            store.rename_unit(p, n, by=by)
    store.log(by, "pool", new, f"題目池：{old} 改為 {new}", {"code": old}, {"code": new, "units": touched, "papers": papers})
    store.after_write(f"題目池：{old} 改為 {new}")
    return {"old": old, "new": new, "unitsUpdated": touched, "papersRenamed": papers}


def remove_topic(store: Store, code: str, by: str = "AI") -> dict:
    kind = _where(store, code)
    data = store.read(f"pool/{kind}.yaml", {}) or {}
    before = data.pop(code)
    store.write(f"pool/{kind}.yaml", data)
    linked = [u.get("code") for u in store.units() if code in (u.get("topics") or [])]
    store.log(by, "pool", code, f"題目池：移除 {code}", {"entry": before}, {})
    store.after_write(f"題目池：移除 {code}")
    return {"removed": code, "stillLinkedUnits": linked}


# ---------------------------------------------------------------- proposing new topics
CANDIDATE = "候選"

METHOD = [
    "從種子出發：已完成或在寫的稿子、一個主題、一批材料、一個研究空隙。沒有種子時，從研究輪廓（research.focus）與題目池裡最近的題目出發。",
    "先找一手材料：用目前接上的檢索工具（research.tools 所列，或用戶端現有的搜尋、資料庫工具）查原文，記下書名、卷、頁；查不到或不確定的標「待核」，不可編造。",
    "再盤點現代研究：找出已經有人做過的與還沒人做的，寫成「空隙」一段；查不到的文獻不寫成既有研究。",
    "每題依 topicTemplate 寫說明欄位（預設：問題、材料、空隙），另給題目、一句 gist、標籤（第一個為主標籤，可加語言、材料狀態等標籤）、priority（近期／中期／候選，並說明理由）。",
    "評估後續延伸可行性：每題寫出能接續的題目、能轉成的形式（系列、西文稿、資料論文、海報、專書章節、教學應用）與需要的條件（材料、語言、流程），寫進「延伸」欄（若 topicTemplate 有）或 gist 之後。延伸自既有題目的，以 from 記下母題代號。",
    "與 existing 裡的題目比對：重複的合併或略過，相近的寫明差別；三題以上能共用方法與材料的寫成系列（series），列出各篇。",
    "用 add_candidates 存入，全部自動加上 #候選，交給使用者挑選；使用者選定後用 promote_topic 排入時程。",
]


SERIES_HOW = ("發想新的系列：每個系列三篇以上，共用同一套方法、材料或流程建置，寫完第一篇後其餘各篇成本明顯降低。"
              "可以離開既有研究另闢方向，但要說明和研究主軸的關係；和既有系列（existingSeries）不重複。"
              "每個系列寫出：系列名（title）、核心問題（gist）、各篇（papers：{篇代號: 一句說明}，篇代號用系列代號加 -1、-2、-3）、"
              "系列代號按類別編號：取主標籤的首字加序號，例如「唐代」的系列用唐1、唐2，「宋代」用宋1（首字相同的類別另取一字）；不給 code 時自動照此編號。"
              "向使用者說明時以題目名稱為主，代號只作輔助。"
              "fields 依 topicTemplate 寫（材料欄寫共用材料與要先建置的東西，延伸欄寫還能接續的篇目與可轉成的形式）、標籤（主標籤用主題類別）、"
              "priority，以及適合寫成哪種語言。用 add_candidates(series=[...]) 存入。")


def context(store: Store, seed: str = "", tag: str = "", series: bool = False) -> dict:
    """Everything an AI needs to propose new topics in the project's own format.
    When seed is a topic code, the context also describes that topic, what has already grown from it,
    and the state of its units, so the proposals can be follow-ups (延伸) of it."""
    from .logic import View  # local import to avoid a cycle
    v = View(store)
    g = grouped(store, v.units)
    seed_topic = next((i for i in g["items"] if i["code"] == seed), None)
    extension = None
    if seed_topic:
        unit_codes = [u["code"] for u in seed_topic["units"]] + [p["unit"]["code"] for p in seed_topic["papers"] if p["unit"]]
        extension = {
            "topic": seed_topic,
            "alreadyFromIt": [{"code": i["code"], "title": i["title"]} for i in g["items"] if seed in i["from"]],
            "units": [{"code": c, **{k: x for k, x in v.resume(c).items() if k in ("nextStep",)},
                       "evidence": v.resume(c)["evidence"]["total"], "frameworks": v.resume(c)["frameworks"]} for c in unit_codes],
            "how": "提出這一題的延伸題：接續問題、換材料或換時代、改寫成另一種形式（西文稿、資料論文、海報、專書章節、教學）。"
                   "每題以 from 記下母題代號，說明可共用哪些既有材料（證據表、架構），以及還缺什麼。",
        }
    want = (parse_tags(tag) or [""])[0]
    existing = [{"code": i["code"], "title": i["title"], "tags": i["tags"]} for i in g["items"] if not want or want in i["tags"]]
    gaps = store.read("pool/gaps.yaml", {}) or {}
    return {
        "seed": seed,
        "research": v.p.get("research") or {},
        "topicTemplate": v.p.get("topicTemplate") or ["問題", "材料", "空隙"],
        "tags": [t["name"] for t in g["tags"]],
        "existing": existing,
        "gaps": {k: x.get("lead", "") for k, x in gaps.items()},
        "papersInHand": [{"code": u.get("code"), "title": u.get("title"), "status": u.get("status")}
                         for u in v.units if u.get("status") not in ("提案", "延後")],
        "rules": store.rules(),
        "method": METHOD,
        "extension": extension,
        "seriesHow": SERIES_HOW if series else None,
        "existingSeries": [{"code": i["code"], "title": i["title"], "papers": [p["code"] for p in i["papers"]]}
                           for i in g["items"] if i["kind"] == "series"] if series else None,
        "workflows": store.workflows_for("發想"),
        "format": {
            "topic": {"code": "（可省略，自動編號）", "title": "", "tags": ["主標籤", "其他標籤"], "from": ["母題代號（可省略）"], "gist": "",
                      "fields": [[f, ""] for f in (v.p.get("topicTemplate") or ["問題", "材料", "空隙"])], "priority": ""},
            "series": {"code": "（可省略）", "title": "系列名", "tags": [], "gist": "", "papers": {"篇代號": "一句說明"}},
        },
    }


def _next_code(store: Store, prefix: str) -> str:
    topics, series, _, _ = _files(store)
    n = 0
    for c in list(topics) + list(series):
        m = re.match(re.escape(prefix) + r"-?(\d+)$", str(c))
        if m:
            n = max(n, int(m.group(1)))
    return f"{prefix}-{n + 1}"


def _series_code(store: Store, tags: list[str], prefix: str) -> str:
    """Number a series by category: first character of its main tag + the next free number (唐1, 唐2)."""
    main = next((t for t in tags if t not in (CANDIDATE, "新系列")), "")
    if not main:
        return _next_code(store, prefix)
    return _next_code(store, main[0]).replace("-", "")


def add_candidates(store: Store, topics: list[dict] | None = None, series: list[dict] | None = None,
                   prefix: str = "候", parent: str = "", by: str = "AI") -> dict:
    added = []
    for kind, items in (("topics", topics or []), ("series", series or [])):
        for t in items:
            t = dict(t)
            code = str(t.pop("code", "") or "").strip()
            tags = parse_tags(t.get("tags"))
            if not code or code.startswith("（"):
                code = _series_code(store, tags, prefix) if kind == "series" else _next_code(store, prefix)
            if CANDIDATE not in tags:
                tags.append(CANDIDATE)
            t["tags"] = tags
            if parent and not t.get("from"):
                t["from"] = [parent]
            if "from" in t:
                t["from"] = parse_tags(t["from"])
            upsert_topic(store, code, t, series=(kind == "series"), by=by)
            added.append(code)
    return {"added": added}


def promote_topic(store: Store, code: str, fields: dict | None = None, by: str = "AI") -> dict:
    """Put a topic on the schedule: create its writing unit(s) and drop the #候選 tag.
    A topic gets one unit (same code unless fields gives another); a series gets one unit per paper."""
    fields = dict(fields or {})
    kind = _where(store, code)
    data = store.read(f"pool/{kind}.yaml", {}) or {}
    e = data[code]
    existing = {str(u.get("code")) for u in store.units(include_deleted=True)}
    created = []
    if kind == "series" and e.get("papers"):
        for pc, text in e["papers"].items():
            if pc in existing:
                continue
            u = store.add_unit({"code": pc, "title": text, "topics": [code], **{k: v for k, v in fields.items() if k not in ("code", "title")}}, by=by)
            created.append(u["code"])
    else:
        ucode = str(fields.pop("code", "") or code)
        if ucode in existing:
            raise WorkbenchError(f"寫作單位 {ucode} 已存在；可給 fields.code 另取代號")
        u = store.add_unit({"code": ucode, "title": fields.pop("title", "") or e.get("title") or e.get("name") or code,
                            "topics": [code], **fields}, by=by)
        created.append(u["code"])
    tags = [t for t in parse_tags(e.get("tags")) if t != CANDIDATE]
    if tags != parse_tags(e.get("tags")):
        e["tags"] = tags
        store.write(f"pool/{kind}.yaml", data)
    store.log(by, "pool", code, f"題目池：{code} 排入時程（{'、'.join(created) or '無新單位'}）", {}, {"units": created})
    store.after_write(f"題目池：{code} 排入時程")
    return {"topic": code, "unitsCreated": created}
