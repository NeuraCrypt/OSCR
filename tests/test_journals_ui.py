"""OSCR Journals' interface, locked by the owner on 2026-12-14 (journals/README.md, rules J-1 to J-6).

Each test holds one rule; a change that breaks one needs the owner's word first.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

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
    for component in ("eds-c-header", "eds-c-hero-basic", "eds-c-card-with-metadata", "eds-c-status-message",
                      "eds-c-footer"):
        assert f"'{component}'" in build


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
    # One request at most: the dossier named in the address, from this site only.
    assert js.count("fetch(") == 1 and "url.origin !== location.origin" in js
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
