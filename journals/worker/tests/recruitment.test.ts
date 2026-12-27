// The recruitment of reviewers: the form, the decision a candidate may be told by email, the training papers and
// the real ones a reviewer gets by asking, and the papers given back.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { afterEach, beforeEach, test } from "node:test";
import form from "../../ui/application.json" with { type: "json" };
import type { Dossier } from "../score.ts";
import { everyText, IDS, RESEND, rows, world, type Browser, type World } from "./support.ts";

const DEMO = JSON.parse(readFileSync(new URL("../../ui/demo-dossier.json", import.meta.url), "utf8")) as Dossier & { demo?: boolean };
const many = (n: number) => Array.from({ length: n }, (_, i) => `word${i}`).join(" ");
const JUST = "I read the paper's sentence, the lines of the code and the repository's files, and this is what I conclude about it.";
const TOKEN = "m".repeat(48);

const application = (over: Record<string, unknown> = {}) => ({
  answers: Object.fromEntries(form.questions.map((q) => [q.id, q.id === "hours" ? "10" : many(q.min + 5)])),
  languages: ["Python"],
  sponsor: "",
  consents: { honour: true, term: true, signed: true, public: true },
  ...over,
});

let w: World;
let editor: Browser, author: Browser, r1: Browser, r2: Browser, r3: Browser;
beforeEach(async () => {
  w = world();
  w.env.MAC_TOKEN = TOKEN;
  [editor, author, r1, r2, r3] = [IDS.editor, IDS.author, IDS.r1, IDS.r2, IDS.r3].map((id) => w.browser(id));
  for (const b of [editor, author, r1, r2, r3]) await b.signIn();
  await editor.post("/api/editor/cohort", { id: "first", name: "The first cohort" });
});
afterEach(() => w.restore());

/** What `oscr journals upload --reviewers-first` (or --training) sends. */
async function send(doi: string, route: string | undefined, language = "Python", authors: string[] = []) {
  const d = structuredClone(DEMO) as Dossier & { demo?: boolean; profile?: unknown };
  delete d.demo;
  d.paper.doi = doi;
  d.paper.authors_orcid = authors;
  d.profile = { language, languages: [language] };
  return w.browser().fetch("/api/mac/dossier", { method: "POST", headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" }, body: JSON.stringify({ dossier: d, route }) });
}
const id = async (r: Response) => (await r.json()).id as number;

async function admit(b: Browser, languages = ["Python"]) {
  assert.equal((await b.post("/api/apply", application({ languages }))).status, 200);
  assert.equal((await editor.post("/api/editor/decide", { orcid: b.orcid, decision: "accepted", cohort: "first" })).status, 200);
}
async function finish(b: Browser, n: number) {
  const r = await b.get(`/api/review/${n}`);
  for (const c of r.dossier.cards as Dossier["cards"]) assert.equal((await b.post(`/api/review/${n}/answer`, { card: c.id, answer: c.options[0].value, justification: JUST })).status, 200);
  assert.equal((await b.post(`/api/review/${n}/finish`, { assessment: many(110), name: "Reviewer", honour: true })).status, 200);
}
const ask = async (b: Browser) => { const r = await b.post("/api/my/next", {}); return { status: r.status, ...(await r.json()) }; };

test("from the application to a published report, an editor only accepts, closes and signs", async () => {
  for (let i = 0; i < 3; i++) assert.equal((await send(`10.1234/training.${i}`, "training")).status, 200);
  const real = await id(await send("10.1234/registry", "registry", "Python", [IDS.author]));
  assert.equal((await ask(r1)).error.code, "not_reviewer", "a candidate gets no paper");
  for (const b of [r1, r2]) await admit(b);
  for (const b of [r1, r2]) {
    const seen: number[] = [];
    for (let i = 0; i < 3; i++) {
      const got = await ask(b);
      assert.equal(got.training, true);
      assert.equal((await ask(b)).error.code, "unfinished", "one paper at a time");
      await finish(b, got.id);
      seen.push(got.id);
    }
    assert.deepEqual(seen, [1, 2, 3], "everyone trains on the same papers, in the same order");
    const got = await ask(b);
    assert.deepEqual([got.id, got.training], [real, false]);
    await finish(b, real);
  }
  assert.equal((await editor.post("/api/editor/status", { dossier: real, status: "decided" })).status, 200);
  const pub = await editor.post("/api/editor/publish", { dossier: real, level: 2, summary: many(40) });
  assert.equal(pub.status, 200);
  // A training dossier is never decided, never published, and takes no real review.
  assert.equal((await editor.post("/api/editor/status", { dossier: 1, status: "decided" })).status, 409);
  assert.equal((await editor.post("/api/editor/assign", { dossier: 1, orcid: IDS.r1 })).status, 409);
});

test("a registry paper is open at once; its authors may answer until the editor closes the review", async () => {
  const n = await id(await send("10.1234/registry", "registry", "Python", [IDS.author]));
  const mine = (await author.get("/api/author/dossiers")).dossiers;
  assert.deepEqual(mine.map((d: { id: number; status: string; route: string }) => [d.id, d.status, d.route]), [[n, "review", "registry"]]);
  assert.equal((await author.post(`/api/author/${n}/reply`, { fact: "f01", text: "The filter is set in the other script." })).status, 200);
  await editor.post("/api/editor/assign", { dossier: n, orcid: IDS.editor });
  assert.equal((await editor.get(`/api/review/${n}`)).author_replies.length, 1);
  await editor.post("/api/editor/status", { dossier: n, status: "decided" });
  assert.equal((await author.post(`/api/author/${n}/reply`, { fact: "f01", text: "Too late." })).status, 409);
  // The authors of a training paper are asked nothing; a submission always goes to its authors first.
  await send("10.1234/training", "training", "Python", [IDS.author]);
  assert.equal((await author.get("/api/author/dossiers")).dossiers.length, 1);
  assert.equal((await send("10.1234/other", "elsewhere")).status, 400);
  assert.equal(rows(w.db, "dossiers").find((d) => d.id === (rows(w.db, "dossiers").length))?.route, "training");
});

test("the choice: a language the reviewer reads, never their own paper, the paper closest to its two reviews", async () => {
  for (let i = 0; i < 3; i++) await send(`10.1234/training.${i}`, "training", i === 1 ? "MATLAB" : "Python");
  await admit(r1, ["MATLAB"]);
  const first = await ask(r1);
  assert.equal(first.id, 2, "the MATLAB one");
  await finish(r1, first.id);
  assert.equal((await ask(r1)).error.code, "none", "no other training paper in a language they read");
  // An editor needs neither a term nor training, and reads any language.
  await send("10.1234/own", "registry", "Python", [IDS.editor]);
  const a = await id(await send("10.1234/a", "registry"));
  const b = await id(await send("10.1234/b", "registry"));
  w.db.sqlite.prepare("INSERT INTO assignments (dossier_id, person_id, assigned_at, due_at) SELECT ?, id, 0, 4102444800 FROM people WHERE orcid = ?").run(b, IDS.r2);
  assert.equal((await ask(editor)).id, b, "it already has one reviewer: a second one completes it");
  await finish(editor, b);
  assert.equal((await ask(editor)).id, a, "never the paper they wrote");
});

test("a paper is not held by someone who left; a paper given back never comes back, three a month at most", async () => {
  const n = await id(await send("10.1234/a", "registry"));
  // Two reviewers whose 21 days are over, without a finished review.
  for (const o of [IDS.r2, IDS.r3]) w.db.sqlite.prepare("INSERT INTO assignments (dossier_id, person_id, assigned_at, due_at) SELECT ?, id, 0, 1 FROM people WHERE orcid = ?").run(n, o);
  assert.equal((await ask(editor)).id, n);
  assert.equal((await editor.post(`/api/review/${n}/answer`, { card: "c01", answer: "detail", justification: JUST })).status, 200);
  assert.equal((await editor.post(`/api/review/${n}/release`, { reason: "boring" })).status, 400);
  assert.equal((await editor.post(`/api/review/${n}/release`, { reason: "conflict" })).status, 200);
  assert.equal(rows(w.db, "answers").length, 0, "a review is whole or absent");
  assert.equal((await ask(editor)).error.code, "none");
  for (const x of ["b", "c", "d"]) await send(`10.1234/${x}`, "registry");
  for (let i = 0; i < 2; i++) assert.equal((await editor.post(`/api/review/${(await ask(editor)).id}/release`, { reason: "time" })).status, 200);
  const last = await ask(editor);
  assert.equal((await editor.post(`/api/review/${last.id}/release`, { reason: "time" })).status, 409, "nobody goes through the papers to fetch one");
  assert.equal((await r1.post(`/api/review/${last.id}/release`, { reason: "time" })).status, 404);
});

test("the form: a language at least; the editor's note stays with the editors; a waiting application can be taken back", async () => {
  assert.equal((await r1.post("/api/apply", application({ languages: [] }))).status, 400);
  assert.equal((await r1.post("/api/apply", application({ languages: ["COBOL"] }))).status, 400);
  assert.equal((await r1.post("/api/apply", application({ languages: ["R"] }))).status, 400);  // R alone reads no paper
  assert.equal((await r1.post("/api/apply", application({ languages: ["R", "Python", "COBOL"] }))).status, 200);
  const mine = await r1.get("/api/apply");
  assert.deepEqual(mine.application.languages, ["Python", "R"]);
  assert.deepEqual(mine.languages, form.languages);
  assert.deepEqual((await editor.get("/api/editor/applications")).applications[0].languages, ["Python", "R"]);
  assert.equal((await r1.post("/api/apply/withdraw", {})).status, 200);
  assert.equal((await r1.get("/api/me")).person.role, "none");
  assert.equal(rows(w.db, "applications").length, 0);
  assert.equal((await r1.post("/api/apply/withdraw", {})).status, 409);
  await r1.post("/api/apply", application());
  await editor.post("/api/editor/decide", { orcid: IDS.r1, decision: "declined", note: "Too little about code." });
  const after = await r1.fetch("/api/apply");
  assert.ok(!(await after.text()).includes("Too little"), "the note is kept for the editors");
  assert.equal((await r1.post("/api/apply/withdraw", {})).status, 409, "a decided application stays");
});

test("an address, only while the journals can send, for one message: the decision; then it is gone", async () => {
  const address = "candidate@university.test";
  assert.equal((await r1.get("/api/apply")).mail, false);
  await r1.post("/api/apply", application({ email: address }));
  assert.ok(!everyText(w.db).includes(address), "without Resend no address is kept");
  w.env.RESEND_API_KEY = "re_test";
  w.env.MAIL_FROM = "OSCR Journals <journals@example.test>";
  w.env.RESEND_API = RESEND;
  assert.equal((await r1.get("/api/apply")).mail, true);
  assert.equal((await r1.post("/api/apply", application({ email: "not an address" }))).status, 400);
  assert.equal((await r1.post("/api/apply", application({ email: address }))).status, 200);
  assert.equal((await r1.post("/api/apply", application())).status, 200, "improved without typing it again");
  assert.equal((await r1.get("/api/apply")).application.mail, 1);
  const list = await editor.fetch("/api/editor/applications");
  assert.ok(!(await list.text()).includes(address), "the editors never see it");
  assert.equal((await (await editor.post("/api/editor/decide", { orcid: IDS.r1, decision: "accepted", cohort: "first" })).json()).told, true);
  assert.equal(w.mail.length, 1);
  assert.match(w.mail[0].subject, /accepted/);
  assert.deepEqual(w.mail[0].to, [address]);
  assert.ok(!everyText(w.db).includes(address));
});

test("a paper that needs two languages goes to someone who reads both", async () => {
  for (let i = 0; i < 3; i++) await send(`10.1234/training.${i}`, "training");
  await send("10.1234/both", "registry", "Python R");
  await admit(r1);
  await admit(r2, ["Python", "R"]);
  for (const b of [r1, r2]) for (let i = 0; i < 3; i++) await finish(b, (await ask(b)).id);
  assert.equal((await ask(r1)).error.code, "none");
  assert.equal((await ask(r2)).id, 4);
});
