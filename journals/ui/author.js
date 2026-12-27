// OSCR Journals: the authors' page. What the machine found in their paper and its code, fact by fact,
// and their answer to each: before any reviewer when they submitted the paper, during the review when the
// editors chose it from the registry. The fixes are theirs to make, in their own repository: OSCR never edits anyone's code.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const id = Number(new URLSearchParams(location.search).get('id'));

  function reply(fact, text, open) {
    const box = J.el('div', 'author-reply');
    const area = J.el('textarea', 'eds-c-form__input');
    area.rows = 3; area.value = text || ''; area.disabled = !open;
    area.setAttribute('aria-label', fact ? 'Your answer to this fact' : 'Your answer to the dossier as a whole');
    area.placeholder = fact ? 'Your answer: what the code really does, a fix you made, or why the difference does not matter.' : 'Anything the reviewers should know about the paper and its code.';
    const btn = J.el('button', 'eds-c-button eds-c-button--secondary', 'Save this answer');
    btn.type = 'button'; btn.disabled = !open;
    const said = J.el('p', 'app-meta');
    btn.addEventListener('click', async () => {
      const res = await J.api('/api/author/' + id + '/reply', { fact, text: area.value });
      said.textContent = res.ok ? (res.data.deleted ? 'Answer removed.' : 'Saved.') : J.errorOf(res);
    });
    box.append(area, btn, said);
    return box;
  }

  async function load() {
    const me = await J.whoami(true);
    if (!me || !me.signed_in) { $('author-out').hidden = false; $('author-sign-in').href = J.signInUrl(); return; }
    const res = await J.api('/api/author/' + id);
    if (!res.ok) { J.say($('author-say'), J.errorOf(res), false); return; }
    const d = res.data, registry = d.route === 'registry';
    const open = registry ? d.status === 'review' : d.status === 'authors' && Date.now() / 1000 <= d.authors_due;
    $('author-title').textContent = d.dossier.paper.title || d.dossier.paper.doi;
    $('author-when').textContent = open ? 'Your answers are welcome until ' + (registry ? 'the editor closes the review' : J.date(d.authors_due)) + '. The reviewers read them with the dossier.' : 'The time for the authors\' answers is over. Your answers are part of the dossier.';
    const mine = Object.fromEntries(d.replies.map((r) => [r.fact, r.text]));
    const root = $('author-facts');
    for (const f of d.dossier.facts) {
      if (f.status === 'match') continue;
      const s = J.el('section', 'author-fact');
      s.append(J.el('h3', '', f.setting + ': ' + (f.paper.says ? 'paper ' + f.paper.says : 'not in the paper') + ', ' + (f.code.sets ? 'code ' + f.code.sets : 'not in the code')));
      s.append(J.el('p', 'app-meta', f.words + (f.code.path ? ' Where: ' + f.code.path + (f.code.line ? ', line ' + f.code.line : '') + '.' : '')));
      if (f.paper.sentence) s.append(J.el('blockquote', 'review-sentence', f.paper.sentence));
      s.append(reply(f.id, mine[f.id], open));
      root.append(s);
    }
    const matches = d.dossier.facts.filter((f) => f.status === 'match').length;
    $('author-matches').textContent = matches + ' settings were found the same in the paper and in the code.';
    $('author-general').append(reply('', mine[''], open));
    $('author-in').hidden = false;
  }
  load();
})();
