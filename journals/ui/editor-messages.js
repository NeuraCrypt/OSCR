// OSCR Journals: the editors read and answer the messages sent from the contact page (editor-messages.html,
// contact.ts). Texts set as text; the network through app.js only.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const TOPIC = { question: 'A question about the journal', correction: 'An error in a report', appeal: 'An appeal', withdraw: 'Withdraw a submission', press: 'Press', accessibility: 'A page is hard to use', other: 'Something else' };

  async function answer(m, area, close, li) {
    const res = await J.api('/api/editor/message', { id: m.id, answer: area.value.trim(), close });
    J.say($('messages-say'), res.ok ? (close ? 'Answered and closed.' : 'Answer saved. The message stays open.') : J.errorOf(res), res.ok);
    if (res.ok && close) li.classList.add('is-closed');
  }

  function item(m) {
    const li = J.el('li', 'j-message-queue__item' + (m.status === 'closed' ? ' is-closed' : ''));
    const who = m.orcid ? (m.name || 'A signed-in person') + ', ORCID ' + m.orcid : 'A visitor who did not sign in (no private answer possible)';
    li.append(J.el('p', 'app-meta', TOPIC[m.topic] + (m.report_id ? ', report ' + m.report_id : '') + '. ' + who + '. Sent on ' + J.date(m.created_at) + '.' + (m.status === 'closed' ? ' Closed on ' + J.date(m.closed_at) + '.' : '')));
    li.append(J.el('p', 'j-message-queue__text', m.text));
    const id = 'answer-' + m.id;
    const label = J.el('label', 'eds-c-form__label', m.orcid ? 'Your answer (the person reads it in their account)' : 'A note (nobody reads it but the editors)');
    label.htmlFor = id;
    const area = J.el('textarea');
    area.id = id; area.rows = 4; area.maxLength = 4000; area.value = m.answer || '';
    const save = J.el('button', 'eds-c-button eds-c-button--tertiary', 'Save, keep open');
    const close = J.el('button', 'eds-c-button eds-c-button--primary', 'Save and close');
    save.type = 'button'; close.type = 'button';
    save.addEventListener('click', () => answer(m, area, false, li));
    close.addEventListener('click', () => answer(m, area, true, li));
    const row = J.el('p');
    row.append(save, document.createTextNode(' '), close);
    li.append(label, area, row);
    return li;
  }

  async function load() {
    const res = await J.api('/api/editor/messages');
    if (!res.ok) { J.say($('messages-say'), J.errorOf(res), false); return; }
    const list = $('messages-list');
    for (const m of res.data.messages) list.append(item(m));
    $('messages-none').hidden = list.children.length > 0;
  }
  load();
})();
