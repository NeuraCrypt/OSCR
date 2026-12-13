"""arXiv's web page of a paper (LaTeXML), read into JATS.

Since December 2023 arXiv makes a web page for every new LaTeX submission (`arxiv.org/html/<id>`):
about 97% of submissions give one, about 75% without a conversion error (arXiv, 2026). The page
already separates the sections, the paragraphs, the footnotes, the links and the bibliography,
with LaTeXML's classes:

- `section.ltx_section`, `ltx_subsection`, `ltx_subsubsection`, `ltx_paragraph`, `ltx_appendix`,
  each with a heading of class `ltx_title` (its number in a `span.ltx_tag`, dropped);
- `div.ltx_para` > `p.ltx_p`, the paragraphs;
- `span.ltx_note.ltx_role_footnote` > `span.ltx_note_content`, a footnote, where authors often put
  their code's link: it becomes a `fn` right after its paragraph, in the same section;
- `a[href]`, a link (an internal one, `#...`, is a cross-reference and is dropped);
- `figure.ltx_figure` and `figure.ltx_table`, by their caption (and a table's cells);
- `section.ltx_bibliography` > `li.ltx_bibitem`, the references;
- `div.ltx_acknowledgements` or a section titled "Acknowledgments", the acknowledgements;
- `math`, by its `alttext`.

The page is parsed with the standard library only (`html.parser`), never executed: no script of
the page runs. Email addresses on the page (the author block) are not read here.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from . import jatsbuild as jb

_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
                   "param", "source", "track", "wbr"})
_SKIP_TAGS = frozenset({"script", "style", "nav", "header", "footer", "button", "noscript",
                        "svg", "template", "head"})
_SECTION_CLASSES = ("ltx_section", "ltx_subsection", "ltx_subsubsection", "ltx_paragraph",
                    "ltx_subparagraph", "ltx_appendix", "ltx_chapter", "ltx_part")


class _El:
    __slots__ = ("tag", "attrs", "kids", "parent")

    def __init__(self, tag: str, attrs: dict[str, str], parent: _El | None) -> None:
        self.tag = tag
        self.attrs = attrs
        self.kids: list[_El | str] = []
        self.parent = parent

    @property
    def classes(self) -> set[str]:
        return set((self.attrs.get("class") or "").split())

    def has(self, cls: str) -> bool:
        return cls in self.classes

    def elements(self) -> list[_El]:
        return [k for k in self.kids if isinstance(k, _El)]

    def iter(self):
        yield self
        for k in self.kids:
            if isinstance(k, _El):
                yield from k.iter()


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _El("#root", {}, None)
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        el = _El(tag, {k: (v or "") for k, v in attrs}, self.cur)
        self.cur.kids.append(el)
        if tag not in _VOID:
            self.cur = el

    def handle_startendtag(self, tag, attrs):
        self.cur.kids.append(_El(tag, {k: (v or "") for k, v in attrs}, self.cur))

    def handle_endtag(self, tag):
        node = self.cur
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.cur = node.parent

    def handle_data(self, data):
        if data:
            self.cur.kids.append(data)


def parse_html(html: str) -> _El:
    t = _Tree()
    try:
        t.feed(html)
        t.close()
    except Exception:  # a broken page gives what was read so far
        pass
    return t.root


def text_of(el: _El | str, *, drop_tags: bool = False) -> str:
    """The visible text: `math` by its alttext, footnotes and `ltx_tag` numbers left out when asked."""
    if isinstance(el, str):
        return el
    if el.tag in _SKIP_TAGS:
        return ""
    if el.tag == "math":
        return " " + (el.attrs.get("alttext") or "") + " "
    if el.has("ltx_role_footnote") or el.has("ltx_note_mark"):
        return ""
    if drop_tags and el.has("ltx_tag"):
        return ""
    if el.tag == "br":
        return " "
    return "".join(text_of(k, drop_tags=drop_tags) for k in el.kids)


def _heading(sec: _El) -> str:
    for k in sec.elements():
        if k.tag in ("h1", "h2", "h3", "h4", "h5", "h6") or k.has("ltx_title"):
            return jb.squash(text_of(k, drop_tags=True))
    return ""


def _is_section(el: _El) -> bool:
    return el.tag == "section" and any(el.has(c) for c in _SECTION_CLASSES)


class _Writer:
    def __init__(self) -> None:
        self.footnotes: list[_El] = []

    # ── inline content ──────────────────────────────────────────────────
    def inline(self, src: _El, dst: ET.Element) -> None:
        """Copy `src`'s inline content into `dst`: text, links, monospace; footnotes set aside."""
        for k in src.kids:
            if isinstance(k, str):
                _append_text(dst, k)
                continue
            if k.tag in _SKIP_TAGS:
                continue
            if k.has("ltx_role_footnote"):
                self.footnotes.append(k)
                continue
            if k.has("ltx_note_mark"):
                continue
            if k.tag == "math":
                _append_text(dst, " " + (k.attrs.get("alttext") or "") + " ")
            elif k.tag == "a" and k.attrs.get("href") and not k.attrs["href"].startswith("#"):
                link = ET.SubElement(dst, "ext-link", {"ext-link-type": "uri", jb.XLINK: k.attrs["href"]})
                link.text = jb.squash(text_of(k)) or k.attrs["href"]
                link.tail = ""
            elif k.tag in ("code", "tt", "kbd", "samp") or k.has("ltx_font_typewriter"):
                mono = ET.SubElement(dst, "monospace")
                self.inline(k, mono)
                mono.tail = ""
            elif k.tag == "br":
                _append_text(dst, " ")
            else:
                self.inline(k, dst)

    def paragraph(self, src: _El, parent: ET.Element) -> None:
        p = ET.Element("p")
        p.text = ""
        self.footnotes = []
        self.inline(src, p)
        notes = self.footnotes
        if jb.squash("".join(p.itertext())):
            parent.append(p)
        for note in notes:
            content = next((e for e in note.iter() if e.has("ltx_note_content")), note)
            fn = ET.SubElement(parent, "fn")
            fp = ET.SubElement(fn, "p")
            fp.text = ""
            self.footnotes = []
            self.inline(content, fp)
        self.footnotes = []

    # ── blocks ──────────────────────────────────────────────────────────
    def block(self, src: _El, parent: ET.Element, back: ET.Element) -> None:
        for k in src.elements():
            if k.tag in _SKIP_TAGS or k.has("ltx_authors") or k.has("ltx_abstract") \
                    or k.has("ltx_title_document") or k.has("ltx_dates") or k.has("ltx_keywords") \
                    or k.has("ltx_classification") or k.has("ltx_page_header") or k.has("ltx_page_footer"):
                continue
            if k.has("ltx_bibliography"):
                bibliography(k, back)
            elif k.has("ltx_acknowledgements") or k.has("ltx_acknowledgement"):
                ack = ET.SubElement(back, "ack")
                for p in _paragraph_sources(k):
                    self.paragraph(p, ack)
            elif _is_section(k):
                title = _heading(k)
                if re.match(r"(?i)acknowledg", title):
                    ack = ET.SubElement(back, "ack")
                    ET.SubElement(ack, "title").text = title
                    for p in _paragraph_sources(k):
                        self.paragraph(p, ack)
                    continue
                sec = ET.SubElement(parent, "sec")
                ET.SubElement(sec, "title").text = title
                self.block(k, sec, back)
            elif k.tag == "p" or k.has("ltx_p"):
                self.paragraph(k, parent)
            elif k.tag == "figure" and k.has("ltx_table"):
                self.table(k, parent)
            elif k.tag == "figure":
                self.figure(k, parent)
            elif k.tag in ("ul", "ol"):
                lst = ET.SubElement(parent, "list")
                for li in k.elements():
                    if li.tag != "li":
                        continue
                    item = ET.SubElement(lst, "list-item")
                    if any(e.tag == "p" or e.has("ltx_p") for e in li.iter() if e is not li):
                        self.block(li, item, back)
                    else:
                        self.paragraph(li, item)
            elif k.tag in ("h1", "h2", "h3", "h4", "h5", "h6") or k.has("ltx_title"):
                continue
            elif k.tag == "table":
                self.table(k, parent)
            else:
                self.block(k, parent, back)

    def figure(self, src: _El, parent: ET.Element) -> None:
        cap = next((e for e in src.iter() if e.tag == "figcaption"), None)
        if cap is None:
            return
        fig = ET.SubElement(parent, "fig")
        tag = next((e for e in cap.iter() if e.has("ltx_tag")), None)
        if tag is not None:
            ET.SubElement(fig, "label").text = jb.squash(text_of(tag)).rstrip(":. ")
        caption = ET.SubElement(fig, "caption")
        p = ET.SubElement(caption, "p")
        p.text = ""
        self.footnotes = []
        _without_tag = _El("span", {}, None)
        _without_tag.kids = [k for k in cap.kids if not (isinstance(k, _El) and k.has("ltx_tag"))]
        self.inline(_without_tag, p)
        self.footnotes = []

    def table(self, src: _El, parent: ET.Element) -> None:
        wrap = ET.SubElement(parent, "table-wrap")
        cap = next((e for e in src.iter() if e.tag == "figcaption"), None)
        if cap is not None:
            caption = ET.SubElement(wrap, "caption")
            ET.SubElement(caption, "p").text = jb.squash(text_of(cap, drop_tags=True))
        table = ET.SubElement(wrap, "table")
        for tr in (e for e in src.iter() if e.tag == "tr"):
            row = ET.SubElement(table, "tr")
            for cell in tr.elements():
                if cell.tag in ("td", "th"):
                    td = ET.SubElement(row, "td")
                    td.text = ""
                    self.footnotes = []
                    self.inline(cell, td)
        self.footnotes = []


def _paragraph_sources(el: _El) -> list[_El]:
    ps = [e for e in el.iter() if e is not el and (e.tag == "p" or e.has("ltx_p"))]
    return ps or [el]


def _append_text(dst: ET.Element, s: str) -> None:
    kids = list(dst)
    if kids:
        kids[-1].tail = (kids[-1].tail or "") + s
    else:
        dst.text = (dst.text or "") + s


def bibliography(sec: _El, back: ET.Element) -> None:
    refs = back.find("ref-list")
    if refs is None:
        refs = ET.SubElement(back, "ref-list")
    n = len(refs)
    for li in (e for e in sec.iter() if e.has("ltx_bibitem")):
        n += 1
        blocks = [e for e in li.iter() if e.has("ltx_bibblock")] or [li]
        text = jb.squash(" ".join(text_of(b, drop_tags=True) for b in blocks))
        urls: list[tuple[str, str]] = []
        for a in li.iter():
            href = a.attrs.get("href", "") if a.tag == "a" else ""
            if href and not href.startswith("#") and href not in (u for u, _ in urls):
                urls.append((href, jb.squash(text_of(a))))
        jb.add_reference(refs, li.attrs.get("id") or f"bib{n}", text, urls)


def to_jats(html: str, front: jb.Front) -> tuple[str, int]:
    """The JATS of an arXiv web page, and its number of body paragraphs (0: nothing readable)."""
    root = parse_html(html)
    doc = next((e for e in root.iter() if e.tag == "article" and e.has("ltx_document")), None) \
        or next((e for e in root.iter() if e.has("ltx_document")), None) \
        or next((e for e in root.iter() if e.tag == "body"), root)
    title_el = next((e for e in doc.iter() if e.has("ltx_title_document")), None)
    abstract_el = next((e for e in doc.iter() if e.has("ltx_abstract")), None)
    abstract = ""
    if abstract_el is not None:
        abstract = " ".join(text_of(p) for p in _paragraph_sources(abstract_el))
    art, body, back = jb.new_article()
    jb.write_front(art, front, title=text_of(title_el, drop_tags=True) if title_el else "",
                   abstract=abstract)
    _Writer().block(doc, body, back)
    return jb.to_string(art), jb.count_paragraphs(art)
