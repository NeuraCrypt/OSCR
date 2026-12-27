// OSCR Journals: the editor's desk. Upload a dossier made on the Mac (`oscr findings dossier`), move it from
// the authors to the reviewers, assign reviewers, read every answer side by side, publish the report.
// Read the applications and decide them. Only an editor (EDITOR_ORCIDS) gets answers from these routes.
// Every text is set as text.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const STATUS = { authors: 'With the authors', review: 'Open for review', decided: 'Decided', published: 'Published' };
  const NEXT = { authors: ['review', 'Open it for review'], review: ['decided', 'Close the review'] };
  let cohortList = [];

  function button(text, onClick, variant) {
    const b = J.el('button', 'eds-c-button' + (variant ? ' eds-c-button--' + variant : ''), text);
    b.type = 'button';
    b.addEventListener('click', onClick);
    return b;
  }
  function field(label, input) {
    const box = J.el('div', 'eds-c-form__field');
    const l = J.el('label', 'eds-c-label', label);
    input.id = input.id || 'f-' + Math.random().toString(36).slice(2);
    l.htmlFor = input.id;
    box.append(l, input);
    return box;
  }
  function input(cls) { const i = J.el('input', 'eds-c-form__input' + (cls ? ' ' + cls : '')); return i; }

  async function dossiers() {
    const res = await J.api('/api/editor/dossiers');
    const body = $('editor-dossiers');
    body.replaceChildren();
    // What waits for the editor first: two finished reviews (to close), then a closed review (to publish).
    const waits = (d) => (d.route !== 'training' && d.status === 'review' && d.finished >= 2 ? 2 : d.status === 'decided' ? 1 : 0);
    for (const d of ((res.ok && res.data.dossiers) || []).sort((a, b) => waits(b) - waits(a))) {
      const tr = J.el('tr');
      const t = J.el('td');
      t.append(J.link('#dossier-' + d.id, d.title || d.doi));
      t.querySelector('a').addEventListener('click', (ev) => { ev.preventDefault(); open(d.id); });
      tr.append(J.el('td', '', String(d.id)), t, J.el('td', '', d.route === 'training' ? 'Training paper' : (STATUS[d.status] || d.status) + (d.route === 'registry' ? ' (from the registry)' : '') + (waits(d) === 2 ? ': close the review' : waits(d) ? ': publish the report' : '')),
        J.el('td', '', d.route === 'training' ? d.training + ' trainees' : d.reviewers + ' assigned, ' + d.finished + ' finished'), J.el('td', '', String(d.author_replies)),
        J.el('td', '', d.report || ''));
      body.append(tr);
    }
    $('editor-dossiers-none').hidden = body.children.length > 0;
  }

  const SUB = { waiting_file: 'no file', received: 'file waiting for the Mac', taken: 'the Mac is reading it', dossier: 'dossier made', closed: 'closed' };
  async function submissions() {
    const res = await J.api('/api/editor/submissions');
    const body = $('editor-submissions');
    body.replaceChildren();
    for (const s of (res.ok && res.data.submissions) || []) {
      const tr = J.el('tr');
      const who = J.el('td');
      who.append(J.link('https://orcid.org/' + s.orcid, s.display_name || s.orcid));
      const paper = J.el('td', '', s.title);
      paper.append(J.el('span', 'app-meta', ' ' + s.repo + (s.doi ? ', doi:' + s.doi : '')));
      tr.append(J.el('td', '', String(s.id)), paper, who,
        J.el('td', '', s.file_type ? s.file_type.toUpperCase() + ', ' + Math.round(s.file_bytes / 1024) + ' KB' : ''),
        J.el('td', '', (SUB[s.status] || s.status) + (s.note ? ': ' + s.note : '')), J.el('td', '', s.dossier_id ? String(s.dossier_id) : ''));
      body.append(tr);
    }
    $('editor-submissions-none').hidden = body.children.length > 0;
  }

  async function open(id) {
    const res = await J.api('/api/editor/dossier/' + id);
    const root = $('editor-dossier');
    root.replaceChildren();
    root.hidden = false;
    if (!res.ok) { root.append(J.el('p', 'app-say is-error', J.errorOf(res))); return; }
    const v = res.data, d = v.dossier, say = J.el('p', 'app-say');
    say.hidden = true;
    root.append(J.el('h2', 'section-title', 'Dossier ' + id + ': ' + (d.paper.title || d.paper.doi)));
    root.append(J.el('p', 'app-meta', 'DOI ' + d.paper.doi + '. ' + (STATUS[v.status] || v.status) + '. ' + (v.route === 'authors' ? 'Authors\' answers until ' + J.date(v.authors_due) : v.route === 'training' ? 'A training paper: never decided, never published' : 'The authors may answer until you close the review') + '. ' + d.cards.length + ' questions, ' + d.facts.length + ' facts.'));
    root.append(say);
    const act = async (path, body, done) => {
      const r = await J.api(path, body);
      if (!r.ok) { J.say(say, J.errorOf(r), false); return; }
      if (done) J.say(say, done(r.data), true);
      await dossiers();
      await open(id);
    };
    if (NEXT[v.status] && v.route !== 'training') root.append(button(NEXT[v.status][1], () => act('/api/editor/status', { dossier: id, status: NEXT[v.status][0] })));

    // Assign a reviewer by ORCID iD (a reviewer in term, never an author of the paper). A training review
    // (one of the 3 supervised ones a new reviewer does first) may be on any dossier, even a published one.
    {
      const who = input('app-orcid');
      who.placeholder = '0000-0000-0000-0000';
      const training = J.el('input');
      training.type = 'checkbox';
      training.id = 'assign-training';
      const tl = J.el('label', 'app-check', ' A training review (never counted, never published)');
      tl.prepend(training);
      const open = v.status === 'authors' || v.status === 'review';
      if (!open || v.route === 'training') { training.checked = true; training.disabled = true; }
      const box = J.el('div', 'app-inline');
      box.append(field('Assign a reviewer (ORCID iD)', who), tl,
        button('Assign', () => act('/api/editor/assign', { dossier: id, orcid: who.value.trim(), training: training.checked }, (x) => (x.training ? 'Training review assigned' : 'Assigned') + ', due on ' + J.date(x.due_at) + '.'), 'secondary'));
      root.append(box);
    }

    // The authors' replies.
    root.append(J.el('h3', '', 'The authors\' answers'));
    if (!v.author_replies.length) root.append(J.el('p', 'app-meta', 'No answer from the authors.'));
    const ul = J.el('ul');
    for (const a of v.author_replies) {
      const li = J.el('li');
      const f = a.fact && d.facts.find((x) => x.id === a.fact);
      li.append(J.el('strong', '', (f ? f.setting : 'The whole dossier') + ', ' + (a.display_name || a.orcid) + ': '), document.createTextNode(a.text));
      ul.append(li);
    }
    root.append(ul);

    // Each reviewer: answers question by question, flags, assessment, score.
    root.append(J.el('h3', '', 'The reviewers' + (v.agreement != null ? ' (they gave the same answer to ' + v.agreement + ' % of the questions both could judge)' : '')));
    if (!v.reviewers.length) root.append(J.el('p', 'app-meta', 'No reviewer assigned yet.'));
    for (const r of v.reviewers) {
      const s = J.el('section', 'app-review');
      s.append(J.el('h4', '', (r.display_name || r.orcid) + ', ORCID ' + r.orcid + (r.training ? ' (training review)' : '')));
      s.append(J.el('p', 'app-meta', 'Assigned on ' + J.date(r.assigned_at) + ', due on ' + J.date(r.due_at) + '. ' + r.answers.length + ' of ' + d.cards.length + ' questions answered.'
        + (r.score && r.score.score != null ? ' Score from the answers: ' + r.score.score + ' / 100.' : '')));
      const table = J.el('table', 'findings');
      const head = J.el('tr');
      head.append(J.el('th', '', 'Question'), J.el('th', '', 'Answer'), J.el('th', '', 'Why'), J.el('th', '', 'Time'));
      table.append(head);
      for (const c of d.cards) {
        const a = r.answers.find((x) => x.card === c.id);
        const o = a && c.options.find((x) => x.value === a.answer);
        const tr = J.el('tr');
        tr.append(J.el('td', '', c.question), J.el('td', '', o ? o.label : (a ? a.answer : 'not answered')), J.el('td', '', a ? a.justification : ''),
          J.el('td', '', a && a.opened_at ? Math.max(0, Math.round((a.recorded_at - a.opened_at) / 60)) + ' min' : ''));
        table.append(tr);
      }
      s.append(table);
      for (const f of r.flags) {
        const fact = d.facts.find((x) => x.id === f.fact);
        s.append(J.el('p', '', 'Says the machine is wrong on ' + (fact ? fact.setting.toLowerCase() : f.fact) + ': ' + (f.why || '(no reason given)')));
      }
      if (r.review) {
        s.append(J.el('p', '', 'Assessment, signed ' + r.review.signed_name + ' on ' + J.date(r.review.finished_at) + ': ' + r.review.assessment));
        if (r.review.missed) s.append(J.el('p', '', 'Problems the machine missed: ' + r.review.missed));
      } else s.append(J.el('p', 'app-meta', 'Not finished.'));
      if (r.training) {
        // The editor's note to the trainee: shown to them only.
        const note = J.el('textarea', 'eds-c-form__input');
        note.rows = 3; note.value = r.feedback || '';
        s.append(field('Your note to this reviewer (only they read it)', note),
          button('Send the note', () => act('/api/editor/feedback', { dossier: id, orcid: r.orcid, text: note.value }, () => 'Note sent.'), 'secondary'));
      }
      root.append(s);
    }

    // Publish, once decided.
    if (v.status === 'decided') {
      root.append(J.el('h3', '', 'Publish the report'));
      const level = J.el('select', 'eds-c-form__input');
      for (const [val, text] of [['2', 'Level 2, code peer reviewed (needs two finished reviews)'], ['1', 'Level 1, machine-checked']]) {
        const o = J.el('option', '', text); o.value = val; level.append(o);
      }
      const summary = J.el('textarea', 'eds-c-form__input');
      summary.rows = 6;
      const count = J.el('p', 'app-meta', '0 words (at least 30).');
      summary.addEventListener('input', () => { count.textContent = J.words(summary.value) + ' words (at least 30).'; });
      root.append(field('Level', level), field('The editor\'s summary, published with your name', summary), count,
        button('Publish the report', () => act('/api/editor/publish', { dossier: id, level: Number(level.value), summary: summary.value }, (x) => 'Published as ' + x.report + '.')));
    }
    root.scrollIntoView();
  }

  async function upload(ev) {
    const file = ev.target.files && ev.target.files[0];
    if (!file) return;
    let dossier;
    try { dossier = JSON.parse(await file.text()); } catch (e) { J.say($('upload-say'), 'This file is not JSON.', false); return; }
    const res = await J.api('/api/editor/dossier', { dossier });
    if (!res.ok) { J.say($('upload-say'), J.errorOf(res), false); return; }
    J.say($('upload-say'), 'Dossier ' + res.data.id + ' is with the authors until ' + J.date(res.data.authors_due) + '.', true);
    ev.target.value = '';
    await dossiers();
  }

  async function cohorts() {
    const res = await J.api('/api/editor/cohorts');
    cohortList = (res.ok && res.data.cohorts) || [];
    const ul = $('editor-cohorts');
    ul.replaceChildren();
    for (const c of cohortList) ul.append(J.el('li', '', c.name + ' (' + c.id + '), ' + c.people + ' people, opened on ' + J.date(c.opens_at) + '.'));
    $('editor-cohorts-none').hidden = cohortList.length > 0;
  }

  async function applications() {
    const res = await J.api('/api/editor/applications');
    const root = $('editor-applications');
    root.replaceChildren();
    const list = (res.ok && res.data.applications) || [];
    $('editor-applications-none').hidden = list.length > 0;
    for (const a of list) {
      const s = J.el('details', 'app-application');
      s.open = a.status === 'pending';
      s.append(J.el('summary', '', (a.display_name || a.orcid) + ', ORCID ' + a.orcid + ': ' + a.status + ', sent on ' + J.date(a.submitted_at) + (a.sponsor ? ', sponsored by ' + a.sponsor : '') + '.'));
      const dl = J.el('dl', 'app-answers');
      for (const [k, text] of Object.entries(a.answers)) dl.append(J.el('dt', '', k), J.el('dd', '', text));
      dl.append(J.el('dt', '', 'languages'), J.el('dd', '', a.languages.join(', ') || 'not asked when this application was sent'));
      s.append(dl);
      if (a.status === 'pending') {
        s.append(J.el('p', 'app-meta', a.mail ? 'This candidate gets one message with your decision.' : 'This candidate left no address: they read your decision on their account page.'));
        const say = J.el('p', 'app-say');
        say.hidden = true;
        const pick = J.el('select', 'eds-c-form__input');
        for (const c of cohortList) { const o = J.el('option', '', c.name); o.value = c.id; pick.append(o); }
        const note = J.el('textarea', 'eds-c-form__input');
        note.rows = 2;
        const decide = async (decision) => {
          const r = await J.api('/api/editor/decide', { orcid: a.orcid, decision, cohort: pick.value, note: note.value });
          if (!r.ok) { J.say(say, J.errorOf(r), false); return; }
          await applications(); await cohorts();
        };
        s.append(field('Cohort, if accepted', pick), field('A note kept with the decision (not shown to the candidate)', note), say,
          button('Accept as a reviewer for 6 months', () => decide('accepted')), button('Decline', () => decide('declined'), 'secondary'));
        if (!cohortList.length) s.append(J.el('p', 'app-meta', 'Create a cohort below before you accept anyone.'));
      } else if (a.note) s.append(J.el('p', 'app-meta', 'Note: ' + a.note));
      root.append(s);
    }
  }

  async function load() {
    const me = await J.whoami(true);
    if (!me || !me.signed_in) { $('editor-out').hidden = false; $('editor-sign-in').href = J.signInUrl(); return; }
    if (!me.editor) { J.say($('editor-say'), 'This page is for the editors. Your ORCID iD is not on their list.', false); return; }
    $('editor-in').hidden = false;
    $('upload').addEventListener('change', upload);
    $('cohort-form').addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const r = await J.api('/api/editor/cohort', { id: $('cohort-id').value.trim(), name: $('cohort-name').value.trim() });
      if (!r.ok) { J.say($('cohort-say'), J.errorOf(r), false); return; }
      J.say($('cohort-say'), 'Cohort created.', true);
      await cohorts(); await applications();
    });
    await dossiers();
    await submissions();
    await cohorts();
    await applications();
  }
  load();
})();
