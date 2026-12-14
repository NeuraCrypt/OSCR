// The authors' answer to the machine's facts (phase 4), and the applications to review.
//
//   GET  /api/author/dossiers               the dossiers of papers that list my ORCID iD among their authors
//   GET  /api/author/<id>                   one of them: the facts, the questions, my replies
//   POST /api/author/<id>/reply  {fact, text}   fact "" answers the dossier as a whole; "" text deletes
//   GET  /api/apply                         my application, and the form's questions
//   POST /api/apply             {answers, sponsor, consents}
//
// An author is whoever signed in with an ORCID iD the paper's metadata gives one of its authors
// (`paper.authors_orcid`, written by `oscr findings dossier` from the registry's paper_author). The authors
// answer while the dossier is with them (14 days, `authors_due`), before any reviewer sees it; the fixes
// are theirs to make, in their own repository: OSCR never edits anyone's code.

import { readJson } from "../../website/worker/account/guard.ts";
import { json, problem } from "../../website/worker/account/http.ts";
import { orcidId } from "../../website/worker/account/providers.ts";
import type { Who } from "./auth.ts";
import { dossierRow } from "./review.ts";
import type { Dossier } from "./score.ts";
import { clean, words } from "./text.ts";

const AUTHOR_OF = "SELECT d.id, d.doi, d.status, d.authors_due, json_extract(d.body, '$.paper.title') AS title FROM dossiers d, " +
  "json_each(d.body, '$.paper.authors_orcid') o WHERE o.value = ?";

export async function authorDossiers(w: Who): Promise<Response> {
  const rows = await w.db.prepare(AUTHOR_OF + " ORDER BY d.created_at DESC").bind(w.person.orcid).all();
  return json({ dossiers: rows.results }, 200, w.cookies);
}

async function authorOf(w: Who, id: number) {
  const ok = await w.db.prepare(AUTHOR_OF + " AND d.id = ?").bind(w.person.orcid, id).first();
  const row = ok ? await dossierRow(w, id) : null;
  return row ? { row, dossier: JSON.parse(row.body) as Dossier } : null;
}

export async function authorGet(w: Who, id: number): Promise<Response> {
  const a = await authorOf(w, id);
  if (!a) return problem(404, "not_author", "Your ORCID iD is not among this paper's authors.", w.cookies);
  const replies = await w.db.prepare("SELECT fact, text, at FROM author_replies WHERE dossier_id = ? AND person_id = ?").bind(id, w.person.id).all();
  return json({ id, status: a.row.status, authors_due: a.row.authors_due, dossier: a.dossier, replies: replies.results }, 200, w.cookies);
}

export async function authorReply(w: Who, request: Request, id: number, t: number): Promise<Response> {
  const a = await authorOf(w, id);
  if (!a) return problem(404, "not_author", "Your ORCID iD is not among this paper's authors.", w.cookies);
  if (a.row.status !== "authors" || t > a.row.authors_due) return problem(409, "closed", "The time for the authors' answers is over.", w.cookies);
  const body = await readJson(request, 8192);
  const fact = typeof body?.fact === "string" ? body.fact : "";
  if (fact && !a.dossier.facts.some((f) => f.id === fact)) return problem(400, "bad_fact", "No such fact.", w.cookies);
  const text = clean(body?.text, 4000);
  if (!text) {
    await w.db.prepare("DELETE FROM author_replies WHERE dossier_id = ? AND person_id = ? AND fact = ?").bind(id, w.person.id, fact).run();
    return json({ ok: true, deleted: true }, 200, w.cookies);
  }
  await w.db
    .prepare("INSERT INTO author_replies (dossier_id, person_id, fact, text, at) VALUES (?, ?, ?, ?, ?) ON CONFLICT (dossier_id, person_id, fact) DO UPDATE SET text = excluded.text, at = excluded.at")
    .bind(id, w.person.id, fact, text, t)
    .run();
  return json({ ok: true }, 200, w.cookies);
}

// ---------------------------------------------------------------------------------------------
// Applications. Open to anyone with an ORCID iD, without a sponsor; long on purpose, like an application
// to a doctoral programme (the owner's decision of 2026-12-14). Each answer has its minimum of words.

export const QUESTIONS: { id: string; label: string; hint: string; min: number; max: number }[] = [
  { id: "position", label: "Your position and institution", hint: "For example: third-year PhD student, cognitive neuroscience, University of ...", min: 4, max: 60 },
  { id: "field", label: "Your research field and the methods you use", hint: "The recordings, the analyses, the statistics you know from your own work.", min: 40, max: 300 },
  { id: "code", label: "Your experience writing analysis code", hint: "Languages, toolboxes (MNE, EEGLAB, FieldTrip, SciPy...), the size of the projects, whether others have used your code.", min: 80, max: 400 },
  { id: "review", label: "Your experience reading and judging other people's work", hint: "Papers or code you have reviewed, journal clubs, teaching, supervision. Say so plainly if you have none.", min: 40, max: 300 },
  { id: "motivation", label: "Why you want to review the link between papers and their code", hint: "What you expect to learn and what you can bring.", min: 120, max: 500 },
  { id: "exercise", label: "Exercise: what would you check?", hint: "Read the Methods sentence and the code excerpt shown above this question. Write what you would check, in which order, and why.", min: 150, max: 600 },
  { id: "conflicts", label: "Conflicts of interest", hint: "Labs, journals or companies whose papers you should not review. Write \"none\" with a sentence if you have none.", min: 10, max: 200 },
  { id: "hours", label: "Hours a month you can give", hint: "A number between 2 and 40.", min: 1, max: 3 },
];
export const CONSENTS = ["honour", "term", "signed"] as const;

export async function applyGet(w: Who): Promise<Response> {
  const mine = await w.db.prepare("SELECT answers, sponsor, status, submitted_at, decided_at, note FROM applications WHERE person_id = ?").bind(w.person.id).first<Record<string, unknown>>();
  return json({ questions: QUESTIONS, consents: CONSENTS, application: mine ? { ...mine, answers: JSON.parse(String(mine.answers)) } : null }, 200, w.cookies);
}

export async function applyPost(w: Who, request: Request, t: number): Promise<Response> {
  const body = await readJson(request, 32768);
  const given = (body?.answers ?? {}) as Record<string, unknown>;
  const answers: Record<string, string> = {};
  for (const q of QUESTIONS) {
    const text = clean(given[q.id], 6000);
    const n = words(text);
    if (n < q.min || n > q.max) return problem(400, "answer_length", `"${q.label}": ${n} words, write between ${q.min} and ${q.max}.`, w.cookies);
    answers[q.id] = text;
  }
  const hours = Number(answers.hours);
  if (!Number.isInteger(hours) || hours < 2 || hours > 40) return problem(400, "hours", "Give the hours a month as a number between 2 and 40.", w.cookies);
  const consents = (body?.consents ?? {}) as Record<string, unknown>;
  for (const c of CONSENTS) if (consents[c] !== true) return problem(400, "consent", "Tick every commitment of the form.", w.cookies);
  const sponsorText = typeof body?.sponsor === "string" ? body.sponsor.trim() : "";
  const sponsor = sponsorText ? orcidId(sponsorText) : "";
  if (sponsorText && !sponsor) return problem(400, "sponsor", "The sponsor's ORCID iD is not valid.", w.cookies);
  if (sponsor === w.person.orcid) return problem(400, "sponsor", "You cannot sponsor yourself.", w.cookies);
  const prior = await w.db.prepare("SELECT status FROM applications WHERE person_id = ?").bind(w.person.id).first<{ status: string }>();
  if (prior && prior.status !== "pending") return problem(409, "decided", "Your application has been decided.", w.cookies);
  await w.db.batch([
    w.db
      .prepare("INSERT INTO applications (person_id, answers, sponsor, submitted_at) VALUES (?, ?, ?, ?) ON CONFLICT (person_id) DO UPDATE SET answers = excluded.answers, sponsor = excluded.sponsor, submitted_at = excluded.submitted_at")
      .bind(w.person.id, JSON.stringify(answers), sponsor, t),
    w.db.prepare("UPDATE people SET role = 'candidate', public = ? WHERE id = ? AND role = 'none'").bind(consents.public === true ? 1 : 0, w.person.id),
  ]);
  return json({ ok: true, status: "pending" }, 200, w.cookies);
}
