// The reviewer's routes. A reviewer sees only the dossiers they are assigned to, and only their own
// answers: no reviewer sees another's before the editor decides (independent answers, plan part 5).
// An answer is written once and never changed; the server's own clock times each question.
//
//   GET  /api/my/reviews                      the dossiers assigned to me
//   GET  /api/review/<id>                     the dossier, the authors' replies, my answers, flags, review,
//                                             and for a training review the editor's note
//   POST /api/review/<id>/open    {card}      the question is on my screen (its first time is kept)
//   POST /api/review/<id>/answer  {card, answer, justification}
//   POST /api/review/<id>/flag    {fact, wrong, why}
//   POST /api/review/<id>/finish  {assessment, missed, name, honour}
//   POST /api/review/<id>/release {reason}    I give this paper back (pool.ts)

import { readJson } from "../../website/worker/account/guard.ts";
import { json, problem } from "../../website/worker/account/http.ts";
import type { Who } from "./auth.ts";
import { score, type Dossier } from "./score.ts";
import { release } from "./pool.ts";
import { clean, words } from "./text.ts";

export interface DossierRow { id: number; doi: string; body: string; status: string; route: "authors" | "registry" | "training"; authors_due: number; created_at: number }

export async function dossierRow(w: Who, id: number): Promise<DossierRow | null> {
  return w.db.prepare("SELECT * FROM dossiers WHERE id = ?").bind(id).first<DossierRow>();
}

interface Assigned { row: DossierRow; dossier: Dossier; due_at: number; training: boolean; feedback: string; feedback_at: number | null }

async function assigned(w: Who, id: number): Promise<Assigned | Response> {
  const a = await w.db
    .prepare("SELECT due_at, training, feedback, feedback_at FROM assignments WHERE dossier_id = ? AND person_id = ?")
    .bind(id, w.person.id)
    .first<{ due_at: number; training: number; feedback: string; feedback_at: number | null }>();
  const row = a ? await dossierRow(w, id) : null;
  if (!a || !row) return problem(404, "not_assigned", "This dossier is not assigned to you.", w.cookies);
  return { row, dossier: JSON.parse(row.body) as Dossier, due_at: a.due_at, training: a.training === 1, feedback: a.feedback, feedback_at: a.feedback_at };
}

/** A real review is answered while the dossier is open for review; a training review at any time. */
const closed = (a: Assigned) => !a.training && a.row.status !== "review";

export async function myReviews(w: Who): Promise<Response> {
  const rows = await w.db
    .prepare(
      "SELECT d.id, d.doi, d.status, d.title, a.assigned_at, a.due_at, a.training, a.feedback_at, " +
        "(SELECT COUNT(*) FROM answers x WHERE x.dossier_id = d.id AND x.person_id = a.person_id) AS answered, " +
        "json_array_length(d.body, '$.cards') AS questions, " +
        "(SELECT finished_at FROM reviews r WHERE r.dossier_id = d.id AND r.person_id = a.person_id) AS finished_at " +
        "FROM assignments a JOIN dossiers d ON d.id = a.dossier_id WHERE a.person_id = ? ORDER BY a.assigned_at DESC",
    )
    .bind(w.person.id)
    .all();
  return json({ reviews: rows.results }, 200, w.cookies);
}

export async function getReview(w: Who, id: number): Promise<Response> {
  const a = await assigned(w, id);
  if (a instanceof Response) return a;
  const [answers, flags, review, opened, replies] = await w.db.batch([
    w.db.prepare("SELECT card, answer, justification, opened_at, recorded_at FROM answers WHERE dossier_id = ? AND person_id = ?").bind(id, w.person.id),
    w.db.prepare("SELECT fact, why, at FROM flags WHERE dossier_id = ? AND person_id = ?").bind(id, w.person.id),
    w.db.prepare("SELECT assessment, missed, signed_name, score, coverage, finished_at FROM reviews WHERE dossier_id = ? AND person_id = ?").bind(id, w.person.id),
    w.db.prepare("SELECT card, at FROM opened WHERE dossier_id = ? AND person_id = ?").bind(id, w.person.id),
    w.db.prepare("SELECT fact, text, at FROM author_replies WHERE dossier_id = ? ORDER BY fact, at").bind(id),
  ]);
  return json(
    {
      id,
      status: a.row.status,
      // A training review is open whatever the dossier's step; the editor's note on it is the reviewer's alone.
      open: !closed(a),
      training: a.training,
      feedback: a.feedback,
      feedback_at: a.feedback_at,
      due_at: a.due_at,
      dossier: a.dossier,
      // What the authors answered is part of the evidence (a registry paper's authors may answer during the review).
      author_replies: a.row.status === "authors" ? [] : replies.results,
      answers: answers.results,
      opened: opened.results,
      flags: flags.results,
      review: review.results[0] ?? null,
    },
    200,
    w.cookies,
  );
}

function card(d: Dossier, id: unknown) {
  return typeof id === "string" ? d.cards.find((c) => c.id === id) ?? null : null;
}

async function open(w: Who, id: number, body: Record<string, unknown> | null, t: number) {
  const a = await assigned(w, id);
  if (a instanceof Response) return a;
  const c = card(a.dossier, body?.card);
  if (!c) return problem(400, "bad_card", "No such question.", w.cookies);
  await w.db.prepare("INSERT OR IGNORE INTO opened (dossier_id, person_id, card, at) VALUES (?, ?, ?, ?)").bind(id, w.person.id, c.id, t).run();
  return json({ ok: true }, 200, w.cookies);
}

async function answer(w: Who, id: number, body: Record<string, unknown> | null, t: number) {
  const a = await assigned(w, id);
  if (a instanceof Response) return a;
  if (closed(a)) return problem(409, "not_open", "This dossier is not open for review.", w.cookies);
  const c = card(a.dossier, body?.card);
  if (!c) return problem(400, "bad_card", "No such question.", w.cookies);
  const choice = c.options.find((o) => o.value === body?.answer);
  if (!choice) return problem(400, "bad_answer", "Choose one of the question's answers.", w.cookies);
  const text = clean(body?.justification, 8000);
  const min = a.dossier.rules.justification_min_words;
  if (words(text) < min) return problem(400, "too_short", `Write at least ${min} words.`, w.cookies);
  const done = await w.db.prepare("SELECT 1 FROM reviews WHERE dossier_id = ? AND person_id = ?").bind(id, w.person.id).first();
  if (done) return problem(409, "finished", "Your review is finished.", w.cookies);
  const opened = await w.db.prepare("SELECT at FROM opened WHERE dossier_id = ? AND person_id = ? AND card = ?").bind(id, w.person.id, c.id).first<{ at: number }>();
  const r = await w.db
    .prepare("INSERT OR IGNORE INTO answers (dossier_id, person_id, card, answer, justification, opened_at, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?)")
    .bind(id, w.person.id, c.id, choice.value, text, opened?.at ?? null, t)
    .run();
  // Written once: a second answer to the same question changes nothing.
  if (!r.meta.changes) return problem(409, "already_answered", "You have already answered this question.", w.cookies);
  return json({ ok: true, card: c.id, seconds: opened ? t - opened.at : null }, 200, w.cookies);
}

async function flag(w: Who, id: number, body: Record<string, unknown> | null, t: number) {
  const a = await assigned(w, id);
  if (a instanceof Response) return a;
  if (closed(a)) return problem(409, "not_open", "This dossier is not open for review.", w.cookies);
  const fact = typeof body?.fact === "string" ? a.dossier.facts.find((f) => f.id === body.fact) : null;
  if (!fact) return problem(400, "bad_fact", "No such fact.", w.cookies);
  if (body?.wrong === false) {
    await w.db.prepare("DELETE FROM flags WHERE dossier_id = ? AND person_id = ? AND fact = ?").bind(id, w.person.id, fact.id).run();
    return json({ ok: true, wrong: false }, 200, w.cookies);
  }
  const why = clean(body?.why, 4000);
  await w.db
    .prepare("INSERT INTO flags (dossier_id, person_id, fact, why, at) VALUES (?, ?, ?, ?, ?) ON CONFLICT (dossier_id, person_id, fact) DO UPDATE SET why = excluded.why, at = excluded.at")
    .bind(id, w.person.id, fact.id, why, t)
    .run();
  return json({ ok: true, wrong: true }, 200, w.cookies);
}

async function finish(w: Who, id: number, body: Record<string, unknown> | null, t: number) {
  const a = await assigned(w, id);
  if (a instanceof Response) return a;
  if (closed(a)) return problem(409, "not_open", "This dossier is not open for review.", w.cookies);
  const rows = (await w.db.prepare("SELECT card, answer FROM answers WHERE dossier_id = ? AND person_id = ?").bind(id, w.person.id).all<{ card: string; answer: string }>()).results;
  const answers = Object.fromEntries(rows.map((r) => [r.card, r.answer]));
  const left = a.dossier.cards.filter((c) => !answers[c.id]).length;
  if (left) return problem(409, "unanswered", `${left} questions are not answered yet.`, w.cookies);
  const [lo, hi] = a.dossier.rules.assessment_words;
  const assessment = clean(body?.assessment, 4000);
  const n = words(assessment);
  if (n < lo || n > hi) return problem(400, "assessment_length", `Your assessment has ${n} words: write between ${lo} and ${hi}.`, w.cookies);
  const name = clean(body?.name, 100);
  if (name.length < 2) return problem(400, "no_name", "Write your name: a review is signed.", w.cookies);
  if (body?.honour !== true) return problem(400, "no_honour", "Tick the honour code.", w.cookies);
  const s = score(a.dossier, answers);
  const r = await w.db
    .prepare("INSERT OR IGNORE INTO reviews (dossier_id, person_id, assessment, missed, signed_name, score, coverage, finished_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)")
    .bind(id, w.person.id, assessment, clean(body?.missed, 4000), name, s.score, s.coverage, t)
    .run();
  if (!r.meta.changes) return problem(409, "finished", "Your review is already finished.", w.cookies);
  return json({ ok: true, score: s }, 200, w.cookies);
}

export async function reviewPost(w: Who, request: Request, id: number, action: string, t: number): Promise<Response> {
  const body = await readJson(request, 16384);
  switch (action) {
    case "open":
      return open(w, id, body, t);
    case "answer":
      return answer(w, id, body, t);
    case "flag":
      return flag(w, id, body, t);
    case "finish":
      return finish(w, id, body, t);
    case "release":
      return release(w, id, body, t);
  }
  return problem(404, "not_found", "No such route.", w.cookies);
}
