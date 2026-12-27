// OSCR Journals, phase 3: the structured review page (review.html).
// 1. What the machine checked: every value of the paper compared with the code, with its evidence. The
//    reviewer does not redo this work; they may mark a fact "the machine is wrong here", with a reason.
// 2. The reviewer's judgement: questions a machine cannot answer for the researcher (does a difference change a
//    result, is a step missing, is the method right, can the analysis be redone), one at a time, each with an
//    answer and a written justification. The time on each question is kept; everything is saved in this browser.
// 3. The end: the score, a signed assessment, the problems the machine missed, the review as a PDF to download
//    (made in this browser by reviewpdf.js; offline, also the review as a data file, JSON).
// Two modes. Online (review.html?id=N, signed in, the dossier assigned to you): the journals' server keeps
// each answer once recorded (it can never be changed), times each question by its own clock, and receives the
// signed review; the authors' answers are shown beside the facts. Offline (the example, or a dossier file):
// everything stays in this browser and the review is a file to download (a PDF, and the data file).
// No dependency, and every text of the dossier is set as text, never as HTML.
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const FORMAT = 'oscr-journals-dossier-2';
  const words = (s) => (s.trim().match(/\S+/g) || []).length;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const GROUPS = [
    ['gap', 'Differences the machine found'],
    ['not_found', 'Not sure: the paper\'s value was not found in the code'],
    ['match', 'The same in the paper and in the code'],
    ['missing', 'Stated in the paper, no code found for it'],
    ['undocumented', 'In the code, never stated in the paper'],
  ];
  const NAMES = { impact: 'Does it change a result?', missing: 'Is a step missing?', method: 'Is the method right?', reproducible: 'Can it be redone?' };

  let dossier = null, state = null, current = 0, shownAt = 0;
  // Online mode: {id, open: is the dossier open for review, replies: the authors' answers by fact}.
  let server = null;
  const J = window.journals;
  const opened = new Set();
  const factOf = (id) => dossier.facts.find((f) => f.id === id);

  // ---- Loading: the dossier named in the address (same site only), a file the reviewer opens, or the example.
  function load() {
    const id = Number(new URLSearchParams(location.search).get('id'));
    if (id && J) return online(id);
    const named = new URLSearchParams(location.search).get('dossier');
    if (named) {
      let url;
      try { url = new URL(named, location.href); } catch (e) { return fail('The dossier address is not valid.'); }
      if (url.origin !== location.origin) return fail('A dossier is read from this site only.');
      fetch(url).then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.status)))).then(start, () => fail('The dossier could not be read.'));
      return;
    }
    start(JSON.parse($('demo-dossier').textContent));
  }
  $('open-file').addEventListener('change', (ev) => {
    const f = ev.target.files[0];
    if (!f) return;
    const r = new FileReader();
    r.onload = () => { try { start(JSON.parse(r.result)); } catch (e) { fail('This file is not a review dossier.'); } };
    r.readAsText(f);
  });
  async function online(id) {
    const me = await J.whoami(true);
    if (!me || !me.signed_in) {
      fail('Sign in with your ORCID iD to open this review.');
      const a = J.link(J.signInUrl(), 'Sign in');
      $('load-error-text').append(' ', a);
      return;
    }
    const res = await J.api('/api/review/' + id);
    if (!res.ok) return fail(J.errorOf(res));
    const v = res.data;
    server = { id, open: v.open, replies: {}, training: !!v.training };
    for (const r of v.author_replies) (server.replies[r.fact] = server.replies[r.fact] || []).push(r.text);
    // What the server holds wins over this browser: an answer recorded there is final.
    const answers = {};
    for (const a of v.answers) answers[a.card] = { answer: a.answer, justification: a.justification, seconds: a.opened_at ? a.recorded_at - a.opened_at : 0, recorded: new Date(a.recorded_at * 1000).toISOString() };
    const flags = {};
    for (const f of v.flags) flags[f.fact] = { wrong: true, why: f.why };
    start(v.dossier, { answers, flags, review: v.review, name: me.person.name || '' });
    $('clear').hidden = true;
    $('side-keep').textContent = 'Each answer you record is kept by the journals and can never be changed. Your drafts stay in this browser until you record them.';
    $('open-file').closest('.review-open').hidden = true;
    if (v.training) {
      $('review-status').hidden = false;
      $('review-status').textContent = 'A training review: the editor reads it and writes you a note. It never counts in a report and is never published.'
        + (v.feedback ? ' The editor\'s note: ' + v.feedback : '');
    }
    if (!server.open) {
      $('review-status').hidden = false;
      $('review-status').textContent = v.status === 'authors'
        ? 'The authors are still answering the machine\'s findings. You may read the dossier now; you answer once the editor opens it for review.'
        : 'This dossier is closed: the editor has decided. You can read your answers.';
    }
    $('give-back').hidden = !!v.review || !server.open;
    if (v.review) {
      $('review-status').hidden = false;
      $('review-status').textContent = (v.training && v.feedback ? 'The editor\'s note: ' + v.feedback + ' ' : '') + 'Your review was finished on ' + J.date(v.review.finished_at) + '. Thank you. ' + (v.training ? 'It is a training review: it is never published.' : 'It is kept by the journals and published with the report.');
    }
  }

  // The reviewer gives the paper back: a conflict of interest, a language they do not read, no time.
  $('give-back-send').addEventListener('click', async () => {
    const reason = document.querySelector('input[name="give-back"]:checked');
    const res = await J.api('/api/review/' + server.id + '/release', { reason: reason ? reason.value : '' });
    if (!res.ok) { J.say($('give-back-say'), J.errorOf(res), false); return; }
    try { localStorage.removeItem(KEY()); } catch (e) { /* nothing kept */ }
    location.href = '/account.html';
  });

  function fail(text) { $('load-error').hidden = false; $('load-error-text').textContent = text; }

  function start(d, fromServer) {
    if (!d || d.format !== FORMAT || !Array.isArray(d.cards) || !Array.isArray(d.facts)) return fail('This file is not a review dossier.');
    dossier = d;
    $('load-error').hidden = true;
    $('demo-banner').hidden = !d.demo;
    $('paper-title').textContent = d.paper.title || d.paper.doi;
    $('paper-meta').textContent = [d.paper.journal, d.paper.published, 'DOI ' + d.paper.doi].filter(Boolean).join('. ') + '.';
    if (/^10\./.test(d.paper.doi)) $('paper-link').href = 'https://doi.org/' + encodeURI(d.paper.doi); else $('paper-link').removeAttribute('href');
    $('min-words').textContent = String(d.rules.justification_min_words);
    $('assessment-range').textContent = d.rules.assessment_words.join(' to ');
    state = restore() || { started: new Date().toISOString(), answers: {}, flags: {}, assessment: '', missed: '', name: '', honour: false };
    state.flags = state.flags || {};
    if (fromServer) {
      // Keep this browser's drafts of questions not yet answered; take every recorded answer from the server.
      for (const id of Object.keys(state.answers)) if (state.answers[id].answer && !fromServer.answers[id]) delete state.answers[id].answer;
      for (const [id, a] of Object.entries(fromServer.answers)) state.answers[id] = a;
      state.flags = fromServer.flags;
      if (!state.name) state.name = fromServer.name;
      if (fromServer.review) Object.assign(state, { assessment: fromServer.review.assessment, missed: fromServer.review.missed, name: fromServer.review.signed_name, honour: true, finished: new Date(fromServer.review.finished_at * 1000).toISOString() });
    }
    $('assessment').value = state.assessment; $('missed').value = state.missed; $('reviewer-name').value = state.name;
    $('honour').checked = state.honour;
    $('download-pdf').hidden = true;
    $('finish').hidden = false;
    if (state.finished && (!server || fromServer && fromServer.review)) ended();
    facts();
    const first = d.cards.findIndex((c) => !(state.answers[c.id] && state.answers[c.id].answer));
    show(first < 0 ? 0 : first);
    $('review').hidden = false;
  }

  // ---- Saving: in this browser only (localStorage), keyed by the paper and the method that made the dossier.
  const KEY = () => 'oscr-journals-review:' + (server ? 'online-' + server.id + ':' : '') + dossier.paper.doi + ':' + dossier.method;
  function save() { try { localStorage.setItem(KEY(), JSON.stringify(state)); $('saved').textContent = (server ? 'Your drafts are saved in this browser; a recorded answer is kept by the journals. ' : 'Saved in this browser at ') + (server ? '' : new Date().toLocaleTimeString() + '.'); } catch (e) { $('saved').textContent = 'This browser does not keep your answers: do not close the page.'; } }
  function restore() { try { return JSON.parse(localStorage.getItem(KEY()) || 'null'); } catch (e) { return null; } }

  // ---- The evidence of one fact: the paper's sentence, the code's lines.
  function evidence(f) {
    const box = el('div', 'review-evidence');
    const paper = el('section', 'review-pane');
    paper.append(el('h4', '', 'The paper says'));
    if (f.paper.sentence) paper.append(highlight(f.paper.sentence, f.paper.says));
    else paper.append(el('p', 'review-hint', 'The machine found no sentence of the paper about this setting.'));
    box.append(paper);
    const code = el('section', 'review-pane');
    code.append(el('h4', '', 'The code does'));
    if (f.code.lines && f.code.lines.length) {
      code.append(el('p', 'review-path', f.code.path + (f.code.line ? ', line ' + f.code.line : '')));
      const ol = el('ol', 'review-lines');
      ol.start = f.code.lines[0].n;
      for (const l of f.code.lines) {
        const li = el('li', l.n === f.code.line ? 'is-read' : '');
        li.append(el('code', '', l.text || ' '));
        ol.append(li);
      }
      code.append(ol);
    } else code.append(el('p', 'review-hint', 'The machine found no line of the code that sets it.'));
    if (f.code.others && f.code.others.length) code.append(el('p', 'review-hint', 'Elsewhere the code also sets ' + f.code.others.join(', ') + '.'));
    box.append(code);
    return box;
  }
  const summary = (f) => f.setting + ': ' + (f.paper.says ? 'paper ' + f.paper.says : 'not in the paper') + ', ' + (f.code.sets ? 'code ' + f.code.sets : 'not in the code');

  // ---- Part 1: what the machine checked, grouped, each fact open on request, each with its "wrong" mark.
  function facts() {
    const root = $('facts');
    root.replaceChildren();
    for (const text of (server && server.replies['']) || []) root.append(el('p', 'review-author', 'The authors wrote about the whole dossier: ' + text));
    for (const [status, title] of GROUPS) {
      const group = dossier.facts.filter((f) => f.status === status);
      if (!group.length) continue;
      root.append(el('h3', 'review-group', title + ' (' + group.length + ')'));
      for (const f of group) {
        const d = el('details', 'review-fact');
        const s = el('summary', '', summary(f));
        d.append(s);
        d.append(el('p', 'review-hint', f.words + (f.model_words ? ' ' + f.model_words : '')));
        d.append(evidence(f));
        for (const text of (server && server.replies[f.id]) || []) d.append(el('p', 'review-author', 'The authors answered: ' + text));
        const flag = state.flags[f.id] || {};
        const box = $('flag-template').content.firstElementChild.cloneNode(true);
        const input = box.querySelector('input'), label = box.querySelector('label');
        input.id = 'wrong-' + f.id; label.htmlFor = input.id; input.checked = !!flag.wrong;
        input.disabled = !!(server && (!server.open || state.finished));
        const why = el('textarea', 'eds-c-form__input review-why');
        why.rows = 2; why.value = flag.why || ''; why.hidden = !flag.wrong; why.disabled = input.disabled;
        why.setAttribute('aria-label', 'Why the machine is wrong here');
        why.placeholder = 'Why? What do the paper and the code really say?';
        const keep = () => { state.flags[f.id] = { wrong: input.checked, why: why.value }; };
        input.addEventListener('change', () => { keep(); why.hidden = !input.checked; mark(s, f); save(); finish(); send(f.id); });
        why.addEventListener('input', () => { keep(); save(); });
        why.addEventListener('change', () => send(f.id));
        d.append(box, why);
        mark(s, f);
        root.append(d);
      }
    }
  }
  // Online: the server keeps the mark and its reason (sent when the box is ticked and when the reason is left).
  async function send(fact) {
    if (!server) return;
    const f = state.flags[fact] || {};
    const res = await J.api('/api/review/' + server.id + '/flag', { fact, wrong: !!f.wrong, why: f.why || '' });
    $('saved').textContent = res.ok ? 'Your mark on this fact is kept by the journals.' : J.errorOf(res);
  }
  function mark(s, f) { s.textContent = summary(f) + ((state.flags[f.id] || {}).wrong ? ' (you marked the machine wrong)' : ''); }

  // ---- Part 2: one question at a time. Time on a question: counted while it is on screen and the page visible.
  function tick() {
    if (!shownAt || !dossier) return;
    const a = entry(dossier.cards[current].id);
    if (!a.answer) a.seconds = (a.seconds || 0) + (Date.now() - shownAt) / 1000;
    shownAt = Date.now();
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden) { tick(); shownAt = 0; if (dossier) save(); } else shownAt = Date.now(); });
  const entry = (id) => (state.answers[id] = state.answers[id] || {});

  function context(c) {
    const box = $('card-context');
    box.replaceChildren();
    if (c.type === 'impact') {
      const f = factOf(c.fact);
      box.append(el('p', 'review-value', summary(f) + '.'), el('p', 'review-hint', f.words + (f.model_words ? ' ' + f.model_words : '')), evidence(f));
    } else if (c.type === 'missing') {
      const missing = (c.facts || []).map(factOf);
      if (missing.length) {
        box.append(el('p', 'review-value', 'The paper states these settings and the machine found no code for them:'));
        const ul = el('ul', 'review-bullets');
        for (const f of missing) { const li = el('li', '', f.setting + ', ' + f.paper.says + ': '); li.append(el('q', '', f.paper.sentence)); ul.append(li); }
        box.append(ul);
      } else box.append(el('p', 'review-value', 'The machine found code for every setting it read in the paper.'));
      box.append(el('p', 'review-hint', 'The machine reads only a few kinds of settings (filters, epochs, baseline, ICA, statistics thresholds). The other steps of the Methods are yours to look for.'));
      box.append(files());
    } else if (c.type === 'method') {
      if (c.paragraphs && c.paragraphs.length) {
        box.append(el('p', 'review-value', 'What the paper says of its statistics:'));
        for (const p of c.paragraphs) { box.append(el('p', 'review-kicker', p.section)); box.append(el('p', 'review-sentence', p.text)); }
      } else box.append(el('p', 'review-value', 'The machine found no paragraph about the statistics: open the paper.'));
      box.append(files());
    } else if (c.type === 'reproducible') box.append(files());
  }
  function files() {
    const wrap = el('div', 'review-files');
    for (const r of dossier.repositories || []) {
      wrap.append(el('p', 'review-value', 'Files of ' + r.repo + (r.readme ? ' (it has a README)' : ' (no README found)') + ':'));
      const ul = el('ul', 'review-filelist');
      for (const f of r.files) ul.append(el('li', '', f.path + (f.lines ? ', ' + f.lines + ' lines' : '')));
      wrap.append(ul);
      if (r.more) wrap.append(el('p', 'review-hint', 'And ' + r.more + ' more files.'));
    }
    if (!wrap.childNodes.length) wrap.append(el('p', 'review-hint', 'No file of the repository is known.'));
    return wrap;
  }

  function show(i) {
    tick();
    current = i;
    shownAt = Date.now();
    const c = dossier.cards[i], a = entry(c.id);
    // Online: the server notes the first time this question was on screen (its own clock times the answer).
    if (server && server.open && !a.answer && !opened.has(c.id)) { opened.add(c.id); J.api('/api/review/' + server.id + '/open', { card: c.id }); }
    $('card-count').textContent = 'Question ' + (i + 1) + ' of ' + dossier.cards.length;
    $('card-question').textContent = c.question + (c.setting ? ' (' + c.setting + ')' : '');
    $('card-help').textContent = c.help;
    context(c);
    // The answers, as Elements' own radio (the template in review.html), one per option of the question.
    const stack = $('options');
    stack.replaceChildren();
    c.options.forEach((o, n) => {
      const r = $('radio-template').content.firstElementChild.cloneNode(true);
      const input = r.querySelector('input'), label = r.querySelector('label');
      input.id = 'answer-' + n; input.value = o.value; label.htmlFor = input.id; label.textContent = o.label;
      input.checked = a.answer === o.value || (!a.answer && a.draft === o.value);
      input.disabled = !!a.answer || !!(server && !server.open);
      input.addEventListener('change', () => { entry(c.id).draft = o.value; save(); });
      stack.append(r);
    });
    $('justification').value = a.justification || a.draftText || '';
    $('justification').disabled = !!a.answer || !!(server && !server.open);
    $('answer-error').hidden = true;
    $('record').hidden = !!a.answer || !!(server && !server.open);
    $('recorded').hidden = !a.answer;
    if (a.answer) $('recorded').textContent = 'Answer recorded. Time on this question: ' + Math.max(1, Math.round(a.seconds || 0)) + ' s.';
    count();
    $('prev').disabled = i === 0;
    $('next').disabled = i === dossier.cards.length - 1;
    list();
    finish();
  }

  // The numbers of the paper's sentence equal to the value the machine read are marked, so the eye finds them.
  // A number without its own unit takes the unit of the range it starts ("-200 to 800 ms": both in ms).
  function highlight(sentence, says) {
    const p = el('p', 'review-sentence');
    const want = (says.match(/-?\d[\d,]*\.?\d*(?:e-?\d+)?/gi) || []).map((x) => parseFloat(x.replace(/,/g, '')));
    const re = /[-−–]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?:\s?(ms|s|Hz|µV|uV|%)(?![A-Za-z]))?/g;
    let last = 0, m;
    while ((m = re.exec(sentence))) {
      let unit = m[1];
      if (!unit) {
        const range = /^\s*(?:to|and|[-–])\s*[-−–]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)\s?(ms|s|Hz|µV|uV)(?![A-Za-z])/.exec(sentence.slice(m.index + m[0].length));
        if (range) unit = range[1];
      }
      let v = parseFloat(m[0].replace(/[−–]/, '-').replace(/[^\d.-]/g, ''));
      if (unit === 'ms') v /= 1000;
      const hit = want.some((w) => Math.abs(w - v) < 1e-9 || (v !== 0 && Math.abs(Math.abs(w) - Math.abs(v)) < 1e-9));
      if (!hit) continue;
      p.append(document.createTextNode(sentence.slice(last, m.index)));
      p.append(el('mark', '', m[0]));
      last = m.index + m[0].length;
    }
    p.append(document.createTextNode(sentence.slice(last)));
    return p;
  }

  function chosen() { const r = document.querySelector('#options input:checked'); return r ? r.value : ''; }
  function count() {
    const n = words($('justification').value), min = dossier.rules.justification_min_words;
    $('justification-count').textContent = n + ' words' + (n < min ? ', at least ' + min : '') + '.';
  }
  $('justification').addEventListener('input', () => { entry(dossier.cards[current].id).draftText = $('justification').value; count(); save(); });

  $('card-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const c = dossier.cards[current], a = entry(c.id), answer = chosen(), text = $('justification').value.trim();
    const min = dossier.rules.justification_min_words;
    const problem = !answer ? 'Choose an answer.' : words(text) < min ? 'Write at least ' + min + ' words: say what you looked at and why you answer this.' : '';
    if (problem) { $('answer-error').hidden = false; $('answer-error-text').textContent = problem; return; }
    tick();
    if (server) {
      const res = await J.api('/api/review/' + server.id + '/answer', { card: c.id, answer, justification: text });
      if (!res.ok) { $('answer-error').hidden = false; $('answer-error-text').textContent = J.errorOf(res); return; }
      if (res.data.seconds != null) a.seconds = res.data.seconds;
    }
    a.answer = answer; a.justification = text; a.recorded = new Date().toISOString();
    delete a.draft; delete a.draftText;
    save();
    const next = dossier.cards.findIndex((x) => !(state.answers[x.id] || {}).answer);
    show(next < 0 ? current : next);
    $('card-count').focus();
  });
  $('prev').addEventListener('click', () => show(current - 1));
  $('next').addEventListener('click', () => show(current + 1));

  // ---- The list of questions, beside them.
  function list() {
    const ol = $('card-list');
    ol.replaceChildren();
    dossier.cards.forEach((c, i) => {
      const a = state.answers[c.id] || {}, li = el('li', i === current ? 'is-current' : '');
      const b = el('button', 'review-jump', (NAMES[c.type] || c.type) + (c.setting ? ' ' + c.setting : '') + (a.answer ? ' (answered)' : ''));
      b.type = 'button';
      if (i === current) b.setAttribute('aria-current', 'step');
      b.addEventListener('click', () => show(i));
      li.append(b);
      ol.append(li);
    });
    const done = dossier.cards.filter((c) => (state.answers[c.id] || {}).answer).length;
    $('progress').textContent = done + ' of ' + dossier.cards.length + ' questions answered.';
  }

  // ---- The end. Score (the same as oscr/dossier.py score()): each match the machine found is worth 1 point;
  // each question its weight times the points of the answer. "I cannot tell" and "the machine is wrong" are
  // out of the score and lower the coverage.
  function score() {
    const matches = dossier.facts.filter((f) => f.status === 'match').length;
    let earned = matches, possible = matches, judged = 0, total = 0;
    for (const c of dossier.cards) {
      const w = c.weight; total += w;
      const a = (state.answers[c.id] || {}).answer, o = c.options.find((x) => x.value === a);
      if (o && o.points !== null) { earned += w * o.points; possible += w; judged += w; }
    }
    return { score: possible ? Math.round(100 * earned / possible) : null, coverage: total ? Math.round(100 * judged / total) : null, matches, judged, of: total };
  }
  function finish() {
    const left = dossier.cards.filter((c) => !(state.answers[c.id] || {}).answer).length;
    $('end-form').hidden = left > 0;
    $('end-locked').hidden = left === 0;
    $('end-locked').textContent = 'The end of the review opens when every question is answered (' + left + ' left).';
    if (left) return;
    const s = score(), flagged = Object.values(state.flags).filter((f) => f.wrong).length;
    $('score').textContent = s.score == null ? 'none' : String(s.score);
    $('score-text').textContent = (s.score == null ? 'There is nothing to score.' :
      'Out of 100. Each of the ' + s.matches + ' settings the machine found the same counts 1 point. Each of your answers counts its points times the weight of its question. Your answers cover ' + s.coverage + ' % of the questions.')
      + (flagged ? ' You marked the machine wrong on ' + flagged + (flagged === 1 ? ' fact' : ' facts') + ': the editor reads them before the score is final.' : '');
    assessCount();
  }
  function assessCount() {
    const [lo, hi] = dossier.rules.assessment_words, n = words($('assessment').value);
    $('assessment-count').textContent = n + ' words (' + lo + ' to ' + hi + ').';
  }
  $('assessment').addEventListener('input', () => { state.assessment = $('assessment').value; assessCount(); save(); });
  $('missed').addEventListener('input', () => { state.missed = $('missed').value; save(); });
  $('reviewer-name').addEventListener('input', () => { state.name = $('reviewer-name').value; save(); });
  $('honour').addEventListener('change', () => { state.honour = $('honour').checked; save(); });

  $('end-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const [lo, hi] = dossier.rules.assessment_words, n = words(state.assessment);
    const problem = n < lo || n > hi ? 'Your assessment has ' + n + ' words: write between ' + lo + ' and ' + hi + '.'
      : !state.name.trim() ? 'Write your name: a review is signed.'
      : !state.honour ? 'Tick the honour code.' : '';
    if (problem) { $('end-error').hidden = false; $('end-error-text').textContent = problem; return; }
    $('end-error').hidden = true;
    if (server && !state.finished) {
      const res = await J.api('/api/review/' + server.id + '/finish', { assessment: state.assessment, missed: state.missed, name: state.name.trim(), honour: true });
      if (!res.ok) { $('end-error').hidden = false; $('end-error-text').textContent = J.errorOf(res); return; }
      $('review-status').hidden = false;
      $('review-status').textContent = 'Your review is sent and kept by the journals. Thank you. You may also download a copy.';
    }
    state.finished = state.finished || new Date().toISOString();
    save();
    ended();
    await pdf();
  });

  // ---- The review as a PDF, made in this browser (reviewpdf.js) and downloaded at once.
  const fileName = (ext) => 'review-' + dossier.paper.doi.replace(/[^\w.-]+/g, '_') + '.' + ext;
  // Offline, the journals hold nothing: the data file (JSON) is the review to hand in, beside the PDF.
  function dataFile() {
    const review = {
      format: 'oscr-journals-review-2',
      dossier: { format: dossier.format, doi: dossier.paper.doi, method: dossier.method, demo: !!dossier.demo },
      reviewer: { name: state.name.trim() }, started: state.started, finished: state.finished,
      answers: dossier.cards.map((c) => { const a = state.answers[c.id] || {}; return { card: c.id, type: c.type, answer: a.answer, justification: a.justification, seconds: Math.round(a.seconds || 0), recorded: a.recorded }; }),
      machine_wrong: Object.entries(state.flags).filter(([, f]) => f.wrong).map(([id, f]) => ({ fact: id, why: (f.why || '').trim() })),
      assessment: state.assessment.trim(), missed: state.missed.trim(), honour: true, score: score(),
    };
    const a = $('download');
    if (a.href) URL.revokeObjectURL(a.href);
    a.href = URL.createObjectURL(new Blob([JSON.stringify(review, null, 1)], { type: 'application/json' }));
    a.download = fileName('json');
    a.hidden = false;
  }
  function ended() {
    // A finished review: the finish button goes, the download button stays, the fields are read only online.
    $('finish').hidden = true;
    $('download-pdf').hidden = false;
    if (server) for (const id of ['assessment', 'missed', 'reviewer-name', 'honour']) $(id).disabled = true;
    else dataFile();
  }
  async function pdf() {
    const say = $('pdf-say'), b = $('download-pdf');
    if (!window.journalsPdf) { say.textContent = 'The PDF maker is missing from this page. Reload the page and try again.'; return; }
    b.disabled = true;
    say.textContent = 'Making the PDF of your review...';
    try {
      const blob = await window.journalsPdf.make({
        dossier, state, score: score(), names: NAMES, groups: GROUPS, summary,
        journal: document.documentElement.dataset.journal || '',
        online: server ? { id: server.id, training: server.training, replies: server.replies } : null,
        finished: !!state.finished,
      });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = fileName('pdf');
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 60000);
      say.textContent = 'Your review is downloaded as ' + a.download + ' (' + Math.round(blob.size / 1024) + ' KB). Look in your Downloads folder.';
    } catch (e) {
      say.textContent = 'The PDF could not be made: ' + (e && e.message ? e.message : 'unknown error') + '.';
    } finally { b.disabled = false; }
  }
  $('download-pdf').addEventListener('click', pdf);

  // Erasing asks twice, on the page itself (no browser dialog).
  $('clear').addEventListener('click', (ev) => {
    const b = ev.currentTarget;
    if (b.dataset.armed !== '1') { b.dataset.armed = '1'; b.textContent = 'Click again to erase every answer'; return; }
    localStorage.removeItem(KEY());
    location.reload();
  });

  window.addEventListener('pagehide', () => { if (dossier) { tick(); save(); } });
  load();
})();
