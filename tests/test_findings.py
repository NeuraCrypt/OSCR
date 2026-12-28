"""Tests for oscr.findings (code review, phase 1: the paper's stated settings against its code's).

Self-contained: small paragraphs, small code files and a throwaway harvester database written here.
"""
from __future__ import annotations

import csv
import sqlite3
import time
from pathlib import Path

import pytest

from oscr import align, db, findings, textarchive
from oscr.findings import _code_params, _File, _paper_params, same
from oscr.net import Cache, Response
from oscr.sources import europepmc


def paper(text: str) -> dict[str, set]:
    out: dict[str, set] = {}
    for p in _paper_params(0, text):
        out.setdefault(p.kind, set()).add(p.values)
    return out


def code(text: str, path: str = "a.py", language: str = "Python") -> dict[str, set]:
    out: dict[str, set] = {}
    for p in _code_params(_File("r", path, language, text)):
        out.setdefault(p.kind, set()).add(p.values)
    return out


# ------------------------------------------------------------------------------ paper side


def test_filters_in_their_usual_wordings():
    assert paper("Data were band-pass filtered between 0.1 and 40 Hz.") == {"highpass": {(0.1,)}, "lowpass": {(40.0,)}}
    assert paper("A 0.5–30 Hz band-pass filter was applied.") == {"highpass": {(0.5,)}, "lowpass": {(30.0,)}}
    assert paper("Signals were filtered from 1 to 45 Hz.") == {"highpass": {(1.0,)}, "lowpass": {(45.0,)}}
    got = paper("A high-pass filter of 1 Hz and a low-pass filter at 30 Hz were applied.")
    assert got == {"highpass": {(1.0,)}, "lowpass": {(30.0,)}}
    assert paper("We applied a 0.1 Hz high-pass filter.") == {"highpass": {(0.1,)}}


def test_the_low_pass_number_is_not_read_as_the_high_pass():
    assert paper("Data were high-pass filtered and then low-pass filtered at 40 Hz.") == {"lowpass": {(40.0,)}}


def test_a_frequency_band_of_analysis_is_not_a_filter():
    assert paper("Alpha power (8–12 Hz) was larger in the eyes-closed condition.") == {}


def test_notch_sampling_and_resampling():
    got = paper("EEG was recorded at 1000 Hz and downsampled to 250 Hz. A notch filter at 50 Hz removed line noise.")
    assert got == {"sampling": {(1000.0,)}, "resample": {(250.0,)}, "notch": {(50.0,)}}
    assert paper("The sampling rate was 2 kHz.") == {"sampling": {(2000.0,)}}


def test_epoch_and_baseline_in_seconds_with_signs():
    got = paper("Epochs were extracted from −200 to 800 ms relative to stimulus onset and baseline corrected "
                "using the −200 to 0 ms interval.")
    assert got == {"epoch": {(-0.2, 0.8)}, "baseline": {(-0.2, 0.0)}}
    assert paper("Data were segmented into epochs from 500 ms before to 1500 ms after the cue.") == \
        {"epoch": {(-0.5, 1.5)}}
    assert paper("The 200 ms prestimulus interval served as baseline.") == {"baseline": {(-0.2, 0.0)}}


def test_a_time_range_without_an_epoch_word_is_not_an_epoch():
    assert paper("The N170 was measured between 150 and 200 ms.") == {}


def test_ica_components_and_not_the_removed_ones():
    assert paper("ICA was computed with 30 components.") == {"ica_components": {(30.0,)}}
    assert paper("After ICA, 2 components were removed.") == {}


def test_statistics_settings():
    assert paper("A p < 0.05 was considered significant.") == {"alpha": {(0.05,)}}
    assert paper("The significance level was set to 0.01.") == {"alpha": {(0.01,)}}
    assert paper("Cluster-based permutation tests with 1,000 permutations were used.") == {"permutations": {(1000.0,)}}
    assert paper("Alpha (8-12 Hz) power differed.") == {}  # the band, not a threshold


def test_amplitude_rejection_needs_a_rejection_word():
    assert paper("Trials with amplitudes exceeding ±100 µV were rejected.") == {"reject": {(100.0,)}}
    assert paper("The P300 peaked above 10 µV.") == {}


# ------------------------------------------------------------------------------- code side

MNE = """import mne
l_freq = 0.1
raw.filter(l_freq, 40.)
raw.notch_filter(np.arange(50, 251, 50))
raw.resample(250)
# raw.filter(2, 20)
epochs = mne.Epochs(raw, events, event_id, tmin=-0.2, tmax=0.8, baseline=(None, 0), reject=dict(eeg=100e-6))
ica = ICA(n_components=20, random_state=97)
T_obs, clusters, p, H0 = permutation_cluster_test(X, n_permutations=1000, threshold=None)
plt.fill_between(x, y1, y2, alpha=0.05)
sig = p_values < 0.05
"""


def test_mne_calls_variables_and_units():
    got = code(MNE)
    assert got["highpass"] == {(0.1,)}  # through the variable l_freq
    assert got["lowpass"] == {(40.0,)}
    assert got["notch"] == {(50.0,)}
    assert got["resample"] == {(250.0,)}
    assert got["epoch"] == {(-0.2, 0.8)}
    assert got["baseline"] == {(None, 0.0)}
    assert [v[0] for v in got["reject"]] == [pytest.approx(100.0)]  # MNE's volts, in microvolts
    assert got["ica_components"] == {(20.0,)}
    assert got["permutations"] == {(1000.0,)}
    assert got["alpha"] == {(0.05,)}  # from the p-value comparison, not from the plot's transparency


def test_commented_out_code_is_not_what_the_code_does():
    assert code("# raw.filter(2, 20)\n") == {}
    assert code("x = 1  # raw.filter(2, 20)\n") == {}
    assert code("% EEG = pop_eegfiltnew(EEG, 1, 30);\n", "a.m", "MATLAB") == {}


def test_plot_transparency_is_not_a_threshold():
    assert code("plt.plot(x, y, alpha=0.1)\nax.axvspan(0, 1, alpha=0.05)\n") == {}


EEGLAB_FIELDTRIP = """EEG = pop_eegfiltnew(EEG, 'locutoff', 1, 'hicutoff', 30); % 0.5
EEG = pop_resample(EEG, 256);
EEG = pop_epoch(EEG, {'S1'}, [-0.5 1]);
EEG = pop_rmbase(EEG, [-500 0]);
cfg.bpfreq = [1 30];
cfg.trialdef.prestim = 0.2;
cfg.trialdef.poststim = 0.8;
cfg.numrandomization = 5000;
cfg.alpha = 0.025;
x = data';
"""


def test_eeglab_and_fieldtrip():
    got = code(EEGLAB_FIELDTRIP, "pre.m", "MATLAB")
    assert got["highpass"] == {(1.0,)}
    assert got["lowpass"] == {(30.0,)}
    assert got["resample"] == {(256.0,)}
    assert got["epoch"] == {(-0.5, 1.0), (-0.2, 0.8)}
    assert got["baseline"] == {(-0.5, 0.0)}  # pop_rmbase counts in milliseconds
    assert got["permutations"] == {(5000.0,)}
    assert got["alpha"] == {(0.025,)}


def test_eeglab_positional_filter_and_scipy_with_fs():
    assert code("EEG = pop_eegfiltnew(EEG, [], 40);\n", "a.m", "MATLAB") == {"lowpass": {(40.0,)}}
    got = code("b, a = butter(4, [1, 40], btype='band', fs=250)\nb2, a2 = iirnotch(60, 30, fs=250)\n")
    assert got == {"highpass": {(1.0,)}, "lowpass": {(40.0,)}, "notch": {(60.0,)}}
    assert code("b, a = butter(4, 0.1, 'high')\n") == {}  # a cutoff relative to Nyquist: not read


def test_a_name_assigned_two_values_is_not_resolved():
    params = _code_params(_File("r", "a.py", "Python", "hp = 0.1\nhp = 1\nraw.filter(hp, None)\n"))
    assert all(p.rule != "code.mne.filter" for p in params)


def test_line_numbers_are_the_readers():
    params = _code_params(_File("r", "a.py", "Python", MNE))
    lines = {p.kind: p.where for p in params if p.rule.startswith("code.mne")}
    assert lines["lowpass"] == 3 and lines["resample"] == 5 and lines["epoch"] == 7


# ------------------------------------------------------------------------------ comparison


def test_same_compares_the_defined_ends():
    assert same((-0.2, 0.0), (None, 0.0))
    assert not same((-0.2, 0.0), (-0.1, 0.0))
    assert not same((None,), (None,))
    assert same((100.0,), (100.00000000000001,))


def test_review_finds_matches_gaps_and_what_the_paper_never_says():
    paragraphs = [
        align.Paragraph(0, "Methods", "Data were band-pass filtered between 0.1 and 40 Hz. Epochs were extracted "
                                      "from -200 to 800 ms. ICA was computed with 30 components."),
    ]
    files = [{"repo": "github.com/x/y", "path": "pre.py", "language": "Python",
              "text": "raw.filter(1., 40.)\nraw.resample(200)\nepochs = mne.Epochs(raw, ev, tmin=-0.2, tmax=0.8)\n"}]
    pairs = [{"pair": 1, "paragraph": 0, "repo": "github.com/x/y", "path": "pre.py", "start_line": 1, "end_line": 3}]
    found = findings.review(paragraphs, files, pairs)
    by = {(f.scope, f.kind, f.verdict) for f in found}
    assert ("pair", "highpass", "gap") in by  # paper 0.1 Hz, code 1 Hz
    assert ("pair", "lowpass", "match") in by
    assert ("pair", "epoch", "match") in by
    # Over the whole repository, another value is no gap (rules-v3): the paper's value is not found, the code's kept.
    assert ("paper", "highpass", "gap") not in by
    nf = next(f for f in found if (f.scope, f.kind, f.verdict) == ("paper", "highpass", "not_found"))
    assert nf.code.values == (1.0,)
    assert ("paper", "ica_components", "not_found") in by
    assert ("paper", "resample", "undocumented") in by
    gap = next(f for f in found if (f.scope, f.kind, f.verdict) == ("pair", "highpass", "gap"))
    assert gap.paper.values == (0.1,) and gap.code.values == (1.0,) and gap.code.where == 1
    assert gap.confidence == "high"


def test_one_matching_value_among_several_is_a_match():
    paragraphs = [align.Paragraph(0, "Methods", "Data were high-pass filtered at 0.1 Hz.")]
    files = [{"repo": "r", "path": "a.py", "language": "Python",
              "text": "raw_slow = raw.copy().filter(1., None)\nraw.filter(0.1, None)\n"}]
    found = findings.review(paragraphs, files, [])
    f = next(f for f in found if f.kind == "highpass")
    assert f.verdict == "match" and f.others == ((1.0,),)


def test_lines_outside_the_aligned_range_are_not_in_the_pair():
    paragraphs = [align.Paragraph(0, "Methods", "Data were high-pass filtered at 0.1 Hz.")]
    files = [{"repo": "r", "path": "a.py", "language": "Python", "text": "x = 1\nraw.filter(1., None)\n"}]
    pairs = [{"pair": 1, "paragraph": 0, "repo": "r", "path": "a.py", "start_line": 1, "end_line": 1}]
    found = findings.review(paragraphs, files, pairs)
    assert [f.scope for f in found] == ["paper"]


# ----------------------------------------------------------------------------- end to end

JATS = """<?xml version="1.0"?><article><body><sec><title>Methods</title>
<p>EEG was band-pass filtered between 0.1 and 40 Hz with an FIR filter, and epochs were extracted from
-200 to 800 ms around stimulus onset with the mne Epochs class.</p>
</sec></body></article>"""

CODE = """import mne
raw.filter(1., 40.)
epochs = mne.Epochs(raw, events, tmin=-0.2, tmax=0.8)
"""


@pytest.fixture
def harvest(tmp_path):
    path = tmp_path / "oscr.db"
    con = db.open_db(path)
    db.save_article(con, {"id": "PMC1", "doi": "10.1/eeg", "pmcid": "PMC1", "fulltext_id": "PMC1",
                          "published": "2026-01-01"})
    con.execute("INSERT INTO link (article_id, repo, url, host, kind, role, confidence, found_by) "
                "VALUES ('PMC1', 'github.com/x/y', 'https://github.com/x/y', 'github.com', 'repo', 'code', 'high', 't')")
    con.execute("INSERT INTO file (repo, path, language, kind, text) VALUES ('github.com/x/y', 'pre.py', 'Python', "
                "'script', ?)", (CODE,))
    con.execute("INSERT INTO paper_category (article_id, facet, value, confidence) VALUES ('PMC1', 'modality', 'eeg', 0.9)")
    pair = align.Pair(1, 0, "Methods", "github.com/x/y", "pre.py", 2, 3, "", 0.8, ("filter",))
    db.save_alignment(con, "PMC1", [pair], align.METHOD)
    con.commit()
    con.close()
    cache = tmp_path / "cache"
    Cache(cache).write(f"{europepmc.BASE}/PMC1/fullTextXML", Response(url="u", status=200, text=JATS))
    return path, cache


def test_run_reads_the_harvest_read_only_and_writes_its_own_file(harvest, tmp_path):
    path, cache = harvest
    before = path.stat().st_mtime_ns
    time.sleep(0.01)
    src = findings.open_source(path)
    with pytest.raises(sqlite3.OperationalError):
        src.execute("CREATE TABLE nope (x)")
    out = findings.open_out(tmp_path / "review" / "findings.db")
    tally = findings.run(src, out, cache, modalities=["eeg", "meg"])
    assert tally["reviewed"] == 1
    assert tally["pair:gap"] == 1 and tally["pair:match"] == 2
    rows = out.execute("SELECT * FROM finding WHERE scope = 'pair' AND verdict = 'gap'").fetchall()
    assert rows[0]["kind"] == "highpass" and rows[0]["paper_value"] == "0.1" and rows[0]["code_value"] == "1"
    assert rows[0]["line"] == 2 and rows[0]["path"] == "pre.py"
    assert path.stat().st_mtime_ns == before
    # A second run skips what this method already reviewed; --redo does it again without duplicates.
    assert findings.run(src, out, cache, modalities=["eeg"]) == {}
    findings.run(src, out, cache, modalities=["eeg"], redo=True)
    assert out.execute("SELECT COUNT(*) FROM finding WHERE scope = 'pair'").fetchone()[0] == 3
    assert "pair 1" in findings.show(out, "10.1/EEG")
    assert "gap" in findings.stats(out)


def test_no_full_text_in_the_cache_means_no_network(harvest, tmp_path):
    path, _ = harvest
    out = findings.open_out(tmp_path / "f.db")
    tally = findings.run(findings.open_source(path), out, tmp_path / "empty-cache", modalities=[])
    assert tally == {"no_fulltext_in_cache": 1}


def test_sample_then_measure(harvest, tmp_path):
    path, cache = harvest
    out = findings.open_out(tmp_path / "f.db")
    findings.run(findings.open_source(path), out, cache, modalities=[])
    sheet = tmp_path / "sample.csv"
    n = findings.sample(out, sheet, n=10)
    assert n == out.execute("SELECT COUNT(*) FROM finding WHERE verdict IN ('match', 'gap')").fetchone()[0]
    rows = list(csv.DictReader(sheet.open()))
    for i, r in enumerate(rows):
        r["label"] = "right" if i % 2 == 0 else "wrong"
    with sheet.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=findings.SAMPLE_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    report = findings.measure(sheet)
    right = (len(rows) + 1) // 2
    assert f"{right}/{len(rows)}" in report


def test_the_command_line(harvest, tmp_path, capsys):
    from oscr import cli
    path, cache = harvest
    out = tmp_path / "f.db"
    assert cli.main(["--db", str(path), "--cache", str(cache), "findings", "run", "--findings-db", str(out)]) == 0
    assert "reviewed 1" in capsys.readouterr().out
    assert cli.main(["--db", str(path), "findings", "show", "--doi", "10.1/eeg", "--findings-db", str(out)]) == 0
    assert "paper says 0.1" in capsys.readouterr().out


def test_every_action_parses_through_the_harvesters_parser(harvest, tmp_path, capsys):
    # The harvester's parser matches abbreviations of its own options first: `--n` once read as an
    # ambiguous `--no-…` (2026-12-14). Every option of `findings` goes through the real command line.
    from oscr import cli
    path, cache = harvest
    base = ["--db", str(path), "--cache", str(cache), "findings"]
    out = ["--findings-db", str(tmp_path / "f.db")]
    sheet = str(tmp_path / "s.csv")
    assert cli.main(base + ["run", *out, "--modality", "eeg,meg", "--limit", "5", "--redo"]) == 0
    assert cli.main(base + ["stats", *out]) == 0
    assert cli.main(base + ["sample", *out, "--csv", sheet, "--size", "5", "--seed", "2"]) == 0
    assert cli.main(base + ["measure", *out, "--csv", sheet]) == 0
    assert cli.main(base + ["second-read", *out, "--model", "m", "--ollama", "http://127.0.0.1:9",
                            "--nightly-lock", str(tmp_path / "lock")]) == 0
    assert "findings written to" in capsys.readouterr().out


# ------------------------------------------------------------- rules-v2: the errors of the 50 hand labels


def test_a_sentence_about_another_signal_states_no_eeg_setting():
    assert paper("Pupil size was recorded using an EyeLink 1000 (sampling rate: 1000 Hz).") == {}
    got = paper("Concurrently with the EEG recording, the gaze and the pupil were recorded using EyeLink 1000 desktop "
                "mount (SR Research, sampling rate: 1000 Hz; left eye recordings).")
    assert got == {}
    # Another signal named far before the number does not count.
    got = paper("Following removal of blink and saccade components, the data were baseline corrected again using a "
                "100 ms pre-stimulus baseline, and then epochs with artifact were marked for removal (trials that "
                "exceed 75 µV were removed).")
    assert got["reject"] == {(75.0,)}
    assert paper("Subjective reports were downsampled to 1 Hz by averaging windows.") == {}
    got = paper("Heartbeat-evoked potentials were epoched from -200 to 600 ms around the R-peak.")
    assert got == {"epoch": {(-0.2, 0.6)}}
    # Naming the brain's signal too, the sentence counts.
    assert paper("Both EEG and ECG underwent 50 Hz notch filtering.") == {"notch": {(50.0,)}}


def test_the_recording_devices_filter_is_not_the_analysis_filter():
    got = paper("Signals were recorded at a sampling rate of 2048 Hz with a 0.3-500 Hz hardware bandpass filter.")
    assert got == {"sampling": {(2048.0,)}}
    assert paper("The signals underwent band-pass filtering between 0.01 and 330 Hz prior to sampling.") == {}
    assert paper("Data were band-pass filtered offline between 0.1 and 30 Hz.") == {"highpass": {(0.1,)},
                                                                                  "lowpass": {(30.0,)}}


def test_the_alpha_of_a_power_analysis_is_not_the_analysis_threshold():
    assert paper("Power (0.80) with an alpha level of 0.05 gave a sample size of 32.") == {}
    assert paper("The significance level was set at alpha = 0.05.") == {"alpha": {(0.05,)}}


def test_a_superscript_power_of_ten_and_a_minus_sign_set_apart():
    xml = ("<article><body><sec><title>Methods</title><p>To obtain test distributions, we implemented "
           "10<sup>4</sup> permutations.</p></sec></body></article>")
    paras = findings.paragraphs(xml)
    assert any("10^4" in p.text for p in paras)
    assert paper("We implemented 10^4 permutations.") == {"permutations": {(10000.0,)}}
    assert paper("The data were epoched into - 500 ms to 1900 ms after the stimuli.")["epoch"] == {(-0.5, 1.9)}
    assert paper("Epochs from 100 - 500 ms were extracted.") .get("epoch") == {(0.1, 0.5)}


def test_measurement_windows_are_not_epochs_and_slow_resampling_is_not_the_eeg():
    assert "epoch" not in paper("We analyzed three time windows from 400-600 ms and 800-1000 ms.")
    assert paper("Ratings were resampled to 2 Hz.") == {}


def test_a_comparison_of_a_time_is_not_a_p_value_threshold():
    assert code("if peak_time < 0.1:\n    pass\n") == {}
    assert code("if p < 0.05:\n    pass\n") == {"alpha": {(0.05,)}}
    assert code("p_threshold = 0.05\n") == {}


@pytest.mark.parametrize("path", ["examples/example_1.ipynb", "software/brainstorm3/python/demo_matlab.m",
                                  "pkg/tests/test_filters.py", "external_dependencies/permutest/permutest.m",
                                  "numerical_sim/make_synthetic_data.py"])
def test_code_that_is_not_the_studys_analysis_is_left_out(path):
    assert findings.NOT_THE_STUDY.search(path)


@pytest.mark.parametrize("path", ["preprocessing.m", "analysis/stats/cluster_test.py", "code/Fig2e_SOs.m",
                                  "stats/test_permutation.m"])
def test_the_studys_own_code_is_kept(path):
    assert not findings.NOT_THE_STUDY.search(path)


def test_a_new_version_is_measured_on_the_old_labels(harvest, tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "findings_eval", Path(__file__).resolve().parents[1] / "tools" / "findings_eval.py")
    ev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)
    path, cache = harvest
    out = findings.open_out(tmp_path / "f.db")
    findings.run(findings.open_source(path), out, cache, modalities=[])
    sheet = tmp_path / "sample.csv"
    findings.sample(out, sheet, n=10)
    rows = list(csv.DictReader(sheet.open()))
    for r in rows:
        r["label"] = "wrong" if r["verdict"] == "gap" else "right"
    with sheet.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=findings.SAMPLE_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    out.close()
    report = ev.evaluate(str(sheet), str(tmp_path / "f.db"))
    assert "lost right: 0" in report and "WORSE" not in report
    assert all("-> kept" in line for line in report.splitlines() if "labelled" in line and "->" in line)
    # The same finding gone from the new rules' file: a wrong one is fixed.
    con = sqlite3.connect(tmp_path / "f.db")
    con.execute("DELETE FROM finding WHERE verdict = 'gap'")
    con.commit()
    con.close()
    again = ev.evaluate(str(sheet), str(tmp_path / "f.db"))
    assert "-> gone" in again and "WORSE" not in again


@pytest.mark.parametrize(("path", "surface", "kind", "kept"), [
    ("code/batch_averageSCR_2baseline.m", "cfg.baseline = [0 0];", "baseline", False),
    ("EyeTracking_prep.m", "fs = 500", "sampling", False),
    ("S2_PreprocessForICA.m", "EEG = pop_resample(EEG, 200);", "resample", False),
    ("prep.py", "raw_ica = raw.copy().filter(1., None)", "highpass", False),
    ("prep.py", "raw.filter(1., 40.)", "highpass", True),
    ("preprocessing/c_raw_ICA.py", "raw.filter(1, 35, method='iir')", "highpass", True),
    ("HEP/HeartbeatERP.m", "EEG = pop_epoch(EEG, {}, [-0.2 0.6]);", "epoch", True),
    ("responses.py", "raw.filter(0.1, 30)", "highpass", True),
])
def test_files_of_other_signals_and_the_icas_copy_are_left_out_of_the_whole_paper(path, surface, kind, kept):
    from oscr.findings import Param, _for_the_whole_paper, ica_copy
    c = Param(kind, (1.0,), surface, "r", "strong", 1, path, "r")
    assert (_for_the_whole_paper(c) and not ica_copy(c)) is kept


def test_the_icas_copy_is_compared_only_with_what_the_paper_says_of_the_ica():
    files = [{"repo": "r", "path": "prep.py", "language": "Python",
              "text": "raw.filter(0.1, 40.)\nraw_ica = raw.copy().filter(1., None)\n"}]
    plain = [align.Paragraph(0, "Methods", "Data were band-pass filtered between 0.1 and 40 Hz.")]
    by = {(f.scope, f.kind, f.verdict, f.code.values if f.code else None) for f in findings.review(plain, files, [])}
    assert ("paper", "highpass", "match", (0.1,)) in by
    assert not any(v == (1.0,) for *_, v in by)
    told = [align.Paragraph(0, "Methods", "ICA was run on a copy high-pass filtered at 1 Hz.")]
    by = {(f.scope, f.kind, f.verdict) for f in findings.review(told, files, [])}
    assert ("paper", "highpass", "match") in by


def test_v3_readings_of_the_unseen_papers():
    assert paper("An on-line band pass filter 0.03 to 330 Hz was applied.") == {}
    assert paper("The envelopes were band-pass filtered (0 to 10 Hz).") == {"lowpass": {(10.0,)}}
    got = paper("The data was filtered with a 48 Hz low-pass zero-phase FIR filter with a 12 Hz transition bandwidth.")
    assert got == {"lowpass": {(48.0,)}}
    assert paper("EEG signals were segmented from  – 1800 ms to 2400 ms around the cue.")["epoch"] == {(-1.8, 2.4)}
    assert "notch" not in paper("A notch filter removed 50/60 Hz line noise.")
    assert paper("Gaze was recorded using Eye-Link 1000 sampled at 1 kHz.") == {}
    assert paper("Heel strikes were detected on the accelerometer data low-pass filtered at 30 Hz.") == {}
    assert findings.NOT_THE_STUDY.search("pipeline_tutorial_1.m")
    got = paper("The data had already undergone acquisition-stage preprocessing, including a 0.5-100 Hz band-pass "
                "filter and a 50 Hz notch filter.")
    assert got == {}
    assert code("epochs_blinks = mne.Epochs(raw, blinks, 998, tmin=-0.25, tmax=0.25, reject=dict(eeg=500e-6))\n"
                ).get("reject") is None
    assert code("epochs = mne.Epochs(raw, events, tmin=-0.2, tmax=0.8, reject=dict(eeg=100e-6))\n")["reject"] == {
        (100.0,)}


def test_a_code_value_the_paragraph_writes_is_no_gap_and_fieldtrips_tail_alpha_is_the_same():
    para = "Data were low-pass filtered at 30 Hz. The amplifier used a 100 Hz anti-aliasing filter."
    paper_side = findings._paper_params(0, para)
    code_side = _code_params(_File("r", "a.m", "MATLAB", "cfg.lpfreq = 100;\n"))
    assert not [f for f in findings.compare_pair(1, paper_side, code_side, para) if f.verdict == "gap"]
    assert [f for f in findings.compare_pair(1, paper_side, code_side, "") if f.verdict == "gap"]
    assert findings.mentioned((-0.2, 0.6), "epoch", "epochs from -200 to 600 ms")
    assert not findings.mentioned((60.0,), "notch", "60 trials were kept and a 50 Hz notch applied")
    # A code's sampling rate alone is never a gap (the recording's or the analysis' rate).
    fs = _code_params(_File("r", "a.m", "MATLAB", "Sfreq = 19525;\n"))
    assert not [f for f in findings.compare_pair(1, findings._paper_params(0, "Downsampled to 781 Hz."), fs)
                if f.verdict == "gap"]
    assert not findings.mentioned((1.0,), "highpass", "filtered at 0.1 Hz and 10 Hz")
    assert findings.same_kind("alpha", (0.05,), (0.025,)) and not findings.same_kind("highpass", (0.05,), (0.025,))


def test_fmri_sentences_and_bundled_toolboxes():
    assert paper("Noise from grey and white matter was regressed out, then 0.009-0.08 Hz bandpass filtering.") == {}
    assert findings.NOT_THE_STUDY.search("scripts/supporting_files_toolboxes/LL/onetrialintotrials.m")


def test_an_old_text_is_read_from_the_external_disk_only_when_it_is_not_here(harvest, tmp_path, monkeypatch):
    path, cache = harvest
    here = tmp_path / "ssd-cache"
    monkeypatch.delenv("OSCR_COLD_CACHE", raising=False)
    out = findings.open_out(tmp_path / "f.db")
    assert findings.run(findings.open_source(path), out, here, modalities=[]) == {"no_fulltext_in_cache": 1}
    monkeypatch.setenv("OSCR_COLD_CACHE", str(cache))
    assert findings.run(findings.open_source(path), out, here, modalities=[], redo=True)["reviewed"] == 1
    monkeypatch.setenv("OSCR_COLD_CACHE", str(tmp_path / "unplugged"))
    assert findings.run(findings.open_source(path), out, cache, modalities=[], redo=True)["reviewed"] == 1
    assert not (tmp_path / "unplugged").exists()


def archive_texts(path, root):
    """The scripts' texts leave the harvester's database for the archive, as the nightly moves them."""
    con = db.open_db(path)
    textarchive.ensure_schema(con)
    con.execute("UPDATE file SET fetched_at = 1.0")
    con.commit()
    assert textarchive.run(con, root).rows > 0
    assert con.execute("SELECT COUNT(*) FROM file WHERE text IS NOT NULL").fetchone()[0] == 0
    con.close()


def test_the_code_that_left_the_database_gives_the_same_findings(harvest, tmp_path, monkeypatch):
    path, cache = harvest
    src = findings.open_source(path)
    said = "SELECT scope, kind, verdict, paper_value, code_value, path, line FROM finding ORDER BY id"
    before = findings.open_out(tmp_path / "before.db")
    findings.run(src, before, cache, modalities=[])
    src.close()
    root = tmp_path / "external" / "archive" / "texts"
    archive_texts(path, root)
    src, after = findings.open_source(path), findings.open_out(tmp_path / "after.db")
    # The disk unplugged: the paper waits, it is never written as a paper without code.
    monkeypatch.setenv("OSCR_TEXT_ARCHIVE", str(tmp_path / "unplugged"))
    assert findings.run(src, after, cache, modalities=[]) == {"code_unavailable": 1}
    assert after.execute("SELECT COUNT(*) FROM reviewed").fetchone()[0] == 0
    monkeypatch.setenv("OSCR_TEXT_ARCHIVE", str(root))
    assert findings.run(src, after, cache, modalities=[])["reviewed"] == 1
    rows = [tuple(r) for r in after.execute(said)]
    assert rows and rows == [tuple(r) for r in before.execute(said)]
