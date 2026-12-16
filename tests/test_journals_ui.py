"""OSCR Journals' interface, locked by the owner on 2026-12-14 (journals/README.md, rules J-1 to J-6).

Each test holds one rule; a change that breaks one needs the owner's word first.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "journals" / "ui"
SOURCES = ("build.js", "theme.scss", "config.json", "package.json")


def _text(name: str) -> str:
    return (UI / name).read_text(encoding="utf-8")


def test_j1_the_name_is_written_once():
    assert json.loads(_text("config.json"))["name"] == "OSCR Journals"
    for name in ("build.js", "theme.scss"):
        assert "OSCR Journals" not in _text(name), f"{name} must read the name from config.json"
    assert "CONFIG.name" in _text("build.js")


def test_j2_elements_and_the_tools_are_pinned_exactly():
    deps = json.loads(_text("package.json"))["dependencies"]
    assert deps["@springernature/elements"] == "0.0.1-alpha.24"
    for name, version in deps.items():
        assert re.fullmatch(r"\d+\.\d+\.\d+(?:-[\w.]+)?", version), f"{name} {version}: an exact version only"
    lock = json.loads(_text("package-lock.json"))
    assert lock["packages"]["node_modules/@springernature/elements"]["version"] == "0.0.1-alpha.24"


def test_j3_the_components_are_elements_own_templates():
    build = _text("build.js")
    assert "registerPartial" in build and "@springernature/elements" in build
    for component in ("eds-c-hero-basic", "eds-c-card-with-metadata", "eds-c-status-message", "eds-c-footer"):
        assert f"'{component}'" in build
    # The masthead is the journal's own (J-3): Elements' header has no four-group journal menu.
    site = _text("site.js")
    assert "j-masthead" in site and "j-nav" in site and "eds-c-hero-basic" in site and "breadcrumbs:" in site


def test_j4_one_stylesheet():
    files = [p for p in UI.rglob("*") if "node_modules" not in p.parts and "dist" not in p.parts and p.is_file()]
    styles = [p.name for p in files if p.suffix in (".css", ".scss", ".sass", ".less")]
    assert styles == ["theme.scss"]
    assert "<style" not in _text("build.js")


def test_j5_oscr_identity_not_nature():
    theme, build, config = _text("theme.scss"), _text("build.js"), json.loads(_text("config.json"))
    assert "--brand-color-default: #073f8c" in theme
    assert config["logo"].endswith("website/public/brand/logo-wordmark.png")
    assert (UI / config["logo"]).resolve().exists()
    for text in (theme, build):
        assert not re.search(r"logo-(?:springer|nature|sn)", text, re.I)
    footer_fix = "/&copy; (\\d{4}) Springer Nature/, '&copy; $1 Open Scientific Code Registry'"
    assert footer_fix in build  # Elements' footer copyright is replaced by OSCR's
    assert "Springer Nature" not in build.replace("Springer Nature's", "").replace(footer_fix, "")


def test_j6_open_fonts_only():
    for name in SOURCES:
        assert "harding" not in _text(name).lower(), f"{name} names Harding, a paid font"
    fonts = re.findall(r"font-family:\s*'([^']+)'", _text("theme.scss"))
    assert set(fonts) <= {"Lora", "Source Sans Pro"}
    copied = re.search(r"const FONTS = \[(.*?)\];", _text("build.js"), re.S).group(1)
    assert all(f.startswith(("Lora-", "SourceSansPro-")) for f in re.findall(r"'([^']+)'", copied))


# ------------------------------------------------------------------- phase 3: the structured review page


def test_the_review_page_uses_elements_form_components():
    build = _text("build.js")
    for component in ("eds-c-fieldset", "eds-c-radio", "eds-c-textarea", "eds-c-checkbox", "eds-c-error-message",
                      "eds-c-button"):
        assert f"'{component}'" in build
    theme = _text("theme.scss")
    for component in ("eds-c-form", "eds-c-fieldset", "eds-c-radio", "eds-c-checkbox"):
        assert f"components/{component}/index" in theme


def test_the_review_script_writes_text_never_markup():
    js = _text("review.js")
    assert "innerHTML" not in js and "outerHTML" not in js and "insertAdjacentHTML" not in js
    assert "eval(" not in js and "new Function" not in js
    # Offline, one request at most: the dossier named in the address, from this site only. Online, the journals'
    # own API, through app.js (which sends the session's CSRF token).
    assert js.count("fetch(") == 1 and "url.origin !== location.origin" in js
    assert "J.api('/api/review/'" in js
    # No browser dialog (the page asks twice on itself before erasing).
    assert not re.search(r"\b(?:alert|confirm|prompt)\(", js)


def test_the_human_judges_and_never_compares_numbers():
    # The owner's decision (2026-12-14): comparing a value of the paper with the code is the machine's work.
    js = _text("review.js")
    for kind in ("impact", "missing", "method", "reproducible"):
        assert f"{kind}:" in js or f"'{kind}'" in js
    assert "Does the code do what the paper says" not in js + _text("build.js") + _text("demo-dossier.json")
    # Every fact of the machine can be marked wrong, with a reason; every answer needs a written justification.
    assert "flag-template" in js and "machine_wrong" in js
    assert "justification_min_words" in js and "words(text) < min" in js


def test_the_example_dossier_is_marked_as_invented():
    d = json.loads(_text("demo-dossier.json"))
    assert d["format"] == "oscr-journals-dossier-2" and d["demo"] is True
    assert "(example)" in d["paper"]["title"] and d["paper"]["doi"].startswith("10.0000/")
    assert all(set(f) >= {"id", "setting", "status", "paper", "code"} for f in d["facts"])
    assert all(set(c) >= {"id", "type", "question", "options", "weight"} for c in d["cards"])
    assert all("finding" not in f for f in d["facts"])
    assert "id=\"demo-banner\"" in _text("build.js")


def test_the_page_score_is_the_python_score():
    # review.js score() and oscr/dossier.py score() must give the same number for the same answers.
    from oscr import dossier
    d = json.loads(_text("demo-dossier.json"))
    answers = {"c01": "detail", "c02": "nothing", "c03": "cannot_tell", "c04": "no"}
    assert dossier.score(d, answers)["score"] == 65  # 3 matches + 0.5 + 3 = 6.5 points, of 3 + 1 + 3 + 3 = 10
    js = _text("review.js")
    assert "f.status === 'match'" in js and "earned += w * o.points" in js and "Math.round(100 * earned / possible)" in js


# ------------------------------------------------------------------- the online journals (journals/worker)

SCRIPTS = ("app.js", "review.js", "reviewpdf.js", "public.js", "account.js", "apply.js", "author.js", "editor.js", "submit.js",
           "nav.js", "photo.js", "editor-photos.js", "contact.js", "editor-messages.js")


def test_every_page_script_writes_text_never_markup():
    for name in SCRIPTS:
        js = _text(name)
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
            assert bad not in js, f"{name}: {bad}"
        assert not re.search(r"\b(?:alert|confirm|prompt)\(", js), f"{name}: a browser dialog"
    # Only app.js talks to the network (and review.js for an offline dossier of this site).
    for name in SCRIPTS:
        if name not in ("app.js", "review.js"):
            assert "fetch(" not in _text(name), f"{name} calls the network itself"
    app = _text("app.js")
    assert "X-CSRF-Token" in app and "credentials: 'same-origin'" in app


def test_every_page_script_is_copied_and_every_page_link_exists():
    build = _text("build.js")
    copied = re.search(r"for \(const js of \[(.*?)\]\)", build).group(1)
    assert set(re.findall(r"'([\w-]+\.js)'", copied)) == set(SCRIPTS)
    pages = set(re.findall(r"write\('([\w-]+\.html)'", build))
    assert {"index.html", "reports.html", "team.html", "account.html", "apply.html", "author.html",
            "editor.html", "review.html", "privacy.html", "404.html", "example-report.html"} <= pages
    assert "report.html" not in pages, "a report has its own address, /reports/<id>/ (reportpage.ts)"
    links = set(re.findall(r"(?:url: |href=\\?[\"'])'?/([\w-]+\.html)", build))
    for name in SCRIPTS:
        links |= set(re.findall(r"'/([\w-]+\.html)", _text(name)))
    assert links and links <= pages, f"links to pages that are never built: {links - pages}"
    # No link left to nowhere in the header and the footer.
    assert "url: '#'" not in build


def test_no_inline_script_or_style_the_policy_would_refuse():
    build = _text("build.js")
    assert "<script>" not in build and "style=\"" not in build.replace('style="">', "")
    # The only inline script element is the example dossier, as data (never run).
    assert build.count("<script type=") == 1 and 'type="application/json" id="demo-dossier"' in build


def test_the_public_standard_says_what_the_code_does():
    # The standard page takes its questions from the example dossier: they must be oscr/dossier.py's own.
    from oscr import dossier
    d = json.loads(_text("demo-dossier.json"))
    for card in d["cards"]:
        c = dossier.CARDS[card["type"]]
        assert card["question"] == c["question"] and card["weight"] == c["weight"]
        assert [(o["value"], o["label"], o["points"]) for o in card["options"]] == [tuple(o) for o in c["options"]]
    listed = re.search(r"const SETTINGS = \[(.*?)\];", _text("build.js"), re.S).group(1)
    assert re.findall(r"'([^']+)'", listed) == list(dossier.SETTING.values())
    assert "write('standard.html'" in _text("build.js") and "write('certificate.html'" in _text("build.js")


# ---- The public site's fixed pages (journals/content/pages/*.md), plan of 2026-12-14, phase 1.
CONTENT = Path(__file__).resolve().parents[1] / "journals" / "content" / "pages"


def _pages():
    out = {}
    for f in sorted(CONTENT.glob("*.md")):
        text = f.read_text(encoding="utf-8")
        head, _, body = text.partition("\n---\n")
        meta = dict(line.split(": ", 1) for line in head.splitlines()[1:] if ": " in line)
        out[f.name] = (meta, body)
    return out


def test_every_fixed_page_has_its_front_matter_and_a_unique_path():
    pages = _pages()
    assert len(pages) >= 20
    paths = [m["path"] for m, _ in pages.values()]
    assert len(paths) == len(set(paths))
    for name, (meta, body) in pages.items():
        assert meta["path"].startswith("/") and meta["path"].endswith("/"), name
        assert meta.get("title") and meta.get("lede") and meta.get("draft") in ("yes", "no"), name
        assert len(body.split()) > 80, f"{name}: a page with almost no text"


def test_fixed_pages_carry_no_em_dash_no_address_and_nothing_invented():
    for name, (meta, body) in _pages().items():
        text = "\n".join(meta.values()) + body
        assert "\u2014" not in text, f"{name}: an em dash"
        assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text), f"{name}: an email address"
        # J-8: nothing the journal does not have (an ISSN, an impact factor, an index).
        assert not re.search(r"ISSN\s*\d", text), name
        assert not re.search(r"[Ii]mpact factor (?:of|is|:)\s*\d", text), name
        assert not re.search(r"[Ii]ndexed (?:in|by) (?:Scopus|Web of Science|PubMed|MEDLINE|DOAJ)", text), name


def test_fixed_pages_pass_the_style_signs_check():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    root = Path(__file__).resolve().parents[1]
    files = [str(f) for f in sorted(CONTENT.glob("*.md"))]
    run = subprocess.run([node, str(root / "website" / "scripts" / "style-signs.mjs"), *files], capture_output=True, text=True)
    assert run.returncode == 0 and "0 sign(s)" in run.stdout, run.stdout + run.stderr


def test_the_build_stops_on_a_link_to_a_page_never_built():
    build = _text("build.js")
    assert "links to files that were never built" in build and "process.exit(1)" in build


def test_j7_drawings_carry_their_words_and_no_outside_picture():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    out = subprocess.run([node, "-e", "const d=require('./journals/ui/drawings.js');"
                          "console.log(JSON.stringify([d.steps(), d.levels(), d.seal(false), d.seal(true)]))"],
                         capture_output=True, text=True, cwd=Path(__file__).resolve().parents[1], check=True)
    for svg in json.loads(out.stdout):
        assert 'role="img"' in svg and "<title" in svg, svg[:80]
        assert "style=" not in svg and "<script" not in svg and "href=" not in svg
    # Pictures come from the site itself only: no stock photo, no outside image (J-7).
    texts = [_text("build.js"), _text("site.js"), _text("public.js")] + [f.read_text() for f in CONTENT.glob("*.md")]
    for t in texts:
        assert not re.search(r"<img[^>]+src=\"https?://", t)
        assert not re.search(r"!\[[^\]]*\]\(https?://", t)
    worker = Path(__file__).resolve().parents[1] / "journals" / "worker" / "figures.ts"
    assert '"cc-by", "cc0"' in worker.read_text()


def test_public_site_is_whole_and_static_pages_carry_the_workers_policy():
    # Phase 7: every page of the plan is built, so no link waits for a later phase.
    site = (ROOT / "journals" / "ui" / "site.js").read_text(encoding="utf-8")
    assert re.search(r"const LATER = \[\];", site), "LATER must be empty once the public site is whole"
    # The static pages' _headers carry the same policy as the Worker's own answers.
    worker = (ROOT / "journals" / "worker" / "index.ts").read_text(encoding="utf-8")
    csp_worker = re.search(r'"Content-Security-Policy":\s*"([^"]+)"', worker).group(1)
    build = _text("build.js")
    csp_build = re.search(r'const CSP = "([^"]+)";', build).group(1)
    assert csp_build == csp_worker
    assert "_headers" in build and "! Content-Security-Policy" in build
