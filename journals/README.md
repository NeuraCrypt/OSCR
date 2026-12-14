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

`review.html` shows one paper's dossier, one card at a time. A card asks one question about one setting
(a filter, an epoch window, a threshold): the paper's own sentence on one side, the code's lines around the
line the rules read on the other. The reviewer answers yes, no or "I cannot tell", and writes why (at least
`rules.justification_min_words` words). Only then the page shows what the machine read (the rules' verdict,
the values, the local model's answer); the first answer stays as it was, and a second thought is written
apart. The time on each card is counted while it is on screen. Everything is saved in the browser
(`localStorage`) until the end: the score from the answers, a signed assessment (`rules.assessment_words`),
the problems the machine missed, the honour code, and a review file (`oscr-journals-review-1`) to download.

- The dossier comes from `?dossier=<address on the same site>`, from a file the reviewer opens, or, with
  neither, the invented example `demo-dossier.json` (marked as invented on the page).
- The script writes every text of the dossier as text, never as markup, asks for nothing but the dossier,
  and opens no browser dialog.
- **Limit of the static pilot**: the dossier file holds the machine's reading, so a reviewer who reads the
  file could see it before answering. The honour code covers the pilot; the served version (its own
  Worker and database) will send the machine's reading of a card only after its answer is recorded.
- **Control cards** come from other papers (hand-labelled findings): a careful reader may notice another
  file path. Controls drawn from the same paper, once earlier reviews have settled them, will close this.
- The score on the page counts every card; the editor's score (`dossier.score(d, answers, key)`) leaves
  the control cards out, and `dossier.controls_passed` says how the reviewer did on them.
