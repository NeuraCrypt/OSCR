// OSCR Journals: write to the editors (contact page, contact.ts), and read their answers (account page).
// Signed in with ORCID, the message carries the session's CSRF token. Without signing in, Cloudflare Turnstile
// checks that the writer is a person, only when the journals have a Turnstile key; otherwise the page asks to
// sign in. Texts set as text; the network through app.js only (the Turnstile widget loads its own script).
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const TOPIC = { question: 'A question about the journal', correction: 'An error in a report', appeal: 'An appeal', withdraw: 'Withdraw a submission', press: 'Press', accessibility: 'A page is hard to use', other: 'Something else' };
  const EMAIL = /[^\s@]+@[^\s@]+\.[^\s@]+/;
  let turnstile = null;

  // The Turnstile widget (only for a visitor who does not sign in, and only when the journals have a key).
  function human(siteKey) {
    const box = $('contact-human');
    const w = J.el('div', 'cf-turnstile');
    w.dataset.sitekey = siteKey;
    w.dataset.callback = 'journalsTurnstile';
    window.journalsTurnstile = (token) => { turnstile = token; };
    box.append(J.el('p', 'app-meta', 'A short check from Cloudflare that you are a person.'), w);
    box.hidden = false;
    const s = document.createElement('script');
    s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js';
    s.async = true; s.defer = true;
    document.head.append(s);
  }

  async function open() {
    const [me, info] = await Promise.all([J.whoami(), J.api('/api/contact/info')]);
    const signedIn = !!(me && me.signed_in);
    const visitors = info.ok && info.data.visitors;
    if (!signedIn && !visitors) { $('contact-closed').hidden = false; return; }
    if (!signedIn) human(info.data.turnstile_site_key);
    const q = new URLSearchParams(location.search);
    if (q.get('report')) $('contact-report').value = q.get('report').slice(0, 20);
    if (q.get('topic') && TOPIC[q.get('topic')]) $('contact-topic').value = q.get('topic');
    $('contact-form').hidden = false;
    $('contact-form').addEventListener('submit', (e) => send(e, signedIn));
  }

  async function send(e, signedIn) {
    e.preventDefault();
    const topic = $('contact-topic').value, text = $('contact-text').value.trim(), report = $('contact-report').value.trim();
    const box = $('contact-say');
    if (!topic) { J.say(box, 'Choose what your message is about.', false); return; }
    if (text.length < 30) { J.say(box, 'Write at least 30 characters.', false); return; }
    if (EMAIL.test(text)) { J.say(box, 'Remove the email address from your message. The journal keeps none.', false); return; }
    if (!signedIn && !turnstile) { J.say(box, 'Wait for the check that you are a person, then send again.', false); return; }
    const body = { topic, text, report };
    if (!signedIn) body.turnstile = turnstile;
    const res = await J.api('/api/contact', body);
    if (!res.ok) { J.say(box, J.errorOf(res), false); return; }
    $('contact-form').hidden = true;
    J.say(box, res.data.answer_in_account ? 'Sent. The editors\' answer will appear in your account.' : 'Sent. The editors will read your message.', true);
  }

  // The account page: my messages and the editors' answers.
  async function mine() {
    const res = await J.api('/api/my/messages');
    if (!res.ok || !res.data.messages.length) return;
    const list = $('my-messages');
    for (const m of res.data.messages) {
      const li = J.el('li', 'j-message-queue__item');
      li.append(J.el('p', 'app-meta', TOPIC[m.topic] + (m.report_id ? ', report ' + m.report_id : '') + ', sent on ' + J.date(m.created_at) + '. ' + (m.status === 'closed' ? 'Closed.' : 'Open.')));
      li.append(J.el('p', 'j-message-queue__text', m.text));
      li.append(J.el('p', m.answer ? 'j-message-queue__answer' : 'app-meta', m.answer ? 'The editors\' answer: ' + m.answer : 'No answer yet.'));
      list.append(li);
    }
    $('my-messages-section').hidden = false;
  }

  if ($('contact-form')) open();
  if ($('my-messages')) mine();
})();
