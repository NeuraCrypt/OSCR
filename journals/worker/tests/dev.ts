// A local journals for a look in a real browser, never deployed: the Worker's own code on 127.0.0.1, its
// database in memory (the real migrations), the pages from journals/ui/dist, ORCID mocked. It seeds an editor,
// two reviewers, a candidate, one published report and one dossier under review, then writes each person's
// session cookie to the file named by its first argument, for a browser to use.
//
//   cd journals/worker && node --experimental-strip-types --no-warnings tests/dev.ts /tmp/journals-cookies.json
import { createServer } from "node:http";
import { readFileSync, writeFileSync, existsSync, statSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import worker from "../index.ts";
import type { Dossier } from "../score.ts";
import { IDS, world, type Browser } from "./support.ts";

const PORT = Number(process.env.PORT || 8787);
const DIST = new URL("../../ui/dist/", import.meta.url).pathname;
const TYPES: Record<string, string> = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".woff2": "font/woff2", ".ttf": "font/ttf", ".json": "application/json" };

const w = world();
w.env.MAC_TOKEN = "dev-mac-token-0123456789-0123456789-abcdef";
w.env.ASSETS = {
  async fetch(request: Request) {
    let path = normalize(decodeURIComponent(new URL(request.url).pathname));
    if (path.endsWith("/")) path += "index.html";
    const file = join(DIST, path);
    if (!file.startsWith(DIST) || !existsSync(file) || !statSync(file).isFile()) {
      return new Response(readFileSync(join(DIST, "404.html")), { status: 404, headers: { "Content-Type": TYPES[".html"] } });
    }
    return new Response(readFileSync(file), { headers: { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream" } });
  },
} as unknown as typeof w.env.ASSETS;

const DEMO = JSON.parse(readFileSync(new URL("../../ui/demo-dossier.json", import.meta.url), "utf8")) as Dossier & { demo?: boolean };
const many = (n: number, word = "considered") => Array.from({ length: n }, () => word).join(" ");
const JUST = "I read the paper's sentence, the lines of the code and the files of the repository, and this is what I conclude about this question.";
const people: Record<string, Browser> = {};
for (const [k, id] of Object.entries(IDS)) {
  people[k] = w.browser(id);
  await people[k].signIn();
}
const { editor, author, r1, r2, r3 } = people;
const ok = async (p: Promise<Response>) => { const r = await p; if (!r.ok) throw new Error(`${r.status} ${await r.text()}`); return r.json(); };
const app = (hours = "10") => ({
  answers: { position: "Third-year PhD student, cognitive neuroscience", field: many(50), code: many(90), review: many(45), motivation: many(130), exercise: many(160), conflicts: many(12), hours },
  languages: ["Python", "MATLAB"], sponsor: "", consents: { honour: true, term: true, signed: true, public: true },
});
await ok(editor.post("/api/editor/cohort", { id: "caton-2027", name: "Richard Caton cohort" }));
for (const b of [r1, r2]) {
  await ok(b.post("/api/apply", app()));
  await ok(editor.post("/api/editor/decide", { orcid: b.orcid, decision: "accepted", cohort: "caton-2027", note: "" }));
}
await ok(r3.post("/api/apply", app("6")));

function paper(doi: string, title: string): Dossier {
  const d = structuredClone(DEMO);
  delete d.demo;
  d.paper.doi = doi;
  d.paper.title = title;
  d.paper.authors_orcid = [IDS.author];
  return d;
}
async function answerAll(b: Browser, id: number, pick: (c: Dossier["cards"][number]) => string) {
  for (const c of DEMO.cards) await ok(b.post(`/api/review/${id}/answer`, { card: c.id, answer: pick(c), justification: JUST }));
}
// The 3 training reviews each new reviewer does first (on dossiers without authors).
for (const b of [r1, r2]) {
  for (let i = 0; i < 3; i++) {
    const d = paper(`10.5555/training.${b.orcid}.${i}`, `Training dossier ${i + 1} (local test)`);
    d.paper.authors_orcid = [];
    const id = (await ok(editor.post("/api/editor/dossier", { dossier: d }))).id;
    await ok(editor.post("/api/editor/assign", { dossier: id, orcid: b.orcid, training: true }));
    await answerAll(b, id, (c) => c.options[0].value);
    await ok(b.post(`/api/review/${id}/finish`, { assessment: many(110, "trained"), name: "Trainee", honour: true }));
    await ok(editor.post("/api/editor/feedback", { dossier: id, orcid: b.orcid, text: "Good reasons; look at the README before answering the last question." }));
  }
}
// A published report (a local test paper, not a real one).
const one = (await ok(editor.post("/api/editor/dossier", { dossier: paper("10.5555/local.test.1", "Theta bursts in the hippocampus during spatial memory (local test)") }))).id;
await ok(author.post(`/api/author/${one}/reply`, { fact: "f01", text: "We changed the baseline to the paper's window in version 1.1 of the repository; the results do not change." }));
await ok(editor.post("/api/editor/status", { dossier: one, status: "review" }));
for (const b of [r1, r2]) await ok(editor.post("/api/editor/assign", { dossier: one, orcid: b.orcid }));
await answerAll(r1, one, (c) => c.options[1].value);
await answerAll(r2, one, (c) => (c.id === "c01" ? c.options[1].value : c.options[0].value));
await ok(r1.post(`/api/review/${one}/flag`, { fact: "f02", wrong: true, why: "The test is in stats_final.py, with 1,000 permutations." }));
await ok(r1.post(`/api/review/${one}/finish`, { assessment: many(120, "clear"), name: "Reviewer One", honour: true }));
await ok(r2.post(`/api/review/${one}/finish`, { assessment: many(110, "sound"), missed: "", name: "Reviewer Two", honour: true }));
await ok(editor.post("/api/editor/status", { dossier: one, status: "decided" }));
await ok(editor.post("/api/editor/publish", { dossier: one, level: 2, summary: many(40, "checked") }));
// A dossier under review: reviewer 1 has answered the first question only.
const two = (await ok(editor.post("/api/editor/dossier", { dossier: paper("10.5555/local.test.2", "Mismatch negativity in children, a MEG study (local test)") }))).id;
await ok(author.post(`/api/author/${two}/reply`, { fact: "", text: "The analysis scripts are in the folder analysis/, run in the order of their numbers." }));
await ok(editor.post("/api/editor/status", { dossier: two, status: "review" }));
for (const b of [r1, r2]) await ok(editor.post("/api/editor/assign", { dossier: two, orcid: b.orcid }));
await ok(r1.post(`/api/review/${two}/answer`, { card: "c01", answer: "detail", justification: JUST }));
// A third dossier still with the authors.
const three = (await ok(editor.post("/api/editor/dossier", { dossier: paper("10.5555/local.test.3", "Sleep spindles and memory consolidation (local test)") }))).id;
// Papers of the registry, open at once, and the papers everyone trains on (`oscr journals upload`).
for (const [route, k] of [["training", 3], ["registry", 4]] as const) {
  for (let i = 1; i <= k; i++) {
    const d = { ...paper(`10.5555/${route}.${i}`, `${route === "training" ? "Training paper" : "Registry paper"} ${i} (local test)`), profile: { language: i % 2 ? "Python" : "MATLAB" } };
    d.paper = { ...d.paper, authors_orcid: route === "registry" && i === 1 ? [IDS.author] : [] };
    await ok(w.browser().fetch("/api/mac/dossier", { method: "POST", headers: { Authorization: `Bearer ${w.env.MAC_TOKEN}`, "Content-Type": "application/json" }, body: JSON.stringify({ dossier: d, route }) }));
  }
}

const cookies = Object.fromEntries(Object.entries(people).map(([k, b]) => [k, [...b.jar].map(([name, value]) => ({ name, value }))]));
writeFileSync(process.argv[2] ?? "/tmp/journals-cookies.json", JSON.stringify({ port: PORT, dossiers: { published: one, review: two, authors: three }, cookies }, null, 1));

createServer(async (req, res) => {
  const chunks: Buffer[] = [];
  for await (const c of req) chunks.push(c as Buffer);
  const headers = new Headers();
  for (const [k, v] of Object.entries(req.headers)) if (typeof v === "string") headers.set(k, v);
  const request = new Request(`http://localhost:${PORT}${req.url}`, { method: req.method, headers, body: chunks.length ? Buffer.concat(chunks) : undefined });
  const out = await worker.fetch(request, w.env);
  const h: Record<string, string | string[]> = {};
  out.headers.forEach((v, k) => { if (k !== "set-cookie") h[k] = v; });
  const set = out.headers.getSetCookie();
  if (set.length) h["set-cookie"] = set;
  res.writeHead(out.status, h);
  res.end(Buffer.from(await out.arrayBuffer()));
}).listen(PORT, "127.0.0.1", () => console.log(`journals on http://localhost:${PORT}`));
