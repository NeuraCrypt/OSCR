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
