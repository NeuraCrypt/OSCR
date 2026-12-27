"""OSCR Journals, phase 3: the review dossier of one paper, what the machine checked and the questions a
human reviewer answers.

`oscr findings dossier --doi D --out dossier.json` turns the paper's findings (oscr/findings.py) into:

- **facts**: what the machine checked by itself. Comparing a value of the paper with a value of the code is
  the machine's work (the rules propose, the local model confirms, oscr/secondread.py); no human is asked to
  do it again. Each fact carries its evidence (the paper's own sentence, the code's lines around the line the
  rules read) and the reviewer may mark it "the machine is wrong here", with a reason.
- **cards**: the questions that need a researcher's judgement, never a check of numbers (the owner's
  decision of 2026-12-14: "ce n'est pas le genre de questions qu'on donne à un humain"):
  1. `impact`, one per difference inside an aligned pair that the local model did not rule out: can it
     change a result?
  2. `missing`: is a step of the analysis the Methods describe missing from the repository?
  3. `method`: is the statistical test or the processing the code applies right for this design?
  4. `reproducible`: could a researcher of the field redo the main analysis from this repository?
  Every card has its answers and their points (POINTS), the same on the page and here.

The score (score()): a match the machine found is worth its point; each card is worth its weight times the
points of the answer; "I cannot tell" lowers the coverage, never the score.

Private by construction: the dossier holds sentences and paragraphs of the paper and lines of the authors'
code, for the reviewers only. A published report shows the paper's words only under an open licence
(decision D1). Every email address is masked (the owner's rule). Reads the findings file and the harvester's
database read-only; never runs any code (D00-11).
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from . import findings, secondread
from .catalog import mask_emails

FORMAT = "oscr-journals-dossier-2"
MAX_MATCHES = 12
MAX_UNDOCUMENTED = 6
MAX_IMPACT = 12
MAX_FILES = 200
AROUND = 8  # code lines shown on each side of the line the rules read

SETTING = {
    "highpass": "High-pass filter",
    "lowpass": "Low-pass filter",
    "notch": "Line-noise notch filter",
    "resample": "Resampling",
    "sampling": "Sampling rate",
    "epoch": "Epoch window",
    "baseline": "Baseline window",
    "ica_components": "Number of ICA components",
    "alpha": "Significance threshold (alpha)",
    "permutations": "Number of permutations",
    "reject": "Amplitude rejection threshold",
}
UNIT_WORDS = {"Hz": "Hz", "s": "s", "count": "", "p": "", "uV": "µV"}

FACT_WORDS = {
    "match": "Same value in the paper and in the code.",
    "gap": "The code lines tied to this paragraph set another value.",
    "not_found": "The machine did not find the paper's value in the code, which sets another value somewhere. "
                 "The machine often misreads this case.",
    "missing": "The paper states this setting; the machine found no code that sets it.",
    "undocumented": "The code applies this setting; the paper never states it.",
}
# Alpha is a match when one value is half the other (findings.same_kind): said, since the two numbers differ.
HALF_ALPHA = "One value is half the other, as when a two-sided test at 0.05 puts 0.025 on each side."
MODEL_WORDS = {
    "different": "The local model confirmed the difference.",
    "same": "The local model found no difference: the rules were probably wrong.",
    "cannot_tell": "The local model could not tell.",
    "invalid": "The local model's answer did not hold up: not counted.",
    "no_context": "The local model had too little context to read it.",
    None: "The local model has not read it yet.",
}

# The questions, their answers, and the points of each answer (None: "I cannot tell", out of the score).
CARDS = {
    "impact": {
        "weight": 1,
        "question": "Can this difference change a result of the paper?",
        "help": "Read the paper's sentence and the code. Think of the figures and the statistics that depend on "
                "this setting.",
        "options": [("no_effect", "No, it changes no result", 1), ("detail", "It changes a detail, not a conclusion", 0.5),
                    ("main_result", "It can change a main result", 0), ("machine_wrong", "There is no real difference: the machine is wrong", None),
                    ("cannot_tell", "I cannot tell", None)],
    },
    "missing": {
        "weight": 3,
        "question": "Is a step of the analysis described in the Methods missing from the repository?",
        "help": "Open the paper's Methods and the repository's files. The list below is what the machine could not "
                "find; it may be incomplete.",
        "options": [("nothing", "Nothing important is missing", 1), ("minor", "A minor step is missing", 0.5),
                    ("main", "A step needed for a main result is missing", 0), ("cannot_tell", "I cannot tell", None)],
    },
    "method": {
        "weight": 3,
        "question": "Is the statistical test, or the processing, that the code applies right for this design?",
        "help": "For example: a paired test for repeated measures, a correction for multiple comparisons, the right "
                "unit of analysis (trials or participants).",
        "options": [("right", "Yes, it is right for this design", 1), ("doubtful", "It is doubtful", 0.5),
                    ("wrong", "No, it is not right", 0), ("cannot_tell", "I cannot tell", None)],
    },
    "reproducible": {
        "weight": 3,
        "question": "Could a researcher of your field redo the main analysis from this repository?",
        "help": "Look at the README, how to get the data, the order of the scripts and what they need.",
        "options": [("easily", "Yes, easily", 1), ("with_effort", "Yes, with much effort or guessing", 0.5),
                    ("no", "No", 0), ("cannot_tell", "I cannot tell", None)],
    },
}
_STATS = re.compile(r"\b(?:t-?tests?|anovas?|permutation|cluster-based|wilcoxon|mann-whitney|regression|mixed[- ]effects?"
                    r"|bonferroni|fdr|false discovery|holm|multiple comparisons?|correlat\w+|chi-square|bayes\w*"
                    r"|significan\w+|p\s*[<=>]|alpha\s*=)", re.I)
_METHODS = re.compile(r"method|statist|analys|procedure", re.I)
_RESULTS = re.compile(r"^\s*(?:results?|discussion|conclusion)", re.I)
_README = re.compile(r"(?:^|/)readme(?:\.\w+)?$", re.I)


def _sentence(paragraph: str, phrase: str) -> str:
    """The paper's own sentence (its case and its signs) that holds the rules' phrase."""
    if not paragraph:
        return phrase
    probe = phrase[20:70] if len(phrase) > 80 else phrase
    for s in findings._sentences(paragraph):
        if probe and probe in findings._normalize(s):
            return s.strip()
    return secondread.paragraph_window(paragraph, phrase, 600).strip()


def _value(text: str, unit: str) -> str:
    if not text:
        return ""
    words = UNIT_WORDS.get(unit, "")
    return f"{text} {words}".strip()


def _code_lines(text: str | None, line: int | None) -> tuple[list[dict], int | None]:
    if not text or not line:
        return [], None
    rows, _ = secondread.excerpt(text, line, AROUND)
    return [{"n": n, "text": mask_emails(s)} for n, s in rows], line


def _status(f: sqlite3.Row) -> str:
    if f["verdict"] == "not_found" and not f["code_value"]:
        return "missing"
    return f["verdict"]


def _half_alpha(f: sqlite3.Row) -> bool:
    try:
        return f["kind"] == "alpha" and not findings.same((float(f["paper_value"]),), (float(f["code_value"]),))
    except (TypeError, ValueError):
        return False


def _fact(f: sqlite3.Row, paragraphs: dict[int, str], files: dict[tuple[str, str], str],
          model: dict[int, str]) -> dict:
    lines, at = _code_lines(files.get((f["repo"], f["path"])), f["line"])
    status = _status(f)
    sentence = mask_emails(_sentence(paragraphs.get(f["paragraph"], ""), f["paper_phrase"])) if f["paper_phrase"] else ""
    fact = {
        "id": "",
        "finding": f["id"],
        "setting": SETTING[f["kind"]],
        "status": status,
        "words": HALF_ALPHA if status == "match" and _half_alpha(f) else FACT_WORDS[status],
        "paper": {"says": _value(f["paper_value"], f["unit"]), "sentence": sentence},
        "code": {"sets": _value(f["code_value"], f["unit"]), "repo": f["repo"] or "", "path": f["path"] or "",
                 "line": at, "lines": lines,
                 "others": [_value(v, f["unit"]) for v in json.loads(f["other_values"] or "[]")]},
        "method": f["method"],
    }
    if status in ("gap", "not_found"):
        fact["model"] = model.get(f["id"])
        fact["model_words"] = MODEL_WORDS.get(fact["model"], MODEL_WORDS[None])
    return fact


def _rows(out: sqlite3.Connection, doi: str) -> list[sqlite3.Row]:
    return out.execute("SELECT * FROM finding WHERE lower(doi) = lower(?) ORDER BY id", (doi,)).fetchall()


def select(rows: list[sqlite3.Row]) -> dict[str, list[sqlite3.Row]]:
    """The findings the dossier shows, by what they say, each question asked once."""
    seen: set[tuple] = set()

    def fresh(rs: list[sqlite3.Row]) -> list[sqlite3.Row]:
        # The same values of the same setting are shown once (a pair's gap is often the paper's too).
        kept = []
        for r in rs:
            k = (r["kind"], r["paper_value"], r["code_value"])
            if k not in seen:
                seen.add(k)
                kept.append(r)
        return kept

    by = {s: [r for r in rows if _status(r) == s] for s in ("gap", "not_found", "match", "missing", "undocumented")}
    # "Never stated in the paper" is false when the same value of the same setting is a match elsewhere.
    stated = {(r["kind"], r["code_value"]) for r in by["match"]}
    by["undocumented"] = [r for r in by["undocumented"] if (r["kind"], r["code_value"]) not in stated]
    # A paper often states two values of one setting (the amplifier's filter, then the analysis's). The code of
    # the second is no difference from the first: no code was found for the first, and that is what is said.
    second = [r for r in by["not_found"] if (r["kind"], r["code_value"]) in stated]
    by["not_found"] = [r for r in by["not_found"] if (r["kind"], r["code_value"]) not in stated]
    by["missing"] += [dict(r) | {"code_value": "", "repo": "", "path": "", "line": None, "other_values": "[]"}
                      for r in second]
    return {
        "differences": fresh(by["gap"]) + fresh(by["not_found"]),
        "matches": fresh(by["match"])[:MAX_MATCHES],
        "missing": fresh(by["missing"]),
        "undocumented": fresh(by["undocumented"])[:MAX_UNDOCUMENTED],
    }


def _model_answers(out: sqlite3.Connection, ids: list[int]) -> dict[int, str]:
    if not ids or not findings._has_table(out, "second_read"):
        return {}
    # Several models may have read a finding (the nightly comparison): the default model's answer wins, then
    # the latest of the others.
    marks = ",".join("?" * len(ids))
    return {r["finding_id"]: r["verdict"] for r in out.execute(
        f"SELECT finding_id, verdict FROM second_read WHERE finding_id IN ({marks}) "
        "ORDER BY (model = ?), at", [*ids, secondread.DEFAULT_MODEL])}


def _context(source: sqlite3.Connection, cache: Path | str, article_id: str):
    a = source.execute("SELECT id, doi, title, journal, published, license, fulltext_id, pmcid FROM article "
                       "WHERE id = ?", (article_id,)).fetchone()
    xml = findings.cached_fulltext(cache, a) if a else None
    paras = findings.paragraphs(xml) if xml else []
    files = {(d["repo"], d["path"]): d["text"] for d in findings.code_files(source, article_id)}
    return paras, files, a


def _repository(source: sqlite3.Connection, article_id: str) -> list[dict]:
    """Every file of the paper's code repositories (path, language, lines), for the reviewer to look over."""
    rows = source.execute(
        "SELECT DISTINCT f.repo, f.path, f.language, f.kind, f.lines FROM file f JOIN link l ON l.repo = f.repo "
        "WHERE l.article_id = ? AND l.role = 'code' ORDER BY f.repo, f.path", (article_id,)).fetchall()
    repos: dict[str, dict] = {}
    for r in rows:
        repo = repos.setdefault(r["repo"], {"repo": r["repo"], "files": [], "more": 0, "readme": False})
        if _README.search(r["path"]):
            repo["readme"] = True
        if len(repo["files"]) < MAX_FILES:
            repo["files"].append({"path": r["path"], "language": r["language"] or "", "lines": r["lines"]})
        else:
            repo["more"] += 1
    return list(repos.values())


def _stats_paragraphs(paras: list, n: int = 2) -> list[dict]:
    """The paragraphs of the paper that say most about its statistics."""
    scored = []
    for p in paras:
        hits = len(_STATS.findall(p.text))
        if hits >= 2:
            # The Methods describe the tests; the Results only report them.
            where = 0 if _METHODS.search(p.section or "") else 1 if not _RESULTS.search(p.section or "") else 2
            scored.append((where, -hits, p.index, p))
    scored.sort(key=lambda t: t[:3])
    return [{"section": p.section, "text": mask_emails(p.text)} for *_, p in sorted(scored[:n], key=lambda t: t[2])]


def _author_orcids(source: sqlite3.Connection, article_id: str) -> list[str]:
    """The ORCID iDs the paper's metadata gives its authors: who may answer the dossier as an author."""
    from . import entities
    if not findings._has_table(source, "paper_author"):
        return []
    ids = [entities.orcid(r[0]) for r in source.execute(
        "SELECT orcid FROM paper_author WHERE article_id = ? AND orcid != '' ORDER BY position", (article_id,))]
    return list(dict.fromkeys(i for i in ids if i))


def _card(kind: str, **context) -> dict:
    c = CARDS[kind]
    return {"id": "", "type": kind, "question": c["question"], "help": c["help"], "weight": c["weight"],
            "options": [{"value": v, "label": label, "points": pts} for v, label, pts in c["options"]], **context}


def build(out: sqlite3.Connection, source: sqlite3.Connection, cache: Path | str, doi: str) -> tuple[dict, dict]:
    """The dossier the reviewer's page receives, and its key (which finding is behind each fact), kept apart."""
    rows = _rows(out, doi)
    if not rows:
        raise ValueError(f"{doi}: no finding (run `oscr findings run --doi {doi}` first)")
    paras, files, a = _context(source, cache, rows[0]["article_id"])
    paper = {"doi": doi, "title": a["title"] if a else "", "journal": a["journal"] if a else "",
             "published": a["published"] if a else "", "licence": a["license"] if a else "",
             "authors_orcid": _author_orcids(source, rows[0]["article_id"])}
    return assemble(out, rows, paras, files, paper, _repository(source, rows[0]["article_id"]))


def build_submission(out: sqlite3.Connection, ident: str, jats: str, files: list[dict], paper: dict) -> tuple[dict, dict]:
    """The dossier of a paper an author submitted (oscr/journalsintake.py): its text and its code come from
    the submission, not from the harvester's database. ``paper`` gives title, licence and authors_orcid."""
    rows = _rows(out, ident)
    paras = findings.paragraphs(jats)
    texts = {(f["repo"], f["path"]): f["text"] for f in files if f.get("text")}
    repos: dict[str, dict] = {}
    for f in files:
        repo = repos.setdefault(f["repo"], {"repo": f["repo"], "files": [], "more": 0, "readme": False})
        if _README.search(f["path"]):
            repo["readme"] = True
        if len(repo["files"]) < MAX_FILES:
            repo["files"].append({"path": f["path"], "language": f.get("language") or "", "lines": f.get("lines")})
        else:
            repo["more"] += 1
    meta = {"doi": ident, "title": paper.get("title", ""), "journal": paper.get("journal", ""),
            "published": paper.get("published", ""), "licence": paper.get("licence", ""),
            "authors_orcid": list(paper.get("authors_orcid", []))}
    return assemble(out, rows, paras, texts, meta, list(repos.values()))


def assemble(out: sqlite3.Connection, rows: list[sqlite3.Row], paras: list, files: dict[tuple[str, str], str],
             paper: dict, repositories: list[dict]) -> tuple[dict, dict]:
    """Facts and questions from a paper's findings, its paragraphs and its code's texts."""
    chosen = select(rows)
    text_of = {p.index: p.text for p in paras}
    model = _model_answers(out, [r["id"] for r in chosen["differences"]])
    facts = []
    for group in ("differences", "matches", "missing", "undocumented"):
        facts += [_fact(r, text_of, files, model) for r in chosen[group]]
    for n, f in enumerate(facts, 1):
        f["id"] = f"f{n:02d}"

    cards = []
    # Only a difference inside an aligned pair is asked about (the code lines tied to the paragraph), and not
    # when the local model said there was none: a value merely missing from the whole code is too often a
    # misreading of the rules (rules-v2 check on 60 unseen papers: 0 of 25 right), it stays a fact.
    for f in facts:
        if f["status"] == "gap" and f.get("model") not in ("same", "invalid") and \
                sum(c["type"] == "impact" for c in cards) < MAX_IMPACT:
            cards.append(_card("impact", fact=f["id"], setting=f["setting"]))
    cards.append(_card("missing", facts=[f["id"] for f in facts if f["status"] == "missing"]))
    cards.append(_card("method", paragraphs=_stats_paragraphs(paras)))
    cards.append(_card("reproducible"))
    for n, c in enumerate(cards, 1):
        c["id"] = f"c{n:02d}"

    key = {"format": FORMAT + "-key", "doi": paper["doi"], "facts": {f["id"]: f["finding"] for f in facts}}
    for f in facts:
        del f["finding"]  # the reviewer's page never needs the machine's row numbers
    dossier = {
        "format": FORMAT,
        "paper": paper,
        "method": findings.METHOD,
        "facts": facts,
        "repositories": repositories,
        "cards": cards,
        "rules": {"justification_min_words": 15, "assessment_words": [100, 250]},
    }
    return dossier, key


def score(dossier: dict, answers: dict[str, str]) -> dict:
    """The paper's score from one reviewer's answers, out of 100: each match the machine found is worth 1 point;
    each card its weight times the points of the answer. "I cannot tell" (and "the machine is wrong") are out
    of the score and lower the coverage. The page computes the same (journals/ui/review.js score())."""
    matches = sum(1 for f in dossier["facts"] if f["status"] == "match")
    earned, possible, judged, total = float(matches), float(matches), 0.0, 0.0
    for c in dossier["cards"]:
        w = c["weight"]
        total += w
        points = {o["value"]: o["points"] for o in c["options"]}
        a = answers.get(c["id"])
        if a in points and points[a] is not None:
            earned += w * points[a]
            possible += w
            judged += w
    return {"score": round(100 * earned / possible) if possible else None,
            "coverage": round(100 * judged / total) if total else None,
            "matches": matches, "judged": judged, "of": total}


def write(dossier: dict, key: dict, out_path: Path | str) -> tuple[Path, Path]:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dossier, ensure_ascii=False, indent=1), encoding="utf-8")
    k = p.with_name(re.sub(r"\.json$", "", p.name) + ".key.json")
    k.write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    return p, k
