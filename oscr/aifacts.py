"""What the registry says of an AI paper's code beyond "found, alive, read" (phase 6 of the second
harvester, docs/AI_HARVESTER.md). One row per arXiv paper in `ai_fact` (migration 0015).

**Code promised, then delivered or not.** Many AI papers write "Code will be released", "Code and
models will be made publicly available upon acceptance", "coming soon". The sentence is found in the
paper's own text (its paragraphs, footnotes and abstract), then set beside what the harvest found:
- `delivered`: the paper's code repository is alive and holds scripts;
- `empty`: the repository answers but holds no script (often a README that says "coming soon");
- `dead`: the repository no longer answers;
- `missing`: no code repository at all.
A paper that promises nothing has an empty `promise`. The words are kept as evidence (200 characters
at most). A paper is never judged on a promise it did not write.

**Time to code.** The days between the paper's first arXiv version and the creation of its code
repository (GitHub's `created_at`), and between the first version and the repository's latest commit.
A negative number means the repository existed before the paper (it is kept: code written first is
normal). GitHub is asked once a repository (cached a week, under the shared quota, `net.QuotaLedger`).

**Reproducibility facts.** What a reader needs to run the code again, read from the repository's
file list and its stored texts (never run, never the archive during the day), eight yes-or-no facts
in the spirit of the ML reproducibility checklists (NeurIPS, ICML): an environment file, a run command
in the README, pretrained weights (a weights file or a link to them), instructions to get the data,
configuration files, a fixed random seed, tests, a license. `repro_score` counts them (0 to 8).

**Hugging Face.** The models and the datasets whose cards name the paper's arXiv id (the tag
`arxiv:<id>`, which Hugging Face adds when a card cites the paper): their count and the 20 most
downloaded names. Asked once every `RECHECK_DAYS`, since models appear months after the paper.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from datetime import date

from .net import Client

HF_API = "https://huggingface.co/api/"
RECHECK_DAYS = 30
TOP = 20

#: The words of a promise: a future release of the code. Each must also name code (CODE below).
PROMISE = re.compile(
    r"\b(?:will\s+(?:be\s+)?(?:(?:made\s+)?(?:publicly\s+|freely\s+|open(?:ly)?\s+)?(?:available|released|open[- ]?sourced"
    r"|public)|release|open[- ]?source|publish|share|make)"
    r"|(?:is|are)\s+(?:coming\s+soon|to\s+be\s+released)|coming\s+soon|to\s+be\s+released"
    r"|upon\s+(?:acceptance|publication)|after\s+(?:acceptance|publication|the\s+review)"
    r"|(?:is|are)\s+being\s+(?:prepared|cleaned)|plan\s+to\s+release)\b", re.I)
CODE = re.compile(r"\b(?:code|codes|codebase|source|implementation|repository|scripts?|software|toolkit|library"
                  r"|models?|weights|checkpoints)\b", re.I)
#: "the code of [3] will be ..." about another work, or a past fact: not a promise of the paper's own.
NOT_OURS = re.compile(r"\b(?:has\s+been|was|were|have\s+been)\s+(?:released|made\s+available|published)\b", re.I)


def _sentences(xml: str) -> list[str]:
    """The sentences of the paper's paragraphs, footnotes and abstract, in order."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    out: list[str] = []
    for tag in ("abstract", "p", "fn"):
        for e in root.iter(tag):
            text = re.sub(r"\s+", " ", "".join(e.itertext())).strip()
            out += [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z(\[])", text) if s]
    seen: set[str] = set()
    return [s for s in out if not (s in seen or seen.add(s))]


def promise(xml: str | None) -> str:
    """The first sentence where the paper promises its code, or ""."""
    for s in _sentences(xml or ""):
        if PROMISE.search(s) and CODE.search(s) and not NOT_OURS.search(s):
            return s[:200]
    return ""


def delivery(status: str) -> str:
    """What became of the promise, from the paper's harvest status (db.STATUSES)."""
    return {"code_verified": "delivered", "code_found": "delivered", "code_empty": "empty",
            "code_dead": "dead"}.get(status, "missing")


def _days(a: str, b: str) -> int | None:
    try:
        return (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days
    except ValueError:
        return None


def _code_repo(con: sqlite3.Connection, article_id: str) -> sqlite3.Row | None:
    """The paper's own code repository: the most confident `code` link, alive first."""
    return con.execute(
        "SELECT r.repo, r.host, r.state, r.created, r.commit_date FROM link l JOIN repository r ON r.repo = l.repo "
        "WHERE l.article_id = ? AND l.role = 'code' ORDER BY r.state = 'alive' DESC, l.confidence DESC, l.repo "
        "LIMIT 1", (article_id,)).fetchone()


def github_created(client: Client, repo: str) -> str:
    """A GitHub repository's creation day, or "" (not GitHub, gone, or the quota kept for the other
    harvester: `patient=False`)."""
    if not repo.startswith("github.com/"):
        return ""
    r = client.get(f"https://api.github.com/repos/{repo.removeprefix('github.com/')}", ttl_s=7 * 86400,
                   patient=False)
    if not r.ok:
        return ""
    try:
        return ((r.json() or {}).get("created_at") or "")[:10]
    except ValueError:
        return ""


def compute(con: sqlite3.Connection, client: Client | None, article_id: str, xml: str | None,
            now: float | None = None) -> dict:
    """The promise and the time to code of one paper, written to `ai_fact` (its Hugging Face columns
    are left as they are). `client` None: GitHub is not asked."""
    now = time.time() if now is None else now
    a = con.execute("SELECT a.status, x.created AS v1 FROM article a JOIN arxiv_record x ON x.article_id = a.id "
                    "WHERE a.id = ?", (article_id,)).fetchone()
    if a is None:
        return {}
    said = promise(xml)
    repo = _code_repo(con, article_id)
    created = (repo["created"] if repo else "") or ""
    if repo and not created and client is not None and repo["state"] == "alive":
        created = github_created(client, repo["repo"])
        if created:
            con.execute("UPDATE repository SET created = ? WHERE repo = ?", (created, repo["repo"]))
    fact = {"promise": said, "promise_state": delivery(a["status"] or "") if said else "",
            "v1_date": a["v1"] or "", "repo": repo["repo"] if repo else "", "repo_created": created,
            "days_to_code": _days(a["v1"] or "", created) if created else None,
            "last_commit": (repo["commit_date"] or "")[:10] if repo else "",
            "days_to_last_commit": _days(a["v1"] or "", repo["commit_date"] or "") if repo and repo["commit_date"] else None}
    repro = reproducibility(con, repo["repo"]) if repo and repo["state"] == "alive" else {}
    fact["repro"] = repro
    fact["repro_score"] = sum(repro.values()) if repro else None
    con.execute(
        "INSERT INTO ai_fact (article_id, promise, promise_state, v1_date, repo, repo_created, days_to_code, "
        "last_commit, days_to_last_commit, repro, repro_score, computed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(article_id) DO UPDATE "
        "SET promise = excluded.promise, promise_state = excluded.promise_state, v1_date = excluded.v1_date, "
        "repo = excluded.repo, repo_created = excluded.repo_created, days_to_code = excluded.days_to_code, "
        "last_commit = excluded.last_commit, days_to_last_commit = excluded.days_to_last_commit, "
        "repro = excluded.repro, repro_score = excluded.repro_score, computed_at = excluded.computed_at",
        (article_id, fact["promise"], fact["promise_state"], fact["v1_date"], fact["repo"], fact["repo_created"],
         fact["days_to_code"], fact["last_commit"], fact["days_to_last_commit"], json.dumps(fact["repro"]),
         fact["repro_score"], now))
    return fact


# --------------------------------------------------------------------------------------------
# Hugging Face
# --------------------------------------------------------------------------------------------

def hf_list(client: Client, kind: str, arxiv_id: str) -> tuple[int, list[str]] | None:
    """The `kind` ("models" or "datasets") whose card cites the paper: how many, and the TOP most
    downloaded ids. None when Hugging Face did not answer."""
    r = client.get(f"{HF_API}{kind}", params={"filter": f"arxiv:{arxiv_id}", "sort": "downloads",
                                              "direction": -1, "limit": 100}, ttl_s=RECHECK_DAYS * 86400)
    if not r.ok:
        return None
    try:
        items = r.json() or []
    except ValueError:
        return None
    ids = [i.get("id") or i.get("modelId") or "" for i in items if isinstance(i, dict)]
    ids = [i for i in ids if i]
    return len(ids), ids[:TOP]


def hf_due(con: sqlite3.Connection, limit: int, now: float | None = None) -> list[tuple[str, str]]:
    cutoff = (time.time() if now is None else now) - RECHECK_DAYS * 86400
    return [(r[0], r[1]) for r in con.execute(
        "SELECT x.article_id, x.arxiv_id FROM arxiv_record x LEFT JOIN ai_fact f ON f.article_id = x.article_id "
        "WHERE f.hf_checked_at IS NULL OR f.hf_checked_at < ? ORDER BY x.created DESC, x.article_id LIMIT ?",
        (cutoff, limit))]


def hf_pass(con: sqlite3.Connection, client: Client, *, limit: int = 500, deadline: float | None = None,
            report=print) -> dict[str, int]:
    """Ask Hugging Face about the papers that are due, the newest first (the ones people try now)."""
    counts = {"asked": 0, "with_models": 0, "with_datasets": 0}
    for article_id, arxiv_id in hf_due(con, limit):
        if deadline is not None and time.time() >= deadline:
            break
        models, datasets = hf_list(client, "models", arxiv_id), hf_list(client, "datasets", arxiv_id)
        if models is None or datasets is None:
            continue
        con.execute(
            "INSERT INTO ai_fact (article_id, hf_models, hf_model_names, hf_datasets, hf_dataset_names, hf_checked_at, "
            "computed_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT(article_id) DO UPDATE SET hf_models = excluded.hf_models, "
            "hf_model_names = excluded.hf_model_names, hf_datasets = excluded.hf_datasets, "
            "hf_dataset_names = excluded.hf_dataset_names, hf_checked_at = excluded.hf_checked_at",
            (article_id, models[0], json.dumps(models[1]), datasets[0], json.dumps(datasets[1]), time.time(), time.time()))
        con.commit()
        counts["asked"] += 1
        counts["with_models"] += bool(models[0])
        counts["with_datasets"] += bool(datasets[0])
    report(f"Hugging Face: {counts['asked']} papers asked, {counts['with_models']} with models, "
           f"{counts['with_datasets']} with datasets")
    return counts

# --------------------------------------------------------------------------------------------
# Reproducibility
# --------------------------------------------------------------------------------------------

REPRO_KEYS = ("environment", "run_command", "weights", "data_instructions", "configs", "seed", "tests", "license")

_ENV = re.compile(r"(?i)(^|/)(requirements[\w.-]*\.txt|environment[\w.-]*\.ya?ml|pyproject\.toml|setup\.py|setup\.cfg"
                  r"|Pipfile(\.lock)?|poetry\.lock|uv\.lock|conda[\w.-]*\.ya?ml|Dockerfile|docker-compose\.ya?ml"
                  r"|\.devcontainer/.*|Singularity|.*\.def|renv\.lock|DESCRIPTION|Project\.toml)$")
_WEIGHTS_FILE = re.compile(r"(?i)\.(pt|pth|ckpt|safetensors|h5|onnx|pkl|bin|npz)$")
_WEIGHTS_TEXT = re.compile(r"(?i)\b(pre-?trained|checkpoints?|weights)\b.{0,120}(https?://|huggingface\.co|hf\.co|download)"
                           r"|huggingface\.co/(?!datasets/|spaces/)[\w.-]+/[\w.-]+")
_RUN = re.compile(r"(?m)^\s*(?:\$\s*)?(?:python3?|torchrun|accelerate\s+launch|deepspeed|bash|sh|make|julia|Rscript"
                  r"|matlab|uv\s+run|poetry\s+run|python\s+-m)\s+\S+")
_DATA = re.compile(r"(?i)\b(download|prepare|preprocess)\w*\b.{0,80}\b(data(sets?)?|corpus|benchmark)\b"
                   r"|\b(data(sets?)?)\b.{0,40}\b(download|available at|can be (found|obtained))"
                   r"|huggingface\.co/datasets/")
_CONFIG = re.compile(r"(?i)(^|/)(configs?|conf|hparams|experiments)/[^/]+\.(ya?ml|json|toml|gin|py)$|\.(ya?ml|gin)$")
_SEED = re.compile(r"\b(?:manual_seed|set_seed|seed_everything|random\.seed|np\.random\.seed|PRNGKey|set\.seed|rng\(\s*\d)")
_TESTS = re.compile(r"(?i)(^|/)(tests?|testing)/|(^|/)test_[^/]+\.py$|_test\.py$|(^|/)conftest\.py$")
_LICENSE = re.compile(r"(?i)(^|/)(licen[cs]e|copying)(\.\w+)?$")


def reproducibility(con: sqlite3.Connection, repo: str) -> dict[str, bool]:
    """The eight facts of one repository (REPRO_KEYS), from its file list and the texts stored now."""
    r = con.execute("SELECT files, license FROM repository WHERE repo = ?", (repo,)).fetchone()
    if r is None:
        return {}
    try:
        files = json.loads(r["files"] or "[]")
    except ValueError:
        files = []
    files = [f for f in files if isinstance(f, str)]
    if con.execute("SELECT 1 FROM file WHERE repo = ? AND text IS NULL AND archived != '' LIMIT 1", (repo,)).fetchone():
        # Its texts are on the external disk, which is not read all day (oscr/cstransfer.py): the facts are
        # those found when they were here, for another paper of the same repository.
        known = con.execute("SELECT repro FROM ai_fact WHERE repo = ? AND repro != '{}' ORDER BY computed_at DESC LIMIT 1",
                            (repo,)).fetchone()
        if known:
            return json.loads(known["repro"])
    texts = con.execute("SELECT path, text FROM file WHERE repo = ? AND text IS NOT NULL", (repo,)).fetchall()
    paths = files or [t["path"] for t in texts]
    readme = "\n".join(t["text"] for t in texts if re.match(r"(?i)^readme", t["path"].rsplit("/", 1)[-1]))
    code = [t["text"] for t in texts if not re.match(r"(?i)^(readme|licen|copying)", t["path"].rsplit("/", 1)[-1])]
    return {
        "environment": any(_ENV.search(p) for p in paths),
        "run_command": bool(_RUN.search(readme)),
        "weights": any(_WEIGHTS_FILE.search(p) for p in paths) or bool(_WEIGHTS_TEXT.search(readme)),
        "data_instructions": bool(_DATA.search(readme)),
        "configs": any(_CONFIG.search(p) for p in paths),
        "seed": any(_SEED.search(t) for t in code),
        "tests": any(_TESTS.search(p) for p in paths),
        "license": bool(r["license"]) or any(_LICENSE.search(p) for p in paths),
    }
