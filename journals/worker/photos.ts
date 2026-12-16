// The photos of the people who review (the public site's plan, phase 5; the owner's decision of 2026-12-15):
// a person adds their own photo, by consent; an editor approves it before it is shown on the reviewers' page;
// the person deletes it whenever they want, at once. Without a photo, the page shows the person's initials.
//
//   GET  /api/my/photo              signed in: where my photo stands (none, pending, approved, refused)
//   POST /api/my/photo              signed in, a reviewer, an alumnus or an editor: the picture as the body
//                                   (JPEG, PNG or WebP, at most 300 KB); a new one waits for an editor again
//   POST /api/my/photo/remove       signed in: my photo deleted, the picture and its row
//   GET  /api/editor/photos         an editor: the photos waiting
//   GET  /api/editor/photo/<orcid>  an editor: one waiting picture, to look at it
//   POST /api/editor/photo          an editor: {orcid, decision: "approve" | "refuse"}
//   GET  /photos/<orcid>            anyone: an approved photo of a person listed on the reviewers' page
//
// Zero cost: one KV write a photo (KV free plan: 1,000 writes a day), one D1 row a person.

import { readJson } from "../../website/worker/account/guard.ts";
import { json, problem } from "../../website/worker/account/http.ts";
import type { Who } from "./auth.ts";
import type { JournalsEnv } from "./env.ts";

export const MAX_PHOTO = 300 * 1024;
const TYPES = ["image/jpeg", "image/png", "image/webp"];
const ORCID = /^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$/;
const key = (personId: string) => `photo/${personId}`;
const MAGIC: Record<string, (b: Uint8Array) => boolean> = {
  "image/jpeg": (b) => b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff,
  "image/png": (b) => b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47,
  "image/webp": (b) => b[0] === 0x52 && b[1] === 0x49 && b[2] === 0x46 && b[3] === 0x46 && b[8] === 0x57 && b[9] === 0x45 && b[10] === 0x42 && b[11] === 0x50,
};

export async function myPhoto(w: Who): Promise<Response> {
  const row = await w.db.prepare("SELECT status, uploaded_at, decided_at FROM photos WHERE person_id = ?").bind(w.person.id).first();
  return json({ photo: row ?? null, may: w.editor || w.person.role === "reviewer" || w.person.role === "alumni" }, 200, w.cookies);
}

export async function uploadPhoto(w: Who, env: JournalsEnv, request: Request, t: number): Promise<Response> {
  if (!env.FILES) return problem(503, "no_files", "The journals do not keep files yet.", w.cookies);
  if (!(w.editor || w.person.role === "reviewer" || w.person.role === "alumni")) return problem(403, "not_reviewer", "Reviewers, alumni and editors add a photo.", w.cookies);
  const type = (request.headers.get("Content-Type") ?? "").split(";")[0].trim();
  if (!TYPES.includes(type)) return problem(415, "type", "Send a JPEG, PNG or WebP picture.", w.cookies);
  if (Number(request.headers.get("Content-Length") ?? 0) > MAX_PHOTO) return problem(413, "too_big", "The picture is over 300 KB.", w.cookies);
  const data = new Uint8Array(await request.arrayBuffer());
  if (data.byteLength > MAX_PHOTO) return problem(413, "too_big", "The picture is over 300 KB.", w.cookies);
  if (data.byteLength < 16 || !MAGIC[type](data)) return problem(400, "not_this_type", "This file is not the picture its type says.", w.cookies);
  const prior = await w.db.prepare("SELECT uploaded_at FROM photos WHERE person_id = ?").bind(w.person.id).first<{ uploaded_at: number }>();
  if (prior && t - prior.uploaded_at < 600) return problem(429, "too_soon", "Wait ten minutes before sending another photo.", w.cookies);
  await env.FILES.put(key(w.person.id), data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength) as ArrayBuffer);
  await w.db
    .prepare("INSERT INTO photos (person_id, mime, bytes, status, uploaded_at) VALUES (?, ?, ?, 'pending', ?) ON CONFLICT (person_id) DO UPDATE SET mime = excluded.mime, bytes = excluded.bytes, status = 'pending', uploaded_at = excluded.uploaded_at, decided_at = NULL")
    .bind(w.person.id, type, data.byteLength, t)
    .run();
  return json({ ok: true, status: "pending" }, 200, w.cookies);
}

export async function removePhoto(w: Who, env: JournalsEnv): Promise<Response> {
  await w.db.prepare("DELETE FROM photos WHERE person_id = ?").bind(w.person.id).run();
  if (env.FILES) await env.FILES.delete(key(w.person.id));
  return json({ ok: true }, 200, w.cookies);
}

export async function editorPhotos(w: Who, env: JournalsEnv, request: Request, path: string, t: number): Promise<Response> {
  if (!w.editor) return problem(403, "not_editor", "Only an editor may do this.", w.cookies);
  const get = request.method === "GET";
  if (path === "/api/editor/photos" && get) {
    const rows = await w.db
      .prepare("SELECT p.orcid, p.display_name AS name, ph.uploaded_at, ph.bytes FROM photos ph JOIN people p ON p.id = ph.person_id WHERE ph.status = 'pending' ORDER BY ph.uploaded_at LIMIT 100")
      .all();
    return json({ photos: rows.results }, 200, w.cookies);
  }
  const one = /^\/api\/editor\/photo\/(\d{4}-\d{4}-\d{4}-\d{3}[\dX])$/.exec(path);
  if (one && get) {
    const row = await w.db.prepare("SELECT ph.mime, p.id FROM photos ph JOIN people p ON p.id = ph.person_id WHERE p.orcid = ?").bind(one[1]).first<{ mime: string; id: string }>();
    const data = row && env.FILES ? await env.FILES.get(key(row.id), "arrayBuffer") : null;
    if (!row || !data) return problem(404, "not_found", "No such photo.", w.cookies);
    return new Response(data, { headers: { "Content-Type": row.mime, "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff" } });
  }
  if (path === "/api/editor/photo" && !get) {
    const body = await readJson(request, 1024);
    const orcid = typeof body?.orcid === "string" ? body.orcid : "";
    const decision = body?.decision === "approve" ? "approved" : body?.decision === "refuse" ? "refused" : "";
    if (!ORCID.test(orcid) || !decision) return problem(400, "bad_request", "An ORCID iD and a decision, approve or refuse.", w.cookies);
    const r = await w.db
      .prepare("UPDATE photos SET status = ?, decided_at = ? WHERE person_id = (SELECT id FROM people WHERE orcid = ?)")
      .bind(decision, t, orcid)
      .run();
    if (!r.meta.changes) return problem(404, "not_found", "No such photo.", w.cookies);
    if (decision === "refused" && env.FILES) {
      const p = await w.db.prepare("SELECT id FROM people WHERE orcid = ?").bind(orcid).first<{ id: string }>();
      if (p) await env.FILES.delete(key(p.id));
    }
    return json({ ok: true, status: decision }, 200, w.cookies);
  }
  return problem(404, "not_found", "No such route.", w.cookies);
}

/** An approved photo of a person listed on the reviewers' page. */
export async function publicPhoto(env: JournalsEnv, orcid: string): Promise<Response> {
  const none = () => new Response("No such photo.", { status: 404, headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "public, max-age=300" } });
  if (!ORCID.test(orcid) || !env.JOURNALS || !env.FILES) return none();
  const row = await env.JOURNALS
    .prepare("SELECT ph.mime, p.id FROM photos ph JOIN people p ON p.id = ph.person_id WHERE p.orcid = ? AND ph.status = 'approved' AND p.public = 1")
    .bind(orcid)
    .first<{ mime: string; id: string }>();
  const data = row ? await env.FILES.get(key(row.id), "arrayBuffer") : null;
  if (!row || !data) return none();
  return new Response(data, { headers: { "Content-Type": row.mime, "Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff" } });
}
