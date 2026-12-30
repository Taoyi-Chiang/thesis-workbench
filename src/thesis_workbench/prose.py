"""Deterministic checks on a draft: counts and comparisons a language model cannot do reliably.

Nothing here rewrites text. Rules come from a guide file (guides/<lang>.yaml), section `checks`.
"""
from __future__ import annotations

import json
import re
import statistics as st
from collections import Counter
from pathlib import Path

import yaml

ABBR = {
    "en": "p pp vol vols no nos ed eds trans ca cf fol fols ch chs fig figs n nn viz al r b d c Mr Mrs Dr St vs etc e.g i.e".split(),
    "zh": [],
    "fr": "p pp vol n no éd éds dir trad cf chap fig al s sq env av apr ibid op cit loc art t M MM Mme Dr St etc".split(),
}
_DOT = "\u2024"  # stands in for a full stop that does not end a sentence
WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿĀ-žǍ-ǜ]+(?:['’\-][A-Za-zÀ-ÖØ-öø-ÿĀ-žǍ-ǜ]+)*")
CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003ffff]+")
QUOTE = {"en": re.compile(r"“[^“”]{3,}”|\"[^\"]{3,}\""), "fr": re.compile(r"«[^«»]{3,}»"),
         "zh": re.compile(r"「[^「」]*」")}
ARTICLES = {"the", "a", "an", "le", "la", "les", "l", "un", "une", "des"}
SUP = "⁰¹²³⁴⁵⁶⁷⁸⁹"


def load_guide(folder: str | Path, lang: str) -> dict:
    """{"common": ..., lang: ...} from a guides folder. Raises ValueError with a message the user can act on."""
    d = Path(folder)
    have = sorted(p.stem for p in d.glob("*.yaml") if p.stem != "common") if d.is_dir() else []
    if lang not in have:
        raise ValueError(f"{d.name}/ 裡沒有 {lang}.yaml。目前有：{'、'.join(have) or '（空的）'}")
    out = {}
    for name in (("common", lang) if lang != "zh" else (lang,)):   # common.yaml is for Western-language drafts
        p = d / f"{name}.yaml"
        if not p.exists():
            continue
        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as e:
            raise ValueError(f"{name}.yaml 格式有誤，無法讀取：{e}") from e
        if not isinstance(data, dict):
            raise ValueError(f"{name}.yaml 的最外層要是「欄位: 內容」")
        out[name] = json.loads(json.dumps(data, ensure_ascii=False, default=str))  # dates become text
    return out


def _filled(v) -> bool:
    if isinstance(v, dict):
        return any(_filled(x) for x in v.values())
    if isinstance(v, list):
        return any(_filled(x) for x in v)
    return v not in (None, "")


def guide_for_ai(folder: str | Path, lang: str) -> dict:
    """The guide without `checks` (those are for the program), and what to do next."""
    g = {k: {a: b for a, b in v.items() if a != "checks"} for k, v in load_guide(folder, lang).items()}
    if not any(_filled({a: b for a, b in v.items() if a not in ("name", "lang")}) for v in g.values()):
        return {"guide": g, "blank": True, "next": "指引還沒填。先問使用者的習慣與擬投期刊的體例，不要自行假設。"}
    return {"guide": g, "next": "改稿前先呼叫 plan_revision 看統計與這次抽到的位置，改完呼叫 compare_revision、check_prose、style_after。"}


def checks_for(folder: str | Path, lang: str) -> dict:
    if lang not in ABBR:
        raise ValueError(f"程式檢查目前只支援 {'、'.join(ABBR)}。")
    return load_guide(folder, lang)[lang]


def paragraphs(text: str) -> list[str]:
    return [re.sub(r"\s*\n\s*", " ", p).strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def sentences(par: str, lang: str = "en") -> list[str]:
    if lang == "zh":
        return [x.strip() for x in re.split(r"(?<=[。？！])(?![」』）])|(?<=[。？！][」』])", par) if x.strip()]
    t = par
    for a in ABBR.get(lang, []):
        t = re.sub(rf"(?<![\w]){re.escape(a)}\.", lambda m: m.group(0).replace(".", _DOT), t)
    t = re.sub(r"\b([A-Z])\.(?=\s|[A-Z]\.)", r"\1" + _DOT, t)      # initials
    t = re.sub(r"(?<=\d)\.(?=\d)", _DOT, t)                        # 94.1
    t = re.sub(r"\.\s\.\s\.|\.\.\.", "…", t)
    close = r"[\"”’»\)\]" + SUP + r"\d]*"
    parts = re.split(rf"(?:(?<=[.?!…])|(?<=[.?!][”\"’\)]))(?:[{SUP}]+)?(?:[\s\u00a0\u202f]+»)?\s+(?=[\"“‘«\(\[]?[\s\u00a0\u202f]?[A-ZÀ-ÖØ-Þ])", t)
    return [p.replace(_DOT, ".").strip() for p in parts if p.strip()]


def words(s: str, lang: str = "en") -> list[str]:
    return re.findall(r"[\u3400-\u9fff]", s) if lang == "zh" else WORD.findall(s)


def _flat_runs(lens: list[int], n: int, band: int) -> list[tuple[int, int]]:
    """Maximal stretches of at least n sentences whose lengths stay within `band` words."""
    out, i = [], 0
    while i < len(lens):
        j = i + 1
        while j < len(lens) and max(lens[i:j + 1]) - min(lens[i:j + 1]) <= band:
            j += 1
        if j - i >= n:
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def _outside_quotes(p: str, lang: str) -> str:
    return QUOTE.get(lang, QUOTE["en"]).sub(lambda m: " " * len(m.group(0)), p)


def check(text: str, guide: dict, lang: str) -> dict:
    """Return located findings. `must` = breaks a rule; `look` = worth a glance, may be right as it is."""
    c = guide.get("checks") or {}
    must, look, all_len, counts = [], [], [], Counter()
    names = {"must": must, "look": look}
    for pi, p in enumerate(paragraphs(text), 1):
        if lang != "zh" and len(CJK.sub("", p)) < len(p) / 2:
            continue
        own = _outside_quotes(p, lang)
        for rule in c.get("patterns") or []:
            if rule.get("level") == "count":  # typography that would flood the list: report a total only
                n = len(re.findall(rule["regex"], p))
                if n:
                    counts[rule["id"]] += n
                continue
            for m in re.finditer(rule["regex"], own, re.I if rule.get("ignorecase", True) else 0):
                names[rule.get("level", "look")].append(
                    {"para": pi, "rule": rule["id"], "found": m.group(0).strip(),
                     "context": p[max(0, m.start() - 35):m.end() + 35], "fix": rule.get("fix", "")})
        ss = sentences(p, lang)
        ls = [len(words(s, lang)) for s in ss]
        all_len += ls
        r = c.get("rhythm") or {}
        for s, n in zip(ss, ls):
            if r.get("long_sentence") and n > r["long_sentence"]:
                look.append({"para": pi, "rule": "long_sentence", "words": n, "context": s[:90]})
        if r.get("flat_run") and r.get("flat_band") is not None:
            for i, j in _flat_runs(ls, r["flat_run"], r["flat_band"]):
                if min(ls[i:j]) < 4:  # reference entries and captions, not prose
                    continue
                look.append({"para": pi, "rule": "flat_run", "lengths": ls[i:j], "context": ss[i][:70]})
        if r.get("same_opening") and lang != "zh":
            # An article says little by itself, so compare it together with the next word.
            first = [" ".join(words(s)[:2 if words(s)[:1] and words(s)[0].lower() in ARTICLES else 1]).lower() for s in ss]
            for i in range(len(first) - r["same_opening"] + 1):
                w = first[i:i + r["same_opening"]]
                if len(set(w)) == 1 and (i == 0 or first[i - 1] != w[0]):
                    look.append({"para": pi, "rule": "same_opening", "found": w[0], "context": ss[i][:70]})
    s = sorted(all_len)
    stats = {"sentences": len(s)}
    if s:
        stats |= {"median": st.median(s), "shortest": s[0], "longest": s[-1]}
    return {"must": must, "look": look, "counts": dict(counts), "stats": stats, "reference": (c.get("rhythm") or {}).get("reference")}


def protected(text: str, lang: str) -> Counter:
    """Everything a revision has to leave alone: quotations, Chinese characters, numbers, note calls, titles."""
    spans = [re.sub(r"\s+", " ", m).strip() for m in QUOTE.get(lang, QUOTE["en"]).findall(text)]
    spans += CJK.findall(text) if lang != "zh" else re.findall(r"《[^《》]+》|〈[^〈〉]+〉", text)
    spans += re.findall(r"\d+(?:[–\-.:]\d+)*[a-d]?", text)
    spans += re.findall(rf"[{SUP}]+", text)
    spans += re.findall(r"(?<!\*)\*[^*\n]+\*(?!\*)", text)
    spans += re.findall(r"\[(?:VERIFY|À VÉRIFIER|待核)[^\]]*\]", text)
    return Counter(spans)


# Words that carry how sure the author is; a revision that changes their number needs a second look.
HEDGE = {
    "en": r"\b(may|might|could|would|seems?|appears?|suggests?|perhaps|probably|possibly|likely|plausibl[ey]|presumably)\b",
    "zh": r"或許|可能|也許|似乎|大抵|未必|當可|或可|疑為|不免",
    "fr": r"\b(peut-être|sans doute|vraisemblablement|probablement|sembl\w+|paraît|pourrai\w+|serai\w+|aurai\w+|il est permis de)\b",
}


def compare(before: str, after: str, lang: str) -> dict:
    b, a = protected(before, lang), protected(after, lang)
    neg = {"en": r"\b(not|no|never|neither|nor|without)\b|n['’]t\b", "zh": r"不|未|無|非|沒有", "fr": r"\b(ne|non|jamais|aucune?|ni|sans)\b|\bn['’]"}[lang]
    cnt = lambda rx, t: len(re.findall(rx, _outside_quotes(t, lang), re.I))
    return {
        "lost": sorted((b - a).elements()), "added": sorted((a - b).elements()),
        "hedges": {"before": cnt(HEDGE[lang], before), "after": cnt(HEDGE[lang], after)},
        "negations": {"before": cnt(neg, before), "after": cnt(neg, after)},
        "ok": not (b - a) and not (a - b),
    }
