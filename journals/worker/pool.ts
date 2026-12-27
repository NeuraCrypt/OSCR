// The papers waiting for a reviewer, and who gets which. A reviewer asks for their next paper when they
// have time; the server chooses it, so that no editor has to assign anyone and no paper is held by someone
// who left. An editor can still assign by hand (editor.ts).
//
//   POST /api/my/next                      my next review: a training one until TRAINING_REVIEWS are finished,
//                                          then a real one
//   POST /api/review/<id>/release {reason} I give this paper back: conflict | skills | time
//
// The choice: one unfinished review at a time; a paper whose code is in languages the reviewer said they
// read; never their own paper, never one they had or gave back. Training: the same few papers for everyone,
// in the same order, so that the editor compares the trainees. Real: the paper closest to its two reviews.
import { json, problem } from "../../website/worker/account/http.ts";
import type { Who } from "./auth.ts";
import { REVIEW_DAYS, TRAINING_REVIEWS, trainingDone } from "./editor.ts";
import { DAY } from "./env.ts";

/** Independent reviews a real dossier needs (level 2: editor.ts publish). */
export const REVIEWS_NEEDED = 2;
/** Papers a reviewer may give back in 30 days: enough for real conflicts, too few to go and fetch one paper. */
export const RELEASES = 3;
export const REASONS = ["conflict", "skills", "time"] as const;

const MINE = "NOT EXISTS (SELECT 1 FROM assignments m WHERE m.dossier_id = d.id AND m.person_id = ?) " +
  "AND NOT EXISTS (SELECT 1 FROM released x WHERE x.dossier_id = d.id AND x.person_id = ?) " +
  "AND NOT EXISTS (SELECT 1 FROM dossier_authors o WHERE o.dossier_id = d.id AND o.orcid = ?)";
// A review counts when it is finished, or still in its time: a paper is not held by someone who left.
const TAKEN = "(SELECT COUNT(*) FROM assignments a WHERE a.dossier_id = d.id AND a.training = 0 AND (a.due_at >= ? OR EXISTS " +
  "(SELECT 1 FROM reviews r WHERE r.dossier_id = a.dossier_id AND r.person_id = a.person_id)))";

export async function nextReview(w: Who, t: number): Promise<Response> {
  const inTerm = w.person.role === "reviewer" && (w.person.term_ends ?? 0) >= t;
  if (!w.editor && !inTerm) return problem(409, "not_reviewer", "Papers are given to reviewers in their term.", w.cookies);
  const open = await w.db
    .prepare(
      "SELECT a.dossier_id AS id FROM assignments a JOIN dossiers d ON d.id = a.dossier_id WHERE a.person_id = ? AND (a.training = 1 OR d.status = 'review') " +
        "AND NOT EXISTS (SELECT 1 FROM reviews r WHERE r.dossier_id = a.dossier_id AND r.person_id = a.person_id) LIMIT 1",
    )
    .bind(w.person.id)
    .first<{ id: number }>();
  if (open) return problem(409, "unfinished", "Finish the review you have, or give it back, before you ask for another.", w.cookies);

  const training = !w.editor && (await trainingDone(w, w.person.id)) < TRAINING_REVIEWS;
  const me = [w.person.id, w.person.id, w.person.orcid];
  const found = training
    ? await w.db.prepare(`SELECT d.id, d.language FROM dossiers d WHERE d.route = 'training' AND ${MINE} ORDER BY d.id LIMIT 200`).bind(...me).all<{ id: number; language: string }>()
    : await w.db
        .prepare(`SELECT id, language FROM (SELECT d.id, d.language, ${TAKEN} AS taken FROM dossiers d WHERE d.route != 'training' AND d.status = 'review' AND ${MINE}) WHERE taken < ? ORDER BY taken DESC, id LIMIT 500`)
        .bind(t, ...me, REVIEWS_NEEDED)
        .all<{ id: number; language: string }>();
  const app = await w.db.prepare("SELECT languages FROM applications WHERE person_id = ?").bind(w.person.id).first<{ languages: string }>();
  const reads = app ? (JSON.parse(app.languages) as string[]) : [];
  // A paper can need two languages ("Python R": the analysis in one, the statistics in the other): every one
  // is read. Someone who gave no language (an application of before the question, an editor) gets any paper.
  const fit = found.results.find((d) => !reads.length || !d.language || d.language.split(" ").every((l) => reads.includes(l)));
  if (!fit) return problem(409, "none", "No paper in the languages you read is waiting today. Please come back in a few days.", w.cookies);
  await w.db
    .prepare("INSERT OR IGNORE INTO assignments (dossier_id, person_id, assigned_at, due_at, training) VALUES (?, ?, ?, ?, ?)")
    .bind(fit.id, w.person.id, t, t + REVIEW_DAYS * DAY, training ? 1 : 0)
    .run();
  return json({ ok: true, id: fit.id, training, due_at: t + REVIEW_DAYS * DAY }, 200, w.cookies);
}

export async function release(w: Who, id: number, body: Record<string, unknown> | null, t: number): Promise<Response> {
  const a = await w.db
    .prepare("SELECT (SELECT 1 FROM reviews r WHERE r.dossier_id = a.dossier_id AND r.person_id = a.person_id) AS finished FROM assignments a WHERE a.dossier_id = ? AND a.person_id = ?")
    .bind(id, w.person.id)
    .first<{ finished: number | null }>();
  if (!a) return problem(404, "not_assigned", "This dossier is not assigned to you.", w.cookies);
  if (a.finished) return problem(409, "finished", "Your review is finished.", w.cookies);
  const reason = REASONS.find((r) => r === body?.reason);
  if (!reason) return problem(400, "reason", "Say why you give this paper back: a conflict of interest, a language or a method you do not know, or no time.", w.cookies);
  const n = await w.db.prepare("SELECT COUNT(*) AS n FROM released WHERE person_id = ? AND at > ?").bind(w.person.id, t - 30 * DAY).first<{ n: number }>();
  if ((n?.n ?? 0) >= RELEASES) return problem(409, "released", `You gave ${RELEASES} papers back in the last 30 days. Write to the editors about this one.`, w.cookies);
  // The answers already recorded go with the assignment (ON DELETE CASCADE): a review is whole or absent.
  await w.db.batch([
    w.db.prepare("INSERT OR IGNORE INTO released (dossier_id, person_id, reason, at) VALUES (?, ?, ?, ?)").bind(id, w.person.id, reason, t),
    w.db.prepare("DELETE FROM assignments WHERE dossier_id = ? AND person_id = ?").bind(id, w.person.id),
  ]);
  return json({ ok: true }, 200, w.cookies);
}
