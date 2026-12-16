// The map of a report (rule J-7, the site's own drawing): the settings the paper states on the left, the code's
// files on the right, one line from a setting to the file that sets it. Blue: the same value in the paper and
// the code. Orange: a different value. A setting with no line is written "not found in the code"; a setting
// the code applies but the paper never states is written "not stated in the paper". Every meaning is in words
// too (the legend, the title and the description), and the report page gives the same facts as a table.
//
//   GET /reports/<OSCR-CR-YYYY-NNNN>/map.svg   drawn from the report as it was frozen at publication; a published
//                                              report never changes, so the drawing is cached for a day.

import type { D1Database } from "./env.ts";

export const BLUE = "#073f8c";
export const ORANGE = "#b45309";
const INK = "#1b1f24";
const GREY = "#4a5260";
const LINE = "#c9d3e1";
const SANS = "'Source Sans Pro', 'Helvetica Neue', Arial, sans-serif";
const MAX_ROWS = 40;
const REPORT_ID = /^OSCR-CR-\d{4}-\d{4}$/;

export type MapFact = { setting: string; status: string; paper_says?: string; code_sets?: string; where?: string };

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);
const cut = (s: string, n: number) => (s.length > n ? s.slice(0, n - 3) + "..." : s);

/** The file of a fact's place in the code ("owner/repo/src/filters.py:42" -> "src/filters.py"). */
export function fileOf(where: string): string {
  const path = where.replace(/:\d+$/, "");
  const parts = path.split("/").filter(Boolean);
  return parts.length > 2 ? parts.slice(-2).join("/") : parts.join("/");
}

/** The drawing, as a standalone SVG document. */
export function reportMap(id: string, facts: MapFact[]): string {
  // The problems first (a different value, a value not found, a setting only in the code), then the matches
  // grouped by file, so that the lines cross as little as possible.
  const rank: Record<string, number> = { gap: 0, not_found: 1, missing: 1, undocumented: 2, match: 3 };
  const rows = facts.slice(0, MAX_ROWS).map((f, i) => ({ f, i })).sort((a, b) =>
    (rank[a.f.status] ?? 1) - (rank[b.f.status] ?? 1) || (a.f.status === "match" ? fileOf(a.f.where ?? "").localeCompare(fileOf(b.f.where ?? "")) : 0) || a.i - b.i).map((x) => x.f);
  const files: string[] = [];
  for (const f of [...rows].sort((a, b) => (a.status === "match" ? 1 : 0) - (b.status === "match" ? 1 : 0))) {
    const file = f.where ? fileOf(f.where) : "";
    if (file && (f.status === "match" || f.status === "gap" || f.status === "undocumented") && !files.includes(file)) files.push(file);
  }
  const W = 960, rowH = 34, top = 76, leftW = 420, rightX = 640;
  const fileGap = rows.length > files.length && files.length ? (rows.length * rowH) / files.length : rowH;
  const fileY = (i: number) => top + i * fileGap + fileGap / 2;
  const rowY = (i: number) => top + i * rowH + rowH / 2;
  const height = top + Math.max(rows.length * rowH, files.length * fileGap) + 120;
  const count = (s: string) => rows.filter((f) => f.status === s).length;
  const same = count("match"), diff = count("gap"), notFound = count("not_found") + count("missing"), unstated = count("undocumented");

  let body = "";
  body += `<text x="0" y="24" font-family="${SANS}" font-size="20" font-weight="700" fill="${INK}">Does the code set the values the paper states?</text>`;
  body += `<text x="${W}" y="24" text-anchor="end" font-family="${SANS}" font-size="13" fill="${GREY}">OSCR Journals, report ${esc(id)}</text>`;
  body += `<text x="0" y="56" font-family="${SANS}" font-size="15" font-weight="700" fill="${GREY}">Analysis setting (value in the paper)</text>`;
  body += `<text x="${rightX}" y="56" font-family="${SANS}" font-size="15" font-weight="700" fill="${GREY}">Code file that sets it</text>`;
  if (!rows.length) body += `<text x="0" y="${top + 20}" font-family="${SANS}" font-size="15" fill="${GREY}">The machine found no setting to compare.</text>`;

  rows.forEach((f, i) => {
    const y = rowY(i);
    const unstatedRow = f.status === "undocumented";
    const file = f.where ? fileOf(f.where) : "";
    const j = files.indexOf(file);
    const linked = j >= 0 && (f.status === "match" || f.status === "gap" || unstatedRow);
    // What the row says on its right end, inside its box: the code's other value, or that the code lacks it.
    const note = unstatedRow ? `only in the code${f.code_sets ? ": " + cut(f.code_sets, 12) : ""}` : !linked ? "value not found in the code" : f.status === "gap" && f.code_sets ? `code: ${cut(f.code_sets, 16)}` : "";
    const label = unstatedRow ? `${f.setting}: not in the paper` : `${f.setting}${f.paper_says ? ": " + f.paper_says : ""}`;
    body += `<rect x="0" y="${y - 13}" width="${leftW}" height="26" rx="4" fill="#fff" stroke="${f.status === "gap" ? ORANGE : LINE}"/>`;
    body += `<text x="10" y="${y + 5}" font-family="${SANS}" font-size="14" fill="${INK}">${esc(cut(label, note ? Math.max(24, 58 - note.length) : 56))}</text>`;
    if (note) body += `<text x="${leftW - 10}" y="${y + 5}" text-anchor="end" font-family="${SANS}" font-size="13" font-weight="${f.status === "gap" ? 700 : 400}" fill="${f.status === "gap" ? ORANGE : GREY}">${esc(note)}</text>`;
    if (linked) {
      const colour = f.status === "gap" ? ORANGE : f.status === "match" ? BLUE : GREY;
      const width = f.status === "gap" ? 3.5 : 2;
      const dash = unstatedRow ? ' stroke-dasharray="3 5"' : "";
      const y2 = fileY(j);
      body += `<path d="M${leftW} ${y} C ${leftW + 110} ${y}, ${rightX - 110} ${y2}, ${rightX} ${y2}" fill="none" stroke="${colour}" stroke-width="${width}"${dash}/>`;
    }
  });
  files.forEach((file, j) => {
    const y = fileY(j);
    body += `<rect x="${rightX}" y="${y - 13}" width="${W - rightX}" height="26" rx="4" fill="#eef3fa" stroke="${BLUE}"/>`;
    body += `<text x="${rightX + 10}" y="${y + 5}" font-family="'Source Code Pro', Menlo, Consolas, monospace" font-size="13" fill="${INK}">${esc(cut(file, 40))}</text>`;
  });

  const ly = height - 74;
  body += `<line x1="0" y1="${ly}" x2="44" y2="${ly}" stroke="${BLUE}" stroke-width="2"/><text x="54" y="${ly + 5}" font-family="${SANS}" font-size="14" fill="${INK}">Blue line: the same value in the paper and the code (${same})</text>`;
  body += `<line x1="0" y1="${ly + 26}" x2="44" y2="${ly + 26}" stroke="${ORANGE}" stroke-width="3.5"/><text x="54" y="${ly + 31}" font-family="${SANS}" font-size="14" fill="${INK}">Orange line and box: a different value, the code's value written in the box (${diff})</text>`;
  body += `<line x1="0" y1="${ly + 52}" x2="44" y2="${ly + 52}" stroke="${GREY}" stroke-width="2" stroke-dasharray="3 5"/><text x="54" y="${ly + 57}" font-family="${SANS}" font-size="14" fill="${INK}">Dotted line: only in the code, the paper does not state it (${unstated}). No line: the paper's value was not found in the code files read (${notFound})</text>`;
  if (facts.length > MAX_ROWS) body += `<text x="0" y="${height - 4}" font-family="${SANS}" font-size="13" fill="${GREY}">The first ${MAX_ROWS} of ${facts.length} facts; the report's table lists them all.</text>`;

  const title = `Map of report ${id}: the settings the paper states and the files of the code that set them`;
  const desc = `${rows.length} settings on the left, ${files.length} files of the code on the right. ${same} with the same value in the paper and the code (blue lines), `
    + `${diff} with a different value (orange lines), ${unstated} set by the code but not stated in the paper (dotted lines), ${notFound} not found in the code (no line). `
    + "The report's table of facts gives the same information.";
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${Math.round(height)}" width="${W}" height="${Math.round(height)}" role="img" aria-labelledby="t d">`
    + `<title id="t">${esc(title)}</title><desc id="d">${esc(desc)}</desc><rect width="100%" height="100%" fill="#fff"/>${body}</svg>`;
}

export async function reportMapResponse(db: D1Database, id: string): Promise<Response> {
  const row = REPORT_ID.test(id) ? await db.prepare("SELECT body FROM reports WHERE id = ?").bind(id).first<{ body: string }>() : null;
  if (!row) return new Response("No such report.", { status: 404, headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "public, max-age=60" } });
  const body = JSON.parse(row.body) as { facts?: MapFact[] };
  return new Response(reportMap(id, body.facts ?? []), {
    headers: { "Content-Type": "image/svg+xml; charset=utf-8", "Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff" },
  });
}
