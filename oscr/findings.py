"""Peer review, phase 1: the findings engine. What the paper says, what the code does, side by side.

**What for.** OSCR's code review branch (the plan of 2026-12-14) prepares, for each paper, a file
of FINDINGS that a human reviewer then confirms or rejects. A finding is one fact of the form "the
paper says X, the code does Y": the paper says "band-pass filtered between 0.1 and 40 Hz", and the
lines OSCR aligned with that paragraph call ``raw.filter(1, 40)``. This module computes those facts
for EEG and MEG papers, by rules only.

**How.** Three steps, all deterministic, standard library only, no network, no language model:

1. **The paper's parameters.** Each paragraph is cut into sentences; regular expressions read the
   settings a Methods section states (filters, line-noise notch, sampling and resampling rates,
   epoch window, baseline, number of ICA components, significance threshold, number of
   permutations, amplitude rejection threshold), with their units, turned into one unit per kind
   (Hz, seconds, microvolts, a count, a probability).
2. **The code's parameters.** The same settings are read from the authors' code, in the calls of
   the tools EEG and MEG analyses use (MNE-Python, EEGLAB, FieldTrip, SciPy) and in assignments
   with telling names (``l_freq = 1``, ``cfg.hpfreq = 1``). A name passed to a call is replaced by
   its value when the file assigns it exactly one literal value. Commented-out lines are ignored.
   **Nothing of the authors' code ever runs** (D00-11): it is read as text.
3. **The comparison.** Two scopes:

   - ``pair``: a paragraph and the code lines the harvester already aligned with it (table
     ``alignment``, method ``lexical-v1``). A kind stated on both sides gives ``match`` or ``gap``.
   - ``paper``: every value the paper states against every value of the same kind anywhere in its
     code. ``match`` when one code value equals the paper's, ``gap`` when the code sets that kind
     and never to the paper's value, ``not_found`` when the code never sets it (a default value,
     another tool: informational), ``undocumented`` when the code sets a value the paper never
     states.

**What it never does.** It never writes to the harvester's database (it opens it read-only), never
touches the nightly publication, never fetches anything (the papers' full texts are read from the
harvester's cache, which keeps them forever), never publishes anything. Its results go to a private
SQLite file of their own (``data/review/findings.db`` by default). The short paper phrases it keeps
there are the evidence a reviewer needs; like the sentences that decide a link's verdict, they stay
on the Mac.

**How good it is** is measured, not assumed: ``oscr findings sample`` writes a sample of findings
for the owner to label by hand (right or wrong), and ``oscr findings measure`` reads the labels back
and gives the share of right findings per kind and per verdict.
"""
from __future__ import annotations

import bisect
import csv
import json
import os
import random
import re
import sqlite3
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from . import align
from .textarchive import Unavailable

METHOD = "rules-v3"

#: The kinds of parameter, and the one unit each is stored in.
UNITS = {
    "highpass": "Hz",
    "lowpass": "Hz",
    "notch": "Hz",
    "resample": "Hz",
    "sampling": "Hz",
    "epoch": "s",
    "baseline": "s",
    "ica_components": "count",
    "alpha": "p",
    "permutations": "count",
    "reject": "uV",
}

#: A code value of kind K is compared with the paper's values of these kinds. A script's ``fs = 250``
#: may be the recording rate or the rate after resampling: both are what the paper may call it.
COMPATIBLE = {k: (k,) for k in UNITS} | {"sampling": ("sampling", "resample")}

#: The kinds reported as ``undocumented`` when only the code sets them: a preprocessing step a reader
#: of the paper cannot know about. A statistics setting the paper does not state is not reported:
#: the code often tries several.
UNDOCUMENTED_KINDS = frozenset({"highpass", "lowpass", "notch", "resample", "reject"})

MAX_FILE_BYTES = align.MAX_FILE_BYTES
PHRASE_CHARS = 160


# ---------------------------------------------------------------------------------- data model


@dataclass(frozen=True)
class Param:
    """One setting read on one side: its kind, its value(s) in the kind's unit, where, and how."""

    kind: str
    values: tuple[float | None, ...]
    surface: str  # the words or the code that gave it, short
    rule: str  # the rule that read it
    strength: str  # "strong" (a tool's call, a filter word) or "weak" (a name, a variable)
    where: int  # paper: the paragraph's index; code: the line, 1-based
    path: str = ""
    repo: str = ""


@dataclass(frozen=True)
class Finding:
    scope: str  # "pair" | "paper"
    kind: str
    verdict: str  # "match" | "gap" | "not_found" | "undocumented"
    confidence: str  # "high" | "medium" | "low"
    paper: Param | None
    code: Param | None
    pair: int | None = None
    others: tuple[tuple[float | None, ...], ...] = field(default=())  # the code's other values of the kind


# ----------------------------------------------------------------------------- numbers, units


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(1e-9, 1e-3 * max(abs(a), abs(b)))


def same(a: tuple[float | None, ...], b: tuple[float | None, ...]) -> bool:
    """Equal values, end by end. An open end (None: "from the start of the epoch") is not compared;
    at least one end must be."""
    if len(a) != len(b):
        return False
    compared = 0
    for x, y in zip(a, b):
        if x is None or y is None:
            continue
        if not _close(x, y):
            return False
        compared += 1
    return compared > 0


def same_kind(kind: str, a: tuple[float | None, ...], b: tuple[float | None, ...]) -> bool:
    """`same`, and for alpha one tail's share: FieldTrip's cfg.alpha = 0.025 for a two-sided 0.05."""
    if same(a, b):
        return True
    return kind == "alpha" and len(a) == len(b) == 1 and None not in (a[0], b[0]) and (
        _close(a[0] * 2, b[0]) or _close(a[0], b[0] * 2))


def _number_forms(v: float, unit: str) -> set[str]:
    out = set()
    for x in ([v, v * 1000] if unit == "s" else [v]):
        x = abs(x)
        if float(x).is_integer():
            i = int(x)
            out |= {str(i), f"{i:,}", f"{i:,}".replace(",", " ")}
        else:
            t = f"{x:.6f}".rstrip("0")
            out |= {t, t.lstrip("0")}
    return out


_UNIT_WORDS = {"Hz": r"k?hz", "s": r"m?s\b|msec|sec|seconds?|milliseconds?", "uV": r"µv|uv|microvolts?",
               "count": r"permutations|randomi[sz]ations|components?|iterations", "p": r"\b"}


def mentioned(values: tuple[float | None, ...], kind: str, text: str) -> bool:
    """Every defined value of the code is written in the paragraph with its unit close after it ("downsampled from
    19,525 to 355 Hz"): the paper states it, maybe for another step."""
    t = _normalize(text)
    unit = _UNIT_WORDS[UNITS[kind]]
    found = 0
    for v in values:
        if v is None:
            continue
        if not any(re.search(r"(?<![\d.,])" + re.escape(f) + r"(?![\d]|[.,]\d)[^.;]{0,15}?(?:" + unit + ")", t)
                   for f in _number_forms(v, UNITS[kind])):
            return False
        found += 1
    return found > 0


def _fmt(values: tuple[float | None, ...]) -> str:
    def one(v: float | None) -> str:
        if v is None:
            return "open"
        return f"{v:.6g}"
    return ", ".join(one(v) for v in values) if len(values) > 1 else one(values[0])


# --------------------------------------------------------------------------------- paper side

_DASHES = ({c: "-" for c in (0x2010, 0x2011, 0x2212, 0xFE63, 0xFF0D)}
           | {c: " " + chr(0x2013) + " " for c in (0x2013, 0x2014, 0x2015)})  # en, em and bar dashes: a range
_SPACES = {ord(c): " " for c in "      "}
_MICRO = {ord("μ"): "µ"}

_N = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)"
_INT = r"10\^\d{1,2}|\d{1,3}(?:[, ]\d{3})+|\d+"  # 10^4: a superscript power, see paragraphs()
_SEP = r"\s*(?:–|-|to|and|until)\s*"
_HZ = r"(k?hz)\b"
_T = r"(milliseconds?|msec|ms|seconds?|sec|s)\b"
_UV = r"(?:µv|uv|microvolts?)"
_NOT_LOW = r"(?:(?!low[- ]?pass|lowpass)[^.;])"
_NOT_HIGH = r"(?:(?!high[- ]?pass|highpass)[^.;])"


def _num(s: str) -> float:
    s = s.replace(",", "").replace(" ", "").replace("–", "-")
    if s.startswith("10^"):
        return float(10 ** int(s[3:]))
    return float(s)


def _hz(value: str, unit: str) -> float:
    return _num(value) * (1000.0 if unit.startswith("k") else 1.0)


def _sec(value: str, unit: str) -> float:
    return _num(value) / (1000.0 if unit.startswith("m") else 1.0)


def _normalize(text: str) -> str:
    return text.translate(_DASHES).translate(_SPACES).translate(_MICRO).lower()


_SENTENCE = re.compile(r"(?<=[.;!?])\s+(?=[A-Z(\[])")


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(text) if s.strip()]


@dataclass
class _Sentence:
    text: str
    taken: list[tuple[int, int]] = field(default_factory=list)

    def free(self, m: re.Match[str]) -> bool:
        a, b = m.span()
        return all(b <= x or a >= y for x, y in self.taken)

    def take(self, m: re.Match[str]) -> None:
        self.taken.append(m.span())


def _phrase(text: str, m: re.Match[str]) -> str:
    a, b = m.span()
    pad = max(0, (PHRASE_CHARS - (b - a)) // 2)
    a, b = max(0, a - pad), min(len(text), b + pad)
    return text[a:b].strip()[:PHRASE_CHARS]


_BAND = (
    re.compile(r"(?:band[- ]?pass(?:ed)?|bandpass(?:ed)?)\b[^.;]{0,60}?(" + _N + r")\s*(?:k?hz)?" + _SEP
               + r"(" + _N + r")\s*" + _HZ),
    re.compile(r"(" + _N + r")\s*(?:k?hz)?" + _SEP + r"(" + _N + r")\s*" + _HZ
               + r"[^.;]{0,25}?(?:band[- ]?pass|bandpass)"),
    re.compile(r"filter(?:ed|ing)?\b[^.;]{0,30}?(?:between|from)\s*(" + _N + r")\s*(?:k?hz)?" + _SEP
               + r"(" + _N + r")\s*" + _HZ),
)
# A filter's transition band, roll-off or order is no cutoff ("a 48 Hz low-pass filter with a 12 Hz transition").
_NOT_CUTOFF = r"(?!\s*(?:transition|band\s?width|roll[- ]?off|wide\b|width))"
_HIGH = (
    re.compile(r"high[- ]?pass(?:ed)?\b" + _NOT_LOW + r"{0,45}?(" + _N + r")\s*" + _HZ + _NOT_CUTOFF),
    re.compile(r"(" + _N + r")\s*" + _HZ + r"\s*(?:butterworth\s+|fir\s+|iir\s+)?high[- ]?pass"),
)
_LOW = (
    re.compile(r"low[- ]?pass(?:ed)?\b" + _NOT_HIGH + r"{0,45}?(" + _N + r")\s*" + _HZ + _NOT_CUTOFF),
    re.compile(r"(" + _N + r")\s*" + _HZ + r"\s*(?:butterworth\s+|fir\s+|iir\s+)?low[- ]?pass"),
)
_NOTCH = (
    re.compile(r"notch(?:[- ]filter(?:ed|ing)?)?\b[^.;]{0,35}?(" + _N + r")\s*" + _HZ),
    re.compile(r"(" + _N + r")\s*" + _HZ + r"\s*(?:notch|line[- ]noise|power[- ]line)"),
    re.compile(r"(?:line|power[- ]line)[- ]noise\b[^.;]{0,25}?(" + _N + r")\s*" + _HZ),
)
_RESAMPLE = (
    re.compile(r"(?:re|down|sub)[- ]?sampl(?:ed|ing)\b[^.;]{0,30}?(?:to|at)\s*(?:a rate of\s*)?(" + _N + r")\s*"
               + _HZ),
    re.compile(r"decimated\b[^.;]{0,20}?to\s*(" + _N + r")\s*" + _HZ),
)
_SAMPLING = (
    re.compile(r"(?:sampling (?:rate|frequency)|sample rate)\b[^.;]{0,30}?(" + _N + r")\s*" + _HZ),
    re.compile(r"(?:sampled|digiti[sz]ed|recorded|acquired)\s+(?:at|with)\s+(?:a\s+(?:sampling\s+)?"
               r"(?:rate|frequency)\s+of\s+)?(" + _N + r")\s*" + _HZ),
)
# A range's start may be "- 500 ms" or "from  – 1800 ms": the minus sign set apart from its number (never
# right after a number, where the dash is the range's own).
_RANGE_T = r"((?<![\d.]\s)(?<![\d.]\s\s)(?:[-–]\s{0,2})?" + _N + r")\s*(?:" + _T + r")?" + _SEP + r"(" + _N + r")\s*" + _T
_BASELINE = (
    re.compile(r"baseline\b[^.;]{0,50}?" + _RANGE_T),
    re.compile(r"(" + _N + r")\s*" + _T + r"\s*(?:pre-?stimulus|prestimulus|pre-?stimulus onset|before (?:the )?"
               r"(?:stimulus|onset|cue|target)|prior to (?:the )?(?:stimulus|onset))[^.;]{0,40}?baseline"),
    re.compile(r"baseline\b[^.;]{0,40}?(" + _N + r")\s*" + _T + r"\s*(?:pre-?stimulus|prestimulus|before|prior)"),
)
_EPOCH_WORD = re.compile(r"epoch|segment|time[- ]locked|trials? (?:were )?(?:extracted|cut)")
_EPOCH = (
    re.compile(_RANGE_T),
    re.compile(r"(" + _N + r")\s*" + _T + r"\s*(?:before|pre-?stimulus|prestimulus|prior to)[^.;]{0,40}?"
               r"(?:to|until|and)\s*(" + _N + r")\s*" + _T + r"\s*(?:after|post-?stimulus|poststimulus|following)"),
)
_ICA = (
    re.compile(r"(?:\bica\b|independent component analysis)[^.;]{0,60}?\b(\d+)\s+(?:independent\s+)?components?"),
    re.compile(r"decompos\w*\s+(?:\w+\s+){0,4}?into\s+(\d+)\s+(?:independent\s+|ica\s+)?components?"),
    re.compile(r"\b(\d+)[- ]component\s+ica\b"),
)
_ICA_NOT = re.compile(r"^\s*(?:independent\s+)?(?:components?\s+)?(?:were|was|are)?\s*(?:manually\s+|visually\s+)?"
                      r"(?:removed|rejected|excluded|discarded|identified|flagged|classified|selected|marked)")
_ALPHA = (
    re.compile(r"(?:significance\s+(?:level|threshold)|\balpha\s+level|\balpha\b|α)\s*(?:was\s+)?(?:set\s+)?"
               r"(?:of|at|to|=|:)?\s*(?:p\s*[<=≤]\s*)?(" + _N + r")"),
    re.compile(r"\bp(?:-?values?)?\s*[<≤]\s*(" + _N + r")\s*(?:was|were)\s+(?:considered|deemed|taken as)\s+"
               r"(?:statistically\s+)?significant"),
    re.compile(r"(?:considered|deemed)\s+(?:statistically\s+)?significant\s+(?:at|if|when|for)\s+(?:a\s+)?"
               r"(?:p|α|alpha)?\s*(?:-?value\s+)?[<≤=]?\s*(?:of\s+)?(" + _N + r")"),
)
_PERM = (
    re.compile(r"\b(" + _INT + r")\s+(?:random\s+|monte[- ]carlo\s+)?(?:permutations|randomi[sz]ations|shuffles)\b"),
    re.compile(r"permutation[^.;]{0,40}?(?:with|using|of|based on)\s+(" + _INT + r")\s+"
               r"(?:iterations|randomi[sz]ations|repetitions|resamples|draws)\b"),
)
_REJECT = re.compile(r"(?:±|\+/-|exceed\w*|above|greater than|larger than|more than|beyond|threshold of|"
                     r"peak[- ]to[- ]peak)[^.;]{0,25}?(" + _N + r")\s*" + _UV)
_REJECT_WORD = re.compile(r"reject|artifact|artefact|exclud|exceed|remov|discard|mark")


# A setting said of another signal than the brain's states no EEG/MEG setting: the signal named last in the
# words just before the number (OTHER_REACH characters) is another one.
_OTHER_SIGNAL = re.compile(r"eye[- ]?track|eye[- ]?link|pupil|\bgaze\b|saccad|subjective|ratings?\b|questionnaire|"
                           r"behaviou?r|reaction times?|skin conductance|\bscr\b|\beda\b|\bgsr\b|electroderm|\becg\b|"
                           r"\bekg\b|heart|cardiac|respirat|\bemg\b|electromyo|acceleromet|\bfmri\b|\bbold\b|"
                           r"\bfnirs\b|simulat|synthetic|\bgait\b|heel|toe[- ]off|footstep|\bfsl\b|voxel|(?:grey|gray|white) matter")
_NEURAL = re.compile(r"\beeg\b|\bmeg\b|\bieeg\b|\bseeg\b|\becog\b|\blfp\b|electroenceph|magnetoenceph|neural|"
                     r"neuron|cortical|scalp|electrode|sensor|brain|\berps?\b|\berfs?\b|evoked|potentials?\b")
# A filter of the recording device (hardware, online, anti-aliasing) is no step of the analysis code.
_ACQUISITION = re.compile(r"hardware|\bon[- ]?line\b|acquisition[- ]stage|already (?:been|undergone)|amplifier|anti-?alias|prior to (?:sampling|digiti)|"
                          r"during (?:the )?(?:recording|acquisition)|(?:acquisition|recording) filter")
OTHER_REACH = 100
JOINT = 30
_FILTER_KINDS = frozenset({"highpass", "lowpass", "notch"})
# An alpha stated for a power analysis (the sample size) is no threshold of the analysis code.
_POWER_ANALYSIS = re.compile(r"power analys|statistical power|sample size|g\*power|\bpower\b[^.;]{0,40}?"
                             r"(?:0?\.\d|\d+\s*%)")


def _of_other_signal(t: str, m: re.Match[str]) -> bool:
    """The signal named last before the number (within OTHER_REACH characters) is not the brain's."""
    before = t[max(0, m.start() - OTHER_REACH):m.end()]
    other = [x.start() for x in _OTHER_SIGNAL.finditer(before)]
    neural = [x.start() for x in _NEURAL.finditer(before)]
    # "EEG and ECG were notch filtered": both named together (JOINT characters apart) count as the brain's.
    return bool(other) and (not neural or other[-1] > neural[-1] + JOINT)


def _paper_params(index: int, text: str) -> list[Param]:
    """The settings one paragraph states, in their kind's unit."""
    out: list[Param] = []
    for raw in _sentences(text):
        found = _sentence_params(index, raw)
        t = _normalize(raw)
        if _ACQUISITION.search(t):
            found = [p for p in found if p.kind not in _FILTER_KINDS]
        if _POWER_ANALYSIS.search(t):
            found = [p for p in found if p.kind != "alpha"]
        out += found
    return out


def _sentence_params(index: int, raw: str) -> list[Param]:
    """The settings one sentence states, in their kind's unit."""
    out: list[Param] = []
    s = _Sentence(_normalize(raw))
    t = s.text

    def add(kind: str, values: tuple[float | None, ...], m: re.Match[str], rule: str,
            strength: str = "strong", s: _Sentence = s) -> None:
        s.take(m)
        if not _of_other_signal(s.text, m):
            out.append(Param(kind, values, _phrase(s.text, m), rule, strength, index))

    for rx in _BAND:
        for m in rx.finditer(t):
            if not s.free(m):
                continue
            lo, hi = _hz(m.group(1), m.group(3)), _hz(m.group(2), m.group(3))
            if 0 <= lo < hi:
                if lo > 0:  # "between 0 and 80 Hz" has no high-pass
                    add("highpass", (lo,), m, "paper.bandpass")
                else:
                    s.take(m)
                if not _of_other_signal(t, m):
                    out.append(Param("lowpass", (hi,), _phrase(t, m), "paper.bandpass", "strong", index))
    for kind, rxs in (("highpass", _HIGH), ("lowpass", _LOW)):
        for rx in rxs:
            for m in rx.finditer(t):
                if s.free(m):
                    add(kind, (_hz(m.group(1), m.group(2)),), m, f"paper.{kind}")
    either_mains = re.search(r"50\s*(?:/|or|and)\s*60|60\s*(?:/|or|and)\s*50", t)  # "50/60 Hz line noise": no choice
    for rx in _NOTCH:
        for m in rx.finditer(t):
            v = _hz(m.group(1), m.group(2))
            if s.free(m) and 40 <= v <= 70 and not either_mains:  # the mains frequency, not a harmonic
                add("notch", (v,), m, "paper.notch")
    for rx in _RESAMPLE:
        for m in rx.finditer(t):
            v = _hz(m.group(1), m.group(2))
            if s.free(m) and v >= 50:
                add("resample", (v,), m, "paper.resample")
    for rx in _SAMPLING:
        for m in rx.finditer(t):
            v = _hz(m.group(1), m.group(2))
            if s.free(m) and v >= 50:
                add("sampling", (v,), m, "paper.sampling")
    for n, rx in enumerate(_BASELINE):
        for m in rx.finditer(t):
            if not s.free(m):
                continue
            if n == 0:
                unit = m.group(4)
                a, b = _sec(m.group(1), m.group(2) or unit), _sec(m.group(3), unit)
                if a < b:
                    add("baseline", (a, b), m, "paper.baseline")
            else:
                add("baseline", (-abs(_sec(m.group(1), m.group(2))), 0.0), m, "paper.baseline-before")
    if _EPOCH_WORD.search(t):
        for n, rx in enumerate(_EPOCH):
            for m in rx.finditer(t):
                if not s.free(m):
                    continue
                if n == 0:
                    unit = m.group(4)
                    a, b = _sec(m.group(1), m.group(2) or unit), _sec(m.group(3), unit)
                else:
                    a, b = -abs(_sec(m.group(1), m.group(2))), _sec(m.group(3), m.group(4))
                if a < b and b - a <= 60:
                    add("epoch", (a, b), m, "paper.epoch")
    for rx in _ICA:
        for m in rx.finditer(t):
            v = int(m.group(1))
            if s.free(m) and 2 <= v <= 512 and not _ICA_NOT.match(t[m.end():m.end() + 60]):
                add("ica_components", (float(v),), m, "paper.ica", "weak")
    for rx in _ALPHA:
        for m in rx.finditer(t):
            v = _num(m.group(1))
            if s.free(m) and 0 < v <= 0.1:
                add("alpha", (v,), m, "paper.alpha", "weak")
    for rx in _PERM:
        for m in rx.finditer(t):
            v = _num(m.group(1))
            if s.free(m) and v >= 10:
                add("permutations", (v,), m, "paper.permutations")
    if _REJECT_WORD.search(t):
        for m in _REJECT.finditer(t):
            v = abs(_num(m.group(1)))
            if s.free(m) and 5 <= v <= 5000:
                add("reject", (v,), m, "paper.reject")
    return out


# ---------------------------------------------------------------------------------- code side

_CN = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_NUM_RE = re.compile(r"^\s*(" + _CN + r")\s*$")
_IDENT_RE = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*$")
_ASSIGN_RE = re.compile(r"^[ \t]*([A-Za-z_][\w.]*)\s*=(?!=)\s*([^;\n#%]+?)\s*;?\s*$", re.M)
_OPEN = {"(": ")", "[": "]", "{": "}"}


def _strip_comments(text: str, family: str) -> str:
    """The code with its comments blanked (same length, same line numbers): a commented-out filter
    is not what the code does."""
    out = []
    marker = "%" if family == "matlab" else "//" if family == "c" else "#"
    for line in text.split("\n"):
        s = line.lstrip()
        if family == "notebook" and s.startswith(('"#', '"%')):
            out.append(" " * len(line))
            continue
        quote = ""
        cut = len(line)
        i = 0
        while i < len(line):
            ch = line[i]
            if quote:
                if ch == "\\" and family != "matlab":
                    i += 2
                    continue
                if ch == quote:
                    quote = ""
            elif ch in "\"'":
                # MATLAB's ' after a name or a closing bracket is a transpose, not a quote.
                if not (family == "matlab" and ch == "'" and i and (line[i - 1].isalnum() or line[i - 1] in ")]}_.'")):
                    quote = ch
            elif line.startswith(marker, i):
                cut = i
                break
            i += 1
        out.append(line[:cut] + " " * (len(line) - cut))
    return "\n".join(out)


def _call_body(text: str, open_at: int, limit: int = 800) -> str | None:
    """The text inside the brackets opening at `open_at`, nested brackets and strings skipped."""
    depth, quote = 0, ""
    for i in range(open_at, min(len(text), open_at + limit)):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in "\"'" and i > open_at and not text[i - 1].isalnum():
            quote = ch
        elif ch in _OPEN:
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                return text[open_at + 1:i]
    return None


def _split_args(body: str) -> list[str]:
    parts, depth, cur, quote = [], 0, [], ""
    for ch in body:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
        elif ch in _OPEN:
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur).strip())
    return parts


def _kwargs(args: list[str]) -> tuple[list[str], dict[str, str]]:
    pos, kw = [], {}
    for a in args:
        m = re.match(r"^([A-Za-z_]\w*)\s*=(?!=)\s*(.+)$", a, re.S)
        if m:
            kw[m.group(1)] = m.group(2).strip()
        else:
            pos.append(a)
    return pos, kw


def _name_values(args: list[str]) -> dict[str, str]:
    """MATLAB's name-value arguments: ``'locutoff', 1, 'hicutoff', 40``."""
    out = {}
    for i, a in enumerate(args[:-1]):
        m = re.match(r"^['\"](\w+)['\"]$", a.strip())
        if m:
            out[m.group(1).lower()] = args[i + 1]
    return out


_NONE = {"none", "[]", "nan", "null", "'none'", '"none"', "na"}


class _File:
    """One code file, read once: its text without comments, its line starts, its literal assignments."""

    def __init__(self, repo: str, path: str, language: str, text: str) -> None:
        self.repo, self.path = repo, path
        self.family = align._family(language, path)
        self.text = _strip_comments(text.replace("\r", " "), self.family)
        self._starts = [0] + [i + 1 for i, ch in enumerate(self.text) if ch == "\n"]
        self.assigned: dict[str, set[tuple[float | None, ...]]] = defaultdict(set)
        for m in _ASSIGN_RE.finditer(self.text):
            v = self.literal(m.group(2))
            if v is not None:
                self.assigned[m.group(1)].add(v)

    def line(self, offset: int) -> int:
        return bisect.bisect_right(self._starts, offset)

    def line_text(self, line: int) -> str:
        a = self._starts[line - 1]
        b = self._starts[line] - 1 if line < len(self._starts) else len(self.text)
        return self.text[a:b].strip()[:PHRASE_CHARS]

    @staticmethod
    def literal(arg: str) -> tuple[float | None, ...] | None:
        """A number, an open end, or a vector of them; None when the text is anything else."""
        a = arg.strip().rstrip(";").strip()
        if a.lower() in _NONE:
            return (None,)
        m = _NUM_RE.match(a)
        if m:
            return (float(m.group(1)),)
        m = re.match(r"^(?:np\.|numpy\.)?(?:array|asarray)?\(?\s*[\[(]\s*(.*?)\s*[\])]\s*\)?$", a, re.S)
        if m:
            items = [x for x in re.split(r"[,\s]+", m.group(1).strip()) if x]
            vals: list[float | None] = []
            for x in items:
                if x.lower() in _NONE:
                    vals.append(None)
                elif _NUM_RE.match(x):
                    vals.append(float(x))
                else:
                    return None
            return tuple(vals) if vals else None
        m = re.match(r"^(?:np\.|numpy\.)?arange\(\s*(" + _CN + r")\s*,", a)
        if m:
            return (float(m.group(1)),)
        return None

    def value(self, arg: str | None) -> tuple[tuple[float | None, ...] | None, str]:
        """The value of an argument and how it was found: "literal", "variable" or "" (unknown)."""
        if arg is None:
            return None, ""
        v = self.literal(arg)
        if v is not None:
            return v, "literal"
        m = _IDENT_RE.match(arg)
        if m and len(self.assigned.get(m.group(1), ())) == 1:
            return next(iter(self.assigned[m.group(1)])), "variable"
        return None, ""

    def calls(self, name_re: str) -> Iterator[tuple[int, str]]:
        for m in re.finditer(r"(?<![\w.])(?:[\w.]*\.)?(?:" + name_re + r")\s*\(", self.text):
            body = _call_body(self.text, m.end() - 1)
            if body is not None:
                yield m.start(), body


def _first(v: tuple[float | None, ...] | None) -> float | None:
    return v[0] if v else None


def _code_params(f: _File) -> list[Param]:
    """The settings one code file sets, in their kind's unit, each with its line."""
    out: list[Param] = []

    def add(kind: str, values: tuple[float | None, ...] | None, offset: int, rule: str, how: str) -> None:
        if not values or all(v is None for v in values):
            return
        line = f.line(offset)
        strength = "strong" if how == "literal" else "weak"
        out.append(Param(kind, values, f.line_text(line), rule, strength, line, f.path, f.repo))

    def edges(lo: tuple[float | None, ...] | None, hi: tuple[float | None, ...] | None, offset: int,
              rule: str, how_lo: str, how_hi: str) -> None:
        lo_v, hi_v = _first(lo), _first(hi)
        if lo_v is not None and lo_v > 0:
            add("highpass", (lo_v,), offset, rule, how_lo)
        if hi_v is not None and hi_v > 0:
            add("lowpass", (hi_v,), offset, rule, how_hi)

    # MNE-Python: raw.filter(l_freq, h_freq), mne.filter.filter_data(data, sfreq, l_freq, h_freq).
    for off, body in f.calls(r"filter|filter_data|create_filter"):
        pos, kw = _kwargs(_split_args(body))
        start = 2 if re.search(r"filter_data|create_filter", f.text[off:off + 40]) else 0
        lo_arg = kw.get("l_freq", pos[start] if len(pos) > start else None)
        hi_arg = kw.get("h_freq", pos[start + 1] if len(pos) > start + 1 else None)
        if "l_freq" not in kw and "h_freq" not in kw and start == 0 and not re.search(r"\.filter\s*\(", f.text[off:off + 60]):
            continue  # a bare filter(b, a, x) is MATLAB's or SciPy's, not MNE's
        (lo, how_lo), (hi, how_hi) = f.value(lo_arg), f.value(hi_arg)
        if lo is None and hi is None:
            continue
        edges(lo, hi, off, "code.mne.filter", how_lo, how_hi)
    # EEGLAB: pop_eegfiltnew(EEG, locutoff, hicutoff) or with names; eegfilt(data, srate, lo, hi).
    for off, body in f.calls(r"pop_eegfiltnew|pop_firws|pop_basicfilter"):
        args = _split_args(body)
        nv = _name_values(args)
        lo_arg = nv.get("locutoff", args[1] if len(args) > 1 and not nv else None)
        hi_arg = nv.get("hicutoff", args[2] if len(args) > 2 and not nv else None)
        (lo, how_lo), (hi, how_hi) = f.value(lo_arg), f.value(hi_arg)
        edges(lo, hi, off, "code.eeglab.filter", how_lo, how_hi)
    for off, body in f.calls(r"eegfilt"):
        args = _split_args(body)
        (lo, how_lo), (hi, how_hi) = f.value(args[2] if len(args) > 2 else None), f.value(args[3] if len(args) > 3 else None)
        edges(lo, hi, off, "code.eeglab.eegfilt", how_lo, how_hi)
    # SciPy: butter(N, Wn, btype, fs=...) with Wn in Hz only when fs is given.
    for off, body in f.calls(r"butter|cheby1|cheby2|ellip|firwin|iirfilter"):
        pos, kw = _kwargs(_split_args(body))
        if "fs" not in kw:
            continue
        wn_arg = kw.get("Wn", kw.get("cutoff", pos[1] if len(pos) > 1 else None))
        wn, how = f.value(wn_arg)
        btype = (kw.get("btype") or kw.get("pass_zero") or (pos[2] if len(pos) > 2 else "")).strip("'\" ").lower()
        if not wn:
            continue
        if len(wn) == 2:
            edges((wn[0],), (wn[1],), off, "code.scipy.filter", how, how)
        elif btype.startswith("high"):
            edges(wn, None, off, "code.scipy.filter", how, "")
        else:
            edges(None, wn, off, "code.scipy.filter", "", how)
    # Notch: MNE notch_filter(freqs), SciPy iirnotch(w0, Q, fs), EEGLAB cleanline.
    for off, body in f.calls(r"notch_filter"):
        pos, kw = _kwargs(_split_args(body))
        v, how = f.value(kw.get("freqs", pos[0] if pos else None))
        if v and v[0] is not None and 40 <= v[0] <= 70:
            add("notch", (v[0],), off, "code.mne.notch", how)
    for off, body in f.calls(r"iirnotch"):
        pos, kw = _kwargs(_split_args(body))
        if "fs" in kw or len(pos) >= 3:
            v, how = f.value(kw.get("w0", pos[0] if pos else None))
            if v and v[0] is not None and 40 <= v[0] <= 70:
                add("notch", (v[0],), off, "code.scipy.notch", how)
    for off, body in f.calls(r"pop_cleanline|cleanline"):
        v, how = f.value(_name_values(_split_args(body)).get("linefreqs"))
        if v and v[0] is not None:
            add("notch", (v[0],), off, "code.eeglab.cleanline", how)
    # Resampling: MNE .resample(sfreq), EEGLAB pop_resample(EEG, freq).
    for off, body in f.calls(r"resample"):
        if not re.search(r"\.resample\s*\(", f.text[off:off + 40]):
            continue
        pos, kw = _kwargs(_split_args(body))
        v, how = f.value(kw.get("sfreq", pos[0] if pos else None))
        if v and v[0] is not None and v[0] >= 50:
            add("resample", (v[0],), off, "code.mne.resample", how)
    for off, body in f.calls(r"pop_resample"):
        args = _split_args(body)
        v, how = f.value(args[1] if len(args) > 1 else None)
        if v and v[0] is not None:
            add("resample", (v[0],), off, "code.eeglab.resample", how)
    # Epochs: MNE Epochs(raw, events, event_id, tmin, tmax), EEGLAB pop_epoch(EEG, types, [a b]).
    for off, body in f.calls(r"Epochs|EpochsArray"):
        pos, kw = _kwargs(_split_args(body))
        tmin_arg = kw.get("tmin", pos[3] if len(pos) > 3 else None)
        tmax_arg = kw.get("tmax", pos[4] if len(pos) > 4 else None)
        (a, how_a), (b, how_b) = f.value(tmin_arg), f.value(tmax_arg)
        if _first(a) is not None and _first(b) is not None and _first(a) < _first(b):
            add("epoch", (_first(a), _first(b)), off, "code.mne.epochs",
                "literal" if how_a == how_b == "literal" else "variable")
        bl = kw.get("baseline")
        if bl is not None:
            v, how = f.value(bl)
            if v and len(v) == 2:
                add("baseline", v, off, "code.mne.baseline", how)
    for off, body in f.calls(r"pop_epoch"):
        args = _split_args(body)
        v, how = f.value(args[2] if len(args) > 2 else None)
        if v and len(v) == 2 and None not in v and v[0] < v[1]:
            add("epoch", v, off, "code.eeglab.epoch", how)
    for off, body in f.calls(r"apply_baseline|rescale"):
        pos, kw = _kwargs(_split_args(body))
        arg = kw.get("baseline", pos[0] if pos and "apply_baseline" in f.text[off:off + 40] else None)
        v, how = f.value(arg)
        if v and len(v) == 2:
            add("baseline", v, off, "code.mne.baseline", how)
    for off, body in f.calls(r"pop_rmbase"):
        args = _split_args(body)
        v, how = f.value(args[1] if len(args) > 1 else None)
        if v and len(v) == 2:  # EEGLAB's baseline is in milliseconds
            add("baseline", tuple(None if x is None else x / 1000.0 for x in v), off, "code.eeglab.rmbase", how)
    # ICA: MNE ICA(n_components=), scikit-learn FastICA(n_components=), EEGLAB runica(..., 'pca', N).
    for off, body in f.calls(r"ICA|FastICA|ica"):
        pos, kw = _kwargs(_split_args(body))
        v, how = f.value(kw.get("n_components"))
        if v and v[0] is not None and v[0] >= 2 and float(v[0]).is_integer():
            add("ica_components", (v[0],), off, "code.ica", how)
    for off, body in f.calls(r"pop_runica|runica"):
        nv = _name_values(_split_args(body))
        v, how = f.value(nv.get("pca") or nv.get("pcakeep"))
        if v and v[0] is not None and v[0] >= 2:
            add("ica_components", (v[0],), off, "code.eeglab.runica", how)
    # Statistics: alpha= keywords outside plots, permutations.
    for off, body in f.calls(r"[A-Za-z_]\w*"):
        pos, kw = _kwargs(_split_args(body))
        head = f.text[off:off + 60].split("(")[0]
        if "alpha" in kw and not re.search(r"plot|scatter|fill|bar|hist|span|imshow|line|text|legend|errorbar|"
                                           r"violin|box|heatmap|contour|patch|axh|axv|annotate|sns|plt|ax\b", head, re.I):
            v, how = f.value(kw["alpha"])
            if v and v[0] is not None and 0 < v[0] <= 0.1:
                add("alpha", (v[0],), off, "code.alpha", how)
        for key in ("n_permutations", "n_resamples", "n_perm", "nperm"):
            if key in kw:
                v, how = f.value(kw[key])
                if v and v[0] is not None and v[0] >= 10:
                    add("permutations", (v[0],), off, "code.permutations", how)
        if "reject" in kw and not re.search(r"blink|\beog|\becg|heartbeat", body, re.I):  # not the EOG's epochs
            m = re.search(r"['\"]?eeg['\"]?\s*[=:]\s*(" + _CN + r")", kw["reject"])
            if m:
                volts = float(m.group(1))
                add("reject", (volts * 1e6 if volts < 1e-2 else volts,), off, "code.mne.reject", "literal")
    for off, body in f.calls(r"pop_eegthresh"):
        args = _split_args(body)
        v, how = f.value(args[4] if len(args) > 4 else None)
        if v and v[0] is not None:
            add("reject", (abs(v[0]),), off, "code.eeglab.thresh", how)
    for m in re.finditer(r"\b(?:p|pval|p_val|pvals|p_vals|pvalue|p_value|pvalues|p_values|p_corr|p_fdr|pcorr|p_adj)"
                         r"\b(?:\[[^\]\n]{0,20}\])?\s*<=?\s*(" + _CN + r")", f.text):
        v = float(m.group(1))
        if 0 < v <= 0.1:
            add("alpha", (v,), m.start(), "code.p-threshold", "weak")
    # Assignments with telling names, FieldTrip's cfg fields included.
    names: list[tuple[str, str, Callable[[tuple[float | None, ...]], tuple[float | None, ...] | None]]] = [
        (r"(?:cfg\.)?hpfreq|l_freq|lfreq|hp_freq|highpass(?:_freq)?|hpf|high_pass|locutoff|f_low|low_cut|lowcut",
         "highpass", lambda v: v if len(v) == 1 else None),
        (r"(?:cfg\.)?lpfreq|h_freq|hfreq|lp_freq|lowpass(?:_freq)?|lpf|low_pass|hicutoff|f_high|high_cut|highcut",
         "lowpass", lambda v: v if len(v) == 1 else None),
        (r"cfg\.bpfreq|bandpass|band_pass|filter_band|filt_band", "band", lambda v: v if len(v) == 2 else None),
        (r"cfg\.dftfreq|line_freq|linefreq|notch_freq|notch|powerline", "notch", lambda v: v[:1]),
        (r"cfg\.resamplefs|resample_freq|resample_sfreq|new_sfreq|target_sfreq|resample_fs|new_fs", "resample",
         lambda v: v if len(v) == 1 else None),
        (r"sfreq|s_freq|fs|srate|sampling_rate|sampling_freq|sample_rate|samplerate|EEG\.srate", "sampling",
         lambda v: v if len(v) == 1 and (v[0] or 0) >= 50 else None),
        (r"cfg\.baselinewindow|cfg\.baseline|baseline|baseline_window|bl_window|baseline_period", "baseline",
         lambda v: v if len(v) == 2 else None),
        (r"cfg\.numcomponent|n_components|n_comp|ncomp|num_components", "ica_components",
         lambda v: v if len(v) == 1 and (v[0] or 0) >= 2 and float(v[0]).is_integer() else None),
        (r"cfg\.alpha|alpha|alpha_level|sig_level|significance_level", "alpha",
         lambda v: v if len(v) == 1 and 0 < (v[0] or 0) <= 0.1 else None),
        (r"cfg\.numrandomization|n_permutations|n_perm|nperm|num_perm|n_perms|nperms|n_shuffles|num_permutations",
         "permutations", lambda v: v if len(v) == 1 and (v[0] or 0) >= 10 else None),
    ]
    tmin = tmax = prestim = poststim = None
    for m in _ASSIGN_RE.finditer(f.text):
        name, v = m.group(1), f.literal(m.group(2))
        if v is None:
            continue
        low = name.lower()
        if low in ("tmin", "t_min", "epoch_tmin"):
            tmin = (v, m.start())
        elif low in ("tmax", "t_max", "epoch_tmax"):
            tmax = (v, m.start())
        elif low == "cfg.trialdef.prestim":
            prestim = (v, m.start())
        elif low == "cfg.trialdef.poststim":
            poststim = (v, m.start())
        for pattern, kind, keep in names:
            if re.fullmatch(pattern, name, re.I):
                kept = keep(v)
                if kept is None:
                    continue
                rule = "code.fieldtrip" if low.startswith("cfg.") else "code.name"
                how = "literal" if low.startswith("cfg.") else "variable"
                if kind == "band":
                    if None not in kept and kept[0] < kept[1]:
                        add("highpass", kept[:1], m.start(), rule, how)
                        add("lowpass", kept[1:], m.start(), rule, how)
                elif kind == "baseline" and low.startswith("cfg.") and kept == (None, None):
                    continue
                else:
                    add(kind, kept, m.start(), rule, how)
                break
    for a, b, rule, sign in ((tmin, tmax, "code.name", 1.0), (prestim, poststim, "code.fieldtrip", -1.0)):
        if a and b and a[0][0] is not None and b[0][0] is not None and sign * a[0][0] < b[0][0]:
            add("epoch", (sign * a[0][0], b[0][0]), min(a[1], b[1]), rule,
                "literal" if rule == "code.fieldtrip" else "variable")
    return _dedupe(out)


def _dedupe(params: list[Param]) -> list[Param]:
    seen, out = set(), []
    for p in params:
        key = (p.kind, p.values, p.where, p.path)
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


# --------------------------------------------------------------------------------- comparison


def _confidence(paper: Param, code: Param) -> str:
    if paper.strength == "strong" and code.strength == "strong":
        return "high"
    if paper.strength == "weak" and code.strength == "weak":
        return "low"
    return "medium"


def compare_pair(pair: int, paper: list[Param], code: list[Param], text: str = "") -> list[Finding]:
    """A paragraph's settings against the settings of the code lines aligned with it. No gap when the code's
    value is written in the paragraph itself ("downsampled from 19,525 to 355 Hz")."""
    out = []
    for kind in UNITS:
        cs = [c for c in code if c.kind == kind]
        ps = [p for p in paper if p.kind in COMPATIBLE[kind]]
        if not cs or not ps:
            continue
        for p in _distinct(ps):
            hit = next((c for c in cs if same_kind(kind, p.values, c.values)), None)
            others = tuple(sorted({c.values for c in cs if not same_kind(kind, p.values, c.values)}, key=str))
            if hit:
                out.append(Finding("pair", kind, "match", _confidence(p, hit), p, hit, pair, others))
            elif kind == "sampling":
                pass  # a code's fs is the recording's rate or the analysis' rate: never a gap alone, only a match
            elif not (text and all(mentioned(c.values, kind, text) for c in cs)):
                out.append(Finding("pair", kind, "gap", _confidence(p, cs[0]), p, cs[0], pair, others))
    return out


def compare_paper(paper: list[Param], code: list[Param], undocumented: bool = True) -> list[Finding]:
    """Every value the paper states against every value of its kind in the whole code."""
    out = []
    for kind in UNITS:
        cs = [c for c in code if c.kind == kind]
        ps = [p for p in paper if p.kind == kind]
        for p in _distinct(ps):
            if not cs:
                out.append(Finding("paper", kind, "not_found", "low" if p.strength == "weak" else "medium", p, None))
                continue
            hit = next((c for c in cs if same_kind(kind, p.values, c.values)), None)
            others = tuple(sorted({c.values for c in cs if not same_kind(kind, p.values, c.values)}, key=str))
            if hit:
                out.append(Finding("paper", kind, "match", _confidence(p, hit), p, hit, None, others))
            else:
                # Not a gap: over a whole repository, another value of the kind is most often another analysis
                # (rules-v3, measured on 60 papers never seen: 0 true gaps of 25). Only an aligned pair says gap.
                best = next((c for c in cs if c.strength == "strong"), cs[0])
                out.append(Finding("paper", kind, "not_found", _confidence(p, best), p, best, None, others))
        compat = [p for p in paper if p.kind in COMPATIBLE[kind]]
        if undocumented and kind in UNDOCUMENTED_KINDS and cs and not compat:
            for c in _distinct(cs):
                out.append(Finding("paper", kind, "undocumented", "medium" if c.strength == "strong" else "low",
                                   None, c))
    return out


def _distinct(params: list[Param]) -> list[Param]:
    seen, out = [], []
    for p in params:
        if not any(same(p.values, q) and len(p.values) == len(q) for q in seen):
            seen.append(p.values)
            out.append(p)
    return out


# Code that is not the study's own analysis: examples, demonstrations, unit tests, bundled libraries,
# simulations (on top of the alignment's own skipped folders, align._SKIP_PATH). By folder, never by a file
# named *_test: in a study's code that is often a statistical test.
NOT_THE_STUDY = re.compile(
    r"(?:^|/)(?:examples?|demos?|tutorials?|tests?|testing|external[\w-]+|dependencies|simulations?|synthetic[\w-]*|"
    r"[\w-]*toolbox(?:es)?[\w-]*|"
    r"numerical_sim[\w-]*|brainstorm\d*|mne[-_]python)(?:/|$)|(?:^|/)demo[_-][^/]*$|(?:^|/)[^/]*tutorial[^/]*$",
    re.I)
# A power of ten written in superscript (10<sup>4</sup>) loses its exponent in the plain text: kept as 10^4.
_SUP_POWER = re.compile(r"\b10\s*<sup>\s*(\d{1,2})\s*</sup>")


# For the whole paper (not for an aligned pair, where the alignment chose the file): a file named after
# another signal, and a filter or a resampling made for the ICA's own copy of the data, are no step the
# paper's Methods state for the EEG itself.
_OTHER_SIGNAL_FILE = re.compile(r"(?:^|[_\-. ])(?:scr|gsr|eda|emg|ecg|ekg|eye|eyes|eyetrack\w*|pupil\w*|gaze|"
                                r"respirat\w*|breath\w*)(?:[_\-. ]|$)", re.I)
_FOR_ICA = re.compile(r"(?<![a-z])ica(?![a-z])", re.I)  # the line itself: raw_ica = raw.copy().filter(1, None)
_FOR_ICA_FILE = re.compile(r"for_?ica|4_?ica|pre_?ica|ica_?prep|fit[-_]?ica", re.I)  # a file made only for the ICA's copy
_ICA_COPY_KINDS = frozenset({"highpass", "lowpass", "resample"})


def _for_the_whole_paper(c: Param) -> bool:
    name = c.path.rsplit("/", 1)[-1]
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name.rsplit(".", 1)[0])  # averageSCR: average_SCR
    return not _OTHER_SIGNAL_FILE.search(words + ".")


def ica_copy(c: Param) -> bool:
    """A filter or a resampling made for the ICA's own copy of the data (raw_ica = raw.copy().filter(1, None))."""
    name = c.path.rsplit("/", 1)[-1]
    return c.kind in _ICA_COPY_KINDS and bool(_FOR_ICA_FILE.search(name) or _FOR_ICA.search(c.surface))


_ICA_WORDS = re.compile(r"\bica\b|independent component")


def _about_ica(p: Param) -> bool:
    return bool(_ICA_WORDS.search(p.surface))


def paragraphs(xml: str) -> list[align.Paragraph]:
    """The paper's paragraphs as the alignment numbers them, a superscript power of ten kept."""
    return align.paper_paragraphs(_SUP_POWER.sub(r"10^\1", xml))


def review(paragraphs: list[align.Paragraph], files: list[dict], pairs: Iterable[dict]) -> list[Finding]:
    """The findings of one paper: its paragraphs, its code files (dicts with repo, path, language,
    text) and the aligned pairs (dicts with pair, paragraph, repo, path, start_line, end_line)."""
    paper_by_para = {p.index: _paper_params(p.index, p.text) for p in paragraphs}
    text_of = {p.index: p.text for p in paragraphs}
    code_by_file: dict[tuple[str, str], list[Param]] = {}
    for fd in files:
        text = fd.get("text") or ""
        if (not text or len(text.encode("utf-8", "ignore")) > MAX_FILE_BYTES or align._SKIP_PATH.search(fd["path"])
                or NOT_THE_STUDY.search(fd["path"])):
            continue
        code_by_file[(fd["repo"], fd["path"])] = _code_params(_File(fd["repo"], fd["path"], fd.get("language") or "",
                                                                    text))
    out: list[Finding] = []
    for pr in pairs:
        ps = paper_by_para.get(pr["paragraph"], [])
        cs = [c for c in code_by_file.get((pr["repo"], pr["path"]), [])
              if pr["start_line"] <= c.where <= pr["end_line"]]
        if not any(_about_ica(p) for p in ps):
            cs = [c for c in cs if not ica_copy(c)]
        out += compare_pair(pr["pair"], ps, cs, text_of.get(pr["paragraph"], ""))
    all_paper = [p for ps in paper_by_para.values() for p in ps]
    all_code = [c for cs in code_by_file.values() for c in cs if _for_the_whole_paper(c)]
    # The ICA's own copy is compared only with what the paper says of the ICA ("1 Hz high-pass for the ICA").
    out += compare_paper([p for p in all_paper if not _about_ica(p)], [c for c in all_code if not ica_copy(c)])
    out += compare_paper([p for p in all_paper if _about_ica(p)], all_code, undocumented=False)
    return out


# ------------------------------------------------------------------------------------ storage

SCHEMA = """
CREATE TABLE IF NOT EXISTS finding (
    id            INTEGER PRIMARY KEY,
    article_id    TEXT NOT NULL,
    doi           TEXT NOT NULL DEFAULT '',
    scope         TEXT NOT NULL CHECK (scope IN ('pair', 'paper')),
    pair          INTEGER,
    kind          TEXT NOT NULL,
    verdict       TEXT NOT NULL CHECK (verdict IN ('match', 'gap', 'not_found', 'undocumented')),
    confidence    TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    unit          TEXT NOT NULL,
    paper_value   TEXT NOT NULL DEFAULT '',
    paper_phrase  TEXT NOT NULL DEFAULT '',
    paper_rule    TEXT NOT NULL DEFAULT '',
    paragraph     INTEGER,
    code_value    TEXT NOT NULL DEFAULT '',
    code_text     TEXT NOT NULL DEFAULT '',
    code_rule     TEXT NOT NULL DEFAULT '',
    other_values  TEXT NOT NULL DEFAULT '[]',
    repo          TEXT NOT NULL DEFAULT '',
    path          TEXT NOT NULL DEFAULT '',
    line          INTEGER,
    method        TEXT NOT NULL,
    computed_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS i_finding_article ON finding(article_id);
CREATE INDEX IF NOT EXISTS i_finding_verdict ON finding(verdict, kind);
CREATE TABLE IF NOT EXISTS reviewed (
    article_id    TEXT PRIMARY KEY,
    doi           TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL,
    findings      INTEGER NOT NULL DEFAULT 0,
    method        TEXT NOT NULL,
    computed_at   REAL NOT NULL
);
"""


def open_out(path: Path | str) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")  # a finding reviewed again takes its second reading with it
    con.executescript(SCHEMA)
    return con


def open_source(path: Path | str) -> sqlite3.Connection:
    """The harvester's database, read-only: this module never writes there."""
    path = Path(path).resolve()
    if not path.exists():
        raise SystemExit(f"{path}: no such database")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def save(out: sqlite3.Connection, article_id: str, doi: str, status: str, found: list[Finding]) -> None:
    now = time.time()
    out.execute("DELETE FROM finding WHERE article_id = ?", (article_id,))
    for f in found:
        p, c = f.paper, f.code
        out.execute(
            "INSERT INTO finding (article_id, doi, scope, pair, kind, verdict, confidence, unit, paper_value, "
            "paper_phrase, paper_rule, paragraph, code_value, code_text, code_rule, other_values, repo, path, line, "
            "method, computed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (article_id, doi, f.scope, f.pair, f.kind, f.verdict, f.confidence, UNITS[f.kind],
             _fmt(p.values) if p else "", p.surface if p else "", p.rule if p else "", p.where if p else None,
             _fmt(c.values) if c else "", c.surface if c else "", c.rule if c else "",
             json.dumps([_fmt(v) for v in f.others]), c.repo if c else "", c.path if c else "",
             c.where if c else None, METHOD, now))
    out.execute("INSERT OR REPLACE INTO reviewed (article_id, doi, status, findings, method, computed_at) "
                "VALUES (?, ?, ?, ?, ?, ?)", (article_id, doi, status, len(found), METHOD, now))


# ----------------------------------------------------------------------- reading the harvest

def _has_column(con: sqlite3.Connection, table: str, column: str) -> bool:
    return any(r[1] == column for r in con.execute(f"PRAGMA table_info({table})"))


def _has_table(con: sqlite3.Connection, table: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


def _archive():
    """The reader of the texts that left the database for the external disk (oscr/textarchive.py). Its
    folder: `OSCR_TEXT_ARCHIVE` in the environment, otherwise the one the nightly publication writes."""
    from . import textarchive
    from .cli import settings
    chosen = os.environ.get("OSCR_TEXT_ARCHIVE", "")
    return textarchive.reader(textarchive.default_root(settings() | ({"OSCR_TEXT_ARCHIVE": chosen} if chosen else {})))


def code_files(con: sqlite3.Connection, article_id: str, only: set[tuple[str, str]] | None = None) -> list[dict]:
    """The paper's script files, as the alignment read them; `only` these (repository, path). A text that
    left the database is read from the archive; one that cannot be read there raises
    `textarchive.Unavailable`: a paper is never judged as if its code did not exist."""
    archived = "f.archived" if _has_column(con, "file", "archived") else "''"
    files = []
    for r in con.execute(
            f"SELECT DISTINCT f.repo, f.path, f.language, f.text, {archived} AS archived FROM file f "
            "JOIN link l ON l.repo = f.repo WHERE l.article_id = ? AND l.role = 'code' AND f.kind = 'script' "
            f"AND (f.text IS NOT NULL OR {archived} != '')", (article_id,)):
        if only is None or (r["repo"], r["path"]) in only:
            files.append({"repo": r["repo"], "path": r["path"], "language": r["language"],
                          "text": r["text"] if r["text"] is not None else _archive().get(r["archived"])})
    return files


def cached_fulltext(cache: Path | str, article: sqlite3.Row) -> str | None:
    """The paper's JATS from the harvester's cache, never from the network. The recent answers are on the
    internal disk (`cache`); the old ones, on the external one, are looked for in `OSCR_COLD_CACHE` (the
    environment) only when the text is not here."""
    from .net import Cache
    from .sources import europepmc
    fid = article["fulltext_id"] or article["pmcid"]
    if not fid:
        return None
    for folder in filter(None, (str(cache), os.environ.get("OSCR_COLD_CACHE", ""))):
        r = Cache(Path(folder)).read(f"{europepmc.BASE}/{fid}/fullTextXML", None)
        if r is not None and r.status == 200 and r.text.lstrip().startswith("<"):
            return r.text
    return None


def candidates(con: sqlite3.Connection, modalities: list[str], dois: list[str], limit: int,
               redo_done: set[str]) -> list[sqlite3.Row]:
    """The papers to review: with aligned pairs, in the modalities asked, most recent first."""
    where = ["EXISTS (SELECT 1 FROM alignment x WHERE x.article_id = a.id)"]
    args: list = []
    if dois:
        where.append(f"lower(a.doi) IN ({', '.join('?' * len(dois))})")
        args += [d.lower() for d in dois]
    elif modalities and _has_table(con, "paper_category"):
        where.append(f"EXISTS (SELECT 1 FROM paper_category c WHERE c.article_id = a.id AND c.facet = 'modality' "
                     f"AND c.value IN ({', '.join('?' * len(modalities))}))")
        args += modalities
    rows = con.execute(f"SELECT a.id, a.doi, a.fulltext_id, a.pmcid FROM article a WHERE {' AND '.join(where)} "
                       "ORDER BY a.published DESC", args).fetchall()
    rows = [r for r in rows if dois or r["id"] not in redo_done]
    return rows[:limit] if limit else rows


def run(source: sqlite3.Connection, out: sqlite3.Connection, cache: Path | str, *, modalities: list[str],
        dois: list[str] | None = None, limit: int = 0, redo: bool = False,
        report: Callable[[str], None] = print) -> dict[str, int]:
    """Review the candidate papers; returns counts by status and by verdict."""
    done = set() if redo else {r[0] for r in out.execute(
        "SELECT article_id FROM reviewed WHERE method = ? AND status = 'reviewed'", (METHOD,))}  # a text missing one night is looked for again
    tally: dict[str, int] = defaultdict(int)
    rows = candidates(source, modalities, dois or [], limit, done)
    for n, a in enumerate(rows, 1):
        xml = cached_fulltext(cache, a)
        if not xml:
            save(out, a["id"], a["doi"], "no_fulltext_in_cache", [])
            tally["no_fulltext_in_cache"] += 1
            continue
        pairs = [dict(r) for r in source.execute(
            "SELECT pair, paragraph, repo, path, start_line, end_line FROM alignment WHERE article_id = ? ORDER BY pair",
            (a["id"],))]
        try:
            code = code_files(source, a["id"])
        except Unavailable as e:
            # Not saved: the paper is reviewed the next night.
            tally["code_unavailable"] += 1
            report(f"{a['doi']}: left for the next night ({e})")
            continue
        found = review(paragraphs(xml), code, pairs)
        save(out, a["id"], a["doi"], "reviewed", found)
        tally["reviewed"] += 1
        for f in found:
            tally[f"{f.scope}:{f.verdict}"] += 1
        if n % 50 == 0:
            out.commit()
            report(f"{n}/{len(rows)} papers")
    out.commit()
    return dict(tally)


# ------------------------------------------------------------------------- reading the results

def show(out: sqlite3.Connection, doi: str) -> str:
    rows = out.execute("SELECT * FROM finding WHERE lower(doi) = lower(?) ORDER BY scope DESC, kind, pair",
                       (doi,)).fetchall()
    if not rows:
        st = out.execute("SELECT status FROM reviewed WHERE lower(doi) = lower(?)", (doi,)).fetchone()
        return f"{doi}: " + (f"no finding ({st['status']})" if st else "not reviewed yet")
    lines = [f"{doi}: {len(rows)} findings ({METHOD})"]
    for r in rows:
        where = f"pair {r['pair']}" if r["scope"] == "pair" else "whole paper"
        lines.append(f"- [{r['verdict']}, {r['confidence']}] {r['kind']} ({r['unit']}), {where}")
        if r["paper_value"]:
            lines.append(f"    paper says {r['paper_value']}: \"{r['paper_phrase']}\"")
        if r["code_value"]:
            lines.append(f"    code sets  {r['code_value']}: {r['code_text']}  ({r['path']}:{r['line']})")
        others = json.loads(r["other_values"])
        if others:
            lines.append(f"    other values in the code: {', '.join(others)}")
    return "\n".join(lines)


def stats(out: sqlite3.Connection) -> str:
    lines = []
    for r in out.execute("SELECT status, COUNT(*) n FROM reviewed GROUP BY status ORDER BY n DESC"):
        lines.append(f"papers {r['status']}: {r['n']}")
    lines.append("findings by scope, verdict and kind:")
    for r in out.execute("SELECT scope, verdict, kind, COUNT(*) n FROM finding GROUP BY scope, verdict, kind "
                         "ORDER BY scope, verdict, n DESC"):
        lines.append(f"  {r['scope']:5} {r['verdict']:12} {r['kind']:15} {r['n']}")
    return "\n".join(lines)


SAMPLE_COLUMNS = ["finding", "doi", "scope", "kind", "verdict", "confidence", "unit", "paper_value", "paper_phrase",
                  "code_value", "code_text", "path", "line", "label", "comment"]


def sample(out: sqlite3.Connection, csv_path: Path | str, n: int = 50, seed: int = 1) -> int:
    """A sample to label by hand, spread over the verdicts and the kinds (``label``: right or wrong)."""
    rows = out.execute("SELECT * FROM finding WHERE verdict IN ('match', 'gap') ORDER BY id").fetchall()
    groups: dict[tuple[str, str], list[sqlite3.Row]] = defaultdict(list)
    for r in rows:
        groups[(r["verdict"], r["kind"])].append(r)
    rng = random.Random(seed)
    for g in groups.values():
        rng.shuffle(g)
    picked: list[sqlite3.Row] = []
    while len(picked) < n and any(groups.values()):
        for key in sorted(groups):
            if groups[key] and len(picked) < n:
                picked.append(groups[key].pop())
    path = Path(csv_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=SAMPLE_COLUMNS)
        w.writeheader()
        for r in picked:
            w.writerow({"finding": r["id"], **{k: r[k] for k in SAMPLE_COLUMNS[1:-2]}, "label": "", "comment": ""})
    return len(picked)


def measure(csv_path: Path | str) -> str:
    """The share of findings labelled right, per verdict and per kind, from a labelled sample."""
    right: dict[tuple[str, str], int] = defaultdict(int)
    total: dict[tuple[str, str], int] = defaultdict(int)
    with Path(csv_path).open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            label = (row.get("label") or "").strip().lower()
            if label not in ("right", "wrong", "r", "w", "yes", "no", "y", "n", "1", "0"):
                continue
            ok = label in ("right", "r", "yes", "y", "1")
            for key in ((row["verdict"], "all"), (row["verdict"], row["kind"]), ("all", "all")):
                total[key] += 1
                right[key] += ok
    if not total:
        return "no labelled row (write right or wrong in the label column)"
    lines = ["share of findings labelled right (precision):"]
    for key in sorted(total, key=lambda k: (k[0] != "all", k[0], k[1] != "all", k[1])):
        lines.append(f"  {key[0]:6} {key[1]:15} {right[key]:4}/{total[key]:<4} = {100 * right[key] / total[key]:.0f} %")
    return "\n".join(lines)


def main(a) -> int:
    """`oscr findings run|show|stats|sample|measure|second-read`."""
    from . import secondread
    out = secondread.open_out(a.findings_db)
    try:
        if a.action == "run":
            mods = [] if a.modality == "all" else [m.strip() for m in a.modality.split(",") if m.strip()]
            src = open_source(a.db)
            try:
                t0 = time.time()
                tally = run(src, out, a.cache, modalities=mods, dois=a.doi, limit=a.limit, redo=a.redo,
                            report=lambda m: print(m, flush=True))
            finally:
                src.close()
            print(", ".join(f"{k} {v}" for k, v in sorted(tally.items())) or "no paper to review",
                  f"({time.time() - t0:.0f} s, written to {a.findings_db})")
        elif a.action == "show":
            if not a.doi:
                raise SystemExit("show needs --doi")
            for d in a.doi:
                print(show(out, d))
        elif a.action == "stats":
            print(stats(out))
        elif a.action == "sample":
            k = sample(out, a.csv, a.size, a.seed)
            print(f"{k} findings written to {a.csv}: write right or wrong in the label column, then "
                  f"`oscr findings measure --csv {a.csv}`")
        elif a.action == "measure":
            print(measure(a.csv))
            print(secondread.measure(out, a.csv))
        elif a.action == "dossier":
            from . import dossier
            if len(a.doi) != 1:
                raise SystemExit("dossier needs one --doi")
            src = open_source(a.db)
            try:
                d, key = dossier.build(out, src, a.cache, a.doi[0])
            finally:
                src.close()
            target = a.out or f"data/review/dossiers/{re.sub(r'[^A-Za-z0-9._-]+', '_', a.doi[0])}.json"
            p, k = dossier.write(d, key, target)
            print(f"{len(d['cards'])} cards for {a.doi[0]}: {p} (the key, kept apart from the reviewer: {k})")
        elif a.action == "second-read":
            if a.now:
                print("--now: the model runs outside 01:00-07:00 (rule D6), for a test", flush=True)
            src = open_source(a.db)
            try:
                tally = secondread.run(out, src, a.cache, secondread.Ollama(a.ollama), model=a.model,
                                       limit=a.limit, now=a.now, first=secondread.sample_ids(a.csv),
                                       only_first=a.sample_only,
                                       nightly_lock=Path(a.nightly_lock) if a.nightly_lock else None,
                                       report=lambda m: print(m, flush=True))
            finally:
                src.close()
            print(", ".join(f"{k} {v}" for k, v in sorted(tally.items())) or "no flagged finding to read")
    finally:
        out.close()
    return 0
