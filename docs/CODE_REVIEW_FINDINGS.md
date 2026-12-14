# Code review, phase 1: the findings engine

The code review branch of OSCR (plan of 2026-12-14) prepares, for each paper, a file of
findings that human reviewers confirm or reject. Phase 1 is the engine that computes them, by
rules only, for EEG and MEG papers. Code: `oscr/findings.py`. Tests: `tests/test_findings.py`.

## What a finding is

One fact of the form "the paper says X, the code does Y", with where each side says it:

| Field | Meaning |
| --- | --- |
| `kind` | The setting: `highpass`, `lowpass`, `notch`, `resample`, `sampling`, `epoch`, `baseline`, `ica_components`, `alpha`, `permutations`, `reject`. |
| `unit` | One unit per kind: Hz, seconds, microvolts (`uV`), a count, a probability (`p`). |
| `scope` | `pair`: a paragraph against the code lines the harvester aligned with it (table `alignment`). `paper`: every value the paper states against every value of that kind in the whole code. |
| `verdict` | `match` (one code value equals the paper's), `gap` (the code sets this kind, never to the paper's value), `not_found` (the code never sets it: a default, another tool), `undocumented` (the code sets a filter, a notch, a resampling or a rejection threshold the paper never states). |
| `confidence` | `high` when both sides come from explicit wording or a tool's call with a literal; `low` when both come from weak hints (a variable's name, a `p < 0.05` comparison). |

## What it reads, and what it never does

- The paper: the JATS full text the harvester already keeps in its cache (forever). **No
  network**: a paper whose text is not in the cache is marked `no_fulltext_in_cache`.
- The code: the script files the alignment reads (`file.text`, or the text archive's
  `file_text()` where it exists). Commented-out lines are ignored. Recognized: MNE-Python
  (`filter`, `notch_filter`, `resample`, `Epochs`, `apply_baseline`, `ICA`, `reject=`,
  `n_permutations=`), EEGLAB (`pop_eegfiltnew`, `eegfilt`, `pop_resample`, `pop_epoch`,
  `pop_rmbase` in ms, `pop_runica`, `pop_eegthresh`, `pop_cleanline`), FieldTrip (`cfg.hpfreq`,
  `cfg.lpfreq`, `cfg.bpfreq`, `cfg.dftfreq`, `cfg.resamplefs`, `cfg.trialdef.prestim/poststim`,
  `cfg.baselinewindow`, `cfg.numcomponent`, `cfg.alpha`, `cfg.numrandomization`), SciPy
  (`butter` and the like only with `fs=`, `iirnotch`), and assignments with telling names
  (`l_freq = 1`). A name passed to a call is replaced by its value when the file assigns it
  exactly one literal value.
- **Nothing of the authors' code runs** (D00-11): the code is read as text.
- The harvester's database is opened **read-only** (`mode=ro`); the nightly is not touched.
- The results go to a private file of their own, `data/review/findings.db` (setting
  `OSCR_REVIEW_DB`). The short paper phrases kept there are the reviewer's evidence; they stay
  on the Mac, like the sentences that decide a link's verdict. Nothing is published.

## Commands

```
oscr findings run                      # EEG and MEG papers with aligned pairs, not yet reviewed
oscr findings run --doi 10.1234/x      # one paper (repeatable), --redo to review again
oscr findings show --doi 10.1234/x     # the findings of one paper, in words
oscr findings stats                    # counts by scope, verdict and kind
oscr findings sample --size 50          # data/review/sample.csv, to label by hand
oscr findings measure                  # the share of findings labelled right, per verdict and kind
```

## Measuring it before trusting it

`sample` draws findings spread over the verdicts (`match`, `gap`) and the kinds. The owner
writes `right` or `wrong` in the `label` column, then `measure` gives the precision per verdict
and per kind. Phase 2 (a local language model reading only the pairs the rules flag) starts
only once these numbers are known.

## Phase 2: the local model's second reading

`oscr/secondread.py`, `oscr findings second-read`. For each `gap` only (the findings a reviewer
would act on), a local model (Ollama on the Mac, `OSCR_REVIEW_MODEL`, default `qwen3.6:27b`, the owner's wish for the most capable model the Mac holds) reads
the paragraph and the 41 code lines around the rule's line, and answers `same`, `different` or
`cannot_tell`, in a JSON schema, at temperature 0.

- **Its answer never changes a finding.** It is stored beside it (table `second_read`, keyed by the
  model and the prompt's version), as a second opinion.
- **Its answer is checked**: the line it cites must be among the lines it was shown and hold the
  code value it reports; the paper value it reports must be in the paragraph. Otherwise the answer
  is kept as `invalid` and never used. The paper and the code are fenced and declared data in the
  prompt: a sentence planted in a README cannot make it cite a line that is not there.
- **When**: only inside D6's window (01:00 to 07:00) and only until 04:00 (`STOP_AT`), never while
  the nightly's lock exists: the nightly starts at 04:17 and the models' memory has already crashed
  it. The model is unloaded at the end. `--now` runs at once, for a test.
- **Every night**: `tools/org.oscr.journals.plist` runs `tools/journals_night.sh` at 01:05 from the
  journals' worktree: the findings of the papers not reviewed yet, then the second reading.
- **Its worth is measured**: `oscr findings measure` also splits the labelled gaps by the model's
  answer, so the share of right gaps when the model said `different` can be compared with the share
  when it said `same`. The model is worth keeping only if the two differ clearly.
