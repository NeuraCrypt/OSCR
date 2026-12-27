// OSCR Journals' Worker: its own application on its own subdomain, with its own database (oscr_journals)
// and its own pages (journals/ui/dist, the Worker's assets). The registry's site and its nightly are never
// touched. Every /api/ route is here; every other path is a built page.
//
// Zero cost: Cloudflare Workers and D1 free plans. Each review writes a few dozen rows in all (one a
// question, one a flag, one at the end); the public pages and reports are cached.

import { json, problem, readCookie } from "../../website/worker/account/http.ts";
import { SESSION_COOKIE } from "../../website/worker/account/session.ts";
import config from "../ui/config.json" with { type: "json" };
import { nextReview } from "./pool.ts";
import { callback, me, ready, signedIn, signout, start } from "./auth.ts";
import { editor } from "./editor.ts";
import { now, type JournalsEnv } from "./env.ts";
import { applyGet, applyPost, applyWithdraw, authorDossiers, authorGet, authorReply } from "./people.ts";
import { macDossier, macZenodo } from "./mac.ts";
import { macFigure, macFigureRemove, servedFigure } from "./figures.ts";
import { reportMapResponse } from "./map.ts";
import { create as submitCreate, info as submitInfo, macClose, macFile, macList, mine as mySubmissions, upload as submitUpload } from "./submit.ts";
import { allReports, badge, feed, report, reportByDoi, reports, sitemap, stats, team } from "./public.ts";
import { oldReportAddress, reportPage } from "./reportpage.ts";
import { editorPhotos, myPhoto, publicPhoto, removePhoto, uploadPhoto } from "./photos.ts";
import { contactInfo, contactPost, editorMessages, myMessages } from "./contact.ts";
import { getReview, myReviews, reviewPost } from "./review.ts";

/** The journals' name, written once (journals/ui/config.json, rule J-1). */
export const NAME: string = config.name;

/** Security headers on every page and answer that does not set its own. */
const SECURE: Record<string, string> = {
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
  "Strict-Transport-Security": "max-age=31536000",
  "Content-Security-Policy":
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self' https://orcid.org https://sandbox.orcid.org",
};

function secured(res: Response): Response {
  const out = new Response(res.body, res);
  for (const [k, v] of Object.entries(SECURE)) if (!out.headers.has(k)) out.headers.set(k, v);
  return out;
}

export default {
  async fetch(request: Request, env: JournalsEnv): Promise<Response> {
    try {
      return secured(await route(request, env));
    } catch (err) {
      const message = String((err as Error)?.message ?? err);
      console.error(`journals: ${message.slice(0, 300)}`);
      const quota = /D1/.test(message) && /exceeded|limit/i.test(message);
      return secured(quota ? problem(503, "quota", "The journals have used their daily quota. Please try again tomorrow.") : problem(500, "error", "Something went wrong. Please try again later."));
    }
  },
};

export async function route(request: Request, env: JournalsEnv): Promise<Response> {
  const url = new URL(request.url);
  const path = url.pathname.replace(/\/+$/, "") || "/";
  const t = now();
  const get = request.method === "GET" || request.method === "HEAD";

  const b = /^\/badge\/(OSCR-CR-\d{4}-\d{4})\.svg$/.exec(path);
  if (b) return ready(env) ? badge(env.JOURNALS, b[1], NAME) : problem(503, "not_configured", "The journals are not set up yet.");
  if (path === "/feed.xml" && get) return ready(env) ? feed(env.JOURNALS, url.origin, NAME) : problem(503, "not_configured", "The journals are not set up yet.");
  const m = /^\/reports\/(OSCR-CR-\d{4}-\d{4})\/map\.svg$/.exec(path);
  if (m && get) return ready(env) ? reportMapResponse(env.JOURNALS!, m[1]) : problem(503, "not_configured", "The journals are not set up yet.");
  const rp = /^\/reports\/(OSCR-CR-\d{4}-\d{4})$/.exec(path);
  if (rp && get) {
    if (!url.pathname.endsWith("/")) return new Response(null, { status: 301, headers: { Location: `/reports/${rp[1]}/` } });
    return ready(env) ? reportPage(env, request, rp[1]) : problem(503, "not_configured", "The journals are not set up yet.");
  }
  if (path === "/report.html" && get) {
    const moved = oldReportAddress(url);
    if (moved) return moved;
  }
  if (path === "/sitemap.xml" && get && ready(env)) {
    const list = env.ASSETS ? await env.ASSETS.fetch(new Request(url.origin + "/site-pages.json")) : null;
    const pages = list && list.ok ? ((await list.json()) as string[]) : ["/"];
    return sitemap(env.JOURNALS!, url.origin, pages);
  }
  const ph = /^\/photos\/(\d{4}-\d{4}-\d{4}-\d{3}[\dX])$/.exec(path);
  if (ph && get) return publicPhoto(env, ph[1]);
  const fg = /^\/figures\/(OSCR-CR-\d{4}-\d{4})$/.exec(path);
  if (fg && get) return servedFigure(env, fg[1]);
  if (!path.startsWith("/api/")) return env.ASSETS ? env.ASSETS.fetch(request) : new Response("Not found", { status: 404 });

  if (path === "/api/auth/orcid/start" && get) return start(request, env, url, t);
  if (path === "/api/auth/orcid/callback" && get) return callback(request, env, url, t);
  if (path === "/api/me" && get) return me(request, env, t);
  if (path === "/api/signout" && request.method === "POST") return signout(request, env, t);

  if (!ready(env)) return problem(503, "not_configured", "The journals are not set up yet.");
  if (path === "/api/mac/zenodo" && request.method === "POST") return macZenodo(request, env);
  if (path === "/api/mac/dossier" && request.method === "POST") return macDossier(request, env, t);
  if (path === "/api/mac/figure" && request.method === "POST") return macFigure(request, env, t);
  if (path === "/api/mac/figure/remove" && request.method === "POST") return macFigureRemove(request, env);
  if (path === "/api/mac/submissions" && get) return macList(request, env);
  const macSub = /^\/api\/mac\/submission\/(\d+)\/(file|close)$/.exec(path);
  if (macSub && macSub[2] === "file" && get) return macFile(request, env, Number(macSub[1]), t);
  if (macSub && macSub[2] === "close" && request.method === "POST") return macClose(request, env, Number(macSub[1]), t);
  if (path === "/api/submit/info" && get) return submitInfo(env);
  if (get && path === "/api/reports") return reports(env.JOURNALS, url);
  if (get && path === "/api/reports/all") return allReports(env.JOURNALS);
  if (get && path === "/api/team") return team(env.JOURNALS, t);
  if (get && path === "/api/stats") return stats(env.JOURNALS, t);
  const byDoi = /^\/api\/reports\/by-doi\/(.+)$/.exec(path);
  if (get && byDoi) return reportByDoi(env.JOURNALS, decodeURIComponent(byDoi[1]));
  const one = /^\/api\/reports\/([^/]+)$/.exec(path);
  if (get && one) return report(env.JOURNALS, one[1]);

  if (get && path === "/api/contact/info") return contactInfo(env);
  if (path === "/api/contact" && request.method === "POST") {
    // Signed in (a session cookie): the person's own message, with the CSRF token. Otherwise Turnstile.
    // A stale session counts as signed out (Turnstile then); a bad Origin or CSRF token stops here.
    const who = readCookie(request, SESSION_COOKIE) !== null ? await signedIn(request, env, t, true) : null;
    if (who instanceof Response && who.status !== 401) return who;
    return contactPost(env, request, who instanceof Response ? null : who, t);
  }

  // Everything below needs a signed-in person; a POST also the journals' own Origin and the CSRF token.
  const w = await signedIn(request, env, t, !get);
  if (w instanceof Response) return w;
  if (path === "/api/editor/photos" || path.startsWith("/api/editor/photo")) return editorPhotos(w, env, request, path, t);
  if (path === "/api/editor/messages" || path === "/api/editor/message") return editorMessages(w, request, path, t);
  if (path === "/api/my/messages" && get) return myMessages(w);
  if (path.startsWith("/api/editor/")) return editor(w, env, request, path, t, NAME);
  if (path === "/api/my/photo") return get ? myPhoto(w) : uploadPhoto(w, env, request, t);
  if (path === "/api/my/photo/remove" && request.method === "POST") return removePhoto(w, env);
  if (path === "/api/submit" && request.method === "POST") return submitCreate(w, env, request, t);
  const subFile = /^\/api\/submit\/(\d+)\/file$/.exec(path);
  if (subFile && request.method === "POST") return submitUpload(w, env, request, Number(subFile[1]), t);
  if (path === "/api/my/submissions" && get) return mySubmissions(w);
  if (path === "/api/my/reviews" && get) return myReviews(w);
  if (path === "/api/my/next" && request.method === "POST") return nextReview(w, t);
  const rv = /^\/api\/review\/(\d+)(?:\/(open|answer|flag|finish|release))?$/.exec(path);
  if (rv) {
    if (!rv[2]) return get ? getReview(w, Number(rv[1])) : problem(405, "method_not_allowed", "Use GET.", w.cookies);
    return get ? problem(405, "method_not_allowed", "Use POST.", w.cookies) : reviewPost(w, request, Number(rv[1]), rv[2], t);
  }
  if (path === "/api/author/dossiers" && get) return authorDossiers(w);
  const au = /^\/api\/author\/(\d+)(\/reply)?$/.exec(path);
  if (au) {
    if (!au[2]) return get ? authorGet(w, Number(au[1])) : problem(405, "method_not_allowed", "Use GET.", w.cookies);
    return get ? problem(405, "method_not_allowed", "Use POST.", w.cookies) : authorReply(w, request, Number(au[1]), t);
  }
  if (path === "/api/apply") return get ? applyGet(w, env) : applyPost(w, env, request, t);
  if (path === "/api/apply/withdraw" && request.method === "POST") return applyWithdraw(w);
  return json({ error: { code: "not_found", message: "No such route." } }, 404, w.cookies);
}
