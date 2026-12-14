// The score of a paper from one reviewer's answers, and the agreement between two reviewers. The same
// formula as oscr/dossier.py score() and journals/ui/review.js score(): each match the machine found is
// worth 1 point; each question its weight times the points of the answer; "I cannot tell" and "the
// machine is wrong" are out of the score and lower the coverage.

export interface Option { value: string; label: string; points: number | null }
export interface Card { id: string; type: string; weight: number; options: Option[]; fact?: string; facts?: string[] }
export interface Fact { id: string; status: string; setting: string }
export interface Dossier {
  format: string;
  paper: { doi: string; title?: string; journal?: string; published?: string; licence?: string; authors_orcid?: string[] };
  method: string;
  facts: Fact[];
  cards: Card[];
  repositories?: unknown[];
  rules: { justification_min_words: number; assessment_words: [number, number] };
}

export function score(d: Dossier, answers: Record<string, string>) {
  const matches = d.facts.filter((f) => f.status === "match").length;
  let earned = matches, possible = matches, judged = 0, total = 0;
  for (const c of d.cards) {
    const w = c.weight;
    total += w;
    const o = c.options.find((x) => x.value === answers[c.id]);
    if (o && o.points !== null) {
      earned += w * o.points;
      possible += w;
      judged += w;
    }
  }
  return {
    score: possible ? Math.round((100 * earned) / possible) : null,
    coverage: total ? Math.round((100 * judged) / total) : null,
    matches,
    judged,
    of: total,
  };
}

/** The share of questions two reviewers answered alike, among those both could judge (neither said
 *  "I cannot tell"), as a percentage; null when they share none. The mean over every pair of reviewers. */
export function agreement(d: Dossier, all: Record<string, string>[]): number | null {
  let same = 0, both = 0;
  for (let i = 0; i < all.length; i++) {
    for (let j = i + 1; j < all.length; j++) {
      for (const c of d.cards) {
        const a = all[i][c.id], b = all[j][c.id];
        if (!a || !b || a === "cannot_tell" || b === "cannot_tell") continue;
        both += 1;
        if (a === b) same += 1;
      }
    }
  }
  return both ? Math.round((100 * same) / both) : null;
}
