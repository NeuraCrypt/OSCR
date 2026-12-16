"""OSCR Journals: the figure of a report's paper (oscr/journalsfigure.py). Fakes only: no network."""
from __future__ import annotations

import base64
import json

import httpx

from oscr import journalsfigure as jf

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 300
XML = """<article xmlns:xlink="http://www.w3.org/1999/xlink"><front><article-meta>
<contrib-group><contrib contrib-type="author"><name><surname>Lovelace</surname><given-names>Ada</given-names></name>
<email>ada@lab.org</email></contrib></contrib-group>
<permissions><license xlink:href="https://creativecommons.org/licenses/by/4.0/"><license-p>CC BY 4.0</license-p></license></permissions>
</article-meta></front><body><fig id="f1"><label>Figure 1</label><caption><title>Evoked responses of the two groups.</title></caption>
<graphic xlink:href="paper-fig1"/></fig></body></article>"""
REPORT = {"id": "OSCR-CR-2027-0001", "figure": None,
          "paper": {"doi": "10.1/x", "title": "A paper", "journal": "J Neurosci", "published": "2026-03-01", "licence": "cc by"}}


def journals(sent: list, report: dict):
    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/reports":
            return httpx.Response(200, json={"page": 1, "total": 1, "reports": [{"id": report["id"]}]})
        if req.url.path == "/api/mac/figure":
            sent.append((req.headers["Authorization"], json.loads(req.content)))
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(200, json=report)
    return httpx.Client(base_url="https://j.test", transport=httpx.MockTransport(handle))


def epmc(xml: str = XML, seen: list | None = None):
    def handle(req: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(req.url))
        if req.url.path.endswith("/search"):
            return httpx.Response(200, json={"resultList": {"result": [{"pmcid": "PMC123"}]}})
        if req.url.path.endswith("/fullTextXML"):
            return httpx.Response(200, text=xml)
        if req.url.host == "europepmc.org" and req.url.path.endswith("/bin/paper-fig1.jpg"):
            return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handle))


def test_only_cc_by_or_cc0_lets_a_figure_be_shown():
    for ok in ["CC BY 4.0", "cc-by", "cc by", "https://creativecommons.org/licenses/by/4.0/", "Creative Commons Attribution 4.0 International"]:
        assert jf.figure_licence(ok) == "cc-by", ok
    for ok in ["CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/"]:
        assert jf.figure_licence(ok) == "cc0", ok
    for no in ["CC BY-NC 4.0", "CC BY-ND 4.0", "CC BY-SA 4.0", "cc-by-nc-nd", "https://creativecommons.org/licenses/by-nc/4.0/", "All rights reserved", "", None]:
        assert jf.figure_licence(no) is None, no


def test_the_first_figure_is_sent_with_its_credit_and_no_address(tmp_path):
    sent: list = []
    tally = jf.figures("https://j.test", http=journals(sent, REPORT), epmc=epmc(), token="t" * 48,
                       resize=lambda b: (b, 1200, 800), state=tmp_path / "s.json", report=lambda _: None)
    assert tally == {"sent": 1, "skipped": 0, "failed": 0}
    auth, body = sent[0]
    assert auth == "Bearer " + "t" * 48
    assert body["report"] == REPORT["id"] and body["licence"] == "cc-by" and body["mime"] == "image/jpeg"
    assert base64.b64decode(body["data"]) == JPEG
    assert body["label"] == "Figure 1"
    assert body["credit"] == 'Figure 1 from Lovelace et al., "A paper", J Neurosci (2026), CC BY.'
    assert body["alt"] == "Figure 1 of the reviewed paper: Evoked responses of the two groups."
    assert body["source_url"] == "https://europepmc.org/articles/PMC123/bin/paper-fig1.jpg"
    assert "@" not in json.dumps(body)


def test_a_figure_is_never_sent_for_an_nc_article_or_a_report_that_has_one(tmp_path):
    sent: list = []
    nc = XML.replace("licenses/by/4.0/", "licenses/by-nc/4.0/").replace("CC BY 4.0", "CC BY-NC 4.0")
    tally = jf.figures("https://j.test", http=journals(sent, REPORT), epmc=epmc(nc), token="t" * 48,
                       resize=lambda b: (b, 10, 10), state=tmp_path / "s.json", report=lambda _: None)
    assert tally["failed"] == 1 and not sent
    # Tried less than 7 days ago: not asked again.
    seen: list = []
    tally = jf.figures("https://j.test", http=journals(sent, REPORT), epmc=epmc(nc, seen), token="t" * 48,
                       resize=lambda b: (b, 10, 10), state=tmp_path / "s.json", report=lambda _: None)
    assert tally["skipped"] == 1 and not seen
    has = dict(REPORT, figure={"url": "/figures/x"})
    closed = dict(REPORT, paper=dict(REPORT["paper"], licence="cc by-nd"))
    for r in (has, closed):
        tally = jf.figures("https://j.test", http=journals(sent, r), epmc=epmc(seen=seen), token="t" * 48,
                           resize=lambda b: (b, 10, 10), state=tmp_path / "other.json", report=lambda _: None)
        assert tally["skipped"] == 1
    assert not sent and not seen
