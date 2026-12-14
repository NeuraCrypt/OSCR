"""OSCR Journals: the Zenodo DOI of each level-2 report (oscr/journalsdoi.py). Fakes only: no network."""
from __future__ import annotations

import json

import httpx

from oscr import journalsdoi, zenodo

REPORT2 = {"id": "OSCR-CR-2026-0001", "name": "OSCR Journals", "level": 2, "level_name": "Code peer reviewed", "score": 80,
           "agreement": 75, "summary": "Checked.", "published_at": 1797228332, "zenodo_doi": "",
           "paper": {"doi": "10.1/x", "title": "A paper"}, "editor": {"name": "Yann Bellec", "orcid": "0000-0002-1825-0097"},
           "reviews": [{"name": "Ada Lovelace", "orcid": "0000-0002-1694-233X"}, {"name": "Doe, Jane", "orcid": "bad"}],
           "facts": []}
REPORT1 = dict(REPORT2, id="OSCR-CR-2026-0002", level=1, level_name="Machine-checked", reviews=[])


def journals(written: list):
    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/reports":
            return httpx.Response(200, json={"page": 1, "total": 2, "reports": [{"id": REPORT2["id"]}, {"id": REPORT1["id"]}]})
        if req.url.path == "/api/mac/zenodo":
            written.append((req.headers["Authorization"], json.loads(req.content)))
            return httpx.Response(200, json={"ok": True})
        rid = req.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, json=REPORT2 if rid == REPORT2["id"] else REPORT1)
    return httpx.Client(base_url="https://j.test", transport=httpx.MockTransport(handle))


def zenodo_fake(seen: list):
    def handle(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, req.url.path, req.content))
        if req.url.path == "/api/records":
            return httpx.Response(201, json={"id": "r1"})
        if req.url.path.endswith("/actions/publish"):
            return httpx.Response(202, json={"id": "r1", "pids": {"doi": {"identifier": "10.5281/zenodo.9"}}})
        return httpx.Response(200, json={})
    return httpx.MockTransport(handle)


def test_only_level_2_gets_a_doi_and_only_a_real_one_goes_back(tmp_path, monkeypatch):
    monkeypatch.setattr(zenodo, "INTERVAL_S", 0)
    seen, written = [], []
    state = tmp_path / "dois.json"
    inv = zenodo.Invenio("sandbox", api_token="t", transport=zenodo_fake(seen))
    t = journalsdoi.deposit("https://j.test", inv, state=state, http=journals(written), token="m" * 40, report=lambda m: None)
    assert t == {"reports": 2, "level_1": 1, "already": 0, "deposited": 1, "written_back": 0}
    assert written == [], "a sandbox DOI never reaches the public report"
    record = json.loads(next(c for m, p, c in seen if p == "/api/records"))
    md = record["metadata"]
    assert md["resource_type"] == {"id": "publication-peerreview"}
    assert md["related_identifiers"][0]["relation_type"] == {"id": "reviews"} and md["related_identifiers"][0]["identifier"] == "10.1/x"
    ada, jane = (c["person_or_org"] for c in md["creators"])
    assert ada["family_name"] == "Lovelace" and ada["identifiers"] == [{"scheme": "orcid", "identifier": "0000-0002-1694-233X"}]
    assert jane["family_name"] == "Doe" and "identifiers" not in jane
    assert md["contributors"][0]["role"] == {"id": "editor"}
    # Run again: nothing new.
    t = journalsdoi.deposit("https://j.test", inv, state=state, http=journals(written), token="m" * 40, report=lambda m: None)
    assert t["deposited"] == 0 and t["already"] == 1
    # The real Zenodo: the DOI is written back with the Mac's token.
    real = zenodo.Invenio("zenodo", api_token="t", transport=zenodo_fake(seen))
    t = journalsdoi.deposit("https://j.test", real, state=state, http=journals(written), token="m" * 40, report=lambda m: None)
    assert t["written_back"] == 1
    assert written == [("Bearer " + "m" * 40, {"report": "OSCR-CR-2026-0001", "doi": "10.5281/zenodo.9"})]


def test_upload_sends_each_dossier_with_the_mac_token_and_keeps_the_key_file_home(tmp_path):
    sent = []

    def handle(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/api/mac/dossier"
        body = json.loads(req.content)
        sent.append((req.headers["Authorization"], body["dossier"]["paper"]["doi"]))
        if body["dossier"]["paper"]["doi"] == "10.1/open":
            return httpx.Response(409, json={"error": {"code": "open", "message": "This paper already has an open dossier (1)."}})
        return httpx.Response(200, json={"ok": True, "id": len(sent)})

    files = []
    for name, doi in (("a.json", "10.1/a"), ("b.json", "10.1/open")):
        p = tmp_path / name
        p.write_text(json.dumps({"format": "oscr-journals-dossier-2", "paper": {"doi": doi}}))
        files.append(p)
    key = tmp_path / "a.key.json"
    key.write_text("{}")
    http = httpx.Client(base_url="https://j.test", transport=httpx.MockTransport(handle))
    said = []
    counts = journalsdoi.upload("https://j.test", [*files, key], http=http, token="k" * 48, report=said.append)
    assert counts == {"kept": 1, "open": 1, "refused": 0}
    assert sent == [("Bearer " + "k" * 48, "10.1/a"), ("Bearer " + "k" * 48, "10.1/open")]
    assert any("key file stays" in s for s in said)
