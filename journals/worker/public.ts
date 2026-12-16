// What anyone may read, without signing in: the published reports, their badge, and the people who review.
//
//   GET /api/reports?page=1                 the latest reports, 50 a page
//   GET /api/reports/<OSCR-CR-YYYY-NNNN>    one report, as it was frozen at publication, with its figure
//                                           (figures.ts) and the address of its map (map.ts)
//   GET /api/reports/by-doi/<doi>           the report of a paper, by its DOI
//   GET /api/team                           reviewers in term and alumni who chose to be listed, by cohort
//   GET /api/stats                          the public figures: reports, reviewers, cohorts, agreement
//   GET /feed.xml                           the latest reports, as an Atom feed
//   GET /badge/<OSCR-CR-YYYY-NNNN>.svg      the report's badge, for the repository's README

import type { D1Database } from "./env.ts";
import { figureOf } from "./figures.ts";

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
  const level = Number(url.searchParams.get("level"));
  const where = level === 1 || level === 2 ? `WHERE level = ${level} ` : "";
  const rows = await db
    .prepare(
      "SELECT id, doi, level, score, published_at, json_extract(body, '$.paper.title') AS title, json_extract(body, '$.paper.journal') AS journal, " +
        "json_extract(body, '$.summary') AS summary, EXISTS (SELECT 1 FROM figures f WHERE f.report_id = reports.id) AS figure FROM reports " + where + "ORDER BY published_at DESC LIMIT 50 OFFSET ?",
    )
    .bind((page - 1) * 50)
    .all();
  const total = await db.prepare("SELECT COUNT(*) AS n FROM reports " + where).first<{ n: number }>();
  return publicJson({ page, total: total?.n ?? 0, reports: rows.results });
}

export async function report(db: D1Database, id: string): Promise<Response> {
  if (!REPORT_ID.test(id)) return missing("No such report.");
  const row = await db.prepare("SELECT body, zenodo_doi FROM reports WHERE id = ?").bind(id).first<{ body: string; zenodo_doi: string }>();
  if (!row) return missing("No such report.");
  return publicJson({ ...JSON.parse(row.body), zenodo_doi: row.zenodo_doi, figure: await figureOf(db, id), map: `/reports/${id}/map.svg` });
}

/** Every report in short (the archive, the collections and the search of the site read it in the browser).
 *  One row read a report; cached 5 minutes. */
export async function allReports(db: D1Database): Promise<Response> {
  const rows = await db
    .prepare(
      "SELECT id, doi, level, score, published_at, json_extract(body, '$.paper.title') AS title, json_extract(body, '$.paper.journal') AS journal, " +
        "substr(json_extract(body, '$.summary'), 1, 400) AS summary FROM reports ORDER BY published_at DESC LIMIT 5000",
    )
    .all();
  return publicJson({ reports: rows.results });
}

/** The sitemap: the site's fixed pages (listed by the build in site-pages.json) and every report's page. */
export async function sitemap(db: D1Database, origin: string, pages: string[]): Promise<Response> {
  const rows = await db.prepare("SELECT id, published_at FROM reports ORDER BY published_at DESC LIMIT 45000").all<{ id: string; published_at: number }>();
  const url = (loc: string, t?: number) => `<url><loc>${xml(origin + loc)}</loc>${t ? `<lastmod>${new Date(t * 1000).toISOString().slice(0, 10)}</lastmod>` : ""}</url>`;
  const body = pages.map((p) => url(p)).join("") + rows.results.map((r) => url(`/reports/${r.id}/`, r.published_at)).join("");
  return new Response(`<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${body}</urlset>`, {
    headers: { ...HEADERS, "Content-Type": "application/xml; charset=utf-8", "Cache-Control": "public, max-age=3600" },
  });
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
        "(SELECT COUNT(*) FROM reviews r WHERE r.person_id = p.id) AS reviews, " +
        "EXISTS (SELECT 1 FROM photos ph WHERE ph.person_id = p.id AND ph.status = 'approved') AS photo " +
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

/** The public figures, every one counted from the rows (nothing typed by hand). */
export async function stats(db: D1Database, t: number): Promise<Response> {
  const [reports, people, reviews, cohorts] = await db.batch([
    db.prepare("SELECT COUNT(*) AS n, SUM(level = 2) AS level2, ROUND(AVG(CASE WHEN level = 2 THEN score END)) AS score, " +
      "ROUND(AVG(CASE WHEN level = 2 THEN json_extract(body, '$.agreement') END)) AS agreement FROM reports"),
    db.prepare("SELECT SUM(role = 'reviewer' AND term_ends >= ?) AS reviewers, SUM(role = 'alumni' OR (role = 'reviewer' AND term_ends < ?)) AS alumni FROM people").bind(t, t),
    db.prepare("SELECT COUNT(*) AS n FROM reviews r JOIN assignments a ON a.dossier_id = r.dossier_id AND a.person_id = r.person_id WHERE a.training = 0"),
    db.prepare("SELECT COUNT(*) AS n FROM cohorts"),
  ]);
  const r = reports.results[0] as { n: number; level2: number | null; score: number | null; agreement: number | null };
  const p = people.results[0] as { reviewers: number | null; alumni: number | null };
  return publicJson({
    reports: r.n, level2: r.level2 ?? 0, level1: r.n - (r.level2 ?? 0), mean_score: r.score, mean_agreement: r.agreement,
    reviewers: p.reviewers ?? 0, alumni: p.alumni ?? 0, reviews: (reviews.results[0] as { n: number }).n, cohorts: (cohorts.results[0] as { n: number }).n,
  });
}

const xml = (s: string) => esc(s);

/** The latest 50 reports, as an Atom feed (RFC 4287), for readers and aggregators. */
export async function feed(db: D1Database, origin: string, name: string): Promise<Response> {
  const rows = (await db
    .prepare("SELECT id, level, published_at, json_extract(body, '$.paper.title') AS title, json_extract(body, '$.paper.doi') AS doi, json_extract(body, '$.summary') AS summary FROM reports ORDER BY published_at DESC LIMIT 50")
    .all<{ id: string; level: number; published_at: number; title: string; doi: string; summary: string }>()).results;
  const iso = (t: number) => new Date(t * 1000).toISOString();
  const updated = rows.length ? iso(rows[0].published_at) : "2026-12-14T00:00:00.000Z";
  const entries = rows.map((r) => `<entry><id>${xml(origin)}/reports/${r.id}/</id><title>${xml(`Report ${r.id}: ${r.title || r.doi}`)}</title>` +
    `<link href="${xml(origin)}/reports/${r.id}/"/><updated>${iso(r.published_at)}</updated>` +
    `<summary>${xml(`${r.level === 2 ? "Code peer reviewed" : "Machine-checked"}. Paper doi:${r.doi}. ${r.summary ?? ""}`.slice(0, 1000))}</summary></entry>`).join("");
  const body = `<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><id>${xml(origin)}/feed.xml</id>` +
    `<title>${xml(name)}: code review reports</title><link rel="self" href="${xml(origin)}/feed.xml"/><link href="${xml(origin)}/reports.html"/>` +
    `<updated>${updated}</updated><author><name>${xml(name)}</name></author>${entries}</feed>`;
  return new Response(body, { headers: { ...HEADERS, "Content-Type": "application/atom+xml; charset=utf-8", "Cache-Control": "public, max-age=600" } });
}
