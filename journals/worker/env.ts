// OSCR Journals' Worker: what it reads from its environment. Cloudflare secrets in production
// (`wrangler secret put`, tools/setup_journals.sh), a gitignored .dev.vars locally; none is ever in the
// repository. The sign-in reuses the registry's own modules (website/worker/account/), with this
// application's own database and its own cookies (another host, so another cookie jar).
import type { D1Database } from "../../website/worker/account/types.ts";

export type { D1Database };

export interface JournalsEnv {
  /** The journals' database, `oscr_journals` (migrations/d1-journals/). */
  JOURNALS?: D1Database;
  /** Signs the sign-in's state cookie and derives the CSRF tokens. At least 32 characters. */
  SESSION_KEY?: string;
  ORCID_CLIENT_ID?: string;
  ORCID_CLIENT_SECRET?: string;
  /** https://sandbox.orcid.org (the default) or https://orcid.org. */
  ORCID_ISSUER?: string;
  ORCID_PKCE?: string;
  /** The editors' ORCID iDs, comma separated: the only people who upload dossiers, assign reviewers,
   *  admit candidates and publish reports. */
  EDITOR_ORCIDS?: string;
  /** The token the Mac sends to write back a report's Zenodo DOI (journals/worker/mac.ts). */
  MAC_TOKEN?: string;
  /** The submitted files, until the Mac takes them (Workers KV, free plan; journals/worker/submit.ts). */
  FILES?: KVStore;
  /** Resend's API key (a secret) and the sender, e.g. "OSCR Journals <journals@openscicode.org>" (a var):
   *  both set, the authors who submit get their three emails (journals/worker/mail.ts). */
  RESEND_API_KEY?: string;
  MAIL_FROM?: string;
  /** Cloudflare Turnstile (free): the site key (public) and the secret, both set by the owner. Without them,
   *  only a signed-in person can use the contact form (contact.ts). */
  TURNSTILE_SITE_KEY?: string;
  TURNSTILE_SECRET_KEY?: string;
  /** Tests only: a stand-in for Turnstile's verification address. */
  TURNSTILE_VERIFY_URL?: string;
  /** Tests only: a stand-in for Resend's address. */
  RESEND_API?: string;
  /** The built pages (journals/ui/dist). */
  ASSETS?: { fetch(request: Request): Promise<Response> };
}

/** The part of a Workers KV namespace the journals use. */
export interface KVStore {
  put(key: string, value: ArrayBuffer): Promise<void>;
  get(key: string, type: "arrayBuffer"): Promise<ArrayBuffer | null>;
  delete(key: string): Promise<void>;
}

export const now = () => Math.floor(Date.now() / 1000);
export const DAY = 86_400;
