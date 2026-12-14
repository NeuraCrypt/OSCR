#!/bin/bash
# OSCR Journals, every night at 01:05 (launchd org.oscr.journals): the findings of the EEG and MEG
# papers not reviewed yet (phase 1, rules), then the local model's second reading of the flagged
# findings (phase 2) until 04:00, before the nightly publication. Reads the harvester's database
# read-only; writes only $OSCR_REVIEW_DIR/findings.db. Never runs an author's code (D00-11).
set -uo pipefail
MAIN=${OSCR_MAIN:?the main checkout, whose data/ holds oscr.db and the cache}
REVIEW=${OSCR_REVIEW_DIR:?the folder of findings.db}
oscr() { .venv/bin/python -m oscr --db "$MAIN/data/oscr.db" --cache "$MAIN/data/cache" "$@"; }
echo "$(date '+%Y-%m-%d %H:%M') findings"
oscr findings run --findings-db "$REVIEW/findings.db"
echo "$(date '+%Y-%m-%d %H:%M') second reading"
oscr findings second-read --findings-db "$REVIEW/findings.db" --csv "$REVIEW/sample.csv" --nightly-lock "$MAIN/data/state/nightly.lock"
echo "$(date '+%Y-%m-%d %H:%M') done"
