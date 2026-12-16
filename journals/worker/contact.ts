// The contact form (the public site's plan, phase 6): every message goes to the editor's desk, never by email.
//
//   GET  /api/contact/info       whether a visitor who does not sign in can write (Turnstile's site key)
//   POST /api/contact            {topic, report?, text, turnstile?}: signed in (the session's CSRF token), or
//                                not signed in with a Turnstile token checked by the Worker (TURNSTILE_SECRET_KEY)
//   GET  /api/my/messages        signed in: my messages and the editors' answers
//   GET  /api/editor/messages    an editor: the open messages, then the last closed ones
//   POST /api/editor/message     an editor: {id, answer, close}
//
// A signed-in person reads the answer in their account. A visitor who does not sign in gets no private answer:
// no address is asked (the journals send no email but the three to a paper's submitter). Limits: 5 messages a
// day a person, 50 a day from visitors who do not sign in. A message is deleted 12 months after it is closed.

import { readJson } from "../../website/worker/account/guard.ts";
import { json, problem } from "../../website/worker/account/http.ts";
import type { Who } from "./auth.ts";
import { DAY, type JournalsEnv } from "./env.ts";

export const TOPICS = ["question", "correction", "appeal", "withdraw", "press", "accessibility", "other"] as const;
const REPORT_ID = /^OSCR-CR-\d{4}-\d{4}$/;
const PER_PERSON = 5;
const PER_VISITORS = 50;
const KEEP = 365 * DAY;

export function contactInfo(env: JournalsEnv): Response {
  const site = env.TURNSTILE_SITE_KEY && env.TURNSTILE_SECRET_KEY ? env.TURNSTILE_SITE_KEY : null;
  return json({ visitors: !!site, turnstile_site_key: site });
}

async function turnstileOk(env: JournalsEnv, token: unknown, ip: string): Promise<boolean> {
  if (!env.TURNSTILE_SECRET_KEY || typeof token !== "string" || !token || token.length > 2048) return false;
  try {
    const form = new FormData();
    form.append("secret", env.TURNSTILE_SECRET_KEY);
    form.append("response", token);
    if (ip) form.append("remoteip", ip);
    const r = await fetch(env.TURNSTILE_VERIFY_URL ?? "https://challenges.cloudflare.com/turnstile/v0/siteverify", { method: "POST", body: form });
    const body = (await r.json()) as { success?: boolean };
    return r.ok && body.success === true;
  } catch {
    return false;
  }
}

/** Checks and keeps one message. `w` is the signed-in person, or null for a visitor (Turnstile checked first). */
export async function contactPost(env: JournalsEnv, request: Request, w: Who | null, t: number): Promise<Response> {
  const cookies = w?.cookies ?? [];
  const db = env.JOURNALS!;
  const body = await readJson(request, 16384);
  const topic = typeof body?.topic === "string" && (TOPICS as readonly string[]).includes(body.topic) ? body.topic : "";
  const text = typeof body?.text === "string" ? body.text.replace(/\r\n/g, "\n").trim() : "";
  const report = typeof body?.report === "string" ? body.report.trim().toUpperCase() : "";
  if (!topic) return problem(400, "topic", "Choose what your message is about.", cookies);
  if (text.length < 30 || text.length > 4000) return problem(400, "text", "Write between 30 and 4,000 characters.", cookies);
  if (/[^\s@]+@[^\s@]+\.[^\s@]+/.test(text)) return problem(400, "email", "Remove the email address from your message. The journal keeps none.", cookies);
  if (report && !REPORT_ID.test(report)) return problem(400, "report", "A report number looks like OSCR-CR-2027-0001. Leave it empty if there is none.", cookies);
  if (!w) {
    if (request.headers.get("Origin") !== new URL(request.url).origin) return problem(403, "origin", "Send the message from the journals' own contact page.");
    if (!(await turnstileOk(env, body?.turnstile, request.headers.get("CF-Connecting-IP") ?? ""))) {
      return problem(403, "human_check", env.TURNSTILE_SECRET_KEY ? "The check that you are a person did not pass. Try again." : "Sign in with ORCID to write to the editors.");
    }
    const n = await db.prepare("SELECT COUNT(*) AS n FROM messages WHERE person_id IS NULL AND created_at > ?").bind(t - DAY).first<{ n: number }>();
    if ((n?.n ?? 0) >= PER_VISITORS) return problem(429, "busy", "The editors have received many messages today. Sign in with ORCID, or try again tomorrow.");
  } else {
    const n = await db.prepare("SELECT COUNT(*) AS n FROM messages WHERE person_id = ? AND created_at > ?").bind(w.person.id, t - DAY).first<{ n: number }>();
    if ((n?.n ?? 0) >= PER_PERSON) return problem(429, "limit", "You have sent 5 messages today. Try again tomorrow.", cookies);
  }
  await db.batch([
    db.prepare("DELETE FROM messages WHERE status = 'closed' AND closed_at < ?").bind(t - KEEP),
    db.prepare("INSERT INTO messages (person_id, topic, report_id, text, created_at) VALUES (?, ?, ?, ?, ?)").bind(w ? w.person.id : null, topic, report, text, t),
  ]);
  return json({ ok: true, answer_in_account: !!w }, 200, cookies);
}

export async function myMessages(w: Who): Promise<Response> {
  const rows = await w.db
    .prepare("SELECT id, topic, report_id, text, answer, status, created_at, closed_at FROM messages WHERE person_id = ? ORDER BY id DESC LIMIT 50")
    .bind(w.person.id)
    .all();
  return json({ messages: rows.results }, 200, w.cookies);
}

export async function editorMessages(w: Who, request: Request, path: string, t: number): Promise<Response> {
  if (!w.editor) return problem(403, "not_editor", "Only an editor may do this.", w.cookies);
  if (path === "/api/editor/messages" && request.method === "GET") {
    const rows = await w.db
      .prepare(
        "SELECT m.id, m.topic, m.report_id, m.text, m.answer, m.status, m.created_at, m.closed_at, p.orcid, p.display_name AS name FROM messages m " +
          "LEFT JOIN people p ON p.id = m.person_id ORDER BY m.status = 'closed', m.id DESC LIMIT 200",
      )
      .all();
    return json({ messages: rows.results }, 200, w.cookies);
  }
  if (path === "/api/editor/message" && request.method === "POST") {
    const body = await readJson(request, 16384);
    const id = Number(body?.id);
    const answer = typeof body?.answer === "string" ? body.answer.trim() : "";
    if (!Number.isInteger(id) || answer.length > 4000) return problem(400, "bad_request", "A message and an answer of at most 4,000 characters.", w.cookies);
    const close = body?.close === true;
    const r = await w.db
      .prepare("UPDATE messages SET answer = ?, status = ?, closed_at = ? WHERE id = ?")
      .bind(answer, close ? "closed" : "open", close ? t : null, id)
      .run();
    if (!r.meta.changes) return problem(404, "not_found", "No such message.", w.cookies);
    return json({ ok: true }, 200, w.cookies);
  }
  return problem(404, "not_found", "No such route.", w.cookies);
}
