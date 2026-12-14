// Authors submit their paper and its code (the owner's decision of 2026-12-14). Two steps from the page:
//
//   GET  /api/submit/info                       may the journals take files and send emails now
//   POST /api/submit            {title, doi, repo, licence, email, consents}   the submission, without its file
//   POST /api/submit/<id>/file  raw body (a PDF or a Word .docx, at most 20 MB)  the file, into Workers KV
//   GET  /api/my/submissions                    the person's submissions and where they are
//
// and from the Mac (its token, journals/worker/macauth.ts):
//
//   GET  /api/mac/submissions                   the submissions whose file waits
//   GET  /api/mac/submission/<id>/file          the file (the submission is then "taken")
//   POST /api/mac/submission/<id>/close {note}  the Mac could not build a dossier: the author is told why
//   (POST /api/mac/dossier {dossier, submission} links the dossier: journals/worker/mac.ts)
//
// The file leaves Cloudflare as soon as the Mac has a dossier or closes the submission. The submitter is an
// author of the paper (they say so); their ORCID iD is the one that answers the findings. The email address
// is optional, used only for the three messages of journals/worker/mail.ts, and blanked after the last.
import { readJson } from "../../website/worker/account/guard.ts";
import { json, problem } from "../../website/worker/account/http.ts";
import type { Who } from "./auth.ts";
import type { D1Database, JournalsEnv } from "./env.ts";
import { fromMac, notMac } from "./macauth.ts";
import { EMAIL, mailReady, messages, sendMail } from "./mail.ts";
import { clean } from "./text.ts";

export const MAX_FILE = 20 * 1024 * 1024;
const MIN_FILE = 2048;
export const OPEN_LIMIT = 3;
const DAY_LIMIT = 5;
const DOI = /^10\.\d{4,9}\/\S{1,190}$/;
/** Where the authors' code may live: the forges the registry reads (oscr/links.py), https only. */
const REPO = /^https:\/\/(github\.com|gitlab\.com|bitbucket\.org|codeberg\.org)\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+(\.git)?\/?$/;
const TYPES: Record<string, "pdf" | "docx"> = {
  "application/pdf": "pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
};

export interface Submission {
  id: number; person_id: string; title: string; doi: string; repo: string; licence: string; email: string;
  file_type: string; file_bytes: number; file_sha256: string; status: string; note: string; dossier_id: number | null;
  created_at: number; updated_at: number;
}

const fileKey = (id: number) => `sub/${id}`;

export function info(env: JournalsEnv): Response {
  return json({ files: !!env.FILES, mail: mailReady(env), max_mb: MAX_FILE / 1024 / 1024 });
}

export async function create(w: Who, env: JournalsEnv, request: Request, t: number): Promise<Response> {
  if (!env.FILES) return problem(503, "no_files", "The journals do not take files yet.", w.cookies);
  const body = await readJson(request, 8192);
  const title = clean(body?.title, 400);
  const doi = clean(body?.doi, 200).replace(/^https?:\/\/(dx\.)?doi\.org\//i, "");
  const repo = clean(body?.repo, 300);
  const licence = body?.licence === "cc-by" ? "cc-by" : "none";
  // The one address the journals keep, so it is not masked like every other text (clean()).
  const email = typeof body?.email === "string" ? body.email.trim().slice(0, 254) : "";
  const c = (body?.consents ?? {}) as Record<string, unknown>;
  if (title.length < 5) return problem(400, "title", "Give the paper's title.", w.cookies);
  if (doi && !DOI.test(doi)) return problem(400, "doi", "A DOI looks like 10.1234/abcd. Leave it empty if the paper has none yet.", w.cookies);
  if (!REPO.test(repo)) return problem(400, "repo", "Give the address of the code's repository on GitHub, GitLab, Bitbucket or Codeberg, like https://github.com/owner/name.", w.cookies);
  if (email && !EMAIL.test(email)) return problem(400, "email", "This email address does not look right. Leave it empty to follow the submission on your account page only.", w.cookies);
  if (c.author !== true || c.public !== true || c.honour !== true) return problem(400, "consents", "Tick the three boxes: you are an author, the report is public, and the paper and its code are yours to submit.", w.cookies);
  const counts = await w.db
    .prepare("SELECT SUM(status IN ('waiting_file', 'received', 'taken')) AS open, SUM(created_at > ?) AS today FROM submissions WHERE person_id = ?")
    .bind(t - 86_400, w.person.id)
    .first<{ open: number | null; today: number | null }>();
  if ((counts?.open ?? 0) >= OPEN_LIMIT) return problem(429, "open", `You have ${OPEN_LIMIT} submissions waiting already: wait until one has its dossier.`, w.cookies);
  if ((counts?.today ?? 0) >= DAY_LIMIT) return problem(429, "today", `At most ${DAY_LIMIT} submissions a day.`, w.cookies);
  const r = await w.db
    .prepare("INSERT INTO submissions (person_id, title, doi, repo, licence, email, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)")
    .bind(w.person.id, title, doi, repo, licence, mailReady(env) ? email : "", t, t)
    .run();
  return json({ ok: true, id: r.meta.last_row_id }, 200, w.cookies);
}

/** What the first bytes say the file is: a PDF starts "%PDF-", a .docx is a zip whose first entry is Word's. */
function kind(bytes: Uint8Array, declared: string): "pdf" | "docx" | null {
  const head = String.fromCharCode(...bytes.slice(0, 5));
  if (declared === "pdf") return head === "%PDF-" ? "pdf" : null;
  if (declared === "docx") return head.startsWith("PK\u0003\u0004") ? "docx" : null;
  return null;
}

export async function upload(w: Who, env: JournalsEnv, request: Request, id: number, t: number): Promise<Response> {
  if (!env.FILES) return problem(503, "no_files", "The journals do not take files yet.", w.cookies);
  const s = await w.db.prepare("SELECT * FROM submissions WHERE id = ? AND person_id = ?").bind(id, w.person.id).first<Submission>();
  if (!s) return problem(404, "not_found", "No such submission.", w.cookies);
  if (s.status !== "waiting_file") return problem(409, "has_file", "This submission has its file already.", w.cookies);
  const declared = TYPES[(request.headers.get("Content-Type") ?? "").split(";")[0].trim()] ?? "";
  if (!declared) return problem(415, "type", "Send a PDF or a Word file (.docx).", w.cookies);
  if (Number(request.headers.get("Content-Length") ?? 0) > MAX_FILE) return problem(413, "too_big", "The file is over 20 MB.", w.cookies);
  const data = await request.arrayBuffer();
  if (data.byteLength > MAX_FILE) return problem(413, "too_big", "The file is over 20 MB.", w.cookies);
  if (data.byteLength < MIN_FILE) return problem(400, "too_small", "This file is too small to be a paper.", w.cookies);
  const type = kind(new Uint8Array(data, 0, 8), declared);
  if (!type) return problem(400, "not_this_type", declared === "pdf" ? "This file is not a PDF." : "This file is not a Word .docx file.", w.cookies);
  const sha = [...new Uint8Array(await crypto.subtle.digest("SHA-256", data))].map((b) => b.toString(16).padStart(2, "0")).join("");
  await env.FILES.put(fileKey(id), data);
  await w.db
    .prepare("UPDATE submissions SET file_type = ?, file_bytes = ?, file_sha256 = ?, status = 'received', updated_at = ? WHERE id = ? AND status = 'waiting_file'")
    .bind(type, data.byteLength, sha, t, id)
    .run();
  if (s.email) {
    const m = messages.received("OSCR Journals", s.title, new URL(request.url).origin);
    await sendMail(env, s.email, m.subject, m.text);
  }
  return json({ ok: true, id, type, bytes: data.byteLength }, 200, w.cookies);
}

export async function mine(w: Who): Promise<Response> {
  const rows = await w.db
    .prepare("SELECT id, title, doi, repo, status, note, dossier_id, file_type, created_at, updated_at, email != '' AS mail FROM submissions WHERE person_id = ? ORDER BY id DESC LIMIT 50")
    .bind(w.person.id)
    .all();
  return json({ submissions: rows.results }, 200, w.cookies);
}

export async function editorList(w: Who): Promise<Response> {
  const rows = await w.db
    .prepare("SELECT s.id, s.title, s.doi, s.repo, s.licence, s.status, s.note, s.dossier_id, s.file_type, s.file_bytes, s.created_at, s.updated_at, p.orcid, p.display_name, s.email != '' AS mail FROM submissions s JOIN people p ON p.id = s.person_id ORDER BY s.id DESC LIMIT 500")
    .all();
  return json({ submissions: rows.results }, 200, w.cookies);
}

// ------------------------------------------------------------------------------------------ the Mac

export async function macList(request: Request, env: JournalsEnv): Promise<Response> {
  if (!(await fromMac(request, env))) return notMac();
  const rows = await env.JOURNALS!
    .prepare("SELECT s.id, s.title, s.doi, s.repo, s.licence, s.file_type, s.file_bytes, s.file_sha256, s.status, s.created_at, p.orcid FROM submissions s JOIN people p ON p.id = s.person_id WHERE s.status IN ('received', 'taken') ORDER BY s.id LIMIT 100")
    .all();
  return json({ submissions: rows.results });
}

export async function macFile(request: Request, env: JournalsEnv, id: number, t: number): Promise<Response> {
  if (!(await fromMac(request, env))) return notMac();
  const s = await env.JOURNALS!.prepare("SELECT * FROM submissions WHERE id = ?").bind(id).first<Submission>();
  const data = s && (s.status === "received" || s.status === "taken") && env.FILES ? await env.FILES.get(fileKey(id), "arrayBuffer") : null;
  if (!s || !data) return problem(404, "not_found", "No file waits for this submission.");
  await env.JOURNALS!.prepare("UPDATE submissions SET status = 'taken', updated_at = ? WHERE id = ? AND status = 'received'").bind(t, id).run();
  const type = s.file_type === "pdf" ? "application/pdf" : "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
  return new Response(data, { headers: { "Content-Type": type, "X-File-SHA256": s.file_sha256, "Cache-Control": "no-store" } });
}

export async function macClose(request: Request, env: JournalsEnv, id: number, t: number): Promise<Response> {
  if (!(await fromMac(request, env))) return notMac();
  const body = await readJson(request, 4096);
  const note = clean(body?.note, 2000);
  if (note.length < 10) return problem(400, "note", "Say why, in a sentence the author can act on.");
  const s = await env.JOURNALS!.prepare("SELECT * FROM submissions WHERE id = ?").bind(id).first<Submission>();
  if (!s || !["received", "taken"].includes(s.status)) return problem(404, "not_found", "No such open submission.");
  await env.FILES?.delete(fileKey(id));
  await env.JOURNALS!.prepare("UPDATE submissions SET status = 'closed', note = ?, email = '', updated_at = ? WHERE id = ?").bind(note, t, id).run();
  if (s.email) {
    const m = messages.closed("OSCR Journals", s.title, new URL(request.url).origin, note);
    await sendMail(env, s.email, m.subject, m.text);
  }
  return json({ ok: true, id, status: "closed" });
}

/** The Mac's dossier for a submission: tied to it, the file deleted, the author told. */
export async function linkDossier(db: D1Database, env: JournalsEnv, id: number, dossierId: number, origin: string, t: number): Promise<void> {
  const s = await db.prepare("SELECT * FROM submissions WHERE id = ?").bind(id).first<Submission>();
  if (!s) return;
  await env.FILES?.delete(fileKey(id));
  await db.prepare("UPDATE submissions SET status = 'dossier', dossier_id = ?, updated_at = ? WHERE id = ?").bind(dossierId, t, id).run();
  if (s.email) {
    const m = messages.ready("OSCR Journals", s.title, origin, dossierId);
    await sendMail(env, s.email, m.subject, m.text);
  }
}

/** Whether the Mac may build a dossier for this submission now, and who the submitter is. */
export async function openSubmission(db: D1Database, id: number): Promise<{ orcid: string } | null> {
  return db
    .prepare("SELECT p.orcid FROM submissions s JOIN people p ON p.id = s.person_id WHERE s.id = ? AND s.status IN ('received', 'taken')")
    .bind(id)
    .first<{ orcid: string }>();
}

/** After a report is published: the submitter's last message, then their address is blanked. */
export async function reportPublished(db: D1Database, env: JournalsEnv, dossierId: number, report: string, origin: string, name: string, t: number): Promise<void> {
  const s = await db.prepare("SELECT * FROM submissions WHERE dossier_id = ?").bind(dossierId).first<Submission>();
  if (!s) return;
  if (s.email) {
    const m = messages.published(name, s.title, origin, report);
    await sendMail(env, s.email, m.subject, m.text);
  }
  await db.prepare("UPDATE submissions SET email = '', note = ?, updated_at = ? WHERE id = ?").bind(`Published as ${report}.`, t, s.id).run();
}
