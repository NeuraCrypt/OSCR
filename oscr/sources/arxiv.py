"""arXiv: the entry point of the AI and computer science papers, and their full text.

**The list.** arXiv's OAI-PMH (`https://oaipmh.arxiv.org/oai`), free and keyless, is "the
preferred way to bulk-download or keep an up-to-date copy of arXiv metadata". The `arXivRaw`
format is read: the id, every version with its date, the title, the authors, the categories, the
comments (where authors write "Accepted at NeurIPS 2025"), the journal reference, the DOI of the
published version, the license and the abstract. That metadata is CC0. One answer holds hundreds
of papers; the next page is asked with the `resumptionToken`.

**The set of a category.** Sets are `group:archive:CATEGORY` (`cs:cs:LG`, `stat:stat:ML`). arXiv
updates them nightly, after its announcement (about 22:30 New York, Sunday to Thursday). The
list is asked by datestamp (`from`), which moves when a new version arrives: a paper is read
again exactly when it changes.

**The text.** First arXiv's web page of the version (`arxiv.org/html/<id>v<n>`,
`oscr/arxivhtml.py`), then, when there is none or it holds fewer than `MIN_PARAGRAPHS`
paragraphs, the LaTeX source (`export.arxiv.org/e-print/<id>v<n>`, `oscr/latexsrc.py`). Both are
written as JATS, so the rest of the harvest reads them as it reads Europe PMC's.

**arXiv's rules** (https://info.arxiv.org/help/api/tou.html, read 2026-12-12): one request every
three seconds at most, one connection at a time, for all hosts together (`net.HOST_GROUPS`); the
text is kept for research and never served by the registry (the site links to arXiv, which the
registry already does for every paper's full text, decision D1); the registry never says that
arXiv endorses it; the whole corpus is never downloaded, only the categories chosen.
"""
from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from pathlib import Path

from .. import arxivhtml, latexsrc
from .. import jatsbuild as jb
from ..net import Client, Outage, is_transient

OAI = "https://oaipmh.arxiv.org/oai"
HTML = "https://arxiv.org/html/"
EPRINT = "https://export.arxiv.org/e-print/"

NS = {"oai": "http://www.openarchives.org/OAI/2.0/", "raw": "http://arxiv.org/OAI/arXivRaw/"}

#: The first wave of categories, the core of AI (the owner's choice, 2026-12-13).
WAVE_1: tuple[str, ...] = ("cs.LG", "cs.AI", "cs.CL", "cs.CV", "cs.NE", "stat.ML")

#: A web page with fewer paragraphs than this is a failed conversion: the source is read instead.
MIN_PARAGRAPHS = 3

#: The archives arXiv files under the "physics" group; the others are their own group.
_PHYSICS = {"astro-ph", "cond-mat", "gr-qc", "hep-ex", "hep-lat", "hep-ph", "hep-th", "math-ph",
            "nlin", "nucl-ex", "nucl-th", "physics", "quant-ph"}

_PARTICLES = {"van", "von", "der", "den", "de", "del", "della", "da", "di", "du", "le", "la", "dos", "das"}

_CC = [
    (r"publicdomain/zero", "cc0"),
    (r"licenses/by-nc-nd/", "cc by-nc-nd"),
    (r"licenses/by-nc-sa/", "cc by-nc-sa"),
    (r"licenses/by-nc/", "cc by-nc"),
    (r"licenses/by-sa/", "cc by-sa"),
    (r"licenses/by-nd/", "cc by-nd"),
    (r"licenses/by/", "cc by"),
    (r"arxiv\.org/licenses/nonexclusive-distrib", "arxiv-nonexclusive"),
    (r"arxiv\.org/licenses/assumed", "arxiv-assumed"),
]


def set_of(category: str) -> str:
    """"cs.LG" gives "cs:cs:LG"; "stat.ML" gives "stat:stat:ML"; "hep-th" gives "physics:hep-th"."""
    archive, _, sub = category.partition(".")
    group = "physics" if archive in _PHYSICS else archive
    return f"{group}:{archive}:{sub}" if sub else f"{group}:{archive}"


def license_name(url: str) -> str:
    """arXiv's license URL in the registry's words ("cc by", "arxiv-nonexclusive"...)."""
    for pattern, name in _CC:
        if re.search(pattern, url or "", re.I):
            return name
    return "other" if url else ""


def doi_of(arxiv_id: str) -> str:
    """arXiv's own DOI, given to every paper since 2022: 10.48550/arxiv.<id>, in lower case as the
    registry keeps DOIs."""
    return f"10.48550/arxiv.{arxiv_id}".lower()


def split_authors(raw: str) -> list[jb.Author]:
    """arXivRaw's author string: "A. Smith, Jan van der Berg (MIT) and C. Lee" gives three authors.
    Affiliations in parentheses are dropped."""
    raw = re.sub(r"\([^()]*\)", " ", raw or "")
    raw = re.sub(r"\s+", " ", raw.replace("\n", " ")).strip()
    parts = [p.strip() for p in re.split(r",\s*(?:and\s+)?|\s+and\s+", raw) if p.strip()]
    out: list[jb.Author] = []
    for p in parts:
        if re.fullmatch(r"(?:Jr|Sr|II|III|IV)\.?", p):
            continue
        words = p.split()
        family = [words[-1]]
        for w in reversed(words[:-1]):
            if w.lower() in _PARTICLES:
                family.insert(0, w)
            else:
                break
        given = " ".join(words[:len(words) - len(family)])
        out.append(jb.Author(given=given, family=" ".join(family)))
    return out


@dataclass
class Version:
    number: int
    date: str      # ISO date of the version
    size: str = ""


@dataclass
class ArxivArticle:
    """A paper from arXiv, with the fields the harvest expects of a paper (`EpmcArticle`'s)."""

    arxiv_id: str
    title: str = ""
    authors_full: list[jb.Author] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    versions: list[Version] = field(default_factory=list)
    comments: str = ""
    journal_ref: str = ""
    published_doi: str = ""
    license_url: str = ""
    abstract: str = ""
    datestamp: str = ""
    deleted: bool = False
    # The harvest's names (harvest.scan_article reads them).
    pmid: str = ""
    pmcid: str = ""
    source: str = "arxiv"
    core: dict = field(default_factory=dict, repr=False)

    @property
    def doi(self) -> str:
        return doi_of(self.arxiv_id)

    @doi.setter
    def doi(self, value: str) -> None:  # scan_article may fill a DOI read in the text: arXiv's stays
        pass

    @property
    def id(self) -> str:
        return f"doi:{self.doi}"

    @property
    def fulltext_id(self) -> str:
        return f"arxiv:{self.arxiv_id}"

    @property
    def version(self) -> int:
        return max((v.number for v in self.versions), default=1)

    @property
    def published(self) -> str:
        return self.versions[0].date if self.versions else self.datestamp

    @property
    def authors(self) -> list[str]:
        """"Smith J", the form Europe PMC writes and `harvest._family_names` reads."""
        out = []
        for a in self.authors_full:
            initials = "".join(w[0] for w in re.split(r"[\s.-]+", a.given) if w[:1].isalpha()).upper()
            out.append(f"{a.family} {initials}".strip())
        return out

    @property
    def journal(self) -> str:
        return self.journal_ref or "arXiv"

    @property
    def license(self) -> str:
        return license_name(self.license_url)

    def as_dict(self) -> dict:
        return {"id": self.id, "doi": self.doi, "pmid": "", "pmcid": "", "fulltext_id": self.fulltext_id,
                "title": self.title, "authors": self.authors, "journal": self.journal,
                "published": self.published, "license": self.license, "source": self.source}

    def front(self) -> jb.Front:
        return jb.Front(title=self.title, doi=self.doi, arxiv_id=self.arxiv_id, authors=self.authors_full,
                        year=self.published[:4], license_url=self.license_url, abstract=self.abstract)

    def record(self) -> dict:
        """What `arxiv_record` keeps of the metadata."""
        return {"arxiv_id": self.arxiv_id, "version": self.version, "categories": self.categories,
                "primary_category": self.categories[0] if self.categories else "",
                "created": self.published, "updated": self.versions[-1].date if self.versions else "",
                "versions": [{"v": v.number, "date": v.date, "size": v.size} for v in self.versions],
                "comments": self.comments, "journal_ref": self.journal_ref,
                "published_doi": self.published_doi.lower(), "license_url": self.license_url,
                "abstract": self.abstract, "datestamp": self.datestamp}


def _t(e: ET.Element | None, path: str) -> str:
    if e is None:
        return ""
    x = e.find(path, NS)
    return re.sub(r"\s+", " ", (x.text or "")).strip() if x is not None else ""


def _date(rfc: str) -> str:
    try:
        return parsedate_to_datetime(rfc).date().isoformat()
    except (TypeError, ValueError):
        return ""


def parse_record(rec: ET.Element) -> ArxivArticle | None:
    header = rec.find("oai:header", NS)
    ident = _t(header, "oai:identifier")
    arxiv_id = ident.rsplit(":", 1)[-1] if ident else ""
    deleted = header is not None and header.get("status") == "deleted"
    raw = rec.find("oai:metadata/raw:arXivRaw", NS)
    if raw is not None:
        arxiv_id = _t(raw, "raw:id") or arxiv_id
    if not arxiv_id:
        return None
    art = ArxivArticle(arxiv_id=arxiv_id, datestamp=_t(header, "oai:datestamp"), deleted=deleted)
    if raw is None:
        return art
    art.title = _t(raw, "raw:title")
    art.authors_full = split_authors(_t(raw, "raw:authors"))
    art.categories = _t(raw, "raw:categories").split()
    art.comments = _t(raw, "raw:comments")
    art.journal_ref = _t(raw, "raw:journal-ref")
    art.published_doi = _t(raw, "raw:doi").split()[0] if _t(raw, "raw:doi") else ""
    art.license_url = _t(raw, "raw:license")
    art.abstract = _t(raw, "raw:abstract")
    for v in raw.findall("raw:version", NS):
        n = re.sub(r"\D", "", v.get("version", "")) or "1"
        art.versions.append(Version(int(n), _date(_t(v, "raw:date")), _t(v, "raw:size")))
    art.versions.sort(key=lambda v: v.number)
    return art


def _oai(client: Client, params: dict[str, str]) -> ET.Element:
    r = client.get(OAI, params=params)
    if not r.ok:
        error = Outage if is_transient(r.status) else RuntimeError
        raise error(f"arXiv OAI-PMH {params.get('verb')}: HTTP {r.status}, {r.text[:200]}")
    try:
        return ET.fromstring(r.text)
    except ET.ParseError as e:
        raise RuntimeError(f"arXiv OAI-PMH: unreadable answer ({e})") from e


def list_records(client: Client, category: str, since: str, until: str = "", *,
                 maximum: int | None = None) -> Iterator[ArxivArticle]:
    """Every paper of a category whose metadata changed from `since` (YYYY-MM-DD)."""
    params = {"verb": "ListRecords", "metadataPrefix": "arXivRaw", "set": set_of(category), "from": since}
    if until:
        params["until"] = until
    returned = 0
    while True:
        root = _oai(client, params)
        err = root.find("oai:error", NS)
        if err is not None:
            if err.get("code") == "noRecordsMatch":
                return
            raise RuntimeError(f"arXiv OAI-PMH: {err.get('code')}: {(err.text or '').strip()}")
        block = root.find("oai:ListRecords", NS)
        for rec in block.findall("oai:record", NS) if block is not None else []:
            art = parse_record(rec)
            if art is None:
                continue
            yield art
            returned += 1
            if maximum is not None and returned >= maximum:
                return
        token = block.find("oai:resumptionToken", NS) if block is not None else None
        if token is None or not (token.text or "").strip():
            return
        params = {"verb": "ListRecords", "resumptionToken": token.text.strip()}


def get_record(client: Client, arxiv_id: str) -> ArxivArticle | None:
    root = _oai(client, {"verb": "GetRecord", "metadataPrefix": "arXivRaw",
                         "identifier": f"oai:arXiv.org:{arxiv_id}"})
    rec = root.find("oai:GetRecord/oai:record", NS)
    return parse_record(rec) if rec is not None else None


def list_sets(client: Client) -> list[tuple[str, str]]:
    """The sets arXiv offers (to check `set_of` against the real names)."""
    out, params = [], {"verb": "ListSets"}
    while True:
        root = _oai(client, params)
        block = root.find("oai:ListSets", NS)
        for s in block.findall("oai:set", NS) if block is not None else []:
            out.append((_t(s, "oai:setSpec"), _t(s, "oai:setName")))
        token = block.find("oai:resumptionToken", NS) if block is not None else None
        if token is None or not (token.text or "").strip():
            return out
        params = {"verb": "ListSets", "resumptionToken": token.text.strip()}


# ── the full text ────────────────────────────────────────────────────────

def _jats_key(arxiv_id: str) -> str:
    return f"oscr-jats:arxiv:{arxiv_id}"


def fulltext(client: Client, art: ArxivArticle, *, sources: Path | None = None) -> tuple[str | None, str]:
    """The JATS of the paper's latest version, and how it was read: "html", "latex" or "none".

    Only the JATS is kept (in the cache, `oscr-jats:arxiv:<id>`, for the matches and the enrichment
    that read the text again later, `cached_jats`, and by version with how it was read): arXiv's web
    page and e-print are forgotten once read (the first trial measured about 1 MB a paper for them,
    2026-12-12). A version read before is answered from the cache, so the read-ahead thread and the
    scan never ask arXiv twice. `sources` (`<cache>/arxiv-src/`) holds an e-print only while it is read."""
    versioned = f"{art.arxiv_id}v{art.version}"
    if client.cache is not None:
        seen = client.cache.read(_via_key(versioned), None)
        if seen is not None and seen.text in ("html", "latex", "none"):
            if seen.text == "none":
                return None, "none"
            kept = client.cache.read(_jats_key(versioned), None)
            if kept is not None and kept.text:
                return kept.text, seen.text
    front = art.front()
    best: tuple[str | None, int, str] = (None, 0, "none")
    r = client.get(HTML + versioned, ttl_s=float("inf"))
    if is_transient(r.status):
        raise Outage(f"arXiv HTML {versioned}: {r.status or r.text[:120]}")
    if r.ok and "<" in r.text[:2000]:
        xml, n = arxivhtml.to_jats(r.text, front)
        best = (xml, n, "html")
    if best[1] < MIN_PARAGRAPHS:
        data = _eprint(client, versioned, sources)
        if data:
            xml, n = latexsrc.to_jats(latexsrc.unpack(data), front)
            if n > best[1]:
                best = (xml, n, "latex")
    xml, n, via = best
    if not n:
        xml, via = None, "none"
    if client.cache is not None:
        from ..net import Response
        if xml:
            for key in (_jats_key(art.arxiv_id), _jats_key(versioned)):
                client.cache.write(key, Response(url=key, status=200, text=xml))
        client.cache.write(_via_key(versioned), Response(url=_via_key(versioned), status=200, text=via))
        client.cache.delete(HTML + versioned)
    if sources is not None:
        (sources / versioned.replace("/", "_")).unlink(missing_ok=True)
    return xml, via


def _via_key(versioned: str) -> str:
    return f"oscr-via:arxiv:{versioned}"


def _eprint(client: Client, versioned: str, sources: Path | None) -> bytes | None:
    path = sources / versioned.replace("/", "_") if sources else None
    if path is not None and path.exists():
        return path.read_bytes()
    data = client.download(EPRINT + versioned, max_bytes=50_000_000)
    if data and path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    return data


def cached_jats(client: Client, arxiv_id: str) -> str | None:
    """The JATS written when the paper was read (None if it never was)."""
    if client.cache is None:
        return None
    seen = client.cache.read(_jats_key(arxiv_id), None)
    return seen.text if seen is not None and seen.text else None


def save_record(con, art: ArxivArticle, read_via: str) -> None:
    rec = art.record()
    con.execute(
        "INSERT INTO arxiv_record (article_id, arxiv_id, version, categories, primary_category, created, "
        "updated, versions, comments, journal_ref, published_doi, license_url, abstract, datestamp, "
        "read_via, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(article_id) DO UPDATE SET version = excluded.version, categories = excluded.categories, "
        "primary_category = excluded.primary_category, updated = excluded.updated, versions = excluded.versions, "
        "comments = excluded.comments, journal_ref = excluded.journal_ref, published_doi = excluded.published_doi, "
        "license_url = excluded.license_url, abstract = excluded.abstract, datestamp = excluded.datestamp, "
        "read_via = excluded.read_via, fetched_at = excluded.fetched_at",
        (art.id, rec["arxiv_id"], rec["version"], json.dumps(rec["categories"]), rec["primary_category"],
         rec["created"], rec["updated"], json.dumps(rec["versions"]), rec["comments"], rec["journal_ref"],
         rec["published_doi"], rec["license_url"], rec["abstract"], rec["datestamp"], read_via, time.time()))

