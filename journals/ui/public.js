// OSCR Journals: the public pages. The latest reports (home and reports page), one report, the team.
// Every text comes from the journals' API and is set as text.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const STATUS = { match: 'Same', gap: 'Different', not_found: 'The paper\'s value was not found in the code', missing: 'No code found', undocumented: 'Not stated in the paper' };

  // A report in a list: Elements' card (the template in the page), its texts set one by one.
  function card(r) {
    const li = $('report-card').content.firstElementChild.cloneNode(true);
    li.querySelector('.eds-c-card-composable__label').textContent = 'Code review report ' + r.id;
    const a = li.querySelector('.eds-c-card-composable__title a');
    a.href = '/report.html?id=' + encodeURIComponent(r.id);
    a.textContent = r.title || r.doi;
    const summary = li.querySelector('.eds-c-card-composable__summary');
    summary.textContent = r.summary ? (r.summary.length > 260 ? r.summary.slice(0, 257) + '...' : r.summary) : '';
    const dd = li.querySelectorAll('dd');
    dd[0].textContent = r.level === 2 ? '2, code peer reviewed' : '1, machine-checked';
    dd[1].textContent = r.score != null ? r.score + ' / 100' : 'none';
    dd[2].textContent = J.date(r.published_at);
    return li;
  }

  async function latest(target, empty, page) {
    const res = await J.api('/api/reports?page=' + (page || 1));
    const list = $(target);
    if (!list) return;
    list.replaceChildren();
    for (const r of (res.ok && res.data.reports) || []) list.append(card(r));
    if ($(empty)) $(empty).hidden = list.children.length > 0;
    // The reports page: links to the newer and older pages, 50 reports a page.
    if (page && res.ok) {
      const prev = $('reports-prev'), next = $('reports-next');
      if (page > 1) { prev.hidden = false; prev.href = '/reports.html?page=' + (page - 1); }
      if (page * 50 < res.data.total) { next.hidden = false; next.href = '/reports.html?page=' + (page + 1); }
    }
  }

  async function report(id) {
    const res = await J.api('/api/reports/' + encodeURIComponent(id));
    if (!res.ok) { J.say($('report-say'), J.errorOf(res), false); return; }
    const r = res.data;
    document.title = 'Report ' + r.id + ' (' + r.name + ')';
    $('report-id').textContent = 'Code review report ' + r.id;
    $('report-title').textContent = r.paper.title || r.paper.doi;
    const doi = $('report-doi');
    doi.textContent = 'doi:' + r.paper.doi; doi.href = 'https://doi.org/' + encodeURI(r.paper.doi);
    $('report-level').textContent = 'Level ' + r.level + ', ' + r.level_name.toLowerCase() + '.';
    $('report-score').textContent = r.score != null ? String(r.score) : 'none';
    $('report-score-text').textContent = r.level === 2
      ? 'The mean of the reviewers\' scores, out of 100.' + (r.agreement != null ? ' The reviewers gave the same answer to ' + r.agreement + ' % of the questions they could both judge.' : '')
      : 'A machine-checked report has no reviewers\' score.';
    $('report-summary').textContent = r.summary;
    $('report-editor').textContent = 'Signed by the editor ' + r.editor.name + ' (ORCID ' + r.editor.orcid + '), published on ' + J.date(r.published_at) + '.';
    const body = $('report-facts');
    for (const f of r.facts) {
      const tr = J.el('tr');
      tr.append(J.el('td', '', f.setting), J.el('td', '', f.paper_says || 'not stated'), J.el('td', '', (f.code_sets || 'not found') + (f.where ? ' (' + f.where + ')' : '')));
      const v = J.el('td', f.status === 'match' ? 'verdict-ok' : f.status === 'gap' ? 'verdict-gap' : '', STATUS[f.status] || f.status);
      if (f.marked_wrong) v.append(J.el('span', 'app-meta', ' (' + f.marked_wrong + ' reviewer' + (f.marked_wrong > 1 ? 's' : '') + ' said the machine was wrong)'));
      tr.append(v);
      body.append(tr);
    }
    const replies = $('report-replies');
    const setting = Object.fromEntries(r.facts.map((f) => [f.id, f.setting]));
    for (const a of r.author_replies) {
      const li = J.el('li');
      li.append(J.el('strong', '', (a.fact ? 'On ' + (setting[a.fact] || a.fact).toLowerCase() : 'On the whole dossier') + ', ' + a.author + ': '), document.createTextNode(a.text));
      replies.append(li);
    }
    $('report-replies-section').hidden = !r.author_replies.length;
    const reviews = $('report-reviews');
    for (const v of r.reviews) {
      const s = J.el('section', 'app-review');
      s.append(J.el('h3', '', v.name), J.el('p', 'app-meta', 'ORCID ' + v.orcid + (v.score != null ? '. Score ' + v.score + ' / 100' : '') + '.'), J.el('p', '', v.assessment));
      if (v.missed) s.append(J.el('p', '', 'Problems the machine missed: ' + v.missed));
      reviews.append(s);
    }
    $('report-reviews-section').hidden = !r.reviews.length;
    $('report-sentence').textContent = r.sentence;
    const img = $('report-badge');
    img.src = '/badge/' + r.id + '.svg'; img.alt = r.name + ' badge, report ' + r.id;
    $('report-badge-code').textContent = '[![' + r.name + '](' + location.origin + '/badge/' + r.id + '.svg)](' + location.origin + '/report.html?id=' + r.id + ')';
    $('report-in').hidden = false;
  }

  async function team() {
    const res = await J.api('/api/team');
    const root = $('team-list');
    const people = (res.ok && res.data.people) || [];
    const groups = new Map();
    for (const p of people) {
      const k = (p.cohort_name || 'Without a cohort') + (p.standing === 'alumni' ? ' (alumni)' : '');
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(p);
    }
    for (const [name, list] of groups) {
      root.append(J.el('h2', 'section-title', name));
      const ul = J.el('ul', 'app-team');
      for (const p of list) {
        const li = J.el('li');
        li.append(J.el('strong', '', p.name || p.orcid), document.createTextNode(' '), J.link('https://orcid.org/' + p.orcid, 'ORCID ' + p.orcid), J.el('span', 'app-meta', ', ' + p.reviews + ' review' + (p.reviews === 1 ? '' : 's') + '.'));
        ul.append(li);
      }
      root.append(ul);
    }
    $('team-none').hidden = people.length > 0;
  }

  const page = document.body.dataset.page;
  if (page === 'home') latest('home-reports', 'home-none');
  if (page === 'reports') latest('all-reports', 'all-none', Number(new URLSearchParams(location.search).get('page')) || 1);
  if (page === 'report') report(new URLSearchParams(location.search).get('id') || '');
  if (page === 'team') team();
})();
