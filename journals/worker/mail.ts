// The journals' only emails: to an author who submitted a paper and gave an address for it (the owner's
// decision of 2026-12-14), three messages at most a submission: received, dossier ready for the authors'
// answers, and the end (report published, or the submission closed); and to a candidate reviewer who gave an
// address, one message: the editors' decision. Plain text, no tracking, no link
// that is not the journals' own. Sent through Resend's API (free plan: 3,000 a month, 100 a day); without
// its key (RESEND_API_KEY) or a sender (MAIL_FROM), nothing is sent and the site says so.
import type { JournalsEnv } from "./env.ts";

export const EMAIL = /^[^\s@<>()",;:]{1,64}@[A-Za-z0-9.-]{1,180}\.[A-Za-z]{2,24}$/;

export const mailReady = (env: JournalsEnv) => !!env.RESEND_API_KEY && !!env.MAIL_FROM;

/** Sends one message; true when Resend took it. A failure never stops what the journals were doing. */
export async function sendMail(env: JournalsEnv, to: string, subject: string, text: string): Promise<boolean> {
  if (!mailReady(env) || !EMAIL.test(to)) return false;
  try {
    const r = await fetch(env.RESEND_API ?? "https://api.resend.com/emails", {
      method: "POST",
      headers: { Authorization: `Bearer ${env.RESEND_API_KEY}`, "Content-Type": "application/json" },
      body: JSON.stringify({ from: env.MAIL_FROM, to: [to], subject, text }),
    });
    return r.ok;
  } catch {
    return false;
  }
}

const sign = (name: string) => `\n\n${name}\nThis message was sent because you submitted a paper and asked to hear about it. The journals keep your address for this submission only, and delete it after the last message.`;

const signApplicant = (name: string) => `\n\n${name}\nThis message was sent because you applied to review and asked to be told of the decision. The journals have deleted your address.`;

export const messages = {
  accepted: (name: string, origin: string) => ({
    subject: `${name}: your application is accepted`,
    text: `The editors have accepted your application: you are a reviewer for 6 months.\n\nSign in with your ORCID iD at ${origin}/account.html and ask for your first training review. You choose when: a paper is yours for 21 days from the day you ask for it.` + signApplicant(name),
  }),
  declined: (name: string, origin: string) => ({
    subject: `${name}: your application to review`,
    text: `The editors have read your application, and did not accept it this time. Thank you for the time you gave it.\n\nYou can write to them at ${origin}/contact/` + signApplicant(name),
  }),
  received: (name: string, title: string, origin: string) => ({
    subject: `${name}: your submission is received`,
    text: `Your paper "${title}" and its code are received.\n\nNext, the machine compares what the paper says with what the code does. When the review dossier is ready, you will get a second message, and you will have 14 days to answer each finding.\n\nYou can follow it at ${origin}/account.html` + sign(name),
  }),
  ready: (name: string, title: string, origin: string, dossier: number) => ({
    subject: `${name}: the findings on your paper are ready`,
    text: `The machine has compared "${title}" with its code. You have 14 days to answer each finding, for example to say that you fixed something in your repository.\n\nSign in with your ORCID iD at ${origin}/author.html?id=${dossier}` + sign(name),
  }),
  published: (name: string, title: string, origin: string, report: string) => ({
    subject: `${name}: the report on your paper is published`,
    text: `The report on "${title}" is published as ${report}.\n\nRead it at ${origin}/reports/${encodeURIComponent(report)}/\nIts badge, for your repository's README: ${origin}/badge/${encodeURIComponent(report)}.svg` + sign(name),
  }),
  closed: (name: string, title: string, origin: string, note: string) => ({
    subject: `${name}: your submission could not be reviewed`,
    text: `Your submission "${title}" could not be reviewed.\n\n${note}\n\nYou can submit again at ${origin}/submit.html` + sign(name),
  }),
};
