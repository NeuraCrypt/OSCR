"""A small JATS document built by hand, for full texts that do not come as JATS.

Europe PMC gives JATS; arXiv gives a web page (LaTeXML) or the LaTeX source. The reading of
links (`jats.parse`), the Code and Paper matches (`align.align`), the enriched record
(`biblio.from_jats`) all read JATS. So the arXiv readers (`arxivhtml`, `latexsrc`) write the same
format through this module, and those steps run unchanged.

What is written, and only that:

- `front/journal-meta`: the source's name ("arXiv");
- `front/article-meta`: the DOI and the arXiv id, the title, the authors (given and family
  names, no email address: arXiv's pages show them, the registry does not collect them from
  here), the year, the license, the abstract;
- `body`: sections (`sec` with a `title`), paragraphs (`p`), links (`ext-link` with
  `xlink:href`), monospace words, figures and tables by their caption, lists, footnotes (`fn`,
  right after the paragraph that calls them, in the same section);
- `back`: the acknowledgements (`ack`) and the references (`ref-list`), each reference with
  the family names of its authors when they can be read, its year and its links.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

XLINK_NS = "http://www.w3.org/1999/xlink"
XLINK = f"{{{XLINK_NS}}}href"
ET.register_namespace("xlink", XLINK_NS)


@dataclass
class Author:
    given: str
    family: str


@dataclass
class Front:
    """What the source's metadata says, written into `article-meta`."""

    title: str = ""
    doi: str = ""
    arxiv_id: str = ""
    authors: list[Author] = field(default_factory=list)
    year: str = ""
    license_url: str = ""
    abstract: str = ""
    source_name: str = "arXiv"


def new_article() -> tuple[ET.Element, ET.Element, ET.Element]:
    """An empty `article` with its `body` and `back`, returned as (article, body, back)."""
    art = ET.Element("article", {"article-type": "research-article"})
    ET.SubElement(art, "front")
    body = ET.SubElement(art, "body")
    back = ET.SubElement(art, "back")
    return art, body, back


def write_front(art: ET.Element, f: Front, *, title: str = "", abstract: str = "") -> None:
    """Fill `front` from the metadata, the text's own title and abstract filling what it lacks."""
    front = art.find("front")
    assert front is not None
    jm = ET.SubElement(front, "journal-meta")
    jtg = ET.SubElement(jm, "journal-title-group")
    ET.SubElement(jtg, "journal-title").text = f.source_name
    meta = ET.SubElement(front, "article-meta")
    if f.doi:
        ET.SubElement(meta, "article-id", {"pub-id-type": "doi"}).text = f.doi
    if f.arxiv_id:
        ET.SubElement(meta, "article-id", {"pub-id-type": "arxiv"}).text = f.arxiv_id
    tg = ET.SubElement(meta, "title-group")
    ET.SubElement(tg, "article-title").text = squash(f.title or title)
    if f.authors:
        cg = ET.SubElement(meta, "contrib-group")
        for a in f.authors:
            c = ET.SubElement(cg, "contrib", {"contrib-type": "author"})
            n = ET.SubElement(c, "name")
            ET.SubElement(n, "surname").text = a.family
            if a.given:
                ET.SubElement(n, "given-names").text = a.given
    if f.year:
        pd = ET.SubElement(meta, "pub-date", {"pub-type": "epub"})
        ET.SubElement(pd, "year").text = f.year
    if f.license_url:
        perm = ET.SubElement(meta, "permissions")
        ET.SubElement(perm, "license", {XLINK: f.license_url})
    text = squash(f.abstract or abstract)
    if text:
        ab = ET.SubElement(meta, "abstract")
        ET.SubElement(ab, "p").text = text


def squash(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def to_string(art: ET.Element) -> str:
    return ET.tostring(art, encoding="unicode")


def count_paragraphs(art: ET.Element) -> int:
    body = art.find("body")
    return 0 if body is None else sum(1 for p in body.iter("p") if squash("".join(p.itertext())))


#: Words that are never a family name in a reference's author list.
_NOT_A_NAME = re.compile(r"^(?:and|et|al|the|of|in|for|on|with|[A-Z]\.?)$")
_PARTICLES = {"van", "von", "der", "den", "de", "del", "della", "da", "di", "du", "le", "la", "dos", "das"}


def family_name(full: str) -> str:
    """"Jan van der Berg" gives "van der Berg"; "Smith, J." gives "Smith"; "J. Smith" gives "Smith"."""
    full = squash(re.sub(r"[{}\\~]", " ", full)).strip(" .,;")
    if not full:
        return ""
    if "," in full:
        return full.split(",")[0].strip()
    words = [w for w in full.split() if not re.fullmatch(r"[A-Z]\.(?:-?[A-Z]\.)*|[A-Z]", w)]
    if not words:
        return ""
    family = [words[-1]]
    for w in reversed(words[:-1]):
        if w.lower() in _PARTICLES:
            family.insert(0, w)
        else:
            break
    return " ".join(family)


def reference_names(text: str, limit: int = 12) -> list[str]:
    """The family names of a reference's authors, read from the text before its title.

    The author list ends at the first full stop that follows a word of two letters or more,
    or at a year (a full stop after an initial does not end it): "A. Smith, B. Jones, and C. Lee. Deep things. In NeurIPS, 2020." gives
    ["Smith", "Jones", "Lee"]. A reference that does not read that way gives fewer names, never
    a wrong title word: a "name" of more than four words is dropped."""
    text = squash(text)
    m = re.search(r"(?<=[A-Za-zà-ɏ]{2})\.\s|\(?\b(?:19|20)\d\d[a-z]?\b\)?", text)
    head = text[:m.start()] if m else text[:200]
    parts = re.split(r",\s*(?:and\s+)?|\s+and\s+|;\s*|\s*&\s*", head)
    out: list[str] = []
    for part in parts:
        part = part.strip()
        if not part or len(part.split()) > 4 or re.search(r"\d", part):
            continue
        name = family_name(part)
        if name and not _NOT_A_NAME.match(name) and name.split()[-1][0].isupper() and name not in out:
            out.append(name)
        if len(out) >= limit:
            break
    return out


def add_reference(ref_list: ET.Element, ref_id: str, text: str,
                  urls: list[tuple[str, str]]) -> None:
    """A reference: its authors' family names, its year, its text and its links."""
    ref = ET.SubElement(ref_list, "ref", {"id": ref_id})
    mc = ET.SubElement(ref, "mixed-citation")
    names = reference_names(text)
    if names:
        pg = ET.SubElement(mc, "person-group", {"person-group-type": "author"})
        for n in names:
            name = ET.SubElement(pg, "name")
            ET.SubElement(name, "surname").text = n
    year = re.search(r"\b(?:19|20)\d\d\b", text)
    if year:
        ET.SubElement(mc, "year").text = year.group(0)
    span = ET.SubElement(mc, "source")
    span.text = squash(text)
    for href, shown in urls:
        ET.SubElement(mc, "ext-link", {"ext-link-type": "uri", XLINK: href}).text = shown or href
