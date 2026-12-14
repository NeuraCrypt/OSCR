// Free text as the journals keep it: no email address (the owner's rule: none is ever displayed), no
// control character, a length bound; and the word counts the review's rules ask for.
import { maskEmails } from "../../website/worker/forge/mask.ts";

/** Words, as the page counts them (review.js `words`). */
export const words = (s: string): number => (s.trim().match(/\S+/g) ?? []).length;

/** A text from a form: a string, trimmed, its addresses masked, its control characters (but new lines)
 *  removed; "" when it is not a string. */
export function clean(value: unknown, max: number): string {
  if (typeof value !== "string") return "";
  const t = maskEmails(value)
    .replace(/[\u0000-\u0009\u000b-\u001f\u007f-\u009f\u200b-\u200f\u2028-\u202e\u2066-\u2069]/g, " ")
    .trim();
  return Array.from(t).slice(0, max).join("");
}

/** An open licence: the paper's own words may be shown in public (decision D1). */
export const openLicence = (licence: unknown): boolean => typeof licence === "string" && /\bcc[ -]?(?:by|0)\b/i.test(licence);
