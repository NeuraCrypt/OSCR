// The editors' routes (EDITOR_ORCIDS). Every write is an editor's own decision, logged by its row.
//
//   POST /api/editor/dossier       {dossier}                 upload one `oscr findings dossier` file
//   GET  /api/editor/dossiers                                every dossier, its assignments and reviews
//   GET  /api/editor/dossier/<id>                            everything: authors' replies, every answer, flags
//   POST /api/editor/status        {dossier, status}         authors -> review -> decided
//   POST /api/editor/assign        {dossier, orcid, training} a reviewer to a dossier (21 days); a real review only
//                                                            after TRAINING_REVIEWS finished training reviews (an
//                                                            editor reviews without a term or training)
//   POST /api/editor/feedback      {dossier, orcid, text}    the editor's note on a training review
//   GET  /api/editor/applications                            the applications, pending first
//   POST /api/editor/decide        {orcid, decision, cohort, note}   accepted: reviewer for 6 months; the candidate
//                                                            who left an address is told, then it is blanked
//   GET  /api/editor/cohorts                                 the cohorts, newest first
//   POST /api/editor/cohort        {id, name}                a cohort, named after a pioneer
//   POST /api/editor/publish       {dossier, level, summary} the report, its number, frozen (a submitted paper's
//                                                            author gets the journals' last email, submit.ts)
//   GET  /api/editor/submissions                             the authors' submissions and where they are

import { readJson } from "../../website/worker/account/guard.ts";
import { json, problem } from "../../website/worker/account/http.ts";
import { orcidId } from "../../website/worker/account/providers.ts";
import type { Who } from "./auth.ts";
import { DAY } from "./env.ts";
import type { JournalsEnv } from "./env.ts";
import { dossierRow } from "./review.ts";
import { messages, sendMail } from "./mail.ts";
import { editorList, reportPublished } from "./submit.ts";
import { agreement, score, type Dossier } from "./score.ts";
import { clean, openLicence, words } from "./text.ts";

export const AUTHORS_DAYS = 14;
export const REVIEW_DAYS = 21;
export const TERM_DAYS = 182;
/** Supervised training reviews a new reviewer finishes before a real one (plan part 6). */
export const TRAINING_REVIEWS = 3;
export const MAX_DOSSIER = 600_000;
const NEXT: Record<string, string> = { authors: "review", review: "decided" };

/** A dossier as `oscr findings dossier` writes it (format 2), checked before it is kept. */
export function validDossier(d: unknown): d is Dossier {
  const x = d as Dossier;
  if (!x || x.format !== "oscr-journals-dossier-2" || !x.paper || typeof x.paper.doi !== "string" || x.paper.doi.length < 4) return false;
  if (!Array.isArray(x.facts) || !Array.isArray(x.cards) || !x.cards.length || x.cards.length > 40 || x.facts.length > 200) return false;
  if (!x.rules || typeof x.rules.justification_min_words !== "number" || !Array.isArray(x.rules.assessment_words)) return false;
  const ids = new Set<string>();
  for (const c of x.cards) {
    if (typeof c.id !== "string" || ids.has(c.id) || !Array.isArray(c.options) || !c.options.length || typeof c.weight !== "number") return false;
    ids.add(c.id);
    for (const o of c.options) if (typeof o.value !== "string" || !(o.points === null || typeof o.points === "number")) return false;
  }
  return x.facts.every((f) => typeof f.id === "string" && typeof f.status === "string");
}

async function upload(w: Who, request: Request, t: number) {
  const body = await readJson(request, MAX_DOSSIER + 1024);
  return keepDossier(w.db, body?.dossier, t, w.cookies);
}

/** Which way a dossier goes (migrations/d1-journals/0007_recruitment.sql). */
export const ROUTES = ["authors", "registry", "training"] as const;
export type Route = (typeof ROUTES)[number];

/** Checks and keeps one dossier (the editor's page, or the Mac's `oscr journals upload`). The same paper
 *  is never open twice: a second dossier waits until the first is published. */
export async function keepDossier(db: D1Database, d: unknown, t: number, cookies: string[] = [], route: Route = "authors"): Promise<Response> {
  if (!validDossier(d)) return problem(400, "bad_dossier", "This is not a dossier of format oscr-journals-dossier-2.", cookies);
  if ((d as unknown as { demo?: boolean }).demo) return problem(400, "demo", "The example dossier is not a paper.", cookies);
  const open = await db.prepare("SELECT id FROM dossiers WHERE doi = ? AND status != 'published'").bind(d.paper.doi).first<{ id: number }>();
  if (open) return problem(409, "open", `This paper already has an open dossier (${open.id}).`, cookies);
  // Only the authors' route starts with them; the others are open for review at once.
  const first = route === "authors";
  const due = first ? t + AUTHORS_DAYS * DAY : 0;
  const language = (d as { profile?: { language?: unknown } }).profile?.language;
  const [r] = await db.batch([
    db
      .prepare("INSERT INTO dossiers (doi, body, status, authors_due, created_at, route, title, language) VALUES (?, ?, ?, ?, ?, ?, ?, ?)")
      .bind(d.paper.doi, JSON.stringify(d), first ? "authors" : "review", due, t, route, clean(d.paper.title, 500), clean(language, 40)),
    db
      .prepare("INSERT OR IGNORE INTO dossier_authors (orcid, dossier_id) SELECT o.value, d.id FROM dossiers d, json_each(d.body, '$.paper.authors_orcid') o WHERE d.id = (SELECT MAX(id) FROM dossiers WHERE doi = ?) AND o.value IS NOT NULL")
      .bind(d.paper.doi),
  ]);
  return json({ ok: true, id: r.meta.last_row_id, authors_due: due, route }, 200, cookies);
}

async function list(w: Who) {
  const rows = await w.db
    .prepare(
      "SELECT d.id, d.doi, d.status, d.route, d.language, d.authors_due, d.created_at, d.title, " +
        "(SELECT COUNT(*) FROM assignments a WHERE a.dossier_id = d.id AND a.training = 0) AS reviewers, " +
        "(SELECT COUNT(*) FROM reviews r JOIN assignments a ON a.dossier_id = r.dossier_id AND a.person_id = r.person_id WHERE r.dossier_id = d.id AND a.training = 0) AS finished, " +
        "(SELECT COUNT(*) FROM assignments a WHERE a.dossier_id = d.id AND a.training = 1) AS training, " +
        "(SELECT COUNT(*) FROM author_replies x WHERE x.dossier_id = d.id) AS author_replies, " +
        "(SELECT id FROM reports p WHERE p.dossier_id = d.id) AS report FROM dossiers d ORDER BY d.created_at DESC, d.id DESC LIMIT 500",
    )
    .all();
  return json({ dossiers: rows.results }, 200, w.cookies);
}

/** Everything one dossier holds: what the editor reads to decide. */
export async function gather(w: Who, id: number) {
  const row = await dossierRow(w, id);
  if (!row) return null;
  const dossier = JSON.parse(row.body) as Dossier;
  const [assign, answers, flags, reviews, replies] = await w.db.batch([
    w.db.prepare("SELECT a.person_id, p.orcid, p.display_name, a.assigned_at, a.due_at, a.training, a.feedback FROM assignments a JOIN people p ON p.id = a.person_id WHERE a.dossier_id = ?").bind(id),
    w.db.prepare("SELECT person_id, card, answer, justification, opened_at, recorded_at FROM answers WHERE dossier_id = ?").bind(id),
    w.db.prepare("SELECT person_id, fact, why FROM flags WHERE dossier_id = ?").bind(id),
    w.db.prepare("SELECT person_id, assessment, missed, signed_name, score, coverage, finished_at FROM reviews WHERE dossier_id = ?").bind(id),
    w.db.prepare("SELECT r.fact, r.text, r.at, p.orcid, p.display_name FROM author_replies r JOIN people p ON p.id = r.person_id WHERE r.dossier_id = ? ORDER BY r.fact, r.at").bind(id),
  ]);
  type A = { person_id: string; card: string; answer: string; justification: string; opened_at: number | null; recorded_at: number };
  const byPerson = new Map<string, Record<string, string>>();
  for (const a of answers.results as A[]) {
    const m = byPerson.get(a.person_id) ?? {};
    m[a.card] = a.answer;
    byPerson.set(a.person_id, m);
  }
  type P = { person_id: string; orcid: string; display_name: string; assigned_at: number; due_at: number; training: number; feedback: string };
  const people = (assign.results as P[]).map((p) => ({
    ...p,
    training: p.training === 1,
    answers: (answers.results as A[]).filter((a) => a.person_id === p.person_id).map(({ person_id: _, ...a }) => a),
    flags: (flags.results as { person_id: string; fact: string; why: string }[]).filter((f) => f.person_id === p.person_id).map(({ person_id: _, ...f }) => f),
    review: (reviews.results as { person_id: string }[]).find((r) => r.person_id === p.person_id) ?? null,
    score: score(dossier, byPerson.get(p.person_id) ?? {}),
  }));
  // A training review never counts: not in the agreement, not in a report.
  const finished = people.filter((p) => p.review && !p.training);
  return {
    row,
    dossier,
    reviewers: people,
    author_replies: replies.results as { fact: string; text: string; at: number; orcid: string; display_name: string }[],
    agreement: agreement(dossier, finished.map((p) => byPerson.get(p.person_id) ?? {})),
  };
}

async function view(w: Who, id: number) {
  const g = await gather(w, id);
  if (!g) return problem(404, "not_found", "No such dossier.", w.cookies);
  return json({ id, status: g.row.status, route: g.row.route, authors_due: g.row.authors_due, dossier: g.dossier, reviewers: g.reviewers.map(({ person_id: _, ...p }) => p), author_replies: g.author_replies, agreement: g.agreement }, 200, w.cookies);
}

async function status(w: Who, body: Record<string, unknown> | null) {
  const id = Number(body?.dossier);
  const row = Number.isInteger(id) ? await dossierRow(w, id) : null;
  if (!row) return problem(404, "not_found", "No such dossier.", w.cookies);
  if (row.route === "training") return problem(409, "training", "A training dossier stays open: it is never decided or published.", w.cookies);
  if (NEXT[row.status] !== body?.status) return problem(409, "bad_step", `A dossier goes ${row.status} -> ${NEXT[row.status] ?? "(published)"}.`, w.cookies);
  await w.db.prepare("UPDATE dossiers SET status = ? WHERE id = ? AND status = ?").bind(body.status, id, row.status).run();
  return json({ ok: true, status: body.status }, 200, w.cookies);
}

async function assign(w: Who, body: Record<string, unknown> | null, t: number) {
  const id = Number(body?.dossier);
  const row = Number.isInteger(id) ? await dossierRow(w, id) : null;
  if (!row) return problem(404, "not_found", "No such dossier.", w.cookies);
  const training = body?.training === true;
  if (!training && (row.status === "decided" || row.status === "published")) return problem(409, "closed", "This dossier is decided.", w.cookies);
  if (!training && row.route === "training") return problem(409, "training", "This dossier is for training reviews only.", w.cookies);
  const orcid = orcidId(body?.orcid);
  const p = orcid ? await w.db.prepare("SELECT id, role, term_ends FROM people WHERE orcid = ?").bind(orcid).first<{ id: string; role: string; term_ends: number | null }>() : null;
  if (!p) return problem(404, "unknown_person", "This ORCID iD has never signed in to the journals.", w.cookies);
  const isEditor = w.isEditor(orcid);
  if (!isEditor && (p.role !== "reviewer" || (p.term_ends ?? 0) < t)) return problem(409, "not_reviewer", "This person is not a reviewer in term.", w.cookies);
  const d = JSON.parse(row.body) as Dossier;
  if ((d.paper.authors_orcid ?? []).includes(orcid)) return problem(409, "author", "An author never reviews their own paper.", w.cookies);
  if (!training && !isEditor) {
    const done = await trainingDone(w, p.id);
    if (done < TRAINING_REVIEWS) return problem(409, "training", `This reviewer has finished ${done} of the ${TRAINING_REVIEWS} training reviews: assign a training review first.`, w.cookies);
  }
  const r = await w.db
    .prepare("INSERT OR IGNORE INTO assignments (dossier_id, person_id, assigned_at, due_at, training) VALUES (?, ?, ?, ?, ?)")
    .bind(id, p.id, t, t + REVIEW_DAYS * DAY, training ? 1 : 0)
    .run();
  if (!r.meta.changes) return problem(409, "assigned", "This reviewer is already assigned to this dossier.", w.cookies);
  return json({ ok: true, due_at: t + REVIEW_DAYS * DAY, training }, 200, w.cookies);
}

/** How many training reviews a person has finished. */
export async function trainingDone(w: Pick<Who, "db">, personId: string): Promise<number> {
  const n = await w.db
    .prepare("SELECT COUNT(*) AS n FROM reviews r JOIN assignments a ON a.dossier_id = r.dossier_id AND a.person_id = r.person_id WHERE r.person_id = ? AND a.training = 1")
    .bind(personId)
    .first<{ n: number }>();
  return n?.n ?? 0;
}

async function feedback(w: Who, body: Record<string, unknown> | null, t: number) {
  const id = Number(body?.dossier);
  const orcid = orcidId(body?.orcid);
  const p = orcid ? await w.db.prepare("SELECT id FROM people WHERE orcid = ?").bind(orcid).first<{ id: string }>() : null;
  const text = clean(body?.text, 4000);
  if (!p || !Number.isInteger(id)) return problem(404, "not_found", "No such training review.", w.cookies);
  if (words(text) < 5) return problem(400, "feedback", "Write the reviewer a note of at least 5 words.", w.cookies);
  const r = await w.db
    .prepare("UPDATE assignments SET feedback = ?, feedback_at = ? WHERE dossier_id = ? AND person_id = ? AND training = 1")
    .bind(text, t, id, p.id)
    .run();
  if (!r.meta.changes) return problem(404, "not_found", "No such training review.", w.cookies);
  return json({ ok: true }, 200, w.cookies);
}

async function applications(w: Who) {
  const rows = await w.db
    .prepare("SELECT p.orcid, p.display_name, a.answers, a.languages, a.email != '' AS mail, a.sponsor, a.status, a.submitted_at, a.decided_at, a.note FROM applications a JOIN people p ON p.id = a.person_id ORDER BY a.status != 'pending', a.submitted_at LIMIT 500")
    .all<Record<string, unknown>>();
  return json({ applications: rows.results.map((r) => ({ ...r, answers: JSON.parse(String(r.answers)), languages: JSON.parse(String(r.languages)) })) }, 200, w.cookies);
}

async function decide(w: Who, body: Record<string, unknown> | null, t: number, name: string, env: JournalsEnv, origin: string) {
  const orcid = orcidId(body?.orcid);
  const p = orcid ? await w.db.prepare("SELECT id FROM people WHERE orcid = ?").bind(orcid).first<{ id: string }>() : null;
  const app = p ? await w.db.prepare("SELECT status, email FROM applications WHERE person_id = ?").bind(p.id).first<{ status: string; email: string }>() : null;
  if (!p || !app) return problem(404, "not_found", "No application from this ORCID iD.", w.cookies);
  const decision = body?.decision;
  if (decision !== "accepted" && decision !== "declined") return problem(400, "bad_decision", "Accept or decline.", w.cookies);
  const note = clean(body?.note, 2000);
  // The one message an address was given for; the address is blanked with the decision, sent or not.
  const tell = async (accepted: boolean) => {
    const m = accepted ? messages.accepted(name, origin) : messages.declined(name, origin);
    return !!app.email && (await sendMail(env, app.email, m.subject, m.text));
  };
  if (decision === "declined") {
    await w.db.prepare("UPDATE applications SET status = 'declined', decided_at = ?, note = ?, email = '' WHERE person_id = ?").bind(t, note, p.id).run();
    return json({ ok: true, told: await tell(false) }, 200, w.cookies);
  }
  const cohort = typeof body?.cohort === "string" ? await w.db.prepare("SELECT id FROM cohorts WHERE id = ?").bind(body.cohort).first<{ id: string }>() : null;
  if (!cohort) return problem(400, "bad_cohort", "Name the cohort the reviewer joins.", w.cookies);
  await w.db.batch([
    w.db.prepare("UPDATE applications SET status = 'accepted', decided_at = ?, note = ?, email = '' WHERE person_id = ?").bind(t, note, p.id),
    w.db.prepare("UPDATE people SET role = 'reviewer', cohort = ?, term_ends = ? WHERE id = ?").bind(cohort.id, t + TERM_DAYS * DAY, p.id),
  ]);
  return json({ ok: true, term_ends: t + TERM_DAYS * DAY, told: await tell(true) }, 200, w.cookies);
}

async function cohort(w: Who, body: Record<string, unknown> | null, t: number) {
  const id = typeof body?.id === "string" ? body.id : "";
  const name = clean(body?.name, 100);
  if (!/^[a-z0-9-]{2,40}$/.test(id) || name.length < 2) return problem(400, "bad_cohort", "A cohort needs an id (letters, digits, hyphens) and a name.", w.cookies);
  await w.db.prepare("INSERT OR IGNORE INTO cohorts (id, name, opens_at, created_at) VALUES (?, ?, ?, ?)").bind(id, name, t, t).run();
  return json({ ok: true }, 200, w.cookies);
}

async function cohorts(w: Who) {
  const rows = await w.db
    .prepare("SELECT c.id, c.name, c.opens_at, (SELECT COUNT(*) FROM people p WHERE p.cohort = c.id) AS people FROM cohorts c ORDER BY c.opens_at DESC LIMIT 200")
    .all();
  return json({ cohorts: rows.results }, 200, w.cookies);
}

export const LEVELS: Record<number, string> = { 1: "Machine-checked", 2: "Code peer reviewed" };

/** The sentence a paper may carry once its report is published. */
export const sentence = (name: string, id: string, level: number) =>
  `The link between this paper and its code was ${level === 2 ? "peer reviewed" : "checked"} by ${name} (report ${id}).`;

async function publish(w: Who, body: Record<string, unknown> | null, t: number, name: string, env: JournalsEnv, origin: string) {
  const id = Number(body?.dossier);
  const g = Number.isInteger(id) ? await gather(w, id) : null;
  if (!g) return problem(404, "not_found", "No such dossier.", w.cookies);
  if (g.row.status !== "decided") return problem(409, "not_decided", "Publish a dossier once it is decided.", w.cookies);
  const level = Number(body?.level);
  if (level !== 1 && level !== 2) return problem(400, "bad_level", "Level 1 (machine-checked) or 2 (code peer reviewed).", w.cookies);
  const finished = g.reviewers.filter((r) => r.review && !r.training);
  if (level === 2 && finished.length < 2) return problem(409, "reviews", "Level 2 needs two finished reviews.", w.cookies);
  const summary = clean(body?.summary, 3000);
  if (words(summary) < 30) return problem(400, "summary", "The editor's summary needs at least 30 words.", w.cookies);
  const year = new Date(t * 1000).getUTCFullYear();
  const n = await w.db.prepare("SELECT COUNT(*) AS n FROM reports WHERE id LIKE ?").bind(`OSCR-CR-${year}-%`).first<{ n: number }>();
  const reportId = `OSCR-CR-${year}-${String((n?.n ?? 0) + 1).padStart(4, "0")}`;
  const d = g.dossier;
  const open = openLicence(d.paper.licence);
  const scores = finished.map((r) => (r.review as { score: number | null }).score).filter((s): s is number => s !== null);
  const reportScore = level === 2 && scores.length ? Math.round(scores.reduce((a, b) => a + b, 0) / scores.length) : null;
  type F = { id: string; setting: string; status: string; words?: string; paper?: { says?: string; sentence?: string }; code?: { sets?: string; repo?: string; path?: string; line?: number | null }; model_words?: string };
  const report = {
    id: reportId,
    name,
    level,
    level_name: LEVELS[level],
    paper: { doi: d.paper.doi, title: d.paper.title ?? "", journal: d.paper.journal ?? "", published: d.paper.published ?? "", licence: d.paper.licence ?? "" },
    method: d.method,
    score: reportScore,
    agreement: level === 2 ? g.agreement : null,
    summary,
    editor: { name: w.person.display_name, orcid: w.person.orcid },
    // The paper's own words only under an open licence (decision D1); the code's place, never its lines.
    facts: (d.facts as F[]).map((f) => ({
      id: f.id,
      setting: f.setting,
      status: f.status,
      words: f.words ?? "",
      paper_says: f.paper?.says ?? "",
      sentence: open ? f.paper?.sentence ?? "" : "",
      code_sets: f.code?.sets ?? "",
      where: f.code?.path ? `${f.code.repo ? f.code.repo + "/" : ""}${f.code.path}${f.code.line ? ":" + f.code.line : ""}` : "",
      marked_wrong: finished.filter((r) => r.flags.some((x) => x.fact === f.id)).length,
    })),
    author_replies: g.author_replies.map((r) => ({ fact: r.fact, text: r.text, author: r.display_name, orcid: r.orcid })),
    reviews: level === 2
      ? finished.map((r) => {
          const rv = r.review as { assessment: string; missed: string; signed_name: string; score: number | null; finished_at: number };
          return { name: rv.signed_name, orcid: r.orcid, assessment: rv.assessment, missed: rv.missed, score: rv.score, finished_at: rv.finished_at };
        })
      : [],
    sentence: sentence(name, reportId, level),
    published_at: t,
  };
  await w.db.batch([
    w.db.prepare("INSERT INTO reports (id, dossier_id, doi, level, score, body, published_at) VALUES (?, ?, ?, ?, ?, ?, ?)").bind(reportId, id, d.paper.doi, level, reportScore, JSON.stringify(report), t),
    w.db.prepare("UPDATE dossiers SET status = 'published' WHERE id = ?").bind(id),
  ]);
  await reportPublished(w.db, env, id, reportId, origin, name, t);
  return json({ ok: true, report: reportId }, 200, w.cookies);
}

export async function editor(w: Who, env: JournalsEnv, request: Request, path: string, t: number, name: string): Promise<Response> {
  if (!w.editor) return problem(403, "not_editor", "Only an editor may do this.", w.cookies);
  const get = request.method === "GET";
  const one = /^\/api\/editor\/dossier\/(\d+)$/.exec(path);
  if (one && get) return view(w, Number(one[1]));
  if (path === "/api/editor/dossiers" && get) return list(w);
  if (path === "/api/editor/applications" && get) return applications(w);
  if (path === "/api/editor/cohorts" && get) return cohorts(w);
  if (path === "/api/editor/submissions" && get) return editorList(w);
  if (request.method !== "POST") return problem(405, "method_not_allowed", "Use POST.", w.cookies);
  if (path === "/api/editor/dossier") return upload(w, request, t);
  const body = await readJson(request, 16384);
  switch (path) {
    case "/api/editor/status":
      return status(w, body);
    case "/api/editor/assign":
      return assign(w, body, t);
    case "/api/editor/feedback":
      return feedback(w, body, t);
    case "/api/editor/decide":
      return decide(w, body, t, name, env, new URL(request.url).origin);
    case "/api/editor/cohort":
      return cohort(w, body, t);
    case "/api/editor/publish":
      return publish(w, body, t, name, env, new URL(request.url).origin);
  }
  return problem(404, "not_found", "No such route.", w.cookies);
}
