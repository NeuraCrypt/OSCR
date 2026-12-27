# The AI and computer science harvester

A second harvester reads the papers of arXiv's AI and computer science categories, in its own
database, beside the neuroscience harvester (which reads Europe PMC and is
unchanged). The full plan, in ten phases, was written on 2026-12-13 and accepted by the owner that
day: the first wave of categories (cs.LG, cs.AI, cs.CL, cs.CV, cs.NE, stat.ML), the database in
`/Volumes/Expansion/OSCR-heavy/cs/` (until 2026-12-27: see "One transfer a night" below), a fixed window from 08:00 to 14:00 (Chicago; replaced the same day by the owner's rule "all the time,
except at the nightly's critical moments", below), new papers first
then 2025 then older years, the same GitHub token under a shared quota, arXiv's DOI as a paper's
main name, nothing published on the site before phase 8.

## Phase 1: reading arXiv

Only the harvest's first step is new. A paper read from arXiv is written as JATS, the format Europe
PMC gives, so judging the links, verifying the repositories, concluding, the Code and Paper matches
and the enriched record run unchanged.

| Piece | File | What it does |
| --- | --- | --- |
| The list | `oscr/sources/arxiv.py` | arXiv's OAI-PMH, format `arXivRaw`, by category set and datestamp: id, every version with its date, title, authors, categories, comments, journal reference, published DOI, license, abstract. |
| The web page | `oscr/arxivhtml.py` | arXiv's LaTeXML page of the latest version, read with the standard library (no script runs): sections, paragraphs, footnotes after their paragraph, links, monospace, figures and tables by caption, acknowledgements, references with their authors' family names. |
| The source | `oscr/latexsrc.py` | The e-print (a gzipped file or tar), when there is no page or it has fewer than 3 paragraphs: the main file with its `\input`s, `\url`, `\href`, `\footnote`, sections, captions, `\bibitem`s or the `.bbl`. Comments, equations and listings are dropped. Nothing is compiled. |
| The JATS writer | `oscr/jatsbuild.py` | The small JATS both readers write. |
| The text door | `oscr/sources/texts.py` | `arxiv:<id>` reads the JATS kept in the cache; anything else, Europe PMC. Used by the harvest, the matches and the enrichment. |
| The pass | `oscr/arxivharvest.py` | Per category, from its cursor less one day; a paper whose latest version was read is skipped; a withdrawn one is logged, never read. |
| The record | migration `0013_arxiv.sql` | `arxiv_record`: version, versions and dates, categories, comments, journal reference, published DOI, license URL, abstract, how the text was read (`html`, `latex`, `none`). Never in the public database (`catalog.PUBLIC_DB_DROPPED`). |

**arXiv's rules** (read 2026-12-12 on info.arxiv.org): one request every three seconds for all of
arXiv's hosts together (`net.HOST_GROUPS`, one clock), one connection at a time, metadata CC0, the
papers' text kept for research and never served, no claim that arXiv endorses the registry.

**What phase 1 leaves out, on purpose.**

- No email address is read from arXiv's pages. Collecting the authors' contacts from arXiv would
  change `/privacy/` in the same commit: it is left for the phase that publishes.
- The PDF fallback (links of the PDF only) needs a PDF library: left for later.
- Two names are to check on the Mac before the trial: the set names (`oscr arxiv sets` lists
  them; `stat:stat:ML` is a guess from arXiv's `group:archive:CATEGORY` rule), and whether the web
  pages answer at `arxiv.org/html/` for a programme (arXiv asks programmes to use
  `export.arxiv.org` for its interfaces).

## Phase 2: the record of an AI paper

`oscr/aipaper.py`, migration `0014_ai_venue.sql`, tests `tests/test_aipaper.py`.

- **Its areas.** A paper read from arXiv is classified by arXiv's own categories, with their
  official names (`aipaper.AREAS`). The neuroscience rules of `oscr/classify.py` are not used for
  it, since they count the "neurons" of a network as off-topic. The paper is on topic when one of
  its categories is harvested (`OSCR_ARXIV_CATEGORIES`, the first wave by default). Every category
  becomes a `paper_category` row of the facet `arxiv_area`. The owner's own label still wins.
- **Where it was published** (`ai_venue`, one row per paper). The first answer wins, in this order:
  the journal reference the authors gave arXiv; the published DOI they gave, read on Crossref;
  DBLP, by the exact title and the first author's family name (DBLP's own arXiv copies, "CoRR", are
  skipped); the authors' comments ("Accepted at NeurIPS 2025"). The comments alone give
  `accepted`, `workshop` or `submitted`, never `published`. `submitted` ("under review") is kept
  but never shown as the paper's venue. About 50 venues are known by name (`aipaper.VENUES`).
- **When the network is asked.** The authors' words are read with the paper, with no request.
  Crossref and DBLP are asked by their own pass, `oscr arxiv venues`, at most once every 30 days a
  paper until a publication is found, the oldest papers first (the likeliest to be published).
  DBLP is asked at most once every 2 seconds and cached a month.
- **The AI tools in the code.** 51 tools were added to `oscr/vocabulary/tools.json` (Hugging Face
  libraries, vLLM, DeepSpeed, FlashAttention, JAX's Flax and Optax, timm, Detectron2, Ultralytics,
  LangChain, Weights & Biases, Hydra, Gymnasium, Ray, Faiss, the LM evaluation harness, and
  others). The repositories of the neuroscience papers are read with the same list, so they gain
  these tools too.
- `ai_venue` stays out of the public database until the AI papers join the site (plan phase 8).

## Phase 3, first part: sharing GitHub with the neuroscience harvester

`oscr/net.py` (`QuotaLedger`, `Client(github_interval=, ledger=)`), `oscr/cli.py` (`_github_pace`),
tests `tests/test_quota_ledger.py`.

- **One counter for one token.** Every answer of GitHub's REST API says how many requests are left
  in the hour and when the hour starts again. Both harvesters use the same token, so they read the
  same counter. Each one writes the latest numbers in a small file, `~/.config/oscr/github-quota.json`
  (`OSCR_GITHUB_LEDGER`), at most every 5 seconds. The search API has its own quota and is not
  counted.
- **The reserve.** `oscr arxiv` stops asking GitHub while 3,000 requests or fewer are left
  (`OSCR_CS_GITHUB_RESERVE`), until the hour starts again. Those 3,000 are kept for the
  neuroscience harvester. A caller that can do without GitHub is told "quota spent" at once; the
  others wait for the new hour.
- **The pace.** `oscr arxiv` asks GitHub at most once every 2.5 seconds (`OSCR_CS_GITHUB_INTERVAL`),
  so at most 1,440 requests an hour. The neuroscience harvester keeps its 0.8 seconds.
- **ETag.** A GitHub answer kept in the cache keeps its ETag. When the copy is past its time, it is
  asked again with `If-None-Match`; GitHub answers 304 when nothing changed, and a 304 does not count
  against the quota. Both harvesters gain this.

## Phase 3, second part: less waiting, less cloning

- **Reading ahead** (`arxivharvest._ahead`, `PREFETCH` = 3). While the main thread scans a paper
  (git clones, GitHub, Crossref, Software Heritage), a second thread fetches the web page or the
  source of the next 3 papers. The two threads share the client's clock, so arXiv still sees one
  request every 3 seconds. A scan waits for its own paper's fetch, so a page is never asked twice.
  The database stays in the main thread. Without a cache or a sources folder, nothing is read ahead.
- **An unchanged repository is not cloned again** (`repos.verify_git(known_commit=)`,
  `harvest._known_commit`). When a repository is checked again, `git ls-remote` gives its latest
  commit. When it is the commit whose files are already stored, nothing is cloned: only "alive" and
  the commit are written, and the stored files, license and README stay. Both harvesters gain this.
- Left for later, since the two parts above take most of the waiting away: a job queue per stage
  and GraphQL for several repositories in one request.

## Phase 4: the daily task on the external disk

- **`oscr arxiv run`** (`arxivharvest.run_window`): the owner's rule of 2026-12-13, "it works all the
  time, except at the critical moments". The first real day (13/12) showed why: the nightly
  publication ran from 04:17 to 13:30, so a window from 08:00 to 14:00 left it 30 minutes.
  - **A critical moment** (`critical_moment`) is the nightly publication holding its lock
    (`data/state/nightly.lock`) while it runs preflight, archive, export, deploy (the site's build and
    its upload), backup, or any step not named below.
  - **The calm steps** (`CALM_STEPS`): reconcile, search, community, contacts, forge, linkfeeds, and,
    since the harvest left the external disk (2026-12-27), dataset, scripts, outreach and swh. The AI
    harvester works beside them.
  - The nightly's step is read from the main checkout's `data/state/cycles.db`, opened read only.
    Between two steps, or when that file cannot be read, the moment counts as critical.
  - During a critical moment it waits 10 minutes at a time. Otherwise it runs one pass over the
    categories, then asks Crossref and DBLP about up to 500 papers, then Hugging Face, then gives an
    hour to the older papers and Papers with Code's links, and starts again. A pass stops as soon as a
    critical moment begins (looked at once a minute).
  - `--until HH:MM` (`OSCR_CS_UNTIL`) still ends the work at a fixed hour; empty, the default, never.
- **The launchd task** `org.oscr.cs-harvester` (`tools/org.oscr.cs-harvester.plist`): kept alive
  (`KeepAlive`, `PathState` on `oscr.ready` in its folder), started again after a crash at most every 2
  minutes, at low priority. Its database, cache and clones are in the main checkout's `data/cs/`
  (`OSCR_CS_HOME`), its log in
  `~/Library/Logs/oscr/cs-harvester.log`. It is installed apart, only when asked:
  `tools/install_mac.sh --cs` (and `--cs-uninstall`); installed again, the task follows the new rule.
- **From a worktree of its own.** The AI harvester may run from `~/OSCR-cs`, a git worktree at
  its branch, so the main checkout (`~/OSCR`, the nightly's) is not touched before the merge. It
  then watches the main checkout's nightly lock, named by `OSCR_NIGHTLY_LOCK` (the installer writes
  it in the task).
- **One transfer a night** (`oscr/cstransfer.py`, the owner's rule of 2026-12-27: the external disk
  never works without a pause). The harvest works on the internal disk only. At the nightly's first
  critical moment, while the publication works the external disk too, what is heavy goes to
  `/Volumes/Expansion/OSCR-heavy/cs/` (`OSCR_CS_HEAVY`): every script's text, into a sealed and checked
  segment (`archive/texts/`, about 3 times smaller); the cache's answers older than 3 days; a checked copy
  of the database (`backup/`, the two latest). With no publication for two days, it is done anyway; under
  20 GB free on the internal disk, the harvest waits. `oscr arxiv transfer` does it by hand.
- **Without the external disk** the harvest goes on, and the transfer waits for it: no folder is ever
  made under its name.
- **Moving a database made before 2026-12-27**: stop the task, copy `oscr_cs.db` to `data/cs/`, run
  `oscr ... arxiv transfer`, then `PRAGMA auto_vacuum = INCREMENTAL; VACUUM;`, then
  `tools/install_mac.sh --cs`.

## Phase 6, first part: the AI facts of a paper's code

`oscr/aifacts.py`, migration `0015_ai_fact.sql`, tests `tests/test_aifacts.py`. One row per arXiv
paper in `ai_fact`, out of the public database until phase 8.

- **Code promised, then delivered or not.** The first sentence of the paper's own text (paragraphs,
  footnotes, abstract) that promises its code ("Code will be released", "upon acceptance", "coming
  soon") is kept, at most 200 characters. It must name code (code, implementation, models,
  weights...). A past fact ("has been released") is not a promise. The promise is then set beside
  the harvest's verdict: `delivered` (the repository is alive with scripts), `empty` (it answers
  without a script), `dead` (it no longer answers) or `missing` (no repository).
- **Time to code.** Days from the first arXiv version to the creation of the code repository
  (GitHub's `created_at`, asked once a repository, cached a week, never past the reserve of the
  shared quota), and to its latest commit. Negative when the repository came first.
- **Hugging Face.** How many models and datasets cite the paper (their card's tag `arxiv:<id>`),
  with the 20 most downloaded names. Asked once a month a paper, the newest first, after the venues
  in `oscr arxiv run`.
- **Reproducibility facts** (`aifacts.reproducibility`, columns `repro` and `repro_score`): eight
  yes-or-no facts about the living code repository, from its file list and the texts stored now
  (never run, never read from the archive during the day): an environment file, a run command in
  the README, pretrained weights (a weights file or a link to them), instructions to get the data,
  configuration files, a fixed random seed in the code, tests, a license. The score counts them.
- Left for later: the code lineage (forks and reuse between papers).

## Phase 7: the backfill, and Papers with Code's frozen links checked again

`oscr/pwc.py`, migration `0016_pwc.sql`, tests `tests/test_pwc.py`.

- Papers with Code shut down in July 2025. Its last links were saved by Hugging Face as the public
  dataset `pwc-archive/links-between-paper-and-code` (about 300,000 links). Nobody checks them now.
- `oscr arxiv pwc-import` reads the dataset (Hugging Face's Parquet listing, or `--file` with a
  Parquet, JSON or JSON-lines copy) into `pwc_link`: the arXiv id, the repository, and Papers with
  Code's own flags (official, mentioned in the paper, framework). Only forge links with an arXiv id
  are kept. Imported again, a row keeps its check.
- `oscr arxiv pwc-check` checks each repository once with `git ls-remote`, like the harvest: no
  GitHub API request, so no quota. One repository a second, official links first. A network failure
  is never written as "gone". Checked again after 90 days.
- In `oscr arxiv run`, the hour after each pass goes first to the backfill (below), then to these
  links, then to rest.
- **The backfill** (`arxivharvest.backfill`, `oscr arxiv backfill`): the papers before the first
  pass, month by month, from this month back to `--back-to` (`OSCR_CS_BACK_TO`, 2025-01 by default:
  the owner's order, 2025 first; move it back for the older years). The month is arXiv's datestamp,
  the day a paper last changed. One cursor per category (`arxiv-backfill:<category>`); an
  interrupted month is read again; a paper already read costs nothing.
- `oscr arxiv pwc-stats` gives, per year of the paper, the links checked, alive and gone, official
  links apart. This is the first public figure of the plan; publishing it is the owner's step.
- `pwc_link` stays out of the public database.

## Trying it on the Mac (without touching the neuroscience database)

```sh
cd ~/OSCR
mkdir -p data/cs-try
.venv/bin/python -m oscr --db data/cs-try/oscr_cs.db \
  --cache data/cs-try/cache --clones data/cs-try/clones \
  --no-records arxiv sets
.venv/bin/python -m oscr --db data/cs-try/oscr_cs.db \
  --cache data/cs-try/cache --clones data/cs-try/clones \
  --no-records arxiv read 2501.01234
```

`arxiv pass --max 20 --categories cs.LG` reads twenty papers of one category. The GitHub pace is
still the first harvester's (0.8 s): the shared quota ledger is phase 3, so a long pass waits for it.

`arxiv venues --max 50` asks Crossref and DBLP about fifty papers.
`arxiv pwc-import` then `arxiv pwc-check --max 200` then `arxiv pwc-stats` give a first figure.
