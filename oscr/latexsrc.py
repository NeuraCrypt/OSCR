"""A paper's LaTeX source (arXiv's e-print), read into JATS: the fallback of the web page.

Used when arXiv has no web page for the paper (before December 2023, or a failed conversion) or
when the page holds too few paragraphs. The source is read as text, never compiled nor run.

**The archive.** arXiv's e-print is a gzip of either one `.tex` file or a tar of the source
tree. The main file is the one with `\\documentclass` and `\\begin{document}`; its `\\input` and
`\\include` are inlined (four levels at most, files of the archive only). A `.bbl` beside it
(BibTeX's output) gives the references when the bibliography is not written by hand.

**What is read.** The title and the abstract; `\\section`, `\\subsection`, `\\subsubsection`,
`\\paragraph` (starred or not) for the sections; blank lines for the paragraphs; `\\url`,
`\\href` and bare addresses for the links; `\\footnote` as a `fn` after its paragraph;
`\\texttt` and `\\verb` as monospace; figure and table captions; `\\bibitem`s for the
references; an "Acknowledgments" section or environment for the acknowledgements. Comments,
math environments, verbatim blocks and listings are dropped.
"""
from __future__ import annotations

import gzip
import io
import re
import tarfile
import xml.etree.ElementTree as ET

from . import jatsbuild as jb
from . import links

#: The e-print is read up to this size, decompressed (a paper's source is rarely over 5 MB of text).
MAX_TEXT = 20_000_000

_SECTION = re.compile(r"\\(section|subsection|subsubsection|paragraph|subparagraph|chapter)\*?\s*(?:\[[^\]]*\])?\s*\{")
_LEVEL = {"chapter": 0, "section": 1, "subsection": 2, "subsubsection": 3, "paragraph": 4, "subparagraph": 5}
_DROP_ENVS = ("equation", "equation*", "align", "align*", "gather", "gather*", "multline", "multline*",
              "eqnarray", "eqnarray*", "displaymath", "verbatim", "lstlisting", "minted", "algorithm",
              "algorithmic", "tikzpicture", "comment", "thebibliography")
_KEEP_ARG = {"textbf", "textit", "emph", "textsc", "textrm", "textsf", "underline", "mbox", "text",
             "textnormal", "textup", "textsl", "hbox", "small", "footnotesize", "large", "Large",
             "uline", "textmd", "nolinkurl"}


def unpack(data: bytes) -> dict[str, str]:
    """The text files of an e-print: {name: text}. A single gzipped file is named `main.tex`."""
    raw = data
    try:
        raw = gzip.decompress(data)
    except OSError:
        pass
    if len(raw) > MAX_TEXT:
        raw = raw[:MAX_TEXT]
    files: dict[str, str] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            total = 0
            for m in tar.getmembers():
                if not m.isfile() or not re.search(r"\.(tex|bbl|ltx|sty)$", m.name, re.I):
                    continue
                total += m.size
                if total > MAX_TEXT:
                    break
                f = tar.extractfile(m)
                if f is not None:
                    files[m.name.lstrip("./")] = f.read().decode("utf-8", "replace")
        if files:
            return files
    except (tarfile.TarError, EOFError):
        pass
    text = raw.decode("utf-8", "replace")
    return {"main.tex": text} if "\\" in text else {}


def strip_comments(tex: str) -> str:
    return re.sub(r"(?<!\\)%.*", "", tex)


def main_file(files: dict[str, str]) -> str:
    tex = {n: t for n, t in files.items() if n.lower().endswith((".tex", ".ltx"))}
    best = [n for n, t in tex.items() if "\\documentclass" in strip_comments(t)
            and "\\begin{document}" in strip_comments(t)]
    if best:
        return max(best, key=lambda n: len(tex[n]))
    return max(tex, key=lambda n: len(tex[n])) if tex else ""


def inline_inputs(files: dict[str, str], name: str, depth: int = 0) -> str:
    text = strip_comments(files.get(name, ""))
    if depth >= 4:
        return text
    folder = name.rsplit("/", 1)[0] + "/" if "/" in name else ""

    def repl(m: re.Match[str]) -> str:
        target = m.group(2).strip()
        for cand in (target, target + ".tex", folder + target, folder + target + ".tex"):
            cand = cand.lstrip("./")
            if cand in files and cand != name:
                return "\n" + inline_inputs(files, cand, depth + 1) + "\n"
        return ""
    return re.sub(r"\\(input|include)\s*\{([^}]*)\}", repl, text)


def braced(s: str, i: int) -> tuple[str, int]:
    """The content of the `{...}` group opening at `s[i]` and the index after it ("" if none)."""
    while i < len(s) and s[i] in " \t\n":
        i += 1
    if i >= len(s) or s[i] != "{":
        return "", i
    depth, j = 0, i
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    return s[i + 1:], len(s)


def _optional(s: str, i: int) -> int:
    while i < len(s) and s[i] in " \t":
        i += 1
    if i < len(s) and s[i] == "[":
        j = s.find("]", i)
        return j + 1 if j > 0 else i
    return i


def _command_arg(tex: str, name: str) -> str:
    m = re.search(r"\\" + name + r"\s*(?:\[[^\]]*\])?\s*\{", tex)
    return braced(tex, m.end() - 1)[0] if m else ""


def _drop_envs(tex: str) -> str:
    for env in _DROP_ENVS:
        e = re.escape(env)
        tex = re.sub(r"\\begin\{" + e + r"\}.*?\\end\{" + e + r"\}", "\n", tex, flags=re.S)
    tex = re.sub(r"\\verb(.)(.*?)\1", lambda m: "\\texttt{" + m.group(2) + "}", tex)
    tex = re.sub(r"\$\$.*?\$\$|\\\[.*?\\\]", " ", tex, flags=re.S)
    return tex


class _Inline:
    """LaTeX text into a JATS element: links, monospace, footnotes set aside, the rest as words."""

    def __init__(self) -> None:
        self.footnotes: list[str] = []

    def write(self, tex: str, dst: ET.Element) -> None:
        i = 0
        buf: list[str] = []

        def flush() -> None:
            if buf:
                _append(dst, _plain("".join(buf)))
                buf.clear()
        while i < len(tex):
            c = tex[i]
            if c == "$":
                j = tex.find("$", i + 1)
                j = j if j > 0 else len(tex) - 1
                buf.append(" " + tex[i + 1:j] + " ")
                i = j + 1
                continue
            if c != "\\":
                buf.append(c)
                i += 1
                continue
            m = re.match(r"\\([A-Za-z]+)\*?", tex[i:])
            if not m:
                buf.append(tex[i + 1:i + 2] if i + 1 < len(tex) else "")
                i += 2
                continue
            name, j = m.group(1), i + m.end()
            if name == "url":
                arg, j = braced(tex, j)
                flush()
                _link(dst, arg.strip(), arg.strip())
            elif name == "href":
                target, j = braced(tex, j)
                shown, j = braced(tex, j)
                flush()
                _link(dst, target.strip(), _plain(shown) or target.strip())
            elif name == "footnote":
                j = _optional(tex, j)
                arg, j = braced(tex, j)
                self.footnotes.append(arg)
            elif name in ("texttt", "path"):
                arg, j = braced(tex, j)
                flush()
                mono = ET.SubElement(dst, "monospace")
                mono.text = ""
                mono.tail = ""
                self.write(arg, mono)
            elif name in _KEEP_ARG:
                arg, j = braced(tex, j)
                buf.append(arg if "\\" not in arg else "")
                if "\\" in arg:
                    flush()
                    self.write(arg, dst)
            elif name in ("cite", "citep", "citet", "citealp", "citeauthor", "citeyear", "ref", "eqref",
                          "autoref", "cref", "Cref", "label", "includegraphics", "vspace", "hspace",
                          "caption", "pageref", "nocite", "bibliographystyle", "bibliography"):
                j = _optional(tex, j)
                _, j = braced(tex, j)
                if name.startswith("cite"):
                    buf.append("[ref]")
            else:
                j = _optional(tex, j)
            i = j
        flush()


def _plain(tex: str) -> str:
    tex = re.sub(r"\\([A-Za-z]+)\*?(\[[^\]]*\])?", " ", tex)
    tex = tex.replace("~", " ").replace("{", "").replace("}", "").replace("\\", "")
    return re.sub(r"[ \t]+", " ", tex)


def _append(dst: ET.Element, s: str) -> None:
    kids = list(dst)
    if kids:
        kids[-1].tail = (kids[-1].tail or "") + s
    else:
        dst.text = (dst.text or "") + s


def _link(dst: ET.Element, href: str, shown: str) -> None:
    href = href.replace("\\_", "_").replace("\\#", "#").replace("\\%", "%").replace("\\&", "&")
    if not href or href.startswith("#"):
        return
    if not re.match(r"[a-z][a-z0-9+.-]*:", href, re.I):
        href = "https://" + href
    e = ET.SubElement(dst, "ext-link", {"ext-link-type": "uri", jb.XLINK: href})
    e.text = shown.replace("\\_", "_")
    e.tail = ""


def _paragraphs(tex: str, parent: ET.Element) -> None:
    # A blank line inside a figure or a table does not end a paragraph of the text.
    tex = re.sub(r"\\begin\{(figure\*?|table\*?|wrapfigure)\}.*?\\end\{\1\}",
                 lambda m: re.sub(r"\n\s*\n", "\n", m.group(0)), tex, flags=re.S)
    for chunk in re.split(r"\n\s*\n|\\par\b", tex):
        if not chunk.strip():
            continue
        captions: list[tuple[bool, str]] = []
        for m in re.finditer(r"\\begin\{(figure\*?|table\*?|wrapfigure)\}.*?\\end\{\1\}", chunk, flags=re.S):
            captions.append((m.group(1).startswith("table"), _command_arg(m.group(0), "caption")))
        chunk = re.sub(r"\\begin\{(figure\*?|table\*?|wrapfigure)\}.*?\\end\{\1\}", " ", chunk, flags=re.S)
        chunk = re.sub(r"\\(begin|end)\{[^}]*\}(\[[^\]]*\])?", " ", chunk)
        chunk = re.sub(r"\\item\b(\[[^\]]*\])?", " ", chunk)
        w = _Inline()
        p = ET.Element("p")
        p.text = ""
        w.write(chunk, p)
        if jb.squash("".join(p.itertext())) and len(jb.squash("".join(p.itertext()))) > 1:
            parent.append(p)
        for note in w.footnotes:
            fn = ET.SubElement(parent, "fn")
            fp = ET.SubElement(fn, "p")
            fp.text = ""
            _Inline().write(note, fp)
        for is_table, cap in captions:
            if not cap:
                continue
            box = ET.SubElement(parent, "table-wrap" if is_table else "fig")
            caption = ET.SubElement(box, "caption")
            cp = ET.SubElement(caption, "p")
            cp.text = ""
            _Inline().write(cap, cp)


def _bibitems(tex: str, back: ET.Element) -> None:
    m = re.search(r"\\begin\{thebibliography\}(.*?)\\end\{thebibliography\}", tex, re.S)
    if not m:
        return
    refs = back.find("ref-list")
    if refs is None:
        refs = ET.SubElement(back, "ref-list")
    items = re.split(r"\\bibitem\s*(?:\[[^\]]*\])?\s*\{[^}]*\}", m.group(1))[1:]
    for n, item in enumerate(items, 1):
        p = ET.Element("p")
        p.text = ""
        _Inline().write(re.sub(r"\\newblock", " ", item), p)
        urls = [(e.get(jb.XLINK, ""), e.text or "") for e in p.iter("ext-link")]
        text = jb.squash("".join(p.itertext()))
        for u in links.in_text(text):
            if not any(u in h for h, _ in urls):
                urls.append((u, u))
        jb.add_reference(refs, f"bib{n}", text, urls)


def to_jats(files: dict[str, str], front: jb.Front) -> tuple[str, int]:
    """The JATS of an e-print's files, and its number of body paragraphs (0: nothing readable)."""
    name = main_file(files)
    art, body, back = jb.new_article()
    if not name:
        jb.write_front(art, front)
        return jb.to_string(art), 0
    tex = inline_inputs(files, name)
    bib_src = tex
    if "thebibliography" not in tex:
        bbl = next((t for n, t in files.items() if n.lower().endswith(".bbl")), "")
        bib_src = strip_comments(bbl)
    title = _plain(_command_arg(tex, "title"))
    abstract_m = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", tex, re.S)
    abstract = _plain(abstract_m.group(1)) if abstract_m else ""
    jb.write_front(art, front, title=title, abstract=abstract)
    start = tex.find("\\begin{document}")
    end = tex.find("\\end{document}")
    doc = tex[start + len("\\begin{document}") if start >= 0 else 0:end if end > 0 else len(tex)]
    doc = re.sub(r"\\begin\{abstract\}.*?\\end\{abstract\}", " ", doc, flags=re.S)
    doc = re.sub(r"\\(maketitle|tableofcontents|appendix)\b", " ", doc)
    doc = re.sub(r"\\begin\{(acks?|acknowledg\w*)\}(.*?)\\end\{\1\}",
                 lambda m: "\n\\section*{Acknowledgments}\n" + m.group(2) + "\n", doc, flags=re.S)
    doc = _drop_envs(doc)
    # The sections: a stack by level.
    stack: list[tuple[int, ET.Element]] = [(-1, body)]
    pos = 0
    pending_parent = body
    for m in _SECTION.finditer(doc):
        _paragraphs(doc[pos:m.start()], pending_parent)
        title_tex, after = braced(doc, m.end() - 1)
        level = _LEVEL[m.group(1)]
        title_text = jb.squash(_plain(title_tex))
        while stack and stack[-1][0] >= level:
            stack.pop()
        if re.match(r"(?i)acknowledg", title_text):
            sec = ET.SubElement(back, "ack")
            stack.append((level, sec))
        else:
            sec = ET.SubElement(stack[-1][1], "sec")
            stack.append((level, sec))
        ET.SubElement(sec, "title").text = title_text
        pending_parent = sec
        pos = after
    _paragraphs(doc[pos:], pending_parent)
    _bibitems(bib_src, back)
    return jb.to_string(art), jb.count_paragraphs(art)
