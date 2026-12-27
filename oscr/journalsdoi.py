"""OSCR Journals: a Zenodo DOI for each published code peer review report (level 2).

`oscr journals deposit --url https://<the journals' address>` reads the journals' public reports, deposits
each level-2 report that has no DOI yet on Zenodo, then writes the DOI back to the journals.

**The rules.**
- Only a level-2 report gets a DOI: two people reviewed it and an editor signed it. A level-1 report (machine
  checked) never does, like any record the machine made alone (CLAUDE.md, DOIs and Zenodo).
- The record holds the report as the journals published it (`report.json`): no paper text beyond what the
  report already shows (sentences only under an open licence), no code. Relation `Reviews` points to the
  paper's DOI. Creators: the reviewers, with their ORCID iDs; the editor is a contributor.
- The Zenodo sandbox by default (`--instance zenodo` for the real one). A sandbox DOI stays on this Mac
  (data/review/journals-dois.json): it never goes back to the public report. Only a real DOI is written back.
- The write-back carries the token of the keychain service `org.oscr.journals-mac` (or
  `OSCR_JOURNALS_MAC_TOKEN`); the journals' Worker holds the same one as its secret MAC_TOKEN. Never in a file
  of the repository.
"""
from __future__ import annotations

import html
import json
import os
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx

from . import zenodo
from .net import USER_AGENT

KEYCHAIN = "org.oscr.journals-mac"
REPORT_FILE = "report.json"
STATE = Path("data/review/journals-dois.json")


def mac_token() -> str:
    if os.environ.get("OSCR_JOURNALS_MAC_TOKEN", "").strip():
        return os.environ["OSCR_JOURNALS_MAC_TOKEN"].strip()
    try:
        r = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN, "-w"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def reports(http: httpx.Client) -> Iterator[dict[str, Any]]:
    """Every published report, as the journals serve it (the list, then each report in full)."""
    page = 1
    while True:
        r = http.get("/api/reports", params={"page": page})
        r.raise_for_status()
        data = r.json()
        for row in data["reports"]:
            one = http.get(f"/api/reports/{row['id']}")
            one.raise_for_status()
            yield one.json()
        if page * 50 >= data["total"] or not data["reports"]:
            return
        page += 1


def _person(name: str, orcid: str) -> dict[str, Any]:
    if ", " in name:
        family, given = name.split(", ", 1)
    else:
        given, _, family = name.strip().rpartition(" ")
    p: dict[str, Any] = {"type": "personal", "family_name": family or name, "given_name": given}
    if zenodo.orcid_is_valid(orcid):
        p["identifiers"] = [{"scheme": "orcid", "identifier": orcid}]
    return p


def payload(report: dict[str, Any]) -> dict[str, Any]:
    """The Zenodo record (InvenioRDM format) of one report."""
    paper = report["paper"]
    summary = html.escape(report.get("summary", ""))
    description = (
        f"<p>Code peer review report {html.escape(report['id'])} by {html.escape(report['name'])}, on the link between "
        f"the paper <em>{html.escape(paper.get('title') or paper['doi'])}</em> (doi:{html.escape(paper['doi'])}) and its code.</p>"
        f"<p>Level {report['level']}, {html.escape(report['level_name'].lower())}. "
        + (f"Score {report['score']} / 100. " if report.get("score") is not None else "")
        + (f"The reviewers gave the same answer to {report['agreement']} % of the questions both could judge. " if report.get("agreement") is not None else "")
        + f"</p><p>The editor's summary: {summary}</p>"
        f"<p>The record holds the report as published (<code>{REPORT_FILE}</code>): the machine's facts, the authors' "
        "answers and the signed reviews. It holds no code.</p>")
    return {
        "access": {"record": "public", "files": "public"},
        "files": {"enabled": True},
        "metadata": {
            "resource_type": {"id": "publication-peerreview"},
            "title": f"Code peer review report {report['id']}: {paper.get('title') or paper['doi']}"[:250],
            "publication_date": time.strftime("%Y-%m-%d", time.gmtime(report["published_at"])),
            "creators": [{"person_or_org": _person(r["name"], r["orcid"])} for r in report["reviews"]],
            "contributors": [{"person_or_org": _person(report["editor"]["name"], report["editor"]["orcid"]), "role": {"id": "editor"}}],
            "description": description,
            "publisher": "Zenodo",
            "rights": [{"id": "cc-by-4.0"}],
            "subjects": [{"subject": s} for s in ("code peer review", "research software", "reproducibility", "neuroscience")],
            "related_identifiers": [{"identifier": paper["doi"], "scheme": "doi", "relation_type": {"id": "reviews"},
                                     "resource_type": {"id": "publication-article"}}],
        },
    }


def deposit(url: str, inv: zenodo.Invenio, *, community: str = "", dry_run: bool = False, state: Path = STATE,
            http: httpx.Client | None = None, token: str | None = None, report: Callable[[str], None] = print) -> dict[str, int]:
    own = http is None
    http = http or httpx.Client(base_url=url.rstrip("/"), headers={"User-Agent": USER_AGENT}, timeout=60)
    done: dict[str, str] = json.loads(state.read_text()) if state.exists() else {}
    tally = {"reports": 0, "level_1": 0, "already": 0, "deposited": 0, "written_back": 0}
    try:
        for r in reports(http):
            tally["reports"] += 1
            if r["level"] != 2:
                tally["level_1"] += 1
                continue
            key = f"{inv.instance}:{r['id']}"
            if r.get("zenodo_doi") or key in done:
                tally["already"] += 1
                continue
            content = payload(r)
            report(f"{r['id']}: new record on {inv.base}, {len(r['reviews'])} reviewers")
            if dry_run:
                continue
            inv.require_token()
            draft = inv.draft(content)
            inv.upload(draft["id"], REPORT_FILE, json.dumps(r, ensure_ascii=False, indent=1).encode())
            c = inv.community(community) if community else None
            published = inv.publish_in(draft["id"], c["id"], f"Report {r['id']}") if c else inv.publish(draft["id"])
            doi = ((published.get("pids") or {}).get("doi") or {}).get("identifier", "")
            done[key] = doi
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text(json.dumps(done, indent=1))
            tally["deposited"] += 1
            report(f"{r['id']}: doi:{doi}")
            if inv.instance == "zenodo" and doi:
                secret = token if token is not None else mac_token()
                if not secret:
                    report("no token in the keychain (org.oscr.journals-mac): the DOI is kept here, not written back")
                    continue
                w = http.post("/api/mac/zenodo", json={"report": r["id"], "doi": doi}, headers={"Authorization": f"Bearer {secret}"})
                if w.status_code == 200:
                    tally["written_back"] += 1
                else:
                    report(f"{r['id']}: the journals refused the DOI ({w.status_code})")
    finally:
        if own:
            http.close()
    return tally


def upload(url: str, paths: list[Path | str], *, reviewers_first: bool = False, training: bool = False,
           http: httpx.Client | None = None, token: str | None = None,
           report: Callable[[str], None] = print) -> dict[str, int]:
    """Sends review dossiers (`oscr findings dossier` files, never their key file) to the journals' Worker
    with the Mac's token (POST /api/mac/dossier). The Worker checks each one like the editor's upload and
    keeps one open dossier a paper. ``reviewers_first``: the dossier opens for review at once (the registry's papers,
    `oscr journals pick`); ``training``: a training dossier, never published. Returns how many were kept, refused and already open."""
    token = mac_token() if token is None else token
    if not token:
        raise SystemExit(f"no Mac token: the keychain item {KEYCHAIN} is missing (tools/setup_journals.sh makes it)")
    http = http or httpx.Client(base_url=url.rstrip("/"), headers={"User-Agent": USER_AGENT}, timeout=60)
    counts = {"kept": 0, "open": 0, "refused": 0}
    mode = {"route": "training" if training else "registry"} if training or reviewers_first else {}
    for path in paths:
        path = Path(path)
        if path.name.endswith(".key.json"):
            report(f"{path}: the key file stays on the Mac")
            continue
        r = http.post("/api/mac/dossier", json={"dossier": json.loads(path.read_text())} | mode,
                      headers={"Authorization": f"Bearer {token}"})
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code == 200:
            counts["kept"] += 1
            report(f"{path}: dossier {body.get('id')}")
        elif r.status_code == 409:
            counts["open"] += 1
            report(f"{path}: {(body.get('error') or {}).get('message', 'already open')}")
        else:
            counts["refused"] += 1
            report(f"{path}: refused ({r.status_code}) {(body.get('error') or {}).get('message', '')}".rstrip())
    return counts
