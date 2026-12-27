// What the Mac writes: the Zenodo DOI of a published report (`oscr journals deposit`) and new review dossiers
// (`oscr journals upload`). The Mac holds a token in its keychain (org.oscr.journals-mac); the Worker holds
// the same token as the secret MAC_TOKEN. Nothing else is written this way, and a DOI once set never changes.
//
//   POST /api/mac/zenodo    Authorization: Bearer <token>   {report, doi}
//   POST /api/mac/dossier   Authorization: Bearer <token>   {dossier, submission?, route?}   checked like the
//                           editor's upload; with a submission, its submitter answers as the author (submit.ts);
//                           route: "registry" (open for review at once) or "training" (never published)

import { readJson } from "../../website/worker/account/guard.ts";
import { json, problem } from "../../website/worker/account/http.ts";
import { keepDossier, MAX_DOSSIER, ROUTES } from "./editor.ts";
import type { JournalsEnv } from "./env.ts";
import { fromMac, notMac } from "./macauth.ts";
import { linkDossier, openSubmission } from "./submit.ts";

const REPORT_ID = /^OSCR-CR-\d{4}-\d{4}$/;
const DOI = /^10\.\d{4,9}\/[^\s]{1,200}$/;

export async function macDossier(request: Request, env: JournalsEnv, t: number): Promise<Response> {
  if (!(await fromMac(request, env))) return notMac();
  const body = await readJson(request, MAX_DOSSIER + 1024);
  const sub = body?.submission === undefined ? null : Number(body.submission);
  if (sub !== null) {
    const open = Number.isInteger(sub) ? await openSubmission(env.JOURNALS!, sub) : null;
    if (!open) return problem(404, "not_found", "No such open submission.");
    const d = body?.dossier as { paper?: { authors_orcid?: unknown } } | undefined;
    const authors = Array.isArray(d?.paper?.authors_orcid) ? d.paper.authors_orcid : [];
    if (!authors.includes(open.orcid)) return problem(400, "author", "A submission's dossier names its submitter among the authors.");
  }
  const route = body?.route === undefined ? "authors" : ROUTES.find((r) => r === body.route);
  if (!route || (sub !== null && route !== "authors")) return problem(400, "bad_route", "A dossier goes to its authors, or is a registry or a training one; a submission always goes to its authors.");
  const res = await keepDossier(env.JOURNALS!, body?.dossier, t, [], route);
  if (sub !== null && res.status === 200) {
    const kept = (await res.clone().json()) as { id: number };
    await linkDossier(env.JOURNALS!, env, sub, kept.id, new URL(request.url).origin, t);
  }
  return res;
}

export async function macZenodo(request: Request, env: JournalsEnv): Promise<Response> {
  if (!(await fromMac(request, env))) return notMac();
  const body = await readJson(request, 2048);
  const id = typeof body?.report === "string" ? body.report : "";
  const doi = typeof body?.doi === "string" ? body.doi.trim() : "";
  if (!REPORT_ID.test(id) || !DOI.test(doi)) return problem(400, "bad_request", "A report number and a DOI.");
  const r = await env.JOURNALS!.prepare("UPDATE reports SET zenodo_doi = ? WHERE id = ? AND zenodo_doi = ''").bind(doi, id).run();
  if (!r.meta.changes) {
    const row = await env.JOURNALS!.prepare("SELECT zenodo_doi FROM reports WHERE id = ?").bind(id).first<{ zenodo_doi: string }>();
    if (!row) return problem(404, "not_found", "No such report.");
    return problem(409, "already", `This report already has the DOI ${row.zenodo_doi}.`);
  }
  return json({ ok: true, report: id, doi });
}
