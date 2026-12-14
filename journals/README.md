# OSCR Journals

OSCR's peer review branch: independent, signed review of the link between a paper and its code
(plan of 2026-12-14). A separate application, on its own subdomain, with its own database and its
own stylesheet. It never goes through the registry's nightly publication, and the registry's site
keeps `science.css` (its own rule, unchanged).

- `oscr/findings.py` (phase 1): the findings engine, rules only (`docs/CODE_REVIEW_FINDINGS.md`).
- `oscr/secondread.py` (phase 2): a local model's second reading of the flagged findings.
- `journals/ui/`: the interface.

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
