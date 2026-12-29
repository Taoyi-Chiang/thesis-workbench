"""Derived state: status from steps, quarters, blockers, capacity, actions, risks, continuity briefing."""
from __future__ import annotations

import datetime as _dt
import re
from typing import Any

from .store import Store, WorkbenchError, strip_front
from .submissions import effective_status


def _date(s: str | None) -> _dt.date | None:
    if not s:
        return None
    s = str(s).strip()
    try:
        return _dt.date.fromisoformat(s[:10])
    except ValueError:
        m = re.match(r"^(\d{4})-(\d{1,2})$", s)
        return _dt.date(int(m.group(1)), int(m.group(2)), 1) if m else None


def quarter_of(d: _dt.date | str | None) -> str:
    if isinstance(d, str):
        d = _date(d)
    if not d:
        return ""
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def quarters(start: str, end: str) -> list[str]:
    s, e = _date(start), _date(end)
    if not s or not e:
        return []
    out, y, q = [], s.year, (s.month - 1) // 3 + 1
    while (y, q) <= (e.year, (e.month - 1) // 3 + 1):
        out.append(f"{y}Q{q}")
        q += 1
        if q == 5:
            y, q = y + 1, 1
    return out


class View:
    """Everything computed from one snapshot of the project."""

    def __init__(self, store: Store, today: _dt.date | None = None):
        self.s = store
        self.p = store.project()
        self.today = today or _dt.date.today()
        self.units = store.units()
        self.venues = store.table("venues")
        for v in self.venues:
            v["effectiveStatus"] = effective_status(v, (today or _dt.date.today()).isoformat())
        self.tasks = store.table("tasks")
        self.miles = sorted(store.table("milestones"), key=lambda m: str(m.get("date", "")))
        self.steps: list[str] = list(self.p["steps"])
        self.done = set(self.p["doneStatuses"])
        self.Q = quarters(self.p.get("start") or self.today.isoformat(), self.p.get("end") or self.today.isoformat())
        self.curQ = quarter_of(self.today)
        if self.Q and self.curQ < self.Q[0]:
            self.near = self.Q[:2]
        else:
            i = self.Q.index(self.curQ) if self.curQ in self.Q else len(self.Q)
            self.near = [self.curQ] + self.Q[i + 1:i + 2]
        from .pool import topic_tags
        self.ttags = topic_tags(store)
        self.series = store.read("pool/series.yaml", {}) or {}
        ss = self.p["stepStatus"]
        first_done = next((i for i, st in enumerate(ss) if st in self.done), len(self.steps))
        self.writing_steps = max(1, first_done)

    # ---------- unit helpers ----------
    def status_from_steps(self, steps: list[str]) -> str:
        idx = [self.steps.index(x) for x in steps if x in self.steps]
        top = max(idx) if idx else -1
        ss = self.p["stepStatus"]
        return ss[min(top + 1, len(ss) - 1)]

    def next_step(self, u: dict) -> str:
        have = set(u.get("steps") or [])
        return next((x for x in self.steps if x not in have), "")

    def progress(self, u: dict) -> int:
        return round(len(u.get("steps") or []) / max(1, len(self.steps)) * 100)

    def is_open(self, u: dict) -> bool:
        return u.get("status") not in self.done and u.get("status") != "延後"

    def late(self, u: dict) -> bool:
        q = u.get("quarter") or ""
        return bool(q) and q < self.curQ and self.is_open(u)

    def blockers(self, u: dict, all_: bool = False) -> list[str]:
        if not self.is_open(u):
            return []
        q = u.get("quarter") or ""
        if not all_ and q and self.near and q > self.near[-1]:
            return []
        out = []
        for t in self.tasks:
            if t.get("done"):
                continue
            ty = t.get("type")
            if ty == "流程建置" and t.get("pipeline") and t.get("pipeline") == u.get("pipeline") and not (u.get("steps") or []):
                out.append("等流程建置：" + str(t.get("title", "")).replace("建置：", ""))
            if ty in ("借書", "語言") and u.get("code") in (t.get("units") or []):
                out.append("等" + str(t.get("title", "")).replace("借齊或補足：", ""))
        return out

    def venue_by(self, name: str) -> dict | None:
        n = re.sub(r"[《》〈〉*\s]", "", str(name or ""))
        if not n:
            return None
        for v in self.venues:
            if re.sub(r"[《》〈〉*\s]", "", str(v.get("name", ""))) == n or v.get("id") == name:
                return v
        return None

    def _next_fits(self, v: dict) -> bool:
        """The slot's planned next paper is still meant for this slot (not sent or assigned elsewhere)."""
        code = str(v.get("next") or "").split()[0] if v.get("next") else ""
        u = next((x for x in self.units if x.get("code") == code), None)
        if u is None:
            return True
        norm = lambda t: re.sub(r"[《》〈〉*\s]", "", str(t or ""))
        if u.get("venue") and norm(u.get("venue")) != norm(v.get("name")):
            return False
        return u.get("status") not in ("審查中", "已接受", "已刊")

    # ---------- slot matching: submit as soon as a suitable slot is free ----------
    def levels_for(self, u: dict) -> list[str]:
        """Preferred venue levels for a unit: its own `levels`, else the first slotPolicy rule whose tag it carries, else default."""
        if u.get("levels"):
            return list(u["levels"])
        pol = self.p.get("slotPolicy") or {}
        tags = self.tags(u)
        for r in pol.get("rules") or []:
            if r.get("tag") in tags:
                return list(r.get("levels") or [])
        ladder = list(pol.get("ladder") or [])
        v = self.venue_by(u.get("venue")) if u.get("venue") else None
        if ladder and v is not None:  # same level as the planned venue, then the levels below it
            lv = str(v.get("level") or "")
            i = next((k for k, l in enumerate(ladder) if l in lv), None)
            if i is not None:
                return ladder[i:]
        return list(pol.get("default") or [])

    def slot_types_for(self, u: dict) -> tuple[str, ...]:
        return ("中文期刊",) if (u.get("lang") or "中") == "中" else ("西文期刊",)

    def free_slots(self) -> list[dict]:
        busy = {re.sub(r"[《》〈〉*\s]", "", str(u.get("venue") or "")) for u in self.units if u.get("status") == "待投"}
        out = []
        for v in self.venues:
            if v.get("effectiveStatus") != "空槽":
                continue
            out.append({**v, "reserved": re.sub(r"[《》〈〉*\s]", "", str(v.get("name"))) in busy})
        return out

    def match_slots(self, u: dict, limit: int = 5) -> list[dict]:
        """Free slots a unit could go to now, best first: preferred level order, then slots already planning this unit."""
        levels = self.levels_for(u)
        types = self.slot_types_for(u)
        exclude = [x for x in (u.get("excludeLevels") or [])]
        cands = []
        for v in self.free_slots():
            if v.get("type") not in types or v["reserved"]:
                continue
            lv = str(v.get("level") or "")
            if any(x in lv for x in exclude):
                continue
            if levels and v.get("type") == "中文期刊":
                rank = next((i for i, l in enumerate(levels) if l in lv), None)
                if rank is None:
                    continue
            else:
                rank = 0
            planned = str(v.get("next") or "").startswith(str(u.get("code")))
            cands.append((rank, 0 if planned else 1, v.get("order", 999), v))
        cands.sort(key=lambda x: x[:3])
        return [{"name": v.get("name"), "level": v.get("level"), "time": v.get("time"), "planned": p == 0}
                for _, p, _, v in cands[:limit]]

    def slot_plan(self) -> dict:
        """Ready units without a free slot get suggestions; free slots get the nearest-to-ready matching unit."""
        ready, upcoming = [], []
        for u in self.units:
            if u.get("status") == "待投":
                v = self.venue_by(u.get("venue"))
                free = v is not None and v.get("effectiveStatus") in ("空槽", "待投") and (
                    not v.get("currentUnit") or v.get("currentUnit") == u.get("code"))
                ready.append({"code": u.get("code"), "venue": u.get("venue"), "venueFree": free,
                              "levels": self.levels_for(u), "suggest": [] if free else self.match_slots(u)})
        writing = [u for u in self.units if self.is_open(u) and u.get("status") != "提案"]
        writing.sort(key=lambda u: (-len(u.get("steps") or []), u.get("quarter") or "9"))
        taken = {re.sub(r"[《》〈〉*\s]", "", str(u.get("venue") or "")) for u in self.units if u.get("status") in ("待投", "寫作中", "架構中")}
        for v in self.free_slots():
            if v["reserved"] or v.get("type") not in ("中文期刊", "西文期刊"):
                continue
            key = re.sub(r"[《》〈〉*\s]", "", str(v.get("name")))
            if key in taken:
                continue
            def committed_elsewhere(u: dict) -> bool:
                if not u.get("venue"):
                    return False
                if re.sub(r"[《》〈〉*\s]", "", str(u["venue"])) == key:
                    return False
                w = self.venue_by(u["venue"])
                if w is None:
                    return False
                if w.get("type") not in ("中文期刊", "西文期刊"):
                    return True  # a conference or a book
                return w.get("effectiveStatus") not in ("審查中", "已接受", "冷卻中") or w.get("currentUnit") in ("", None, u.get("code"))

            fit = [u for u in writing if not committed_elsewhere(u) and v.get("type") in self.slot_types_for(u)
                   and (v.get("type") != "中文期刊" or not self.levels_for(u) or any(l in str(v.get("level") or "") for l in self.levels_for(u)))
                   and not any(x in str(v.get("level") or "") for x in (u.get("excludeLevels") or []))]
            upcoming.append({"slot": v.get("name"), "level": v.get("level"),
                             "nearest": [{"code": u.get("code"), "status": u.get("status"), "next": self.next_step(u),
                                          "quarter": u.get("quarter")} for u in fit[:3]]})
        return {"ready": ready, "freeSlots": upcoming}

    def days_until(self, s: str | None) -> int | None:
        d = _date(s)
        return None if d is None else (d - self.today).days

    # ---------- project level ----------
    def capacity(self) -> dict:
        p = self.p
        end = _date(p.get("end"))
        start = _date(p.get("start")) or self.today
        if not end:
            return {"avail": None, "need": None, "gap": None}
        frm = max(self.today, start)
        total = max(1, (end - start).days)
        left = max(0, (end - frm).days)
        avail = round(left / 7 * float(p["writingDaysPerWeek"]) - float(p["fixedDays"]) * left / total)
        need = 0.0
        rev = float(p.get("revisionDaysPerUnit", 2))
        for u in self.units:
            if u.get("status") == "延後":
                continue
            d = float(u.get("days") or 0)
            if u.get("status") not in self.done:
                r = 1 - len(u.get("steps") or []) / self.writing_steps
                need += d * max(0.0, min(1.0, r))
            if u.get("status") != "已刊":
                need += rev
        need = round(need)
        return {"avail": avail, "need": need, "gap": need - avail}

    def burn(self) -> list[dict]:
        """Baseline / current / actual finished units per quarter."""
        rows, base_cum, cur_cum = [], 0, 0
        for q in self.Q:
            b = sum(1 for u in self.units if (u.get("baseQuarter") or u.get("quarter")) == q)
            c = sum(1 for u in self.units if u.get("quarter") == q)
            base_cum += b
            cur_cum += c
            done = sum(1 for u in self.units if u.get("doneAt") and quarter_of(u["doneAt"]) <= q) if q <= self.curQ else None
            rows.append({"quarter": q, "baseline": base_cum, "current": cur_cum, "actual": done})
        return rows

    def actions(self) -> list[dict]:
        A, seen = [], set()
        for m in self.miles:
            if m.get("done"):
                continue
            n = self.days_until(m.get("date"))
            if n is not None and -7 <= n <= 45:
                A.append({"tag": "已過" if n < 0 else f"{n}日後", "urgent": n <= 14, "kind": "milestone", "id": m.get("id"),
                          "text": f"里程碑：{m.get('title')}" + (f"（{m['note']}）" if m.get("note") else "")})
        for t in self.tasks:
            if t.get("done") or not t.get("due"):
                continue
            n = self.days_until(t["due"])
            if n is not None and n <= 30 and t.get("id") not in seen:
                seen.add(t.get("id"))
                A.append({"tag": "逾期" if n < 0 else f"{n}日後", "urgent": n < 0, "kind": "task", "id": t.get("id"), "text": t.get("title")})
        for u in self.units:
            if u.get("status") == "待投":
                v = self.venue_by(u.get("venue"))
                txt = f"{u.get('code')} 已可投出" + (f"，擬投{u['venue']}" if u.get("venue") else "，尚未選定槽位")
                if v is not None:
                    st = v["effectiveStatus"]
                    other = v.get("currentUnit") and v.get("currentUnit") != u.get("code")
                    if st in ("審查中", "已接受") and (other or (v.get("current") and u.get("code") not in str(v.get("current")))):
                        txt += f"；該槽位目前有稿（{v.get('current') or v.get('currentUnit')}），需換刊或等候"
                    elif st == "冷卻中":
                        txt += f"；該槽位{v.get('availableFrom')}之後才能再投"
                busy_now = v is None or v["effectiveStatus"] in ("審查中", "已接受", "冷卻中") and v.get("currentUnit") not in (None, "", u.get("code"))
                if busy_now or not u.get("venue"):
                    alt = self.match_slots(u, 3)
                    if alt:
                        txt += "；可改投：" + "、".join(f"{a['name']}（{a['level']}）" for a in alt)
                A.append({"tag": "投稿", "urgent": True, "kind": "unit", "id": u["id"], "text": txt})
        ready = {re.sub(r"[《》〈〉*\s]", "", str(u.get("venue") or "")) for u in self.units if u.get("status") == "待投"}
        for v in self.venues:
            if v.get("status") == "冷卻中" and v["effectiveStatus"] == "空槽":
                A.append({"tag": "槽位", "urgent": False, "kind": "venue", "id": v.get("id"),
                          "text": f"{v.get('name')}冷卻期已滿（{v.get('availableFrom')}），可投下一篇" + (f"：排定{v['next']}" if v.get("next") and v["next"] != "待定" else "")})
        idle = [v for v in self.venues if v.get("status") == "空槽" and v.get("type") in ("中文期刊", "西文期刊")
                and str(v.get("next") or "") and not str(v.get("next")).startswith(("備選", "待定"))
                and re.sub(r"[《》〈〉*\s]", "", str(v.get("name"))) not in ready and self._next_fits(v)]
        if idle:
            A.append({"tag": "槽位", "urgent": False, "kind": "venue", "id": "",
                      "text": f"{len(idle)}個期刊槽位空著，排定的下一篇是" + "、".join(str(v.get("next")) for v in idle[:5])})
        focus = self.near[0] if self.near else self.curQ
        before_start = focus != self.curQ
        for u in self.units:
            if (u.get("quarter") == focus or self.late(u)) and self.is_open(u):
                b = self.blockers(u)
                txt = f"{u.get('code')} {str(u.get('title', ''))[:26]}：" + ("受阻，" + b[0] if b else f"下一步「{self.next_step(u)}」")
                tag = "逾期" if self.late(u) else ("首季" if before_start else "本季")
                A.append({"tag": tag, "urgent": self.late(u), "kind": "unit", "id": u["id"], "text": txt})
        if len(self.near) > 1:
            nq = self.near[1]
            for t in self.tasks:
                if not t.get("done") and t.get("type") == "流程建置" and quarter_of(t.get("due")) == nq and t.get("id") not in seen:
                    seen.add(t.get("id"))
                    A.append({"tag": "下季準備", "urgent": False, "kind": "task", "id": t.get("id"), "text": t.get("title")})
        return A

    def risks(self) -> list[dict]:
        R = []
        c = self.capacity()
        if c["gap"] is not None and c["gap"] > 0:
            R.append({"level": "high", "text": f"容量不足：剩餘工作約{c['need']}日，可用約{c['avail']}日，差{c['gap']}日。可把可延後的單位移到期滿之後。"})
        L = [u for u in self.units if self.late(u)]
        if L:
            R.append({"level": "high", "text": f"{len(L)}個單位已過預定季度仍未寫完：" + "、".join(str(u.get("code")) for u in L) + "。"})
        B = [u for u in self.units if self.blockers(u) and (u.get("quarter") or "") <= (self.near[-1] if self.near else "")]
        if B:
            R.append({"level": "mid", "text": f"{len(B)}個近期單位受阻：" + "、".join(str(u.get("code")) for u in B) + "。先完成對應的流程建置或借書。"})
        for v in self.venues:
            n = self.days_until(v.get("since"))
            if v.get("status") == "審查中" and n is not None and n < -180:
                R.append({"level": "mid", "text": f"{v.get('name')}審查已逾半年，可去信詢問進度。"})
        T = [t for t in self.tasks if not t.get("done") and t.get("due") and (self.days_until(t["due"]) or 0) < 0]
        if T:
            R.append({"level": "mid", "text": f"{len(T)}項待辦已過期。"})
        cal = self.p.get("calibration") or {}
        n = self.days_until(cal.get("date"))
        if cal and n is not None and -30 <= n <= 45:
            cq = [u for u in self.units if u.get("quarter") == cal.get("quarter")]
            cd = sum(1 for u in cq if u.get("status") in self.done)
            R.append({"level": "ok" if cd >= int(cal.get("ok", 0)) else "high",
                      "text": f"速度校準（{cal['date']}）：{cal.get('quarter')}排定{len(cq)}個，已寫完{cd}個，需{cal.get('ok')}個。"})
        pending = sum(sum(1 for e in self.s.list_items(u["id"], "evidence") if e.get("status") == "待核") for u in self.units)
        if pending:
            R.append({"level": "low", "text": f"全專案共有{pending}則引文待核，可排入每月待核批次。"})
        return R

    def overview(self) -> dict:
        by_status: dict[str, int] = {}
        for u in self.units:
            by_status[u.get("status", "")] = by_status.get(u.get("status", ""), 0) + 1
        done_n = sum(1 for u in self.units if u.get("status") in self.done)
        next_m = next((m for m in self.miles if not m.get("done") and (self.days_until(m.get("date")) or -1) >= 0), None)
        return {
            "title": self.p.get("title"), "today": self.today.isoformat(), "currentQuarter": self.curQ,
            "period": [self.p.get("start"), self.p.get("end")],
            "units": len(self.units), "finished": done_n, "byStatus": by_status,
            "capacity": self.capacity(),
            "nextMilestone": next_m and {"title": next_m.get("title"), "date": next_m.get("date"), "inDays": self.days_until(next_m.get("date"))},
            "actions": self.actions(), "risks": self.risks(),
            "inReview": [{"venue": v.get("name"), "paper": v.get("current"), "since": v.get("since"), "status": v.get("status")}
                         for v in self.venues if v.get("status") in ("審查中", "已接受")],
            "cooling": [{"venue": v.get("name"), "availableFrom": v.get("availableFrom"), "next": v.get("next")}
                        for v in self.venues if v["effectiveStatus"] == "冷卻中"],
        }

    def tags(self, u: dict) -> list[str]:
        from .pool import unit_tags
        return unit_tags(u, self.ttags, self.series)

    def unit_row(self, u: dict) -> dict:
        return {"id": u["id"], "code": u.get("code"), "title": u.get("title"), "status": u.get("status"), "tags": self.tags(u),
                "quarter": u.get("quarter"), "venue": u.get("venue"), "next": self.next_step(u),
                "progress": self.progress(u), "blocked": bool(self.blockers(u)), "late": self.late(u)}

    def resume(self, code: str) -> dict:
        """Continuity briefing: everything needed to pick a unit up where it was left."""
        u = self.s.find_unit(code)
        uid = u["id"]
        ev = self.s.list_items(uid, "evidence")
        lit = self.s.list_items(uid, "literature")
        fws = self.s.frameworks(uid)
        latest = None
        if fws:
            fw = self.s.read_framework(uid)
            text = strip_front(fw["content"])
            latest = {"version": fw["version"], "chars": len(text), "head": text[:1500] + ("……" if len(text) > 1500 else "")}
        related = [t for t in self.tasks if u.get("code") in (t.get("units") or []) or (t.get("pipeline") and t.get("pipeline") == u.get("pipeline"))]
        v = self.venue_by(u.get("venue"))
        return {
            "unit": {k: u.get(k) for k in ("id", "code", "title", "status", "steps", "quarter", "baseQuarter", "venue", "pipeline", "kind", "days", "lang", "after", "topics", "notes", "handoff", "handoffAt", "doneAt", "publication")},
            "tags": self.tags(u),
            "nextStep": self.next_step(u),
            "blockers": self.blockers(u, all_=True),
            "late": self.late(u),
            "venue": v and {k: v.get(k) for k in ("name", "type", "level", "time", "status", "effectiveStatus", "current", "next", "cooldownMonths", "release", "availableFrom")},
            "evidence": {"total": len(ev), "pending": [e for e in ev if e.get("status") == "待核"][:30]},
            "literature": {"total": len(lit), "recent": lit[-8:]},
            "frameworks": [f["version"] for f in fws],
            "latestFramework": latest,
            "files": {k: v for k, v in self.s.files(uid).items() if k in ("links", "submissions", "reviews")},
            "fileStatus": __import__("thesis_workbench.filetrack", fromlist=["status"]).status(self.s, uid),
            "journal": self.s.journal_entries(uid, 3),
            "tasks": [{k: t.get(k) for k in ("id", "title", "type", "due", "done")} for t in related],
            "log": [{k: e.get(k) for k in ("at", "by", "label")} for e in self.s.recent_log(8, target=uid)],
            "rulesFile": "rules.md" if self.s.rules() else None,
            "workflows": self.s.workflows_for(self.next_step(u), "收工"),
        }
