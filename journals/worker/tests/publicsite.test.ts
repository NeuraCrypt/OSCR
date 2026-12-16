// The public site's Worker parts (plan of 2026-12-14, phase 2): the map of a report and the figure of the
// reviewed paper (only under CC BY or CC0, sent by the Mac with its token, one a report).
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { afterEach, beforeEach, test } from "node:test";
import { figureLicence } from "../figures.ts";
import { fileOf, reportMap } from "../map.ts";
import { IDS, rows, world, type Browser, type World } from "./support.ts";

const DEMO = JSON.parse(readFileSync(new URL("../../ui/demo-dossier.json", import.meta.url), "utf8"));
const many = (n: number) => Array.from({ length: n }, (_, i) => `word${i}`).join(" ");
const TOKEN = "m".repeat(48);
// The smallest PNG header, then padding: the Worker checks the type by its first bytes.
const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(200, 1)]);

let w: World;
let editor: Browser;
beforeEach(async () => {
  w = world();
  editor = w.browser(IDS.editor);
  await editor.signIn();
});
afterEach(() => w.restore());

async function published(licence = "cc by"): Promise<string> {
  const d = structuredClone(DEMO);
  delete d.demo;
  d.paper.doi = "10.1234/real.paper";
  d.paper.licence = licence;
  d.paper.authors_orcid = [IDS.author];
  const up = await editor.post("/api/editor/dossier", { dossier: d });
  assert.equal(up.status, 200);
  const id = (await up.json()).id;
  await editor.post("/api/editor/status", { dossier: id, status: "review" });
  await editor.post("/api/editor/status", { dossier: id, status: "decided" });
  return (await (await editor.post("/api/editor/publish", { dossier: id, level: 1, summary: many(40) })).json()).report;
}

const figure = (report: string, over: Record<string, unknown> = {}) => ({
  report, mime: "image/png", data: PNG.toString("base64"), width: 1200, height: 800,
  alt: "Figure 2 of the paper: the evoked responses of the two groups.", label: "Figure 2",
  credit: "Figure 2 from A. Author et al., the paper's title, Journal (2026), CC BY 4.0.", licence: "CC BY 4.0",
  source_url: "https://europepmc.org/articles/PMC1/bin/fig2.jpg", ...over,
});
const send = (path: string, body: unknown, auth = `Bearer ${TOKEN}`) =>
  w.browser().fetch(path, { method: "POST", headers: { Authorization: auth, "Content-Type": "application/json" }, body: JSON.stringify(body) });

test("a licence lets a figure be shown only when it is CC BY or CC0", () => {
  for (const ok of ["CC BY 4.0", "cc-by", "cc by", "https://creativecommons.org/licenses/by/4.0/", "Creative Commons Attribution 4.0 International"]) assert.equal(figureLicence(ok), "cc-by", ok);
  for (const ok of ["CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/"]) assert.equal(figureLicence(ok), "cc0", ok);
  for (const no of ["CC BY-NC 4.0", "CC BY-ND 4.0", "CC BY-SA 4.0", "cc-by-nc-nd", "https://creativecommons.org/licenses/by-nc/4.0/", "All rights reserved", "", 3])
    assert.equal(figureLicence(no), null, String(no));
});

test("the map of a report draws the settings, the files and one coloured line a fact, in words too", async () => {
  assert.equal(fileOf("lab/eeg-study/src/filters.py:42"), "src/filters.py");
  const svg = reportMap("OSCR-CR-2027-0001", [
    { setting: "High-pass filter", status: "match", paper_says: "0.1 Hz", code_sets: "0.1", where: "lab/study/src/filters.py:12" },
    { setting: "Low-pass filter", status: "gap", paper_says: "40 Hz", code_sets: "30", where: "lab/study/src/filters.py:13" },
    { setting: "Epoch window", status: "not_found", paper_says: "-200 to 800 ms", where: "" },
    { setting: "Resampling", status: "undocumented", code_sets: "250", where: "lab/study/run.py:5" },
  ]);
  assert.match(svg, /^<svg [^>]*role="img"/);
  assert.match(svg, /<title id="t">Map of report OSCR-CR-2027-0001/);
  assert.match(svg, /Does the code set the values the paper states\?/);
  assert.match(svg, /1 with the same value[^<]*1 with a different value[^<]*1 set by the code but not stated[^<]*1 not found in the code/);
  assert.equal((svg.match(/stroke="#073f8c" stroke-width="2"\/>/g) ?? []).length >= 1, true);
  assert.match(svg, /stroke="#b45309" stroke-width="3.5"/);
  assert.match(svg, /value not found in the code<\/text>/);
  assert.match(svg, />Resampling: not in the paper<\/text>[^]*?only in the code: 250/);
  assert.match(svg, /code: 30/);
  assert.match(svg, /src\/filters\.py/);
  assert.doesNotMatch(svg, /<script|on\w+=/i);

  const id = await published();
  const res = await w.browser().fetch(`/reports/${id}/map.svg`);
  assert.equal(res.status, 200);
  assert.match(res.headers.get("Content-Type") ?? "", /^image\/svg\+xml/);
  assert.match(await res.text(), new RegExp(`report ${id}`));
  assert.equal((await w.browser().fetch("/reports/OSCR-CR-2099-0999/map.svg")).status, 404);
  assert.equal((await w.browser().get(`/api/reports/${id}`)).map, `/reports/${id}/map.svg`);
});

test("the Mac sends one figure a report, CC BY or CC0 only, with its credit; anyone reads it", async () => {
  const id = await published();
  assert.equal((await send("/api/mac/figure", figure(id))).status, 401, "no MAC_TOKEN set: closed");
  w.env.MAC_TOKEN = TOKEN;
  assert.equal((await send("/api/mac/figure", figure(id), `Bearer ${"x".repeat(48)}`)).status, 401);
  assert.equal((await send("/api/mac/figure", figure(id, { licence: "CC BY-NC 4.0" }))).status, 400, "NonCommercial refused");
  assert.equal((await send("/api/mac/figure", figure(id, { licence: "CC BY-ND 4.0" }))).status, 400, "NoDerivatives refused");
  assert.equal((await send("/api/mac/figure", figure(id, { mime: "image/jpeg" }))).status, 400, "the type is checked on the bytes");
  assert.equal((await send("/api/mac/figure", figure(id, { credit: "Write to a.author@lab.org" }))).status, 400, "no address in a credit line");
  assert.equal((await send("/api/mac/figure", figure("OSCR-CR-2099-0999"))).status, 404);
  const ok = await send("/api/mac/figure", figure(id));
  assert.equal(ok.status, 200);
  assert.equal((await send("/api/mac/figure", figure(id))).status, 409, "one figure a report");
  assert.equal(rows(w.db, "figures").length, 1);

  const pic = await w.browser().fetch(`/figures/${id}`);
  assert.equal(pic.status, 200);
  assert.equal(pic.headers.get("Content-Type"), "image/png");
  assert.equal(Buffer.from(await pic.arrayBuffer()).equals(PNG), true);
  const r = await w.browser().get(`/api/reports/${id}`);
  assert.equal(r.figure.url, `/figures/${id}`);
  assert.equal(r.figure.licence, "cc-by");
  assert.match(r.figure.credit, /CC BY 4\.0/);
  const list = await w.browser().get("/api/reports");
  assert.equal(list.reports[0].figure, 1);

  assert.equal((await send("/api/mac/figure/remove", { report: id })).status, 200);
  assert.equal((await w.browser().fetch(`/figures/${id}`)).status, 404);
  assert.equal(rows(w.db, "figures").length, 0);
});

test("a report on a paper under a closed or NC licence takes no figure", async () => {
  w.env.MAC_TOKEN = TOKEN;
  const id = await published("cc by-nc");
  assert.equal((await send("/api/mac/figure", figure(id))).status, 400);
});

// The built pages, served as the Worker's ASSETS would (journals/ui/dist; `npm run build` first).
const DIST = new URL("../../ui/dist/", import.meta.url).pathname;
function assets() {
  return { fetch: async (req: Request) => {
    const p = new URL(req.url).pathname.replace(/^\//, "");
    const file = DIST + (p === "" || p.endsWith("/") ? p + "index.html" : p);
    return existsSync(file) ? new Response(readFileSync(file)) : new Response("missing", { status: 404 });
  } };
}

test("a report has its own page, written by the Worker, with Google Scholar's tags and its six parts", { skip: !existsSync(DIST + "templates/report.tmpl") }, async () => {
  w.env.ASSETS = assets();
  const id = await published();
  const moved = await w.browser().fetch(`/reports/${id}`);
  assert.equal(moved.status, 301);
  assert.equal(moved.headers.get("Location"), `/reports/${id}/`);
  const old = await w.browser().fetch(`/report.html?id=${id}`);
  assert.equal(old.status, 301);
  assert.equal(old.headers.get("Location"), `/reports/${id}/`);
  const res = await w.browser().fetch(`/reports/${id}/`);
  assert.equal(res.status, 200);
  const html = await res.text();
  assert.doesNotMatch(html, /\{\{[A-Z]+\}\}/, "every placeholder is filled");
  assert.match(html, new RegExp(`<meta name="citation_title" content="Code review report ${id}: `));
  assert.match(html, /<meta name="citation_author" content="[^"]+">/);
  assert.match(html, /<meta name="citation_publication_date" content="\d{4}\/\d{2}\/\d{2}">/);
  assert.match(html, /<meta name="citation_journal_title" content="OSCR Journals">/);
  assert.match(html, new RegExp(`<link rel="canonical" href="https://journals\\.test/reports/${id}/">`));
  for (const part of ["summary", "findings", "answers", "reviews", "cite", "badge"]) assert.match(html, new RegExp(`<section id="${part}"`), part);
  assert.match(html, new RegExp(`/reports/${id}/map\\.svg`));
  assert.match(html, /@misc\{OSCR_CR_/);
  assert.equal((html.match(/<h1[ >]/g) ?? []).length, 1, "one main title");
  assert.doesNotMatch(html, /<script>/);
  assert.equal((await w.browser().fetch("/reports/OSCR-CR-2099-0999/")).status, 404);
});

test("every report in short, the level filter and the sitemap", { skip: !existsSync(DIST + "site-pages.json") }, async () => {
  w.env.ASSETS = assets();
  const id = await published();
  const all = await w.browser().get("/api/reports/all");
  assert.equal(all.reports.length, 1);
  assert.equal(all.reports[0].id, id);
  assert.equal((await w.browser().get("/api/reports?level=2")).total, 0);
  assert.equal((await w.browser().get("/api/reports?level=1")).total, 1);
  const map = await (await w.browser().fetch("/sitemap.xml")).text();
  assert.match(map, new RegExp(`<loc>https://journals\\.test/reports/${id}/</loc>`));
  assert.match(map, /<loc>https:\/\/journals\.test\/about\/<\/loc>/);
  assert.doesNotMatch(map, /editor\.html|account\.html|templates/);
});

test("a reviewer's photo: by consent, shown once an editor approves it, deleted at once on request", async () => {
  const r1 = w.browser(IDS.r1);
  await r1.signIn();
  const jpeg = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, ...new Array(300).fill(7)]);
  assert.equal((await r1.upload("/api/my/photo", jpeg, "image/jpeg")).status, 403, "a person who does not review adds no photo");
  w.db.sqlite.prepare("UPDATE people SET role = 'reviewer', public = 1 WHERE orcid = ?").run(IDS.r1);
  assert.equal((await r1.upload("/api/my/photo", jpeg, "image/png")).status, 400, "the type is checked on the bytes");
  assert.equal((await r1.upload("/api/my/photo", new Uint8Array(310 * 1024).fill(0xff), "image/jpeg")).status, 413);
  assert.equal((await r1.upload("/api/my/photo", jpeg, "image/jpeg")).status, 200);
  assert.equal((await r1.get("/api/my/photo")).photo.status, "pending");
  assert.equal((await w.browser().fetch(`/photos/${IDS.r1}`)).status, 404, "not shown before an editor approves it");
  assert.equal((await w.browser().get("/api/team")).people.find((p: { orcid: string }) => p.orcid === IDS.r1)?.photo, 0);

  assert.equal((await r1.get("/api/editor/photos")).error.code, "not_editor");
  const queue = await editor.get("/api/editor/photos");
  assert.equal(queue.photos.length, 1);
  assert.equal((await editor.fetch(`/api/editor/photo/${IDS.r1}`)).status, 200);
  assert.equal((await editor.post("/api/editor/photo", { orcid: IDS.r1, decision: "approve" })).status, 200);
  const shown = await w.browser().fetch(`/photos/${IDS.r1}`);
  assert.equal(shown.status, 200);
  assert.equal(shown.headers.get("Content-Type"), "image/jpeg");
  assert.equal((await w.browser().get("/api/team")).people.find((p: { orcid: string }) => p.orcid === IDS.r1)?.photo, 1);

  assert.equal((await r1.post("/api/my/photo/remove", {})).status, 200);
  assert.equal((await w.browser().fetch(`/photos/${IDS.r1}`)).status, 404, "deleted at once");
  assert.equal(rows(w.db, "photos").length, 0);
  assert.equal([...w.kv.map.keys()].filter((k) => k.startsWith("photo/")).length, 0);
});

// Phase 6: the contact form. Every message goes to the editors' desk; no email is ever sent.
const TEXT = "I think the report on the EEG paper names the wrong filter in its second finding.";

test("contact: a signed-in person writes, the editor answers, the person reads the answer in the account", async () => {
  const r1 = w.browser(IDS.r1);
  await r1.signIn();
  assert.deepEqual(await w.browser().get("/api/contact/info"), { visitors: false, turnstile_site_key: null });
  assert.equal((await r1.post("/api/contact", { topic: "nope", text: TEXT })).status, 400);
  assert.equal((await r1.post("/api/contact", { topic: "question", text: "too short" })).status, 400);
  assert.equal((await r1.post("/api/contact", { topic: "question", text: TEXT + " Write to me at someone@example.org" })).status, 400, "no email address is kept");
  assert.equal((await r1.post("/api/contact", { topic: "correction", text: TEXT, report: "bad-id" })).status, 400);
  assert.equal((await r1.post("/api/contact", { topic: "correction", text: TEXT }, { csrf: null })).status, 403, "the CSRF token is needed when signed in");
  const sent = await r1.post("/api/contact", { topic: "correction", text: TEXT, report: "oscr-cr-2027-0001" });
  assert.equal(sent.status, 200);
  assert.equal((await sent.json()).answer_in_account, true);
  assert.equal(rows(w.db, "messages")[0].report_id, "OSCR-CR-2027-0001");

  assert.equal((await r1.get("/api/editor/messages")).error.code, "not_editor");
  const queue = await editor.get("/api/editor/messages");
  assert.equal(queue.messages.length, 1);
  assert.equal(queue.messages[0].orcid, IDS.r1);
  const id = queue.messages[0].id;
  assert.equal((await editor.post("/api/editor/message", { id, answer: "Thank you, we corrected it.", close: true })).status, 200);
  assert.equal((await editor.post("/api/editor/message", { id: 999, answer: "x", close: true })).status, 404);
  const mine = (await r1.get("/api/my/messages")).messages;
  assert.equal(mine.length, 1);
  assert.equal(mine[0].answer, "Thank you, we corrected it.");
  assert.equal(mine[0].status, "closed");
  assert.equal((await w.browser().fetch("/api/my/messages")).status, 401);
  assert.equal(w.mail.length, 0, "no email is sent");

  for (let i = 0; i < 4; i++) assert.equal((await r1.post("/api/contact", { topic: "other", text: TEXT })).status, 200);
  assert.equal((await r1.post("/api/contact", { topic: "other", text: TEXT })).status, 429, "5 messages a day a person");
});

test("contact: a visitor writes only when Turnstile is set and passes, from the journals' own page", async () => {
  const visitor = w.browser();
  assert.equal((await visitor.post("/api/contact", { topic: "question", text: TEXT, turnstile: "ok" })).status, 403, "no Turnstile key: sign in");
  w.env.TURNSTILE_SITE_KEY = "1x00000000000000000000AA";
  w.env.TURNSTILE_SECRET_KEY = "1x0000000000000000000000000000000AA";
  w.env.TURNSTILE_VERIFY_URL = "https://turnstile.test/siteverify";
  const inner = globalThis.fetch;
  const asked: string[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const req = new Request(input, init);
    if (req.url !== w.env.TURNSTILE_VERIFY_URL) return inner(input, init);
    const form = await req.formData();
    asked.push(String(form.get("response")));
    return new Response(JSON.stringify({ success: form.get("response") === "good-token" && form.get("secret") === w.env.TURNSTILE_SECRET_KEY }), { status: 200 });
  }) as typeof fetch;
  assert.deepEqual(await visitor.get("/api/contact/info"), { visitors: true, turnstile_site_key: "1x00000000000000000000AA" });
  assert.equal((await visitor.post("/api/contact", { topic: "question", text: TEXT, turnstile: "bad-token" })).status, 403);
  assert.equal((await visitor.post("/api/contact", { topic: "question", text: TEXT, turnstile: "good-token" }, { origin: "https://elsewhere.test" })).status, 403);
  const ok = await visitor.post("/api/contact", { topic: "question", text: TEXT, turnstile: "good-token" });
  assert.equal(ok.status, 200);
  assert.equal((await ok.json()).answer_in_account, false);
  assert.deepEqual(asked, ["bad-token", "good-token"], "the origin is checked before Turnstile is asked");
  const row = rows(w.db, "messages")[0];
  assert.equal(row.person_id, null);
  assert.equal((await editor.get("/api/editor/messages")).messages[0].orcid, null);
});
