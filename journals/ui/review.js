// OSCR Journals, phase 3: the structured review page (review.html). One card at a time; the reviewer answers
// and justifies in their own words BEFORE the page shows what the machine read; the time spent on each card is
// kept; everything is saved in this browser only; at the end, a signed assessment and a review file to download.
// No dependency, no network but the dossier itself, and every text of the dossier is set as text (never as HTML).
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const FORMAT = 'oscr-journals-dossier-1';
  const words = (s) => (s.trim().match(/\S+/g) || []).length;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const LABELS = {
    check: { yes: 'Yes, the code does what the paper says', no: 'No, the code does something else', cannot_tell: 'I cannot tell from this evidence' },
    undocumented: { yes: 'Yes, the paper states this setting', no: 'No, the paper never states it', cannot_tell: 'I cannot tell from this evidence' },
  };
  const SHORT = { yes: 'Yes', no: 'No', cannot_tell: 'Cannot tell' };

  let dossier = null, state = null, current = 0, shownAt = 0;

  // ---- Loading: the dossier named in the address (same site only), a file the reviewer opens, or the example.
  function load() {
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
  function fail(text) { $('load-error').hidden = false; $('load-error-text').textContent = text; }

  function start(d) {
    if (!d || d.format !== FORMAT || !Array.isArray(d.cards) || !d.cards.length) return fail('This file is not a review dossier.');
    dossier = d;
    $('load-error').hidden = true;
    $('demo-banner').hidden = !d.demo;
    $('paper-title').textContent = d.paper.title || d.paper.doi;
    $('paper-meta').textContent = [d.paper.journal, d.paper.published, 'DOI ' + d.paper.doi].filter(Boolean).join('. ') + '.';
    $('paper-link').href = 'https://doi.org/' + encodeURI(d.paper.doi);
    $('min-words').textContent = String(d.rules.justification_min_words);
    $('assessment-range').textContent = d.rules.assessment_words.join(' to ');
    state = restore() || { started: new Date().toISOString(), answers: {}, assessment: '', missed: '', name: '', honour: false };
    $('assessment').value = state.assessment; $('missed').value = state.missed; $('reviewer-name').value = state.name;
    $('honour').checked = state.honour;
    const first = d.cards.findIndex((c) => !(state.answers[c.id] && state.answers[c.id].answer));
    show(first < 0 ? 0 : first);
    $('review').hidden = false;
  }

  // ---- Saving: in this browser only (localStorage), keyed by the paper and the method that made the dossier.
  const KEY = () => 'oscr-journals-review:' + dossier.paper.doi + ':' + dossier.method;
  function save() { try { localStorage.setItem(KEY(), JSON.stringify(state)); $('saved').textContent = 'Saved in this browser at ' + new Date().toLocaleTimeString() + '.'; } catch (e) { $('saved').textContent = 'This browser does not keep your answers: do not close the page.'; } }
  function restore() { try { return JSON.parse(localStorage.getItem(KEY()) || 'null'); } catch (e) { return null; } }

  // ---- Time on a card: counted while the card is on screen and the page is visible.
  function tick() {
    if (!shownAt || !dossier) return;
    const a = entry(dossier.cards[current].id);
    if (!a.answer) a.seconds = (a.seconds || 0) + (Date.now() - shownAt) / 1000;
    shownAt = Date.now();
  }
  document.addEventListener('visibilitychange', () => { if (document.hidden) { tick(); shownAt = 0; save(); } else shownAt = Date.now(); });
  const entry = (id) => (state.answers[id] = state.answers[id] || {});

  // ---- One card.
  function show(i) {
    tick();
    current = i;
    shownAt = Date.now();
    const c = dossier.cards[i], a = entry(c.id), labels = LABELS[c.type] || LABELS.check;
    $('card-count').textContent = 'Card ' + (i + 1) + ' of ' + dossier.cards.length;
    $('card-setting').textContent = c.setting;
    $('card-question').textContent = c.question;
    // The paper's side.
    const paper = $('paper-side');
    paper.replaceChildren();
    // The values the machine read are NOT shown here: they are part of its reading, shown after the answer.
    if (c.paper.sentence) {
      paper.append(highlight(c.paper.sentence, c.paper.says));
    } else {
      paper.append(el('p', 'review-value', 'No sentence of the paper was found for this setting.'));
      paper.append(el('p', 'review-hint', 'Open the paper to look for it yourself: the link is at the top of the page.'));
    }
    // The code's side.
    const code = $('code-side');
    code.replaceChildren();
    code.append(el('p', 'review-path', c.code.path + (c.code.line ? ', line ' + c.code.line : '')));
    if (c.code.lines.length) {
      const ol = el('ol', 'review-lines');
      ol.start = c.code.lines[0].n;
      for (const l of c.code.lines) {
        const li = el('li', l.n === c.code.line ? 'is-read' : '');
        li.append(el('code', '', l.text || ' '));
        ol.append(li);
      }
      code.append(ol);
    }
    // The answer.
    for (const v of ['yes', 'no', 'cannot_tell']) {
      const r = $('answer-' + v);
      r.checked = a.answer === v || (!a.answer && a.draft === v);
      r.disabled = !!a.answer;
      document.querySelector('label[for="answer-' + v + '"]').textContent = labels[v];
    }
    $('justification').value = a.justification || a.draftText || '';
    $('justification').disabled = !!a.answer;
    $('answer-error').hidden = true;
    $('record').hidden = !!a.answer;
    count();
    // What the machine read: only once the answer is recorded.
    $('machine').hidden = !a.answer;
    if (a.answer) machine(c, a);
    $('prev').disabled = i === 0;
    $('next').disabled = i === dossier.cards.length - 1;
    list();
    finish();
  }

  function machine(c, a) {
    const m = c.machine;
    const read = c.paper.says ? 'The rules read ' + c.paper.says + ' in the paper and ' + c.code.sets + ' in the code.' : 'The rules read ' + c.code.sets + ' in the code.';
    const parts = [m.words, read];
    if (c.code.others && c.code.others.length) parts.push('Elsewhere the code also sets ' + c.code.others.join(', ') + '.');
    if (m.model_words) parts.push(m.model_words);
    $('machine-text').textContent = parts.join(' ');
    $('machine-yours').textContent = 'Your answer: ' + SHORT[a.answer] + '. Time on this card: ' + Math.max(1, Math.round(a.seconds || 0)) + ' s.';
    $('after').value = a.after || '';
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

  function chosen() { const r = document.querySelector('input[name="answer"]:checked'); return r ? r.value : ''; }
  function count() {
    const n = words($('justification').value), min = dossier.rules.justification_min_words;
    $('justification-count').textContent = n + ' words' + (n < min ? ', at least ' + min : '') + '.';
  }
  $('justification').addEventListener('input', () => { entry(dossier.cards[current].id).draftText = $('justification').value; count(); save(); });
  for (const v of ['yes', 'no', 'cannot_tell']) $('answer-' + v).addEventListener('change', () => { entry(dossier.cards[current].id).draft = v; save(); });

  $('card-form').addEventListener('submit', (ev) => {
    ev.preventDefault();
    const c = dossier.cards[current], a = entry(c.id), answer = chosen(), text = $('justification').value.trim();
    const min = dossier.rules.justification_min_words;
    const problem = !answer ? 'Choose an answer.' : words(text) < min ? 'Write at least ' + min + ' words: say what you read in the paper and in the code.' : '';
    if (problem) { $('answer-error').hidden = false; $('answer-error-text').textContent = problem; return; }
    tick();
    a.answer = answer; a.justification = text; a.recorded = new Date().toISOString();
    delete a.draft; delete a.draftText;
    save();
    show(current);
    $('machine-title').focus();
  });
  $('after').addEventListener('input', () => { entry(dossier.cards[current].id).after = $('after').value; save(); });
  $('prev').addEventListener('click', () => show(current - 1));
  $('next').addEventListener('click', () => show(current + 1));

  // ---- The list of cards, beside the card.
  function list() {
    const ol = $('card-list');
    ol.replaceChildren();
    dossier.cards.forEach((c, i) => {
      const a = state.answers[c.id] || {}, li = el('li', i === current ? 'is-current' : '');
      const b = el('button', 'review-jump', c.setting + (a.answer ? ': ' + SHORT[a.answer] : ''));
      b.type = 'button';
      if (i === current) b.setAttribute('aria-current', 'step');
      b.addEventListener('click', () => show(i));
      li.append(b);
      ol.append(li);
    });
    const done = dossier.cards.filter((c) => (state.answers[c.id] || {}).answer).length;
    $('progress').textContent = done + ' of ' + dossier.cards.length + ' cards answered.';
  }

  // ---- The end: the score from the answers, the signed assessment, the review file.
  // Score = the weighted share of the settings judged (yes or no) where the code does what the paper says.
  // "Cannot tell" lowers the coverage, never the score (the same formula as oscr/dossier.py score()).
  function score() {
    let yes = 0, no = 0, total = 0;
    for (const c of dossier.cards) {
      if (c.type !== 'check') continue;
      const w = c.weight || 1, a = (state.answers[c.id] || {}).answer;
      total += w; if (a === 'yes') yes += w; else if (a === 'no') no += w;
    }
    const judged = yes + no;
    return { score: judged ? Math.round(100 * yes / judged) : null, coverage: total ? Math.round(100 * judged / total) : null, yes, judged, of: total };
  }
  function finish() {
    const left = dossier.cards.filter((c) => !(state.answers[c.id] || {}).answer).length;
    $('end-form').hidden = left > 0;
    $('end-locked').hidden = left === 0;
    $('end-locked').textContent = 'The end of the review opens when every card is answered (' + left + ' left).';
    if (left) return;
    const s = score();
    $('score').textContent = s.score == null ? 'none' : String(s.score);
    $('score-text').textContent = s.score == null
      ? 'You could not judge any setting, so there is no score.'
      : 'The code does what the paper says for ' + s.yes + ' of the ' + s.judged + ' settings you could judge. You judged ' + s.judged + ' of ' + s.of + ' settings (coverage ' + s.coverage + ' %). The editor recomputes the final score without the quality-check cards.';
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

  $('end-form').addEventListener('submit', (ev) => {
    ev.preventDefault();
    const [lo, hi] = dossier.rules.assessment_words, n = words(state.assessment);
    const problem = n < lo || n > hi ? 'Your assessment has ' + n + ' words: write between ' + lo + ' and ' + hi + '.'
      : !state.name.trim() ? 'Write your name: a review is signed.'
      : !state.honour ? 'Tick the honour code.' : '';
    if (problem) { $('end-error').hidden = false; $('end-error-text').textContent = problem; return; }
    $('end-error').hidden = true;
    state.finished = new Date().toISOString();
    save();
    const review = {
      format: 'oscr-journals-review-1',
      dossier: { format: dossier.format, doi: dossier.paper.doi, method: dossier.method, demo: !!dossier.demo },
      reviewer: { name: state.name.trim() }, started: state.started, finished: state.finished,
      answers: dossier.cards.map((c) => { const a = state.answers[c.id] || {}; return { card: c.id, answer: a.answer, justification: a.justification, seconds: Math.round(a.seconds || 0), recorded: a.recorded, after_machine: a.after || '' }; }),
      assessment: state.assessment.trim(), missed: state.missed.trim(), honour: true, score: score(),
    };
    const blob = new Blob([JSON.stringify(review, null, 1)], { type: 'application/json' });
    const a = $('download');
    a.href = URL.createObjectURL(blob);
    a.download = 'review-' + dossier.paper.doi.replace(/[^\w.-]+/g, '_') + '.json';
    a.hidden = false;
    a.click();
  });

  // Clearing asks twice, on the page itself (no browser dialog).
  $('clear').addEventListener('click', (ev) => {
    const b = ev.currentTarget;
    if (b.dataset.armed !== '1') { b.dataset.armed = '1'; b.textContent = 'Click again to erase every answer'; return; }
    localStorage.removeItem(KEY());
    location.reload();
  });

  window.addEventListener('pagehide', () => { if (dossier) { tick(); save(); } });
  load();
})();
