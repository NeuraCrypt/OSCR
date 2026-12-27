// OSCR Journals' Worker, end to end: sign-in, application, admission, a dossier through authors, two
// independent reviewers, the editor's decision, the published report, its badge and the team page.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { afterEach, beforeEach, test } from "node:test";
import { OFFERED_EMAIL } from "../../../website/tests/account/mock.ts";
import { agreement, score, type Dossier } from "../score.ts";
import { IDS, ORIGIN, RESEND, rows, everyText, world, type Browser, type World } from "./support.ts";

const DEMO = JSON.parse(readFileSync(new URL("../../ui/demo-dossier.json", import.meta.url), "utf8")) as Dossier & { demo?: boolean };
const many = (n: number) => Array.from({ length: n }, (_, i) => `word${i}`).join(" ");
const JUST = "I read the paper's sentence, the lines of the code and the repository's files, and this is what I conclude about it.";

function paperDossier(): Dossier {
  const d = structuredClone(DEMO);
  delete d.demo;
  d.paper.doi = "10.1234/real.paper";
  d.paper.authors_orcid = [IDS.author];
  return d;
}

function application(over: Record<string, string> = {}) {
  return {
    answers: {
      position: "Third-year PhD student, cognitive neuroscience",
      field: many(50), code: many(90), review: many(45), motivation: many(130), exercise: many(160), conflicts: many(12), hours: "10",
      ...over,
    },
    languages: ["Python", "MATLAB"],
    sponsor: "",
    consents: { honour: true, term: true, signed: true, public: true },
  };
}

let w: World;
let editor: Browser, author: Browser, r1: Browser, r2: Browser, r3: Browser;
beforeEach(async () => {
  w = world();
  [editor, author, r1, r2, r3] = [IDS.editor, IDS.author, IDS.r1, IDS.r2, IDS.r3].map((id) => w.browser(id));
  for (const b of [editor, author, r1, r2, r3]) await b.signIn();
});
afterEach(() => w.restore());

test("ORCID sign-in: one person a iD, no email address kept, the editor named by the environment", async () => {
  const me = await editor.get("/api/me");
  assert.equal(me.signed_in, true);
  assert.equal(me.person.orcid, IDS.editor);
  assert.equal(me.editor, true);
  assert.equal((await r1.get("/api/me")).editor, false);
  assert.equal(rows(w.db, "people").length, 5);
  assert.ok(!everyText(w.db).includes(OFFERED_EMAIL), "the address ORCID offered is never kept");
  await r1.signIn();
  assert.equal(rows(w.db, "people").length, 5, "a second sign-in is the same person");
  const anonymous = await w.browser().get("/api/me");
  assert.deepEqual(anonymous, { signed_in: false, available: true });
});

test("a POST needs the journals' own Origin and the session's CSRF token", async () => {
  assert.equal((await r1.post("/api/apply", application(), { csrf: null })).status, 403);
  assert.equal((await r1.post("/api/apply", application(), { origin: "https://elsewhere.test" })).status, 403);
  assert.equal((await w.browser().post("/api/apply", application(), { csrf: null })).status, 401);
});

test("the application is long on purpose: every answer has its minimum of words", async () => {
  let res = await r1.post("/api/apply", application({ motivation: many(20) }));
  assert.equal(res.status, 400);
  assert.match((await res.json()).error.message, /Why you want to review/);
  res = await r1.post("/api/apply", { ...application(), consents: { honour: true } });
  assert.equal(res.status, 400);
  res = await r1.post("/api/apply", { ...application(), sponsor: IDS.r1 });
  assert.equal(res.status, 400, "no one sponsors themselves");
  res = await r1.post("/api/apply", application({ code: many(85) + " write to me at jane.doe@example.org" }));
  assert.equal(res.status, 200);
  assert.equal((await r1.get("/api/me")).person.role, "candidate");
  assert.ok(!everyText(w.db).includes("jane.doe@example.org"), "an address in a free text is masked");
  // Only an editor reads and decides.
  assert.equal((await r1.fetch("/api/editor/applications")).status, 403);
  const list = await editor.get("/api/editor/applications");
  assert.equal(list.applications.length, 1);
  assert.equal((await editor.post("/api/editor/decide", { orcid: IDS.r1, decision: "accepted", cohort: "nope" })).status, 400);
  assert.equal((await editor.post("/api/editor/cohort", { id: "ramon-y-cajal", name: "Santiago Ramon y Cajal" })).status, 200);
  assert.equal((await editor.post("/api/editor/decide", { orcid: IDS.r1, decision: "accepted", cohort: "ramon-y-cajal" })).status, 200);
  const cohorts = await editor.get("/api/editor/cohorts");
  assert.deepEqual(cohorts.cohorts.map((c: { id: string; people: number }) => [c.id, c.people]), [["ramon-y-cajal", 1]]);
  assert.equal((await r1.fetch("/api/editor/cohorts")).status, 403);
  const me = await r1.get("/api/me");
  assert.equal(me.person.role, "reviewer");
  assert.equal(me.person.cohort, "ramon-y-cajal");
  assert.ok(me.person.term_ends > Date.now() / 1000 + 180 * 86400, "a term of six months");
  assert.equal((await r1.post("/api/apply", application())).status, 409, "a decided application stays decided");
});

async function admit(b: Browser) {
  assert.equal((await b.post("/api/apply", application())).status, 200);
  assert.equal((await editor.post("/api/editor/decide", { orcid: b.orcid, decision: "accepted", cohort: "ramon-y-cajal" })).status, 200);
}

/** The 3 supervised training reviews a new reviewer finishes before a real one, each on its own dossier. */
async function train(b: Browser) {
  for (let i = 0; i < 3; i++) {
    const d = paperDossier();
    d.paper.doi = `10.1234/training.${b.orcid}.${i}`;
    d.paper.authors_orcid = [];
    const id = (await (await editor.post("/api/editor/dossier", { dossier: d })).json()).id;
    assert.equal((await editor.post("/api/editor/assign", { dossier: id, orcid: b.orcid, training: true })).status, 200);
    await review(b, id, (c) => c.options[0].value);
    assert.equal((await b.post(`/api/review/${id}/finish`, { assessment: many(110), name: "Trainee", honour: true })).status, 200);
  }
}

async function upload(): Promise<number> {
  const res = await editor.post("/api/editor/dossier", { dossier: paperDossier() });
  assert.equal(res.status, 200);
  return (await res.json()).id;
}

async function review(b: Browser, id: number, choose: (c: Dossier["cards"][number]) => string) {
  const r = await b.get(`/api/review/${id}`);
  for (const c of r.dossier.cards as Dossier["cards"]) {
    assert.equal((await b.post(`/api/review/${id}/open`, { card: c.id })).status, 200);
    assert.equal((await b.post(`/api/review/${id}/answer`, { card: c.id, answer: choose(c), justification: JUST })).status, 200);
  }
  return r;
}

test("a dossier from upload to report: authors, two independent reviewers, the editor, the public", async () => {
  await editor.post("/api/editor/cohort", { id: "ramon-y-cajal", name: "Santiago Ramon y Cajal" });
  await admit(r1);
  await admit(r2);
  assert.equal((await r1.post("/api/editor/dossier", { dossier: paperDossier() })).status, 403);
  assert.equal((await editor.post("/api/editor/dossier", { dossier: DEMO })).status, 400, "the invented example is no paper");
  assert.equal((await editor.post("/api/editor/dossier", { dossier: { format: "x" } })).status, 400);
  const id = await upload();

  // The authors answer first: the paper lists their ORCID iD.
  const mine = await author.get("/api/author/dossiers");
  assert.ok(mine.dossiers.some((d: { id: number }) => d.id === id));
  assert.equal((await r1.fetch(`/api/author/${id}`)).status, 404, "a reviewer is not an author");
  assert.equal((await author.post(`/api/author/${id}/reply`, { fact: "f01", text: "We fixed the baseline in version 1.1 of the repository." })).status, 200);
  assert.equal((await author.post(`/api/author/${id}/reply`, { fact: "f99", text: "x" })).status, 400);

  // An author never reviews their own paper; only a reviewer in term is assigned.
  assert.equal((await editor.post("/api/editor/assign", { dossier: id, orcid: IDS.author })).status, 409);
  assert.equal((await editor.post("/api/editor/assign", { dossier: id, orcid: IDS.r3 })).status, 409);
  // A real review only after the three training reviews.
  const early409 = await editor.post("/api/editor/assign", { dossier: id, orcid: IDS.r1 });
  assert.equal(early409.status, 409);
  assert.match((await early409.json()).error.message, /0 of the 3 training reviews/);
  await train(r1);
  await train(r2);
  assert.deepEqual((await r1.get("/api/me")).training, { done: 3, needed: 3 });
  for (const b of [r1, r2]) assert.equal((await editor.post("/api/editor/assign", { dossier: id, orcid: b.orcid })).status, 200);
  assert.equal((await r1.get("/api/my/reviews")).reviews.filter((r: { training: number }) => !r.training).length, 1);
  assert.equal((await r3.fetch(`/api/review/${id}`)).status, 404, "a dossier is read only by its reviewers");

  // While the authors have it, the reviewers cannot answer, and see no reply yet.
  const early = await r1.get(`/api/review/${id}`);
  assert.deepEqual(early.author_replies, []);
  assert.equal((await r1.post(`/api/review/${id}/answer`, { card: "c01", answer: "detail", justification: JUST })).status, 409);
  assert.equal((await editor.post("/api/editor/status", { dossier: id, status: "decided" })).status, 409, "no step is skipped");
  assert.equal((await editor.post("/api/editor/status", { dossier: id, status: "review" })).status, 200);

  // Reviewer 1.
  const got = await r1.get(`/api/review/${id}`);
  assert.equal(got.author_replies.length, 1, "the authors' replies are part of the evidence");
  assert.equal((await r1.post(`/api/review/${id}/answer`, { card: "c01", answer: "detail", justification: "too short" })).status, 400);
  assert.equal((await r1.post(`/api/review/${id}/answer`, { card: "c01", answer: "maybe", justification: JUST })).status, 400);
  const first = (c: Dossier["cards"][number]) => c.options[1].value;
  await review(r1, id, first);
  assert.equal((await r1.post(`/api/review/${id}/answer`, { card: "c01", answer: "no_effect", justification: JUST })).status, 409, "written once");
  assert.equal((await r1.post(`/api/review/${id}/flag`, { fact: "f02", why: "The test of the paper is in stats_final.py, with 1,000 permutations." })).status, 200);
  assert.equal((await r1.post(`/api/review/${id}/finish`, { assessment: many(50), name: "Reviewer One", honour: true })).status, 400);
  assert.equal((await r1.post(`/api/review/${id}/finish`, { assessment: many(120), name: "Reviewer One", honour: false })).status, 400);
  const fin = await r1.post(`/api/review/${id}/finish`, { assessment: many(120), name: "Reviewer One", honour: true });
  assert.equal(fin.status, 200);
  const expected = score(paperDossier(), { c01: "detail", c02: "minor", c03: "doubtful", c04: "with_effort" });
  assert.equal((await fin.json()).score.score, expected.score);

  // Reviewer 2 answers alone: they never see reviewer 1's answers.
  const r2view = await r2.get(`/api/review/${id}`);
  assert.deepEqual(r2view.answers, []);
  assert.deepEqual(r2view.flags, []);
  await review(r2, id, (c) => (c.id === "c01" ? c.options[1].value : c.options[0].value));
  assert.equal((await r2.post(`/api/review/${id}/finish`, { assessment: many(110), missed: "", name: "Reviewer Two", honour: true })).status, 200);

  // The editor reads everything, decides, publishes.
  const view = await editor.get(`/api/editor/dossier/${id}`);
  assert.equal(view.reviewers.length, 2);
  assert.equal(view.agreement, 25, "the two reviewers agree on 1 of the 4 questions");
  assert.equal((await editor.post("/api/editor/publish", { dossier: id, level: 2, summary: many(40) })).status, 409, "decided first");
  assert.equal((await editor.post("/api/editor/status", { dossier: id, status: "decided" })).status, 200);
  assert.equal((await editor.post("/api/editor/publish", { dossier: id, level: 2, summary: "short" })).status, 400);
  const pub = await editor.post("/api/editor/publish", { dossier: id, level: 2, summary: many(40) });
  assert.equal(pub.status, 200);
  const reportId = (await pub.json()).report;
  assert.match(reportId, /^OSCR-CR-\d{4}-0001$/);

  // The public record, without signing in.
  const anyone = w.browser();
  const list = await anyone.get("/api/reports");
  assert.equal(list.total, 1);
  const report = await anyone.get(`/api/reports/${reportId}`);
  assert.equal(report.level, 2);
  assert.equal(report.reviews.length, 2);
  assert.deepEqual(report.reviews.map((r: { name: string }) => r.name).sort(), ["Reviewer One", "Reviewer Two"]);
  assert.equal(report.facts.find((f: { id: string }) => f.id === "f02").marked_wrong, 1);
  assert.equal(report.author_replies.length, 1);
  assert.match(report.sentence, new RegExp(`report ${reportId}`));
  assert.ok(report.facts.some((f: { sentence: string }) => f.sentence), "an open licence: the paper's sentences are shown");
  assert.ok(!JSON.stringify(report).includes("raw.filter"), "the code's lines never leave in a report");
  assert.deepEqual((await anyone.get(`/api/reports/by-doi/${encodeURIComponent("10.1234/REAL.paper")}`)).id, reportId);
  const badge = await anyone.fetch(`/badge/${reportId}.svg`);
  assert.equal(badge.status, 200);
  assert.match(await badge.text(), /OSCR Journals.*code peer reviewed, \d+/);
  assert.equal((await anyone.fetch("/badge/OSCR-CR-2026-9999.svg")).status, 404);
  const teamPage = await anyone.get("/api/team");
  assert.equal(teamPage.people.length, 2);
  assert.ok(teamPage.people.every((p: { standing: string; cohort_name: string }) => p.standing === "reviewer" && p.cohort_name === "Santiago Ramon y Cajal"));
  assert.equal((await editor.post("/api/editor/publish", { dossier: id, level: 2, summary: many(40) })).status, 409, "published once");
});

test("a paper under a closed licence: its sentences stay out of the public report", async () => {
  const d = paperDossier();
  d.paper.licence = "";
  const id = (await (await editor.post("/api/editor/dossier", { dossier: d })).json()).id;
  await editor.post("/api/editor/status", { dossier: id, status: "review" });
  await editor.post("/api/editor/status", { dossier: id, status: "decided" });
  const pub = await editor.post("/api/editor/publish", { dossier: id, level: 1, summary: many(40) });
  assert.equal(pub.status, 200);
  const report = await w.browser().get(`/api/reports/${(await pub.json()).report}`);
  assert.equal(report.level_name, "Machine-checked");
  assert.ok(report.facts.every((f: { sentence: string }) => f.sentence === ""));
  assert.deepEqual(report.reviews, []);
});

test("the score and the agreement are the Python ones", () => {
  // oscr/dossier.py score() on the same answers gives 65 (tests/test_journals_ui.py).
  assert.equal(score(DEMO, { c01: "detail", c02: "nothing", c03: "cannot_tell", c04: "no" }).score, 65);
  assert.equal(agreement(DEMO, [{ c01: "detail", c02: "nothing" }, { c01: "detail", c02: "minor" }]), 50);
  assert.equal(agreement(DEMO, [{ c01: "cannot_tell" }, { c01: "detail" }]), null);
});

test("every answer carries the security headers; pages come from the assets", async () => {
  const res = await w.browser().fetch("/api/reports");
  assert.match(res.headers.get("Content-Security-Policy") ?? "", /default-src 'self'/);
  assert.equal(res.headers.get("X-Content-Type-Options"), "nosniff");
  w.env.ASSETS = { fetch: async () => new Response("<html>page</html>", { status: 200 }) };
  assert.equal(await (await w.browser().fetch("/review.html")).text(), "<html>page</html>");
  assert.ok(ORIGIN.startsWith("https://"));
});

test("training reviews: supervised, on any dossier, never in a report, the note for the trainee alone", async () => {
  await editor.post("/api/editor/cohort", { id: "ramon-y-cajal", name: "Santiago Ramon y Cajal" });
  for (const b of [r1, r2, r3]) await admit(b);
  await train(r1);
  await train(r2);
  const id = await upload();
  await editor.post("/api/editor/status", { dossier: id, status: "review" });
  for (const b of [r1, r2]) await editor.post("/api/editor/assign", { dossier: id, orcid: b.orcid });
  await review(r1, id, (c) => c.options[1].value);
  await review(r2, id, (c) => c.options[1].value);
  for (const b of [r1, r2]) assert.equal((await b.post(`/api/review/${id}/finish`, { assessment: many(120), name: "Reviewer", honour: true })).status, 200);
  await editor.post("/api/editor/status", { dossier: id, status: "decided" });
  // A trainee works on the decided dossier, answering differently: nothing of it counts.
  assert.equal((await editor.post("/api/editor/assign", { dossier: id, orcid: IDS.r3 })).status, 409, "a decided dossier takes no real reviewer");
  assert.equal((await editor.post("/api/editor/assign", { dossier: id, orcid: IDS.r3, training: true })).status, 200);
  assert.equal((await editor.post("/api/editor/assign", { dossier: id, orcid: IDS.r3, training: true })).status, 409, "once");
  const mine = await r3.get(`/api/review/${id}`);
  assert.equal(mine.training, true);
  assert.equal(mine.open, true);
  await review(r3, id, (c) => c.options[0].value);
  assert.equal((await r3.post(`/api/review/${id}/finish`, { assessment: many(120), name: "Trainee", honour: true })).status, 200);
  const view = await editor.get(`/api/editor/dossier/${id}`);
  assert.equal(view.agreement, 100, "the trainee's other answers change nothing");
  assert.equal(view.reviewers.filter((r: { training: boolean }) => r.training).length, 1);
  assert.equal((await editor.post("/api/editor/feedback", { dossier: id, orcid: IDS.r1, text: "Good work on all of it." })).status, 404, "a note goes to a training review only");
  assert.equal((await editor.post("/api/editor/feedback", { dossier: id, orcid: IDS.r3, text: "Look again at the baseline: the authors fixed it." })).status, 200);
  assert.match((await r3.get(`/api/review/${id}`)).feedback, /baseline/);
  const pub = await editor.post("/api/editor/publish", { dossier: id, level: 2, summary: many(40) });
  const report = await w.browser().get(`/api/reports/${(await pub.json()).report}`);
  assert.equal(report.reviews.length, 2, "the trainee's review is not in the report");
  assert.ok(!JSON.stringify(report).includes("Trainee"));
  assert.equal(report.agreement, 100);
});

test("the Mac writes back a report's Zenodo DOI with its token, once", async () => {
  await editor.post("/api/editor/cohort", { id: "ramon-y-cajal", name: "Santiago Ramon y Cajal" });
  const id = await upload();
  await editor.post("/api/editor/status", { dossier: id, status: "review" });
  await editor.post("/api/editor/status", { dossier: id, status: "decided" });
  const reportId = (await (await editor.post("/api/editor/publish", { dossier: id, level: 1, summary: many(40) })).json()).report;
  const token = "t".repeat(48);
  const call = (auth: string, body: unknown) => w.browser().fetch("/api/mac/zenodo", { method: "POST", headers: { Authorization: auth, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  assert.equal((await call(`Bearer ${token}`, { report: reportId, doi: "10.5281/zenodo.1" })).status, 401, "no MAC_TOKEN set: closed");
  w.env.MAC_TOKEN = token;
  assert.equal((await call(`Bearer ${"x".repeat(48)}`, { report: reportId, doi: "10.5281/zenodo.1" })).status, 401);
  assert.equal((await call(`Bearer ${token}`, { report: reportId, doi: "not a doi" })).status, 400);
  assert.equal((await call(`Bearer ${token}`, { report: reportId, doi: "10.5281/zenodo.1" })).status, 200);
  assert.equal((await call(`Bearer ${token}`, { report: reportId, doi: "10.5281/zenodo.2" })).status, 409, "a DOI once set never changes");
  assert.equal((await w.browser().get(`/api/reports/${reportId}`)).zenodo_doi, "10.5281/zenodo.1");
});

test("the public figures and the Atom feed count what is published", async () => {
  const anyone = w.browser();
  assert.deepEqual(await anyone.get("/api/stats"), { reports: 0, level2: 0, level1: 0, mean_score: null, mean_agreement: null, reviewers: 0, alumni: 0, reviews: 0, cohorts: 0 });
  const id = await upload();
  await editor.post("/api/editor/status", { dossier: id, status: "review" });
  await editor.post("/api/editor/status", { dossier: id, status: "decided" });
  await editor.post("/api/editor/publish", { dossier: id, level: 1, summary: many(40) + " <b>&" });
  const f = await anyone.get("/api/stats");
  assert.equal(f.reports, 1);
  assert.equal(f.level1, 1);
  const feed = await anyone.fetch("/feed.xml");
  assert.equal(feed.status, 200);
  assert.match(feed.headers.get("Content-Type") ?? "", /atom\+xml/);
  const text = await feed.text();
  assert.match(text, /<entry><id>https:\/\/journals\.test\/reports\/OSCR-CR-\d{4}-0001\/<\/id>/);
  assert.ok(text.includes("&lt;b&gt;&amp;") && !text.includes("<b>"), "every text is escaped");
});

test("an editor reviews without a term or training; the Mac uploads dossiers with its token; one open dossier a paper", async () => {
  const id = await upload();
  assert.equal((await editor.post("/api/editor/dossier", { dossier: paperDossier() })).status, 409, "the same paper is open already");
  await editor.post("/api/editor/status", { dossier: id, status: "review" });
  assert.equal((await editor.post("/api/editor/assign", { dossier: id, orcid: IDS.editor })).status, 200, "an editor needs no training");
  assert.equal((await editor.get("/api/me")).training.needed, 0);
  await review(editor, id, (c) => c.options[0].value);
  assert.equal((await editor.post(`/api/review/${id}/finish`, { assessment: many(110), name: "Editor", honour: true })).status, 200);

  const token = "m".repeat(48);
  const d = paperDossier();
  d.paper.doi = "10.1234/from.the.mac";
  const call = (auth: string, body: unknown) => w.browser().fetch("/api/mac/dossier", { method: "POST", headers: { Authorization: auth, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  assert.equal((await call(`Bearer ${token}`, { dossier: d })).status, 401, "no MAC_TOKEN set: closed");
  w.env.MAC_TOKEN = token;
  assert.equal((await call(`Bearer ${"x".repeat(48)}`, { dossier: d })).status, 401);
  assert.equal((await call(`Bearer ${token}`, { dossier: { format: "other" } })).status, 400);
  const res = await call(`Bearer ${token}`, { dossier: d });
  assert.equal(res.status, 200);
  const macId = (await res.json()).id;
  assert.equal((await call(`Bearer ${token}`, { dossier: d })).status, 409, "once while open");
  const list = (await editor.get("/api/editor/dossiers")).dossiers as { id: number; doi: string }[];
  assert.ok(list.some((x) => x.id === macId && x.doi === "10.1234/from.the.mac"));
});


test("an author submits a PDF and its code; the Mac takes the file, sends the dossier; three emails, then none kept", async () => {
  w.env.RESEND_API_KEY = "re_test";
  w.env.MAIL_FROM = "OSCR Journals <journals@openscicode.test>";
  w.env.RESEND_API = RESEND;
  w.env.MAC_TOKEN = "m".repeat(48);
  const mac = (path: string, init: { method?: string; body?: unknown } = {}) => w.browser().fetch(path, {
    method: init.method ?? "GET",
    headers: { Authorization: `Bearer ${"m".repeat(48)}`, "Content-Type": "application/json" },
    body: init.body === undefined ? undefined : JSON.stringify(init.body),
  });
  assert.deepEqual(await w.browser().get("/api/submit/info"), { files: true, mail: true, max_mb: 20 });
  const form = { title: "A paper about ripples", doi: "", repo: "https://github.com/lab/ripples", licence: "cc-by", email: "author@lab.test",
    consents: { author: true, public: true, honour: true } };
  assert.equal((await author.post("/api/submit", { ...form, repo: "https://example.com/x/y" })).status, 400, "a forge the registry reads");
  assert.equal((await author.post("/api/submit", { ...form, consents: { author: true } })).status, 400);
  assert.equal((await w.browser().post("/api/submit", form, { csrf: null })).status, 401);
  const created = await author.post("/api/submit", form);
  const body = await created.json();
  assert.equal(created.status, 200, JSON.stringify(body));
  const id = body.id;

  const pdf = new Uint8Array(4096);
  pdf.set([...("%PDF-1.7")].map((c) => c.charCodeAt(0)));
  assert.equal((await author.upload(`/api/submit/${id}/file`, pdf, "text/plain")).status, 415);
  assert.equal((await author.upload(`/api/submit/${id}/file`, new Uint8Array(4096), "application/pdf")).status, 400, "not a PDF inside");
  assert.equal((await r1.upload(`/api/submit/${id}/file`, pdf, "application/pdf")).status, 404, "another person's submission");
  assert.equal((await author.upload(`/api/submit/${id}/file`, pdf, "application/pdf")).status, 200);
  assert.equal((await author.upload(`/api/submit/${id}/file`, pdf, "application/pdf")).status, 409, "once");
  assert.equal(w.kv.map.size, 1);
  assert.equal(w.mail.length, 1);
  assert.match(w.mail[0].subject, /received/);
  assert.deepEqual(w.mail[0].to, ["author@lab.test"]);

  assert.equal((await w.browser().fetch("/api/mac/submissions")).status, 401);
  const waiting = await (await mac("/api/mac/submissions")).json();
  assert.equal(waiting.submissions.length, 1);
  assert.equal(waiting.submissions[0].orcid, IDS.author);
  assert.ok(!JSON.stringify(waiting).includes("@"), "the Mac never gets the address");
  const file = await mac(`/api/mac/submission/${id}/file`);
  assert.equal(file.status, 200);
  assert.equal((await file.arrayBuffer()).byteLength, 4096);

  const d = paperDossier();
  d.paper.doi = `OSCR-SUB-${id}`;
  d.paper.authors_orcid = [IDS.r1];
  assert.equal((await mac("/api/mac/dossier", { method: "POST", body: { dossier: d, submission: id } })).status, 400, "the submitter is an author");
  d.paper.authors_orcid = [IDS.author];
  const kept = await mac("/api/mac/dossier", { method: "POST", body: { dossier: d, submission: id } });
  assert.equal(kept.status, 200);
  const dossier = (await kept.json()).id;
  assert.equal(w.kv.map.size, 0, "the file left Cloudflare");
  assert.equal(w.mail.length, 2);
  assert.ok(w.mail[1].text.includes(`/author.html?id=${dossier}`));
  assert.equal((await author.get("/api/my/submissions")).submissions[0].status, "dossier");
  assert.equal((await author.get(`/api/author/${dossier}`)).dossier?.paper?.doi ?? `OSCR-SUB-${id}`, `OSCR-SUB-${id}`);

  await editor.post("/api/editor/status", { dossier, status: "review" });
  await editor.post("/api/editor/status", { dossier, status: "decided" });
  const reportId = (await (await editor.post("/api/editor/publish", { dossier, level: 1, summary: many(40) })).json()).report;
  assert.equal(w.mail.length, 3);
  assert.ok(w.mail[2].text.includes(reportId));
  assert.ok(!everyText(w.db).includes("author@lab.test"), "the address is gone after the last message");
  assert.equal((await editor.get("/api/editor/submissions")).submissions.length, 1);
});

test("without Resend the journals take no address; the Mac closes a submission it cannot read", async () => {
  w.env.MAC_TOKEN = "m".repeat(48);
  assert.equal((await w.browser().get("/api/submit/info")).mail, false);
  const id = (await (await author.post("/api/submit", { title: "Another paper", doi: "10.1234/abc", repo: "https://gitlab.com/lab/code", licence: "none", email: "a@b.test", consents: { author: true, public: true, honour: true } })).json()).id;
  const docx = new Uint8Array(4096);
  docx.set([0x50, 0x4b, 3, 4]);
  assert.equal((await author.upload(`/api/submit/${id}/file`, docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")).status, 200);
  assert.ok(!everyText(w.db).includes("a@b.test"));
  const res = await w.browser().fetch(`/api/mac/submission/${id}/close`, { method: "POST", headers: { Authorization: `Bearer ${"m".repeat(48)}`, "Content-Type": "application/json" }, body: JSON.stringify({ note: "The repository could not be reached: is it public?" }) });
  assert.equal(res.status, 200);
  const mine = (await author.get("/api/my/submissions")).submissions[0];
  assert.equal(mine.status, "closed");
  assert.match(mine.note, /public/);
  assert.equal(w.kv.map.size, 0);
  assert.equal(w.mail.length, 0);
});
