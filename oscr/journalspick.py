"""OSCR Journals: choose the papers a new reviewer can judge without waiting for the authors.

`oscr journals pick --findings-db F --out DIR --size 100` reads the findings file and the harvester's database
(both read-only), keeps the papers that pass every rule below, ranks them, spreads them over languages,
journals and labs, and writes one dossier each (oscr/dossier.py) with a sheet, `picked.csv`, and the count of
the papers each rule turned away, `rejected.json`. Nothing is sent: `oscr journals upload --reviewers-first`
does, on the files the owner or the editor kept.

"Without the authors" means that the paper and its code already answer a reviewer's questions, and that
showing them to a reviewer needs nobody's permission:

- the paper is under CC BY or CC0: the dossier and the report quote its sentences. The code needs no licence:
  the reviewer reads it where its authors published it, the dossier quotes the lines around a setting, and the
  report gives their place only. A licence that allows reuse, confirmed by its file, still counts in the ranking;
- the code is online, has a README, and is small enough to read (SCRIPTS): the review is a few hours;
- the code belongs to this paper: a toolbox that several papers link to is not its analysis;
- the machine tied enough of the Methods to the code (MIN_MATCHES settings with the same value), and the
  paper describes its statistics (the `method` question shows those paragraphs);
- a research article of the last years, with no retraction, concern or correction, nothing withheld at a
  removal request, and no editor of the journals among its authors.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import httpx

from . import catalog, dossier, entities, findings
from .journalsdoi import USER_AGENT

TYPES = frozenset({"research-article", "brief-report", "rapid-communication"})
SCRIPTS = (2, 60)          # script files over the paper's code repositories
MAX_LINES = 15_000         # lines of code over those files
MIN_MATCHES = 2            # different settings the machine found with the same value in the paper and the code
MIN_FACTS = 4
TRIES = 3                  # times a repository's address is asked before it is said offline
MAX_MISSING = 6            # settings of the paper with no code found: past it, the machine or the repository misses too much
MAX_PAPERS_PER_REPO = 1    # the code of this paper only
MAX_BYTES = 560_000        # the Worker keeps a dossier of at most 600,000 (editor.ts MAX_DOSSIER)
SINCE = "2021-01-01"
#: The most of one journal, of one lab (the owner of the repository), and of one main language, in 100 papers.
SHARE = {"journal": 0.15, "language": 0.5}
MAX_PER_LAB = 2
READABLE = ("Python", "MATLAB", "R")   # the form's languages (journals/ui/application.json)
COLUMNS = ("file", "doi", "title", "journal", "published", "licence", "repo", "repo_licence", "language", "languages",
           "tools", "reusable", "scripts", "lines", "matches", "differences", "missing", "undocumented", "questions",
           "authors_with_orcid", "bytes", "score")


def open_licence(licence: str) -> bool:
    """CC BY or CC0 only: not NC, not ND, not SA."""
    s = re.sub(r"[\s_-]+", " ", (licence or "").lower()).strip()
    return bool(re.fullmatch(r"(?:cc by|cc0|cc zero|public domain)(?: \d(?:\.\d)?)?", s))


def _papers(out: sqlite3.Connection) -> list[tuple[str, str]]:
    return [(r["article_id"], r["doi"]) for r in out.execute(
        "SELECT article_id, doi FROM reviewed WHERE status = 'reviewed' AND method = ? AND findings > 0 AND doi != '' "
        "ORDER BY article_id", (findings.METHOD,))]


def _article(source: sqlite3.Connection, article_id: str, since: str, editors: frozenset[str], held) -> tuple[str, dict]:
    """("", facts about the paper and its code) or (why it is turned away, {})."""
    a = source.execute("SELECT * FROM article WHERE id = ?", (article_id,)).fetchone()
    if a is None or a["on_topic"] == "no" or a["withdrawn"]:
        return "out of the registry", {}
    if not open_licence(a["license"]):
        return "paper not under CC BY or CC0", {}
    if a["type"] not in TYPES:
        return "not a research article", {}
    if (a["published"] or "") < since:
        return f"published before {since}", {}
    if source.execute("SELECT 1 FROM integrity_notice WHERE article_id = ? AND kind IN "
                      "('retraction', 'concern', 'correction')", (article_id,)).fetchone():
        return "retraction, concern or correction", {}
    authors = source.execute("SELECT orcid, family FROM paper_author WHERE article_id = ? ORDER BY position",
                             (article_id,)).fetchall()
    orcids = {entities.orcid(r["orcid"]) for r in authors if r["orcid"]} - {None, ""}
    if orcids & editors:
        return "an editor is an author", {}
    if source.execute("SELECT 1 FROM withheld WHERE article_id = ?", (article_id,)).fetchone():
        return "withheld at a removal request", {}
    repos = source.execute("SELECT r.* FROM link l JOIN repository r ON r.repo = l.repo WHERE l.article_id = ? AND "
                           "l.role = 'code' ORDER BY r.repo", (article_id,)).fetchall()
    if not repos or any(r["state"] != "alive" for r in repos):
        return "a code repository is not online", {}
    if any(r["repo"] in held.repos for r in repos):
        return "withheld at a removal request", {}
    if any(source.execute("SELECT COUNT(DISTINCT article_id) FROM link WHERE repo = ? AND role = 'code'",
                          (r["repo"],)).fetchone()[0] > MAX_PAPERS_PER_REPO for r in repos):
        return "code shared by several papers", {}
    marks = ",".join("?" * len(repos))
    names = [r["repo"] for r in repos]
    files = source.execute(f"SELECT repo, path, language, kind, lines FROM file WHERE repo IN ({marks})", names).fetchall()
    if not any(dossier._README.search(f["path"]) for f in files):
        return "no README", {}
    scripts = [f for f in files if f["kind"] == "script"]
    lines = sum(f["lines"] or 0 for f in scripts)
    if not SCRIPTS[0] <= len(scripts) <= SCRIPTS[1] or lines > MAX_LINES:
        return "too little or too much code to read", {}
    by_language = Counter()
    for f in scripts:
        by_language[f["language"] or ""] += f["lines"] or 1
    language = by_language.most_common(1)[0][0]
    if language not in READABLE:
        return "code in another language", {}
    tools = [r["tool_id"] for r in source.execute(
        f"SELECT tool_id, SUM(evidence) AS n FROM repo_tool WHERE repo IN ({marks}) GROUP BY tool_id ORDER BY n DESC, "
        "tool_id LIMIT 8", names)]
    language_of = {(f["repo"], f["path"]): f["language"] for f in files}
    lab = "/".join(names[0].split("/")[:2]) if "/" in names[0] else names[0]
    return "", {"doi": a["doi"], "title": a["title"], "journal": a["journal"], "published": a["published"],
                "licence": a["license"], "repo": " ".join(names), "repo_licence": " ".join(r["license"] for r in repos),
                "language": language, "languages": [k for k, _ in by_language.most_common() if k in READABLE],
                "tools": tools, "_language_of": language_of, "scripts": len(scripts), "lines": lines, "authors_with_orcid": len(orcids),
                "reusable": all(catalog.copyable(source, r) for r in repos), "lab": lab, "last_author": (authors[-1]["family"] if authors else "").lower(),
                "environment": bool(source.execute(
                    f"SELECT 1 FROM repo_feature WHERE repo IN ({marks}) AND env_files NOT IN ('', '[]')", names).fetchone())}


def _judge(d: dict) -> tuple[str, dict]:
    """Whether the dossier gives a reviewer enough to judge, and its counts."""
    by = Counter(f["status"] for f in d["facts"])
    matched = {f["setting"] for f in d["facts"] if f["status"] == "match"}
    if len(matched) < MIN_MATCHES or len(d["facts"]) < MIN_FACTS:
        return "too few settings found in both the paper and the code", {}
    # A second value of a setting already matched is most often the recording's own (the amplifier's filter).
    unmatched = sum(f["status"] == "missing" and f["setting"] not in matched for f in d["facts"])
    if unmatched > MAX_MISSING:
        return "too many settings of the paper not found in the code", {}
    method = next(c for c in d["cards"] if c["type"] == "method")
    if not method.get("paragraphs"):
        return "no paragraph about the statistics", {}
    return "", {"matches": by["match"], "settings": len(matched), "differences": by["gap"] + by["not_found"],
                "missing": unmatched, "second_values": by["missing"] - unmatched, "undocumented": by["undocumented"],
                "questions": len(d["cards"])}


def _needed(d: dict, main: str, language_of: dict[tuple[str, str], str]) -> str:
    """The languages a reviewer must read: the code's main one, and the one its settings are written in (the
    recordings are often processed in Python or MATLAB, and the statistics done in R)."""
    places = Counter(language_of.get((f["code"]["repo"], f["code"]["path"])) for f in d["facts"] if f["code"]["path"])
    settings = next((k for k, _ in places.most_common() if k in READABLE), main)
    return " ".join(k for k in READABLE if k in (main, settings))


def score(p: dict) -> float:
    """How well the paper suits a first review: evidence first, then code one can finish reading."""
    s = 3.0 * min(p["settings"], 6) + min(p["matches"], 10) - 1.5 * p["missing"] - 0.75 * p["differences"]
    s -= 0.25 * p.get("second_values", 0)
    s += 2.0 if p["environment"] else 0.0
    s += 2.0 if p["reusable"] else 0.0
    s += 2.0 if 3 <= p["scripts"] <= 20 and p["lines"] <= 5000 else 0.0
    s += max(0, int((p["published"] or "0000")[:4]) - 2020) * 0.5
    return round(s, 2)


def spread(papers: list[dict], n: int) -> list[dict]:
    """The best n, without one journal, one lab or one language taking the whole list. Where the shares leave
    too few, they widen step by step until the list is full (the lab's limit always holds)."""
    ranked = sorted(papers, key=lambda p: (-p["score"], p["doi"]))
    caps = {k: max(1, round(v * n)) for k, v in SHARE.items()}
    seen = {k: Counter() for k in SHARE}
    labs: Counter = Counter()
    people: Counter = Counter()
    picked: list[dict] = []
    for ease in (1.0, 1.5, 2.0, 3.0, float("inf")):
        for p in ranked:
            if len(picked) == n:
                return picked
            if p in picked or labs[p["lab"]] >= MAX_PER_LAB or (p["last_author"] and people[(p["last_author"], p["journal"])] >= MAX_PER_LAB):
                continue
            if any(seen[k][p[k]] >= caps[k] * ease for k in SHARE):
                continue
            picked.append(p)
            labs[p["lab"]] += 1
            people[(p["last_author"], p["journal"])] += 1
            for k in SHARE:
                seen[k][p[k]] += 1
    return picked


def name_of(doi: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", doi) + ".json"


def pick(out: sqlite3.Connection, source: sqlite3.Connection, cache: Path | str, folder: Path | str, *, size: int = 100,
         since: str = SINCE, editors: frozenset[str] = frozenset(), skip: frozenset[str] = frozenset(),
         alive: Callable[[str], bool] | None = None, report: Callable[[str], None] = print) -> dict:
    """Writes the dossiers and the sheet; returns the counts. ``skip``: DOIs the journals already hold.
    ``alive``: asks a repository's address now (only for the papers about to be picked)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    held = catalog.withheld(source)
    turned: Counter = Counter()
    good: list[dict] = []
    papers = _papers(out)
    for n, (article_id, doi) in enumerate(papers, 1):
        if n % 250 == 0:
            report(f"{n}/{len(papers)} papers, {len(good)} suitable")
        if doi.lower() in skip:
            turned["already in the journals"] += 1
            continue
        why, p = _article(source, article_id, since, editors, held)
        if not why:
            d, key = dossier.build(out, source, cache, doi)
            why, counts = _judge(d)
        if why:
            turned[why] += 1
            continue
        p |= counts
        p["language"] = _needed(d, p["language"], p.pop("_language_of"))
        # What a reviewer must be able to read: the journals give a paper to someone who knows its languages.
        d["profile"] = {"language": p["language"], "languages": p["languages"], "tools": p["tools"],
                        "scripts": p["scripts"], "lines": p["lines"]}
        p["bytes"] = len(json.dumps(d, ensure_ascii=False).encode())
        if p["bytes"] > MAX_BYTES:
            turned["dossier too big"] += 1
            continue
        p["score"] = score(p)
        p["_dossier"], p["_key"] = d, key
        good.append(p)
    picked = spread(good, size)
    if alive is not None:
        asked: dict[str, bool] = {}
        while True:
            for p in picked:
                if p["doi"] not in asked:
                    asked[p["doi"]] = all(alive(r) for r in p["repo"].split())
            dead = [p for p in picked if not asked[p["doi"]]]
            if not dead:
                break
            turned["repository gone since it was read"] += len(dead)
            good = [p for p in good if p not in dead]
            picked = spread(good, size)
    for p in picked:
        p["file"] = name_of(p["doi"])
        dossier.write(p["_dossier"], p["_key"], folder / p["file"])
    with (folder / "picked.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLUMNS, extrasaction="ignore")
        w.writeheader()
        for p in picked:
            w.writerow({**p, "languages": " ".join(p["languages"]), "tools": " ".join(p["tools"])})
    counts = {"read": len(papers), "suitable": len(good), "picked": len(picked),
              "languages": dict(Counter(p["language"] for p in picked)),
              "journals": len({p["journal"] for p in picked}), "rejected": dict(turned.most_common())}
    (folder / "rejected.json").write_text(json.dumps(counts, ensure_ascii=False, indent=1), encoding="utf-8")
    return counts


def online(repo: str, source: sqlite3.Connection, http: httpx.Client) -> bool:
    """Whether the repository's page answers now (a refusal to a robot is not an absence)."""
    r = source.execute("SELECT url FROM repository WHERE repo = ?", (repo,)).fetchone()
    if not r:
        return False
    # An archive's address may be its DOI alone ("/10.5281/zenodo.1").
    url = f"https://doi.org{r['url']}" if r["url"].startswith("/10.") else r["url"]
    for _ in range(TRIES):  # a forge or an archive can take its time: one slow answer is no absence
        try:
            return http.get(url).status_code not in (404, 410)
        except httpx.TransportError:
            continue
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            return False
    return False  # no answer today: not given to a reviewer today


def main(a) -> int:
    """`oscr journals pick`."""
    from . import secondread
    out = secondread.open_out(a.findings_db)
    source = findings.open_source(a.db)
    editors = frozenset(filter(None, (entities.orcid(x.strip()) for x in a.editors.split(","))))
    http = httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60, follow_redirects=True)
    try:
        counts = pick(out, source, a.cache, a.out, size=a.size, since=a.since, editors=editors,
                      skip=frozenset(d.lower() for d in a.skip),
                      alive=None if a.offline else lambda repo: online(repo, source, http),
                      report=lambda m: print(m, flush=True))
    finally:
        http.close()
        source.close()
        out.close()
    print(json.dumps(counts, ensure_ascii=False, indent=1))
    return 0
