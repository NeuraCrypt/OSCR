"""The public catalogue: the library made readable, and nothing that must stay private.

What `generate` writes into its folder (the nightly job uses `data/public/`), in public
mode:

- `catalog.json`: every paper, its status and its authors' code with the level of
  evidence (found → alive → inventoried → imported), the method families, the
  repositories, the website is built from it;
- `scripts/<lot>.json`: the TEXT of the scripts, each unique file once (keyed by its SHA-256),
  loaded on demand by the reader; a file keeps its lot for good and a full lot never changes
  (oscr/scriptlots.py; the nightly keeps them on the external disk). Since the
  owner's decision of 2026-09-29 every paper's code is shown from OSCR's own copy, whatever
  its license: the license no longer gates DISPLAY (`script_lots`);
- `scriptmeta/NN.json`: the per-repository FACTS the site is built from (keyed by
  repository, `lot_of(repo)`): each file's path, language, size, lines, digest and the lot
  of its text (`text_lot`), never the text itself. Read at build time only, never served;
- `alignments/NN.json`: the paper ↔ code matches of each paper, for the reader;
- in public mode, `entities/`, `lookup/` (oscr/entities.py) and `papers/NN.json`, the
  sections of each paper's page (oscr/paperpage.py);
- `articles.csv`, `repositories.csv`, `scripts.jsonl`, `alignments.jsonl`: the tables a
  Hugging Face dataset viewer displays and queries;
- `oscr_public.db`: the SQLite database without excerpts, for Datasette or a service.

**What never leaves.** No excerpt of a paper's text (the `excerpt` column stays in the
private database). Every email address in a shown script is masked (`mask_emails`), and
what a removal request withheld is neither copied nor shown. The DISPLAY (the site's lots
and the reader) shows every file from OSCR's own copy; the BULK outputs that leave as a
redistributable copy, `scripts.jsonl`, the Hugging Face scripts dataset (`_mirror`,
`oscr/scriptstore.py`) and the public database (`public_db`), stay license-gated
(`copyable`). Development tests (test validations, sandbox DOIs) never leave either.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from . import methods, textarchive

#: Script texts and matches are served in LOTS, loaded on demand: the pages stay light,
#: and a static host serves them as they are.
#: A Workers static asset may not exceed 25 MiB. The repository facts and the alignment lots are
#: N_LOTS, by repository or paper. The scripts' TEXT is not: each unique file (keyed by SHA-256)
#: keeps the lot it was first written to, new files fill the open lot up to scriptlots.LOT_TARGET
#: (24 MiB), so a full lot never changes and is never sent to Cloudflare again (2026-11-07; until
#: then sha256 modulo 1,024 changed all 1,024 lots every night). The lot is written into the data,
#: so the reader needs no matching constant (it reads `text_lot`).
#: Since the owner's decision of 2026-09-29 every file is stored, whatever its license.
N_LOTS: int = 256

#: The licenses under which a script's text may LEAVE as a redistributable copy, the bulk
#: outputs only (`scripts.jsonl`, the Hugging Face dataset `_mirror`, the public database): its
#: license allows redistribution AND is verified. Since 2026-09-29 this no longer gates DISPLAY
#: (the site's lots and the reader): every file is shown from OSCR's own copy.
PUBLISHABLE: frozenset[str] = frozenset({"yes", "with_conditions"})


def copyable(con: sqlite3.Connection, d: sqlite3.Row) -> bool:
    """Whether a repository's text may leave the Mac as a redistributable COPY: its license allows
    redistribution AND is verified, by the repository's own license file or, for an archive without
    one, by its record (scriptstore.verified_license, the licence audit's rule: CLAUDE.md, "Script
    copies"). Since 2026-09-29 this gates the BULK outputs (scripts.jsonl, the Hugging Face dataset,
    the public database) only, never the DISPLAY, which shows every file from OSCR's own copy."""
    from .scriptstore import verified_license
    return d["redistributable"] in PUBLISHABLE and verified_license(con, d) is not None

NOTE_LICENSE = "This repository's license does not allow republishing its text: read it at the source."
NOTE_NO_LICENSE = "This repository has no license: its authors keep all rights. Read it at the source."
NOTE_WITHHELD = "Withheld from this site at a removal request: read it at the source."
NOTE_UNVERIFIED = ("This repository's license is not confirmed by its own license file: its text is not copied here. "
                   "Read it at the source.")

#: "Shown from the source" (decided 2026-09-29, docs/SCRIPT_STORAGE.md): a file whose license does
#: not allow copying it is never copied, but a reader's browser may fetch it ITSELF from where its
#: authors published it, at the pinned version (a commit, a Zenodo record), check its SHA-256
#: against `file.digest` (the Mac's digest of the same bytes) and show it. Only facts leave the Mac:
#: the path, language, size, lines, digest, the pinned version, and where the browser fetches it.
#: A file past this size is not fetched.
SOURCE_MAX_BYTES: int = 1_000_000
#: Where a reader's browser fetches such a file: each answers a page of another site (CORS) with one
#: file at an immutable version. `{path}` is the file's path with its slashes kept, `{file}` the path
#: with its slashes encoded, `{sha256}` its digest; each part is percent-encoded by the reader. The
#: site's Content-Security-Policy allows these origins only (website/src/lib/source.ts, SOURCE_ORIGINS).
SOURCE_TEMPLATES: dict[str, str] = {
    "github": "https://raw.githubusercontent.com/{owner}/{name}/{commit}/{path}",
    "gitlab": "https://gitlab.com/api/v4/projects/{project}/repository/files/{file}/raw?ref={commit}",
    "bitbucket": "https://bitbucket.org/{owner}/{name}/raw/{commit}/{path}",
    "codeberg": "https://codeberg.org/api/v1/repos/{owner}/{name}/raw/{path}?ref={commit}",
    "huggingface": "https://huggingface.co/{hf}/raw/{commit}/{path}",
    "zenodo": "https://zenodo.org/api/records/{record}/files/{file}/content",
    # Software Heritage keeps every file it archived under its SHA-256: the same bytes, whatever the
    # forge (a GitLab of its own, Framagit, a file inside a Zenodo archive), and a version that
    # cannot change.
    "swh": "https://archive.softwareheritage.org/api/1/content/sha256:{sha256}/raw/",
}
_COMMIT = re.compile(r"[0-9a-f]{40}")
_SEGMENT = re.compile(r"[A-Za-z0-9._-]{1,100}")


def _hf_repo(url: str, key: str) -> str:
    """The Hugging Face repository in its address, its case kept ('Owner/name', 'spaces/Owner/name',
    'datasets/Owner/name'): the site answers the lowercased key with a redirect."""
    parts = [p for p in urlsplit(url).path.split("/") if p]
    n = 3 if parts and parts[0] in ("spaces", "datasets") else 2
    repo = "/".join(parts[:n]) if len(parts) >= n else ""
    ok = repo and all(_SEGMENT.fullmatch(p) for p in parts[:n]) and f"huggingface.co/{repo}".lower() == key.lower()
    return repo if ok else ""


def source_of(d: sqlite3.Row | dict) -> dict[str, str]:
    """Where a reader's browser fetches the files of a repository whose license does not allow
    copying them: {"via", "url" (a template), "at" (the pinned version)}, or {"via": "", "why"} when
    it cannot (the site then links to the source). Files outside the via's reach (a file inside a
    Zenodo archive) are fetched from Software Heritage by their digest (`file_via`)."""
    repo, host, kind = d["repo"], d["host"], d["kind"]
    commit = (d["commit_id"] or "").lower()
    parts = repo.split("/")
    if d["state"] == "dead":
        return {"via": "", "why": "dead"}
    if kind == "forge":
        if not _COMMIT.fullmatch(commit):
            return {"via": "", "why": "no_commit"}
        owner_name = len(parts) == 3 and all(_SEGMENT.fullmatch(p) for p in parts[1:])
        fill = {"owner": quote(parts[1], safe="") if owner_name else "", "name": quote(parts[-1], safe="") if owner_name else "",
                "commit": commit}
        if host == "github.com" and owner_name:
            return {"via": "github", "url": SOURCE_TEMPLATES["github"].format(**fill, path="{path}"), "at": commit}
        if host == "gitlab.com" and len(parts) >= 3 and all(_SEGMENT.fullmatch(p) for p in parts[1:]):
            project = quote("/".join(parts[1:]), safe="")
            return {"via": "gitlab", "url": SOURCE_TEMPLATES["gitlab"].format(project=project, commit=commit, file="{file}"),
                    "at": commit}
        if host == "bitbucket.org" and owner_name:
            return {"via": "bitbucket", "url": SOURCE_TEMPLATES["bitbucket"].format(**fill, path="{path}"), "at": commit}
        if host == "codeberg.org" and owner_name:
            return {"via": "codeberg", "url": SOURCE_TEMPLATES["codeberg"].format(**fill, path="{path}"), "at": commit}
        if host == "huggingface.co":
            hf = _hf_repo(d["url"] or "", repo)
            if hf:
                return {"via": "huggingface", "url": SOURCE_TEMPLATES["huggingface"].format(hf=hf, commit=commit, path="{path}"),
                        "at": commit}
        # Another forge (a GitLab of its own, Framagit, GIN…): its pages do not all let another site
        # read them; Software Heritage does, by digest.
        return {"via": "swh", "url": SOURCE_TEMPLATES["swh"], "at": commit}
    if repo.startswith("zenodo:") and repo.split(":", 1)[1].isdigit():
        record = repo.split(":", 1)[1]
        return {"via": "zenodo", "url": SOURCE_TEMPLATES["zenodo"].format(record=record, file="{file}"), "at": record}
    if repo.startswith("osf:"):
        return {"via": "", "why": "osf"}
    if repo.startswith("supp:"):
        return {"via": "", "why": "pmc"}
    return {"via": "", "why": "host"}


def file_via(source: dict[str, str], path: str, listed: set[str]) -> str:
    """"" when a file is fetched the repository's way; "swh" when only Software Heritage can give it
    (a file inside an archive of a Zenodo record, which lists the archive, not the file)."""
    if source.get("via") == "zenodo" and path not in listed:
        return "swh"
    return ""

_CODE_STATUSES = ("code_verified", "code_found", "code_empty", "code_dead")


@dataclass(frozen=True)
class Withheld:
    """What accepted removal requests withhold from the public outputs while the records stay
    (oscr/migrations/0008_withheld.sql, `oscr reports accept`): the repositories whose copies leave,
    single files, and the papers whose tracing map leaves."""
    repos: frozenset[str] = frozenset()
    files: frozenset[tuple[str, str]] = frozenset()
    maps: frozenset[str] = frozenset()

    def text_withheld(self, repo: str, path: str) -> bool:
        return repo in self.repos or (repo, path) in self.files


def withheld(con: sqlite3.Connection) -> Withheld:
    """The copies and maps withheld: 'scripts' names every code repository of its paper (those linked
    later included), 'repository' one repository, 'file' one file, 'map' a paper's tracing map."""
    try:
        rows = con.execute("SELECT scope, article_id, repo, path FROM withheld").fetchall()
    except sqlite3.OperationalError:          # a database before migration 8
        return Withheld()
    repos = {r[2] for r in rows if r[0] == "repository"}
    papers = [r[1] for r in rows if r[0] == "scripts"]
    if papers:
        marks = ",".join("?" * len(papers))
        repos |= {r[0] for r in con.execute(f"SELECT DISTINCT repo FROM link WHERE role = 'code' AND article_id IN ({marks})",
                                             papers)}
    return Withheld(repos=frozenset(repos), files=frozenset((r[2], r[3]) for r in rows if r[0] == "file"),
                    maps=frozenset(r[1] for r in rows if r[0] == "map"))


def lot_of(key: str) -> int:
    return int(hashlib.sha1(key.encode()).hexdigest()[:8], 16) % N_LOTS


def slug(article_id: str) -> str:
    """The same folder name as the library (library.slug), and the website's URL."""
    return re.sub(r"[^a-z0-9._-]+", "_", article_id.lower()).strip("_")[:120]


def file_url(d: sqlite3.Row | dict, path: str) -> str:
    """The file at the source, at the verified commit when the forge allows it."""
    repo, url = d["repo"], d["url"]
    commit = (d["commit_id"] or "HEAD") if "commit_id" in d.keys() else "HEAD"
    parts = repo.split("/")
    p = quote(path)
    if repo.startswith("github.com/") and len(parts) >= 3:
        return f"https://github.com/{parts[1]}/{parts[2]}/blob/{commit}/{p}"
    if (repo.startswith("gitlab.") or ".gitlab." in parts[0]) and len(parts) >= 3:
        return f"https://{repo}/-/blob/{commit}/{p}"
    if parts[0] in ("codeberg.org", "gin.g-node.org", "framagit.org", "gitee.com") and len(parts) >= 3:
        return f"https://{parts[0]}/{parts[1]}/{parts[2]}/src/commit/{commit}/{p}"
    if parts[0] == "bitbucket.org" and len(parts) >= 3:
        return f"https://bitbucket.org/{parts[1]}/{parts[2]}/src/{commit}/{p}"
    if parts[0] == "huggingface.co":
        return f"https://huggingface.co/{'/'.join(parts[1:])}/blob/{commit}/{p}"
    if repo.startswith("zenodo:"):
        return f"https://zenodo.org/records/{repo.split(':', 1)[1]}"
    if repo.startswith("osf:"):
        return f"https://osf.io/{repo.split(':', 1)[1]}/files"
    if repo.startswith("figshare:"):
        return f"https://figshare.com/articles/{repo.split(':', 1)[1]}"
    if repo.startswith("supp:"):
        pmcid, _, name = repo[5:].partition("/")
        return f"https://pmc-oa-opendata.s3.amazonaws.com/{pmcid}.1/{quote(name)}"
    return url


def _where(found_by: str, section: str) -> str:
    """Where the link was seen, in a reader's words."""
    location = found_by.split(":", 1)[-1] if found_by.startswith("text:") else found_by
    s = f"“{section[:48]}”" if section else ""
    return {
        "availability": s or "the availability statement",
        "body": f"the text, {s}" if s else "the text",
        "references": "the references",
        "table": "the resources table",
        "supplementary": "the supplementary material",
        "notes": "the notes",
        "appendix": "the appendix",
        "acknowledgements": "the acknowledgements",
        "back": s or "the end of the paper",
        "crossref:reference": "the references deposited at Crossref",
        "zenodo:source": "the Zenodo archive record",
        "dryad:software": "the Zenodo software companion of the Dryad dataset",
        "github:readme": "a GitHub README citing the paper",
    }.get(location, "DataCite" if location.startswith("datacite") else
          "Crossref" if location.startswith("crossref") else location)


#: The article types whose code rate is meaningful: primary research. Reviews, conference
#: abstracts, case reports, corrections and editorials are counted apart (measured on
#: 2026-09-26: 17.4% of research articles have the authors' code, 0.9% of reviews, 0% of
#: the 262 conference abstracts).
RESEARCH_TYPES: tuple[str, ...] = ("research-article", "brief-report", "methods-article", "data-paper",
                                   "rapid-communication", "short-report")
#: A paper the classification judged off-topic stays on the Mac: out of the site and out
#: of the statistics (owner's decision D7). Unclassified papers ('') count. So does a record
#: withdrawn at someone's request, once the owner accepted it (Phase 6, `oscr reports`).
IN_SCOPE = "scanned_at IS NOT NULL AND on_topic != 'no' AND withdrawn = ''"
#: The links, repositories and matches that may leave: those of papers in scope. A
#: repository cited only by off-topic papers stays on the Mac with them (D7).
IN_SCOPE_IDS = f"SELECT id FROM article WHERE {IN_SCOPE}"
PUBLIC_REPOS = f"SELECT DISTINCT repo FROM link WHERE article_id IN ({IN_SCOPE_IDS})"
#: Licenses under which a paper's availability statements may be shown in full (owner's
#: decision D1); under any other, a short summary and a link.
OPEN_ARTICLE_LICENSES: tuple[str, ...] = ("cc by", "cc-by", "cc0", "cc by-sa", "cc-by-sa", "cc by-nc", "cc-by-nc")


def statement_is_publishable(article_license: str) -> bool:
    """D1: CC BY, CC0, CC BY-SA, CC BY-NC (any version); not the -ND variants."""
    lic = (article_license or "").lower().replace("_", "-").strip()
    if "nd" in re.split(r"[\s/.-]+", lic):
        return False
    return any(lic.startswith(o) for o in OPEN_ARTICLE_LICENSES)


def _blocks_count(con: sqlite3.Connection) -> int:
    try:
        return int(con.execute(f"SELECT COUNT(*) FROM code_block WHERE status = 'current' AND article_id IN "
                               f"({IN_SCOPE_IDS})").fetchone()[0])
    except sqlite3.OperationalError:
        return 0


def figures(con: sqlite3.Connection) -> dict[str, Any]:
    q = lambda sql, *p: con.execute(sql, p).fetchone()[0]  # noqa: E731
    statuses = {r["status"]: r["n"] for r in con.execute(
        f"SELECT status, COUNT(*) AS n FROM article WHERE {IN_SCOPE} GROUP BY status")}
    code_in_state = ("SELECT DISTINCT l.repo FROM link l JOIN repository r ON r.repo = l.repo "
                     f"WHERE l.role = 'code' AND r.state = ? AND l.article_id IN ({IN_SCOPE_IDS})")
    research = ",".join(f"'{t}'" for t in RESEARCH_TYPES)
    code = ",".join(f"'{s}'" for s in _CODE_STATUSES)
    return {
        "articles": q(f"SELECT COUNT(*) FROM article WHERE {IN_SCOPE}"),
        "fulltext": q(f"SELECT COUNT(*) FROM article WHERE {IN_SCOPE} AND has_fulltext = 1"),
        "research_articles": q(f"SELECT COUNT(*) FROM article WHERE {IN_SCOPE} AND type IN ({research})"),
        "research_with_code": q(f"SELECT COUNT(*) FROM article WHERE {IN_SCOPE} AND type IN ({research}) "
                                f"AND status IN ({code})"),
        "by_type": {r[0] or "unknown": r[1] for r in con.execute(
            f"SELECT type, COUNT(*) FROM article WHERE {IN_SCOPE} GROUP BY type ORDER BY 2 DESC")},
        "with_code": sum(statuses.get(s, 0) for s in _CODE_STATUSES),
        "code_verified": statuses.get("code_verified", 0),
        "on_request": statuses.get("on_request", 0),
        "code_on_request_mentioned": q(f"SELECT COUNT(*) FROM article WHERE {IN_SCOPE} AND code_on_request = 1"),
        "repos_code": q(f"SELECT COUNT(DISTINCT repo) FROM link WHERE role = 'code' AND article_id IN ({IN_SCOPE_IDS})"),
        "repos_code_alive": len(con.execute(code_in_state, ("alive",)).fetchall()),
        "repos_code_dead": len(con.execute(code_in_state, ("dead",)).fetchall()),
        "repos_archived": q("SELECT COUNT(DISTINCT r.repo) FROM repository r JOIN link l ON l.repo = r.repo "
                            f"WHERE l.role = 'code' AND r.swh_archived = 1 AND l.article_id IN ({IN_SCOPE_IDS})"),
        "scripts": q("SELECT COALESCE(SUM(n_scripts), 0) FROM repository WHERE repo IN "
                     f"(SELECT repo FROM link WHERE role = 'code' AND article_id IN ({IN_SCOPE_IDS}))"),
        "scripts_read": q(f"SELECT COUNT(*) FROM file WHERE kind = 'script' AND NOT (text IS NULL AND archived = '') "
                          f"AND repo IN ({PUBLIC_REPOS})"),
        "alignments": q(f"SELECT COUNT(*) FROM alignment WHERE article_id IN ({IN_SCOPE_IDS})"),
        "aligned_papers": q(f"SELECT COUNT(DISTINCT article_id) FROM alignment WHERE article_id IN ({IN_SCOPE_IDS})"),
        # The block identifiers in use (oscr/blocks.py), those of papers in scope.
        "blocks": _blocks_count(con),
        "statuses": statuses,
    }


def catalog_data(con: sqlite3.Connection) -> dict[str, Any]:
    fig = figures(con)
    # How many files of each repository have a text in the database (scripts and docs).
    read = {r["repo"]: r["n"] for r in con.execute(
        "SELECT repo, COUNT(*) AS n FROM file WHERE kind != 'note' GROUP BY repo")}
    levels = {(r["article_id"], r["repo"]): r["level"]
              for r in con.execute("SELECT article_id, repo, level FROM script WHERE origin = 'native'")}
    repos = {r["repo"]: r for r in con.execute("SELECT * FROM repository")}
    links_by_article: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for l in con.execute("SELECT * FROM link"):
        links_by_article[l["article_id"]].append(l)
    aligned = {r["article_id"]: (r["n"], r["method"]) for r in con.execute(
        "SELECT article_id, COUNT(*) AS n, MAX(method) AS method FROM alignment GROUP BY article_id")}

    # Maps validated by an author (ORCID) and their Zenodo DOI: only the real instance,
    # never the sandbox tests (CLAUDE.md).
    validators: dict[str, list[dict[str, str]]] = defaultdict(list)
    for v in con.execute("SELECT article_id, name, orcid FROM validation WHERE proof = 'orcid' "
                         "ORDER BY validated_at"):
        validators[v["article_id"]].append({"name": v["name"], "orcid": v["orcid"]})
    card_dois = {r["article_id"]: {"doi": r["doi"], "concept_doi": r["concept_doi"]}
                 for r in con.execute("SELECT * FROM card_doi WHERE instance = 'zenodo'")}
    # A tracing map withheld at a removal request: neither its validation, nor its DOI, nor its
    # matches (the paper's record stays).
    maps_withheld = withheld(con).maps

    articles = []
    for a in con.execute(f"SELECT * FROM article WHERE {IN_SCOPE} ORDER BY published DESC"):
        code = []
        n_data = 0
        for l in links_by_article.get(a["id"], []):
            # A code link whose record is a dataset holds the data too (paperpage.also_data).
            rec = repos.get(l["repo"])
            if l["role"] == "data" or (l["role"] == "code" and rec is not None and rec["resource_type"] == "dataset"):
                n_data += 1
            if l["role"] != "code":
                continue
            d = repos.get(l["repo"])
            code.append({
                "repo": l["repo"], "url": l["url"] if l["url"].startswith("http") else
                (f"https://doi.org/{l['repo'][4:]}" if l["repo"].startswith("doi:") else
                 file_url(d, "") if d is not None and l["repo"].startswith("supp:") else l["url"]),
                "host": l["host"], "level": levels.get((a["id"], l["repo"]), "found"),
                "lot": lot_of(l["repo"]), "files_read": read.get(l["repo"], 0),
                "state": d["state"] if d else "unverified",
                "license": (d["license"] if d else "") or "",
                "redistributable": d["redistributable"] if d else "unknown",
                "scripts": d["n_scripts"] if d else None,
                "languages": json.loads(d["languages"] or "{}") if d else {},
                "type": (d["resource_type"] if d else "") or "",
                "swh": d["swh_archived"] if d else None,
                "inventoried": bool(d and d["n_files"] is not None),
                "commit": (d["commit_id"] if d else "") or "",
                "where": _where(l["found_by"], l["section"]),
            })
        n_pairs, method = aligned.get(a["id"], (0, "")) if a["id"] not in maps_withheld else (0, "")
        articles.append({
            "id": a["id"], "slug": slug(a["id"]), "doi": a["doi"], "pmcid": a["pmcid"],
            "fulltext_id": a["fulltext_id"] or a["pmcid"], "title": a["title"], "journal": a["journal"],
            "published": a["published"], "status": a["status"], "families": json.loads(a["families"]),
            "data_links": n_data, "code": code,
            "card": ({"validated_by": validators.get(a["id"], []), **card_dois.get(a["id"], {})}
                     if (a["id"] in validators or a["id"] in card_dois) and a["id"] not in maps_withheld else None),
            "alignment": ({"lot": lot_of(a["id"]), "pairs": n_pairs, "method": method} if n_pairs else None),
            # Said only when true: the pages then say the map is withheld, not missing.
            **({"map_withheld": True} if a["id"] in maps_withheld else {}),
        })

    families = _families(con, articles)
    repositories = _repositories(con, repos, levels)
    for d in repositories:
        d["lot"] = lot_of(d["repo"])
        d["files_read"] = read.get(d["repo"], 0)
    dates = [a["published"] for a in articles if a["published"]]
    sources = sorted({r["source"].split(":")[0] for r in con.execute(
        "SELECT DISTINCT source FROM article WHERE scanned_at IS NOT NULL")})
    scope = {
        "sources": "Europe PMC, Crossref, DataCite" if "europepmc" in sources else
                   ("local corpus, DataCite" if sources else "n/a"),
        "from": min(dates) if dates else "", "to": max(dates) if dates else "",
        "queries": "; ".join(_passes(con)),
    }
    return {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "scope": scope, "figures": fig, "articles": articles,
            "families": families, "repositories": repositories}


def _passes(con: sqlite3.Connection) -> list[str]:
    """What was scanned, the way a reader would say it, one distinct pass per line:
    "electrophysiology, 2026-09-15 → 2026-09-25"."""
    seen: dict[str, None] = {}
    for r in con.execute("SELECT event, details FROM log WHERE event IN ('scan', 'pass', 'folder') ORDER BY t"):
        d = json.loads(r["details"])
        if r["event"] == "folder":
            seen[f"folder {d.get('path', '')}"] = None
        else:
            seen[f"{d.get('domain', '')}, {d.get('since', '')} → {d.get('until') or 'today'}"] = None
    return list(seen)


def _families(con: sqlite3.Connection, articles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    family_of = {name: fam for name, fam, _ in methods.catalog()}
    in_catalog = Counter(family_of.values())
    by_family: dict[str, dict[str, Any]] = {}
    article_methods = {r["id"]: json.loads(r["methods"]) for r in con.execute(
        "SELECT id, methods FROM article WHERE scanned_at IS NOT NULL")}
    for a in articles:
        for fam in a["families"]:
            f = by_family.setdefault(fam, {"family": fam, "articles": 0, "with_code": 0,
                                           "methods": Counter(), "examples": []})
            f["articles"] += 1
            if a["status"] in _CODE_STATUSES:
                f["with_code"] += 1
            for m in article_methods.get(a["id"], []):
                if family_of.get(m) == fam:
                    f["methods"][m] += 1
            if a["status"] == "code_verified":
                for c in a["code"]:
                    if c["state"] == "alive" and c["scripts"]:
                        f["examples"].append((c["scripts"], c["repo"], c["url"]))
    out = []
    for f in sorted(by_family.values(), key=lambda f: -f["articles"]):
        seen, examples = set(), []
        for _, repo, url in sorted(f["examples"], reverse=True):
            if repo not in seen:
                seen.add(repo)
                examples.append({"repo": repo, "url": url})
            if len(examples) == 3:
                break
        out.append({"family": f["family"], "catalog_methods": in_catalog.get(f["family"], 0),
                    "articles": f["articles"], "with_code": f["with_code"],
                    "methods": [[m, n] for m, n in f["methods"].most_common(3)],
                    "examples": examples})
    return out


def _repositories(con: sqlite3.Connection, repos: dict[str, sqlite3.Row],
                  levels: dict[tuple[str, str], str]) -> list[dict[str, Any]]:
    order = ["found", "alive", "inventoried", "imported"]
    count: Counter[str] = Counter()
    best_level: dict[str, str] = {}
    for r in con.execute(f"SELECT article_id, repo FROM link WHERE role = 'code' AND article_id IN ({IN_SCOPE_IDS})"):
        count[r["repo"]] += 1
        level = levels.get((r["article_id"], r["repo"]), "found")
        if order.index(level) >= order.index(best_level.get(r["repo"], "found")):
            best_level[r["repo"]] = level
    out = []
    for repo, n in count.most_common():
        d = repos.get(repo)
        if d is None:
            continue
        out.append({
            "repo": repo, "url": d["url"] if d["url"].startswith("http") else
            (f"https://doi.org/{repo[4:]}" if repo.startswith("doi:") else d["url"]),
            "host": d["host"], "state": d["state"], "license": d["license"] or "",
            "scripts": d["n_scripts"], "languages": json.loads(d["languages"] or "{}"),
            "commit": d["commit_id"] or "", "commit_date": d["commit_date"] or "",
            "swh": d["swh_archived"], "articles": n, "level": best_level.get(repo, "found"),
            "type": d["resource_type"] or "", "inventoried": d["n_files"] is not None,
        })
    return out


#: An email address in a script, as the public site would show it: the owner's rule is that
#: no email address is displayed (they are collected privately, see `oscr/contacts.py`). Not
#: a git remote ("git@github.com:lab/repo.git"), not a decorator ("@property").
_EMAIL_IN_TEXT = re.compile(r"(?<![\w.+%-])(?!git@)[\w.+%-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
EMAIL_MASK = "[email hidden]"


def mask_emails(text: str) -> str:
    """The same text, every email address replaced by EMAIL_MASK (lines are kept as they are,
    so the reader's line numbers and the paper ↔ code matches still hold)."""
    return _EMAIL_IN_TEXT.sub(EMAIL_MASK, text) if "@" in text else text


def content_swhid(text: str | None, sha256: str) -> str:
    """The Software Heritage identifier (SWHID) of a file's content, `swh:1:cnt:<sha1_git>`: the
    SHA-1 of "blob <size>\\0" followed by its bytes, the same hash as `git hash-object`. Computed from
    the text OSCR keeps (before any masking), only when the bytes it gives back are the file whose
    SHA-256 the registry verified; otherwise "" (a truncated text, or a notebook kept as its cells,
    would name another content). The text was decoded as UTF-8 with or without its byte order mark,
    else Windows-1252, else Latin-1 (oscr/contents.py `decode`): each is tried back, and only the
    bytes whose SHA-256 is the verified one are named."""
    if not text:
        return ""
    for data in _original_bytes(text):
        if hashlib.sha256(data).hexdigest() == sha256:
            return "swh:1:cnt:" + hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    return ""


def _original_bytes(text: str):
    """The bytes `contents.decode` may have read `text` from, most likely first."""
    yield text.encode("utf-8")
    yield b"\xef\xbb\xbf" + text.encode("utf-8")
    for encoding in ("cp1252", "latin-1"):
        try:
            yield text.encode(encoding)
        except UnicodeEncodeError:
            continue


#: What a file's shown text depends on besides its bytes: the email masking and the replacement of
#: an unreadable character. Its facts cached by digest (`scriptlots.Store.text_facts`) hold for this
#: rule only: a change of either makes every cached fact stale, read again from the texts.
TEXT_RULE = hashlib.sha1(f"{_EMAIL_IN_TEXT.pattern}|{EMAIL_MASK}|\ufffd->?".encode()).hexdigest()[:16]


def public_text(raw: str, public: bool) -> tuple[str, bool, bool]:
    """The text shown for a file's stored text `raw`: (text, an unreadable character was replaced,
    email addresses were masked)."""
    bad = "\ufffd" in raw
    text = raw.replace("\ufffd", "?") if bad else raw
    masked = False
    if public and "@" in text:
        shown = mask_emails(text)
        masked = shown != text
        text = shown
    return text, bad, masked


def text_rule(public: bool) -> str:
    return f"{TEXT_RULE}:{'public' if public else 'private'}"


class LazyFile(dict):
    """A file of `script_lots` whose `text` is read from the database when it is asked for, and never
    kept: until 2026-12-13 every text (21 GB in oscr.db) was read and held for the whole export, every
    night, though the lots need only the new ones. Every other field is stored as usual."""

    __slots__ = ("_load",)

    def __init__(self, load: Any, fields: dict[str, Any]) -> None:
        super().__init__(fields)
        self._load = load

    def __getitem__(self, key: str) -> Any:
        return self._load() if key == "text" else super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        return self._load() if key == "text" else super().get(key, default)

    def __contains__(self, key: object) -> bool:
        return key == "text" or super().__contains__(key)


_FACTS_SQL = ("SELECT repo, path, language, kind, size, lines, digest, truncated, note, "
              "(text IS NULL AND archived = '') AS no_text "
              "FROM file WHERE repo = ? ORDER BY kind DESC, path")


def script_lots(con: sqlite3.Connection, public: bool, facts: Any = None) -> dict[int, dict[str, Any]]:
    """The scripts, repository by repository, split into lots by `lot_of(repo)`.

    Since 2026-09-29 (owner's decision) every file's text is shown from OSCR's own copy,
    whatever the repository's license: the license no longer gates DISPLAY. Each file's entry
    carries its `text` (email-masked in public mode), its `sha256` (of its original bytes), its
    `size` and, when it has a copy, the lot of its text `text_lot` (set by `generate` once the lots
    are written, `oscr/scriptlots.py`); the text itself is stored once per unique digest.

    `published` is True when the reader shows the repository's files from OSCR's copy (always,
    unless the whole repository was withheld at a removal request). `copyable` says whether the
    text may LEAVE as a redistributable copy, the bulk outputs (`_scripts_jsonl`, `_mirror`, the
    public database) read it; the display ignores it. `source` (public mode) is where a reader's
    browser may fetch a file itself, kept as a graceful FALLBACK for the rare case where a digest
    lot is missing a file. What a removal request withheld keeps neither text nor digest.

    A file's text is read only when asked for (`LazyFile`). What the facts need of it (whether an
    unreadable character was replaced, whether addresses were masked, its SWHID) comes from `facts`
    (a `scriptlots.Store`: `text_facts`, `remember_text_facts`) for a digest seen before under the same
    `TEXT_RULE`; otherwise the text is read once here and its facts given to `facts` to keep.
    """
    lots: dict[int, dict[str, Any]] = defaultdict(dict)
    rule = text_rule(public)
    known: dict[str, tuple[bool, bool, str]] = facts.text_facts(rule) if facts is not None else {}
    learned: dict[str, tuple[bool, bool, str]] = {}

    def raw_text(repo: str, path: str) -> str | None:
        row = con.execute("SELECT file_text(text, archived) FROM file WHERE repo = ? AND path = ?", (repo, path)).fetchone()
        return row[0] if row else None
    repos = {r["repo"]: r for r in con.execute("SELECT * FROM repository")}
    # The copies withheld at a removal request leave the public outputs.
    held = withheld(con) if public else Withheld()
    # The AI papers' repositories (oscr/aiimport.py): their files' facts without their text, by design;
    # the site shows them from their source, checked against their digest.
    from . import aiimport
    by_source = aiimport.ai_repos(con) if public else set()
    for repo in [r["repo"] for r in con.execute(f"SELECT DISTINCT repo FROM file WHERE repo IN ({PUBLIC_REPOS})")]:
        d = repos.get(repo)
        if d is None:
            continue
        repo_withheld = public and repo in held.repos
        published = not repo_withheld
        can_copy = copyable(con, d)
        source = source_of(d) if public and not repo_withheld else None
        try:
            listed = set(json.loads(d["files"] or "[]")) if source and source.get("via") == "zenodo" else set()
        except ValueError:
            listed = set()
        files = []
        for f in con.execute(_FACTS_SQL, (repo,)).fetchall():
            file_withheld = public and (repo, f["path"]) in held.files
            is_note = f["kind"] == "note"
            has_text = not (repo_withheld or file_withheld or is_note or f["no_text"])
            note = NOTE_WITHHELD if (repo_withheld or file_withheld) else (f["note"] or "")
            sha = f["digest"] if re.fullmatch(r"[0-9a-f]{64}", f["digest"] or "") else ""
            bad = masked = False
            swhid = ""
            if has_text:
                if sha and sha in known:
                    bad, masked, swhid = known[sha]
                elif sha and sha in learned:
                    bad, masked, swhid = learned[sha]
                else:
                    raw = raw_text(repo, f["path"]) or ""
                    _shown, bad, masked = public_text(raw, public)
                    swhid = content_swhid(raw, sha) if sha else ""
                    if sha:
                        learned[sha] = (bad, masked, swhid)
            if bad:
                # The replacement character is already in the ORIGINAL ("S\ufffdren" in
                # legendflex.m): the database keeps it as is, the export says so.
                note = (note + "; " if note else "") + 'unreadable character in the original, replaced by "?"'
            if masked:
                note = (note + "; " if note else "") + "email addresses hidden (read the original at the source)"
            extra: dict[str, Any] = {}
            # A file OSCR has a copy of: its digest keys its text lot (deduplicated) and lets the
            # reader fetch it. A withheld, binary, note or digest-less file has none.
            if has_text and sha:
                # `text_lot` is set once the lots are written (`scriptlots.Store.update`, in `generate`).
                extra = {"sha256": sha, "size": f["size"]}
                if swhid:
                    extra["swhid"] = swhid
                via = file_via(source, f["path"], listed) if source and source.get("via") else ""
                if via:
                    extra["via"] = via
            elif (repo in by_source and f["no_text"] and sha and source is not None
                  and not (repo_withheld or file_withheld or is_note) and "binary" not in (f["note"] or "").lower()):
                # No copy by design: the reader's browser fetches it from its source and checks it.
                extra = {"sha256": sha, "size": f["size"], "from_source": True}
                via = file_via(source, f["path"], listed) if source.get("via") else ""
                if via:
                    extra["via"] = via
            fields = {
                "path": f["path"], "language": f["language"], "kind": f["kind"], "lines": f["lines"],
                "text": None, "truncated": bool(f["truncated"]), "note": note,
                "source_url": file_url(d, f["path"]) if not is_note else "", **extra}
            if has_text:
                del fields["text"]
                files.append(LazyFile(lambda r=repo, p=f["path"]: public_text(raw_text(r, p) or "", public)[0], fields))
            else:
                files.append(fields)
        entry = {"repo": repo, "commit": d["commit_id"] or "", "license": d["license"] or "",
                 "published": published, "copyable": can_copy, "files": files}
        if source is not None:
            entry["redistributable"] = d["redistributable"]
            entry["source"] = source
        lots[lot_of(repo)][repo] = entry
    if facts is not None and learned:
        facts.remember_text_facts(rule, learned)
    return lots


def _digest_texts(scripts: dict[int, dict[str, Any]], rule: str = "") -> dict[str, Any]:
    """The scripts' TEXT, keyed by SHA-256 and deduplicated: each unique file once,
    `{ sha256: {text, language, lines, truncated} }`. A withheld, binary, note or digest-less file has
    no `sha256` in `script_lots`, so it is never here. The lots they go to: `oscr/scriptlots.py`."""
    from .scriptlots import LazyEntry
    texts: dict[str, Any] = {}
    for lot in scripts.values():
        for entry in lot.values():
            for f in entry["files"]:
                sha = f.get("sha256")
                if not sha or sha in texts:
                    continue
                if isinstance(f, LazyFile):
                    # Read only if its lot must be written (scriptlots.Store.update).
                    texts[sha] = LazyEntry(f._load, f["language"], f["lines"], f["truncated"], rule)
                elif f["text"] is not None:
                    texts[sha] = {"text": f["text"], "language": f["language"], "lines": f["lines"],
                                  "truncated": f["truncated"]}
    return texts


def hidden_digests(con: sqlite3.Connection, public: bool) -> set[str]:
    """The digests of the files the site must not show: those of the repositories no paper in scope
    cites (a withdrawn or off-topic paper's code, D7), and in public mode what a removal request
    withheld. Their text leaves the lots (oscr/scriptlots.py); a file that merely left the export
    stays in its lot. 18 s on the whole stock (2026-11-07): the digest is read, never the text."""
    hidden = {r[0] for r in con.execute(f"SELECT digest FROM file WHERE digest != '' AND repo NOT IN ({PUBLIC_REPOS})")}
    if public:
        held = withheld(con)
        for repo in held.repos:
            hidden |= {r[0] for r in con.execute("SELECT digest FROM file WHERE repo = ? AND digest != ''", (repo,))}
        for repo, path in held.files:
            hidden |= {r[0] for r in con.execute("SELECT digest FROM file WHERE repo = ? AND path = ? AND digest != ''",
                                                  (repo, path))}
    return hidden


def _place_texts(scripts: dict[int, dict[str, Any]], place: dict[str, str]) -> None:
    """Each file with a copy learns the lot of its text (`text_lot`), from the lots as written."""
    for lot in scripts.values():
        for entry in lot.values():
            for f in entry["files"]:
                if f.get("sha256") in place:
                    f["text_lot"] = place[f["sha256"]]


def _repo_facts(scripts: dict[int, dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """The per-repository FACTS the site is built from, keyed by repository (`lot_of(repo)`): every
    field of `script_lots` but the text of each file (which lives in the digest lots) and the
    internal `copyable` flag. Read at build time only, never served."""
    out: dict[int, dict[str, Any]] = defaultdict(dict)
    for lot, entries in scripts.items():
        for repo, entry in entries.items():
            facts = {k: v for k, v in entry.items() if k not in ("files", "copyable")}
            facts["files"] = [{k: v for k, v in f.items() if k != "text"} for f in entry["files"]]
            out[lot][repo] = facts
    return out


def alignment_lots(con: sqlite3.Connection, blocks: dict[tuple[str, int], str] | None = None) -> dict[int, dict[str, Any]]:
    """Each paper's matches, keyed by paper id and split into lots by paper id. `blocks`: the block
    identifier of each match (oscr/blocks.py `sync`), written as its `block` when it has one."""
    lots: dict[int, dict[str, Any]] = defaultdict(dict)
    fulltext = {r["id"]: (r["fulltext_id"] or r["pmcid"]) for r in con.execute(
        "SELECT id, fulltext_id, pmcid FROM article WHERE id IN (SELECT article_id FROM alignment)")}
    maps_withheld = withheld(con).maps
    for r in con.execute(f"SELECT * FROM alignment WHERE article_id IN ({IN_SCOPE_IDS}) ORDER BY article_id, pair"):
        if r["article_id"] in maps_withheld:
            continue            # a tracing map withheld at a removal request: its matches too
        entry = lots[lot_of(r["article_id"])].setdefault(
            r["article_id"], {"method": r["method"], "fulltext_id": fulltext.get(r["article_id"], ""), "pairs": []})
        entry["pairs"].append({
            "pair": r["pair"], "paragraph": r["paragraph"], "section": r["section"], "repo": r["repo"],
            "path": r["path"], "start_line": r["start_line"], "end_line": r["end_line"],
            # The symbol is a line of the authors' code: its addresses masked like the code's text.
            "symbol": mask_emails(r["symbol"] or "") if r["symbol"] else r["symbol"], "score": r["score"],
            "evidence": [mask_emails(e) if isinstance(e, str) else e for e in json.loads(r["evidence"] or "[]")],
            **({"block": blocks[(r["article_id"], r["pair"])]} if blocks and (r["article_id"], r["pair"]) in blocks else {})})
    return lots


#: The bulk copies (`scripts.jsonl`, `oscr_public.db`, 29 GB on 2026-12-13) are rebuilt this often by
#: the nightly (`OSCR_HEAVY_EVERY_DAYS`): rebuilding them took 80 min of each night's export and sending
#: them to the private Hugging Face dataset two hours more, for a dataset nobody reads each day.
HEAVY_EVERY_DAYS = 7.0


def heavy_due(folder: Path, heavy: Path | None, every_days: float | None, now: float | None = None) -> bool:
    """Whether the bulk copies are rebuilt tonight: always when `every_days` is None (a hand-run export),
    else when one is missing or was built `every_days` ago or more (six hours of slack, so that a night
    that starts late does not push the next rebuild a whole period away)."""
    if every_days is None:
        return True
    now = time.time() if now is None else now
    for name in ("scripts.jsonl", "oscr_public.db"):
        path = (heavy if heavy is not None else folder) / name
        if not path.exists() or now - path.stat().st_mtime >= every_days * 86400 - 6 * 3600:
            return True
    return False


class _Phases:
    """The export's phases in the night's log, each with its time and the process's peak memory, so
    that a slow or killed night says where it was (until 2026-12-13 the log said nothing for the
    first three hours of an export)."""

    def __init__(self) -> None:
        self.began = self.last = time.time()

    def __call__(self, name: str) -> None:
        import resource
        now = time.time()
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak_gb = peak / (1 << 30) if sys.platform == "darwin" else peak / (1 << 20)
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} export (+{(now - self.began) / 60:.1f} min): {name}, "
              f"{(now - self.last) / 60:.1f} min, peak memory {peak_gb:.1f} GB", flush=True)
        self.last = now


def generate(con: sqlite3.Connection, folder: Path, *, public: bool = False, mirror: Path | None = None,
             lots: Any = None, heavy: Path | None = None, heavy_every: float | None = None) -> Path:
    """Write the catalogue, its lots, its tables and the public database, and, when
    asked, the mirror of the republishable scripts. Returns the path of catalog.json.

    `lots` (a `scriptlots.Store`) is where the scripts' text lots are kept from night to night: the
    nightly's is on the external disk (`scriptlots.site_store`); by default `folder/scripts`, its table
    beside it. A lot already written is not written again (`oscr/scriptlots.py`). `heavy`: a folder
    for `scripts.jsonl` and `oscr_public.db` (gigabytes, rewritten each night), linked from `folder`;
    `folder` by default. `heavy_every`: rebuild those two only every so many days (`heavy_due`); None,
    every time."""
    from . import scriptlots
    phase = _Phases()
    rebuild_heavy = heavy_due(folder, heavy, heavy_every)
    folder.mkdir(parents=True, exist_ok=True)
    # Spotlight would index the tens of GB written here every night (oscr_public.db's build copy
    # included): the marker asks it not to.
    (folder / ".metadata_never_index").touch()
    d = catalog_data(con)
    d["public"] = public
    phase("catalogue data")
    store = lots if lots is not None else scriptlots.Store(folder / "scripts", folder / "scripts-index.db")
    store.adopt(None)
    scripts = script_lots(con, public, facts=store)
    phase("scripts read")
    # The block identifiers (oscr/blocks.py): recorded, then written on each match. A failure leaves
    # the matches without them, never the night without its publication.
    from . import blocks
    try:
        block_ids = blocks.sync(con, swhids={(repo, f["path"]): f.get("swhid", "") for content in scripts.values()
                                              for repo, entry in content.items() for f in entry["files"]})
    except (sqlite3.Error, blocks.CollisionError) as e:
        con.rollback()
        print(f"block identifiers: not recorded tonight ({e})", flush=True)
        block_ids = {}
    alignments = alignment_lots(con, block_ids)
    phase("block identifiers and alignments")
    # The scripts' text (keyed by sha256, deduplicated) into lots that keep their files for good.
    place, said = store.update(_digest_texts(scripts, text_rule(public)), remove=hidden_digests(con, public))
    print(said, flush=True)
    phase("script lots")
    _place_texts(scripts, place)
    if lots is not None and (folder / "scripts").is_dir() and not (folder / "scripts").is_symlink() \
            and (folder / "scripts").resolve() != store.lots.resolve():
        # The lots of the time before the store (8.4 GB on 2026-11-07): the store has them now.
        shutil.rmtree(folder / "scripts")
        (folder / "scripts-index.db").unlink(missing_ok=True)
    # The per-repository facts the site is built from, and the paper ↔ code matches: each in its own
    # folder of lots, rewritten whole (small).
    for name, content_lots in (("scriptmeta", _repo_facts(scripts)), ("alignments", alignments)):
        (folder / name).mkdir(parents=True, exist_ok=True)
        for old in (folder / name).glob("*.json"):
            old.unlink()
        for n, content in content_lots.items():
            (folder / name / f"{n:02d}.json").write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":")))
    phase("script facts and alignment lots")
    if rebuild_heavy:
        # Both bulk copies read every text: the archive's segments read once from end to end first, so
        # that the external disk is not asked for a million texts one by one.
        textarchive.warm()
        phase("text archive read into memory")
        _scripts_jsonl(scripts, _heavy_place(folder, heavy, "scripts.jsonl"))
        phase("scripts.jsonl")
    if mirror is not None:
        _mirror(con, scripts, mirror)
    _alignments_jsonl(con, alignments, folder / "alignments.jsonl")
    if public:
        # The website's navigation: entities/, lookup/, and each paper's page and its links;
        # then the sections of each paper's page, papers/NN.json (Phase 4).
        from . import entities, paperpage
        entities.generate(con, folder, d["articles"])
        phase("entities and DOI lookup")
        paperpage.generate(con, folder, d["articles"])
        phase("paper pages")
    (folder / "catalog.json").write_text(json.dumps(d, ensure_ascii=False, indent=1))
    _articles_csv(con, folder / "articles.csv")
    _repositories_csv(con, folder / "repositories.csv")
    phase("catalog.json and the CSV tables")
    if rebuild_heavy:
        public_db(con, _heavy_place(folder, heavy, "oscr_public.db"))
        phase("public database")
    else:
        kept = _heavy_place(folder, heavy, "oscr_public.db")
        print(f"bulk copies (scripts.jsonl, oscr_public.db) kept from "
              f"{time.strftime('%Y-%m-%d', time.localtime(kept.stat().st_mtime))}: rebuilt every "
              f"{heavy_every:g} days", flush=True)
        _heavy_place(folder, heavy, "scripts.jsonl")
    return folder / "catalog.json"


def _heavy_place(folder: Path, heavy: Path | None, name: str) -> Path:
    """Where a file of gigabytes rewritten each night (`scripts.jsonl`, `oscr_public.db`) is written:
    in `heavy` (the external disk), linked from `folder` under the same name, so that the internal
    disk holds none of it (the owner's rule, 2026-12-04); in `folder` itself when `heavy` is None."""
    here = folder / name
    if heavy is None or heavy.resolve() == folder.resolve():
        if here.is_symlink():
            here.unlink()
        return here
    heavy.mkdir(parents=True, exist_ok=True)
    there = heavy / name
    if here.exists() and not here.is_symlink():
        here.unlink()
    if here.is_symlink() and os.path.realpath(here) != str(there.resolve()):
        here.unlink()
    if not here.is_symlink():
        here.symlink_to(there.resolve())
    return there


def _articles_csv(con: sqlite3.Connection, path: Path) -> None:
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "doi", "pmid", "pmcid", "title", "journal", "published", "article_license",
                    "status", "code_on_request", "families", "code_repositories", "code_licenses", "scripts"])
        for a in con.execute(f"SELECT * FROM article WHERE {IN_SCOPE} ORDER BY published DESC"):
            code = con.execute("SELECT l.repo, r.license, r.n_scripts FROM link l LEFT JOIN repository r "
                               "ON r.repo = l.repo WHERE l.article_id = ? AND l.role = 'code'", (a["id"],)).fetchall()
            w.writerow([a["id"], a["doi"], a["pmid"], a["pmcid"], a["title"], a["journal"], a["published"],
                        a["license"], a["status"], a["code_on_request"], "; ".join(json.loads(a["families"])),
                        " ".join(c["repo"] for c in code), " ".join(sorted({c["license"] for c in code if c["license"]})),
                        sum(c["n_scripts"] or 0 for c in code)])


def _repositories_csv(con: sqlite3.Connection, path: Path) -> None:
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["repo", "url", "host", "state", "resource_type", "license", "redistributable", "commit",
                    "commit_date", "n_files", "n_scripts", "languages", "swh_archived", "articles"])
        for d in con.execute(
                "SELECT r.*, COUNT(l.article_id) AS n FROM repository r JOIN link l ON l.repo = r.repo "
                f"WHERE l.role = 'code' AND l.article_id IN ({IN_SCOPE_IDS}) GROUP BY r.repo ORDER BY n DESC, r.repo"):
            w.writerow([d["repo"], d["url"], d["host"], d["state"], d["resource_type"], d["license"],
                        d["redistributable"], d["commit_id"], d["commit_date"], d["n_files"], d["n_scripts"],
                        d["languages"], d["swh_archived"], d["n"]])


def _scripts_jsonl(lots: dict[int, dict[str, Any]], path: Path) -> None:
    """One script per line, the format the Hugging Face dataset displays and queries. A BULK
    output: only the text that may LEAVE as a redistributable copy (a `copyable` repository), never
    the display's unlicensed copies."""
    with path.open("w") as f:
        for content in lots.values():
            for repo in content.values():
                if not repo.get("copyable"):
                    continue
                for fi in repo["files"]:
                    if fi["text"] is None:
                        continue
                    f.write(json.dumps({"repo": repo["repo"], "commit": repo["commit"], "license": repo["license"],
                                        "path": fi["path"], "language": fi["language"], "kind": fi["kind"],
                                        "lines": fi["lines"], "source_url": fi["source_url"], "text": fi["text"]},
                                       ensure_ascii=False) + "\n")


def _alignments_jsonl(con: sqlite3.Connection, lots: dict[int, dict[str, Any]], path: Path) -> None:
    """One match per line, with the paper's DOI: paragraph numbers and short evidence
    terms only, never the paper's text."""
    dois = {r["id"]: r["doi"] for r in con.execute("SELECT id, doi FROM article")}
    with path.open("w") as f:
        for content in lots.values():
            for article_id, entry in content.items():
                for p in entry["pairs"]:
                    f.write(json.dumps({"article_id": article_id, "doi": dois.get(article_id, ""),
                                        "method": entry["method"], **p}, ensure_ascii=False) + "\n")


def _mirror(con: sqlite3.Connection, lots: dict[int, dict[str, Any]], root: Path) -> None:
    """Copy the REPUBLISHABLE scripts as files: `root/<repository>/<path>`, with the
    repository's license and a `SOURCE.json` (origin, commit, license).

    That is the shape a public GitHub repository versions: one readable diff per pass,
    and the attribution the licenses require, next to the code.
    """
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    repos = {r["repo"]: r for r in con.execute("SELECT * FROM repository")}
    for content in lots.values():
        for repo, entry in content.items():
            d = repos.get(repo)
            # A BULK output (it feeds the Hugging Face dataset): only what may LEAVE as a copy.
            if d is None or not entry.get("copyable"):
                continue
            base = root / slug(repo)
            for fi in entry["files"]:
                if fi["text"] is None or fi["path"] == "…":
                    continue
                # A path comes from a foreign repository or zip: never absolute, never
                # "..", and the target must stay INSIDE the repository's folder.
                relative = Path(fi["path"].lstrip("/\\"))
                if relative.is_absolute() or ".." in relative.parts:
                    continue
                target = base / relative
                if not target.resolve().is_relative_to(base.resolve()):
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(fi["text"])
            if base.exists():
                (base / "SOURCE.json").write_text(json.dumps(
                    {"repo": repo, "url": d["url"], "commit": d["commit_id"], "license": d["license"],
                     "copied_on": time.strftime("%Y-%m-%d", time.gmtime()),
                     "notice": "Copy of the code published by the authors, under its original license. "
                               "The source always prevails."}, ensure_ascii=False, indent=1))


def _quoted(text: str | None) -> set[str]:
    """Every run of characters between two consecutive double quotes of `text` (overlapping:
    '"a","b"' gives a, "," and b). For an id without a double quote, `instr(text, '"' || id || '"')
    > 0` holds exactly when the id is in this set."""
    return set(_BETWEEN_QUOTES.findall(text)) if text and '"' in text else set()


_BETWEEN_QUOTES = re.compile(r'(?="([^"]*)")')


def _drop_unnamed_institutions(target: sqlite3.Connection) -> None:
    """Delete the institutions no paper_author.ror names (ROR ids, or {"id": …} objects: both found
    by the id's quoted text). One pass over paper_author instead of one per institution: the old
    correlated `NOT EXISTS (… instr(p.ror, '"' || institution.id || '"'))` read the whole table
    26,000 times (about 1 h 15 on 2026-10-28) and grew with the square of the catalogue."""
    named: set[str] = set()
    for (ror,) in target.execute("SELECT ror FROM paper_author WHERE ror LIKE '%\"%'"):
        named |= _quoted(ror)
    target.execute("CREATE TEMP TABLE named_institution (id TEXT PRIMARY KEY)")
    target.executemany("INSERT OR IGNORE INTO named_institution VALUES (?)", ((i,) for i in named))
    target.execute("DELETE FROM institution WHERE id IS NULL OR "
                   "(instr(id, '\"') = 0 AND id NOT IN (SELECT id FROM named_institution))")
    # An id holding a double quote (none in practice) keeps the old test.
    target.execute("DELETE FROM institution WHERE instr(id, '\"') > 0 AND NOT EXISTS (SELECT 1 FROM paper_author p "
                   "WHERE instr(p.ror, '\"' || institution.id || '\"') > 0)")
    target.execute("DROP TABLE named_institution")


#: Rows of file text masked per batch: the texts with an '@' were 5.3 GB on 2026-10-28, too much to
#: hold at once.
MASK_BATCH = 2000


#: Tables that never leave the Mac: dropped from the public database (the raw records, the history,
#: who corrected a record, the authors' contacts and who asked not to be kept).
PUBLIC_DB_DROPPED = frozenset({"epmc_record", "openalex_record", "version", "link_edit", "contact", "contact_suppressed",
                               # Where this Mac archived the scripts' texts (oscr/textarchive.py): the copy holds the texts.
                               "text_archive"})


def remove_public_db_leftovers(folder: Path) -> int:
    """Delete what a dead build of the public database left in `folder` (oscr_public.tmp and its
    -journal, -wal, -shm): the bytes freed. A run that dies keeps about the size of the public
    database there, which counted as used space in the next night's preflight (2026-11-05)."""
    folders = [Path(folder)]
    if (Path(folder) / "oscr_public.db").is_symlink():     # built on the external disk (_heavy_place)
        folders.append(Path(os.path.realpath(Path(folder) / "oscr_public.db")).parent)
    freed = 0
    for where in folders:
        tmp = where / "oscr_public.tmp"
        for leftover in (tmp, Path(f"{tmp}-journal"), Path(f"{tmp}-wal"), Path(f"{tmp}-shm")):
            try:
                size = leftover.stat().st_size
                leftover.unlink()
                freed += size
            except FileNotFoundError:
                pass
    return freed


def public_db(con: sqlite3.Connection, path: Path, report=lambda m: print(m, flush=True)) -> None:
    """A copy of the database without the excerpts of the papers' text, and without the
    text of scripts whose license forbids republishing. The log (dates, requests,
    counts) stays: it quotes no paper. `report` gets one timestamped line per sub-step, so the
    nightly's log says where the time goes.

    Built row by row into an EMPTY database (2026-11-07): the source is attached read-only, each
    public table is created from its own schema and filled with `INSERT ... SELECT` of the rows
    that may leave, then its indexes. Until 2026-11-06 it was a full copy of oscr.db (32 GB on
    2026-11-05) stripped by DELETEs then compacted by a VACUUM: two extra copies of the database on
    the Mac's disk at once, which filled it on 2026-11-05 ("database or disk is full", the night
    lost). Now the disk only ever holds the public database itself (about 14 GB) next to the
    previous one. Same tables, same indexes, same rows as the old way gave (tests/test_public_db.py compares the
    two ways on the same database)."""
    started = time.monotonic()

    def step(what: str) -> None:
        report(f"{time.strftime('%Y-%m-%d %H:%M:%S')} public db (+{(time.monotonic() - started) / 60:.1f} min): {what}")

    con.commit()
    source = next((r[2] for r in con.execute("PRAGMA database_list") if r[1] == "main"), "")
    if not source:
        raise ValueError("public_db needs a database on disk (an in-memory one cannot be attached)")
    tmp = path.with_suffix(".tmp")
    for leftover in (tmp, Path(f"{tmp}-journal"), Path(f"{tmp}-wal"), Path(f"{tmp}-shm")):
        if leftover.exists():
            leftover.unlink()
    # uri=True: the source is attached by a read-only URI (file:...?mode=ro), never written.
    target = sqlite3.connect(tmp.resolve().as_uri(), uri=True, isolation_level=None)
    try:
        _fill_public_db(target, con, source, step)
    finally:
        target.close()
    shutil.move(tmp, path)
    step("done")


def _fill_public_db(target: sqlite3.Connection, con: sqlite3.Connection, source: str, step) -> None:
    try:
        target.execute("ATTACH DATABASE ? AS src", (Path(source).resolve().as_uri() + "?mode=ro",))
    except sqlite3.OperationalError:
        target.execute("ATTACH DATABASE ? AS src", (source,))
    # The same page size and header numbers as the copy had (a backup kept them).
    target.execute(f"PRAGMA main.page_size = {int(target.execute('PRAGMA src.page_size').fetchone()[0])}")
    target.execute(f"PRAGMA main.auto_vacuum = {int(target.execute('PRAGMA src.auto_vacuum').fetchone()[0])}")
    # The build is disposable: rebuilt from scratch on every run, only moved into place at the very end.
    target.execute("PRAGMA main.synchronous = OFF")
    target.execute("PRAGMA main.journal_mode = OFF")
    target.create_function("oscr_mask_emails", 1, lambda t: mask_emails(t) if isinstance(t, str) else t,
                           deterministic=True)
    # The texts archived on the external disk come back into the copy (oscr/textarchive.py).
    textarchive.register(target)
    # One read of the source from the first row to the last: the harvester keeps writing (WAL), the
    # public database is one consistent moment of it, as the backup was.
    target.execute("BEGIN")
    tables = [(n, sql) for n, sql in target.execute(
        "SELECT name, sql FROM src.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")
        if n not in PUBLIC_DB_DROPPED]
    step("schema")
    for _, sql in tables:
        target.execute(sql)
    names = {n for n, _ in tables}

    def columns(table: str) -> list[str]:
        return [r[1] for r in target.execute(f"PRAGMA src.table_xinfo({_q(table)})") if r[6] == 0]

    def has_rowid(table: str) -> bool:
        """A rowid of its own, not an INTEGER PRIMARY KEY column (copied as a column) nor WITHOUT ROWID."""
        listed = target.execute("SELECT wr FROM pragma_table_list WHERE schema = 'src' AND name = ?", (table,)).fetchone()
        if listed is not None and listed[0]:
            return False
        pk = [r for r in target.execute(f"PRAGMA src.table_info({_q(table)})") if r[5]]
        return not (len(pk) == 1 and (pk[0][2] or "").strip().upper() == "INTEGER")

    def copy(table: str, keep: list[str] = (), values: dict[str, str] | None = None) -> None:
        """The rows of `table` for which no removal condition of `keep` holds (each one: a row is
        removed when it is TRUE, as the DELETE ... WHERE it replaces; NULL keeps the row), with
        `values` replacing some columns' values."""
        if table not in names:
            return
        step(f"copy {table}")
        cols = columns(table)
        values = values or {}
        # Each row keeps its rowid (the VACUUM of the old way kept some and renumbered others).
        rowid = ["rowid"] if has_rowid(table) else []
        out = rowid + [_q(c) for c in cols]
        selected = rowid + [values.get(c, _q(c)) for c in cols]
        where = " AND ".join(f"({k}) IS NOT 1" for k in keep) or "1"
        target.execute(f"INSERT INTO main.{_q(table)} ({', '.join(out)}) SELECT {', '.join(selected)} "
                       f"FROM src.{_q(table)} WHERE {where}")

    def has_column(table: str, column: str) -> bool:
        return table in names and column in columns(table)

    # Off-topic papers stay on the Mac (D7), with everything attached to them; so do the records
    # withdrawn at someone's request (Phase 6, `oscr reports accept`).
    target.execute("CREATE TEMP TABLE _pub_off AS SELECT id FROM src.article WHERE on_topic = 'no' OR withdrawn != ''")
    off = "article_id IN (SELECT id FROM temp._pub_off)"
    done: set[str] = set()

    def copy_once(table: str, keep: list[str] = (), values: dict[str, str] | None = None) -> None:
        keep = list(keep)
        if has_column(table, "article_id"):
            keep.insert(0, off)
        copy(table, keep, values)
        done.add(table)

    # No text of a paper leaves: abstracts; the excerpts of the links.
    copy_once("article", ["id IN (SELECT id FROM temp._pub_off)"], {"abstract": "''"})
    copy_once("link", [], {"excerpt": "''"})
    # What accepted removal requests withhold while the record stays (0008): the copies of a
    # paper's scripts, of a repository or of a file (their text, as an unlicensed one), and a
    # paper's tracing map (its matches, its validations, its DOI). The table itself stays on the Mac.
    copy_once("withheld")
    step("withheld")
    held = withheld(target)
    target.execute("CREATE TEMP TABLE _pub_held_repo (repo TEXT)")
    target.executemany("INSERT INTO temp._pub_held_repo VALUES (?)", [(r,) for r in held.repos])
    target.execute("CREATE TEMP TABLE _pub_held_file (repo TEXT, path TEXT)")
    target.executemany("INSERT INTO temp._pub_held_file VALUES (?, ?)", list(held.files))
    target.execute("CREATE TEMP TABLE _pub_held_map (article_id TEXT)")
    target.executemany("INSERT INTO temp._pub_held_map VALUES (?)", [(a,) for a in held.maps])
    held_map = "article_id IN (SELECT article_id FROM temp._pub_held_map)"
    # Development tests (test validations, sandbox DOIs) never leave.
    # A match's symbol (a line of the authors' code) and its evidence terms lose their addresses, as
    # on the site.
    copy_once("alignment", [held_map], {
        "symbol": "CASE WHEN symbol LIKE '%@%' THEN oscr_mask_emails(symbol) ELSE symbol END",
        "evidence": "CASE WHEN evidence LIKE '%@%' THEN oscr_mask_emails(evidence) ELSE evidence END"})
    # The block identifiers (oscr/blocks.py): those of papers in scope whose map was not withheld; a
    # withdrawn block keeps its row on the Mac only (its page on the site says it was withdrawn).
    copy_once("code_block", [held_map, "article_id IN (SELECT id FROM temp._pub_off)", "status = 'withdrawn'"])
    copy_once("validation", [held_map, "proof != 'orcid'"])
    copy_once("card_doi", [held_map, "instance != 'zenodo'"])
    # Availability statements only under an open license (D1).
    step("closed statements")
    closed = [r[0] for r in target.execute("SELECT id, license FROM main.article") if not statement_is_publishable(r[1])]
    target.execute("CREATE TEMP TABLE _pub_closed (id TEXT)")
    target.executemany("INSERT INTO temp._pub_closed VALUES (?)", [(i,) for i in closed])
    copy_once("statement", [], {"text": "CASE WHEN article_id IN (SELECT id FROM temp._pub_closed) THEN '' ELSE text END"})
    # Who corrected a record (Phase 6) stays on the Mac: the pages say "a correction by a verified
    # author", never who.
    copy_once("field_provenance", ["entity = 'article' AND entity_id IN (SELECT id FROM temp._pub_off)"],
              {"source_ref": "CASE WHEN source IN ('author', 'maintainer', 'submitter') THEN '' ELSE source_ref END"})
    copy_once("log", ["json_valid(details) AND json_extract(details, '$.article') IN (SELECT id FROM temp._pub_off)"])
    for table in [n for n, _ in tables if n not in done and has_column(n, "article_id")]:
        copy_once(table)
    # What only off-topic papers (or nothing) pointed at goes too: repositories, their files
    # and facts, datasets, people and funders no paper in scope names.
    copy_once("repository", ["repo NOT IN (SELECT repo FROM main.link)"])
    orphan = "repo NOT IN (SELECT repo FROM main.repository)"
    step("unverified licences")
    unverified = [r["repo"] for r in con.execute("SELECT * FROM repository WHERE redistributable IN ('yes', 'with_conditions')")
                  if not copyable(con, r)]
    target.execute("CREATE TEMP TABLE _pub_unverified (repo TEXT)")
    target.executemany("INSERT INTO temp._pub_unverified VALUES (?)", [(r,) for r in unverified])
    # The licence audit's rule (`copyable`): a license that allows redistribution, verified by the
    # repository's own license file or its record; email addresses in the scripts' text hidden, as on
    # the site.
    unlicensed = "repo IN (SELECT repo FROM main.repository WHERE redistributable NOT IN ('yes', 'with_conditions'))"
    held_text = ("(repo IN (SELECT repo FROM temp._pub_held_repo) OR "
                 "(repo, path) IN (SELECT repo, path FROM temp._pub_held_file))")
    not_verified = "repo IN (SELECT repo FROM temp._pub_unverified)"
    notes = {"lic": _lit(NOTE_LICENSE), "held": _lit(NOTE_WITHHELD), "unv": _lit(NOTE_UNVERIFIED)}
    step("email masking")
    copy_once("file", [orphan], {
        "text": f"CASE WHEN {unlicensed} OR {held_text} OR {not_verified} THEN NULL "
                "WHEN text IS NULL THEN oscr_mask_emails(file_text(text, archived)) "
                "WHEN text LIKE '%@%' THEN oscr_mask_emails(text) ELSE text END",
        "note": f"CASE WHEN {unlicensed} THEN {notes['lic']} WHEN {held_text} THEN {notes['held']} "
                f"WHEN {not_verified} AND {textarchive.HELD} THEN {notes['unv']} ELSE note END",
        # The copy holds the text itself: nothing in it points to this Mac's archive.
        "archived": "''"})
    for table in ("alive_check", "repo_feature", "repo_tool", "script_manifest"):
        copy_once(table, [orphan])
    step("orphan datasets, authors, funders, journals, topics")
    copy_once("dataset", ["id NOT IN (SELECT dataset_id FROM main.paper_dataset)"])
    copy_once("author", ["orcid NOT IN (SELECT orcid FROM main.paper_author)"])
    copy_once("funder", ["id NOT IN (SELECT funder_id FROM main.grant_award)"])
    copy_once("journal", ["id NOT IN (SELECT journal_id FROM main.article)"])
    copy_once("topic", ["id NOT IN (SELECT topic_id FROM main.paper_topic)"])
    copy_once("institution")
    for table in [n for n, _ in tables if n not in done]:
        copy_once(table)
    # OpenAlex's institutions that no paper in scope names (paper_author.ror holds ROR ids, or
    # {"id": …} objects: both are found by the id's text).
    step("orphan institutions")
    if "institution" in names and "paper_author" in names:
        _drop_unnamed_institutions(target)
    target.execute("DROP TABLE IF EXISTS main.withheld")
    names.discard("withheld")
    step("indexes")
    for sql in [s for t, s in target.execute(
            "SELECT tbl_name, sql FROM src.sqlite_master WHERE type = 'index' AND sql IS NOT NULL ORDER BY rowid")
            if t in names]:
        target.execute(sql)
    if "sqlite_sequence" in {r[0] for r in target.execute("SELECT name FROM main.sqlite_master")}:
        target.execute("DELETE FROM main.sqlite_sequence")
        target.execute("INSERT INTO main.sqlite_sequence SELECT * FROM src.sqlite_sequence WHERE name IN "
                       f"({','.join(_lit(n) for n in sorted(names))})")
    target.execute(f"PRAGMA main.user_version = {int(target.execute('PRAGMA src.user_version').fetchone()[0])}")
    target.execute(f"PRAGMA main.application_id = {int(target.execute('PRAGMA src.application_id').fetchone()[0])}")
    target.execute("COMMIT")
    target.execute("DETACH DATABASE src")
    # A single-file database (no -wal) for sql.js / Datasette Lite.
    target.execute("PRAGMA journal_mode = DELETE")
    free = target.execute("PRAGMA freelist_count").fetchone()[0] * target.execute("PRAGMA page_size").fetchone()[0]
    step(f"built, {free / 1e6:.0f} MB of free pages left inside (no VACUUM)")


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _lit(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"
