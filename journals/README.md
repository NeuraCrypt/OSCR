# OSCR Journals

OSCR's peer review branch: independent, signed review of the link between a paper and its code
(plan of 2026-12-14). A separate application, on its own subdomain, with its own database and its
own stylesheet. It never goes through the registry's nightly publication, and the registry's site
keeps `science.css` (its own rule, unchanged).

- `oscr/findings.py` (phase 1): the findings engine, rules only (`docs/CODE_REVIEW_FINDINGS.md`).
- `oscr/secondread.py` (phase 2): a local model's second reading of the flagged findings.
- `oscr/dossier.py` (phase 3): the review dossier of one paper, the cards a reviewer answers
  (`oscr findings dossier --doi D --out dossier.json [--controls labelled.csv]`), its key apart, the score.
- `journals/ui/`: the interface, with the structured review page (`review.html`, `review.js`).

## The interface: locked on 2026-12-14 (the owner's decision)

The owner chose the name and the interface on 2026-12-14 and asked for them to be locked. Changing
any rule below needs the owner's word; `tests/test_journals_ui.py` fails when one is broken.

- **J-1. The name is `OSCR Journals`**, written once, in `journals/ui/config.json` (`name`). Every page
  reads it from there; it is never hard-coded.
- **J-2. The base is Elements**, Springer Nature's design system (`@springernature/elements`, MIT
  licence), **pinned to an exact version** (`0.0.1-alpha.24`, an alpha: a new version is adopted by hand,
  after looking at the pages). Handlebars and Sass are pinned too, and `package-lock.json` is committed.
- **J-3. The components are Elements' own templates**, rendered with OSCR's data (`build.js`): the
  hero, the breadcrumbs, the cards, the buttons, the tags, the status messages, the footer and the
  layouts. A need Elements does not cover gets a rule in `theme.scss`. The masthead and its menu of four
  groups are the journal's own markup (`site.js`), since Elements' header has no journal menu
  (decided with the public site's plan, 2026-12-14).
- **J-4. One stylesheet, `journals/ui/theme.scss`**: Elements' `nature` theme for the structure, then
  OSCR's identity on top. No other style source.
- **J-5. OSCR's identity, never Nature's**: the OSCR wordmark, OSCR's blue (`#073f8c`), no Springer
  Nature or Nature logo, name or colour as an identity. A page must never pass for nature.com.
- **J-6. Open fonts only**: Lora for headings and long text, Source Sans Pro for the interface, both
  under the SIL Open Font License. **Harding**, Nature's paid font, ships inside the Elements package:
  its licence is not the code's MIT licence, so it is never copied, declared or named in a stylesheet.

- **J-7. Images** (the public site's plan, decided 2026-12-15): only drawings the journal makes itself,
  a figure of a reviewed paper under CC BY or CC0 with its credit line (never ND or NC), and photos of
  people given with their consent. No stock photo and no generated picture.
- **J-8. Nothing invented**: no impact factor, no "indexed in", no ISSN, no partner, no number the
  database does not hold. Figures shown on the site are counted from the database.

## The public site's fixed pages

The About, Policies, For authors, For reviewers, Press, Terms and Accessibility pages are Markdown files
in `journals/content/pages/`, each with a front matter (`path`, `title`, `lede`, `crumbs`, `draft`).
`build.js` renders them inside the site's masthead and footer (`site.js` has the menu, `nav.js` folds
it on a phone). The build stops when a page links to a file that was never built. `share.png`, the
picture a shared link shows, is drawn by `make_share.py`.

## Images (the public site's plan, phase 2)

- **Drawings** (`journals/ui/drawings.js`): the five steps, the four levels and the seal, inline SVG written at
  build time with the page's fonts, a title and a description for screen readers, and a tall version of the
  steps for a phone. A content page places one with `{{drawing:steps}}` on its own line.
- **The map of a report** (`journals/worker/map.ts`, `/reports/<id>/map.svg`): the settings the paper states on
  the left, the code's files on the right; blue line, same value; orange line and box, a different value;
  dotted line, only in the code; no line, not found. Problems first, then the matches grouped by file.
- **The figure of the reviewed paper** (`journals/worker/figures.ts`, migration `0004_figures.sql`,
  `oscr/journalsfigure.py`): only CC BY or CC0, read from the article's own licence; the Mac takes the first
  figure from Europe PMC's open-access copy, resizes it with macOS's `sips` (at most 1200 pixels wide and
  700 KB) and sends it with its token; one a report, in Workers KV, served at `/figures/<id>` with its credit
  line. `oscr journals intake` runs `oscr journals figures` after the submissions (`OSCR_JOURNALS_FIGURES=0`
  stops it).

## Reports (the public site's plan, phase 4)

- **Each report has its own address**, `/reports/OSCR-CR-YYYY-NNNN/`, written by the Worker
  (`journals/worker/reportpage.ts`) into the built shell `templates/report.tmpl`: the whole report in the page,
  six parts (summary, findings, the authors' answers, the reviews, cite, certificate and badge), Google
  Scholar's `citation_*` tags, the canonical address, a plain citation and its BibTeX. The old
  `report.html?id=` moves there for good (301). The paper's figure, when there is one, is the page's share
  picture; otherwise `share.png`.
- **The lists**: all reports with a level filter (`/api/reports?level=`), the collections (one today, EEG and
  MEG), the archive by year and month, and the search, run in the browser when the form is sent, over
  `/api/reports/all`. `/sitemap.xml` (the Worker) lists the fixed pages (`site-pages.json`, written by the
  build) and every report; `robots.txt` points to it.

## People (the public site's plan, phase 5)

- **The Editors page** (`journals/content/pages/editors.md`) names the founding editor.
- **Photos, by consent** (`journals/worker/photos.ts`, migration `0005_photos.sql`, `photo.js` on the account
  page, `editor-photos.html` and `editor-photos.js` for the editor): a reviewer, an alumnus or an editor sends
  a picture of at most 300 KB; it is shown on the reviewers' page (`/photos/<orcid>`) only once an editor
  approves it; a refused one is deleted; the person deletes theirs at once from the account page. Without a
  photo, the page shows the initials. The privacy page says so.
- **Cohort portraits** (`journals/content/portraits/`): public domain or CC0 only, from Wikimedia Commons,
  each checked by hand; the build refuses any other. None is checked yet.

## News, alerts, metrics, contact (the public site's plan, phase 6)

- **News** (`journals/content/news/YYYY-MM-DD-<slug>.md`): one page each at `/news/<slug>/`, the list at
  `/news/`, the 3 latest on the home page, and the feed `/news.xml`. A news item says only what is true on
  its date (J-8).
- **Alerts** (`/alerts/`): two feeds, `/feed.xml` (the reports) and `/news.xml`. No newsletter at launch (the
  owner's decision of 2026-12-15).
- **Journal metrics** (`/about/metrics/`): read from `/api/stats` each time the page opens; no impact factor.
- **Contact** (`/contact/`, `journals/worker/contact.ts`, migration `0006_messages.sql`, `contact.js`,
  `editor-messages.html` and `editor-messages.js`): every message goes to the editors' desk, never by email.
  A signed-in person sends with the session's CSRF token and reads the answer in the account. A visitor who
  does not sign in may write only when Cloudflare Turnstile is set (the Cloudflare secrets
  `TURNSTILE_SITE_KEY` and `TURNSTILE_SECRET_KEY`, never in a committed file), and gets no private answer.
  No email address is accepted in a message. Limits: 5 messages a day a person, 50 a day from visitors.
  A closed message is deleted 12 months after it is closed.

## Building

```
cd journals/ui && npm ci && npm run build      # dist/: site.css, the fonts, the example pages
```

The example pages (`index.html`, the journal's home; `report.html`, a code review report) carry a
banner saying that every paper, name and number on them is invented.

## The structured review page (phase 3)

The owner's decision (2026-12-14): **comparing a value of the paper with a value of the code is the
machine's work, never a question for a human** ("un LLM peut le vérifier en une seconde, ce n'est pas le genre
de questions qu'on donne à un humain"). The rules propose, the local model confirms (`oscr/secondread.py`).
The human gives what only a researcher can give.

`review.html` shows one paper's dossier (`oscr findings dossier`, format `oscr-journals-dossier-2`):

1. **What the machine checked**: every fact (differences, values not found, matches, settings the paper states
   and the code never sets, settings the code applies and the paper never states), each with its evidence
   (the paper's own sentence, the code's lines). The reviewer may mark any fact "the machine is wrong here",
   with a reason. Nobody is asked to redo the comparison.
2. **Your judgement**: four kinds of questions, one at a time, each with its answers and a written
   justification (at least `rules.justification_min_words` words):
   - `impact`, one per difference inside an aligned pair that the local model did not rule out: can it
     change a result of the paper? (no / a detail / a main result / the machine is wrong / cannot tell);
   - `missing`: is a step of the analysis described in the Methods missing from the repository?
   - `method`: is the statistical test or the processing right for this design? (the paper's statistics
     paragraphs are shown);
   - `reproducible`: could a researcher of the field redo the main analysis from this repository? (the
     repository's files are listed, with its README or its absence).
   A value missing from the whole code stays a fact and is not asked about: the rules too often misread it
   (rules-v2 check on 60 unseen papers: 0 of 25 right).
3. **The end**: the score, a signed assessment (`rules.assessment_words`), the problems the machine missed,
   the reviewer's name, the honour code. "Finish my review and download it (PDF)" sends the review (online)
   and downloads it as a PDF made in the reviewer's browser (`ui/reviewpdf.js`): an A4 page in the style of a
   LaTeX article (the score, the assessment, each answer with its justification, the problems missed, every
   fact of the machine with the paper's sentence and the code's lines, the signature), in Lora and Source Sans
   Pro embedded as TrueType (the build unpacks the WOFF2 files with `wawoff2`; only the letters used are kept),
   the code in Courier. The PDF library (`pdf-lib` and `@pdf-lib/fontkit`, MIT, pinned) is in `dist/vendor/`
   and loaded only on that click. After the end, "Download my review (PDF)" makes it again. Offline (the
   example or a dossier file), the review is also a data file (`oscr-journals-review-2`, JSON).

The score (`dossier.score`, the same in `review.js`): each match the machine found is worth 1 point; each
question its weight (1 for `impact`, 3 for the three questions about the whole paper) times the points of
the answer (1, 0.5 or 0). "I cannot tell" and "the machine is wrong" are out of the score and lower the
coverage. The time on each question is kept; everything is saved in the browser (`localStorage`).

- The dossier comes from `?dossier=<address on the same site>`, from a file the reviewer opens, or, with
  neither, the invented example `demo-dossier.json` (marked as invented on the page).
- The script writes every text of the dossier as text, never as markup, asks for nothing but the dossier,
  and opens no browser dialog.
- Hidden control cards (plan part 5) are left out of this version: a question of judgement has no single
  true answer known in advance. Quality comes from two independent reviewers and their agreement, and from
  the facts they mark wrong, which the editor reads.

## Online: the journals' own Worker (built 2026-12-14, not deployed until the owner runs the setup)

A separate Cloudflare Worker, `oscr-journals` (`wrangler.toml` here), with its own D1 database
`oscr_journals` (`migrations/d1-journals/`) and its own pages (`ui/dist`, served as static assets). The
registry's Worker, its site, its databases and its nightly are never touched. Free plans of Workers and D1.

**Who does what.** Sign-in by ORCID only (scope `openid`: no email address is asked for, read or kept;
`worker/auth.ts` reuses the registry's own sign-in modules, `website/worker/account/`). The session is a
cookie; the database keeps its SHA-256 only. Every POST needs the journals' own Origin and the session's
CSRF token. Editors are the ORCID iDs of the secret `EDITOR_ORCIDS`.

| Page | For | What it does |
|---|---|---|
| `index.html`, `reports.html`, `report.html?id=`, `team.html` | anyone | the published reports (frozen at publication), their badge, the listed reviewers by cohort |
| `apply.html` | anyone signed in | the long application (8 answers, each with its minimum of words, the languages read, 3 commitments, optional sponsor); its questions are readable without signing in |
| `account.html` | anyone signed in | your role, your reviews, "Give me a paper to review", your papers that have a dossier |
| `author.html?id=` | an author of the paper (ORCID iD in `paper.authors_orcid`) | answer each finding: during 14 days for a submitted paper, until the editor closes the review for a registry one |
| `review.html?id=` | an assigned reviewer | the review page online: each answer recorded once and never changed, timed by the server's clock, the authors' answers shown beside the facts, the signed review sent at the end |
| `editor.html` | an editor | open a dossier file, move it authors -> review -> decided, assign reviewers (in term, never an author), read every answer side by side with the agreement, publish (level 1 machine-checked, level 2 with two finished reviews and a summary of 30 words or more), decide applications (accepted: a named cohort, 6 months), create cohorts |
| `privacy.html` | anyone | what the journals keep, and who to ask |

**Independence.** A reviewer reads only the dossiers assigned to them and only their own answers; the authors'
answers reach the reviewers once the editor opens the review. **A published report** holds the paper's own
sentences only under an open licence (decision D1), the code's place (file and line) but never its lines,
the authors' answers, the signed reviews, the editor's summary and signature, the score and the agreement.

**Routes**: `worker/index.ts` (public), `auth.ts`, `review.ts`, `people.ts` (application, authors),
`editor.ts`, `public.ts` (reports, team, badge `/badge/OSCR-CR-YYYY-NNNN.svg`). Score and agreement:
`score.ts`, the same as `oscr/dossier.py` and `review.js`.

**Tests**: `cd journals/worker && node --experimental-strip-types --no-warnings --test "tests/**/*.test.ts"`
(an in-memory SQLite from the real migrations, ORCID mocked). A local copy for a browser:
`node --experimental-strip-types --no-warnings tests/dev.ts /tmp/cookies.json` (seeded with an editor, two
reviewers, a candidate, one published report and one dossier under review; never deployed).

**Putting it online (the owner, once)**: `sh tools/setup_journals.sh`. It builds the pages, creates the
database and writes its id into `wrangler.toml`, deploys, makes `SESSION_KEY`, asks for the ORCID client id
and secret (pasted, never shown; the registry's ORCID application can serve once its redirect addresses
include `https://<journals address>/api/auth/orcid/callback`), `ORCID_ISSUER` and `EDITOR_ORCIDS`. The
address is `journals.openscicode.org` (one line of `wrangler.toml`, decided 2026-12-14); the ORCID
application lists its callback, `https://journals.openscicode.org/api/auth/orcid/callback`.

**Online since 2026-12-14** at https://journals.openscicode.org (first at
https://oscr-journals.yannbellec-b.workers.dev, which still answers; database `oscr_journals`,
id in `wrangler.toml`). The sign-in needs an ORCID application on the real ORCID (orcid.org): the registry's
own application is on ORCID's sandbox, where real iDs do not exist.

**Added the same day**:
- **Training reviews** (`migrations/d1-journals/0002_training.sql`): a new reviewer finishes 3 supervised
  training reviews (`assign` with `training: true`, on any dossier, even a published one) before any real
  one; the editor writes each a note (`/api/editor/feedback`), read by the trainee only. A training review
  never counts in a score, an agreement or a report.
- **The certificate** (`certificate.html?id=`): one page to print or save as PDF, from the frozen report.
- **The standard** (`standard.html`): how a review is made and scored, version 1.1, the honour code; its
  questions come from the dossier format, held equal to `oscr/dossier.py` by a test.
- **Zenodo DOIs** (`oscr journals deposit`, `oscr/journalsdoi.py`): each level-2 report, resource type
  peer review, relation `Reviews` to the paper, creators the reviewers with their ORCID iDs, the editor a
  contributor. Sandbox by default; only a real DOI is written back (`POST /api/mac/zenodo`, the Mac's token
  `org.oscr.journals-mac` = the Worker's secret `MAC_TOKEN`, made by the setup script). Level 1 never.
- **Public figures** (`/api/stats`, on the home page) and an **Atom feed** of the reports (`/feed.xml`).

- **Dossiers from the Mac** (`oscr journals upload FILE...`, `POST /api/mac/dossier` with the Mac's token):
  checked like the editor's upload; one open dossier a paper (a second waits until the first is published).
- **Editors review** without a reviewer's term or training: they set the standard the training teaches. A
  level-2 report still needs two finished reviews.

- **Authors submit** (the owner's decision of 2026-12-14): `submit.html`, signed in with ORCID, a PDF or a
  Word .docx (at most 20 MB) and the address of a public repository (GitHub, GitLab, Bitbucket, Codeberg),
  an optional DOI (without one the paper is `OSCR-SUB-<n>`), whether the report may quote the paper (CC BY),
  three commitments. The file waits in Workers KV (`FILES`, free plan) until the Mac takes it:
  `oscr journals intake` every hour (`tools/org.oscr.journals-intake.plist`, `oscr/journalsintake.py`) reads
  it as text (Word's own paragraphs and headings, or the PDF's lines joined back, pypdf), writes a small JATS
  document so the alignment and the findings engine read it unchanged, reads the repository's scripts the
  harvester's way (nothing runs), and sends the dossier with the submitter as the author; the Worker then
  deletes the file. A submission the machine cannot read is closed with a sentence the author can act on.
  At most 3 open submissions a person, 5 a day.
- **On the Mac, the external disk rests** (the owner's rule of 2026-12-27; `oscr/journalstransfer.py`): the
  two tasks work in one folder of the internal disk, the main checkout's `data/review` (`findings.db`,
  `sample.csv`, `submissions/`). Once a night, while the nightly publication holds its lock, `oscr journals
  intake` copies what changed there to `OSCR-heavy/review`; two days without a publication, it copies
  anyway. The dossiers of `oscr journals pick` stay on the external disk: they are only read by hand.
  The scripts' texts that left the harvester's database are read from the archive there (`oscr/textarchive.py`,
  the same file as on main); a paper whose code cannot be read waits for the next night, it is never written
  as a paper without code. The local model is asked once before anything is read for it: when other programs
  keep it busy, the external disk stays at rest.
- **Emails to the authors who submit**, and to them only (`journals/worker/mail.ts`): received, findings
  ready, report published (or closed, with the reason). Through Resend's API (free plan: 3,000 a month, 100 a
  day): the secret `RESEND_API_KEY` and the var `MAIL_FROM`. Cloudflare's own Email Service sends only to
  verified addresses on the free plan. Without the key the page asks no address. The address is never
  shown, never sent to the Mac, and blanked after the last message. The registry's authors whose papers are
  reviewed from the registry are not emailed.

**Not built yet**: reminders (in the site only: no email), levels 3 and 4 (they need running the authors'
code: D00-11, the owner's decision).

## The recruitment of reviewers (2026-12-27)

The owner's request: volunteers recruited without anyone assigning their work, on papers that can be judged
without their authors.

- **The papers** (`oscr journals pick`, `oscr/journalspick.py`): from the EEG and MEG papers the findings engine
  read, those a reviewer can judge alone (CC BY or CC0, their own public code with a README, 2 to 40 scripts,
  several settings found in both the text and the code, statistics described, no notice, no editor among the
  authors), ranked and spread over journals, labs and languages. Nothing is sent: `picked.csv` lists them,
  `rejected.json` counts the others by reason.
- **Three routes** (`dossiers.route`, `migrations/d1-journals/0007_recruitment.sql`): `authors` (submitted, or
  opened by an editor: the authors answer first, 14 days), `registry` (`oscr journals upload
  --reviewers-first`: open for review at once; the authors may answer until the editor closes it), `training`
  (`--training`: the same few papers for every new reviewer, never decided, never published).
- **The pool** (`worker/pool.ts`): a reviewer asks for a paper from the account (`POST /api/my/next`), one at a
  time: training until 3 are finished, then the real paper closest to its two reviews, in languages they
  ticked (every one the paper needs), never their own. A review unfinished after its 21 days no longer holds the paper. A paper can be
  given back (`release`: conflict, skills, time), 3 in 30 days, and never comes back to the same person.
- **What an editor still does**: accept or decline each candidate, write the notes on training reviews, close a
  dossier with two reviews, sign the report. `editor.html` lists first what waits.
- **The form** (`ui/application.json`, shared by the page and the Worker). An address is asked only while the
  journals can send email (`RESEND_API_KEY`), for one message, the decision, then deleted.
