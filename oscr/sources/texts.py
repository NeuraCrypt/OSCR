"""Where a paper's full text comes from, by its `fulltext_id`: one door for every source.

- `arxiv:<id>`: the JATS written when the paper was read from arXiv (`sources/arxiv.py`), from the
  cache only: the matches and the enrichment that read the text again never ask arXiv a second time.
- anything else: Europe PMC's JATS (a PMCID or a preprint id), cached forever.
"""
from __future__ import annotations

from ..net import Client
from . import arxiv, europepmc


def fetch(client: Client, fulltext_id: str) -> str | None:
    if not fulltext_id:
        return None
    if fulltext_id.startswith("arxiv:"):
        return arxiv.cached_jats(client, fulltext_id.removeprefix("arxiv:"))
    return europepmc.fulltext(client, fulltext_id)
