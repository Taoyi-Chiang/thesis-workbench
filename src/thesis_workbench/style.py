"""Measure a Chinese draft against a model corpus, and plan a revision that keeps natural variation.

Statistics: for each feature the draft is compared with thousands of pseudo-drafts of the same length,
drawn from the model corpus in blocks of neighbouring paragraphs (block bootstrap), so uneven use of a
word inside one author's own writing is taken into account. The Benjamini-Hochberg procedure then limits
false alarms across all features.

Chance: where the draft uses something too often, the number to aim for is itself drawn from the model's
own range, and the places to revise are drawn at random. A seed is returned so a plan can be repeated.
Nothing here rewrites text. Only numbers are stored in the profile, never the corpus.
"""
from __future__ import annotations

import json
import random
import re
import zipfile
from bisect import bisect_left, bisect_right
from pathlib import Path
from xml.etree import ElementTree as ET

from . import prose

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
BLOCK = 5        # neighbouring paragraphs drawn together
DRAWS = 5000     # pseudo-drafts
FDR = 0.05
COMMON = 10      # per thousand in the model: a grammar word ("the", 的, de), a sign of sentence shape, not something to swap
CAP = 12         # most places to revise for one word in one round
RHYTHM = ("句長中位數", "短句界線（第10百分位）", "長句界線（第90百分位）", "句長參差（四分位距）", "每句分句數",
          "分句平均長度", "短分句（%）", "長分句（%）", "問句（%）", "每段句數")
# unit of length; shortest draft worth testing; paragraph long enough to read closely; limits of a short and a long clause
LANG = {
    "zh": {"unit": "字", "min": 1500, "para": 120, "short": 6, "long": 20, "per": 1000},
    "en": {"unit": "words", "min": 900, "para": 60, "short": 4, "long": 15, "per": 1000},
    "fr": {"unit": "mots", "min": 900, "para": 60, "short": 4, "long": 15, "per": 1000},
}
SENT = re.compile(r"(?<=[。？！])")
CLAUSE = {"zh": re.compile(r"[，；：。？！]"), "west": re.compile(r"[,;:()–—]|(?<=\w)[.?!…](?=\W|$)")}
END = re.compile(r"^(?:[一二三四五六七八九十]+、)?\s*(徵引書目|徵引文獻|參考書目|參考文獻|引用書目|引用文獻)|^(?:\d+\.?\s*)?(Bibliograph(y|ie)|References|Références( bibliographiques)?|Works Cited|Notes)\s*$", re.I)
START = re.compile(r"^(?:[一二三四五六七八九十]+、|第[一二三四五六七八九十]+[章節])?\s*(前言|緒論|導論|緒言|引言)$|^(?:[\dIVX]+\.?\s*)?Introduction\s*$", re.I)


# ---------------------------------------------------------------- reading
def _docx(path: Path, quote_fonts: tuple[str, ...]) -> list[str]:
    """Body paragraphs. Tables, notes, headings and block quotations are left out."""
    with zipfile.ZipFile(path) as z:
        body = ET.fromstring(z.read("word/document.xml")).find(W + "body")
    out = []
    for p in body.findall(W + "p"):
        runs = [(("".join(t.text or "" for t in r.iter(W + "t"))), r.find(f"{W}rPr/{W}rFonts")) for r in p.iter(W + "r")]
        runs = [(t, f.get(W + "eastAsia") if f is not None else None) for t, f in runs if t.strip()]
        text = "".join(t for t, _ in runs).strip()
        if not text:
            continue
        ind = p.find(f"{W}pPr/{W}ind")
        left = max((int(float(ind.get(W + k) or 0)) for k in ("left", "start", "leftChars", "startChars")), default=0) if ind is not None else 0
        quoted = all(f in quote_fonts for _, f in runs) or left > 0
        out.append(("> " if quoted else "") + text)
    return out


def read_paragraphs(text: str = "", path: str = "", lang: str = "zh", quote_fonts=("標楷體", "BiauKai", "DFKai-SB")) -> list[str]:
    if path:
        f = Path(path)
        if not f.is_file():
            raise ValueError(f"找不到檔案：{path}")
        if f.suffix.lower() == ".docx":
            try:
                raw = _docx(f, tuple(quote_fonts))
            except (zipfile.BadZipFile, KeyError, ET.ParseError, PermissionError) as e:
                raise ValueError(f"讀不了 {f.name}（Word 開著時可能鎖住）：{e}") from e
        elif f.suffix.lower() in (".md", ".txt"):
            raw = re.split(r"\n\s*\n", f.read_text(encoding="utf-8"))
        else:
            raise ValueError("path 只收 .docx、.md、.txt。")
    else:
        raw = re.split(r"\n\s*\n", text)
    raw = [re.sub(r"\s*\n\s*", "" if lang == "zh" else " ", p).strip() for p in raw]
    heads = [i for i, p in enumerate(raw) if START.match(p.lstrip("# "))]
    if heads:
        raw = raw[heads[0] + 1:]
    keep = []
    for p in raw:
        if END.match(p.lstrip("# ")):
            break
        p = re.sub(r"\[\^?\d+\](?!:)|[⁰¹²³⁴⁵⁶⁷⁸⁹]+", "", p)
        if p.startswith((">", "#", "|", "[^")):
            continue
        if lang == "zh":
            if p.startswith(("表", "圖")) or not re.search(r"[。？！]", p) or "，" not in p:
                continue
        elif len(prose.words(p)) < 25 or not re.search(r"[.?!»”]\s*$", p):
            continue
        keep.append(p)
    return keep


def own_words(p: str, lang: str = "zh") -> str:
    """The author's own wording: quotations and parentheses are taken out, the sentence stays whole."""
    if lang != "zh":
        p = prose.QUOTE[lang].sub("“Q”", re.sub(r"\*+|_", "", p))
        return re.sub(r"\s+", " ", re.sub(r"\([^()]*\)|\[[^\[\]]*\]", "", prose.CJK.sub("", p))).strip()
    for _ in range(2):
        p = re.sub(r"『[^『』]*』", "", p)
    p = re.sub(r"「[^「」]*」", "「引」", p)
    p = re.sub(r"（[^（）]*）", "", p)
    return re.sub(r"《[^《》]*》|〈[^〈〉]*〉", "〈書〉", re.sub(r"\s+", "", p))


# ---------------------------------------------------------------- measuring
def _size(s: str, lang: str) -> int:
    return len(s) if lang == "zh" else len(prose.words(s))


def measure(p: str, features: dict[str, str], lang: str = "zh") -> list:
    """[length, sentence lengths, clause lengths summed, clauses, short clauses, long clauses, questions, counts]"""
    t, L = own_words(p, lang), LANG[lang]
    ss = [s for s in (SENT.split(t) if lang == "zh" else prose.sentences(t, lang)) if _size(s, lang) > (3 if lang == "zh" else 1)]
    cut = CLAUSE["zh" if lang == "zh" else "west"]
    cl = [[n for n in (_size(c, lang) for c in cut.split(s) if c) if n] for s in ss]
    flags = 0 if lang == "zh" else re.I
    return [_size(t, lang), [_size(s, lang) for s in ss], [sum(c) for c in cl], [len(c) for c in cl], [sum(x <= L["short"] for x in c) for c in cl],
            [sum(x >= L["long"] for x in c) for c in cl], sum(("？" if lang == "zh" else "?") in s for s in ss),
            [len(re.findall(rx, t, flags)) for rx in features.values()]]


def _pct(s: list, q: float) -> float:
    k = (len(s) - 1) * q
    i = int(k)
    return s[i] + (s[min(i + 1, len(s) - 1)] - s[i]) * (k - i)


def summarise(paras: list[list], names: list[str]) -> dict[str, float]:
    n = sum(p[0] for p in paras) or 1
    s = sorted(x for p in paras for x in p[1])
    m = len(s) or 1
    nc = sum(sum(p[3]) for p in paras) or 1
    out = dict(zip(RHYTHM, (
        _pct(s, .5), _pct(s, .1), _pct(s, .9), _pct(s, .75) - _pct(s, .25), nc / m, sum(sum(p[2]) for p in paras) / nc,
        100 * sum(sum(p[4]) for p in paras) / nc, 100 * sum(sum(p[5]) for p in paras) / nc,
        100 * sum(p[6] for p in paras) / m, m / len(paras)))) if s else {}
    for i, k in enumerate(names):
        out[k] = 1000 * sum(p[7][i] for p in paras) / n
    return out


def build_profile(folder: str | Path, features: dict[str, str], lang: str = "zh") -> dict:
    """One .txt per source, paragraphs separated by a blank line.

    A file name starting with "_" widens the range of normal variation but is never offered as a rhythm to follow."""
    files = sorted(Path(folder).glob("*.txt"))
    if not files:
        raise ValueError(f"{folder} 裡沒有 .txt 母本。每部書一個檔，段落之間空一行。")
    src = []
    for f in files:
        ps = [measure(p, features, lang) for p in re.split(r"\n\s*\n", f.read_text(encoding="utf-8")) if p.strip()]
        src.append({"name": f.stem, "chars": sum(p[0] for p in ps), "paras": [p for p in ps if p[1]]})
    return {"lang": lang, "features": features, "sources": src}


def _draws(profile: dict, size: int, rng: random.Random, n: int) -> list[dict]:
    names, src = list(profile["features"]), profile["sources"]
    out = []
    for i in range(n):
        paras, got = [], 0
        ps = src[i % len(src)]["paras"]      # one source per pseudo-draft: books differ, and that counts
        while got < size:
            at = rng.randrange(len(ps))
            for j in range(BLOCK):
                paras.append(ps[(at + j) % len(ps)])
                got += paras[-1][0]
                if got >= size:
                    break
        out.append(summarise(paras, names))
    return out


def compare_with_model(paras: list[str], profile: dict, seed: int = 0, draws: int = DRAWS) -> tuple[dict, dict]:
    names, lang = list(profile["features"]), profile["lang"]
    mine = [m for m in (measure(p, profile["features"], lang) for p in paras) if m[1]]
    size, least = sum(m[0] for m in mine), LANG[lang]["min"]
    if size < least:
        raise ValueError(f"扣掉引文只有 {size} 字，不到 {least} 字，統計看不出東西。請給整節或整篇。")
    obs = summarise(mine, names)
    sims = _draws(profile, size, random.Random(seed), draws)
    dist = {k: sorted(s[k] for s in sims) for k in obs}
    rows = {}
    for k, v in obs.items():
        d = dist[k]
        lo, hi = bisect_right(d, v + 1e-9), len(d) - bisect_left(d, v - 1e-9)   # at or below, at or above
        rows[k] = {"value": round(v, 2), "low": round(_pct(d, .05), 2), "high": round(_pct(d, .95), 2), "median": round(_pct(d, .5), 2),
                   "p": min(1.0, 2 * (min(lo, hi) + 1) / (len(d) + 1)), "side": "高" if hi < lo else "低"}
    order, cut = sorted(rows, key=lambda k: rows[k]["p"]), 0
    for i, k in enumerate(order, 1):
        if rows[k]["p"] <= FDR * i / len(order):
            cut = i
    for i, k in enumerate(order, 1):
        rows[k]["flag"] = i <= cut
        rows[k]["p"] = round(rows[k]["p"], 4)
    return rows, {"chars": size, "paragraphs": len(mine), "dist": dist, "measured": mine}


# ---------------------------------------------------------------- planning with chance
def plan(paras: list[str], profile: dict, moves: list[dict] | None = None, seed: int | None = None, settings: dict | None = None) -> dict:
    seed = random.SystemRandom().randrange(1, 10**6) if not seed else int(seed)
    rng, st = random.Random(seed), settings or {}
    rows, info = compare_with_model(paras, profile)      # the statistics do not depend on the seed
    names, lang = list(profile["features"]), profile["lang"]
    paras = [p for p in paras if measure(p, {}, lang)[1]]
    reduce, scarce, rhythm, common = [], [], [], []
    for k, r in sorted(rows.items(), key=lambda x: x[1]["p"]):
        if not r["flag"]:
            continue
        head = {"feature": k, "now": r["value"], "model": [r["low"], r["high"]]}
        if k in RHYTHM:
            rhythm.append(head | {"side": r["side"]})
            continue
        if r["median"] >= COMMON:
            common.append(head | {"side": r["side"]})
            continue
        d = info["dist"][k]
        target = d[rng.randrange(int(len(d) * .1), int(len(d) * .9))]   # not the mean: one value from the model's own range
        if r["side"] == "低":
            scarce.append(head)
            continue
        have = sum(m[7][names.index(k)] for m in info["measured"])
        drop = max(0, have - round(target * info["chars"] / 1000))
        spots = [(i, m.start(), m.end()) for i, p in enumerate(paras, 1) for m in re.finditer(profile["features"][k], _mask(p, lang), 0 if lang == "zh" else re.I)]
        rng.shuffle(spots)
        now = min(drop, int(st.get("cap", CAP)))
        pad = 14 if lang == "zh" else 40
        reduce.append(head | {"count": have, "above": drop, "revise": now, "places": [
            {"para": i, "context": paras[i - 1][max(0, a - pad):b + pad]} for i, a, b in spots[:now + max(2, now // 3)]]})
    # A share of paragraphs, drawn at random, gets a model rhythm to look at; the others are left as they are.
    share = float(st.get("share", .35))
    pool = [i for i, p in enumerate(paras, 1) if _size(own_words(p, lang), lang) >= LANG[lang]["para"]]
    picked = sorted(rng.sample(pool, min(len(pool), max(1, round(len(pool) * share))))) if pool else []
    models = [s for s in profile["sources"] if not s["name"].startswith("_")] or profile["sources"]
    look, last = [], None
    for i in picked:
        n = _size(own_words(paras[i - 1], lang), lang)
        near = [p for s in models for p in s["paras"] if .75 * n <= p[0] <= 1.33 * n and len(p[1]) > 1]
        item = {"para": i, "opening": paras[i - 1][:24 if lang == "zh" else 60], "sentences": measure(paras[i - 1], {}, lang)[1]}
        if near:
            item["modelRhythm"] = rng.choice(near)[1]
        if moves:
            bag = [m for m in moves if m.get("id") != last]
            two = rng.sample(bag, min(2, len(bag)))
            last = two[0].get("id") if two else None
            item["moves"] = [{"id": m.get("id"), "when": m.get("when")} for m in two]
        look.append(item)
    return {"seed": seed, "lang": lang, "unit": LANG[lang]["unit"], "chars": info["chars"], "paragraphs": info["paragraphs"],
            "corpus": [{"name": s["name"], "chars": s["chars"], "paragraphs": len(s["paras"])} for s in profile["sources"]],
            "tested": len(rows), "flagged": sum(r["flag"] for r in rows.values()),
            "reduce": reduce, "scarce": scarce, "rhythm": rhythm, "common": common, "paragraphsToRead": look,
            "untouched": [i for i in range(1, len(paras) + 1) if i not in picked and i not in {x["para"] for r in reduce for x in r["places"]}]}


def _mask(p: str, lang: str = "zh") -> str:
    """Quotations, parentheses and titles blanked out, positions unchanged."""
    blank = lambda m: m.group(0)[0] + "\u3000" * (len(m.group(0)) - 2) + m.group(0)[-1]
    if lang != "zh":
        return re.sub(r"\([^()]*\)|\[[^\[\]]*\]", blank, prose.QUOTE[lang].sub(blank, p))
    for rx in (r"『[^『』]*』", r"「[^「」]*」", r"（[^（）]*）", r"《[^《》]*》", r"〈[^〈〉]*〉"):
        p = re.sub(rx, blank, p)
    return p


def before_after(before: list[str], after: list[str], profile: dict) -> dict:
    b, _ = compare_with_model(before, profile)
    a, _ = compare_with_model(after, profile)
    row = lambda k: {"feature": k, "before": b[k]["value"], "after": a[k]["value"], "model": [a[k]["low"], a[k]["high"]]}
    return {"settled": [row(k) for k in b if b[k]["flag"] and not a[k]["flag"]],
            "still": [row(k) for k in b if b[k]["flag"] and a[k]["flag"]],
            "new": [row(k) for k in b if a[k]["flag"] and not b[k]["flag"]],
            "flagged": {"before": sum(r["flag"] for r in b.values()), "after": sum(r["flag"] for r in a.values())}}


def overlap(paras: list[str], folder: str | Path, lang: str = "zh", n: int = 8) -> list[dict]:
    """Runs of n or more characters (words, in Western languages) shared with the model corpus, outside quotations."""
    units = (lambda t: re.findall(r"[\u3400-\u9fff]", t)) if lang == "zh" else (lambda t: [w.lower().replace("’", "'") for w in prose.words(t)])
    chunks = r"[^\u3400-\u9fff]+" if lang == "zh" else r"[“”«»()\[\]\u3000]+"
    seen = set()
    for f in Path(folder).glob("*.txt"):
        t = units(f.read_text(encoding="utf-8"))
        seen.update(tuple(t[i:i + n]) for i in range(len(t) - n + 1))
    out, glue = [], "" if lang == "zh" else " "
    for i, p in enumerate(paras, 1):
        for run in re.split(chunks, _mask(p, lang)):
            u, j = units(run), 0
            while j <= len(u) - n:
                k = j + n
                if tuple(u[j:k]) not in seen:
                    j += 1
                    continue
                while k < len(u) and tuple(u[k - n + 1:k + 1]) in seen:
                    k += 1
                out.append({"para": i, "found": glue.join(u[j:k])})
                j = k
    return out


def save_profile(profile: dict, path: str | Path) -> None:
    Path(path).write_text(json.dumps(profile, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
