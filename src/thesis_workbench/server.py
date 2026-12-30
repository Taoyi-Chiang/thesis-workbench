"""MCP server: lets an AI agent run a long-term writing project stored as YAML/Markdown."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

try:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server
except ImportError:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server

from . import filetrack, pool, prose, site, style, submissions
from .logic import View
from .store import Store, WorkbenchError

INSTRUCTIONS = """論文工作台：以專案管理方式經營一組長期寫作計畫（博士論文、期刊論文、會議稿）。
資料是使用者電腦上的一個資料夾，YAML 與 Markdown，用 git 記錄歷史。

發想新題目時，先呼叫 pool_context，照其中的步驟找材料、寫題目，用 add_candidates 存成 #候選，使用者選定後用 promote_topic 排入時程。

專案若有 workflows/（專案自己的工作流程，例如要用哪些檢索工具、檔案放哪裡），各工具回傳的 workflows 會列出當下該讀的流程，用 get_workflow 讀全文後照做。

用其他 MCP（例如 Word、Jupyter）新增或修改檔案後，立刻呼叫 record_edit 記下路徑、工具與改動摘要；開工前可用 scan_files 檢查有沒有在工作台外被改過的檔。

延續性工作的固定做法：
1. 開始處理某個寫作單位之前，先呼叫 resume_unit，讀交接、最近日誌、待核引文與最新架構，從上次停下的地方接著做。
2. 工作過程中把材料寫回專案：引文用 add_evidence，二手研究用 add_literature，架構與寫作指引用 save_framework，稿件路徑與投稿用 add_file／record_submission。
3. 結束前呼叫 write_journal，寫下這次完成了什麼，以及下一次從哪裡接著做（handoff）。
4. 產出架構或寫作指引前，先呼叫 draft_context，遵守其中 rules.md 的寫作規範；卷頁不確定時標「待核」，不可編造。
5. 修改稿件文字時（中文 zh、英文 en、法文 fr 做法相同），先呼叫 get_guide(lang)，再用 plan_revision 量整篇並抽出這次要改的位置，只改抽到而且文意允許的地方。改完用 compare_revision 比對前後、check_prose 查規則、style_after 看統計。
"""

mcp = _Server("thesis-workbench", instructions=INSTRUCTIONS)

_state: dict[str, Any] = {"root": os.environ.get("WORKBENCH_DIR", "")}
BY = os.environ.get("WORKBENCH_AGENT", "AI")


def _store() -> Store:
    root = _state.get("root")
    if not root:
        raise WorkbenchError("尚未指定專案資料夾。請設定 WORKBENCH_DIR，或先呼叫 init_project / open_project。")
    return Store(root)


def _view() -> View:
    return View(_store())


def _err(e: Exception) -> dict:
    return {"error": str(e)}


# ---------------------------------------------------------------- project
@mcp.tool()
def open_project(path: str) -> dict:
    """切換到另一個工作台專案資料夾（含 workbench.yaml）。"""
    try:
        s = Store(path)
        _state["root"] = str(s.root)
        return {"ok": True, "root": str(s.root), "title": s.project().get("title")}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def init_project(path: str, title: str = "論文工作台", owner: str = "", start: str = "", end: str = "") -> dict:
    """在 path 建立新的寫作專案（workbench.yaml、rules.md、units/ 等），並切換過去。start、end 為 YYYY-MM-DD。"""
    try:
        from .store import init_project as _init
        root = _init(path, title=title, owner=owner, start=start, end=end)
        _state["root"] = str(root)
        return {"ok": True, "root": str(root), "next": "用 update_project 設定容量與步驟，用 add_unit 新增寫作單位，並改寫 rules.md。"}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def workbench_overview() -> dict:
    """專案總覽：今天、本季、各狀態篇數、容量（可用日與剩餘工作日）、下一個里程碑、近期行動、風險、在審稿件。每次開工先看這裡。"""
    try:
        return _view().overview()
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def update_project(fields: dict) -> dict:
    """修改 workbench.yaml 的欄位，例如 writingDaysPerWeek、fixedDays、end、steps、calibration、autoCommit。"""
    try:
        return {"ok": True, "project": _store().update_project(fields, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def get_rules() -> dict:
    """讀取 rules.md（使用者的寫作規範）。產出或修改任何稿件文字前都要先讀。"""
    try:
        return {"rules": _store().rules()}
    except WorkbenchError as e:
        return _err(e)


# ---------------------------------------------------------------- revising prose
def _guides() -> Path:
    return _store().root / "guides"


@mcp.tool()
def get_guide(lang: str) -> dict:
    """讀某個語言的改稿指引（guides/common.yaml 加 guides/<lang>.yaml）。改該語言的稿件前先讀。lang 例：en、fr。"""
    try:
        return prose.guide_for_ai(_guides(), lang)
    except (WorkbenchError, ValueError) as e:
        return _err(e)


@mcp.tool()
def check_prose(text: str, lang: str) -> dict:
    """用程式檢查一段文字（段落之間空一行），依 guides/<lang>.yaml 的 checks（zh、en、fr）。must 要改；look 只是請回頭看一眼，可能本來就對，不必為了清空而改寫；stats 是句長，不是目標。"""
    try:
        return prose.check(text, prose.checks_for(_guides(), lang), lang)
    except (WorkbenchError, ValueError) as e:
        return _err(e)


@mcp.tool()
def compare_revision(before: str, after: str, lang: str) -> dict:
    """比對改稿前後：引文、漢字、數字、註腳號、書名有沒有遺失或多出來（lost、added），推測詞與否定詞的數目有沒有變。ok 為 false 時逐項說明或改回。"""
    try:
        if lang not in prose.ABBR:
            raise ValueError(f"程式比對目前只支援 {'、'.join(prose.ABBR)}。")
        return prose.compare(before, after, lang)
    except (WorkbenchError, ValueError) as e:
        return _err(e)


def _style(lang: str) -> tuple[dict, dict, Path]:
    """Guide, profile and corpus folder of one language."""
    if lang not in style.LANG:
        raise ValueError(f"目前支援 {'、'.join(style.LANG)}。")
    guide, folder = prose.load_guide(_guides(), lang)[lang], _guides() / "style"
    f = folder / f"{lang}.json"
    if not f.exists():
        raise ValueError(f"還沒有 {lang} 的統計母本。把範本文字存成 guides/style/{lang}/*.txt，再呼叫 build_style_profile。")
    return guide, json.loads(f.read_text(encoding="utf-8")), folder / lang


@mcp.tool()
def plan_revision(lang: str, path: str = "", text: str = "", seed: int = 0) -> dict:
    """改稿前用：把整篇稿子和範本學者的原文做統計比較，再由程式隨機分配這次要看的地方。path 給 .docx、.md、.txt 的完整路徑（不必貼全文），或用 text。
    reduce 是用得比範本多的詞：above 是超出的處數（目標從範本自己的變動範圍隨機抽），revise 是這一輪要看的處數（有上限，不求一次改完），places 依序看，文意需要的就跳過、看下一處。
    common 是「的、the、de」這類語法詞，只反映句子的樣子，不逐字替換。
    scarce 是用得少的詞，只供參考：推論裡本來有這層關係才寫出來，不為湊數添加。rhythm 是全篇句子的長短。
    paragraphsToRead 是這次抽中的段落：modelRhythm 是範本裡一段的句長，moves 是隨機抽出的兩式筆法，適用才用。untouched 的段落不動。
    seed 留 0 每次重抽；填上次回傳的 seed 會得到同一份分配。"""
    try:
        guide, profile, corpus = _style(lang)
        paras = style.read_paragraphs(text, path, lang)
        ex = (guide.get("exemplar") or {}).get("moves") or []
        out = style.plan(paras, profile, ex, seed, (guide.get("checks") or {}).get("random"))
        if corpus.is_dir():
            out["sharedWithModel"] = style.overlap(paras, corpus, lang)
        return out
    except (WorkbenchError, ValueError) as e:
        return _err(e)


@mcp.tool()
def style_after(lang: str, before: str, after: str) -> dict:
    """改稿後用：比較改稿前後兩個檔（完整路徑）與範本的距離。settled 是回到範圍內的，still 是仍在範圍外的，new 是這次改出來的新偏差，有 new 就回頭看是不是改過頭。"""
    try:
        _, profile, corpus = _style(lang)
        b, a = (style.read_paragraphs(path=x, lang=lang) for x in (before, after))
        out = style.before_after(b, a, profile)
        if corpus.is_dir():
            out["sharedWithModel"] = style.overlap(a, corpus, lang)
        return out
    except (WorkbenchError, ValueError) as e:
        return _err(e)


@mcp.tool()
def build_style_profile(lang: str) -> dict:
    """由 guides/style/<lang>/*.txt（每部書一個檔，段落之間空一行）重算統計母本，存成 guides/style/<lang>.json（只存數字，不存原文）。
    要量的詞寫在 guides/<lang>.yaml 的 checks.features。檔名以 _ 開頭的只用來放寬變動範圍，不當節奏範本。換範本或改 features 之後才需要。"""
    try:
        if lang not in style.LANG:
            raise ValueError(f"目前支援 {'、'.join(style.LANG)}。")
        feats = (prose.load_guide(_guides(), lang)[lang].get("checks") or {}).get("features") or {}
        p = style.build_profile(_guides() / "style" / lang, feats, lang)
        style.save_profile(p, _guides() / "style" / f"{lang}.json")
        return {"ok": True, "features": len(feats), "sources": [{"name": s["name"], "size": s["chars"], "paragraphs": len(s["paras"])} for s in p["sources"]]}
    except (WorkbenchError, ValueError) as e:
        return _err(e)


@mcp.tool()
def plan_details() -> dict:
    """規劃細節：原則、共用流程、單篇生產流程、每月例行、速度校準、逐季基準與實際累計。"""
    try:
        v = _view()
        p = v.p
        return {k: p.get(k) for k in ("principles", "pipelines", "production", "routine", "calibration", "steps", "kinds",
                                       "writingDaysPerWeek", "fixedDays", "start", "end")} | {"burn": v.burn()}
    except WorkbenchError as e:
        return _err(e)


# ---------------------------------------------------------------- units
@mcp.tool()
def list_units(status: str = "", quarter: str = "", text: str = "", tag: str = "") -> dict:
    """列出寫作單位（代號、題目、狀態、標籤、季度、擬投、下一步、進度、是否受阻或逾期）。可用 status、quarter（如 2027Q2）、
    text 或 tag（單位的標籤來自它的題目，可寫「#唐代」）篩選。"""
    try:
        v = _view()
        rows = [v.unit_row(u) for u in v.units]
        if status:
            rows = [r for r in rows if r["status"] == status]
        if quarter:
            rows = [r for r in rows if r["quarter"] == quarter]
        if text:
            rows = [r for r in rows if text in f"{r['code']}{r['title']}{r['venue']}"]
        if tag:
            want = (pool.parse_tags(tag) or [""])[0]
            rows = [r for r in rows if want in r["tags"]]
        return {"count": len(rows), "units": rows}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def resume_unit(code: str) -> dict:
    """延續性簡報：某單位的狀態、下一步、受阻原因、交接、最近三則日誌、待核引文、最新架構開頭、稿件與投稿紀錄、相關待辦、最近改動。開始處理一個單位前必讀。"""
    try:
        return _view().resume(code)
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def update_unit(code: str, fields: dict) -> dict:
    """修改單位欄位，例如 status、quarter、venue、title、notes、days、after、pipeline、topics、tags（單位自己的標籤，可寫「#急件」）。
    改 title（改題目）時：舊題目記進 formerTitles，占用中的槽位與投稿紀錄跟著改；這篇若是題目池某題唯一的寫作單位，題目池也跟著改。
    改 code 會一併更新所有引用（同 rename_unit）。改步驟請用 set_steps。"""
    try:
        s = _store()
        fields = {k: v for k, v in fields.items() if k not in ("id", "steps")}
        renamed = None
        if "code" in fields:
            newc = fields.pop("code")
            if str(newc) != str(s.find_unit(code).get("code")):
                renamed = s.rename_unit(code, newc, by=BY)
                code = renamed["new"]
        if "tags" in fields:
            fields["tags"] = pool.parse_tags(fields["tags"])
        u = s.update_unit(code, fields, by=BY) if fields else s.find_unit(code)
        extra = {"renamed": renamed} if renamed else {}
        if u.get("titleFollowed"):
            extra["titleFollowed"] = u["titleFollowed"]
        return {"ok": True, "unit": _view().unit_row(u), **extra}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def set_steps(code: str, done: list[str] | None = None, undone: list[str] | None = None) -> dict:
    """勾選或取消生產步驟（證據表、現代研究、寫作指引、成稿、核對與格式、投出、審查回覆、刊出）。狀態會依完成到第幾步自動推算（延後的單位不改狀態）。"""
    try:
        s = _store()
        v = View(s)
        u = s.find_unit(code)
        have = set(u.get("steps") or [])
        bad = [x for x in (done or []) + (undone or []) if x not in v.steps]
        if bad:
            return {"error": f"不認得的步驟：{bad}；可用：{v.steps}"}
        have |= set(done or [])
        have -= set(undone or [])
        steps = [x for x in v.steps if x in have]
        fields: dict[str, Any] = {"steps": steps}
        if u.get("status") != "延後":
            fields["status"] = v.status_from_steps(steps)
        u = s.update_unit(code, fields, by=BY, label=f"{u.get('code')}：步驟")
        return {"ok": True, "unit": View(s).unit_row(u)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def add_unit(code: str, title: str, fields: dict | None = None) -> dict:
    """新增寫作單位。fields 可含 quarter、venue、kind（短稿／中文長文／西文長文）、lang、pipeline、topics、after、notes、order。"""
    try:
        u = _store().add_unit({"code": code, "title": title, **(fields or {})}, by=BY)
        return {"ok": True, "unit": _view().unit_row(u)}
    except WorkbenchError as e:
        return _err(e)


# ---------------------------------------------------------------- materials
@mcp.tool()
def add_evidence(code: str, items: list[dict]) -> dict:
    """把引文加進單位的證據表。每筆可含 text（原文）、work（篇名）、source（書名）、edition（版本）、juan、page、use（用在哪一節哪一段）、note、status（待核／已核，預設待核）。"""
    try:
        added = _store().add_items(code, "evidence", items, by=BY)
        return {"ok": True, "added": [a["id"] for a in added]}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def update_evidence(code: str, evidence_id: str, fields: dict) -> dict:
    """修改一則引文，例如核對後把 status 改為已核並補上 page。"""
    try:
        return {"ok": True, "item": _store().update_item(code, "evidence", evidence_id, fields, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def list_evidence(code: str, status: str = "", text: str = "") -> dict:
    """列出單位的證據表，可用 status（待核／已核）或 text 篩選。"""
    try:
        items = _store().list_items(code, "evidence")
        if status:
            items = [x for x in items if x.get("status") == status]
        if text:
            items = [x for x in items if text in " ".join(str(v) for v in x.values())]
        return {"count": len(items), "items": items}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def add_literature(code: str, items: list[dict]) -> dict:
    """加入現代研究筆記。每筆可含 ref（完整書目）、point（直接陳述該文觀點）、use（放在哪一節的註腳）、note。"""
    try:
        added = _store().add_items(code, "literature", items, by=BY)
        return {"ok": True, "added": [a["id"] for a in added]}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def list_literature(code: str, text: str = "") -> dict:
    """列出單位的現代研究筆記。"""
    try:
        items = _store().list_items(code, "literature")
        if text:
            items = [x for x in items if text in " ".join(str(v) for v in x.values())]
        return {"count": len(items), "items": items}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def draft_context(code: str, kind: str = "架構") -> dict:
    """產出論文架構或寫作指引前取用的材料包：寫作規範、單位資料、題目池說明、證據表、文獻筆記、最新一版架構。kind 為「架構」或「寫作指引」。依此寫好後用 save_framework 存檔。"""
    try:
        s = _store()
        v = View(s)
        u = s.find_unit(code)
        topics = s.read("pool/topics.yaml", {}) or {}
        tps = [topics[t] for t in (u.get("topics") or []) if t in topics]
        latest = None
        try:
            latest = s.read_framework(code)["content"]
        except WorkbenchError:
            pass
        guide = {
            "架構": "依節排出論證次序：每節的主旨、要處理的材料與引文、需要的表格；列出待查證清單。",
            "寫作指引": "完整但未成文的文章：依文章各節排列，每段寫出主旨與要用的材料。",
        }.get(kind, "")
        return {
            "kind": kind, "how": guide, "rules": s.rules(),
            "unit": {k: u.get(k) for k in ("code", "title", "status", "venue", "lang", "kind", "notes", "handoff")},
            "venue": (lambda x: x and {k: x.get(k) for k in ("name", "type", "level", "time")})(v.venue_by(u.get("venue"))),
            "topics": tps, "evidence": s.list_items(code, "evidence"), "literature": s.list_items(code, "literature"),
            "latestFramework": latest, "journal": s.journal_entries(code, 3),
            "workflows": s.workflows_for(kind, "寫作指引" if kind != "架構" else "架構"),
        }
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def save_framework(code: str, content: str, kind: str = "架構", note: str = "") -> dict:
    """把論文架構或寫作指引存成新版本（units/<id>/frameworks/日期-kind.md），舊版保留。"""
    try:
        r = _store().save_framework(code, kind, content, by=BY, note=note)
        return {"ok": True, **r}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def get_framework(code: str, version: str = "") -> dict:
    """讀取架構或寫作指引全文；不給 version 時讀最新一版，並列出所有版本。"""
    try:
        s = _store()
        fw = s.read_framework(code, version or None)
        return {**fw, "versions": [f["version"] for f in s.frameworks(code)]}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def add_file(code: str, section: str, entry: dict) -> dict:
    """登錄檔案或連結。section：links（title、url）、reviews（path、summary）、manuscripts／notebooks／slides（path、version、note；
    改過檔案請優先用 record_edit，會一併記下修改時間）、submissions（投稿請用 record_submission）。"""
    try:
        return {"ok": True, "entry": _store().add_file_entry(code, section, entry, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def record_edit(path: str, code: str = "", tool: str = "", summary: str = "", version: str = "") -> dict:
    """記錄一個檔案被新增或修改：用其他 MCP（Word、Jupyter、投影片等）改完檔案後立刻呼叫。
    path 用完整路徑；code 可省略，工作台會依已登錄的檔案或連結的資料夾判斷屬於哪個寫作單位。
    tool 寫用了什麼（例如 Word、Jupyter），summary 寫改了什麼，version 可寫 v3、修訂稿等。
    .docx 等記為稿件，.ipynb 記為筆記本，.pptx 記為投影片，並記下檔案的修改時間與大小。"""
    try:
        return {"ok": True, **filetrack.record_edit(_store(), path, code=code, tool=tool, summary=summary, version=version, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def link_folder(code: str, path: str, patterns: list[str] | None = None, note: str = "") -> dict:
    """把一個資料夾連結到寫作單位（例如該篇的投稿資料夾、notebook 資料夾）。之後 scan_files 會在這裡找新檔與被改過的檔，
    record_edit 也能依路徑自動判斷單位。patterns 預設 *.docx、*.ipynb、*.pptx、*.tex、*.md、*.pdf、*.xlsx。"""
    try:
        return {"ok": True, **filetrack.link_folder(_store(), code, path, patterns=patterns, note=note, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def scan_files(code: str = "", record: bool = False) -> dict:
    """比對電腦上的檔案與工作台的紀錄：連結資料夾裡的新檔、紀錄之後又被改過的檔、登錄了卻找不到的檔。
    不給 code 則檢查全部單位。record=True 時把新檔與改過的檔寫進紀錄（標為「偵測」）。適合每週檢查或開工前執行。"""
    try:
        return filetrack.scan(_store(), code=code, record=record, by=BY)
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def which_unit(path: str) -> dict:
    """查一個檔案屬於哪個寫作單位（依已登錄的檔案或連結的資料夾）。"""
    try:
        u = filetrack.unit_for_path(_store(), path)
        return {"unit": u and {"code": u.get("code"), "title": u.get("title"), "status": u.get("status")}}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def match_slots(code: str = "") -> dict:
    """有空槽就投：給 code 時列出這一篇現在可投的空槽（依 slotPolicy 的期刊等級順序與單位自己的 levels／excludeLevels）；
    不給 code 時列出全部待投稿件的去處，以及每個空槽最接近完成、可以補上的稿件。"""
    try:
        v = _view()
        if code:
            u = _store().find_unit(code)
            return {"unit": u.get("code"), "levels": v.levels_for(u), "slots": v.match_slots(u, 10)}
        return v.slot_plan()
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def record_submission(code: str, venue: str, status: str = "審查中", date: str = "", note: str = "",
                      manuscript_id: str = "", volume: str = "", issue: str = "", pages: str = "",
                      doi: str = "", url: str = "") -> dict:
    """記錄投稿事件，同步單位、投稿紀錄與槽位。status：審查中、修改後再審、接受、刊出、退稿、撤稿。
    date 為事件發生日（投稿日、通知日、出刊日），可寫 YYYY-MM-DD 或 YYYY-MM，省略則為今天。
    審查中：記投稿日與稿件編號（manuscript_id），槽位占用。
    接受：單位改「已接受」；槽位若設 release=接受 就在此時釋出，否則標為已接受。
    刊出：填卷（volume）、期（issue）、頁碼（pages）、DOI，單位改已刊並產生書目；槽位釋出。
    退稿、撤稿：單位回到待投，槽位立即空出。
    槽位釋出時依 cooldownMonths（同一作者再投的間隔月數）算出 availableFrom，未到期顯示「冷卻中」，到期自動視為空槽。"""
    try:
        s = _store()
        v = View(s)
        r = submissions.record(s, v.steps, code, venue, status, date=date, note=note, manuscript_id=manuscript_id,
                               publication={"volume": volume, "issue": issue, "pages": pages, "doi": doi, "url": url},
                               by=BY)
        return {"ok": True, "unit": View(s).unit_row(s.find_unit(code)), **r}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def update_submission(code: str, venue: str, fields: dict) -> dict:
    """修正或補填某篇投某刊的最新一筆紀錄，不改狀態：submitted（投稿日）、decided（通知日）、published（出刊日）、
    manuscriptId、volume、issue、pages、doi、url、note。已刊的單位會一併更新書目。"""
    try:
        return {"ok": True, "entry": submissions.update_submission(_store(), code, venue, fields, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def write_journal(code: str, entry: str, handoff: str = "") -> dict:
    """寫工作日誌：這次完成了什麼（entry），以及下一次從哪裡接著做（handoff，會存進單位的交接欄）。每次工作結束前呼叫。"""
    try:
        return _store().write_journal(code, entry, handoff, by=BY)
    except WorkbenchError as e:
        return _err(e)


# ---------------------------------------------------------------- venues / tasks / milestones / pool
@mcp.tool()
def list_table(kind: str, text: str = "", open_only: bool = False) -> dict:
    """列出 venues（投稿槽位）、tasks（待辦）或 milestones（里程碑）。open_only 只列未完成的待辦與里程碑，或非空槽的槽位以外全部。"""
    if kind not in ("venues", "tasks", "milestones"):
        return {"error": "kind 只能是 venues、tasks、milestones"}
    try:
        items = _store().table(kind)
        if text:
            items = [x for x in items if text in " ".join(str(v) for v in x.values())]
        if open_only and kind != "venues":
            items = [x for x in items if not x.get("done")]
        return {"count": len(items), "items": items}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def upsert_venue(fields: dict, name_or_id: str = "") -> dict:
    """新增或修改投稿槽位。欄位：name、type（中文期刊／西文期刊／會議／審查專書）、time、level、current、status（空槽／寫作中／待投／審查中／已接受／冷卻中）、next、cooldownMonths（同一作者刊出後再投的間隔月數）、release（「刊出」或「接受」：哪個時點釋出槽位，預設刊出）、availableFrom。投稿與刊出請用 record_submission，槽位會自動同步。"""
    try:
        if not name_or_id:
            fields = {"status": "空槽", **fields}  # a new venue is free unless told otherwise
        return {"ok": True, "venue": _store().upsert("venues", name_or_id or None, fields, by=BY, prefix="v")}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def upsert_task(fields: dict, task_id: str = "") -> dict:
    """新增或修改待辦。欄位：title、type（流程建置／借書／語言／待核／行政／寫作）、due（YYYY-MM-DD）、units（單位代號清單）、pipeline、note、done、deleted。"""
    try:
        return {"ok": True, "task": _store().upsert("tasks", task_id or None, fields, by=BY, prefix="t")}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def upsert_milestone(fields: dict, milestone_id: str = "") -> dict:
    """新增或修改里程碑。欄位：title、date、kind（固定節點／截止／檢查點）、note、done、deleted。"""
    try:
        return {"ok": True, "milestone": _store().upsert("milestones", milestone_id or None, fields, by=BY, prefix="m")}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def list_topics(tag: str = "", text: str = "") -> dict:
    """題目池（提案海選）。每題有自由定義的標籤（hashtag），一題可有多個標籤，第一個是主標籤。
    回傳所有標籤與題數，以及符合條件的題目：代號、題目、標籤、優先度、摘要、已排入時程的寫作單位與狀態。
    tag 篩選標籤（可寫「#唐代」），text 篩選代號或題目文字。"""
    try:
        g = pool.grouped(_store())
        want = (pool.parse_tags(tag) or [""])[0]
        items = [i for i in g["items"] if (not want or want in i["tags"]) and (not text or text in f"{i['code']}{i['title']}{i['gist']}")]
        return {
            "tags": [{"tag": t["name"], "count": t["count"], "lead": t.get("lead", "")} for t in g["tags"]],
            "items": [{"code": i["code"], "kind": i["kind"], "tags": i["tags"], "title": i["title"], "priority": i["priority"],
                       "gist": i["gist"], "units": [f"{u['code']}（{u['status']}，{u['quarter'] or '未排'}）" for u in i["units"]],
                       "papers": [f"{p['code']} {p['text']}" + (f"（{p['unit']['status']}）" if p["unit"] else "（未排）") for p in i["papers"]]}
                      for i in items],
        }
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def get_topic(code: str) -> dict:
    """讀取題目池中一題（或一個系列）的完整內容。"""
    try:
        s = _store()
        topics = s.read("pool/topics.yaml", {}) or {}
        series = s.read("pool/series.yaml", {}) or {}
        if code in topics or code in series:
            return {**(series.get(code) or {}), **(topics.get(code) or {}), "code": code, "tags": pool.topic_tags(s).get(code, [])}
        return {"error": f"題目池沒有 {code}"}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def upsert_topic(code: str, fields: dict, series: bool = False) -> dict:
    """新增或修改題目池的一題。fields：title、tags（清單或「#唐代 #山水」字串，第一個為主標籤）、priority、gist、
    fields（[[欄名, 內容], ...]）。series=True 時新增為系列，fields 另可含 papers（{單位代號: 說明}）。
    改 title 時舊題目記進 formerTitles；若只有一個寫作單位、且單位仍沿用舊題目，單位一起改。
    要改代號用 rename_topic，只增刪標籤用 tag_topics。"""
    try:
        return {"ok": True, "topic": pool.upsert_topic(_store(), code, fields, series=series, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def tag_topics(codes: list[str], add: str = "", remove: str = "") -> dict:
    """替一批題目加上或拿掉標籤，例如 add="#西文可寫"、remove="#延伸"。標籤自由定義，新標籤自動出現。"""
    try:
        return {"ok": True, **pool.tag_topics(_store(), codes, add=add, remove=remove, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def update_tag(name: str, new_name: str = "", lead: str = "", gap: str = "", position: int = -1) -> dict:
    """調整標籤：new_name 改名（所有題目與單位一起改；新名已存在則合併），lead 寫一行說明，
    gap 對應 pool/gaps.yaml 的研究空隙，position 調整在題目池中的排序（0 為最前）。"""
    try:
        r = pool.update_tag(_store(), name, new_name=new_name, lead=lead or None, gap=gap or None,
                            position=None if position < 0 else position, by=BY)
        return {"ok": True, **r}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def pool_context(seed: str = "", tag: str = "", series: bool = False) -> dict:
    """發想新題目（提案海選）前必讀：研究輪廓、每題的欄位格式、現有標籤與題目（避免重複）、研究空隙、在手稿件、寫作規範與發想步驟。
    seed 是發想的起點，例如一篇剛完成的稿、一個主題或一批材料；seed 若是題目代號，會一併給出這一題的現況與已有的延伸題，
    用來評估後續延伸。tag 只列出某標籤下的既有題目。series=True 時發想新系列（每系列三篇以上、共用方法與材料），回傳 seriesHow 與既有系列。若專案有自己的工作流程（workflows），回傳中會列出發想時要讀的流程。
    照 method 的步驟用目前接上的檢索工具找材料，寫好後用 add_candidates 存入。"""
    try:
        return pool.context(_store(), seed=seed, tag=tag, series=series)
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def add_candidates(topics: list[dict] | None = None, series: list[dict] | None = None, prefix: str = "候",
                   parent: str = "") -> dict:
    """把發想出的新題目存進題目池，全部自動加上 #候選。每題：title、tags、gist、fields（[[欄名, 內容], ...]）、priority、
    from（延伸自哪幾題），code 可省略（以 prefix 自動編號，例如「候-1」）。系列另給 papers（{篇代號: 說明}）。
    parent 為這一批延伸題共同的母題代號（每題未寫 from 時套用）。"""
    try:
        return {"ok": True, **pool.add_candidates(_store(), topics, series, prefix=prefix, parent=parent, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def promote_topic(code: str, fields: dict | None = None) -> dict:
    """把題目池的一題排入時程：建立寫作單位（系列則每篇一個），並拿掉 #候選。
    fields 可給 quarter、venue、kind（短稿／中文長文／西文長文）、lang、pipeline、code（另取單位代號）、title。"""
    try:
        return {"ok": True, **pool.promote_topic(_store(), code, fields, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def rename_topic(old: str, new: str) -> dict:
    """改題目代號；寫作單位裡引用這個題目的地方一起更新。"""
    try:
        return {"ok": True, **pool.rename_topic(_store(), old, new, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def remove_topic(code: str) -> dict:
    """從題目池移除一題（git 歷史與改動紀錄保留原內容）。回傳仍引用它的寫作單位。"""
    try:
        return {"ok": True, **pool.remove_topic(_store(), code, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def rename_unit(old: str, new: str) -> dict:
    """改寫作單位代號，並同步所有引用：其他單位的建議先完成（after）、系列各篇、待辦、槽位（下一步、目前稿件、投稿紀錄）。"""
    try:
        return {"ok": True, **_store().rename_unit(old, new, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def search(text: str, limit: int = 40) -> dict:
    """在整個專案中搜尋文字：單位、證據表、文獻筆記、日誌、架構、槽位、待辦。找「之前記在哪裡」時使用。"""
    try:
        s = _store()
        hits = []
        root = s.root
        for p in sorted(root.rglob("*")):
            if not p.is_file() or p.suffix not in (".yaml", ".md", ".jsonl") or "site" in p.relative_to(root).parts or ".git" in p.parts:
                continue
            if p.name == "log.jsonl":
                continue
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if text in line:
                    hits.append({"file": str(p.relative_to(root)), "line": i, "text": line.strip()[:200]})
                    if len(hits) >= limit:
                        return {"count": len(hits), "hits": hits, "truncated": True}
        return {"count": len(hits), "hits": hits}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def recent_changes(n: int = 30) -> dict:
    """最近的改動紀錄（誰、何時、改了什麼、改前改後）。"""
    try:
        return {"log": _store().recent_log(n)}
    except WorkbenchError as e:
        return _err(e)


# ---------------------------------------------------------------- output
@mcp.tool()
def list_workflows() -> dict:
    """依工作順序列出專案自己的工作流程（workflows/ 資料夾）：名稱、適用時機（發想、證據表、現代研究、寫作指引、核對與格式、投出、收工……）、
    用到的工具與摘要。工作流程記載這個專案要用哪些檢索工具、檔案放哪裡、各步驟怎麼做。"""
    try:
        return {"workflows": _store().workflows()}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def get_workflow(name: str) -> dict:
    """讀取一份工作流程全文。進入某個步驟前，若 resume_unit、pool_context 或 draft_context 列出了對應的流程，先讀它再照做。
    toolDetails 附上這份流程用到的工具（用途、常用功能、位置）。"""
    try:
        return _store().workflow(name)
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def save_workflow(name: str, fields: dict) -> dict:
    """新增或修改一份工作流程，只改給定的欄位：content（步驟全文，Markdown）、when（步驟名稱清單，或 發想、收工、核對、全部）、
    tools（工具名稱清單）、summary（一句話說明）、out（完成後得到什麼）。使用者要求調整做法時才改。"""
    try:
        return {"ok": True, "workflow": _store().save_workflow(name, fields, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def list_toolbox(kind: str = "", text: str = "") -> dict:
    """列出專案的應用工具（tools.yaml）：MCP、技能、網站、技術與資料，附用途、常用功能、位置，以及用在哪些流程（usedIn）。
    可用 kind（類別）或 text 篩選。"""
    try:
        items = _store().toolbox()
        if kind:
            items = [t for t in items if t.get("kind") == kind]
        if text:
            items = [t for t in items if text in " ".join(str(v) for v in t.values())]
        return {"count": len(items), "tools": items}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def upsert_tool(fields: dict, name_or_id: str = "") -> dict:
    """新增或修改一項應用工具。欄位：name、kind（類別，自由定義，例如 本機MCP、技能、平台與網站、技術與資料）、use（用途）、
    how（常用功能）、place（位置）、deleted（true 為移除）。改 name 時，流程的工具清單一起改。"""
    try:
        return {"ok": True, "tool": _store().upsert_tool(name_or_id or None, fields, by=BY)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def build_site(output: str = "") -> dict:
    """由資料產生可離線開啟的工作台檢視頁（預設 site/index.html）。"""
    try:
        path = site.build(_store(), output or None)
        return {"ok": True, "path": str(path)}
    except WorkbenchError as e:
        return _err(e)


@mcp.tool()
def commit(message: str = "") -> dict:
    """把專案目前的改動提交到 git（專案資料夾需為 git repo）。"""
    try:
        return {"result": _store().commit(message or "更新工作台")}
    except WorkbenchError as e:
        return _err(e)


# ---------------------------------------------------------------- prompts
@mcp.prompt()
def start_session(code: str) -> str:
    """開始處理一個寫作單位。"""
    return (f"請先呼叫 resume_unit('{code}') 與 get_rules()，讀交接與最近日誌，"
            f"告訴我上次停在哪裡、這次建議做什麼，然後開始。結束前用 write_journal 寫下完成事項與交接。")


@mcp.prompt()
def brainstorm(seed: str = "") -> str:
    """發想新題目（提案海選）。"""
    return (f"請先呼叫 pool_context(seed='{seed}')，照其中 method 的步驟發想新題目：用目前接上的檢索工具查一手材料與現代研究，"
            "每題依 topicTemplate 寫好，和既有題目比對避免重複，再用 add_candidates 存入。最後列出新增的候選題，讓我挑選。")


@mcp.prompt()
def brainstorm_series(seed: str = "") -> str:
    """發想新系列題目。"""
    return (f"請呼叫 pool_context(seed='{seed}', series=True)，照 seriesHow 與 method 發想新的系列題目：每個系列三篇以上、共用方法與材料，"
            "可以離開既有研究另闢方向，用目前接上的檢索工具查材料與現代研究，和既有系列比對避免重複，"
            "再用 add_candidates(series=[...]) 存成 #候選。最後列出新系列與各篇，讓我挑選。")


@mcp.prompt()
def weekly_review() -> str:
    """每週檢查。"""
    return ("請呼叫 workbench_overview，依近期行動與風險整理本週要做的三到五件事；"
            "檢查在審稿件、空出的槽位與逾期待辦，需要我決定的事一次列出。")


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--project" in argv:
        i = argv.index("--project")
        _state["root"] = argv[i + 1]
    mcp.run()


if __name__ == "__main__":
    main()
