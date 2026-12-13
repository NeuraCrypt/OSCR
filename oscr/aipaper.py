"""The record of an AI or computer science paper (phase 2 of the second harvester, docs/AI_HARVESTER.md).

What this module adds to a paper read from arXiv (`arxiv_record`):

**Its areas.** arXiv's own categories, with their official names (https://arxiv.org/category_taxonomy,
read 2026-12-13). They are the paper's classification: the neuroscience rules of `oscr/classify.py` do
not apply (they count "neurons" of a network as off-topic). A paper is on topic when one of its
categories is among the harvested ones (`OSCR_ARXIV_CATEGORIES`, the first wave by default); the
categories become `paper_category` rows of the facet `arxiv_area`, method `rule`, confidence 1.

**Where it was published.** In this order, the first that answers wins:
1. the journal reference the authors gave arXiv (`journal_ref`): published;
2. the DOI of the published version the authors gave arXiv (`published_doi`), read on Crossref:
   published, with the journal or proceedings' name;
3. DBLP (`dblp.org`, free, keyless, CC0), searched by the exact title and the first author's family
   name: published, with the venue, the year and the published DOI. DBLP's own arXiv entries ("CoRR")
   are not a publication and are skipped;
4. the comments ("Accepted at NeurIPS 2025", "ICLR 2024 workshop", "Under review"): accepted,
   workshop or submitted, never "published", since only the authors say it.
A paper whose comments say "submitted" or "under review" is never given that venue as its own.

The text steps (1, 4) run when the paper is read; the network steps (2, 3) run in their own pass,
`oscr arxiv venues`, at most once every `RECHECK_DAYS` per paper, since a paper is published months
after it appears on arXiv.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import unicodedata
from dataclasses import asdict, dataclass

from .net import Client

DBLP = "https://dblp.org/search/publ/api"

#: A paper without a publication is asked again after this many days.
RECHECK_DAYS = 30

#: The facet of `paper_category` that holds arXiv's categories.
FACET = "arxiv_area"

#: arXiv's computer science categories, the statistics and electrical engineering ones an AI paper
#: is often filed under, with their official names.
AREAS: dict[str, str] = {
    "cs.AI": "Artificial Intelligence", "cs.AR": "Hardware Architecture",
    "cs.CC": "Computational Complexity", "cs.CE": "Computational Engineering, Finance, and Science",
    "cs.CG": "Computational Geometry", "cs.CL": "Computation and Language",
    "cs.CR": "Cryptography and Security", "cs.CV": "Computer Vision and Pattern Recognition",
    "cs.CY": "Computers and Society", "cs.DB": "Databases",
    "cs.DC": "Distributed, Parallel, and Cluster Computing", "cs.DL": "Digital Libraries",
    "cs.DM": "Discrete Mathematics", "cs.DS": "Data Structures and Algorithms",
    "cs.ET": "Emerging Technologies", "cs.FL": "Formal Languages and Automata Theory",
    "cs.GL": "General Literature", "cs.GR": "Graphics", "cs.GT": "Computer Science and Game Theory",
    "cs.HC": "Human-Computer Interaction", "cs.IR": "Information Retrieval", "cs.IT": "Information Theory",
    "cs.LG": "Machine Learning", "cs.LO": "Logic in Computer Science", "cs.MA": "Multiagent Systems",
    "cs.MM": "Multimedia", "cs.MS": "Mathematical Software", "cs.NA": "Numerical Analysis",
    "cs.NE": "Neural and Evolutionary Computing", "cs.NI": "Networking and Internet Architecture",
    "cs.OH": "Other Computer Science", "cs.OS": "Operating Systems", "cs.PF": "Performance",
    "cs.PL": "Programming Languages", "cs.RO": "Robotics", "cs.SC": "Symbolic Computation",
    "cs.SD": "Sound", "cs.SE": "Software Engineering", "cs.SI": "Social and Information Networks",
    "cs.SY": "Systems and Control",
    "stat.ML": "Machine Learning (Statistics)", "stat.ME": "Methodology", "stat.CO": "Computation",
    "eess.AS": "Audio and Speech Processing", "eess.IV": "Image and Video Processing",
    "eess.SP": "Signal Processing", "eess.SY": "Systems and Control (EESS)",
    "q-bio.NC": "Neurons and Cognition", "math.OC": "Optimization and Control",
}


def harvested_categories() -> tuple[str, ...]:
    from .sources import arxiv
    raw = os.environ.get("OSCR_ARXIV_CATEGORIES", "")
    return tuple(c.strip() for c in raw.split(",") if c.strip()) or arxiv.WAVE_1


def classify(categories: list[str], harvested: tuple[str, ...] | None = None) -> dict:
    """The classification of an arXiv paper, in the shape of `classify.classify`: `on_topic` and the
    facet `arxiv_area` (every category, the primary first)."""
    harvested = harvested or harvested_categories()
    hits = [c for c in categories if c in harvested]
    if hits:
        on_topic = {"value": "yes", "confidence": 1.0, "reasons": [f"arXiv category {hits[0]}"]}
    else:
        on_topic = {"value": "no", "confidence": 0.9,
                    "reasons": ["no harvested arXiv category: " + (", ".join(categories) or "none")]}
    areas = [{"value": c, "confidence": 1.0, "reasons": ["primary arXiv category" if i == 0 else "arXiv cross-list"]}
             for i, c in enumerate(categories)]
    return {"on_topic": {"values": [on_topic], "ambiguous": False},
            FACET: {"values": areas, "ambiguous": False}}


def area_name(category: str) -> str:
    return AREAS.get(category, category)


# --------------------------------------------------------------------------------------------
# Venues
# --------------------------------------------------------------------------------------------

#: (short name, kind, pattern). The pattern is matched on the comments and the journal reference,
#: case-sensitive where the short name is an ordinary word ("ACL" in capitals only). Longer, more
#: specific names come first ("Findings of EMNLP" before "EMNLP").
VENUES: list[tuple[str, str, str]] = [
    ("NeurIPS Datasets and Benchmarks", "conference",
     r"(?:NeurIPS|NIPS)\s*(?:'?\d{2,4}\s*)?(?:\(?\s*)?Datasets\s+(?:and|&)\s+Benchmarks"),
    ("Findings of ACL", "conference", r"Findings\s+of\s+(?:the\s+)?(?:ACL\b|Association\s+for\s+Computational)"),
    ("Findings of EMNLP", "conference", r"Findings\s+of\s+(?:the\s+)?EMNLP"),
    ("Findings of NAACL", "conference", r"Findings\s+of\s+(?:the\s+)?NAACL"),
    ("NeurIPS", "conference", r"\bNeurIPS\b|\bNIPS\b|Neural\s+Information\s+Processing\s+Systems"),
    ("ICML", "conference", r"\bICML\b|International\s+Conference\s+on\s+Machine\s+Learning"),
    ("ICLR", "conference", r"\bICLR\b|International\s+Conference\s+on\s+Learning\s+Representations"),
    ("AAAI", "conference", r"\bAAAI\b"),
    ("IJCAI", "conference", r"\bIJCAI\b"),
    ("IJCNN", "conference", r"\bIJCNN\b|International\s+Joint\s+Conference\s+on\s+Neural\s+Networks"),
    ("CVPR", "conference", r"\bCVPR\b|Computer\s+Vision\s+and\s+Pattern\s+Recognition\s+Conference"),
    ("ICCV", "conference", r"\bICCV\b"),
    ("ECCV", "conference", r"\bECCV\b"),
    ("WACV", "conference", r"\bWACV\b"),
    ("BMVC", "conference", r"\bBMVC\b"),
    ("3DV", "conference", r"\b3DV\b"),
    ("EMNLP", "conference", r"\bEMNLP\b"),
    ("NAACL", "conference", r"\bNAACL\b"),
    ("EACL", "conference", r"\bEACL\b"),
    ("AACL", "conference", r"\bAACL\b"),
    ("COLING", "conference", r"\bCOLING\b"),
    ("CoNLL", "conference", r"\bCoNLL\b"),
    ("COLM", "conference", r"\bCOLM\b|Conference\s+on\s+Language\s+Modeling"),
    ("ACL", "conference", r"\bACL\b(?!\s*Anthology)|Annual\s+Meeting\s+of\s+the\s+Association\s+for\s+Computational"),
    ("TACL", "journal", r"\bTACL\b|Transactions\s+of\s+the\s+Association\s+for\s+Computational\s+Linguistics"),
    ("Interspeech", "conference", r"\bInterspeech\b|\bINTERSPEECH\b"),
    ("ICASSP", "conference", r"\bICASSP\b"),
    ("KDD", "conference", r"\bKDD\b|SIGKDD"),
    ("The Web Conference", "conference", r"\bWWW\s*'?\s*\d{2,4}\b|The\s+Web\s+Conference|TheWebConf"),
    ("SIGIR", "conference", r"\bSIGIR\b"),
    ("WSDM", "conference", r"\bWSDM\b"),
    ("CIKM", "conference", r"\bCIKM\b"),
    ("RecSys", "conference", r"\bRecSys\b"),
    ("AISTATS", "conference", r"\bAISTATS\b"),
    ("UAI", "conference", r"\bUAI\b|Uncertainty\s+in\s+Artificial\s+Intelligence"),
    ("COLT", "conference", r"\bCOLT\b"),
    ("ALT", "conference", r"\bALT\s*'?\s*\d{2,4}\b|Algorithmic\s+Learning\s+Theory"),
    ("CoRL", "conference", r"\bCoRL\b|Conference\s+on\s+Robot\s+Learning"),
    ("RSS", "conference", r"\bRSS\s*'?\s*\d{2,4}\b|Robotics:\s*Science\s+and\s+Systems"),
    ("ICRA", "conference", r"\bICRA\b"),
    ("IROS", "conference", r"\bIROS\b"),
    ("MICCAI", "conference", r"\bMICCAI\b"),
    ("MIDL", "conference", r"\bMIDL\b"),
    ("ISBI", "conference", r"\bISBI\b"),
    ("MLSys", "conference", r"\bMLSys\b"),
    ("ACM Multimedia", "conference", r"\bACM\s*(?:MM|Multimedia)\b"),
    ("CHI", "conference", r"\bCHI\s*'?\s*\d{2,4}\b|CHI\s+Conference\s+on\s+Human\s+Factors"),
    ("LoG", "conference", r"\bLoG\s*'?\s*\d{2,4}\b|Learning\s+on\s+Graphs\s+Conference"),
    ("TMLR", "journal", r"\bTMLR\b|Transactions\s+on\s+Machine\s+Learning\s+Research"),
    ("JMLR", "journal", r"\bJMLR\b|Journal\s+of\s+Machine\s+Learning\s+Research"),
    ("TPAMI", "journal", r"\bT-?PAMI\b|Transactions\s+on\s+Pattern\s+Analysis\s+and\s+Machine\s+Intelligence"),
    ("IJCV", "journal", r"\bIJCV\b|International\s+Journal\s+of\s+Computer\s+Vision"),
    ("TNNLS", "journal", r"\bTNNLS\b|Transactions\s+on\s+Neural\s+Networks\s+and\s+Learning\s+Systems"),
    ("Nature Machine Intelligence", "journal", r"Nature\s+Machine\s+Intelligence"),
]
#: An acronym ends where letters end: "ICLR2025" and "CVPR'23" name their venue.
_VENUES = [(name, kind, re.compile(re.sub(r"([A-Za-z])\\b", r"\1(?![A-Za-z])", p))) for name, kind, p in VENUES]

_ACCEPTED = re.compile(r"\b(?:accepted|to\s+appear|camera[\s-]*ready|in\s+press|published|appears?\s+(?:in|at)"
                       r"|presented\s+at|oral|spotlight|poster)\b", re.I)
_SUBMITTED = re.compile(r"\b(?:submitted|under\s+review|in\s+submission|under\s+submission|preprint\s+under)\b", re.I)
_WORKSHOP = re.compile(r"\bworkshops?\b", re.I)
_YEAR4 = re.compile(r"(?<!\d)(20[0-4]\d|19[89]\d)(?!\d)")


@dataclass
class Venue:
    venue: str = ""
    kind: str = ""         # conference | journal | "" (a journal named in journal_ref but not in VENUES)
    year: int | None = None
    status: str = ""       # published | accepted | workshop | submitted
    source: str = ""       # journal_ref | crossref | dblp | comments
    evidence: str = ""     # the words that decided it, at most 200 characters
    published_doi: str = ""
    dblp_key: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def _year_near(text: str, start: int, end: int) -> int | None:
    """The year written right after (or right before) a venue's name: "NeurIPS 2024", "CVPR'23",
    "ICLR2025", "2024 Conference on ..."."""
    after = text[end:end + 12]
    m = re.match(r"\s*'?\s*(\d{4})\b", after) or re.match(r"(\d{4})\b", after)
    if m and 1980 <= int(m.group(1)) <= 2049:
        return int(m.group(1))
    m = re.match(r"\s*'\s?(\d{2})\b", after) or re.match(r"(\d{2})\b(?![\d.])", after)
    if m:
        return 2000 + int(m.group(1))
    before = text[max(0, start - 8):start]
    m = re.search(r"(?<!\d)(\d{4})\s*$", before)
    if m and 1980 <= int(m.group(1)) <= 2049:
        return int(m.group(1))
    m = _YEAR4.search(text)
    return int(m.group(1)) if m else None


def _clause(text: str, start: int, end: int) -> str:
    """The sentence or clause around a match: "Accepted at NeurIPS 2024" out of "12 pages; Accepted at
    NeurIPS 2024; code at ..."."""
    left = max(text.rfind(c, 0, start) for c in ";.\n|")
    right = [i for i in (text.find(c, end) for c in ";\n|") if i != -1]
    return text[left + 1:min(right) if right else len(text)].strip()


_VENUE_WORD = re.compile(r"(?i)\b(journal|proceedings|conference|transactions|letters|review|symposium|workshop"
                         r"|annals?|bulletin|magazine|statist|mathemat|physic|comput|science|engineering)")


def _venue_words(journal_ref: str) -> str:
    """The name of a journal or meeting the vocabulary does not know, from the authors' reference:
    "Ann. Statist. 52 (2024) 1-30" gives "Ann. Statist."; "In 2021 International Joint Conference on
    Neural Networks (IJCNN)" gives the conference's name, without the leading "In" and year. A first
    piece that names no journal (a list of authors, "Maier et al.") gives the whole reference instead."""
    text = re.sub(r"^(?:in|to appear in|published in|accepted (?:at|in|to|by))\s*:?\s*", "", journal_ref, flags=re.I)
    text = re.sub(r"^(?:19|20)\d\d\s+", "", text)
    head = re.split(r"[,(;]|\s(?:19|20)?\d{2,4}\b|\svol\.", text)[0].strip(" .:")
    if len(head) >= 4 and (_VENUE_WORD.search(head) or re.search(r"\b[A-Z]{3,}\b|\.", head)):
        return head[:120]
    return text[:120]


def from_text(comments: str, journal_ref: str = "") -> Venue | None:
    """The venue the authors name in arXiv's journal reference, then in the comments."""
    journal_ref = re.sub(r"\s+", " ", journal_ref or "").strip()
    if journal_ref:
        for name, kind, rx in _VENUES:
            m = rx.search(journal_ref)
            if m:
                return Venue(name, kind, _year_near(journal_ref, m.start(), m.end()),
                             "workshop" if _WORKSHOP.search(journal_ref) else "published",
                             "journal_ref", journal_ref[:200])
        y = _YEAR4.search(journal_ref)
        return Venue(_venue_words(journal_ref), "", int(y.group(1)) if y else None,
                     "published", "journal_ref", journal_ref[:200])
    text = re.sub(r"\s+", " ", comments or "").strip()
    if not text:
        return None
    found: list[tuple[int, int, Venue]] = []
    for name, kind, rx in _VENUES:
        for m in rx.finditer(text):
            clause = _clause(text, m.start(), m.end())
            if _SUBMITTED.search(clause):
                status = "submitted"
            elif _WORKSHOP.search(clause):
                status = "workshop"
            elif _ACCEPTED.search(clause) or re.search(r"\d{2}", text[m.start():m.end() + 6]):
                status = "accepted"
            else:
                continue
            found.append((m.start(), -(m.end() - m.start()), Venue(name, kind, _year_near(text, m.start(), m.end()), status,
                                           "comments", clause[:200])))
            break
    if not found:
        return None
    rank = {"accepted": 0, "workshop": 1, "submitted": 2}
    # Several venues in one comment ("Extended version of our ICML 2023 workshop paper, accepted at
    # NeurIPS 2024"): the accepted one, then the first written, then the longest name ("NeurIPS Datasets
    # and Benchmarks" over "NeurIPS").
    found.sort(key=lambda fv: (rank[fv[2].status], fv[0], fv[1]))
    return found[0][2]


# --------------------------------------------------------------------------------------------
# DBLP and Crossref
# --------------------------------------------------------------------------------------------

def _norm(title: str) -> str:
    t = unicodedata.normalize("NFKD", title or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _family(name: str) -> str:
    """"Ashish Vaswani 0001" (DBLP's homonym number) and "Vaswani A" (arXiv's) both give "vaswani"."""
    words = [w for w in re.sub(r"\s+\d{4}$", "", name or "").split() if len(w.strip(".")) > 1]
    return _norm(words[-1] if words else "")


def dblp(client: Client, title: str, first_author: str = "") -> Venue | None:
    """The published version of a paper on DBLP: same title, same first author's family name, not an
    arXiv entry ("CoRR", "Informal and Other Publications")."""
    if not _norm(title):
        return None
    r = client.get(DBLP, params={"q": title, "format": "json", "h": 10}, ttl_s=RECHECK_DAYS * 86400)
    if not r.ok:
        return None
    try:
        hits = (((r.json() or {}).get("result") or {}).get("hits") or {}).get("hit") or []
    except ValueError:
        return None
    want = _norm(title)
    first = _family(first_author)
    for h in hits:
        info = h.get("info") or {}
        if info.get("venue") == "CoRR" or "Informal" in (info.get("type") or ""):
            continue
        if _norm(info.get("title", "")) != want:
            continue
        authors = (info.get("authors") or {}).get("author") or []
        if isinstance(authors, dict):
            authors = [authors]
        if first and authors and _family(authors[0].get("text", "")) != first:
            continue
        venue = info.get("venue") or ""
        if isinstance(venue, list):
            venue = venue[0] if venue else ""
        name, kind = _known(venue)
        kind = kind or ("journal" if "Journal" in (info.get("type") or "") else "conference")
        year = int(info["year"]) if str(info.get("year", "")).isdigit() else None
        return Venue(name or venue, kind, year, "published", "dblp", f"DBLP {info.get('key', '')}: {venue} {year or ''}".strip(),
                     (info.get("doi") or "").lower(), info.get("key", ""))
    return None


def _known(text: str) -> tuple[str, str]:
    for name, kind, rx in _VENUES:
        if rx.search(text or ""):
            return name, kind
    return "", ""


def crossref(client: Client, doi: str) -> Venue | None:
    """The journal or proceedings of the published version whose DOI the authors gave arXiv."""
    from .sources import metadata
    m = metadata.crossref(client, doi)
    if not m:
        return None
    container = (m.get("container-title") or [""])[0] or (m.get("event") or {}).get("name", "")
    if not container:
        return None
    parts = ((m.get("published") or m.get("issued") or {}).get("date-parts") or [[None]])[0]
    name, kind = _known(container)
    kind = kind or ("journal" if m.get("type") == "journal-article" else "conference")
    return Venue(name or container[:120], kind, parts[0] if parts and parts[0] else None, "published", "crossref",
                 f"Crossref {doi}: {container}"[:200], doi.lower())


# --------------------------------------------------------------------------------------------
# The table
# --------------------------------------------------------------------------------------------

def save(con: sqlite3.Connection, article_id: str, v: Venue | None, now: float | None = None) -> None:
    """One row per paper in `ai_venue`; a paper with no venue found keeps a row with an empty venue,
    so the next pass knows when it last asked."""
    v = v or Venue()
    con.execute(
        "INSERT INTO ai_venue (article_id, venue, kind, year, status, source, evidence, published_doi, dblp_key, "
        "checked_at) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(article_id) DO UPDATE SET venue = excluded.venue, "
        "kind = excluded.kind, year = excluded.year, status = excluded.status, source = excluded.source, "
        "evidence = excluded.evidence, published_doi = excluded.published_doi, dblp_key = excluded.dblp_key, "
        "checked_at = excluded.checked_at",
        (article_id, v.venue, v.kind, v.year, v.status, v.source, v.evidence, v.published_doi, v.dblp_key,
         time.time() if now is None else now))


def from_record(con: sqlite3.Connection, article_id: str) -> Venue | None:
    """The text steps, when the paper is read: no request. A publication found by the network pass is
    kept (the comments of a new version never undo it), and so is when the network was last asked
    (0: never, so the paper is due)."""
    r = con.execute("SELECT comments, journal_ref FROM arxiv_record WHERE article_id = ?", (article_id,)).fetchone()
    if r is None:
        return None
    old = con.execute("SELECT source, checked_at FROM ai_venue WHERE article_id = ?", (article_id,)).fetchone()
    if old and old[0] in ("crossref", "dblp"):
        return None
    v = from_text(r[0], r[1])
    save(con, article_id, v, old[1] if old else 0.0)
    return v


def _first_author(con: sqlite3.Connection, article_id: str) -> str:
    r = con.execute("SELECT authors FROM article WHERE id = ?", (article_id,)).fetchone()
    try:
        authors = json.loads(r[0]) if r and r[0] else []
    except ValueError:
        authors = [a.strip() for a in (r[0] or "").split(",")] if r else []
    return authors[0] if authors else ""


def lookup(con: sqlite3.Connection, client: Client, article_id: str, now: float | None = None) -> Venue | None:
    """The network steps for one paper: Crossref when the authors gave a DOI, then DBLP. What they
    find wins over the comments; nothing found leaves the comments' answer, re-dated."""
    now = now or time.time()
    r = con.execute("SELECT a.title, x.published_doi, x.comments, x.journal_ref FROM arxiv_record x "
                    "JOIN article a ON a.id = x.article_id WHERE x.article_id = ?", (article_id,)).fetchone()
    if r is None:
        return None
    found = (crossref(client, r[1]) if r[1] else None) or dblp(client, r[0], _first_author(con, article_id))
    v = found or from_text(r[2], r[3])
    save(con, article_id, v, now)
    return v


def due(con: sqlite3.Connection, limit: int, now: float | None = None) -> list[str]:
    """The papers to ask the network about: never asked, or asked more than `RECHECK_DAYS` ago without a
    publication found; the oldest arXiv papers first, since they are the likeliest to be published."""
    cutoff = (now or time.time()) - RECHECK_DAYS * 86400
    rows = con.execute(
        "SELECT x.article_id FROM arxiv_record x LEFT JOIN ai_venue v ON v.article_id = x.article_id "
        "WHERE v.article_id IS NULL OR (v.source NOT IN ('crossref', 'dblp', 'journal_ref') AND v.checked_at < ?) "
        "ORDER BY x.created, x.article_id LIMIT ?", (cutoff, limit)).fetchall()
    return [r[0] for r in rows]


def venues_pass(con: sqlite3.Connection, client: Client, *, limit: int = 500, deadline: float | None = None,
                report=print) -> dict[str, int]:
    """`oscr arxiv venues`: ask Crossref and DBLP about the papers that are due."""
    counts = {"asked": 0, "published": 0, "accepted": 0, "none": 0}
    # What the authors wrote is read again first (no request): a better reading of the references
    # reaches the papers read before it.
    for (article_id,) in con.execute("SELECT x.article_id FROM arxiv_record x LEFT JOIN ai_venue v ON "
                                     "v.article_id = x.article_id WHERE v.source IS NULL OR v.source NOT IN "
                                     "('crossref', 'dblp')").fetchall():
        from_record(con, article_id)
    con.commit()
    for article_id in due(con, limit):
        if deadline is not None and time.time() >= deadline:
            break
        v = lookup(con, client, article_id)
        con.commit()
        counts["asked"] += 1
        key = "published" if v and v.status == "published" else ("accepted" if v and v.venue else "none")
        counts[key] += 1
    report(f"venues: {counts['asked']} asked, {counts['published']} published, {counts['accepted']} named by "
           f"their authors only, {counts['none']} without a venue")
    return counts
