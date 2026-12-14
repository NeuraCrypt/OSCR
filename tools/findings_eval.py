"""Measure a new version of the findings rules on findings labelled by hand under an older version.

    .venv/bin/python tools/findings_eval.py LABELLED.csv NEW_FINDINGS.db

LABELLED.csv is a sample (`oscr findings sample`) with its label column filled (right or wrong). The
finding ids change between versions, so a labelled finding is looked for in the new file by what it
says: the same paper, scope, kind, file, line, paper value and
sentence. For each labelled finding it tells
what the new rules did with it:
- a finding labelled wrong that the new rules no longer give: fixed;
- a finding labelled right that the new rules no longer give: lost (the new rules are worse there);
- a finding still given with its verdict: kept (still right, or still wrong).
Reads both files, writes nothing.
"""
from __future__ import annotations

import csv
import sqlite3
import sys
from collections import Counter


def key(doi: str, scope: str, kind: str, path: str, line: str | int | None, paper_value: str,
        phrase: str) -> tuple:
    return (doi.lower(), scope, kind, path, str(line or ""), paper_value, phrase)


def evaluate(labelled: str, new_db: str) -> str:
    con = sqlite3.connect(f"file:{new_db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = list(csv.DictReader(open(labelled, newline="", encoding="utf-8")))
    dois = sorted({r["doi"].lower() for r in rows})
    new = {}
    for f in con.execute(f"SELECT * FROM finding WHERE lower(doi) IN ({','.join('?' * len(dois))})", dois):
        new.setdefault(key(f["doi"], f["scope"], f["kind"], f["path"], f["line"], f["paper_value"], f["paper_phrase"]), []).append(f)
    tally: Counter = Counter()
    lines = []
    for r in rows:
        label = (r.get("label") or "").strip().lower()
        if label not in ("right", "wrong"):
            continue
        hits = new.get(key(r["doi"], r["scope"], r["kind"], r["path"], r["line"], r["paper_value"], r["paper_phrase"]), [])
        same = [f for f in hits if f["verdict"] == r["verdict"]]
        if same:
            outcome = "kept"
        elif hits:
            outcome = f"now {hits[0]['verdict']}"
        else:
            outcome = "gone"
        good = (outcome == "kept") == (label == "right")
        tally[(r["verdict"], label, "kept" if outcome == "kept" else "dropped")] += 1
        lines.append(f"  {r['finding']:>6} {r['scope']:5} {r['verdict']:5} {r['kind']:14} labelled {label:5} "
                     f"-> {outcome:12} {'better or same' if good else 'WORSE' if label == 'right' else 'still wrong'}")
    out = ["per labelled finding:", *lines, "", "summary (verdict, label, what the new rules did):"]
    for k, v in sorted(tally.items()):
        out.append(f"  {k[0]:5} labelled {k[1]:5} {k[2]:8} {v}")
    for verdict in ("gap", "match"):
        right = tally[(verdict, "right", "kept")]
        wrong = tally[(verdict, "wrong", "kept")]
        if right + wrong:
            out.append(f"  {verdict}: precision on the labelled findings the new rules still give = "
                       f"{right}/{right + wrong} = {100 * right / (right + wrong):.0f} % "
                       f"(lost right: {tally[(verdict, 'right', 'dropped')]}, "
                       f"fixed wrong: {tally[(verdict, 'wrong', 'dropped')]})")
    counts = Counter((x["scope"], x["verdict"]) for fs in new.values() for x in fs)
    out.append("")
    out.append("new rules on these papers, findings by scope and verdict: "
               + ", ".join(f"{s} {v} {n}" for (s, v), n in sorted(counts.items())))
    return "\n".join(out)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    print(evaluate(sys.argv[1], sys.argv[2]))
