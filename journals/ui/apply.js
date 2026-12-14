// OSCR Journals: the application to review. Open to anyone with an ORCID iD, long on purpose: each
// question has its minimum of words, shown and counted as you write. The draft is kept in this browser
// until it is sent.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const DRAFT = 'oscr-journals-application';
  let questions = [];

  function draft() { try { return JSON.parse(localStorage.getItem(DRAFT) || '{}'); } catch (e) { return {}; } }
  function keep() {
    const d = { answers: {}, sponsor: $('sponsor').value };
    for (const q of questions) d.answers[q.id] = $('q-' + q.id).value;
    try { localStorage.setItem(DRAFT, JSON.stringify(d)); } catch (e) { /* the page still works */ }
  }

  async function load() {
    const me = await J.whoami(true);
    if (!me || !me.signed_in) { $('apply-out').hidden = false; $('apply-sign-in').href = J.signInUrl(); return; }
    const res = await J.api('/api/apply');
    if (!res.ok) { J.say($('apply-say'), J.errorOf(res), false); return; }
    questions = res.data.questions;
    const mine = res.data.application;
    if (mine && mine.status !== 'pending') {
      J.say($('apply-say'), mine.status === 'accepted' ? 'Your application was accepted.' : 'Your application was not accepted this time.', mine.status === 'accepted');
      return;
    }
    const saved = mine ? { answers: mine.answers, sponsor: mine.sponsor } : draft();
    const root = $('apply-questions');
    for (const q of questions) {
      const tpl = $('question-template').content.firstElementChild.cloneNode(true);
      const label = tpl.querySelector('label'), hint = tpl.querySelector('.eds-c-hint span'), area = tpl.querySelector('textarea'), count = tpl.querySelector('.app-count');
      area.id = 'q-' + q.id; label.htmlFor = area.id; label.textContent = q.label; hint.textContent = q.hint + ' Between ' + q.min + ' and ' + q.max + ' words.';
      area.rows = q.max > 100 ? 8 : 2;
      area.value = (saved.answers && saved.answers[q.id]) || '';
      const tell = () => { const n = J.words(area.value); count.textContent = n + ' words (' + q.min + ' to ' + q.max + ').'; count.classList.toggle('is-short', n < q.min || n > q.max); };
      area.addEventListener('input', () => { tell(); keep(); });
      tell();
      if (q.id === 'exercise') root.append($('exercise').content.cloneNode(true));
      root.append(tpl);
    }
    $('sponsor').value = saved.sponsor || '';
    $('sponsor').addEventListener('input', keep);
    if (mine) J.say($('apply-say'), 'Your application was sent on ' + J.date(mine.submitted_at) + '. You may improve it until the editors decide.', true);
    $('apply-form').hidden = false;
  }

  $('apply-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const body = { answers: {}, sponsor: $('sponsor').value.trim(), consents: {} };
    for (const q of questions) body.answers[q.id] = $('q-' + q.id).value;
    for (const c of ['honour', 'term', 'signed', 'public']) body.consents[c] = $('consent-' + c).checked;
    const res = await J.api('/api/apply', body);
    if (!res.ok) { J.say($('apply-say'), J.errorOf(res), false); $('apply-say').scrollIntoView(); return; }
    try { localStorage.removeItem(DRAFT); } catch (e) { /* nothing kept */ }
    J.say($('apply-say'), 'Your application is sent. The editors read every application; the answer appears on your account page.', true);
    $('apply-say').scrollIntoView();
  });
  load();
})();
