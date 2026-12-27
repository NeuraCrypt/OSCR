// OSCR Journals: the application to review. Open to anyone with an ORCID iD, long on purpose: each
// question has its minimum of words, shown and counted as you write. The draft is kept in this browser
// until it is sent.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const DRAFT = 'oscr-journals-application';
  let questions = [], languages = [], hasAddress = false;
  const ticked = () => languages.filter((l) => $('language-' + l).checked);

  function draft() { try { return JSON.parse(localStorage.getItem(DRAFT) || '{}'); } catch (e) { return {}; } }
  function keep() {
    const d = { answers: {}, languages: ticked(), sponsor: $('sponsor').value };
    for (const q of questions) d.answers[q.id] = $('q-' + q.id).value;
    try { localStorage.setItem(DRAFT, JSON.stringify(d)); } catch (e) { /* the page still works */ }
  }

  async function load() {
    const me = await J.whoami(true);
    if (!me || !me.signed_in) { $('apply-out').hidden = false; $('apply-sign-in').href = J.signInUrl(); return; }
    const res = await J.api('/api/apply');
    if (!res.ok) { J.say($('apply-say'), J.errorOf(res), false); return; }
    questions = res.data.questions;
    languages = res.data.languages;
    const mine = res.data.application;
    if (mine && mine.status !== 'pending') {
      J.say($('apply-say'), mine.status === 'accepted' ? 'Your application was accepted.' : 'Your application was not accepted this time.', mine.status === 'accepted');
      return;
    }
    const saved = mine ? { answers: mine.answers, languages: mine.languages, sponsor: mine.sponsor } : draft();
    const root = $('apply-questions');
    for (const q of questions) {
      const tpl = $('question-template').content.firstElementChild.cloneNode(true);
      const label = tpl.querySelector('label'), hint = tpl.querySelector('.eds-c-hint span'), area = tpl.querySelector('textarea'), count = tpl.querySelector('.app-count');
      area.id = 'q-' + q.id; label.htmlFor = area.id; label.textContent = q.label; hint.textContent = q.hint + (q.id === 'hours' ? '' : ' Between ' + q.min + ' and ' + q.max + ' words.');
      area.rows = q.max > 100 ? 8 : 2;
      area.value = (saved.answers && saved.answers[q.id]) || '';
      const tell = () => { if (q.id === 'hours') return; const n = J.words(area.value); count.textContent = n + ' words (' + q.min + ' to ' + q.max + ').'; count.classList.toggle('is-short', n < q.min || n > q.max); };
      area.addEventListener('input', () => { tell(); keep(); });
      tell();
      if (q.id === 'exercise') root.append($('exercise').content.cloneNode(true));
      root.append(tpl);
    }
    for (const l of languages) {
      $('language-' + l).checked = (saved.languages || []).includes(l);
      $('language-' + l).addEventListener('change', keep);
    }
    $('sponsor').value = saved.sponsor || '';
    $('sponsor').addEventListener('input', keep);
    // An address only while the journals can send the message it is for.
    $('apply-email-field').hidden = !res.data.mail;
    hasAddress = !!(mine && mine.mail);
    if (hasAddress) $('apply-email-hint').textContent = 'The journals have your address for the editors\' decision. Leave this empty to keep it, or write another one.';
    $('apply-withdraw').hidden = !mine;
    if (mine) J.say($('apply-say'), 'Your application was sent on ' + J.date(mine.submitted_at) + '. You may improve it until the editors decide.', true);
    $('apply-form').hidden = false;
  }

  $('apply-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const body = { answers: {}, languages: ticked(), sponsor: $('sponsor').value.trim(), consents: {} };
    const address = $('apply-email').value.trim();
    if (address || !hasAddress) body.email = address;
    for (const q of questions) body.answers[q.id] = $('q-' + q.id).value;
    for (const c of ['honour', 'term', 'signed', 'public']) body.consents[c] = $('consent-' + c).checked;
    const res = await J.api('/api/apply', body);
    if (!res.ok) { J.say($('apply-say'), J.errorOf(res), false); $('apply-say').scrollIntoView(); return; }
    try { localStorage.removeItem(DRAFT); } catch (e) { /* nothing kept */ }
    if (address) hasAddress = true;
    $('apply-withdraw').hidden = false;
    J.say($('apply-say'), 'Your application is sent. The editors read every application; the answer appears on your account page' + (hasAddress ? ', and you get one message about it.' : ': come back in a few days to read it.'), true);
    $('apply-say').scrollIntoView();
  });

  // The application taken back while it waits: deleted from the journals; the text stays in this browser as a draft.
  $('apply-withdraw').addEventListener('click', async () => {
    keep();
    const res = await J.api('/api/apply/withdraw', {});
    if (!res.ok) { J.say($('apply-say'), J.errorOf(res), false); $('apply-say').scrollIntoView(); return; }
    hasAddress = false;
    $('apply-withdraw').hidden = true;
    J.say($('apply-say'), 'Your application is withdrawn and deleted. Your answers are still a draft in this browser.', true);
    $('apply-say').scrollIntoView();
  });
  load();
})();
