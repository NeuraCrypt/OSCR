// The authors' answer to the machine's facts (phase 4), and the applications to review.
//
//   GET  /api/author/dossiers               the dossiers of papers that list my ORCID iD among their authors
//   GET  /api/author/<id>                   one of them: the facts, the questions, my replies
//   POST /api/author/<id>/reply  {fact, text}   fact "" answers the dossier as a whole; "" text deletes
//   GET  /api/apply                         my application, and the form's questions
//   POST /api/apply             {answers, languages, sponsor, email, consents}
//   POST /api/apply/withdraw    I take my application back while it waits: it is deleted
//
// An author is whoever signed in with an ORCID iD the paper's metadata gives one of its authors
// (`paper.authors_orcid`, written by `oscr findings dossier` from the registry's paper_author). The authors of a
// submitted paper answer while the dossier is with them (14 days, `authors_due`), before any reviewer sees it;
// those of a registry paper answer whenever they wish until the editor closes the review. The fixes are
// theirs to make, in their own repository: OSCR never edits anyone's code.

import form from "../ui/application.json" with { type: "json" };
import { readJson } from "../../website/worker/account/guard.ts";
import { json, problem } from "../../website/worker/account/http.ts";
import { orcidId } from "../../website/worker/account/providers.ts";
import type { Who } from "./auth.ts";
import type { JournalsEnv } from "./env.ts";
import { EMAIL, mailReady } from "./mail.ts";
import { dossierRow, type DossierRow } from "./review.ts";
import type { Dossier } from "./score.ts";
import { clean, words } from "./text.ts";

// A training dossier is no review of the paper (it is never published): its authors are asked nothing.
const AUTHOR_OF = "SELECT d.id, d.doi, d.status, d.route, d.authors_due, d.title FROM dossier_authors o " +
  "JOIN dossiers d ON d.id = o.dossier_id WHERE o.orcid = ? AND d.route != 'training'";

/** Whether the authors may answer now. */
const answering = (d: DossierRow, t: number) =>
  d.route === "registry" ? d.status === "review" : d.status === "authors" && t <= d.authors_due;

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
  return json({ id, status: a.row.status, route: a.row.route, authors_due: a.row.authors_due, dossier: a.dossier, replies: replies.results }, 200, w.cookies);
}

export async function authorReply(w: Who, request: Request, id: number, t: number): Promise<Response> {
  const a = await authorOf(w, id);
  if (!a) return problem(404, "not_author", "Your ORCID iD is not among this paper's authors.", w.cookies);
  if (!answering(a.row, t)) return problem(409, "closed", "The time for the authors' answers is over.", w.cookies);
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

export const QUESTIONS: { id: string; label: string; hint: string; min: number; max: number }[] = form.questions;
/** The languages of the code the journals review: a reviewer gets papers in those they read (pool.ts). */
export const LANGUAGES: string[] = form.languages;
export const CONSENTS = ["honour", "term", "signed"] as const;

export async function applyGet(w: Who, env: JournalsEnv): Promise<Response> {
  const mine = await w.db.prepare("SELECT answers, languages, sponsor, status, submitted_at, decided_at, email != '' AS mail FROM applications WHERE person_id = ?").bind(w.person.id).first<Record<string, unknown>>();
  const application = mine ? { ...mine, answers: JSON.parse(String(mine.answers)), languages: JSON.parse(String(mine.languages)) } : null;
  return json({ questions: QUESTIONS, languages: LANGUAGES, consents: CONSENTS, mail: mailReady(env), application }, 200, w.cookies);
}

export async function applyPost(w: Who, env: JournalsEnv, request: Request, t: number): Promise<Response> {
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
  const languages = LANGUAGES.filter((l) => Array.isArray(body?.languages) && body.languages.includes(l));
  // R alone reads none of the papers: their EEG and MEG settings are set in Python or MATLAB, R does the statistics.
  if (!languages.some((l) => form.languages_one_of.includes(l))) return problem(400, "languages", `Tick ${form.languages_one_of.join(" or ")}, or both: the journals' papers set their analysis in at least one of them.`, w.cookies);
  // The one address, for the one message (mail.ts), so it is not masked like every other text (clean()).
  // Absent (not empty): the address given before is kept.
  const email = typeof body?.email === "string" ? body.email.trim().slice(0, 254) : "";
  if (email && !EMAIL.test(email)) return problem(400, "email", "This email address does not look right. Leave it empty to read the decision on your account page only.", w.cookies);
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
      .prepare("INSERT INTO applications (person_id, answers, languages, sponsor, email, submitted_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (person_id) DO UPDATE SET answers = excluded.answers, languages = excluded.languages, sponsor = excluded.sponsor, email = CASE WHEN ? THEN applications.email ELSE excluded.email END, submitted_at = excluded.submitted_at")
      .bind(w.person.id, JSON.stringify(answers), JSON.stringify(languages), sponsor, mailReady(env) ? email : "", t, body?.email === undefined ? 1 : 0),
    w.db.prepare("UPDATE people SET role = 'candidate', public = ? WHERE id = ? AND role = 'none'").bind(consents.public === true ? 1 : 0, w.person.id),
  ]);
  return json({ ok: true, status: "pending" }, 200, w.cookies);
}

/** The candidate takes the application back while it waits: the row, its answers and its address go. */
export async function applyWithdraw(w: Who): Promise<Response> {
  const r = await w.db.prepare("DELETE FROM applications WHERE person_id = ? AND status = 'pending'").bind(w.person.id).run();
  if (!r.meta.changes) return problem(409, "not_pending", "You have no application waiting.", w.cookies);
  await w.db.prepare("UPDATE people SET role = 'none', public = 0 WHERE id = ? AND role = 'candidate'").bind(w.person.id).run();
  return json({ ok: true }, 200, w.cookies);
}
