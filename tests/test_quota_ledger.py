"""The GitHub quota the two harvesters share (net.QuotaLedger) and the AI harvester's slower pace.
No test reaches GitHub: the HTTP layer is replaced."""
import json

import httpx

from oscr import cli, net

H = "https://api.github.com/repos/a/b"


class Answers:
    """Stands in for httpx.Client: answers with the quota headers given, and counts."""

    def __init__(self, remaining: int, reset: float, resource: str = "core"):
        self.remaining, self.reset, self.resource, self.calls = remaining, reset, resource, 0

    def request(self, method, url, params=None, headers=None):
        self.calls += 1
        return httpx.Response(200, text="{}", request=httpx.Request(method, url), headers={
            "x-ratelimit-remaining": str(self.remaining), "x-ratelimit-reset": str(int(self.reset)),
            "x-ratelimit-resource": self.resource})

    def close(self):
        pass


def client(tmp_path, reserve=0, answers=None, **kw):
    c = net.Client(ledger=net.QuotaLedger(tmp_path / "quota.json", reserve), **kw)
    c._http = answers
    return c


def test_every_github_answer_writes_the_shared_counter(tmp_path, monkeypatch):
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    reset = net.time.time() + 1800
    c = client(tmp_path, answers=Answers(4321, reset))
    assert c.get(H).ok
    d = json.loads((tmp_path / "quota.json").read_text())
    assert d["remaining"] == 4321 and d["reset"] == int(reset)


def test_the_search_quota_is_not_the_core_one(tmp_path, monkeypatch):
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    c = client(tmp_path, answers=Answers(5, net.time.time() + 60, resource="search"))
    c.get("https://api.github.com/search/repositories", params={"q": "x"})
    assert not (tmp_path / "quota.json").exists()


def test_the_ai_harvester_leaves_the_reserve_to_the_other_one(tmp_path, monkeypatch):
    slept = []
    monkeypatch.setattr(net.time, "sleep", lambda s: slept.append(s))
    reset = net.time.time() + 600
    # The neuroscience harvester saw 2,900 left: under the AI harvester's reserve of 3,000.
    (tmp_path / "quota.json").write_text(json.dumps({"remaining": 2900, "reset": reset, "seen_at": net.time.time()}))
    answers = Answers(2899, reset)
    c = client(tmp_path, reserve=3000, answers=answers)
    # An impatient caller is told "spent" without a request; a patient one waits for the reset.
    r = c.get(H, patient=False)
    assert r.status == 429 and r.headers["x-ratelimit-remaining"] == "0" and answers.calls == 0
    c.get(H)
    assert answers.calls == 1 and any(590 <= s <= 602 for s in slept)


def test_above_the_reserve_and_after_the_reset_nothing_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    ledger = net.QuotaLedger(tmp_path / "quota.json", 3000)
    ledger.note({"x-ratelimit-remaining": "3500", "x-ratelimit-reset": str(int(net.time.time() + 600))})
    assert ledger.wait_s() == 0
    ledger.note({"x-ratelimit-remaining": "10", "x-ratelimit-reset": str(int(net.time.time() - 5))})
    assert ledger.wait_s() == 0
    # Without a reserve (the neuroscience harvester), the ledger only writes.
    assert net.QuotaLedger(tmp_path / "quota.json", 0).wait_s() == 0


def test_the_newest_counter_wins_between_the_two_processes(tmp_path):
    a = net.QuotaLedger(tmp_path / "quota.json", 3000)
    b = net.QuotaLedger(tmp_path / "quota.json", 0)
    reset = net.time.time() + 900
    a.note({"x-ratelimit-remaining": "4000", "x-ratelimit-reset": str(int(reset))}, now=100.0)
    b.note({"x-ratelimit-remaining": "2500", "x-ratelimit-reset": str(int(reset))}, now=200.0)
    assert a.wait_s() > 0 and a.remaining == 2500


def test_the_ai_harvester_asks_github_more_slowly(tmp_path, monkeypatch):
    slept = []
    monkeypatch.setattr(net.time, "sleep", lambda s: slept.append(s))
    c = client(tmp_path, answers=Answers(4000, net.time.time() + 600), github_interval=2.5)
    c.get(H)
    c.get(H)
    assert slept and max(slept) > 2.0


def test_the_command_line_gives_each_harvester_its_pace(monkeypatch):
    class A:
        command = "arxiv"
    pace = cli._github_pace(A(), {})
    assert pace["github_interval"] == 2.5 and pace["ledger"].reserve == 3000
    assert pace["ledger"].path == cli.SETTINGS.parent / "github-quota.json"
    A.command = "watch"
    pace = cli._github_pace(A(), {"OSCR_GITHUB_LEDGER": "/x/q.json"})
    assert "github_interval" not in pace and pace["ledger"].reserve == 0 and str(pace["ledger"].path) == "/x/q.json"
    monkeypatch.setenv("OSCR_CS_GITHUB_RESERVE", "1000")
    A.command = "arxiv"
    assert cli._github_pace(A(), {})["ledger"].reserve == 1000


class ETagged:
    """GitHub with ETags: 200 with the tag the first time, 304 when the tag sent matches."""

    def __init__(self):
        self.sent: list[dict] = []

    def request(self, method, url, params=None, headers=None):
        self.sent.append(dict(headers or {}))
        if (headers or {}).get("If-None-Match") == '"v1"':
            return httpx.Response(304, request=httpx.Request(method, url), headers={"etag": '"v1"'})
        return httpx.Response(200, text='{"name": "b"}', request=httpx.Request(method, url), headers={"etag": '"v1"'})

    def close(self):
        pass


def test_a_copy_past_its_time_is_asked_again_by_its_etag(tmp_path, monkeypatch):
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    c = net.Client(net.Cache(tmp_path / "cache"))
    c._http = ETagged()
    assert c.get(H, ttl_s=3600).json() == {"name": "b"}
    assert c.get(H, ttl_s=3600).from_cache and len(c._http.sent) == 1
    # A day later the copy is past its time: asked again with its ETag, GitHub says 304 (free of
    # quota), and the copy answers.
    later = net.time.time() + 86400
    monkeypatch.setattr(net.time, "time", lambda: later)
    r = c.get(H, ttl_s=3600)
    assert r.json() == {"name": "b"} and c._http.sent[-1]["If-None-Match"] == '"v1"'
    # And it is fresh again.
    assert c.get(H, ttl_s=3600).from_cache and len(c._http.sent) == 2
