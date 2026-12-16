// OSCR Journals: what every page shares at build time (plan of 2026-12-14, approved by the owner on 2026-12-15).
// The journal's masthead and menu (four groups), the footer (five columns, Elements' footer), the inner pages'
// heading, and a small Markdown reader for the fixed pages in ../content/. No dependency beyond build.js's own.
'use strict';

const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);

// ---------------------------------------------------------------------------------------------- the menu
// One list for the masthead's menu and the footer. A link to a page that the build did not write is left out
// (the build knows which files it wrote), so the menu never points to nowhere.
const NAV = [
  { title: 'Reports', items: [
    ['All reports', '/reports.html'], ['Collections', '/collections/'], ['Archive', '/archive/'], ['Search', '/search/'],
    ['An example report', '/example-report.html']] },
  { title: 'Journal', items: [
    ['About', '/about/'], ['Aims and scope', '/about/aims-scope/'], ['The review standard', '/standard.html'],
    ['Levels and badge', '/about/levels/'], ['Editors', '/about/editors/'], ['Reviewers and alumni', '/team.html'],
    ['Editorial policies', '/policies/'], ['Journal metrics', '/about/metrics/'], ['News', '/news/'],
    ['Contact', '/contact/'], ['Press and brand', '/press/']] },
  { title: 'For authors', items: [
    ['Why have your code reviewed', '/authors/'], ['Author guide', '/authors/guide/'], ['What you receive', '/authors/what-you-receive/'],
    ['Submit a paper', '/submit.html'], ['Questions and answers', '/authors/faq/']] },
  { title: 'For reviewers', items: [
    ['Why review', '/reviewers/'], ['Reviewer guide', '/reviewers/guide/'], ['Training', '/reviewers/training/'],
    ['The honour code', '/standard.html#honour'], ['Apply to review', '/apply.html']] },
];
const OSCR_LINKS = [['Open Scientific Code Registry', 'https://openscicode.org/'], ['Contact', '/contact/'], ['Press and brand', '/press/'], ['Alerts', '/alerts/']];
/** Pages a later phase of the plan writes: links to them are allowed until then (the last phase empties it). */
const LATER = ['/contact/', '/about/metrics/', '/news/', '/alerts/', '/collections/', '/archive/', '/search/'];
const LEGAL = [['Privacy', '/privacy.html'], ['Terms', '/terms/'], ['Accessibility', '/accessibility/']];

/** The file a site path is served from ('/about/' -> 'about/index.html'; '/standard.html#honour' -> 'standard.html'). */
function fileOf(href) {
  const p = href.split('#')[0].split('?')[0];
  if (!p.startsWith('/')) return null;
  if (p.endsWith('/')) return p.slice(1) + 'index.html';
  return p.slice(1);
}

/** The masthead: the thin bar (block 1), the journal's name (block 2), the menu (block 3). */
function masthead(name, tagline, built, current) {
  const has = (href) => built.has(fileOf(href));
  const groups = NAV.map((g, i) => {
    const items = g.items.filter(([, href]) => has(href));
    if (!items.length) return '';
    const here = items.some(([, href]) => fileOf(href) === current);
    return `<li class="j-nav__group"><details class="j-nav__details" data-j-nav><summary class="j-nav__summary${here ? ' is-here' : ''}">${esc(g.title)}</summary>`
      + `<ul class="j-nav__list" id="j-nav-${i}">${items.map(([text, href]) => `<li><a class="j-nav__link" href="${href}"${fileOf(href) === current ? ' aria-current="page"' : ''}>${esc(text)}</a></li>`).join('')}</ul></details></li>`;
  }).join('');
  const search = has('/search/') ? `<a class="j-nav__search" href="/search/"><svg class="j-icon" viewBox="0 0 20 20" aria-hidden="true" focusable="false"><circle cx="8.5" cy="8.5" r="6"/><path d="M13 13l5.5 5.5"/></svg><span class="u-visually-hidden">Search the reports</span></a>` : '';
  return `<a class="j-skip" href="#main">Skip to the content</a>
<div class="j-topbar"><div class="j-wrap j-topbar__in"><a href="https://openscicode.org/">Part of the Open Scientific Code Registry</a>
<a class="j-account" data-account href="/api/auth/orcid/start?return=/account.html">Sign in with ORCID</a></div></div>
<header class="j-masthead"><div class="j-wrap"><a class="j-brand" href="/index.html"><img src="/oscr.png" alt="OSCR" width="172" height="50"><span class="j-brand__name">Journals</span></a>
<p class="j-tagline">${esc(tagline)}</p></div></header>
<nav class="j-nav" aria-label="Main menu"><div class="j-wrap j-nav__in"><button type="button" class="j-nav__toggle" aria-expanded="false" aria-controls="j-nav-groups" hidden>Menu</button>
<ul class="j-nav__groups" id="j-nav-groups">${groups}</ul><div class="j-nav__end">${search}<a class="eds-c-button eds-c-button--primary j-nav__submit" href="/submit.html">Submit a paper</a></div></div></nav>`;
}

/** The footer's five columns (Elements' footer, its groups from NAV) and the legal line. */
function footerGroups(name, built) {
  const has = (href) => !href.startsWith('/') || built.has(fileOf(href));
  const short = { 'Reports': 'Reports', 'Journal': 'Journal', 'For authors': 'For authors', 'For reviewers': 'For reviewers' };
  return NAV.map((g) => ({ title: short[g.title], items: g.items.filter(([, h]) => has(h)).map(([text, url]) => ({ text, url })) }))
    .concat([{ title: 'OSCR', items: OSCR_LINKS.filter(([, h]) => has(h)).map(([text, url]) => ({ text, url })) }]);
}
function legalLine(name, built) {
  const has = (href) => built.has(fileOf(href));
  return `<div class="j-legal"><div class="j-wrap">${esc(name)}. Reports are published under the <a href="https://creativecommons.org/licenses/by/4.0/">Creative Commons Attribution 4.0 licence (CC BY 4.0)</a>. `
    + LEGAL.filter(([, h]) => has(h)).map(([t, h]) => `<a href="${h}">${t}</a>`).join(' · ') + '</div></div>';
}

/** The heading of an inner page: the breadcrumb, the title, one sentence under it. Elements' hero, on white. */
function pageHead(R, name, title, lede, crumbs, extra = {}) {
  const trail = [{ name, url: '/index.html', position: '1' }].concat((crumbs || []).map(([n, u], i) => ({ name: n, url: u, position: String(i + 2) })));
  return R('eds-c-hero-basic', Object.assign({ bgColor: 'j-head',
    breadcrumbs: { icon: '#eds-i-chevron-right-small', breadcrumbs: trail },
    title: { headingLevel: '1', text: title }, subtitle: lede }, extra));
}

// ------------------------------------------------------------------------------------------- Markdown
const { DRAWINGS } = require('./drawings.js');
// The fixed pages are Markdown files with a few lines of front matter. Only what the pages use: headings (## and
// ###), {{drawing:name}} on its own line (drawings.js), paragraphs, lists (- and 1.), tables, **bold**, *italic*, `code`, [links](url) and {#id} on a heading.
// Every text is escaped first: a page can hold no markup of its own.
function inline(s) {
  let t = esc(s);
  t = t.replace(/`([^`]+)`/g, '<code>$1</code>');
  t = t.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  t = t.replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>');
  t = t.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, text, url) => `<a href="${url.replace(/"/g, '%22')}">${text}</a>`);
  return t;
}
function markdown(src) {
  const lines = src.replace(/\r\n/g, '\n').split('\n');
  const out = [];
  let i = 0;
  const para = [];
  const flush = () => { if (para.length) { out.push('<p>' + inline(para.join(' ')) + '</p>'); para.length = 0; } };
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { flush(); i++; continue; }
    const d = /^\{\{drawing:([\w-]+)\}\}\s*$/.exec(line);
    if (d) {
      flush();
      if (!DRAWINGS[d[1]]) throw new Error('no drawing named ' + d[1]);
      out.push(DRAWINGS[d[1]]());
      i++; continue;
    }
    const h = /^(#{2,3})\s+(.*?)(?:\s+\{#([\w-]+)\})?\s*$/.exec(line);
    if (h) {
      flush();
      const level = h[1].length;
      out.push(`<h${level} class="${level === 2 ? 'section-title' : 'j-h3'}"${h[3] ? ` id="${h[3]}"` : ''}>${inline(h[2])}</h${level}>`);
      i++; continue;
    }
    if (/^\s*[-*]\s+/.test(line) || /^\s*\d+\.\s+/.test(line)) {
      flush();
      const ordered = /^\s*\d+\.\s+/.test(line);
      const items = [];
      while (i < lines.length && (ordered ? /^\s*\d+\.\s+/ : /^\s*[-*]\s+/).test(lines[i])) {
        let item = lines[i].replace(ordered ? /^\s*\d+\.\s+/ : /^\s*[-*]\s+/, '');
        i++;
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*]|\d+\.)\s+/.test(lines[i])) { item += ' ' + lines[i].trim(); i++; }
        items.push('<li>' + inline(item) + '</li>');
      }
      out.push(ordered ? `<ol class="j-list">${items.join('')}</ol>` : `<ul class="j-list">${items.join('')}</ul>`);
      continue;
    }
    if (/^\|.*\|\s*$/.test(line) && i + 1 < lines.length && /^\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
      flush();
      const cells = (l) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
      const head = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && /^\|.*\|\s*$/.test(lines[i])) { rows.push(cells(lines[i])); i++; }
      out.push('<div class="j-table"><table class="findings"><thead><tr>' + head.map((c) => `<th>${inline(c)}</th>`).join('') + '</tr></thead><tbody>'
        + rows.map((r) => '<tr>' + r.map((c) => `<td>${inline(c)}</td>`).join('') + '</tr>').join('') + '</tbody></table></div>');
      continue;
    }
    para.push(line.trim());
    i++;
  }
  flush();
  return out.join('\n');
}

/** A content file: its front matter (key: value lines between two ---) and its Markdown body. */
function readContent(text) {
  const m = /^---\n([\s\S]*?)\n---\n?([\s\S]*)$/.exec(text.replace(/\r\n/g, '\n'));
  if (!m) throw new Error('a content file needs its front matter between two --- lines');
  const meta = {};
  for (const l of m[1].split('\n')) {
    const kv = /^([\w-]+):\s*(.*)$/.exec(l);
    if (kv) meta[kv[1]] = kv[2].trim();
  }
  return { meta, body: m[2] };
}

module.exports = { NAV, LATER, esc, fileOf, masthead, footerGroups, legalLine, pageHead, markdown, readContent, inline };
