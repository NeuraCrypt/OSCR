// Sign-in with ORCID only (OpenID Connect, scope openid: no email address is asked for, read or kept),
// sessions, and who is asking. The registry's own modules do the work (website/worker/account/: the
// state cookie, PKCE, the ID token's verification, the session's id kept only as its SHA-256); this
// file binds them to the journals' database and its `people`.
//
//   GET  /api/auth/orcid/start?return=/account.html   302 to ORCID
//   GET  /api/auth/orcid/callback                     302 back to the page
//   GET  /api/me                                      the person, or {signed_in: false}
//   POST /api/signout

import { randomToken, sameText } from "../../website/worker/account/crypto.ts";
import { trainingDone, TRAINING_REVIEWS } from "./editor.ts";
import { beginFlow, callbackUrl, FLOW_COOKIE, openFlow } from "../../website/worker/account/flow.ts";
import { clearCookie, json, problem, readCookie, redirect, withQuery } from "../../website/worker/account/http.ts";
import { exchange, identify, orcidId, provider, type Provider } from "../../website/worker/account/providers.ts";
import {
  agentHint,
  closeSession,
  csrfToken,
  csrfValid,
  loadSession,
  openSession,
  SESSION_COOKIE,
  sessionCookie,
  sessionHash,
  sessionValue,
  touchSession,
  type Session,
} from "../../website/worker/account/session.ts";
import type { AccountEnv } from "../../website/worker/account/types.ts";
import type { D1Database, JournalsEnv } from "./env.ts";

export interface Person {
  id: string;
  orcid: string;
  display_name: string;
  role: "none" | "candidate" | "reviewer" | "alumni";
  cohort: string | null;
  term_ends: number | null;
  public: number;
  created_at: number;
}

export type Ready = JournalsEnv & { JOURNALS: D1Database; SESSION_KEY: string };
export const ready = (env: JournalsEnv): env is Ready =>
  !!env.JOURNALS && typeof env.SESSION_KEY === "string" && env.SESSION_KEY.length >= 32;

/** The editors, named by the environment (EDITOR_ORCIDS), never by a row. */
export function isEditor(env: JournalsEnv, orcid: string): boolean {
  return (env.EDITOR_ORCIDS ?? "").split(/[\s,]+/).map(orcidId).filter(Boolean).includes(orcid);
}

const orcidOf = (env: JournalsEnv): Provider | null => provider(env as AccountEnv, "orcid");

/** A path of this site to come back to after a sign-in: one of its pages, never another site. */
export function back(value: string | null): string {
  if (!value || value.length > 200) return "/account.html";
  return /^\/[A-Za-z0-9._~\-/]*(\?[A-Za-z0-9._~\-%=&]*)?$/.test(value) && !value.startsWith("//") && !value.startsWith("/api/")
    ? value
    : "/account.html";
}

export async function start(request: Request, env: JournalsEnv, url: URL, t: number): Promise<Response> {
  const to = back(url.searchParams.get("return"));
  const p = orcidOf(env);
  if (!ready(env) || !p) return redirect(withQuery(to, { error: "unavailable" }));
  const { location, cookie } = await beginFlow(env.SESSION_KEY, p, { origin: url.origin, intent: "signin", sid: "", repo: "", back: to, now: t });
  return redirect(location, [cookie]);
}

export async function callback(request: Request, env: JournalsEnv, url: URL, t: number): Promise<Response> {
  const clear = clearCookie(FLOW_COOKIE);
  const p = orcidOf(env);
  if (!ready(env) || !p) return redirect(withQuery("/account.html", { error: "unavailable" }), [clear]);
  const flow = await openFlow(env.SESSION_KEY, readCookie(request, FLOW_COOKIE), t);
  const to = flow?.rt ?? "/account.html";
  const fail = (code: string) => redirect(withQuery(to, { error: code }), [clear]);
  if (!flow || flow.p !== "orcid" || !sameText(url.searchParams.get("state") ?? "", flow.st)) return fail("expired");
  if (url.searchParams.get("error")) return fail("denied");
  const code = url.searchParams.get("code") ?? "";
  if (!code || code.length > 2048) return fail("provider_error");
  let orcid: string, name: string;
  try {
    const tokens = await exchange(p, { code, redirectUri: callbackUrl(url.origin, "orcid"), verifier: flow.cv });
    const who = await identify(p, tokens, flow.n, t);
    orcid = who.subject;
    name = who.name;
  } catch (e) {
    console.warn(`journals: sign-in refused: ${String((e as Error)?.message ?? e).slice(0, 200)}`);
    return fail("provider_error");
  }
  const db = env.JOURNALS;
  // One row a person, created at the first sign-in; the name follows ORCID's.
  await db
    .prepare(
      "INSERT INTO people (id, orcid, display_name, created_at) VALUES (?, ?, ?, ?) " +
        "ON CONFLICT (orcid) DO UPDATE SET display_name = excluded.display_name WHERE excluded.display_name != ''",
    )
    .bind(randomToken(16), orcid, name, t)
    .run();
  const person = await db.prepare("SELECT id FROM people WHERE orcid = ?").bind(orcid).first<{ id: string }>();
  if (!person) return fail("unavailable");
  const value = sessionValue(request);
  const replacing = value ? await sessionHash(value) : null;
  const session = await openSession(db, person.id, t, agentHint(request.headers.get("User-Agent")), replacing);
  return redirect(withQuery(to, { signed_in: "orcid" }), [clear, sessionCookie(session)]);
}

export interface Who {
  db: D1Database;
  key: string;
  session: Session;
  person: Person;
  editor: boolean;
  /** Whether an ORCID iD is an editor's (EDITOR_ORCIDS): an editor reviews without a reviewer's term or
   *  training, since the editors set the standard the training teaches. */
  isEditor: (orcid: string) => boolean;
  cookies: string[];
}

/** The signed-in person behind a request. A POST must come from the journals' own pages (Origin, and
 *  Sec-Fetch-Site when the browser sends it) and carry the session's CSRF token. */
export async function signedIn(request: Request, env: JournalsEnv, t: number, post: boolean): Promise<Who | Response> {
  if (!ready(env)) return problem(503, "not_configured", "The journals are not set up yet.");
  if (post) {
    const site = request.headers.get("Sec-Fetch-Site");
    if (request.headers.get("Origin") !== new URL(request.url).origin || (site !== null && site !== "same-origin")) {
      return problem(403, "bad_origin", "This request did not come from the journals' own pages.");
    }
  }
  const db = env.JOURNALS;
  const value = sessionValue(request);
  const session = value ? await loadSession(db, await sessionHash(value), t) : null;
  const person = session ? await db.prepare("SELECT * FROM people WHERE id = ?").bind(session.userId).first<Person>() : null;
  if (!value || !session || !person) {
    const stale = readCookie(request, SESSION_COOKIE) !== null ? [clearCookie(SESSION_COOKIE)] : [];
    return problem(401, "signed_out", "You are not signed in.", stale);
  }
  if (post && !(await csrfValid(env.SESSION_KEY, session.idHash, request.headers.get("X-CSRF-Token") ?? ""))) {
    return problem(403, "bad_csrf", "This page is out of date: reload it, then try again.");
  }
  const slid = await touchSession(db, session, value, t);
  return { db, key: env.SESSION_KEY, session, person, editor: isEditor(env, person.orcid), isEditor: (o) => isEditor(env, o), cookies: slid ? [slid] : [] };
}

export async function me(request: Request, env: JournalsEnv, t: number): Promise<Response> {
  if (!ready(env) || !orcidOf(env)) return json({ signed_in: false, available: false });
  const w = await signedIn(request, env, t, false);
  if (w instanceof Response) return w.status === 401 ? json({ signed_in: false, available: true }, 200) : w;
  const p = w.person;
  const application = await w.db.prepare("SELECT status, submitted_at, decided_at FROM applications WHERE person_id = ?").bind(p.id).first();
  const cohort = p.cohort ? await w.db.prepare("SELECT name FROM cohorts WHERE id = ?").bind(p.cohort).first<{ name: string }>() : null;
  const training = await trainingDone(w, p.id);
  return json(
    {
      signed_in: true,
      available: true,
      person: { orcid: p.orcid, name: p.display_name, role: p.role, cohort: p.cohort, cohort_name: cohort?.name ?? null, term_ends: p.term_ends, public: !!p.public },
      // Real reviews come after TRAINING_REVIEWS finished training reviews; an editor needs none.
      training: { done: training, needed: w.editor ? 0 : TRAINING_REVIEWS },
      editor: w.editor,
      application,
      csrf: await csrfToken(w.key, w.session.idHash),
    },
    200,
    w.cookies,
  );
}

export async function signout(request: Request, env: JournalsEnv, t: number): Promise<Response> {
  const w = await signedIn(request, env, t, true);
  if (w instanceof Response) return w;
  await closeSession(w.db, w.session.idHash);
  return json({ signed_in: false }, 200, [clearCookie(SESSION_COOKIE)]);
}
