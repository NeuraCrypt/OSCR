"""OSCR Journals: the papers authors submit (the owner's decision of 2026-12-14), from file to dossier.

`oscr journals intake` (every hour, launchd org.oscr.journals-intake) asks the journals' Worker for the
submissions whose file waits (GET /api/mac/submissions, the Mac's token), and for each one:

1. takes the file (a PDF or a Word .docx), checks its SHA-256 against the one the Worker computed;
2. reads it as text: Word's own paragraphs and heading styles, or the PDF's lines joined back into
   paragraphs (pypdf, pure Python); the references are dropped. Nothing in the file runs;
3. writes the text as a small JATS document (title, sections, paragraphs), so the registry's own
   alignment (oscr/align.py) and findings engine (oscr/findings.py) read it unchanged;
4. reads the repository's scripts the way the harvester does (oscr/repos.py: a partial clone, the scripts
   only; **nothing of the authors' code ever runs**, D00-11);
5. aligns, finds, and builds the dossier (oscr/dossier.py `build_submission`), the submitter named as the
   author who answers; sends it (POST /api/mac/dossier with the submission's number). The Worker then
   deletes the file and tells the author.

When a step cannot be done (no text in the file, a repository that does not answer or holds no script,
nothing in the paper the machine can compare), the submission is closed with a sentence the author can act
on (POST /api/mac/submission/<id>/close). The file is deleted from the Mac at the end either way; the
findings stay in the private findings file like every other paper's.
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import re
import statistics
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import httpx

from . import align, dossier, findings
from .journalsdoi import KEYCHAIN, mac_token
from .net import USER_AGENT

#: A section heading as papers write them, numbered or not.
_KNOWN = (r"abstract|summary|introduction|background|methods?|materials?\s+and\s+methods?|methods?\s+and\s+materials?|"
          r"experimental\s+procedures?|participants?|subjects?|data\s+acquisition|eeg\s+(?:recording|acquisition|"
          r"preprocessing|analysis)|meg\s+(?:recording|acquisition|preprocessing|analysis)|preprocessing|"
          r"statistical\s+analys[ie]s|statistics|data\s+analysis|results?|discussion|conclusions?|limitations|"
          r"data\s+availability|code\s+availability|acknowledge?ments?|funding|author\s+contributions|"
          r"competing\s+interests|references|bibliography|supplementary\s+(?:material|information)")
_HEADING = re.compile(rf"^(?:\d+(?:\.\d+)*\.?\s+)?(?:{_KNOWN})\s*:?$", re.I)
_NUMBERED = re.compile(r"^\d+(?:\.\d+)*\.?\s+[A-Z][^.!?]{2,80}$")
_STOP = re.compile(r"^(?:\d+\.?\s+)?(?:references|bibliography|literature\s+cited)\s*:?$", re.I)
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class IntakeError(Exception):
    """A submission the machine cannot review, with the sentence the author reads."""


class TryAgain(Exception):
    """Not the author's fault (the network, the forge): the submission waits for the next pass."""


# ------------------------------------------------------------------------------------------ the text

def docx_blocks(data: bytes) -> list[tuple[str, str]]:
    """(section, paragraph) pairs of a Word file, by its own heading styles (or a known heading line)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as e:
        raise IntakeError("The Word file could not be opened: save it again as .docx and submit it again.") from e
    root = ElementTree.fromstring(xml)
    blocks: list[tuple[str, str]] = []
    section = ""
    for p in root.iter(f"{_W}p"):
        style = p.find(f"{_W}pPr/{_W}pStyle")
        name = (style.get(f"{_W}val") or "") if style is not None else ""
        text = "".join(t.text or "" for t in p.iter(f"{_W}t")).strip()
        if not text:
            continue
        heading = bool(re.match(r"(?i)^(heading|title)", name)) or (len(text) <= 90 and bool(_HEADING.match(text)))
        if heading:
            if _STOP.match(text):
                break
            section = text
            continue
        blocks.append((section, text))
    return blocks


def pdf_lines(data: bytes) -> list[str]:
    try:
        from pypdf import PdfReader
    except ImportError as e:  # pragma: no cover - the Mac installs it with the journals (pyproject)
        raise RuntimeError("pypdf is missing: uv pip install --python .venv/bin/python pypdf") from e
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            reader.decrypt("")
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as e:
        raise IntakeError("The PDF could not be read: export it again from your editor, without a password, "
                          "and submit it again.") from e
    return [line.rstrip() for page in pages for line in page.splitlines()]


def pdf_blocks(data: bytes) -> list[tuple[str, str]]:
    """(section, paragraph) pairs of a PDF: its lines joined back into paragraphs. A paragraph ends at a
    blank line, at a heading, or at a short line closing a sentence; a hyphen cut at a line's end is mended."""
    lines = [line.strip() for line in pdf_lines(data)]
    widths = [len(line) for line in lines if len(line) > 20]
    full = statistics.median(widths) if widths else 80
    blocks: list[tuple[str, str]] = []
    section, current = "", ""

    def flush() -> None:
        nonlocal current
        text = re.sub(r"\s+", " ", current).strip()
        if len(text.split()) >= 8:
            blocks.append((section, text))
        current = ""

    for line in lines:
        if not line or re.fullmatch(r"\d{1,4}", line):
            flush()
            continue
        if len(line) <= 90 and (_HEADING.match(line) or _NUMBERED.match(line)):
            flush()
            if _STOP.match(line):
                break
            section = line
            continue
        if current.endswith("-") and line[:1].islower():
            current = current[:-1] + line
        else:
            current = f"{current} {line}" if current else line
        if line.endswith((".", ":", "?", "!")) and len(line) < 0.75 * full:
            flush()
    flush()
    return blocks


def jats(title: str, blocks: list[tuple[str, str]]) -> str:
    """A minimal JATS document: the alignment and the findings read it like a Europe PMC full text."""
    parts = [f"<article><front><article-meta><title-group><article-title>{html.escape(title)}</article-title>"
             "</title-group></article-meta></front><body>"]
    current = None
    for section, text in blocks:
        if section != current:
            if current is not None:
                parts.append("</sec>")
            parts.append(f"<sec><title>{html.escape(section or 'Text')}</title>")
            current = section
        parts.append(f"<p>{html.escape(text)}</p>")
    if current is not None:
        parts.append("</sec>")
    parts.append("</body></article>")
    return "".join(parts)


# ------------------------------------------------------------------------------------------ the code

def code_files(repo_url: str, folder: Path) -> list[dict[str, Any]]:
    """The repository's scripts and documents, read as text the harvester's way (no code runs)."""
    from . import links, repos
    link = links.normalize(repo_url)
    if link is None or not link.is_git_repo:
        raise IntakeError("The code's address is not a repository the journals can read: give the address "
                          "of a public repository on GitHub, GitLab, Bitbucket or Codeberg.")
    record = repos.verify_git(link, None, folder)
    if record.get("state") == "unreachable" or str(record.get("error", "")).startswith("clone"):
        raise TryAgain(f"{link.repo}: {record.get('error', 'unreachable')}"[:300])
    if record.get("state") != "alive":
        raise IntakeError("The repository could not be reached. Is it public? Check the address and submit again.")
    files = [dict(f, repo=link.repo) for f in record.get("_contents") or [] if f.get("text") is not None]
    if not any(f.get("kind") == "script" for f in files):
        raise IntakeError("The repository holds no script the machine can read (Python, MATLAB, R, Julia and "
                          "the like). Add the analysis code, then submit again.")
    return files


# ---------------------------------------------------------------------------------------- the whole

def review(sub: dict, data: bytes, out, folder: Path) -> tuple[dict, dict]:
    """One submission's dossier and its key, from its file and its repository."""
    blocks = docx_blocks(data) if sub["file_type"] == "docx" else pdf_blocks(data)
    if sum(len(t.split()) for _, t in blocks) < 300:
        raise IntakeError("The machine found almost no text in the file. If it is a scan, export the paper as "
                          "a text PDF or a Word file, and submit it again.")
    doc = jats(sub["title"], blocks)
    files = code_files(sub["repo"], folder)
    pairs = [{"pair": p.pair, "paragraph": p.paragraph, "repo": p.repo, "path": p.path,
              "start_line": p.start_line, "end_line": p.end_line} for p in align.align(doc, files)]
    found = findings.review(findings.paragraphs(doc), files, pairs)
    ident = sub["doi"] or f"OSCR-SUB-{sub['id']}"
    findings.save(out, f"submission:{sub['id']}", ident, "reviewed", found)
    out.commit()
    if not found:
        raise IntakeError("The machine found no setting it can compare (filters, epochs, baseline, ICA, "
                          "statistics) in the paper and its code. The journals review EEG and MEG analyses "
                          "for now.")
    return dossier.build_submission(out, ident, doc, files, {
        "title": sub["title"], "licence": "cc by" if sub["licence"] == "cc-by" else "",
        "authors_orcid": [sub["orcid"]]})


def intake(url: str, findings_db: Path | str, *, http: httpx.Client | None = None, token: str | None = None,
           work: Path | str = "data/review/submissions", report: Callable[[str], None] = print) -> dict[str, int]:
    """Every waiting submission: a dossier sent, or the submission closed with its reason."""
    token = mac_token() if token is None else token
    if not token:
        raise SystemExit(f"no Mac token: the keychain item {KEYCHAIN} is missing (tools/setup_journals.sh makes it)")
    http = http or httpx.Client(base_url=url.rstrip("/"), headers={"User-Agent": USER_AGENT}, timeout=120)
    auth = {"Authorization": f"Bearer {token}"}
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    counts = {"dossier": 0, "closed": 0, "failed": 0}
    waiting = http.get("/api/mac/submissions", headers=auth)
    waiting.raise_for_status()
    out = findings.open_out(findings_db)
    try:
        for sub in waiting.json()["submissions"]:
            r = http.get(f"/api/mac/submission/{sub['id']}/file", headers=auth)
            if r.status_code != 200:
                counts["failed"] += 1
                report(f"submission {sub['id']}: no file ({r.status_code})")
                continue
            data = r.content
            if hashlib.sha256(data).hexdigest() != sub["file_sha256"]:
                counts["failed"] += 1
                report(f"submission {sub['id']}: the file's SHA-256 differs, left for the next pass")
                continue
            with tempfile.TemporaryDirectory(dir=work) as tmp:
                try:
                    d, key = review(sub, data, out, Path(tmp))
                except TryAgain as e:
                    counts["failed"] += 1
                    report(f"submission {sub['id']}: left for the next pass, {e}")
                    continue
                except IntakeError as e:
                    c = http.post(f"/api/mac/submission/{sub['id']}/close", json={"note": str(e)}, headers=auth)
                    counts["closed" if c.status_code == 200 else "failed"] += 1
                    report(f"submission {sub['id']}: closed, {e}")
                    continue
                (work / f"submission-{sub['id']}.key.json").write_text(json.dumps(key, indent=1))
                s = http.post("/api/mac/dossier", json={"dossier": d, "submission": sub["id"]}, headers=auth)
                if s.status_code == 200:
                    counts["dossier"] += 1
                    report(f"submission {sub['id']}: dossier {s.json().get('id')}, {len(d['facts'])} facts, "
                           f"{len(d['cards'])} questions")
                else:
                    counts["failed"] += 1
                    report(f"submission {sub['id']}: the dossier was refused ({s.status_code}) {s.text[:200]}")
    finally:
        out.close()
    return counts
