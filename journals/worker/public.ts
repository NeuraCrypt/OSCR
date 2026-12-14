// What anyone may read, without signing in: the published reports, their badge, and the people who review.
//
//   GET /api/reports?page=1                 the latest reports, 50 a page
//   GET /api/reports/<OSCR-CR-YYYY-NNNN>    one report, as it was frozen at publication
//   GET /api/reports/by-doi/<doi>           the report of a paper, by its DOI
//   GET /api/team                           reviewers in term and alumni who chose to be listed, by cohort
//   GET /badge/<OSCR-CR-YYYY-NNNN>.svg      the report's badge, for the repository's README

import type { D1Database } from "./env.ts";

const HEADERS = { "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Access-Control-Allow-Origin": "*" };

export function publicJson(body: unknown, status = 200, maxAge = 300): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...HEADERS, "Content-Type": "application/json; charset=utf-8", "Cache-Control": `public, max-age=${maxAge}` },
  });
}
const missing = (message: string) => publicJson({ error: { code: "not_found", message } }, 404, 60);
const REPORT_ID = /^OSCR-CR-\d{4}-\d{4}$/;

export async function reports(db: D1Database, url: URL): Promise<Response> {
  const page = Math.max(1, Math.min(1000, Number(url.searchParams.get("page")) || 1));
  const rows = await db
    .prepare(
      "SELECT id, doi, level, score, published_at, json_extract(body, '$.paper.title') AS title, json_extract(body, '$.paper.journal') AS journal, " +
        "json_extract(body, '$.summary') AS summary FROM reports ORDER BY published_at DESC LIMIT 50 OFFSET ?",
    )
    .bind((page - 1) * 50)
    .all();
  const total = await db.prepare("SELECT COUNT(*) AS n FROM reports").first<{ n: number }>();
  return publicJson({ page, total: total?.n ?? 0, reports: rows.results });
}

export async function report(db: D1Database, id: string): Promise<Response> {
  if (!REPORT_ID.test(id)) return missing("No such report.");
  const row = await db.prepare("SELECT body, zenodo_doi FROM reports WHERE id = ?").bind(id).first<{ body: string; zenodo_doi: string }>();
  if (!row) return missing("No such report.");
  return publicJson({ ...JSON.parse(row.body), zenodo_doi: row.zenodo_doi });
}

export async function reportByDoi(db: D1Database, doi: string): Promise<Response> {
  const row = await db.prepare("SELECT id FROM reports WHERE lower(doi) = lower(?) ORDER BY published_at DESC LIMIT 1").bind(doi).first<{ id: string }>();
  return row ? report(db, row.id) : missing("No report for this paper.");
}

export async function team(db: D1Database, t: number): Promise<Response> {
  const rows = await db
    .prepare(
      "SELECT p.display_name AS name, p.orcid, c.id AS cohort, c.name AS cohort_name, " +
        "CASE WHEN p.role = 'reviewer' AND p.term_ends >= ? THEN 'reviewer' ELSE 'alumni' END AS standing, " +
        "(SELECT COUNT(*) FROM reviews r WHERE r.person_id = p.id) AS reviews " +
        "FROM people p LEFT JOIN cohorts c ON c.id = p.cohort WHERE p.public = 1 AND p.role IN ('reviewer', 'alumni') ORDER BY c.opens_at, p.display_name",
    )
    .bind(t)
    .all();
  return publicJson({ people: rows.results });
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);

/** A flat badge: the journals' name on the left, the level and the score on the right. */
export function badgeSvg(name: string, right: string, colour: string): string {
  const w = (s: string) => Math.round(s.length * 6.6 + 12);
  const a = w(name), b = w(right);
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${a + b}" height="20" role="img" aria-label="${esc(name)}: ${esc(right)}">` +
    `<title>${esc(name)}: ${esc(right)}</title><rect width="${a}" height="20" fill="#073f8c"/><rect x="${a}" width="${b}" height="20" fill="${colour}"/>` +
    `<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11"><text x="6" y="14">${esc(name)}</text><text x="${a + 6}" y="14">${esc(right)}</text></g></svg>`;
}

export async function badge(db: D1Database, id: string, name: string): Promise<Response> {
  const row = REPORT_ID.test(id) ? await db.prepare("SELECT level, score FROM reports WHERE id = ?").bind(id).first<{ level: number; score: number | null }>() : null;
  const right = !row ? "no report" : row.level === 2 ? `code peer reviewed${row.score !== null ? ", " + row.score : ""}` : "machine-checked";
  const svg = badgeSvg(name, right, !row ? "#6b6b6b" : row.level === 2 ? "#1a7f37" : "#3d6fb4");
  return new Response(svg, { status: row ? 200 : 404, headers: { ...HEADERS, "Content-Type": "image/svg+xml; charset=utf-8", "Cache-Control": "public, max-age=3600" } });
}
