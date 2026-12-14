"""OSCR Journals: a submitted paper, from its file to its dossier (oscr/journalsintake.py). Fakes only: the
Worker is an httpx MockTransport, the repository a list of files. No network, nothing run."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile

import httpx
import pytest

from oscr import journalsintake

METHODS = [
    "EEG was recorded from 64 channels at a sampling rate of 1000 Hz with an actiCHamp amplifier, and the "
    "participants sat in a dimly lit room while they performed the oddball task described above for this study.",
    "The data were band-pass filtered between 1 and 40 Hz, and epochs were cut from 200 ms before to 800 ms after "
    "each stimulus, with the 200 ms before the stimulus as the baseline for every channel and every participant.",
    "Independent component analysis with 20 components removed the eye movements, and conditions were compared "
    "with a cluster-based permutation test with 1000 permutations at an alpha level of 0.05 across all channels.",
]
INTRO = ("Ripples are brief oscillations of the hippocampus that the field has studied for decades, and this "
         "paper asks whether the aperiodic part of the signal predicts them in humans recorded with scalp EEG. ") * 6
CODE = """import mne
raw = mne.io.read_raw_brainvision('sub-01.vhdr', preload=True)
raw.filter(0.1, 40.)
epochs = mne.Epochs(raw, events, tmin=-0.2, tmax=0.8, baseline=(None, 0))
ica = mne.preprocessing.ICA(n_components=20)
t, clusters, p, h0 = mne.stats.permutation_cluster_test([a, b], n_permutations=1000)
"""
FILES = [{"repo": "github.com/lab/ripples", "path": "analysis/preprocess.py", "language": "Python", "kind": "script",
          "text": CODE, "lines": CODE.count("\n")},
         {"repo": "github.com/lab/ripples", "path": "README.md", "language": "", "kind": "doc",
          "text": "Run preprocess.py", "lines": 1}]
ORCID = "0000-0001-5109-3700"


def docx(paragraphs: list[tuple[str, str]]) -> bytes:
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(
        f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>' if style else
        f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for style, text in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", f'<w:document xmlns:w="{w}"><w:body>{body}</w:body></w:document>')
    return buf.getvalue()


def pdf(lines: list[str]) -> bytes:
    """A real one-page PDF with a standard font, its text in lines (as a journal's export has)."""
    ops = ["BT", "/F1 9 Tf", "11 TL", "40 800 Td"]
    for line in lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        ops.append(f"({safe}) Tj T*")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


def wrap(text: str, width: int = 95) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        if len(cur) + len(word) + 1 > width:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    return lines + [cur]


def test_word_paragraphs_keep_their_sections_and_stop_at_the_references():
    blocks = journalsintake.docx_blocks(docx([("Title", "A paper"), ("Heading1", "Introduction"), ("", INTRO),
                                              ("Heading1", "Methods"), *[("", m) for m in METHODS],
                                              ("", "References"), ("", "Smith J. A cited paper. 2020.")]))
    assert [s for s, _ in blocks] == ["Introduction", "Methods", "Methods", "Methods"]
    assert blocks[2][1].startswith("The data were band-pass filtered")
    assert not any("Smith" in t for _, t in blocks)
    with pytest.raises(journalsintake.IntakeError):
        journalsintake.docx_blocks(b"PK\x03\x04 not a zip")


def test_pdf_lines_join_back_into_paragraphs():
    lines = ["1 Introduction", *wrap(INTRO), "", "2 Methods"]
    for m in METHODS:
        lines += wrap(m) + [""]
    lines += ["References", "Smith J. A cited paper. 2020."]
    blocks = journalsintake.pdf_blocks(pdf(lines))
    methods = [t for s, t in blocks if s == "2 Methods"]
    assert len(methods) == 3
    assert "band-pass filtered between 1 and 40 Hz" in methods[1]
    assert not any("Smith" in t for _, t in blocks)
    assert "&lt;" in journalsintake.jats("A < B", [("Methods", "x")])


def worker(submissions: list[dict], files: dict[int, bytes], seen: list):
    def handle(req: httpx.Request) -> httpx.Response:
        assert req.headers["Authorization"] == "Bearer " + "k" * 48
        if req.url.path == "/api/mac/submissions":
            return httpx.Response(200, json={"submissions": submissions})
        if req.url.path.endswith("/file"):
            return httpx.Response(200, content=files[int(req.url.path.split("/")[-2])])
        seen.append((req.url.path, json.loads(req.content)))
        return httpx.Response(200, json={"ok": True, "id": 7})
    return httpx.Client(base_url="https://j.test", transport=httpx.MockTransport(handle))


def test_intake_reads_the_file_and_the_code_and_sends_the_dossier_or_closes_with_a_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(journalsintake, "code_files", lambda url, folder: FILES)
    word = docx([("Heading1", "Introduction"), ("", INTRO), ("Heading1", "Methods"), *[("", m) for m in METHODS]])
    empty = docx([("", "Too short.")])
    subs = [{"id": 1, "title": "Aperiodic activity and ripples", "doi": "", "repo": "https://github.com/lab/ripples",
             "licence": "cc-by", "file_type": "docx", "file_sha256": hashlib.sha256(word).hexdigest(), "orcid": ORCID},
            {"id": 2, "title": "An empty file", "doi": "10.1234/x", "repo": "https://github.com/lab/x",
             "licence": "none", "file_type": "docx", "file_sha256": hashlib.sha256(empty).hexdigest(), "orcid": ORCID}]
    seen: list = []
    counts = journalsintake.intake("https://j.test", tmp_path / "findings.db", http=worker(subs, {1: word, 2: empty}, seen),
                                   token="k" * 48, work=tmp_path / "work", report=lambda s: None)
    assert counts == {"dossier": 1, "closed": 1, "failed": 0}
    (path1, body1), (path2, body2) = seen
    assert path1 == "/api/mac/dossier" and body1["submission"] == 1
    d = body1["dossier"]
    assert d["format"] == "oscr-journals-dossier-2"
    assert d["paper"]["doi"] == "OSCR-SUB-1" and d["paper"]["authors_orcid"] == [ORCID]
    assert d["paper"]["licence"] == "cc by"
    # The paper's 1 Hz high-pass against the code's 0.1 Hz: outside an aligned pair, a difference stays a fact
    # (rules-v3), shown with the code's value.
    diff = [f for f in d["facts"] if f["status"] == "not_found" and f["code"]["sets"]]
    assert diff and diff[0]["paper"]["says"] == "1 Hz" and diff[0]["code"]["sets"] == "0.1 Hz", d["facts"]
    assert sum(f["status"] == "match" for f in d["facts"]) >= 3
    assert d["repositories"][0]["readme"] is True
    assert path2 == "/api/mac/submission/2/close" and "text" in body2["note"]
    assert (tmp_path / "work" / "submission-1.key.json").exists()
    assert not list((tmp_path / "work").glob("tmp*")), "the file is gone from the Mac"
