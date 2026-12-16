// One figure of the reviewed paper on its report (rule J-7; the owner's decision of 2026-12-15): only when the
// paper is under CC BY or CC0. A licence with NoDerivatives, NonCommercial or ShareAlike is refused, since the
// figure is resized and shown on a CC BY site. The Mac fetches the figure from the paper's open-access copy,
// resizes it and sends it here (`oscr journals figures`, oscr/journalsfigure.py); the picture waits in Workers
// KV (FILES, key "fig/<report>"), its credit line and licence in D1 (table figures, migration 0004).
//
//   POST /api/mac/figure          Authorization: Bearer <token>   {report, mime, data (base64), width, height,
//                                 alt, label, credit, licence, source_url}   one figure a report, never replaced
//   POST /api/mac/figure/remove   Authorization: Bearer <token>   {report}   the picture and its row deleted
//   GET  /figures/<report>        the picture, cached a day; its credit line is on the report
//
// Zero cost: one KV write and one D1 row a report (KV free plan: 1,000 writes a day; 1 GB in all).

import { readJson } from "../../website/worker/account/guard.ts";
import { json, problem } from "../../website/worker/account/http.ts";
import type { D1Database, JournalsEnv } from "./env.ts";
import { fromMac, notMac } from "./macauth.ts";

export const MAX_FIGURE = 700 * 1024;
export const FIGURE_LICENCES = ["cc-by", "cc0"] as const;
const REPORT_ID = /^OSCR-CR-\d{4}-\d{4}$/;
const MAGIC: Record<string, (b: Uint8Array) => boolean> = {
  "image/jpeg": (b) => b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff,
  "image/png": (b) => b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47,
  "image/webp": (b) => b[0] === 0x52 && b[1] === 0x49 && b[2] === 0x46 && b[3] === 0x46 && b[8] === 0x57 && b[9] === 0x45 && b[10] === 0x42 && b[11] === 0x50,
};
const figKey = (id: string) => `fig/${id}`;

export type FigureMeta = { url: string; width: number; height: number; alt: string; label: string; credit: string; licence: string; source_url: string };

/** A licence the figure may be shown under: CC BY (any version) or CC0, never with ND, NC or SA. */
export function figureLicence(text: unknown): "cc-by" | "cc0" | null {
  if (typeof text !== "string") return null;
  const t = text.toLowerCase().replace(/creative commons attribution/g, "cc by").replace(/[_\s]+/g, "-");
  if (/\b(nd|nc|sa)\b|noderiv|noncommercial|non-commercial|sharealike|share-alike/.test(t)) return null;
  if (/\bcc0\b|publicdomain\/zero|public-domain-dedication/.test(t)) return "cc0";
  if (/\bcc-?by\b|licenses\/by\//.test(t)) return "cc-by";
  return null;
}

function fromBase64(s: string): Uint8Array | null {
  try {
    const bin = atob(s);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  } catch {
    return null;
  }
}

const text = (v: unknown, min: number, max: number): string | null => {
  const s = typeof v === "string" ? v.replace(/\s+/g, " ").trim() : "";
  return s.length >= min && s.length <= max && !/[\w.+-]+@[\w-]+\.[\w.]+/.test(s) ? s : null;
};

export async function macFigure(request: Request, env: JournalsEnv, t: number): Promise<Response> {
  if (!(await fromMac(request, env))) return notMac();
  if (!env.FILES) return problem(503, "no_files", "The journals do not keep files yet.");
  const body = await readJson(request, Math.ceil(MAX_FIGURE * 1.4) + 8192);
  if (!body) return problem(400, "bad_request", "A JSON body, the picture in base64 under 700 KB.");
  const id = typeof body.report === "string" ? body.report : "";
  if (!REPORT_ID.test(id)) return problem(400, "report", "A report number, like OSCR-CR-2027-0001.");
  const report = await env.JOURNALS!.prepare("SELECT body FROM reports WHERE id = ?").bind(id).first<{ body: string }>();
  if (!report) return problem(404, "not_found", "No such report.");
  const licence = figureLicence(body.licence);
  if (!licence) return problem(400, "licence", "Only a figure under CC BY or CC0 is shown (never ND, NC or SA).");
  const paperLicence = (JSON.parse(report.body) as { paper?: { licence?: string } }).paper?.licence ?? "";
  if (figureLicence(paperLicence) === null) return problem(400, "licence", "The report says the paper is not under CC BY or CC0.");
  const mime = typeof body.mime === "string" ? body.mime : "";
  const data = typeof body.data === "string" ? fromBase64(body.data) : null;
  if (!MAGIC[mime] || !data || data.length < 16 || data.length > MAX_FIGURE || !MAGIC[mime](data)) {
    return problem(400, "image", "A JPEG, PNG or WebP picture of at most 700 KB, its type given right.");
  }
  const width = Number(body.width), height = Number(body.height);
  if (![width, height].every((n) => Number.isInteger(n) && n >= 16 && n <= 2400)) return problem(400, "size", "Width and height between 16 and 2400 pixels.");
  const alt = text(body.alt, 10, 600), credit = text(body.credit, 10, 600), label = text(body.label ?? "", 0, 60) ?? "";
  const source = typeof body.source_url === "string" && /^https:\/\/\S{6,390}$/.test(body.source_url) ? body.source_url : null;
  if (!alt || !credit || !source) return problem(400, "credit", "A text alternative and a credit line (10 to 600 characters, no address), and the https address it came from.");
  const already = await env.JOURNALS!.prepare("SELECT 1 AS x FROM figures WHERE report_id = ?").bind(id).first();
  if (already) return problem(409, "already", "This report already has its figure.");
  await env.FILES.put(figKey(id), data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength) as ArrayBuffer);
  await env.JOURNALS!
    .prepare("INSERT INTO figures (report_id, mime, bytes, width, height, alt, label, credit, licence, source_url, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
    .bind(id, mime, data.length, width, height, alt, label, credit, licence, source, t)
    .run();
  return json({ ok: true, report: id, url: `/figures/${id}` });
}

export async function macFigureRemove(request: Request, env: JournalsEnv): Promise<Response> {
  if (!(await fromMac(request, env))) return notMac();
  const body = await readJson(request, 1024);
  const id = typeof body?.report === "string" ? body.report : "";
  if (!REPORT_ID.test(id)) return problem(400, "report", "A report number, like OSCR-CR-2027-0001.");
  const r = await env.JOURNALS!.prepare("DELETE FROM figures WHERE report_id = ?").bind(id).run();
  if (env.FILES) await env.FILES.delete(figKey(id));
  return json({ ok: true, report: id, removed: r.meta.changes > 0 });
}

/** The figure's public facts for a report's page, or null. */
export async function figureOf(db: D1Database, id: string): Promise<FigureMeta | null> {
  const row = await db
    .prepare("SELECT width, height, alt, label, credit, licence, source_url FROM figures WHERE report_id = ?")
    .bind(id)
    .first<Omit<FigureMeta, "url">>();
  return row ? { url: `/figures/${id}`, ...row } : null;
}

export async function servedFigure(env: JournalsEnv, id: string): Promise<Response> {
  const none = () => new Response("No such figure.", { status: 404, headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "public, max-age=300" } });
  if (!REPORT_ID.test(id) || !env.FILES || !env.JOURNALS) return none();
  const row = await env.JOURNALS.prepare("SELECT mime FROM figures WHERE report_id = ?").bind(id).first<{ mime: string }>();
  const data = row ? await env.FILES.get(figKey(id), "arrayBuffer") : null;
  if (!row || !data) return none();
  return new Response(data, { headers: { "Content-Type": row.mime, "Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff" } });
}
