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
  header, the hero, the breadcrumbs, the cards, the buttons, the tags, the status messages, the footer
  and the layouts. A need Elements does not cover gets a rule in `theme.scss`.
- **J-4. One stylesheet, `journals/ui/theme.scss`**: Elements' `nature` theme for the structure, then
  OSCR's identity on top. No other style source.
- **J-5. OSCR's identity, never Nature's**: the OSCR wordmark, OSCR's blue (`#073f8c`), no Springer
  Nature or Nature logo, name or colour as an identity. A page must never pass for nature.com.
- **J-6. Open fonts only**: Lora for headings and long text, Source Sans Pro for the interface, both
  under the SIL Open Font License. **Harding**, Nature's paid font, ships inside the Elements package:
  its licence is not the code's MIT licence, so it is never copied, declared or named in a stylesheet.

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
   the reviewer's name, the honour code, and a review file (`oscr-journals-review-2`) to download.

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
