// What the Mac writes back: the Zenodo DOI of a published report (`oscr journals deposit`). The Mac holds a
// token in its keychain (org.oscr.journals-mac); the Worker holds the same token as the secret MAC_TOKEN.
// Nothing else is written this way, and a DOI once set is never changed.
//
//   POST /api/mac/zenodo   Authorization: Bearer <token>   {report, doi}

import { sameText, sha256Hex } from "../../website/worker/account/crypto.ts";
import { readJson } from "../../website/worker/account/guard.ts";
import { json, problem } from "../../website/worker/account/http.ts";
import type { JournalsEnv } from "./env.ts";

const REPORT_ID = /^OSCR-CR-\d{4}-\d{4}$/;
const DOI = /^10\.\d{4,9}\/[^\s]{1,200}$/;

export async function macZenodo(request: Request, env: JournalsEnv): Promise<Response> {
  const given = /^Bearer\s+(\S{32,200})$/.exec(request.headers.get("Authorization") ?? "")?.[1] ?? "";
  // Both sides hashed first: the comparison takes the same time whatever the token's length.
  if (!env.MAC_TOKEN || env.MAC_TOKEN.length < 32 || !given || !sameText(await sha256Hex(given), await sha256Hex(env.MAC_TOKEN))) {
    return problem(401, "mac_only", "Only the journals' own Mac may write here.");
  }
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
