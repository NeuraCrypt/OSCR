// OSCR Journals: the public pages. The latest reports (home and reports page), one report, the team.
// Every text comes from the journals' API and is set as text.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const STATUS = { match: 'Same', gap: 'Different', not_found: 'The paper\'s value was not found in the code', missing: 'No code found', undocumented: 'Not stated in the paper' };

  /** The address of a report's page. */
  const reportHref = (id) => '/report.html?id=' + encodeURIComponent(id);

  // A report in a list: Elements' card (the template in the page), its texts set one by one.
  function card(r) {
    const li = $('report-card').content.firstElementChild.cloneNode(true);
    li.querySelector('.eds-c-card-composable__label').textContent = 'Code review report ' + r.id;
    const a = li.querySelector('.eds-c-card-composable__title a');
    a.href = reportHref(r.id);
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
    if (/^10\./.test(r.paper.doi)) { doi.textContent = 'doi:' + r.paper.doi; doi.href = 'https://doi.org/' + encodeURI(r.paper.doi); } else { doi.textContent = 'Submitted to ' + r.name + ' as ' + r.paper.doi; doi.removeAttribute('href'); }
    $('report-level').textContent = 'Level ' + r.level + ', ' + r.level_name.toLowerCase() + '.';
    $('report-score').textContent = r.score != null ? String(r.score) : 'none';
    $('report-score-text').textContent = r.level === 2
      ? 'The mean of the reviewers\' scores, out of 100.' + (r.agreement != null ? ' The reviewers gave the same answer to ' + r.agreement + ' % of the questions they could both judge.' : '')
      : 'A machine-checked report has no reviewers\' score.';
    $('report-summary').textContent = r.summary;
    if (r.map) { $('report-map').src = r.map; $('report-map').alt = 'Map of report ' + r.id + ': the settings the paper states and the files of the code that set them. The table below gives the same facts.'; }
    if (r.figure) {
      $('report-figure-img').src = r.figure.url;
      $('report-figure-img').alt = r.figure.alt;
      $('report-figure-img').width = r.figure.width;
      $('report-figure-img').height = r.figure.height;
      $('report-figure-label').textContent = r.figure.label ? r.figure.label + '.' : '';
      $('report-figure-credit').textContent = r.figure.credit;
      $('report-figure-source').href = r.figure.source_url;
      $('report-figure').hidden = false;
    }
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
    if (r.zenodo_doi) {
      const z = $('report-zenodo');
      z.hidden = false;
      const l = z.querySelector('a');
      l.href = 'https://doi.org/' + encodeURI(r.zenodo_doi); l.textContent = 'doi:' + r.zenodo_doi;
    }
    const img = $('report-badge');
    img.src = '/badge/' + r.id + '.svg'; img.alt = r.name + ' badge, report ' + r.id;
    $('report-badge-code').textContent = '[![' + r.name + '](' + location.origin + '/badge/' + r.id + '.svg)](' + location.origin + '/report.html?id=' + r.id + ')';
    $('report-in').hidden = false;
  }

  // The certificate: one page to print or save as PDF, every word from the frozen report.
  async function certificate(id) {
    const res = await J.api('/api/reports/' + encodeURIComponent(id));
    if (!res.ok) { J.say($('cert-say'), J.errorOf(res), false); return; }
    const r = res.data;
    document.title = 'Certificate ' + r.id + ' (' + r.name + ')';
    $('cert-level').textContent = r.level === 2 ? 'Certificate of code peer review' : 'Certificate of machine check';
    $('cert-title').textContent = r.paper.title || r.paper.doi;
    $('cert-doi').textContent = 'doi:' + r.paper.doi + (r.paper.journal ? ', ' + r.paper.journal : '');
    $('cert-what').textContent = r.level === 2
      ? 'The link between this paper and its code was peer reviewed by ' + r.reviews.length + ' independent reviewers and signed by an editor.'
      : 'The link between this paper and its code was checked by the machine and signed by an editor.';
    $('cert-score').textContent = r.score != null ? 'Score ' + r.score + ' / 100' + (r.agreement != null ? ', reviewers\' agreement ' + r.agreement + ' %' : '') + '.' : '';
    $('cert-people').textContent = (r.reviews.length ? 'Reviewers: ' + r.reviews.map((v) => v.name + ' (ORCID ' + v.orcid + ')').join(', ') + '. ' : '')
      + 'Editor: ' + r.editor.name + ' (ORCID ' + r.editor.orcid + ').';
    $('cert-id').textContent = 'Report ' + r.id + ', published on ' + J.date(r.published_at) + (r.zenodo_doi ? ', doi:' + r.zenodo_doi : '') + '.';
    const check = location.origin + '/report.html?id=' + r.id;
    const a = $('cert-check');
    a.href = check; a.textContent = check;
    $('cert-in').hidden = false;
  }

  // The home page: the latest report with its picture (the paper's figure when it is CC BY or CC0, otherwise the
  // report's map), then six more as cards. No report yet: the "first reports are in review" block stays.
  async function home() {
    const res = await J.api('/api/reports?page=1');
    const list = (res.ok && res.data.reports) || [];
    if (!list.length) return;
    const r = list[0];
    const one = await J.api('/api/reports/' + encodeURIComponent(r.id));
    const full = one.ok ? one.data : null;
    const href = reportHref(r.id);
    $('featured-link').textContent = r.title || r.doi;
    $('featured-link').href = href;
    $('featured-media').href = href;
    $('featured-journal').textContent = 'Code review report ' + r.id + (r.journal ? '. The paper: ' + r.journal : '') + '.';
    $('featured-summary').textContent = r.summary ? (r.summary.length > 420 ? r.summary.slice(0, 417) + '...' : r.summary) : '';
    $('featured-level').textContent = r.level === 2 ? '2, code peer reviewed' : '1, machine-checked';
    $('featured-score').textContent = r.score != null ? r.score + ' / 100' : 'none at level 1';
    $('featured-date').textContent = J.date(r.published_at);
    const img = $('featured-img');
    if (full && full.figure) {
      img.src = full.figure.url; img.width = full.figure.width; img.height = full.figure.height;
      $('featured-credit').textContent = full.figure.credit;
      $('featured-credit').hidden = false;
    } else {
      img.src = '/reports/' + encodeURIComponent(r.id) + '/map.svg';
      $('featured-media').classList.add('j-featured__media--map');
    }
    $('home-featured').hidden = false;
    $('home-first').hidden = true;
    const more = $('home-reports');
    for (const x of list.slice(1, 7)) more.append(card(x));
    $('home-more').hidden = more.children.length === 0;
  }

  // The public figures, counted by the journals from their own rows.
  async function figures() {
    const res = await J.api('/api/stats');
    if (!res.ok) return;
    const f = res.data, box = $('home-stats');
    if (!box) {
      // The home page's figures block: shown once a report is published.
      if (!f.reports) return;
      $('fig-reports').textContent = String(f.reports);
      $('fig-reports-note').textContent = f.level2 + ' peer reviewed, ' + f.level1 + ' machine-checked';
      $('fig-reviews').textContent = String(f.reviews);
      $('fig-reviewers').textContent = String(f.reviewers);
      $('fig-reviewers-note').textContent = 'in ' + f.cohorts + ' cohort' + (f.cohorts === 1 ? '' : 's') + (f.alumni ? ', and ' + f.alumni + ' alumni' : '');
      $('fig-agreement').textContent = f.mean_agreement != null ? f.mean_agreement + ' %' : 'not yet measured';
      $('home-figures').hidden = false;
      return;
    }
    const parts = [f.reports + ' report' + (f.reports === 1 ? '' : 's') + ' published (' + f.level2 + ' peer reviewed, ' + f.level1 + ' machine-checked)',
      f.reviews + ' signed review' + (f.reviews === 1 ? '' : 's'), f.reviewers + ' reviewer' + (f.reviewers === 1 ? '' : 's') + ' in ' + f.cohorts + ' cohort' + (f.cohorts === 1 ? '' : 's')];
    if (f.mean_agreement != null) parts.push('reviewers agree on ' + f.mean_agreement + ' % of questions on average');
    box.textContent = parts.join('. ') + '.';
    box.hidden = false;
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
  if (page === 'home') { home(); figures(); }
  if (page === 'reports') latest('all-reports', 'all-none', Number(new URLSearchParams(location.search).get('page')) || 1);
  if (page === 'report') report(new URLSearchParams(location.search).get('id') || '');
  if (page === 'team') team();
  if (page === 'certificate') certificate(new URLSearchParams(location.search).get('id') || '');
  const cert = $('report-certificate');
  if (page === 'report' && cert) cert.href = '/certificate.html?id=' + encodeURIComponent(new URLSearchParams(location.search).get('id') || '');
})();
