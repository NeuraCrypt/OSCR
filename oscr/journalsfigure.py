"""OSCR Journals: one figure of the reviewed paper on its published report (the owner's decision of 2026-12-15).

`oscr journals figures` reads the journals' published reports. For each report that has no figure yet and whose
paper is under CC BY or CC0, it finds the paper's open-access copy in Europe PMC, takes the first figure, checks
the licence in the article itself, makes it at most 1200 pixels wide and 700 KB, and sends it to the journals'
Worker with the Mac's token (POST /api/mac/figure, journals/worker/figures.ts). `oscr journals intake` runs it
after the submissions, every hour.

**The rules.**
- Only CC BY (any version) or CC0, read from the article's own <license> element. NoDerivatives, NonCommercial
  and ShareAlike are refused: the figure is resized and shown on a CC BY site (rule J-7).
- One figure a report, never replaced; the credit line names the figure, the first author, the paper, the
  journal, the year and the licence. No email address is ever sent (the Worker refuses one too).
- The picture is resized by macOS's own `sips` (no new dependency); Pillow is used only where `sips` is absent.
- A report whose paper has no usable figure is tried again after 7 days at most (data/review/journals-figures.json).
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from .journalsdoi import KEYCHAIN, mac_token, reports
from .net import USER_AGENT

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
# Where the article's pictures are served, by PMCID and the <graphic> name; tried in this order.
IMAGE_URLS = ("https://europepmc.org/articles/{pmcid}/bin/{name}", "https://www.ncbi.nlm.nih.gov/pmc/articles/{pmcid}/bin/{name}")
MAX_BYTES = 700 * 1024
MAX_WIDTH = 1200
STATE = Path("data/review/journals-figures.json")
RETRY_S = 7 * 86400
XLINK = "{http://www.w3.org/1999/xlink}href"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def figure_licence(text: object) -> str | None:
    """'cc-by' or 'cc0' when a figure may be shown; None for ND, NC, SA or anything else (same rule as the Worker's
    figureLicence, journals/worker/figures.ts)."""
    if not isinstance(text, str):
        return None
    t = re.sub(r"[_\s]+", "-", text.lower().replace("creative commons attribution", "cc by"))
    if re.search(r"\b(nd|nc|sa)\b|noderiv|noncommercial|non-commercial|sharealike|share-alike", t):
        return None
    if re.search(r"\bcc0\b|publicdomain/zero|public-domain-dedication", t):
        return "cc0"
    if re.search(r"\bcc-?by\b|licenses/by/", t):
        return "cc-by"
    return None


def _text(el: ET.Element | None) -> str:
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""


def first_figure(xml: str) -> dict[str, str] | None:
    """The article's licence and its first figure (label, caption title, picture name), or None."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    lic = root.find(".//license")
    licence_text = " ".join(filter(None, [lic.get(XLINK, "") if lic is not None else "", _text(lic)] +
                                   [e.text or "" for e in root.iter() if e.tag.endswith("license_ref")]))
    for fig in root.iter("fig"):
        graphic = fig.find(".//graphic")
        name = graphic.get(XLINK, "") if graphic is not None else ""
        if not name:
            continue
        caption = fig.find("caption")
        title = _text(caption.find("title")) if caption is not None and caption.find("title") is not None else _text(caption)
        return {"licence": licence_text, "label": _text(fig.find("label"))[:60], "title": title, "name": name}
    return None


def _first_author(xml: str) -> str:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return ""
    for c in root.iter("contrib"):
        if c.get("contrib-type", "author") == "author":
            surname = _text(c.find(".//surname"))
            if surname:
                return surname
    return ""


def _image(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"\x89PNG":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def shrink(data: bytes) -> tuple[bytes, int, int]:
    """The picture as a JPEG at most MAX_WIDTH wide and MAX_BYTES big, with its size. macOS's `sips` first."""
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "in", Path(tmp) / "out.jpg"
        src.write_bytes(data)
        if shutil.which("sips"):
            for quality in (82, 70, 55):
                subprocess.run(["sips", "--resampleWidth", str(MAX_WIDTH), "-s", "format", "jpeg", "-s", "formatOptions",
                                str(quality), str(src), "--out", str(out)], capture_output=True, timeout=60, check=True)
                if out.stat().st_size <= MAX_BYTES:
                    break
            info = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(out)], capture_output=True, text=True, timeout=30).stdout
            w = int(re.search(r"pixelWidth:\s*(\d+)", info).group(1))  # type: ignore[union-attr]
            h = int(re.search(r"pixelHeight:\s*(\d+)", info).group(1))  # type: ignore[union-attr]
            return out.read_bytes(), w, h
        from PIL import Image  # only where sips is absent
        im = Image.open(src).convert("RGB")
        if im.width > MAX_WIDTH:
            im = im.resize((MAX_WIDTH, round(im.height * MAX_WIDTH / im.width)))
        for quality in (82, 70, 55):
            im.save(out, "JPEG", quality=quality, optimize=True)
            if out.stat().st_size <= MAX_BYTES:
                break
        return out.read_bytes(), im.width, im.height


def _load(state: Path) -> dict[str, float]:
    try:
        return json.loads(state.read_text())
    except (OSError, ValueError):
        return {}


def figures(url: str, *, http: httpx.Client | None = None, epmc: httpx.Client | None = None, token: str | None = None,
            resize: Callable[[bytes], tuple[bytes, int, int]] = shrink, state: Path = STATE, now: float | None = None,
            report: Callable[[str], None] = print) -> dict[str, int]:
    """Sends the first figure of each eligible report's paper. Returns how many were sent, skipped and failed."""
    token = mac_token() if token is None else token
    if not token:
        raise SystemExit(f"no Mac token: the keychain item {KEYCHAIN} is missing (tools/setup_journals.sh makes it)")
    t = time.time() if now is None else now
    own = http is None
    http = http or httpx.Client(base_url=url.rstrip("/"), headers={"User-Agent": USER_AGENT}, timeout=60)
    epmc = epmc or httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60, follow_redirects=True)
    tried = _load(state)
    tally = {"sent": 0, "skipped": 0, "failed": 0}
    try:
        for r in reports(http):
            rid, paper = r["id"], r.get("paper") or {}
            if r.get("figure") or not figure_licence(paper.get("licence")) or not str(paper.get("doi", "")).startswith("10."):
                tally["skipped"] += 1
                continue
            if t - tried.get(rid, 0) < RETRY_S:
                tally["skipped"] += 1
                continue
            tried[rid] = t
            why = _send_one(http, epmc, token, rid, paper, resize)
            if why:
                tally["failed"] += 1
                report(f"{rid}: no figure ({why})")
            else:
                tally["sent"] += 1
                tried.pop(rid, None)
                report(f"{rid}: figure sent")
    finally:
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps(tried, indent=1))
        if own:
            http.close()
    return tally


def _send_one(http: httpx.Client, epmc: httpx.Client, token: str, rid: str, paper: dict[str, Any],
              resize: Callable[[bytes], tuple[bytes, int, int]]) -> str:
    """Empty when the figure was sent; otherwise why not."""
    s = epmc.get(f"{EPMC}/search", params={"query": f'DOI:"{paper["doi"]}"', "format": "json", "resultType": "lite"})
    hits = s.json().get("resultList", {}).get("result", []) if s.status_code == 200 else []
    pmcid = next((h.get("pmcid") for h in hits if h.get("pmcid")), "")
    if not pmcid:
        return "no open-access copy in Europe PMC"
    x = epmc.get(f"{EPMC}/{pmcid}/fullTextXML")
    if x.status_code != 200:
        return f"no full text ({x.status_code})"
    fig = first_figure(x.text)
    if not fig:
        return "no figure in the article"
    licence = figure_licence(fig["licence"])
    if not licence:
        return "the article's own licence is not CC BY or CC0"
    data, source = b"", ""
    names = [fig["name"]] if re.search(r"\.(jpe?g|png|gif|tiff?)$", fig["name"], re.I) else [fig["name"] + ".jpg", fig["name"]]
    for pattern in IMAGE_URLS:
        for name in names:
            u = pattern.format(pmcid=pmcid, name=name)
            g = epmc.get(u)
            if g.status_code == 200 and _image(g.content):
                data, source = g.content, u
                break
        if data:
            break
    if not data:
        return "the picture could not be fetched"
    small, width, height = resize(data)
    label = fig["label"] or "Figure"
    author = _first_author(x.text)
    year = str(paper.get("published", ""))[:4]
    names_l = {"cc-by": "CC BY", "cc0": "CC0"}[licence]
    credit = f'{label} from {author + " et al., " if author else ""}"{paper.get("title", "")}", {paper.get("journal", "")}{" (" + year + ")" if year else ""}, {names_l}.'
    alt = f"{label} of the reviewed paper: {fig['title'] or paper.get('title', '')}"
    credit, alt = EMAIL.sub("", credit)[:600], EMAIL.sub("", alt)[:600]
    r = http.post("/api/mac/figure", headers={"Authorization": f"Bearer {token}"}, json={
        "report": rid, "mime": "image/jpeg", "data": base64.b64encode(small).decode(), "width": width, "height": height,
        "alt": alt, "label": label, "credit": credit, "licence": licence, "source_url": source})
    if r.status_code == 409:
        return ""
    if r.status_code != 200:
        msg = (r.json().get("error") or {}).get("message", "") if r.headers.get("content-type", "").startswith("application/json") else ""
        return f"refused ({r.status_code}) {msg}".rstrip()
    return ""
