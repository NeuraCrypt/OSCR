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
| `verdict` | `match` (one code value equals the paper's), `gap` (an aligned pair only, since rules-v3: the code lines aligned with the paragraph set this kind, never to the paper's value, and the paragraph does not write the code's value either), `not_found` (the paper's value appears nowhere in the code; the code's own value, if any, is kept beside it), `undocumented` (the code sets a filter, a notch, a resampling or a rejection threshold the paper never states). |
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

## Rules-v2 and rules-v3: what the hand labels taught (2026-12-14)

The 50 findings of the first sample were labelled by hand (`sample-claude.csv` in the review folder;
the labeller's reason is in the comment column). Under rules-v1, matches were right 20 times of 22,
gaps 3 of 25. The false gaps had four causes, each now a rule (`oscr/findings.py`):

1. **Another signal.** The setting is said of an eye tracker, ratings, skin conductance, ECG or EMG, a
   simulation, an fMRI step, gait: the signal named last in the 100 characters before the number is
   not the brain's ("EEG and ECG were notch filtered" names both, so it counts). A code file named
   after another signal (`batch_averageSCR`, `EyeTracking_prep`) is left out of the whole-paper scope.
2. **Another step.** The recording device's filter (hardware, on-line, anti-aliasing, the dataset's
   acquisition stage) is not the analysis code's; a power analysis's alpha is no test threshold;
   "time windows" are no epochs; a transition band is no cutoff; "50/60 Hz line noise" picks no
   mains; the ICA's own filtered copy (`raw_ica = raw.copy().filter(1, None)`) is compared only with
   what the paper says of the ICA; the epochs of the blinks carry no rejection threshold of the EEG.
3. **Code that is not the study's.** Examples, demos, tutorials, tests, `external_*`, dependencies,
   simulations, toolboxes and bundled Brainstorm or MNE folders (by folder or tutorial file name,
   never by a `*_test` file name, which is often a statistical test).
4. **Misreadings.** A superscript power (`10<sup>4</sup>`) read as 104, a minus sign set apart
   (`- 500 ms`, `from  – 1800 ms`), `peak_time < 0.1` read as a p-value threshold, `p_threshold` (a
   cluster-forming threshold) read as alpha, FieldTrip's one-tailed `cfg.alpha = 0.025` for 0.05.

Then the rules were checked on **60 papers never seen** (a fixed random draw): of 25 gaps rules-v2
gave over the whole paper, none was right. Over a whole repository, another value of the same kind
is almost always another analysis. So **rules-v3 gives a gap only for an aligned pair** (a Methods
paragraph and the code lines the alignment tied to it), and never when the code's value is written
in that paragraph with its unit, or for a sampling rate alone (a script's `fs` is the recording's or
the analysis' rate). Over the whole paper, a value not found in the code is `not_found`, with the
code's own value kept beside it for the reviewer.

Measured (tools/findings_eval.py, on the labelled sample; the same 50 were used to write the rules,
so these figures flatter them):

| | rules-v1 | rules-v3 |
| --- | --- | --- |
| matches labelled right that are still given | 20 of 22 | 20 of 20 (2 coincidences dropped, none lost) |
| gaps labelled right | 3 of 25 | 1 of 1 (22 false gaps dropped; 2 right ones are now `not_found`) |
| gaps on the 60 unseen papers | 149 | 0 |

The gaps of rules-v3 on the 49 sample papers (11, mostly unlabelled before) were read once more by
hand: 2 right, 3 unsure, 6 wrong (another detector variant, a cleaning copy, a check plot, a bundled
library). The rules alone stay a filter that proposes; the local model's second reading and the
human reviewer decide.
