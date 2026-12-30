import datetime as dt
import shutil
from pathlib import Path

import pytest

from thesis_workbench import server, site
from thesis_workbench.logic import View
from thesis_workbench.store import Store, WorkbenchError, init_project

SAMPLE = Path(__file__).resolve().parents[1] / "src" / "thesis_workbench" / "sample"


@pytest.fixture
def proj(tmp_path):
    dst = tmp_path / "p"
    shutil.copytree(SAMPLE, dst)
    server._state["root"] = str(dst)
    return Store(dst)


def test_init_creates_layout(tmp_path):
    root = init_project(tmp_path / "new", title="T", start="2027-01-01", end="2027-12-31")
    for name in ("workbench.yaml", "rules.md", "venues.yaml", "tasks.yaml", "milestones.yaml", "units", "pool"):
        assert (root / name).exists()
    with pytest.raises(WorkbenchError):
        init_project(root)


def test_steps_drive_status(proj):
    r = server.set_steps("文章2", done=["證據表", "現代研究", "寫作指引", "成稿", "核對與格式"])
    assert r["unit"]["status"] == "待投"
    u = proj.find_unit("文章2")
    assert u["doneAt"]
    r = server.set_steps("文章2", undone=["核對與格式"])
    assert r["unit"]["status"] == "寫作中"
    assert "error" in server.set_steps("文章2", done=["不存在的步驟"])


def test_materials_and_resume(proj):
    server.add_evidence("文章2", [{"text": "甲", "source": "某書", "use": "第一節"}, {"text": "乙", "status": "已核"}])
    ev = server.list_evidence("文章2")["items"]
    assert [e["id"] for e in ev] == ["e001", "e002"] and ev[0]["status"] == "待核"
    server.update_evidence("文章2", "e001", {"status": "已核", "page": "頁3上"})
    assert server.list_evidence("文章2", status="待核")["count"] == 0
    server.add_literature("文章2", [{"ref": "某文", "point": "某觀點"}])
    server.save_framework("文章2", "# 架構一", kind="架構")
    server.save_framework("文章2", "# 架構二", kind="架構")
    fw = server.get_framework("文章2")
    assert fw["content"].strip().endswith("# 架構二") and len(fw["versions"]) == 2
    server.write_journal("文章2", "完成第一節", handoff="從第二節開始")
    b = server.resume_unit("文章2")
    assert b["unit"]["handoff"] == "從第二節開始"
    assert b["evidence"]["total"] == 2 and b["literature"]["total"] == 1
    assert b["journal"] and "完成第一節" in b["journal"][-1]
    assert b["latestFramework"]["version"].endswith("架構-2")


def test_submission_reject_frees_slot(proj):
    server.set_steps("文章1", done=["寫作指引", "成稿", "核對與格式"])
    r = server.record_submission("文章1", "《範例中文學報》", "審查中", date="2027-02-10", manuscript_id="A-12")
    assert r["unit"]["status"] == "審查中"
    v = proj.find_in("venues", "《範例中文學報》")
    assert v["status"] == "審查中" and v["since"] == "2027-02-10" and v["currentUnit"] == "文章1"
    r = server.record_submission("文章1", "《範例中文學報》", "退稿", date="2027-05-01")
    assert r["unit"]["status"] == "待投" and r["slot"]["status"] == "空槽"
    sub = proj.files("文章1")["submissions"][-1]
    assert sub["manuscriptId"] == "A-12" and sub["decided"] == "2027-05-01" and len(sub["events"]) == 2
    assert proj.find_in("venues", "範例中文學報")["history"][-1]["result"] == "退稿"


def test_publication_cooldown_and_citation(proj):
    server.upsert_venue({"cooldownMonths": 12}, name_or_id="《範例中文學報》")
    server.set_steps("文章1", done=["寫作指引", "成稿", "核對與格式"])
    server.record_submission("文章1", "《範例中文學報》", "審查中", date="2027-02-10")
    r = server.record_submission("文章1", "《範例中文學報》", "接受", date="2027-06-01")
    assert r["unit"]["status"] == "已接受" and r["slot"]["status"] == "已接受"
    r = server.record_submission("文章1", "《範例中文學報》", "刊出", date="2027-12", volume="12", issue="2", pages="1-30")
    assert r["unit"]["status"] == "已刊"
    assert r["slot"]["availableFrom"] == "2028-12-01" and r["slot"]["status"] in ("冷卻中", "空槽")
    u = proj.find_unit("文章1")
    assert u["publication"]["citation"] == "《範例中文學報》第12卷第2期（2027年12月），頁1-30。"
    assert View(proj, today=dt.date(2028, 6, 1)).venue_by("範例中文學報")["effectiveStatus"] == "冷卻中"
    later = View(proj, today=dt.date(2029, 1, 2))
    assert later.venue_by("範例中文學報")["effectiveStatus"] == "空槽"
    assert any("冷卻期已滿" in a["text"] for a in later.actions())
    server.update_submission("文章1", "《範例中文學報》", {"pages": "1-32"})
    assert proj.find_unit("文章1")["publication"]["citation"].endswith("頁1-32。")


def test_release_on_acceptance(proj):
    server.upsert_venue({"release": "接受"}, name_or_id="範例年會")
    server.record_submission("語料", "範例年會", "審查中", date="2027-06-01")
    r = server.record_submission("語料", "範例年會", "接受", date="2027-07-01")
    assert r["slot"]["status"] == "空槽" and r["slot"]["availableFrom"] == "2027-07-01"
    server.record_submission("語料", "範例年會", "刊出", date="2027-11-01", pages="20-25")
    h = proj.find_in("venues", "範例年會")["history"][-1]
    assert h["result"] == "刊出" and h["closed"] and h["pages"] == "20-25"


def test_bad_date(proj):
    assert "error" in server.record_submission("文章1", "《範例中文學報》", "審查中", date="去年")


def test_overview_capacity_and_risks(proj):
    v = View(proj, today=dt.date(2027, 5, 1))
    o = v.overview()
    assert o["currentQuarter"] == "2027Q2"
    assert o["capacity"]["avail"] > 0
    assert any("文章1" in a["text"] for a in o["actions"])  # late unit
    assert any("已過預定季度" in r["text"] for r in o["risks"])


def test_upsert_tables_and_search(proj):
    t = server.upsert_task({"title": "新待辦", "type": "行政", "due": "2027-02-01"})["task"]
    assert t["id"] == "t004"
    server.upsert_task({"done": True}, task_id="t004")
    assert server.list_table("tasks", open_only=True)["count"] == 3
    server.upsert_venue({"status": "審查中"}, name_or_id="範例年會")
    assert proj.find_in("venues", "範例年會")["since"]
    hits = server.search("藻荇")["hits"]
    assert any("evidence.yaml" in h["file"] for h in hits)


def test_add_unit_and_duplicate(proj):
    r = server.add_unit("文章5", "新題", {"quarter": "2028Q1", "kind": "短稿"})
    assert r["unit"]["code"] == "文章5"
    assert proj.find_unit("文章5")["days"] == 3
    assert "error" in server.add_unit("文章5", "重複")


def test_pool_tags(proj):
    from thesis_workbench import pool
    g = pool.grouped(proj)
    assert [t["name"] for t in g["tags"]][:3] == ["北宋", "宋代", "明代"]
    assert [sec["name"] for sec in g["sections"]] == ["北宋", "宋代", "明代"]
    item = next(i for i in g["items"] if i["code"] == "文章1")
    assert item["units"][0]["code"] == "文章1"
    server.tag_topics(["文章1", "文章2"], add="#唐宋 #山水")
    server.tag_topics(["文章4"], remove="候選", add="待評估")
    assert server.get_topic("文章4")["tags"] == ["明代", "待評估"]
    g = pool.grouped(proj)
    assert set(t["name"] for t in g["tags"]) >= {"唐宋", "山水", "待評估"}
    assert server.list_topics(tag="#山水")["items"][0]["code"] == "文章1"
    assert "山水" in server.list_units(tag="山水")["units"][0]["tags"]
    server.update_tag("山水", new_name="唐宋")  # merge
    t1 = server.get_topic("文章1")["tags"]
    assert "山水" not in t1 and t1.count("唐宋") == 1
    server.update_tag("待評估", position=0)
    assert pool.grouped(proj)["tags"][0]["name"] == "待評估"


def test_topic_edit_and_rename(proj):
    server.upsert_topic("文章9", {"title": "新題", "tags": "#新方向"})
    assert server.get_topic("文章9")["tags"] == ["新方向"]
    server.update_unit("文章3", {"topics": ["文章9"]})
    r = server.rename_topic("文章9", "文章10")
    assert r["unitsUpdated"] == ["文章3"] and proj.find_unit("文章3")["topics"] == ["文章10"]
    assert server.remove_topic("文章10")["stillLinkedUnits"] == ["文章3"]


def test_rename_unit_cascades(proj):
    server.update_unit("文章2", {"after": ["文章1"]})
    server.record_submission("文章1", "《範例中文學報》", "審查中", date="2027-02-10")
    r = server.update_unit("文章1", {"code": "文章一"})
    assert r["renamed"]["new"] == "文章一"
    assert proj.find_unit("文章2")["after"] == ["文章一"]
    v = proj.find_in("venues", "範例中文學報")
    assert v["currentUnit"] == "文章一" and v["current"].startswith("文章一 ") and v["history"][-1]["unit"] == "文章一"
    assert any("文章一" in (t.get("units") or []) for t in proj.table("tasks"))
    assert "error" in server.rename_unit("文章2", "文章一")


def test_brainstorm_and_promote(proj):
    ctx = server.pool_context(seed="文章1")
    assert ctx["topicTemplate"] == ["問題", "材料", "空隙"] and ctx["method"] and any(e["code"] == "文章1" for e in ctx["existing"])
    r = server.add_candidates(topics=[{"title": "遊記與地志", "tags": "#宋代", "gist": "g", "fields": [["問題", "q"]]}],
                              series=[{"title": "遊記三題", "tags": ["明代"], "papers": {"明文章1": "甲", "明文章2": "乙"}}])
    assert r["added"] == ["候-1", "明1"]
    assert server.get_topic("候-1")["tags"] == ["宋代", "候選"]
    p = server.promote_topic("候-1", {"quarter": "2027Q4", "code": "文章6"})
    assert p["unitsCreated"] == ["文章6"] and proj.find_unit("文章6")["topics"] == ["候-1"]
    assert "候選" not in server.get_topic("候-1")["tags"]
    p = server.promote_topic("明1", {"quarter": "2028Q1"})
    assert p["unitsCreated"] == ["明文章1", "明文章2"]
    assert "明代" in server.list_units(tag="明代")["units"][0]["tags"]


def test_workflows(proj):
    ws = server.list_workflows()["workflows"]
    assert ws[0]["name"] == "證據表" and ws[0]["when"] == ["證據表"]
    assert "add_evidence" in server.get_workflow("證據表")["content"]
    (proj.root / "workflows" / "收工.md").write_text("---\nname: 收工\nwhen: [收工]\nsummary: s\n---\n寫交接", encoding="utf-8")
    server.set_steps("文章2", done=[])
    names = [w["name"] for w in server.resume_unit("文章2")["workflows"]]
    assert sorted(names) == sorted(["證據表", "收工"])
    assert "error" in server.get_workflow("沒有")


def test_topic_extension(proj):
    ctx = server.pool_context(seed="文章1")
    assert ctx["extension"]["topic"]["code"] == "文章1" and ctx["extension"]["units"][0]["code"] == "文章1"
    server.add_candidates(topics=[{"title": "延伸甲"}, {"title": "延伸乙", "from": ["文章2"]}], parent="文章1")
    from thesis_workbench import pool
    items = {i["code"]: i for i in pool.grouped(proj)["items"]}
    assert items["候-1"]["from"] == ["文章1"] and items["候-2"]["from"] == ["文章2"]
    assert items["文章1"]["children"] == ["候-1"]
    assert server.pool_context(seed="文章1")["extension"]["alreadyFromIt"][0]["code"] == "候-1"


def test_retitle_follows(proj):
    server.record_submission("文章1", "《範例中文學報》", "審查中", date="2027-02-10")
    r = server.update_unit("文章1", {"title": "月夜"})
    assert "槽位 《範例中文學報》" in r["titleFollowed"] and "題目池 文章1" in r["titleFollowed"]
    u = proj.find_unit("文章1")
    assert u["formerTitles"][0]["title"].startswith("「閒人」的夜晚")
    v = proj.find_in("venues", "範例中文學報")
    assert v["current"] == "文章1 月夜" and v["history"][-1]["title"] == "月夜"
    assert server.get_topic("文章1")["title"] == "月夜"
    # pool title change follows to the unit only when the unit still uses the old title
    server.add_unit("文章7", "記與賦之間", {"topics": ["文章2"]})
    server.update_unit("文章2", {"topics": []})
    r = server.upsert_topic("文章2", {"title": "記與賦"})
    assert r["topic"]["unitsRetitled"] == ["文章7"] and proj.find_unit("文章7")["title"] == "記與賦"


def test_series_context(proj):
    ctx = server.pool_context(series=True)
    assert ctx["seriesHow"] and ctx["existingSeries"] == []
    server.add_candidates(series=[{"code": "系A", "title": "遊記三題", "papers": {"系A-1": "甲", "系A-2": "乙", "系A-3": "丙"}}])
    assert server.pool_context(series=True)["existingSeries"][0]["papers"] == ["系A-1", "系A-2", "系A-3"]
    assert server.pool_context()["seriesHow"] is None


def test_series_codes_by_category(proj):
    r = server.add_candidates(series=[{"title": "甲", "tags": ["唐代"]}, {"title": "乙", "tags": ["唐代"]},
                                      {"title": "丙", "tags": ["宋代"]}, {"title": "丁"}])
    assert r["added"] == ["唐1", "唐2", "宋1", "候-1"]
    server.add_candidates(series=[{"code": "系1", "title": "遊記三題", "tags": ["明代"],
                                   "papers": {"系1-1": "甲", "系1-2": "乙", "系1-3": "丙"}}])
    server.promote_topic("系1")
    server.update_unit("系1-2", {"after": ["系1-1"]})
    server.upsert_task({"title": "借書", "units": ["系1-1"]})
    r = server.rename_topic("系1", "明1")
    assert r["papersRenamed"] == {"系1-1": "明1-1", "系1-2": "明1-2", "系1-3": "明1-3"}
    assert list(server.get_topic("明1")["papers"]) == ["明1-1", "明1-2", "明1-3"]
    u = proj.find_unit("明1-2")
    assert u["topics"] == ["明1"] and u["after"] == ["明1-1"]
    assert any(t.get("units") == ["明1-1"] for t in proj.read("tasks.yaml"))
    assert "error" in server.rename_topic("明1", "唐1")


def test_file_tracking(proj, tmp_path):
    import os, time
    folder = tmp_path / "投稿" / "範例學報"
    folder.mkdir(parents=True)
    doc = folder / "文章1_v1.docx"
    doc.write_bytes(b"one")
    assert server.link_folder("文章1", str(folder))["exists"]
    # path resolves to the unit through the linked folder
    assert server.which_unit(str(doc))["unit"]["code"] == "文章1"
    r = server.record_edit(str(doc), tool="Word", summary="修訂第二節", version="v1")
    assert r["unit"] == "文章1" and r["added"] and r["section"] == "manuscripts"
    nb = folder / "計量.ipynb"
    nb.write_text("{}")
    assert server.record_edit(str(nb), tool="Jupyter")["section"] == "notebooks"
    # changes made outside the workbench are detected
    later = time.time() + 120
    os.utime(doc, (later, later))
    (folder / "文章1_v2.docx").write_bytes(b"two")
    (folder / "~$文章1_v2.docx").write_bytes(b"lock")
    rep = server.scan_files("文章1")["changes"][0]
    assert [c["path"] for c in rep["changed"]] == [str(doc)]
    assert [n["path"] for n in rep["new"]] == [str(folder / "文章1_v2.docx")]
    assert rep["missing"] == ["D:/稿件/文章1_閒人的夜晚_v1.docx"]
    server.scan_files("文章1", record=True)
    again = server.scan_files("文章1")["changes"][0]
    assert not again["new"] and not again["changed"]
    st = server.resume_unit("文章1")["fileStatus"]
    assert {f["section"] for f in st["files"]} == {"manuscripts", "notebooks"}
    assert st["recentEdits"][-1]["tool"] == "偵測"
    assert "error" in server.record_edit(str(tmp_path / "別處.docx"))


def test_slot_matching(proj):
    proj.update_project({"slotPolicy": {"rules": [{"tag": "核心", "levels": ["一級"]}, {"tag": "非核心", "levels": ["三級", "二級"]}],
                                        "default": ["二級"]}})
    venues = proj.read("venues.yaml")
    venues[0]["level"] = "一級"; venues[1]["level"] = "三級"
    venues.append({"id": "v009", "name": "《二級學報》", "type": "中文期刊", "level": "二級", "status": "空槽", "order": 9})
    proj.write("venues.yaml", venues)
    server.tag_topics(["文章1"], add="核心")
    server.tag_topics(["文章2"], add="非核心")
    assert [x["name"] for x in server.match_slots("文章1")["slots"]] == ["《範例中文學報》"]
    assert [x["name"] for x in server.match_slots("文章2")["slots"]] == ["《範例文學研究》", "《二級學報》"]
    server.update_unit("文章2", {"excludeLevels": ["三級"]})
    assert [x["name"] for x in server.match_slots("文章2")["slots"]] == ["《二級學報》"]
    # a ready unit whose slot is busy gets alternatives in the overview
    server.set_steps("文章2", done=["證據表", "現代研究", "寫作指引", "成稿", "核對與格式"])
    server.update_unit("文章2", {"venue": "《範例中文學報》"})
    server.record_submission("文章1", "《範例中文學報》", "審查中", date="2027-01-05")
    acts = [a["text"] for a in server.workbench_overview()["actions"] if a["tag"] == "投稿"]
    assert any("可改投：《二級學報》" in t for t in acts)
    plan = server.match_slots()
    assert plan["ready"][0]["code"] == "文章2" and plan["ready"][0]["suggest"][0]["name"] == "《二級學報》"


def test_slot_ladder(proj):
    proj.update_project({"slotPolicy": {"rules": [{"tag": "短篇", "levels": ["三級", "二級"]}],
                                        "ladder": ["一級", "二級", "三級"], "default": ["二級"]}})
    venues = proj.read("venues.yaml")
    venues[0]["level"] = "一級"; venues[1]["level"] = "三級"
    venues.append({"id": "v009", "name": "《二級學報》", "type": "中文期刊", "level": "二級", "status": "空槽", "order": 9})
    proj.write("venues.yaml", venues)
    from thesis_workbench.logic import View
    v = View(proj)
    assert v.levels_for(proj.find_unit("文章1")) == ["一級", "二級", "三級"]  # planned venue is 一級
    server.update_unit("文章2", {"venue": "《二級學報》"})
    assert View(proj).levels_for(proj.find_unit("文章2")) == ["二級", "三級"]
    server.update_unit("文章2", {"tags": "#短篇"})
    assert View(proj).levels_for(proj.find_unit("文章2")) == ["三級", "二級"]


def test_flow_and_toolbox(proj):
    r = server.upsert_tool({"name": "辭書", "kind": "本機MCP", "use": "查詞義"})
    assert r["ok"]
    assert "error" in server.upsert_tool({"kind": "x"}) and "error" in server.upsert_tool({"name": "辭書"})
    assert "error" in server.save_workflow("新流程", {}) and "error" in server.save_workflow("../壞", {"content": "x"})
    assert server.save_workflow("收尾", {"content": "1. 寫交接", "when": ["收工"], "tools": ["辭書"]})["ok"]
    assert server.save_workflow("起頭", {"content": "1. 找題目", "when": ["發想"]})["ok"]
    names = [w["name"] for w in server.list_workflows()["workflows"]]
    assert names[0] == "起頭" and names[-1] == "收尾" and "證據表" in names
    # changing one field keeps the rest
    server.save_workflow("收尾", {"summary": "交接"})
    w = server.get_workflow("收尾")
    assert w["content"].strip() == "1. 寫交接" and w["tools"] == ["辭書"] and w["toolDetails"][0]["use"] == "查詞義"
    # renaming a tool follows into the workflows
    server.upsert_tool({"name": "大辭書"}, "辭書")
    assert server.get_workflow("收尾")["tools"] == ["大辭書"]
    assert next(t for t in server.list_toolbox()["tools"] if t["name"] == "大辭書")["usedIn"] == ["收尾"]
    server.upsert_tool({"deleted": True}, "大辭書")
    assert all(t["name"] != "大辭書" for t in server.list_toolbox()["tools"])
    html = site.build(proj).read_text(encoding="utf-8")
    assert "流程與工具" in html and "1. 寫交接" in html


def test_build_site(proj):
    out = site.build(proj)
    html = out.read_text(encoding="utf-8")
    assert "/*__DATA__*/" not in html and "文章1" in html and "</script>" in html


def test_log_records_changes(proj):
    n = len(proj.recent_log(1000))
    server.update_unit("文章3", {"quarter": "2027Q4"})
    log = proj.recent_log(1000)
    assert len(log) == n + 1 and log[-1]["before"] == {"quarter": "2027Q3"}


def test_no_project_gives_error():
    server._state["root"] = ""
    assert "error" in server.workbench_overview()


def test_custom_venue_is_free_by_default(proj):
    v = server.upsert_venue({"name": "校內論文獎", "type": "獎項"})["venue"]
    assert v["status"] == "空槽" and v["type"] == "獎項"
    server.upsert_venue({"name": "某學報", "type": "中文期刊"})
    assert any(x["slot"] == "某學報" for x in server.match_slots()["freeSlots"])
