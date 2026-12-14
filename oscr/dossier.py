"""OSCR Journals, phase 3: the review dossier of one paper, the cards a human reviewer answers.

`oscr findings dossier --doi D --out dossier.json` turns the paper's findings (oscr/findings.py) into
cards for the structured review page (journals/ui, `review.html`). One card asks one question about one
setting: does the code do what the paper says? It shows the paper's own sentence and the code's lines
around the line the rules read, and it keeps the machine's reading (the rules' verdict and, when there is
one, the local model's) for the page to show AFTER the reviewer has answered, never before.

What goes on cards, in this order of need:
- every gap of an aligned pair (the code lines tied to the paragraph set another value);
- every value of the paper the code never sets, when the code sets another value of that kind;
- up to MAX_MATCHES matches (the reviewer confirms what the machine found equal);
- up to MAX_UNDOCUMENTED settings the code applies and the paper never states.
At most MAX_CARDS, then shuffled with a seed drawn from the paper (the order says nothing of the verdicts).

Control cards (the reviewer's honesty and attention, plan part 5): findings of other papers whose true
answer was labelled by hand, mixed in like the others. The page shows them as ordinary cards; the key
(which cards are controls, and their true answer) is written to a separate file, never to the dossier
the reviewer's browser receives.

Private by construction: the dossier holds sentences of the paper and lines of the authors' code for the
reviewers only. A published report shows the paper's words only under an open licence (decision D1).
Every email address is masked (the owner's rule). Reads the findings file and the harvester's database
read-only; never runs any code (D00-11).
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import re
import sqlite3
from pathlib import Path

from . import findings, secondread
from .catalog import mask_emails

FORMAT = "oscr-journals-dossier-1"
MAX_CARDS = 30
MAX_MATCHES = 8
MAX_UNDOCUMENTED = 3
MAX_CONTROLS = 2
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

QUESTIONS = {
    "check": "Does the code do what the paper says for this setting?",
    "undocumented": "The code applies this setting. Does the paper state it anywhere?",
}

MACHINE_WORDS = {
    "match": "The rules read the same value in the paper and in the code.",
    "gap": "The rules read a different value in the code lines tied to this paragraph.",
    "not_found": "The rules did not find the paper's value anywhere in the code; the code sets another value.",
    "undocumented": "The rules found this setting in the code and no value for it in the paper.",
}
MODEL_WORDS = {
    "same": "The local model, reading the same evidence, said the paper and the code agree.",
    "different": "The local model, reading the same evidence, said the paper and the code differ.",
    "cannot_tell": "The local model could not tell from this evidence.",
}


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


def _card(f: sqlite3.Row, paragraphs: dict[int, str], files: dict[tuple[str, str], str],
          model: dict[int, str]) -> dict:
    lines, at = _code_lines(files.get((f["repo"], f["path"])), f["line"])
    kind = "undocumented" if f["verdict"] == "undocumented" else "check"
    paper_text = mask_emails(_sentence(paragraphs.get(f["paragraph"], ""), f["paper_phrase"])) if f["paper_phrase"] else ""
    machine = {"verdict": f["verdict"], "words": MACHINE_WORDS[f["verdict"]], "method": f["method"]}
    if model.get(f["id"]) in MODEL_WORDS:
        machine["model"] = model[f["id"]]
        machine["model_words"] = MODEL_WORDS[model[f["id"]]]
    return {
        "id": "",  # given after the shuffle, so an id says nothing of the order the rules wrote them in
        "finding": f["id"],
        "question": QUESTIONS[kind],
        "type": kind,
        "setting": SETTING[f["kind"]],
        "unit": f["unit"],
        "weight": 1,
        "paper": {"says": _value(f["paper_value"], f["unit"]), "sentence": paper_text},
        "code": {"sets": _value(f["code_value"], f["unit"]), "repo": f["repo"], "path": f["path"],
                 "line": at, "lines": lines,
                 "others": [_value(v, f["unit"]) for v in json.loads(f["other_values"] or "[]")]},
        "machine": machine,
    }


def _rows(out: sqlite3.Connection, doi: str) -> list[sqlite3.Row]:
    return out.execute("SELECT * FROM finding WHERE lower(doi) = lower(?) ORDER BY id", (doi,)).fetchall()


def select(rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """The findings worth a reviewer's time, most needed first, within MAX_CARDS."""
    gaps = [r for r in rows if r["verdict"] == "gap"]
    missing = [r for r in rows if r["verdict"] == "not_found" and r["code_value"]]
    matches = [r for r in rows if r["verdict"] == "match"]
    undocumented = [r for r in rows if r["verdict"] == "undocumented"]
    seen: set[tuple] = set()

    def fresh(rs: list[sqlite3.Row]) -> list[sqlite3.Row]:
        # One card per question: the same values of the same setting in the same file are asked once.
        kept = []
        for r in rs:
            k = (r["kind"], r["paper_value"], r["code_value"], r["path"], r["line"])
            if k not in seen:
                seen.add(k)
                kept.append(r)
        return kept

    chosen = fresh(gaps) + fresh(missing)
    chosen += fresh(matches)[:MAX_MATCHES] + fresh(undocumented)[:MAX_UNDOCUMENTED]
    return chosen[:MAX_CARDS]


def _model_answers(out: sqlite3.Connection, ids: list[int]) -> dict[int, str]:
    if not ids or not findings._has_table(out, "second_read"):
        return {}
    marks = ",".join("?" * len(ids))
    return {r["finding_id"]: r["verdict"] for r in out.execute(
        f"SELECT finding_id, verdict FROM second_read WHERE finding_id IN ({marks}) ORDER BY at", ids)}


def _context(source: sqlite3.Connection, cache: Path | str, article_id: str) -> tuple[dict, dict, sqlite3.Row | None]:
    a = source.execute("SELECT id, doi, title, journal, published, license, fulltext_id, pmcid FROM article "
                       "WHERE id = ?", (article_id,)).fetchone()
    xml = findings.cached_fulltext(cache, a) if a else None
    paragraphs = {p.index: p.text for p in findings.paragraphs(xml)} if xml else {}
    files = {(d["repo"], d["path"]): d["text"] for d in findings.code_files(source, article_id)}
    return paragraphs, files, a


def controls(labelled: Path | str | None, out: sqlite3.Connection, source: sqlite3.Connection,
             cache: Path | str, exclude_doi: str, n: int = MAX_CONTROLS, seed: int = 0) -> list[tuple[dict, str]]:
    """Cards of other papers whose true answer was labelled by hand, with that answer (yes or no)."""
    if not labelled or not Path(labelled).is_file():
        return []
    picks = []
    with Path(labelled).open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            label = (r.get("label") or "").strip().lower()
            if label not in ("right", "wrong") or r["doi"].lower() == exclude_doi.lower():
                continue
            if r["verdict"] not in ("match", "gap"):
                continue
            # A right match and a wrong gap both mean: the code does what the paper says.
            truth = "yes" if (r["verdict"] == "match") == (label == "right") else "no"
            picks.append((int(r["finding"]), truth))
    random.Random(seed).shuffle(picks)
    cards = []
    for fid, truth in picks:
        f = out.execute("SELECT * FROM finding WHERE id = ?", (fid,)).fetchone()
        if f is None or not f["line"]:
            continue
        paragraphs, files, _ = _context(source, cache, f["article_id"])
        card = _card(f, paragraphs, files, {})
        if card["code"]["lines"] and card["paper"]["sentence"]:
            cards.append((card, truth))
        if len(cards) >= n:
            break
    return cards


def build(out: sqlite3.Connection, source: sqlite3.Connection, cache: Path | str, doi: str,
          labelled: Path | str | None = None) -> tuple[dict, dict]:
    """The dossier the reviewer's page receives, and its key (control cards and their answers), kept apart."""
    rows = _rows(out, doi)
    if not rows:
        raise ValueError(f"{doi}: no finding (run `oscr findings run --doi {doi}` first)")
    chosen = select(rows)
    paragraphs, files, a = _context(source, cache, rows[0]["article_id"])
    model = _model_answers(out, [r["id"] for r in chosen])
    cards = [_card(r, paragraphs, files, model) for r in chosen]
    # A control card keeps the machine's own reading, like any card: nothing on the page tells it apart.
    ctrl = controls(labelled, out, source, cache, doi)
    all_cards = cards + [c for c, _ in ctrl]
    seed = int(hashlib.sha256(doi.lower().encode()).hexdigest()[:8], 16)
    random.Random(seed).shuffle(all_cards)
    for n, c in enumerate(all_cards, 1):
        c["id"] = f"c{n:02d}"
    key = {"format": FORMAT + "-key", "doi": doi,
           "controls": {c["id"]: truth for c, truth in ctrl},
           "findings": {c["id"]: c["finding"] for c in all_cards}}
    for c in all_cards:
        del c["finding"]  # the reviewer's page never learns which finding, or which card is a control
    dossier = {
        "format": FORMAT,
        "paper": {"doi": doi, "title": a["title"] if a else "", "journal": a["journal"] if a else "",
                  "published": a["published"] if a else "", "licence": a["license"] if a else ""},
        "method": findings.METHOD,
        "cards": all_cards,
        "rules": {"justification_min_words": 8, "assessment_words": [100, 250]},
    }
    return dossier, key


def score(dossier: dict, answers: dict[str, str], key: dict | None = None) -> dict:
    """The reviewer's score for the paper: the weighted share of checked settings where the code does what
    the paper says (cards answered yes or no; "cannot tell" lowers the coverage, never the score).
    With the key, the control cards (findings of other papers) are left out, as the editor does; the
    reviewer's page has no key and counts every card."""
    controls = set((key or {}).get("controls", {}))
    yes = no = total = 0.0
    for c in dossier["cards"]:
        if c["type"] != "check" or c["id"] in controls:
            continue
        w = c.get("weight", 1)
        total += w
        a = answers.get(c["id"])
        if a == "yes":
            yes += w
        elif a == "no":
            no += w
    judged = yes + no
    return {"score": round(100 * yes / judged) if judged else None,
            "coverage": round(100 * judged / total) if total else None,
            "checked": int(judged), "of": int(total)}


def write(dossier: dict, key: dict, out_path: Path | str) -> tuple[Path, Path]:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dossier, ensure_ascii=False, indent=1), encoding="utf-8")
    k = p.with_name(re.sub(r"\.json$", "", p.name) + ".key.json")
    k.write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    return p, k


def controls_passed(key: dict, answers: dict[str, str]) -> dict:
    """How the reviewer did on the control cards: answered right, answered wrong, and "cannot tell"."""
    right = wrong = unsure = 0
    for cid, truth in key.get("controls", {}).items():
        a = answers.get(cid)
        if a in ("yes", "no"):
            right, wrong = (right + 1, wrong) if a == truth else (right, wrong + 1)
        else:
            unsure += 1
    return {"right": right, "wrong": wrong, "cannot_tell": unsure}
