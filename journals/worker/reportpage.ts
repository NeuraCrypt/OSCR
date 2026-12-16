// The page of a published report at its own address (the public site's plan, phase 4):
//
//   GET /reports/<OSCR-CR-YYYY-NNNN>/   the whole report, written by the Worker into the site's own page (the
//                                       built shell templates/report.tmpl, read through ASSETS), with the meta
//                                       tags Google Scholar reads (citation_*), so a report can be found and cited
//   GET /report.html?id=<id>            the old address: a permanent redirect to the new one
//
// Six parts, each with its anchor in the bar under the title: the summary, the findings (the map and the
// table), the authors' answers, the signed reviews, how to cite, the certificate and the badge. Every text
// comes from the report as it was frozen at publication and is escaped; the paper's own sentences are there
// only when the paper is under an open licence (the editor's publish already left them out otherwise). A
// published report never changes, so the page is cached an hour.

import { figureOf, type FigureMeta } from "./figures.ts";
import type { JournalsEnv } from "./env.ts";

const REPORT_ID = /^OSCR-CR-\d{4}-\d{4}$/;
const STATUS: Record<string, string> = {
  match: "Same", gap: "Different", not_found: "The paper's value was not found in the code", missing: "No code found", undocumented: "Not stated in the paper",
};

export type Report = {
  id: string; name: string; level: number; level_name: string;
  paper: { doi: string; title: string; journal: string; published: string; licence: string };
  score: number | null; agreement: number | null; summary: string;
  editor: { name: string; orcid: string };
  facts: { id: string; setting: string; status: string; paper_says: string; sentence: string; code_sets: string; where: string; marked_wrong: number }[];
  author_replies: { fact: string; text: string; author: string; orcid: string }[];
  reviews: { name: string; orcid: string; assessment: string; missed: string; score: number | null; finished_at: number }[];
  sentence: string; published_at: number;
};

export const esc = (s: unknown) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);
const day = (t: number) => new Date(t * 1000).toISOString().slice(0, 10);
const orcidLink = (id: string) => `<a href="https://orcid.org/${esc(id)}" rel="noopener">ORCID ${esc(id)}</a>`;
export const reportPath = (id: string) => `/reports/${id}/`;

/** The people who signed a report, in the order a citation names them: the reviewers, then the editor. */
export function signers(r: Report): { name: string; orcid: string }[] {
  return [...r.reviews.map((v) => ({ name: v.name, orcid: v.orcid })), { name: r.editor.name, orcid: r.editor.orcid }];
}

/** The plain citation and its BibTeX. */
export function citation(r: Report, origin: string, zenodo: string): { text: string; bibtex: string } {
  const year = day(r.published_at).slice(0, 4);
  const who = signers(r).map((p) => p.name).join(", ");
  const title = `Code review report ${r.id}: ${r.paper.title || r.paper.doi}`;
  const where = zenodo ? `https://doi.org/${zenodo}` : origin + reportPath(r.id);
  const text = `${who} (${year}). ${title}. ${r.name}. ${where}`;
  const bib = [`@misc{${r.id.replace(/-/g, "_")},`, `  author = {${signers(r).map((p) => p.name).join(" and ")}},`, `  title = {${title}},`,
    `  howpublished = {${r.name}},`, `  year = {${year}},`, zenodo ? `  doi = {${zenodo}},` : `  url = {${where}},`, `  note = {Licence CC BY 4.0}`, "}"].join("\n");
  return { text, bibtex: bib };
}

/** The meta tags of the head: Google Scholar's citation_* tags, the description, the page's canonical address. */
export function headTags(r: Report, origin: string, zenodo: string): string {
  const url = origin + reportPath(r.id);
  const date = day(r.published_at).replace(/-/g, "/");
  const tags: [string, string][] = [["citation_title", `Code review report ${r.id}: ${r.paper.title || r.paper.doi}`]];
  for (const p of signers(r)) tags.push(["citation_author", p.name]);
  tags.push(["citation_publication_date", date], ["citation_journal_title", r.name], ["citation_publisher", "Open Scientific Code Registry"],
    ["citation_abstract_html_url", url], ["citation_language", "en"]);
  if (zenodo) tags.push(["citation_doi", zenodo]);
  return tags.map(([k, v]) => `<meta name="${k}" content="${esc(v)}">`).join("")
    + `<link rel="canonical" href="${esc(url)}"><meta property="og:type" content="article"><meta property="og:url" content="${esc(url)}">`;
}

function factsTable(r: Report): string {
  const rows = r.facts.map((f) => {
    const cls = f.status === "match" ? "verdict-ok" : f.status === "gap" ? "verdict-gap" : "";
    const wrong = f.marked_wrong ? ` <span class="app-meta">(${f.marked_wrong} reviewer${f.marked_wrong > 1 ? "s" : ""} said the machine was wrong)</span>` : "";
    const sentence = f.sentence ? `<br><span class="j-quote">"${esc(f.sentence)}"</span>` : "";
    return `<tr><td>${esc(f.setting)}</td><td>${esc(f.paper_says || "not stated")}${sentence}</td><td>${esc(f.code_sets || "not found")}${f.where ? ` <span class="j-where">(${esc(f.where)})</span>` : ""}</td><td class="${cls}">${esc(STATUS[f.status] ?? f.status)}${wrong}</td></tr>`;
  }).join("");
  return `<div class="j-table"><table class="findings"><caption class="u-visually-hidden">What the machine compared, one row a setting</caption><thead><tr><th scope="col">Setting</th><th scope="col">The paper says</th><th scope="col">The code does</th><th scope="col">Verdict</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

/** The report's body, inside the site's own page. */
export function reportBody(r: Report, origin: string, zenodo: string, figure: FigureMeta | null): string {
  const doi = /^10\./.test(r.paper.doi)
    ? `<a href="https://doi.org/${esc(r.paper.doi)}" rel="noopener">doi:${esc(r.paper.doi)}</a>`
    : `submitted to ${esc(r.name)} as ${esc(r.paper.doi)}`;
  const paperLine = `The paper: ${doi}${r.paper.journal ? ", " + esc(r.paper.journal) : ""}${r.paper.published ? ", " + esc(String(r.paper.published).slice(0, 10)) : ""}.`;
  const people = r.reviews.length
    ? `Reviewed by ${r.reviews.map((v) => `${esc(v.name)} (${orcidLink(v.orcid)})`).join(", ")}. Edited by ${esc(r.editor.name)} (${orcidLink(r.editor.orcid)}).`
    : `Checked by the machine and signed by the editor ${esc(r.editor.name)} (${orcidLink(r.editor.orcid)}).`;
  const setting = Object.fromEntries(r.facts.map((f) => [f.id, f.setting]));
  const replies = r.author_replies.length
    ? `<ul class="j-replies">${r.author_replies.map((a) => `<li><strong>${esc(a.fact ? "On " + String(setting[a.fact] ?? a.fact).toLowerCase() : "On the whole dossier")}, ${esc(a.author)}:</strong> ${esc(a.text)}</li>`).join("")}</ul>`
    : `<p class="app-meta">The authors gave no answer to the findings.</p>`;
  const reviews = r.reviews.length
    ? r.reviews.map((v, i) => `<section class="app-review" id="review-${i + 1}"><h3>Review ${i + 1}, by ${esc(v.name)}</h3><p class="app-meta">${orcidLink(v.orcid)}${v.score != null ? `. Score ${v.score} / 100` : ""}. Finished on ${day(v.finished_at)}.</p><p>${esc(v.assessment)}</p>${v.missed ? `<p><strong>Problems the machine missed:</strong> ${esc(v.missed)}</p>` : ""}</section>`).join("")
    : `<p class="app-meta">A machine-checked report (level 1) has no reviewers: the facts and the authors' answers were signed by an editor.</p>`;
  const cite = citation(r, origin, zenodo);
  const fig = figure
    ? `<figure class="j-paper-figure"><img src="${esc(figure.url)}" alt="${esc(figure.alt)}" width="${figure.width}" height="${figure.height}"><figcaption>${figure.label ? `<span class="j-paper-figure__label">${esc(figure.label)}.</span> ` : ""}${esc(figure.credit)} <a href="${esc(figure.source_url)}" rel="noopener">Source</a></figcaption></figure>`
    : "";
  const scoreText = r.level === 2
    ? `The mean of the reviewers' scores, out of 100.${r.agreement != null ? ` The reviewers gave the same answer to ${r.agreement} % of the questions they could both judge.` : ""}`
    : "A machine-checked report has no reviewers' score.";
  const badgeMd = `[![${r.name}](${origin}/badge/${r.id}.svg)](${origin}${reportPath(r.id)})`;
  const tabs = [["summary", "Summary"], ["findings", "Findings"], ["answers", "Authors' answers"], ["reviews", "Reviews"], ["cite", "Cite"], ["badge", "Certificate and badge"]];
  return `<div class="u-container j-report">
<nav class="j-crumbs" aria-label="Breadcrumb"><ol><li><a href="/">${esc(r.name)}</a></li><li><a href="/reports.html">Reports</a></li><li aria-current="page">${esc(r.id)}</li></ol></nav>
<p class="j-kicker">Code review report ${esc(r.id)}. Level ${r.level}, ${esc(r.level_name.toLowerCase())}.</p>
<h1 class="j-report__title">${esc(r.paper.title || r.paper.doi)}</h1>
<p class="j-report__paper">${paperLine}</p><p class="j-report__people">${people} Published on ${day(r.published_at)}. Licence <a href="https://creativecommons.org/licenses/by/4.0/" rel="noopener">CC BY 4.0</a>.</p>
<nav class="j-tabs" aria-label="Parts of the report"><ul>${tabs.map(([id, t]) => `<li><a href="#${id}">${t}</a></li>`).join("")}</ul></nav>
<div class="j-report__layout"><div class="j-report__main">
<section id="summary" aria-labelledby="summary-h"><h2 class="section-title" id="summary-h">The editor's summary</h2>${fig}<p class="j-report__summary">${esc(r.summary)}</p><p class="app-meta">Signed by the editor ${esc(r.editor.name)} (${orcidLink(r.editor.orcid)}).</p></section>
<section id="findings" aria-labelledby="findings-h"><h2 class="section-title" id="findings-h">What the machine compared</h2>
<figure class="j-drawing j-map"><img src="/reports/${esc(r.id)}/map.svg" alt="Map of report ${esc(r.id)}: the settings the paper states and the files of the code that set them. The table below gives the same facts." width="960"><figcaption>On the left, the settings the paper states; on the right, the files of the code that set them. A blue line means the same value, an orange line and box a different value. The table below gives the same facts.</figcaption></figure>
${factsTable(r)}</section>
<section id="answers" aria-labelledby="answers-h"><h2 class="section-title" id="answers-h">The authors' answers</h2>${replies}</section>
<section id="reviews" aria-labelledby="reviews-h"><h2 class="section-title" id="reviews-h">The signed reviews</h2>${reviews}</section>
<section id="cite" aria-labelledby="cite-h"><h2 class="section-title" id="cite-h">How to cite this report</h2><p class="cite">${esc(cite.text)}</p><pre class="app-code">${esc(cite.bibtex)}</pre>
<h3 class="j-h3">Sentence for the paper</h3><p class="cite">${esc(r.sentence)}</p>${zenodo ? `<p>This report is archived at Zenodo: <a href="https://doi.org/${esc(zenodo)}" rel="noopener">doi:${esc(zenodo)}</a>.</p>` : ""}</section>
<section id="badge" aria-labelledby="badge-h"><h2 class="section-title" id="badge-h">Certificate and badge</h2><p><a href="/certificate.html?id=${esc(r.id)}">The certificate, to print or save as PDF</a>.</p>
<p><img src="/badge/${esc(r.id)}.svg" alt="${esc(r.name)} badge, report ${esc(r.id)}"></p><p class="app-meta">For the code's README, in Markdown:</p><pre class="app-code">${esc(badgeMd)}</pre></section>
</div><aside class="j-report__side"><div class="panel"><h2 class="j-side__title">Score</h2><p class="score">${r.score != null ? r.score : "none"}</p><p>${scoreText}</p></div>
<div class="panel"><h2 class="j-side__title">In this report</h2><p>${r.facts.length} facts, ${r.facts.filter((f) => f.status === "gap").length} with a different value. ${r.author_replies.length} answer${r.author_replies.length === 1 ? "" : "s"} from the authors. ${r.reviews.length} signed review${r.reviews.length === 1 ? "" : "s"}.</p></div></aside></div></div>`;
}

let shell: { text: string; at: number } | null = null;

async function template(env: JournalsEnv, origin: string): Promise<string | null> {
  if (shell && Date.now() - shell.at < 300_000) return shell.text;
  const res = env.ASSETS ? await env.ASSETS.fetch(new Request(origin + "/templates/report.tmpl")) : null;
  if (!res || !res.ok) return null;
  shell = { text: await res.text(), at: Date.now() };
  return shell.text;
}

export async function reportPage(env: JournalsEnv, request: Request, id: string): Promise<Response> {
  const origin = new URL(request.url).origin;
  const row = REPORT_ID.test(id) && env.JOURNALS ? await env.JOURNALS.prepare("SELECT body, zenodo_doi FROM reports WHERE id = ?").bind(id).first<{ body: string; zenodo_doi: string }>() : null;
  if (!row) {
    const missing = env.ASSETS ? await env.ASSETS.fetch(new Request(origin + "/404.html")) : null;
    return new Response(missing && missing.ok ? await missing.text() : "No such report.", { status: 404, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "public, max-age=60" } });
  }
  const r = JSON.parse(row.body) as Report;
  const tpl = await template(env, origin);
  if (!tpl) return new Response("The page template is missing.", { status: 500 });
  const figure = await figureOf(env.JOURNALS!, id);
  const title = `Code review report ${r.id}: ${r.paper.title || r.paper.doi} (${r.name})`;
  const description = `${r.level_name} report on the link between the paper "${r.paper.title || r.paper.doi}" and its code. ${r.summary}`.slice(0, 300);
  let html = tpl
    .replace("{{HEAD}}", headTags(r, origin, row.zenodo_doi))
    .replace("{{REPORT}}", reportBody(r, origin, row.zenodo_doi, figure))
    .split("{{TITLE}}").join(esc(title))
    .split("{{DESCRIPTION}}").join(esc(description));
  if (figure) html = html.replace('<meta property="og:image" content="/share.png">', `<meta property="og:image" content="${esc(origin + figure.url)}">`);
  return new Response(html, { headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "public, max-age=3600" } });
}

/** The old address of a report, report.html?id=..., moved for good to /reports/<id>/. */
export function oldReportAddress(url: URL): Response | null {
  const id = url.searchParams.get("id") ?? "";
  if (!REPORT_ID.test(id)) return null;
  return new Response(null, { status: 301, headers: { Location: reportPath(id), "Cache-Control": "public, max-age=86400" } });
}
