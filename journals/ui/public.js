// OSCR Journals: the public pages. The latest reports (home and reports page), one report, the team.
// Every text comes from the journals' API and is set as text.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const STATUS = { match: 'Same', gap: 'Different', not_found: 'The paper\'s value was not found in the code', missing: 'No code found', undocumented: 'Not stated in the paper' };

  /** The address of a report's page. */
  const reportHref = (id) => '/reports/' + encodeURIComponent(id) + '/';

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

  async function latest(target, empty, page, level) {
    const lv = level === '1' || level === '2' ? level : '';
    for (const a of document.querySelectorAll('[data-level]')) if (a.dataset.level === lv) a.setAttribute('aria-current', 'page');
    const res = await J.api('/api/reports?page=' + (page || 1) + (lv ? '&level=' + lv : ''));
    const list = $(target);
    if (!list) return;
    list.replaceChildren();
    for (const r of (res.ok && res.data.reports) || []) list.append(card(r));
    if ($(empty)) $(empty).hidden = list.children.length > 0;
    // The reports page: links to the newer and older pages, 50 reports a page.
    if (page && res.ok) {
      const prev = $('reports-prev'), next = $('reports-next');
      const q = lv ? '&level=' + lv : '';
      if (page > 1) { prev.hidden = false; prev.href = '/reports.html?page=' + (page - 1) + q; }
      if (page * 50 < res.data.total) { next.hidden = false; next.href = '/reports.html?page=' + (page + 1) + q; }
    }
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
    const check = location.origin + reportHref(r.id);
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

  // Every report in short, for the collections, the archive and the search (one request a page view).
  async function everyReport() {
    const res = await J.api('/api/reports/all');
    return (res.ok && res.data.reports) || [];
  }

  // A collection gathers one field's reports. The journal reviews EEG and MEG only today: every report is in it
  // (build.js COLLECTIONS says so); a second field will bring its rule here.
  async function collections(page) {
    const all = await everyReport();
    for (const el of document.querySelectorAll('[data-collection-count]')) el.textContent = all.length + ' report' + (all.length === 1 ? '' : 's') + '.';
    if (page !== 'collection') return;
    const list = $('collection-reports');
    for (const r of all) list.append(card(r));
    $('collection-none').hidden = all.length > 0;
  }

  const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  async function archive() {
    const all = await everyReport();
    const root = $('archive-list');
    let year = '', month = '', ul = null;
    for (const r of all) {
      const d = new Date(r.published_at * 1000);
      const y = String(d.getUTCFullYear()), m = MONTHS[d.getUTCMonth()];
      if (y !== year) { year = y; month = ''; root.append(J.el('h2', 'section-title', y)); }
      if (m !== month) { month = m; root.append(J.el('h3', 'j-h3', m + ' ' + y)); ul = J.el('ul', 'j-archive'); root.append(ul); }
      const li = J.el('li');
      li.append(J.link(reportHref(r.id), r.title || r.doi), J.el('span', 'app-meta', ' Report ' + r.id + ', level ' + r.level + (r.journal ? ', ' + r.journal : '') + '.'));
      ul.append(li);
    }
    $('archive-none').hidden = all.length > 0;
  }

  // The search runs only when the form is sent (the address carries ?q=), in the browser, over every report.
  async function search() {
    const q = (new URLSearchParams(location.search).get('q') || '').trim();
    $('q').value = q;
    if (!q) return;
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const all = await everyReport();
    const hits = all.filter((r) => {
      const hay = [r.id, r.doi, r.title, r.journal, r.summary].join(' ').toLowerCase();
      return words.every((w) => hay.includes(w));
    });
    const list = $('search-results');
    for (const r of hits) list.append(card(r));
    $('search-say').textContent = hits.length + ' report' + (hits.length === 1 ? '' : 's') + ' for "' + q + '", among ' + all.length + '.';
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

  // The journal metrics page: every figure from /api/stats, said in words when there is none yet.
  async function metrics() {
    const res = await J.api('/api/stats');
    const set = (id, v) => { if ($(id)) $(id).textContent = v; };
    if (!res.ok) { for (const d of document.querySelectorAll('.j-figures--page dd')) d.textContent = 'not available now'; return; }
    const f = res.data;
    set('m-reports', String(f.reports)); set('m-level2', String(f.level2)); set('m-level1', String(f.level1));
    set('m-reviews', String(f.reviews)); set('m-reviewers', String(f.reviewers)); set('m-alumni', String(f.alumni)); set('m-cohorts', String(f.cohorts));
    set('m-score', f.mean_score != null ? f.mean_score + ' / 100' : 'none yet');
    set('m-agreement', f.mean_agreement != null ? f.mean_agreement + ' %' : 'none yet');
  }

  // A person's approved photo (photos.ts), or their initials.
  function face(p) {
    if (p.photo) {
      const img = J.el('img', 'j-person__photo');
      img.src = '/photos/' + p.orcid; img.alt = 'Photo of ' + (p.name || p.orcid); img.width = 72; img.height = 72;
      return img;
    }
    const initials = (p.name || '').split(/\s+/).filter(Boolean).map((w) => w[0]).slice(0, 2).join('').toUpperCase() || '?';
    const span = J.el('span', 'j-person__initials', initials);
    span.setAttribute('aria-hidden', 'true');
    return span;
  }

  // The portraits of the people the cohorts are named after (journals/content/portraits, public domain, each
  // checked by hand with its source): a small static file, none until one is checked.
  async function portraits() {
    const r = await J.api('/portraits/index.json');
    return r.ok && r.data && typeof r.data === 'object' ? r.data : {};
  }

  async function team() {
    const res = await J.api('/api/team');
    const faces = await portraits();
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
      const pic = faces[list[0].cohort];
      if (pic) {
        const fig = J.el('figure', 'j-portrait');
        const img = J.el('img');
        img.src = '/portraits/' + pic.file; img.alt = 'Portrait of ' + pic.name; img.width = 120;
        fig.append(img, J.el('figcaption', '', pic.name + '. ' + pic.credit + '. '), J.link(pic.source, 'Source'));
        root.append(fig);
      }
      const ul = J.el('ul', 'app-team');
      for (const p of list) {
        const li = J.el('li');
        li.className = 'j-person';
        li.append(face(p));
        const who = J.el('div');
        who.append(J.el('strong', '', p.name || p.orcid), document.createTextNode(' '), J.link('https://orcid.org/' + p.orcid, 'ORCID ' + p.orcid), J.el('span', 'app-meta', ', ' + p.reviews + ' review' + (p.reviews === 1 ? '' : 's') + '.'));
        li.append(who);
        ul.append(li);
      }
      root.append(ul);
    }
    $('team-none').hidden = people.length > 0;
  }

  const page = document.body.dataset.page;
  if (page === 'home') { home(); figures(); }
  if (page === 'reports') latest('all-reports', 'all-none', Number(new URLSearchParams(location.search).get('page')) || 1, new URLSearchParams(location.search).get('level') || '');
  if (page === 'collections' || page === 'collection') collections(page);
  if (page === 'archive') archive();
  if (page === 'search') search();
  if (page === 'team') team();
  if (page === 'metrics') metrics();
  if (page === 'certificate') certificate(new URLSearchParams(location.search).get('id') || '');
  const cert = $('report-certificate');
  if (page === 'report' && cert) cert.href = '/certificate.html?id=' + encodeURIComponent(new URLSearchParams(location.search).get('id') || '');
})();
