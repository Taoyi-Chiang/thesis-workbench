"""Submission events: keep unit, submission record and venue slot in step.

A slot (venue) holds one manuscript at a time. It is released when the paper is
rejected or withdrawn, or — depending on the venue's `release` rule — when it is
accepted or published. After release the slot may need a cooling-off period
(`cooldownMonths`, e.g. a journal that will not publish the same author again
within a year); until `availableFrom` the slot shows as 冷卻中.
"""
from __future__ import annotations

import calendar
import datetime as _dt
import re
from typing import Any

from .store import Store, WorkbenchError, today

EVENTS = ("審查中", "修改後再審", "接受", "刊出", "退稿", "撤稿")
PUB_FIELDS = ("volume", "issue", "pages", "doi", "url", "published")


def add_months(date: str, months: int) -> str:
    d = _dt.date.fromisoformat(date[:10])
    m = d.month - 1 + int(months)
    y, m = d.year + m // 12, m % 12 + 1
    return _dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1])).isoformat()


def full_date(s: str) -> str:
    """Accept 2027-06, 2027-6-3, 2027/06/03 and return YYYY-MM-DD (first of month when no day)."""
    s = str(s or "").strip().replace("/", "-")
    m = re.match(r"^(\d{4})-(\d{1,2})(?:-(\d{1,2}))?$", s)
    if not m:
        raise WorkbenchError(f"日期格式看不懂：{s}（請用 YYYY-MM-DD 或 YYYY-MM）")
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3) or 1):02d}"


def citation(venue: str, pub: dict) -> str:
    """《刊名》第N卷第N期（YYYY年M月），頁N-N。"""
    vol, iss = str(pub.get("volume") or "").strip(), str(pub.get("issue") or "").strip()
    out = venue
    if vol:
        out += vol if vol.startswith("第") else f"第{vol}卷"
    if iss:
        out += iss if iss.startswith("第") else f"第{iss}期"
    if pub.get("published"):
        y, mth = pub["published"][:4], int(pub["published"][5:7])
        out += f"（{y}年{mth}月）"
    if pub.get("pages"):
        p = str(pub["pages"])
        out += "，" + (p if p.startswith("頁") else f"頁{p}")
    return out + "。"


def _slot_index(venues: list[dict], name: str) -> int | None:
    norm = lambda s: re.sub(r"[《》〈〉*\s]", "", str(s or ""))
    for i, v in enumerate(venues):
        if v.get("id") == name or norm(v.get("name")) == norm(name):
            return i
    return None


def record(s: Store, steps: list[str], code: str, venue: str, event: str, date: str = "", note: str = "",
           manuscript_id: str = "", publication: dict | None = None, by: str = "AI") -> dict:
    if event not in EVENTS:
        raise WorkbenchError(f"status 只能是：{'、'.join(EVENTS)}")
    u = s.find_unit(code)
    ucode = str(u.get("code"))
    date = full_date(date) if date else today()
    pub = {k: v for k, v in (publication or {}).items() if k in PUB_FIELDS and v not in (None, "")}
    if "published" in pub:
        pub["published"] = full_date(pub["published"])
    if event == "刊出":
        pub.setdefault("published", date)

    # ---- submission history on the unit
    files = s.files(code)
    subs = files["submissions"]
    entry = next((x for x in reversed(subs) if x.get("venue") == venue and x.get("status") not in ("退稿", "撤稿")), None)
    if event == "審查中" or entry is None:
        entry = {"venue": venue, "submitted": date}
        subs.append(entry)
    entry["status"] = event
    entry.setdefault("events", []).append({"date": date, "status": event, **({"note": note} if note else {})})
    if manuscript_id:
        entry["manuscriptId"] = manuscript_id
    if note:
        entry["note"] = note
    if event in ("接受", "退稿", "撤稿"):
        entry["decided"] = date
    entry.update(pub)
    s.write(f"units/{u['id']}/files.yaml", files)

    # ---- unit status and steps
    have = set(u.get("steps") or [])
    fields: dict[str, Any] = {"venue": venue}
    if event == "審查中":
        have |= set(steps[: steps.index("投出") + 1]) if "投出" in steps else set()
        fields["status"] = "審查中"
    elif event == "修改後再審":
        fields["status"] = "修改中"
    elif event == "接受":
        have |= {"審查回覆"} if "審查回覆" in steps else set()
        fields["status"] = "已接受"
    elif event == "刊出":
        have = set(steps)
        fields["status"] = "已刊"
        fields["publication"] = {"venue": venue, **pub, "citation": citation(venue, pub)}
    else:  # 退稿、撤稿
        have -= {"投出", "審查回覆", "刊出"}
        fields["status"] = "待投"
    fields["steps"] = [x for x in steps if x in have]
    s.update_unit(code, fields, by=by, label=f"{ucode}：{venue}{event}")

    # ---- slot
    venues = s.read("venues.yaml", []) or []
    i = _slot_index(venues, venue)
    if i is None:
        return {"slot": None, "note": "槽位表沒有這個刊物，只記在單位上；可用 upsert_venue 新增後再記一次。"}
    v = venues[i]
    before = {k: v.get(k) for k in ("status", "current", "currentUnit", "since", "availableFrom")}
    holds = v.get("currentUnit") == ucode or (not v.get("currentUnit") and ucode in str(v.get("current") or ""))
    hist = v.setdefault("history", [])

    def release(result: str, cooldown: bool) -> None:
        h = next((x for x in hist if x.get("unit") == ucode and not x.get("closed")), None)
        if h is None:
            h = {"unit": ucode, "title": u.get("title"), "submitted": entry.get("submitted")}
            hist.append(h)
        h.update({"result": result, "date": date, **pub})
        if result in ("刊出", "退稿", "撤稿"):
            h["closed"] = True
        months = int(v.get("cooldownMonths") or 0) if cooldown else 0
        avail = add_months(date, months) if months else date
        v.update({"current": "", "currentUnit": "", "since": date, "availableFrom": avail,
                  "status": "冷卻中" if months and avail > today() else "空槽"})
        if str(v.get("next") or "").startswith(ucode):
            v["next"] = "待定"

    rule = v.get("release") or "刊出"
    if event == "審查中":
        v.update({"status": "審查中", "current": f"{ucode} {u.get('title', '')}", "currentUnit": ucode, "since": date,
                  "availableFrom": ""})
        hist.append({"unit": ucode, "title": u.get("title"), "submitted": date})
    elif event == "修改後再審":
        pass
    elif event == "接受":
        if rule == "接受" and holds:
            release("接受", True)
        elif holds:
            v.update({"status": "已接受", "since": date})
    elif event == "刊出":
        if holds:
            release("刊出", True)
        else:  # slot already released at acceptance: close the history line and fill in 卷期
            h = next((x for x in hist if x.get("unit") == ucode and not x.get("closed")), None)
            if h:
                h.update({"result": "刊出", "date": date, "closed": True, **pub})
    else:
        if holds:
            release(event, False)
    after = {k: v.get(k) for k in before}
    s.write("venues.yaml", venues)
    s.log(by, "venues", v.get("id") or v.get("name"), f"{v.get('name')}：{ucode}{event}", before, after)
    s.after_write(f"{v.get('name')}：{ucode}{event}")
    return {"slot": {k: v.get(k) for k in ("name", "status", "current", "since", "availableFrom", "next")}}


def update_submission(s: Store, code: str, venue: str, fields: dict, by: str = "AI") -> dict:
    """Correct or complete the latest submission record for a venue (dates, 稿件編號, 卷期) without status side effects."""
    u = s.find_unit(code)
    files = s.files(code)
    entry = next((x for x in reversed(files["submissions"]) if x.get("venue") == venue), None)
    if entry is None:
        raise WorkbenchError(f"{u.get('code')} 沒有投 {venue} 的紀錄")
    before = {k: entry.get(k) for k in fields}
    for k, v in fields.items():
        if k in ("submitted", "decided", "published") and v:
            v = full_date(v)
        entry[k] = v
    s.write(f"units/{u['id']}/files.yaml", files)
    if u.get("status") == "已刊" and any(k in PUB_FIELDS for k in fields):
        pub = {k: entry.get(k) for k in PUB_FIELDS if entry.get(k)}
        s.update_unit(code, {"publication": {"venue": venue, **pub, "citation": citation(venue, pub)}}, by=by,
                      label=f"{u.get('code')}：刊出資訊")
    venues = s.read("venues.yaml", []) or []
    i = _slot_index(venues, venue)
    if i is not None:
        for h in venues[i].get("history", []):
            if h.get("unit") == u.get("code"):
                h.update({k: v for k, v in fields.items() if k in PUB_FIELDS or k == "submitted"})
        s.write("venues.yaml", venues)
    s.log(by, "files", u["id"], f"{u.get('code')}：修正{venue}投稿紀錄", before, fields)
    s.after_write(f"{u.get('code')}：修正{venue}投稿紀錄")
    return entry


def effective_status(v: dict, on: str | None = None) -> str:
    st = v.get("status") or ""
    if st == "冷卻中" and (v.get("availableFrom") or "9999") <= (on or today()):
        return "空槽"
    return st
