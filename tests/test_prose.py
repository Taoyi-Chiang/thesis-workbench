import shutil
from pathlib import Path

import pytest

from thesis_workbench import prose, server
from thesis_workbench.store import init_project

GUIDE = """
checks:
  patterns:
    - {id: semicolon, level: must, regex: ';(?![^()]*\\))'}
    - {id: hype, level: look, regex: 'pivotal'}
  rhythm: {long_sentence: 20, flat_run: 4, flat_band: 1, same_opening: 3}
"""


@pytest.fixture
def proj(tmp_path):
    root = init_project(tmp_path / "p")
    (root / "guides" / "en.yaml").write_text(GUIDE, encoding="utf-8")
    server._state["root"] = str(root)
    return root


def test_sentences_keep_abbreviations_and_notes():
    s = prose.sentences("See Smith, vol. 2, pp. 14\u201315. J. Smith (94.1) says so.\u00b9 \u201cIt ends here.\u201d Then it goes on.")
    assert len(s) == 4
    assert len(prose.sentences("Le texte (cf. p. 12) parle. \u00ab Il dit. \u00bb Puis il se tait.", "fr")) == 3


def test_check_skips_quotations_and_parentheses(proj):
    r = server.check_prose("He wrote \u201cone; two\u201d (Smith 1962; Jones 1992). It was pivotal.", "en")
    assert r["must"] == [] and [x["rule"] for x in r["look"]] == ["hype"]
    assert server.check_prose("One came; two left.", "en")["must"][0]["rule"] == "semicolon"


def test_rhythm_flags_are_only_hints(proj):
    r = server.check_prose("It runs well now. It walks well now. It stops well now. It waits well now.", "en")
    assert {x["rule"] for x in r["look"]} == {"flat_run", "same_opening"} and r["must"] == []


def test_compare_finds_lost_and_changed():
    b = "Wang Er \u738b\u4e8c may quote \u201cplain words\u201d (juan 3, 214).\u00b9"
    assert prose.compare(b, b.replace("may quote", "may cite"), "en")["ok"]
    r = prose.compare(b, "Wang Er quotes \u201cplain word\u201d (juan 3, 241).\u00b9", "en")
    assert "214" in r["lost"] and "241" in r["added"] and "\u738b\u4e8c" in r["lost"]
    assert r["hedges"] == {"before": 1, "after": 0}


def test_guide_errors_are_readable(proj):
    assert "en" in server.get_guide("en")["guide"] and "checks" not in server.get_guide("en")["guide"]["en"]
    assert "de.yaml" in server.get_guide("de")["error"]
    (proj / "guides" / "en.yaml").write_text('a:\n  - "x" y\n', encoding="utf-8")
    assert "en.yaml" in server.get_guide("en")["error"]


def test_new_project_gets_blank_forms(tmp_path):
    root = init_project(tmp_path / "n")
    server._state["root"] = str(root)
    assert {p.name for p in (root / "guides").iterdir()} == {"common.yaml", "zh.yaml", "en.yaml", "fr.yaml"}
    assert server.get_guide("fr")["blank"] is True
    r = server.check_prose("Une phrase ; une autre. Et voici la fin.", "fr")
    assert r["must"] == [] and r["look"] == [] and r["stats"]["sentences"] == 2


def test_dates_in_a_guide_survive_json(proj):
    import json
    (proj / "guides" / "en.yaml").write_text("updated: 2030-01-01\n", encoding="utf-8")
    assert "2030-01-01" in json.dumps(server.get_guide("en"))
