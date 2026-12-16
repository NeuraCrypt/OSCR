---
path: /about/levels/
title: Levels and badge
lede: Each report has a level. The level says what was checked, and by whom. Levels 1 and 2 are open today.
crumbs: Journal|/about/
draft: no
---
## The four levels

{{drawing:levels}}

| Level | Name | What was checked | By whom | Open today |
| --- | --- | --- | --- | --- |
| 1 | Machine-checked | Every value the paper states, compared with the code. The authors' answers. | The machine, then an editor who signs. | Yes |
| 2 | Code peer reviewed | Level 1, plus the four questions of the standard, each with a written reason, and a signed assessment. | At least two reviewers, each alone, then an editor who signs. | Yes |
| 3 | Code executed | Level 2, plus the code run in a clean environment. | Reviewers and a machine that runs code. | No |
| 4 | Results reproduced | Level 3, plus the paper's main numbers found again. | Reviewers. | No |

Levels 3 and 4 need the journal to run the authors' code. The Open Scientific Code Registry has a rule that no code of an author ever runs on its machines. That rule stays until the editors decide how to run code safely and for free.

## What each level receives

- **Level 1**: a public report and a badge.
- **Level 2**: a public report, a certificate, a badge with the score, and a DOI from Zenodo when the journal deposits the report.

[What you receive](/authors/what-you-receive/) describes each of these.

## The seal

The certificate of a level-2 report carries the journal's seal.

{{drawing:seal}}

## The badge

The badge is a small picture that the authors add to their repository's README. It says the journal's name, the level, and the score for level 2. It links to the report.

A badge is drawn by the journal's server each time someone looks at it.

The badge of a report lives at this address, with the report's number:

`https://journals.openscicode.org/badge/OSCR-CR-2027-0001.svg`

The page of each report gives the exact line to paste into a README, in Markdown.
