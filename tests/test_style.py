import random
import re

import pytest

from thesis_workbench import prose, server, style
from thesis_workbench.store import init_project

GUIDE = """
exemplar:
  moves: [{id: A, when: a}, {id: B, when: b}, {id: C, when: c}]
checks:
  patterns: [{id: semi, level: must, regex: '；'}]
  features: {然而: 然而, 所以: 所以}
"""


def zh_text(seed, n, word="所以", rate=0.3):
    """Paragraphs of filler sentences of uneven length."""
    r, out = random.Random(seed), []
    for _ in range(n):
        s = ""
        for _ in range(r.randint(3, 5)):
            cl = ["字" * r.randint(6, 18) for _ in range(r.randint(2, 6))]
            s += (word if r.random() < rate else "") + "，".join(cl) + "。"
        out.append(s)
    return "\n\n".join(out)


@pytest.fixture
def proj(tmp_path):
    root = init_project(tmp_path / "p")
    (root / "guides" / "zh.yaml").write_text(GUIDE, encoding="utf-8")
    d = root / "guides" / "style" / "zh"
    d.mkdir(parents=True)
    for i in range(2):
        (d / f"book{i}.txt").write_text(zh_text(i, 80), encoding="utf-8")
    server._state["root"] = str(root)
    assert server.build_style_profile("zh")["ok"]
    return root


def test_profile_keeps_numbers_only(proj):
    assert "字字" not in (proj / "guides" / "style" / "zh.json").read_text(encoding="utf-8")


def test_own_kind_of_text_is_not_flagged_and_excess_is(proj):
    assert server.plan_revision("zh", text=zh_text(9, 30))["reduce"] == []
    r = server.plan_revision("zh", text=zh_text(9, 30, "然而", 0.9), seed=3)
    x = next(q for q in r["reduce"] if q["feature"] == "然而")
    assert x["count"] >= x["above"] >= x["revise"] > 0 and x["revise"] <= style.CAP and "然而" in x["places"][0]["context"]


def test_seed_repeats_and_chance_varies(proj):
    t = zh_text(4, 40, "然而", 0.9)
    a, b = (server.plan_revision("zh", text=t, seed=7) for _ in range(2))
    assert a == b
    many = {str(server.plan_revision("zh", text=t, seed=s)["paragraphsToRead"]) for s in range(1, 6)}
    assert len(many) == 5
    assert server.plan_revision("zh", text=t)["seed"] > 0


def test_statistics_do_not_depend_on_seed(proj):
    t = zh_text(4, 40, "然而", 0.9)
    assert {server.plan_revision("zh", text=t, seed=s)["flagged"] for s in (1, 2, 3)} == {server.plan_revision("zh", text=t, seed=9)["flagged"]}


def test_before_after_and_short_text(proj, tmp_path):
    b, a = tmp_path / "b.md", tmp_path / "a.md"
    t = zh_text(4, 40, "然而", 0.9)
    b.write_text(t, encoding="utf-8")
    a.write_text(re.sub("然而", "", t), encoding="utf-8")
    r = server.style_after("zh", str(b), str(a))
    assert "然而" in [x["feature"] for x in r["settled"]]
    assert "error" in server.plan_revision("zh", text="太短，不算。")
    assert "error" in server.plan_revision("en", text="x")


def test_reading_leaves_out_quotations_notes_and_bibliography():
    t = "# 一、前言\n\n甲說乙，丙說丁。[^1]\n\n> 引文在此，不算。\n\n[^1]: 註腳，不算。\n\n# 徵引書目\n\n某書，某年。"
    assert style.read_paragraphs(t) == ["甲說乙，丙說丁。"]
    assert "丁" not in style.own_words("甲說「丙丁」。")


def test_overlap_counts_words_in_western_languages(tmp_path):
    (tmp_path / "m.txt").write_text("One two three four five six seven eight nine.", encoding="utf-8")
    assert style.overlap(["Here one two three four five six seven eight stop."], tmp_path, "en")[0]["found"] == "one two three four five six seven eight"
    assert style.overlap(["\u201cOne two three four five six seven eight.\u201d"], tmp_path, "en") == []


def test_chinese_checks_and_comparison(proj):
    r = server.check_prose("甲說「乙；丙」。丁說戊；己說庚。", "zh")
    assert len(r["must"]) == 1 and r["stats"]["sentences"] == 2
    c = server.compare_revision("〈賦〉或許引「原文」三次。[1]", "〈賦〉引「原文」兩次。[1]", "zh")
    assert c["ok"] and c["hedges"] == {"before": 1, "after": 0}
    assert not server.compare_revision("引「原文」。", "引「原交」。", "zh")["ok"]
    assert prose.sentences("甲問：「乙？」丙答。", "zh") == ["甲問：「乙？」", "丙答。"]
