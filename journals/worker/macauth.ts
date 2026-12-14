// The Mac's token (keychain org.oscr.journals-mac = the Worker's secret MAC_TOKEN): what lets the journals'
// own Mac write dossiers and DOIs and take submitted files. Compared in constant time (both sides hashed).
import { sameText, sha256Hex } from "../../website/worker/account/crypto.ts";
import { problem } from "../../website/worker/account/http.ts";
import type { JournalsEnv } from "./env.ts";

export async function fromMac(request: Request, env: JournalsEnv): Promise<boolean> {
  const given = /^Bearer\s+(\S{32,200})$/.exec(request.headers.get("Authorization") ?? "")?.[1] ?? "";
  return !!env.MAC_TOKEN && env.MAC_TOKEN.length >= 32 && !!given && sameText(await sha256Hex(given), await sha256Hex(env.MAC_TOKEN));
}

export const notMac = () => problem(401, "mac_only", "Only the journals' own Mac may do this.");
