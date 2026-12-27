// The journals' interface: builds the interface into dist/ (the stylesheet, the fonts, the logo, the pages and their scripts).
// The components are Elements' own Handlebars templates, rendered with OSCR's data: no copy of their markup.
// Locked 2026-12-14: see ../README.md. Run: npm ci && npm run build
const fs = require('fs'), path = require('path'), H = require('handlebars'), sass = require('sass');
const CONFIG = JSON.parse(fs.readFileSync(path.join(__dirname, 'config.json'), 'utf8'));
const NAME = CONFIG.name;
const EL = path.join(__dirname, 'node_modules/@springernature/elements');
const ICONS = path.join(EL, 'themes/springernature/img/icons') + '/';
const OUT = path.join(__dirname, 'dist');
// Open fonts only (SIL Open Font License). Nature's paid serif font ships in the package too: never copied (J-6).
const FONTS = ['Lora-Regular', 'Lora-Bold', 'Lora-Italic', 'Lora-BoldItalic', 'SourceSansPro-Regular', 'SourceSansPro-Bold',
  'SourceSansPro-Italic', 'SourceSansPro-BoldItalic', 'SourceSansPro-var', 'SourceSansPro-var-italic'];

(function partials(d) {
  for (const f of fs.readdirSync(d)) {
    const p = path.join(d, f);
    if (fs.statSync(p).isDirectory()) partials(p);
    else if (f.endsWith('.hbs')) H.registerPartial(f.replace('.hbs', ''), fs.readFileSync(p, 'utf8'));
  }
})(path.join(EL, 'components'));
// A partial used inside another template is compiled by Handlebars in place: take it as it is then.
const R = (name, data) => { const p = H.partials[name]; return (typeof p === 'function' ? p : H.compile(p))(data); };

fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(path.join(OUT, 'fonts'), { recursive: true });
for (const f of FONTS) fs.copyFileSync(path.join(EL, 'themes/nature/fonts', f + '.woff2'), path.join(OUT, 'fonts', f + '.woff2'));
fs.copyFileSync(path.join(__dirname, CONFIG.logo), path.join(OUT, 'oscr.png'));
fs.writeFileSync(path.join(OUT, 'site.css'),
  sass.compile(path.join(__dirname, 'theme.scss'), { loadPaths: [__dirname], quietDeps: true, silenceDeprecations: ['import', 'global-builtin', 'mixed-decls', 'color-functions', 'slash-div'] }).css);


const sprite = '<svg xmlns="http://www.w3.org/2000/svg" hidden aria-hidden="true">' + ['eds-i-check-circle-medium','eds-i-info-filled-medium','eds-i-chevron-right-small','eds-i-search-medium','eds-i-menu-medium','eds-i-user-account-medium','eds-i-warning-filled-medium']
  .filter(n => fs.existsSync(ICONS + n + '.svg'))
  .map(n => fs.readFileSync(ICONS + n + '.svg','utf8').replace(/<svg[^>]*viewBox="([^"]+)"[^>]*id="([^"]+)"[^>]*>/, '<symbol viewBox="$1" id="$2">').replace('</svg>','</symbol>')).join('') + '</svg>';
// The masthead, the menu and the footer come from site.js (one list, NAV). A page is first kept in memory and
// written at the end, when the build knows every file it wrote: the menu and the footer link only to pages
// that exist. The account link signs in through ORCID; app.js turns it into the person's name once signed in.
const SITE = require('./site.js');
const TAGLINE = 'Independent, signed peer review of the link between a paper and its code.';
const PENDING = [];
const footerFor = (built) => R('eds-c-footer', { heading: 'Footer', navigation: { ariaLabel: 'Footer', links: [] }, currentYear: new Date().getFullYear(),
  productGroups: SITE.footerGroups(NAME, built) })
    // Elements' footer writes its owner's copyright: the journals' own pages carry OSCR's (J-5).
  .replace(/&copy; (\d{4}) Springer Nature/, '&copy; $1 Open Scientific Code Registry');
const DEMO_NOTE = '<div class="demo-note">Demonstration page: every paper, name and number on it is invented.</div>';
// A page: the masthead, Elements' footer, the one stylesheet, and its scripts (no inline script: the pages'
// policy allows scripts from the journals' own site only). `page` names the page for public.js (body data-page).
// `data-journal` is read by reviewpdf.js for the journal's name.
const page = (title, body, opts = {}) => ({ title, body, opts });
const render = (file, { title, body, opts }, built) => `<!DOCTYPE html><html lang="en" data-theme="nature" data-journal="${NAME}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${title}</title>`
  + (opts.description ? `<meta name="description" content="${SITE.esc(opts.description)}">` : '')
  + `<link rel="icon" href="/favicon.png"><meta property="og:site_name" content="${NAME}"><meta property="og:title" content="${SITE.esc(opts.ogTitle || title)}"><meta property="og:image" content="/share.png">`
  + `<link rel="stylesheet" href="/site.css"><link rel="alternate" type="application/atom+xml" title="${NAME}: reports" href="/feed.xml">${opts.head || ''}</head><body${opts.page ? ` data-page="${opts.page}"` : ''}>${sprite}
${opts.note === undefined ? '' : opts.note}
${SITE.masthead(NAME, TAGLINE, built, opts.current || file)}<main id="main" tabindex="-1">${body}</main>${footerFor(built)}${SITE.legalLine(NAME, built)}<script src="/nav.js"></script>${(opts.scripts || []).map((s) => `<script src="/${s}"></script>`).join('')}${opts.tail || ''}</body></html>`;
const write = (file, p) => { if (typeof p === 'string') { fs.mkdirSync(path.dirname(path.join(OUT, file)), { recursive: true }); fs.writeFileSync(path.join(OUT, file), p); } else PENDING.push([file, p]); };
const say = (id) => `<p id="${id}" class="app-say" role="status" hidden></p>`;
const hero = (title, subtitle, extra = {}) => R('eds-c-hero-basic', Object.assign({ bgColor: 'j-head', title: { headingLevel: '1', text: title }, subtitle }, extra));
// A report in a list: Elements' card, rendered once as a template that public.js fills for each report.
const reportCard = '<template id="report-card"><li class="app-report">' + R('eds-c-card-with-metadata', { cardLabel: 'LABEL', title: { headingLevel: '3', text: 'TITLE', linkUrl: '#' },
  summary: 'SUMMARY', metadata: [{ title: 'Level', text: 'LEVEL' }, { title: 'Score', text: 'SCORE' }, { title: 'Published', text: 'DATE' }] }) + '</li></template>';
const button = (text, opts = {}) => R('eds-c-button', Object.assign({ text, template: 'eds-c-buttonPlain', variant: 'primary' }, opts));

// ---- The home page (the public site's plan, phase 3): the latest report with its picture, six more, the five
// steps, the doors for authors and reviewers, the figures, the feeds. A block with nothing to show stays hidden;
// with no report yet, the first block says the first reports are in review.
const DRAW = require('./drawings.js');
const home = `<h1 class="u-visually-hidden">${NAME}</h1><div class="u-container j-home">
<section class="j-featured" id="home-featured" aria-labelledby="featured-link" hidden>
<a class="j-featured__media" id="featured-media" tabindex="-1" aria-hidden="true"><img id="featured-img" alt=""></a>
<div class="j-featured__text"><p class="j-kicker">The latest report</p><h2 class="j-featured__title"><a id="featured-link"></a></h2>
<p id="featured-journal" class="j-featured__journal"></p><p id="featured-summary" class="j-featured__summary"></p>
<dl class="j-featured__meta"><div><dt>Level</dt><dd id="featured-level"></dd></div><div><dt>Score</dt><dd id="featured-score"></dd></div><div><dt>Published</dt><dd id="featured-date"></dd></div></dl>
<p id="featured-credit" class="j-credit" hidden></p></div></section>
<section class="j-featured j-featured--empty" id="home-first" aria-labelledby="home-first-title">
<div class="j-featured__seal">${DRAW.seal(true)}</div>
<div class="j-featured__text"><p class="j-kicker">The first reports</p><h2 class="j-featured__title" id="home-first-title">The first reports are in review</h2>
<p class="j-featured__summary">The first reviews are on EEG and MEG papers whose code is public. Each report will be published here, signed by its reviewers and its editor, free to read under CC BY 4.0.</p>
<p><a href="/example-report.html">See what a report looks like</a> (an invented example) or <a href="/standard.html">read the review standard</a>.</p></div></section>
<section id="home-more" class="j-block" aria-labelledby="home-more-title" hidden><h2 class="section-title" id="home-more-title">More reports</h2><ul id="home-reports" class="app-reports j-cards"></ul>
<p class="j-more"><a href="/reports.html">All reports</a></p></section>
<section class="j-block" aria-labelledby="how"><h2 class="section-title" id="how">How a review works</h2>${DRAW.steps()}
<p class="j-more"><a href="/standard.html">The review standard, with the questions and the score</a>. <a href="/review.html">Try the review page on an invented example</a>.</p></section>
<section class="j-block j-doors" aria-label="For authors and for reviewers">
<div class="j-door"><h2 class="j-door__title">For authors</h2><p>Have the link between your paper and its code reviewed, for free. You see every finding first and answer it. You receive a signed report, a certificate and a badge for your repository.</p>
<p class="j-door__actions"><a class="eds-c-button eds-c-button--primary" href="/submit.html">Submit a paper</a> <a href="/authors/guide/">The guide for authors</a></p></div>
<div class="j-door"><h2 class="j-door__title">For reviewers</h2><p>Review how other labs turn their Methods into code. Your reviews are signed with your name and ORCID iD and published with each report. PhD students and postdocs are welcome.</p>
<p class="j-door__actions"><a class="eds-c-button eds-c-button--primary" href="/apply.html">Apply to review</a> <a href="/reviewers/guide/">The guide for reviewers</a></p></div></section>
<section id="home-figures" class="j-block" aria-labelledby="home-figures-title" hidden><h2 class="section-title" id="home-figures-title">The journal in figures</h2>
<dl class="j-figures"><div><dt>Reports published</dt><dd id="fig-reports"></dd><dd id="fig-reports-note" class="j-figures__note"></dd></div><div><dt>Signed reviews</dt><dd id="fig-reviews"></dd></div>
<div><dt>Reviewers</dt><dd id="fig-reviewers"></dd><dd id="fig-reviewers-note" class="j-figures__note"></dd></div><div><dt>Mean agreement between reviewers</dt><dd id="fig-agreement"></dd><dd class="j-figures__note">Share of the questions two reviewers answered the same way</dd></div></dl>
<p class="app-meta">Counted from the journal's own database each time this page is opened. <a href="/about/metrics/">What each figure means</a>.</p></section>
<!--NEWS--><section class="j-block j-follow" aria-labelledby="home-follow"><h2 class="j-follow__title" id="home-follow">Follow new reports</h2>
<p>Every new report as an <a href="/feed.xml">Atom feed</a>, and the news as <a href="/news.xml">another one</a>, for a feed reader. More on the <a href="/alerts/">alerts page</a>.</p></section>
</div>` + reportCard;
write('index.html', page(NAME, home, { page: 'home', scripts: ['app.js', 'public.js'] }));

// ---- All the reports, 50 a page.
write('reports.html', page('Reports (' + NAME + ')', hero('Code review reports', 'Every report published by ' + NAME + ', the latest first. A report is frozen when it is published.')
 + `<div class="u-container"><nav class="j-filter" aria-label="Show"><ul><li><a href="/reports.html" data-level="">All levels</a></li><li><a href="/reports.html?level=2" data-level="2">Level 2, code peer reviewed</a></li><li><a href="/reports.html?level=1" data-level="1">Level 1, machine-checked</a></li></ul></nav>
<p class="app-meta">Also: <a href="/collections/">collections</a>, <a href="/archive/">the archive</a>, <a href="/search/">search</a>.</p><ul id="all-reports" class="app-reports"></ul><p id="all-none" class="app-meta" hidden>No report is published yet.</p>
<p class="app-pages"><a id="reports-prev" hidden>Newer reports</a> <a id="reports-next" hidden>Older reports</a></p><p class="app-meta">New reports as a feed: <a href="/feed.xml">feed.xml</a> (Atom).</p></div>` + reportCard, { page: 'reports', scripts: ['app.js', 'public.js'] }));

// ---- One report: its page is written by the Worker at /reports/<id>/ (journals/worker/reportpage.ts) into this
// shell, so that the report's words and Google Scholar's tags are in the page itself. The old report.html?id=
// address is moved there for good by the Worker.
write('templates/report.tmpl', page('{{TITLE}}', '{{REPORT}}', { description: '{{DESCRIPTION}}', head: '{{HEAD}}', current: 'reports.html', ogTitle: '{{TITLE}}' }));

// ---- Collections, the archive and the search: read in the browser from /api/reports/all (public.js).
// A collection gathers the reports of one field. Today the journal reviews EEG and MEG papers only, so the one
// collection holds every report; a new field brings its own collection and its own rule here.
const COLLECTIONS = [{ slug: 'eeg-meg', name: 'EEG and MEG', text: 'Papers that record the brain\'s electrical or magnetic activity from the scalp (electroencephalography, EEG) or above it (magnetoencephalography, MEG), and analyse it with their own code. This is the journal\'s first field: the machine knows the settings of these analyses (filters, epochs, baselines, ICA, statistics).' }];
write('collections/index.html', page('Collections (' + NAME + ')', SITE.pageHead(R, NAME, 'Collections', 'The reports grouped by research field.', [['Reports', '/reports.html'], ['Collections', '/collections/']])
 + `<div class="u-container j-page"><ul class="j-collections">${COLLECTIONS.map((c) => `<li><h2 class="j-door__title"><a href="/collections/${c.slug}/">${SITE.esc(c.name)}</a></h2><p>${SITE.esc(c.text)}</p><p class="app-meta" data-collection-count="${c.slug}"></p></li>`).join('')}</ul></div>`,
 { page: 'collections', scripts: ['app.js', 'public.js'], description: 'The reports of ' + NAME + ', grouped by research field.' }));
for (const c of COLLECTIONS) {
  write('collections/' + c.slug + '/index.html', page(c.name + ' (' + NAME + ')', SITE.pageHead(R, NAME, c.name, c.text, [['Reports', '/reports.html'], ['Collections', '/collections/'], [c.name, '/collections/' + c.slug + '/']])
   + `<div class="u-container j-page" data-collection="${c.slug}"><ul id="collection-reports" class="app-reports j-cards"></ul><p id="collection-none" class="app-meta" hidden>No report in this collection yet. The first reports are in review.</p></div>` + reportCard,
   { page: 'collection', scripts: ['app.js', 'public.js'], description: 'The ' + c.name + ' reports of ' + NAME + '.' }));
}
write('archive/index.html', page('Archive (' + NAME + ')', SITE.pageHead(R, NAME, 'Archive', 'Every report, by year and month of publication.', [['Reports', '/reports.html'], ['Archive', '/archive/']])
 + `<div class="u-container j-page"><div id="archive-list"></div><p id="archive-none" class="app-meta" hidden>No report is published yet. The first reports are in review.</p></div>`,
 { page: 'archive', scripts: ['app.js', 'public.js'], description: 'Every report of ' + NAME + ', by year and month.' }));
write('search/index.html', page('Search (' + NAME + ')', SITE.pageHead(R, NAME, 'Search the reports', 'By the paper\'s title, its journal, its DOI or the report\'s number. The search runs in your browser when you press Search.', [['Reports', '/reports.html'], ['Search', '/search/']])
 + `<div class="u-container j-page"><form class="j-search" action="/search/" method="get" role="search"><label for="q">Words, a DOI or a report number</label><div class="j-search__row"><input id="q" name="q" type="search" maxlength="200" autocomplete="off"><button class="eds-c-button eds-c-button--primary" type="submit">Search</button></div></form>
<p id="search-say" class="app-meta" role="status"></p><ul id="search-results" class="app-reports j-cards"></ul></div>` + reportCard,
 { page: 'search', scripts: ['app.js', 'public.js'], description: 'Search the reports of ' + NAME + '.' }));

// ---- The standard: how a review is made and scored, version 1. The questions come from the dossier format
// (demo-dossier.json, held equal to oscr/dossier.py CARDS by a test), so the page never drifts from the code.
const SETTINGS = ['High-pass filter', 'Low-pass filter', 'Line-noise notch filter', 'Resampling', 'Sampling rate', 'Epoch window',
  'Baseline window', 'Number of ICA components', 'Significance threshold (alpha)', 'Number of permutations', 'Amplitude rejection threshold'];
const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const cardsOf = JSON.parse(fs.readFileSync(path.join(__dirname, 'demo-dossier.json'), 'utf8')).cards;
const questionRows = cardsOf.map((c) => `<tr><td>${esc(c.question)}</td><td>${c.weight}</td><td>${c.options.map((o) => esc(o.label) + ': ' + (o.points === null ? 'out of the score' : o.points)).join('<br>')}</td></tr>`).join('');
write('standard.html', page('The review standard (' + NAME + ')', hero('The ' + NAME + ' review standard, version 1.1', 'How a review of the link between a paper and its code is made, scored and published. Version 1.1 is dated 27 December 2026; version 1 was dated 14 December 2026.')
 + `<div class="u-container app-text">
<h2 class="section-title">1. What is reviewed</h2><p>The link between a paper and its code: does the code do what the Methods say, is anything missing, is the method right, can the analysis be redone. The journals never run the authors' code and never change it. The first reviews are on EEG and MEG papers whose code is public.</p>
<h2 class="section-title">2. What the machine does</h2><p>The machine reads the paper's text and the code as text. It looks for these settings in both: ${SETTINGS.join(', ')}. For each one it writes a fact: the same value in the paper and the code, a different value, a value of the paper not found in the code, a setting the paper states but no code sets, or a setting the code applies but the paper never states. Each fact shows its evidence: the paper's sentence and the code's lines. A local language model reads the differences a second time; its reading is shown, and it never changes a fact.</p>
<h2 class="section-title">3. What the authors do</h2><p>The authors can answer each fact: what the code really does, a fix they made in their own repository, or why a difference does not change a result. Their answers go to the reviewers and are published with the report. When they answer depends on how the paper came to the journal.</p><ul><li>The authors submitted the paper: they see the facts first, and have 14 days to answer before any reviewer reads them.</li><li>The editors chose a published paper from the Open Scientific Code Registry: the review starts at once. The authors find the facts in their account, with their ORCID iD, and can answer until the editor closes the review. Version 1.1 added this second way.</li></ul>
<h2 class="section-title">4. What the reviewers do</h2><p>At least two reviewers, each alone, read the facts and the authors' answers. A reviewer marks a fact when the machine is wrong, and says why. A reviewer never compares numbers by hand: that is the machine's work. A reviewer answers the questions that need a researcher's judgement. Each answer needs a written reason. Each answer is recorded once and can never be changed. The server notes when each question was opened and when it was answered. No reviewer sees another reviewer's answers. The review ends with a signed assessment of 100 to 250 words and the problems the machine missed.</p>
<table class="findings"><thead><tr><th>Question</th><th>Weight</th><th>Answers and their points</th></tr></thead><tbody>${questionRows}</tbody></table>
<p>The first question is asked once for each difference inside a paragraph tied to the code, unless the local model found no real difference. The three others are asked once for the whole paper.</p>
<h2 class="section-title">5. The score</h2><p>Each setting the machine found the same in the paper and the code counts 1 point out of 1. Each answer counts its points times the weight of its question, out of that weight. The score is the points earned divided by the points possible, times 100. "I cannot tell" and "the machine is wrong" are left out of the score; they lower the coverage, which is shown with the score. The report's score is the mean of the reviewers' scores. The agreement is the share of questions to which two reviewers gave the same answer, among the questions both could judge.</p>
<h2 class="section-title">6. Levels</h2><p>Level 1, machine-checked: the facts and the authors' answers, signed by an editor, without reviewers. Level 2, code peer reviewed: at least two finished reviews and an editor's summary. Levels that need running the code are not offered.</p>
<h2 class="section-title">7. Who reviews</h2><p>Any researcher with an ORCID iD can apply, with or without a sponsor. The application is long on purpose. An accepted reviewer joins a named cohort for 6 months and first does 3 training reviews, read by an editor and never published. Then they review real dossiers. The journals' server chooses the paper: its code is in a language the reviewer reads, and a reviewer never reviews a paper they wrote. A reviewer gives a paper back when they have a conflict of interest. Reviews are signed with the reviewer's name and ORCID iD.</p>
<h2 class="section-title" id="honour">8. The honour code</h2><ol class="app-steps"><li>I look at the paper and the code myself.</li><li>My answers and my words are my own judgement.</li><li>I say "I cannot tell" when I cannot tell.</li><li>I declare every conflict of interest, and I do not review the work of my lab, my collaborators or my competitors.</li><li>I keep what I read in a dossier to the review until the report is published.</li></ol>
<h2 class="section-title">9. What a report holds</h2><p>Its number, the paper's DOI, the facts with their verdicts, the places in the code (file and line, never the code itself), the paper's own sentences only when the paper is under an open licence, the authors' answers, the signed reviews, the score, the agreement, the editor's summary and signature, a certificate and a badge. A published report never changes.</p>
</div>`, { scripts: ['app.js'] }));

// ---- The certificate of a report (certificate.html?id=...): one page, to print or save as PDF.
write('certificate.html', page('Certificate (' + NAME + ')', `<div class="u-container">${say('cert-say')}<div id="cert-in" class="app-certificate" hidden>
<p class="app-cert-brand"><img src="/oscr.png" alt="OSCR"> ${NAME}</p><p id="cert-level" class="app-cert-kind"></p>
<p class="app-meta">This certifies that, for the paper</p><h1 id="cert-title" class="app-cert-title"></h1><p id="cert-doi"></p>
<p id="cert-what"></p><p id="cert-score"></p><p id="cert-people"></p><p id="cert-id" class="app-meta"></p>
<p class="app-meta">Anyone can check this certificate at <a id="cert-check"></a></p></div></div>`, { page: 'certificate', scripts: ['app.js', 'public.js'] }));

// ---- The reviewers and alumni who chose to be listed, by cohort.
write('team.html', page('Reviewers (' + NAME + ')', hero('Reviewers', 'The people who review for ' + NAME + ', by cohort. Each cohort is named after a scientist of the past. Only those who chose to be listed appear here.')
 + `<div class="u-container"><div id="team-list"></div><p id="team-none" class="app-meta" hidden>No reviewer is listed yet. <a href="/apply.html">Apply to review</a>.</p></div>`, { page: 'team', scripts: ['app.js', 'public.js'] }));

// ---- The example report (invented), to show what a report looks like before the first is published.
const example = R('eds-c-hero-basic', { bgColor: 'oscr-hero',
  breadcrumbs: { contrast: true, icon: '#eds-i-chevron-right-small', breadcrumbs: [{ name: NAME, url: '/index.html', position: '1' }, { name: 'Reports', url: '/reports.html', position: '2' }, { name: 'An example', url: '/example-report.html', position: '3' }] },
  title: { headingLevel: '1', text: 'Code review report: Alpha-band phase predicts visual detection in a large EEG cohort (example)' },
  subtitle: 'Report OSCR-CR-2026-0000 (example). Paper DOI 10.0000/example.2026.001.',
  metadata: { isMetadataHorizontal: true, items: [{ text: 'Level 2, code peer reviewed' }, { text: 'Score 92 / 100' }, { text: '2 reviewers' }] } })
 + `<div class="u-container"><div class="layout"><div>`
 + R('eds-c-status-message', { type: 'success', ariaLabel: 'status', svgTitle: 'Success', iconURL: '#eds-i-check-circle-medium', withTitle: true, title: 'Code peer reviewed', message: 'The code implements the analyses the paper describes. One difference was found; the authors corrected their code before the review.' })
 + `<h2 class="section-title">What the machine compared</h2>
<table class="findings"><thead><tr><th>Setting</th><th>The paper says</th><th>The code does</th><th>Verdict</th></tr></thead><tbody>
<tr><td>High-pass filter</td><td>0.1 Hz</td><td>0.1 Hz (preprocess.py:42)</td><td class="verdict-ok">Same</td></tr>
<tr><td>Low-pass filter</td><td>40 Hz</td><td>40 Hz (preprocess.py:42)</td><td class="verdict-ok">Same</td></tr>
<tr><td>Epoch window</td><td>-200 to 800 ms</td><td>-0.2 to 0.8 s (epochs.py:17)</td><td class="verdict-ok">Same</td></tr>
<tr><td>Baseline</td><td>-200 to 0 ms</td><td>-0.5 to 0 s (epochs.py:18)</td><td class="verdict-gap">Different</td></tr>
<tr><td>Permutations</td><td>1,000</td><td>1000 (stats.py:88)</td><td class="verdict-ok">Same</td></tr>
</tbody></table>
<h2 class="section-title">The authors' answers</h2><ul><li><strong>On the baseline, the authors:</strong> the code used an older window; we changed it to -200 to 0 ms in version 1.1 and the results do not change.</li></ul>
<h2 class="section-title">The signed reviews</h2>
<section class="app-review"><h3>First reviewer (example name)</h3><p>The pipeline is clear and every preprocessing step stated in the Methods is present in the code. The baseline window differed from the paper; the authors corrected the code and said that the results do not change.</p></section>
<h2 class="section-title">Sentence for the paper</h2><p class="cite">The link between this paper and its code was peer reviewed by ${NAME} (report OSCR-CR-2026-0000).</p>
</div><aside>
<div class="panel"><h3>Score</h3><p class="score">92</p><p>The mean of the reviewers' scores, out of 100.</p></div>
</aside></div></div>`;
write('example-report.html', page('An example report (' + NAME + ')', example, { note: DEMO_NOTE, scripts: ['app.js'] }));

// ---- The account: who you are, your application, your reviews, your papers, the editor's desk.
write('account.html', page('Your account (' + NAME + ')', hero('Your account', 'Sign in with your ORCID iD. The journals ask for an email address only to send you a message you want, about a paper you submit or your application to review.')
 + `<div class="u-container">${say('account-say')}
<div id="account-out" hidden><p id="account-unavailable" class="app-meta" hidden>The journals are not open yet: sign-in comes with the first pilot.</p>
<p>Sign in with ORCID to apply to review, to answer the findings on your own paper, or to review.</p>` + button('Sign in with ORCID', { linkUrl: '/api/auth/orcid/start?return=/account.html', id: 'sign-in' }) + `</div>
<div id="account-in" hidden>
<h2 class="section-title">You</h2><p><strong id="account-name"></strong>, ORCID <a id="account-orcid" rel="noopener"></a></p><p id="account-role"></p>
<p><a id="apply-link" href="/apply.html">Apply to review</a> <a id="editor-link" href="/editor.html" hidden>The editor's desk</a></p>
<h2 class="section-title">Your reviews</h2><ul id="my-reviews" class="app-list"></ul><p id="my-reviews-none" class="app-meta">You have no paper to review.</p>
<div id="my-next" class="panel" hidden><p id="my-next-text"></p>` + button('Give me a paper to review', { type: 'button', id: 'my-next-ask' }) + `<p id="my-next-say" class="app-say" role="status" hidden></p></div>
<section id="my-submissions-section" hidden><h2 class="section-title">Your submissions</h2><ul id="my-submissions" class="app-list"></ul><p><a href="/submit.html">Submit another paper</a></p></section>
<section id="my-papers-section" hidden><h2 class="section-title">Your papers</h2><p>The machine has read these papers of yours. You can answer each finding: the reviewers read your answers with the dossier.</p><ul id="my-papers" class="app-list"></ul></section>
<section id="my-messages-section" hidden><h2 class="section-title">Your messages to the editors</h2><ul id="my-messages" class="j-message-queue"></ul><p><a href="/contact/">Write to the editors</a></p></section>
<section id="my-photo-section" hidden><h2 class="section-title">Your photo</h2>
<p>Optional. With your consent, the reviewers' page shows your photo next to your name, once an editor has approved it. Without a photo, it shows your initials. You can delete it here at any time, and it is deleted at once.</p>
<p id="my-photo-status" class="app-meta"></p><p id="my-photo-say" class="app-say" role="status" hidden></p>
<form id="my-photo-form" class="app-form" novalidate><div class="eds-c-form__field"><label class="eds-c-form__label" for="my-photo-file">A JPEG, PNG or WebP picture of your face, at most 300 KB</label><input id="my-photo-file" type="file" accept="image/jpeg,image/png,image/webp"></div>
<div class="eds-c-form__field"><input id="my-photo-consent" type="checkbox"> <label for="my-photo-consent">I agree that this photo is shown on the reviewers' page with my name, until I delete it.</label></div>
<p><button class="eds-c-button eds-c-button--primary" type="submit">Send my photo</button> <button id="my-photo-remove" class="eds-c-button eds-c-button--tertiary" type="button" hidden>Delete my photo</button></p></form></section>
<p>` + button('Sign out', { type: 'button', id: 'sign-out', variant: 'tertiary' }) + `</p></div></div>`, { scripts: ['app.js', 'account.js', 'photo.js', 'contact.js'] }));

// ---- The editor's check of the photos people send (photos.ts): a page of its own, with its own script.
write('editor-photos.html', page('Photos to check (' + NAME + ')', `<div class="u-container"><h1 class="app-title">Photos to check</h1>${say('photos-say')}
<p>A photo is shown on the reviewers' page only once an editor approves it. Approve a photo that shows the person's face and nothing that should not be public. A refused photo is deleted.</p>
<p><a href="/editor.html">Back to the editor's desk</a></p><ul id="photos-list" class="j-photo-queue"></ul><p id="photos-none" class="app-meta" hidden>No photo is waiting.</p></div>`,
 { scripts: ['app.js', 'editor-photos.js'] }));

// ---- The application to review: open to anyone, long on purpose. The exercise's excerpt is invented.
const exercise = `<template id="exercise"><div class="app-exercise"><p class="review-kicker">The exercise (an invented excerpt)</p>
<p class="review-sentence">Methods: "EEG data were band-pass filtered between 1 and 40 Hz, cut into epochs from 200 ms before to 800 ms after the stimulus, and corrected with the 200 ms before the stimulus as baseline. Epochs with a peak-to-peak amplitude above 100 µV were rejected. Conditions were compared with a cluster-based permutation test (1,000 permutations)."</p>
<ol class="review-lines app-excerpt"><li><code>raw.filter(0.1, 40.)</code></li><li><code>epochs = mne.Epochs(raw, events, tmin=-0.2, tmax=0.8, baseline=(None, 0), reject=dict(eeg=150e-6))</code></li><li><code>evoked = epochs.average()</code></li><li><code>t, clusters, p, _ = permutation_cluster_test([a, b], n_permutations=100)</code></li></ol></div></template>`;
/** The questions and the languages, shared with the Worker (worker/people.ts). */
const form = JSON.parse(fs.readFileSync(path.join(__dirname, 'application.json'), 'utf8'));
const question = `<template id="question-template"><div class="eds-c-form__field app-question">`
 + R('eds-c-textarea', { inputId: 'q-x', name: 'q-x', rows: 4, emptySuffix: true, label: { text: 'LABEL', emptySuffix: true }, hint: { hintText: 'HINT' } })
   .replace('HINT', '<span></span>').replace(/>\s*LABEL\s*</, '><')
 + `<p class="app-count app-meta" aria-live="polite"></p></div></template>`;
const consent = (id, text) => R('eds-c-checkbox', { inputId: 'consent-' + id, name: id, value: 'yes', label: { text, cssClass: 'eds-c-checkbox__label', emptySuffix: true } });
write('apply.html', page('Apply to review (' + NAME + ')', hero('Apply to review', 'Open to every researcher with an ORCID iD, with or without a sponsor. The application is long on purpose: the editors read every answer.')
 + `<div class="u-container">${say('apply-say')}
<div id="apply-out" hidden><div class="panel"><p>Sign in with your ORCID iD to apply. An application needs no email address.</p>` + button('Sign in with ORCID', { linkUrl: '/api/auth/orcid/start?return=/apply.html', id: 'apply-sign-in' }) + `</div>
<h2 class="section-title">What you will be asked</h2><p>There are ${form.questions.length} questions to answer in writing, and the shortest complete application has ${form.questions.reduce((n, q) => n + q.min, 0)} words. You also tick the programming languages you read (${form.languages.join(', ')}). You can prepare your answers before you sign in.</p>
<ol class="app-steps">${form.questions.map((q) => `<li><strong>${esc(q.label)}${/[?]$/.test(q.label) ? '' : '.'}</strong> ${esc(q.hint)}${q.id === 'hours' ? '' : ` Between ${q.min} and ${q.max} words.`}</li>`).join('')}</ol>
` + exercise.replace('<template id="exercise">', '').replace('</template>', '') + `</div>
<form id="apply-form" class="app-form" novalidate hidden>
<p>What happens: the editors read your application, and the answer appears on <a href="/account.html">your account page</a>. If they accept it, you join a named cohort for 6 months. You then ask for a paper when you have time, one at a time: first 3 training reviews, then real ones. Each paper is yours for 21 days. After 6 months you become an alumnus or alumna.</p>
<p>Reviewers are volunteers: the work is not paid. What the journals keep about you is on <a href="/privacy.html">the privacy page</a>, and the rules are in <a href="/terms/">the terms of use</a>. Your draft is kept in this browser until you send it.</p>
<div id="apply-questions"></div>
<fieldset class="eds-c-form__field"><legend class="eds-c-label">Programming languages you can read</legend><p class="eds-c-hint">Tick Python, MATLAB or both. R is a plus: some papers do their statistics in R. You only get papers whose main languages you ticked.</p>`
 + form.languages.map((l) => R('eds-c-checkbox', { inputId: 'language-' + l, name: 'languages', value: l, label: { text: l, cssClass: 'eds-c-checkbox__label', emptySuffix: true } })).join('')
 + `</fieldset>
<div class="eds-c-form__field"><label class="eds-c-label" for="sponsor">A sponsor's ORCID iD (optional)</label><p class="eds-c-hint">A reviewer or a researcher who knows your work. You can apply without one.</p><input id="sponsor" class="eds-c-form__input app-orcid" placeholder="0000-0000-0000-0000"></div>
<div class="eds-c-form__field" id="apply-email-field" hidden><label class="eds-c-label" for="apply-email">Your email address (optional)</label><p class="eds-c-hint" id="apply-email-hint">For one message only: the editors' decision. Never shown, deleted as soon as they decide. Without it, you read the decision on your account page.</p><input id="apply-email" type="email" class="eds-c-form__input" autocomplete="email"></div>
<h2 class="section-title">Your commitments</h2>`
 + consent('honour', 'Honour code: my reviews will be my own judgement, I will say when I cannot tell, and I will declare every conflict of interest.')
 + consent('term', 'I can give the hours I wrote above for 6 months, and I will do 3 supervised reviews first.')
 + consent('signed', 'I agree that my reviews are published with my name and my ORCID iD, under the CC BY 4.0 licence.')
 + consent('public', 'Optional: list my name and ORCID iD on the reviewers\' page.')
 + `<div class="eds-l-cluster review-buttons">` + button('Send my application', { type: 'submit' }) + button('Withdraw my application', { type: 'button', id: 'apply-withdraw', variant: 'tertiary' }) + `</div></form></div>` + question + exercise,
  { scripts: ['app.js', 'apply.js'] }));

// ---- Submitting a paper: the author signs in, describes the paper, sends the file (PDF or Word) and the code's address.
write('submit.html', page('Submit a paper (' + NAME + ')', hero('Submit a paper and its code', 'Send your paper as a PDF or a Word file, with the address of its code. The machine compares what the paper says with what the code does; you answer its findings; two reviewers judge; the report is published here.')
 + `<div class="u-container">${say('submit-say')}
<div id="submit-out" class="panel" hidden><p>Sign in with your ORCID iD to submit a paper. The ORCID iD you use is the one that answers the findings as an author.</p>` + button('Sign in with ORCID', { linkUrl: '/api/auth/orcid/start?return=/submit.html', id: 'submit-sign-in' }) + `</div>
<p id="submit-closed" class="app-meta" hidden>The journals do not take files yet.</p>
<form id="submit-form" class="app-form" novalidate hidden>
<p>What happens: within the hour, the journals' computer reads your file as text and your repository's code, and compares them. It never runs your code. You then get 14 days to answer each finding, for example with a fix in your own repository. Two reviewers judge, an editor signs, and the report is published with its number and a badge for your README.</p>
<div class="eds-c-form__field"><label class="eds-c-label" for="sub-title">Title of the paper</label><input id="sub-title" class="eds-c-form__input" maxlength="400"></div>
<div class="eds-c-form__field"><label class="eds-c-label" for="sub-file">The paper (PDF or Word .docx, at most 20 MB)</label><input id="sub-file" type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"></div>
<div class="eds-c-form__field"><label class="eds-c-label" for="sub-repo">Address of the code's repository</label><p class="eds-c-hint">On GitHub, GitLab, Bitbucket or Codeberg, public, for example https://github.com/lab/analysis.</p><input id="sub-repo" class="eds-c-form__input" placeholder="https://github.com/owner/name"></div>
<div class="eds-c-form__field"><label class="eds-c-label" for="sub-doi">DOI of the paper (optional)</label><p class="eds-c-hint">Leave it empty if the paper has no DOI yet.</p><input id="sub-doi" class="eds-c-form__input" placeholder="10.1234/abcd"></div>
<fieldset class="eds-c-form__field"><legend class="eds-c-label">May the report quote sentences of your paper?</legend>`
 + R('eds-c-radio', { inputId: 'sub-licence-cc-by', name: 'licence', value: 'cc-by', label: { text: 'Yes: the paper is under CC BY, or I agree to these sentences being shown under CC BY.', cssClass: 'eds-c-radio__label', emptySuffix: true } })
 + R('eds-c-radio', { inputId: 'sub-licence-none', name: 'licence', value: 'none', label: { text: 'No: the report names each setting and the code\'s file and line, without quoting the paper.', cssClass: 'eds-c-radio__label', emptySuffix: true } })
 + `</fieldset>
<div class="eds-c-form__field" id="sub-email-field" hidden><label class="eds-c-label" for="sub-email">Your email address (optional)</label><p class="eds-c-hint">For three messages only: received, findings ready, report published. Never shown, deleted after the last message.</p><input id="sub-email" type="email" class="eds-c-form__input" autocomplete="email"></div>
<h2 class="section-title">Your commitments</h2>`
 + consent('author', 'I am an author of this paper, and the ORCID iD I signed in with is mine.')
 + consent('public', 'I agree that the report, with the reviewers\' signed assessments and my answers, is published here under the CC BY 4.0 licence when the editor signs it.')
 + consent('honour', 'The paper and its code are mine to submit, and the repository is public.')
 + `<div class="eds-l-cluster review-buttons">` + button('Submit the paper', { type: 'submit', id: 'submit-send' }) + `</div></form></div>`,
  { scripts: ['app.js', 'submit.js'] }));

// ---- The authors' page (author.html?id=N): the findings on their paper, and their answer to each.
write('author.html', page('Your paper (' + NAME + ')', `<div class="u-container">${say('author-say')}
<div id="author-out" class="panel" hidden><p>Sign in with the ORCID iD listed on your paper.</p>` + button('Sign in with ORCID', { linkUrl: '/api/auth/orcid/start?return=/account.html', id: 'author-sign-in' }) + `</div>
<div id="author-in" hidden><p class="review-kicker">The machine's findings on your paper</p><h1 id="author-title" class="app-title"></h1><p id="author-when"></p>
<p>Below are the settings where the machine found a difference, or could not find the paper's value in the code. Answer what you wish: what the code really does, a fix you made in your repository, or why a difference does not change your results. The journals never change your code.</p>
<div id="author-facts"></div><p id="author-matches" class="app-meta"></p>
<h2 class="section-title">Anything else the reviewers should know</h2><div id="author-general"></div></div></div>`, { scripts: ['app.js', 'author.js'] }));

// ---- The editor's desk.
write('editor.html', page('The editor\'s desk (' + NAME + ')', `<div class="u-container"><h1 class="app-title">The editor's desk</h1>${say('editor-say')}
<div id="editor-out" class="panel" hidden><p>Sign in with your ORCID iD.</p>` + button('Sign in with ORCID', { linkUrl: '/api/auth/orcid/start?return=/editor.html', id: 'editor-sign-in' }) + `</div>
<div id="editor-in" hidden>
<p><a href="/editor-photos.html">Photos to check</a> <a href="/editor-messages.html">Messages</a></p>
<h2 class="section-title">Applications</h2><div id="editor-applications"></div><p id="editor-applications-none" class="app-meta" hidden>No application yet.</p>
<h2 class="section-title">Cohorts</h2><ul id="editor-cohorts" class="app-list"></ul><p id="editor-cohorts-none" class="app-meta" hidden>No cohort yet.</p>
<form id="cohort-form" class="app-inline" novalidate>
<div class="eds-c-form__field"><label class="eds-c-label" for="cohort-id">Cohort id (letters, digits, hyphens)</label><input id="cohort-id" class="eds-c-form__input" placeholder="caton-2027"></div>
<div class="eds-c-form__field"><label class="eds-c-label" for="cohort-name">Name</label><input id="cohort-name" class="eds-c-form__input" placeholder="Richard Caton cohort"></div>`
 + button('Create the cohort', { type: 'submit', variant: 'secondary' }) + `</form>${say('cohort-say')}
<h2 class="section-title">Dossiers</h2>
<p>A dossier is made on the Mac by <code>oscr findings dossier --doi D --out dossier.json</code>. Open it here: it goes to the authors for 14 days. The registry's papers and the training papers are sent by <code>oscr journals upload</code>, and reviewers get them from their account without you.</p>
<p><label class="eds-c-label" for="upload">Open a dossier file</label> <input id="upload" type="file" accept=".json,application/json"></p>${say('upload-say')}
<table class="findings"><thead><tr><th>N.</th><th>Paper</th><th>Status</th><th>Reviewers</th><th>Authors' answers</th><th>Report</th></tr></thead><tbody id="editor-dossiers"></tbody></table>
<p id="editor-dossiers-none" class="app-meta" hidden>No dossier yet.</p>
<section id="editor-dossier" class="app-dossier" hidden></section>
<h2 class="section-title">Submissions from authors</h2><p>The Mac takes each file within the hour (<code>oscr journals intake</code>), reads it as text, compares it with the code, and sends the dossier above. The file then leaves Cloudflare.</p>
<table class="findings"><thead><tr><th>N.</th><th>Paper</th><th>Submitted by</th><th>File</th><th>Status</th><th>Dossier</th></tr></thead><tbody id="editor-submissions"></tbody></table>
<p id="editor-submissions-none" class="app-meta" hidden>No submission yet.</p></div></div>`, { scripts: ['app.js', 'editor.js'] }));

// ---- What the journals keep about a person: a change to what they keep changes this page in the same commit.
write('privacy.html', page('Privacy (' + NAME + ')', hero('Privacy', 'What ' + NAME + ' keeps about you, and why. Last changed on 27 December 2026.')
 + `<div class="u-container app-text">
<h2 class="section-title">If you only read</h2><p>Reading the reports needs no account. The journals set no cookie for a reader and keep nothing about you.</p>
<h2 class="section-title">If you sign in</h2><p>You sign in with ORCID. The journals receive your ORCID iD and the name your ORCID record shows. They never read your email address from ORCID. A cookie keeps you signed in; the journals keep only a fingerprint (a SHA-256) of it, never the cookie itself.</p>
<h2 class="section-title">If you apply to review</h2><p>The journals keep your answers, the programming languages you ticked, your sponsor's ORCID iD if you give one, the date, and the editors' decision with their note. Only the editors read an application. While it waits, you can withdraw it: it is then deleted at once. If the form asks for an email address and you give one, it is used for one message only, the editors' decision, sent through Resend (resend.com); no one sees it, and it is deleted as soon as the editors decide. If you ticked the box, your name, your ORCID iD and your cohort are shown on the reviewers' page.</p>
<h2 class="section-title">If you review</h2><p>The journals keep each answer with its reason, the time you opened each question and the time you recorded it, your marks on the machine's findings, your assessment, your signature and your score. If you give a paper back, they keep which paper, why (a conflict of interest, a language or method you do not know, or no time) and when, and delete what you had recorded on it. No other reviewer sees them before the editor decides. When the report is published, your assessment, your name, your ORCID iD and your score are published with it. Your first 3 reviews are training reviews: the editor reads them and writes you a note that only you read; they are never published.</p>
<h2 class="section-title">If you submit a paper</h2><p>The journals keep the paper's title, its DOI if you give one, the address of its code, the licence you chose, your ORCID iD and the dates. Your file (PDF or Word) waits on Cloudflare until the journals' own computer takes it, within the hour; it is then deleted from Cloudflare. That computer reads it as text to compare it with your code, keeps the sentences that the review needs, and deletes the file. The text is never published, except the sentences a report quotes, and only if you chose an open licence (CC BY). If you give an email address, it is used for three messages only: the submission received, the findings ready for your answers, and the report published (or the submission closed, with the reason). It is never shown, never given to anyone, and deleted after the last message. The messages are sent through Resend (resend.com).</p>
<h2 class="section-title">If you are an author of a reviewed paper</h2><p>The journals know you are an author from the ORCID iDs listed on the paper. Your answers to the findings are kept, read by the reviewers and the editor, and published with the report, with your name.</p>
<h2 class="section-title">If you add your photo</h2><p>Only if you are a reviewer, an alumnus or an editor, and only if you choose to. The journals keep the picture, its type and size, and the dates you sent it and an editor decided. Only the editors see it until one approves it; then the reviewers' page shows it with your name. A refused photo is deleted. You can delete your photo from your account at any time, and it is deleted at once, the picture and its record.</p>
<h2 class="section-title">If you write to the editors</h2><p>The journals keep what your message is about, the report's number if you give one, your text, the editors' answer and the dates. Signed in, the message is tied to your ORCID iD and you read the answer in your account. Without signing in, it is tied to no one: Cloudflare Turnstile checks that you are a person (Cloudflare's own privacy policy covers that check), and the journals keep neither your address nor your IP address. A message may not hold an email address. Only the editors read messages. A message is deleted 12 months after it is closed.</p>
<h2 class="section-title">Figures of the reviewed papers</h2><p>A report may show one figure of the paper it reviews, only when the paper is under CC BY or CC0, with its credit line. The journals keep that picture and its credit; no personal datum is in it beyond the authors' names the credit gives.</p>
<h2 class="section-title">What leaves</h2><p>Nothing is sold. The journals run on Cloudflare (their servers and their database). The emails to authors who submit, and to candidates who asked to be told of the decision, go through Resend. A peer-reviewed report is also archived at Zenodo (CERN), with a DOI: the archive holds the published report, so the reviewers' names and ORCID iDs are in it. A published report is public and frozen. The paper's own sentences appear in a report only when the paper is under an open licence; the code is shown only by its file and line, never copied.</p>
<h2 class="section-title">Your rights and who is responsible</h2><p>You can ask for a copy of what the journals keep about you, for a correction, or for its deletion: write to the editors on <a href="/contact/">the contact page</a>, signed in with your ORCID iD. A review published in a report stays with the report, because a published report never changes. The journals are run by the operator of the Open Scientific Code Registry; its name and address are on <a href="https://openscicode.org/privacy/">the registry's privacy page</a>.</p>
</div>`, { scripts: ['app.js'] }));

write('404.html', page('Page not found (' + NAME + ')', `<div class="u-container"><h1 class="app-title">Page not found</h1><p>This page does not exist. <a href="/index.html">Go to the home page</a> or <a href="/reports.html">read the reports</a>.</p></div>`, { scripts: ['app.js'] }));

// The structured review page (phase 3). Part 1: what the machine checked (every value of the paper against the
// code, with its evidence; the reviewer may mark it wrong). Part 2: the questions that need a researcher's
// judgement, one at a time. Part 3: the score, the signed assessment, the review file. Elements' own form
// components (fieldset, radio, textarea, checkbox, hint, error message, buttons, status message); review.js
// fills them. A real dossier comes from `oscr findings dossier`.
const errorBox = (id) => `<div id="${id}" hidden>` + R('eds-c-error-message', { errorInputId: id, icon: '#eds-i-warning-filled-medium', text: 'ERRTEXT' })
  .replace('ERRTEXT', `<span id="${id}-text"></span>`) + '</div>';
const demoDossier = fs.readFileSync(path.join(__dirname, 'demo-dossier.json'), 'utf8');
JSON.parse(demoDossier); // a broken example stops the build
const templates = '<template id="radio-template">' + R('eds-c-radio', { inputId: 'answer-x', name: 'answer', value: 'x',
    label: { text: 'x', cssClass: 'eds-c-radio__label', emptySuffix: true } }) + '</template>'
  + '<template id="flag-template">' + R('eds-c-checkbox', { inputId: 'wrong-x', name: 'wrong', value: 'yes',
    label: { text: 'The machine is wrong here', cssClass: 'eds-c-checkbox__label', emptySuffix: true } }) + '</template>';
const review = R('eds-c-hero-basic', { bgColor: 'oscr-hero review-hero',
  breadcrumbs: { contrast: true, icon: '#eds-i-chevron-right-small', breadcrumbs: [{ name: NAME, url: '/index.html', position: '1' }, { name: 'Structured review', url: '/review.html', position: '2' }] },
  title: { headingLevel: '1', text: 'Structured review' },
  subtitle: 'The machine has compared every value of the paper with the code. You judge what needs a researcher: whether a difference changes a result, whether a step is missing, whether the method is right, whether the analysis can be redone.' })
 + `<div class="u-container">
<p id="review-status" class="app-say is-ok" role="status" hidden></p>
<div id="demo-banner" class="review-demo" hidden>This dossier is an example: the paper, the code and the findings are invented.</div>
<div id="load-error" hidden>` + R('eds-c-status-message', { type: 'error', ariaLabel: 'error', svgTitle: 'Error', iconURL: '#eds-i-warning-filled-medium', id: 'load-error-text', message: '' }) + `</div>
<div class="review-paper"><p class="review-kicker">The paper under review</p><h2 id="paper-title" class="review-paper-title"></h2>
<p id="paper-meta" class="review-hint"></p><p><a id="paper-link" href="#" rel="noopener">Open the paper</a>
<span class="review-open"> or <label for="open-file" class="review-file">open another dossier file</label><input id="open-file" type="file" accept=".json,application/json" class="u-visually-hidden"></span></p></div>
<details id="give-back" class="panel" hidden><summary>I cannot review this paper</summary>
<p>Give it back, and it goes to someone else. What you recorded on it is deleted, and you do not get it again. You can give back 3 papers in 30 days.</p><div class="eds-l-stack">`
 + [['conflict', 'I have a conflict of interest: it is the work of my lab, a collaborator or a competitor.'], ['skills', 'I do not know its programming language or its methods well enough.'], ['time', 'I do not have the time.']]
   .map(([v, text]) => R('eds-c-radio', { inputId: 'give-back-' + v, name: 'give-back', value: v, label: { text, cssClass: 'eds-c-radio__label', emptySuffix: true } })).join('')
 + `</div><p>` + button('Give this paper back', { type: 'button', id: 'give-back-send', variant: 'secondary' }) + `</p><p id="give-back-say" class="app-say" role="status" hidden></p></details>
<div id="review" class="review-layout" hidden><div>
<section class="review-part"><h2 class="section-title">1. What the machine checked</h2>
<p>The machine read the values the paper states (filters, epochs, baseline, ICA, statistics thresholds) and looked for them in the code. You do not redo this work. Open a line to see its evidence, and mark it when the machine is wrong.</p>
<div id="facts"></div></section>
<section class="review-part"><h2 class="section-title">2. Your judgement</h2>
<form id="card-form" class="review-card" novalidate>
<p id="card-count" class="review-kicker" tabindex="-1"></p><h3 id="card-question" class="review-setting"></h3><p id="card-help" class="review-question"></p>
<div id="card-context" class="review-context"></div>
` + R('eds-c-fieldset', { legend: 'Your answer', inputs: [] }).replace('<div class="eds-l-stack" style="">', '<div id="options" class="eds-l-stack">')
 + R('eds-c-textarea', { inputId: 'justification', name: 'justification', rows: 5, emptySuffix: true,
    label: { text: 'Why? Say what you looked at and what you conclude', emptySuffix: true },
    hint: { hintText: 'At least MIN words, in your own words. This is part of your signed review.' } })
    .replace('MIN words', '<span id="min-words"></span> words')
 + `<p id="justification-count" class="review-hint" aria-live="polite"></p>` + errorBox('answer-error')
 + `<div class="eds-l-cluster review-buttons">` + button('Record my answer', { type: 'submit', id: 'record' }) + `<p id="recorded" class="review-recorded" hidden></p></div></form>
<div class="eds-l-cluster review-buttons">` + button('Previous question', { type: 'button', id: 'prev', variant: 'secondary' }) + button('Next question', { type: 'button', id: 'next', variant: 'secondary' }) + `</div></section>
<p id="end-locked" class="review-hint"></p>
<form id="end-form" class="review-end" novalidate hidden><h2 class="section-title">3. The end of your review</h2>
<div class="panel review-score"><h3>Your answers give this score</h3><p id="score" class="score"></p><p id="score-text"></p></div>`
 + R('eds-c-textarea', { inputId: 'assessment', name: 'assessment', rows: 9, emptySuffix: true,
    label: { text: 'Your assessment of the link between the paper and its code', emptySuffix: true },
    hint: { hintText: 'Between RANGE words. It is published with your name. Say what the code does well, what differs from the paper, and how much it matters for the results.' } })
    .replace('RANGE', '<span id="assessment-range"></span>')
 + `<p id="assessment-count" class="review-hint" aria-live="polite"></p>`
 + R('eds-c-textarea', { inputId: 'missed', name: 'missed', rows: 4, label: { text: 'Problems the machine missed' },
    hint: { hintText: 'Anything wrong or missing in the code that nothing above asked about.' } })
 + `<div class="eds-c-form__field"><label class="eds-c-label" for="reviewer-name">Your name, as you sign this review</label><input id="reviewer-name" class="eds-c-form__input" autocomplete="name"></div>`
 + R('eds-c-checkbox', { inputId: 'honour', name: 'honour', value: 'yes',
    label: { text: 'Honour code: I looked at the paper and the code myself, my answers and my words are my own judgement, and I have no conflict of interest with the authors.', cssClass: 'eds-c-checkbox__label', emptySuffix: true } })
 + errorBox('end-error')
 + `<div class="eds-l-cluster review-buttons">` + button('Finish my review and download it (PDF)', { type: 'submit', id: 'finish' })
 + button('Download my review (PDF)', { type: 'button', id: 'download-pdf', variant: 'secondary' })
 + `<a id="download" class="review-download" hidden>The review as a data file (JSON)</a></div><p id="pdf-say" class="review-hint" aria-live="polite"></p></form>
</div><aside class="review-side"><div class="panel"><h3>Questions</h3><p id="progress" class="review-hint"></p><ol id="card-list" class="review-list"></ol>
<p id="saved" class="review-hint" aria-live="polite"></p>` + button('Erase my answers', { type: 'button', id: 'clear', variant: 'tertiary' }) + `</div>
<div class="panel"><h3>How this review works</h3><p>The machine does the mechanical work: it compares the values of the paper with the code. You give what only a researcher can give: a judgement on what the differences mean, on the method, and on whether the work can be redone.</p>
<p>Write why you answer each question. Your words are part of your signed review.</p><p id="side-keep">Your answers stay in this browser. At the end, you download your review as a PDF.</p></div></aside></div></div>` + templates;
const embedded = '<script type="application/json" id="demo-dossier">' + demoDossier.replace(/</g, '\\u003c') + '</script><script src="/reviewpdf.js"></script><script src="/review.js"></script>';
write('review.html', page('Structured review (' + NAME + ')', review, { scripts: ['app.js'], tail: embedded }));
// ---- The fixed pages (../content/pages/*.md): the journal, its policies, the guides. Each file says its address,
// its title, the sentence under the title, its breadcrumb and whether it is a draft (a page the owner has not
// reviewed yet says so at its top).
const CONTENT = path.join(__dirname, '..', 'content');
const DRAFT_NOTE = '<div class="j-draft" role="note">Draft: this page describes how the journals work today. It is published before the editors\' final review and may still change.</div>';
for (const f of fs.readdirSync(path.join(CONTENT, 'pages')).filter((f) => f.endsWith('.md')).sort()) {
  const { meta, body } = SITE.readContent(fs.readFileSync(path.join(CONTENT, 'pages', f), 'utf8'));
  if (!/^\/[\w/-]*\/$/.test(meta.path || '')) throw new Error(f + ': path must look like /about/ (got ' + meta.path + ')');
  const crumbs = (meta.crumbs || '').split(';').map((c) => c.trim()).filter(Boolean).map((c) => c.split('|').map((x) => x.trim()));
  const html = SITE.pageHead(R, NAME, meta.title, meta.lede, crumbs.concat([[meta.title, meta.path]]))
    + `<div class="u-container j-page">${meta.draft === 'yes' ? DRAFT_NOTE : ''}<div class="j-prose">${SITE.markdown(body)}</div></div>`;
  write(SITE.fileOf(meta.path), page(meta.title + ' (' + NAME + ')', html, { description: meta.lede, scripts: ['app.js'] }));
}

for (const js of ['app.js', 'review.js', 'reviewpdf.js', 'public.js', 'account.js', 'apply.js', 'author.js', 'editor.js', 'submit.js', 'nav.js', 'photo.js', 'editor-photos.js', 'contact.js', 'editor-messages.js']) fs.copyFileSync(path.join(__dirname, js), path.join(OUT, js));

// ---- News (journals/content/news/*.md): the list, one page each, and their Atom feed, news.xml.
const NEWS = fs.readdirSync(path.join(__dirname, '../content/news')).filter((f) => f.endsWith('.md')).sort().reverse()
  .map((f) => SITE.readContent(fs.readFileSync(path.join(__dirname, '../content/news', f), 'utf8')))
  .map(({ meta, body }) => ({ ...meta, body, href: '/news/' + meta.slug + '/' }));
for (const n of NEWS) {
  if (!/^[a-z0-9-]+$/.test(n.slug) || !/^\d{4}-\d{2}-\d{2}$/.test(n.date) || !n.title || !n.lede) { console.error('news ' + n.slug + ': slug, date, title and lede are needed'); process.exit(1); }
  write('news/' + n.slug + '/index.html', page(n.title + ' (' + NAME + ')', SITE.pageHead(R, NAME, n.title, n.lede, [['Journal', '/about/'], ['News', '/news/'], [n.title, n.href]])
    + `<div class="u-container j-page"><p class="j-kicker">${n.date}</p><div class="j-prose">${SITE.markdown(n.body)}</div></div>`, { description: n.lede, scripts: ['app.js'] }));
}
const newsList = (list) => `<ul class="j-news">${list.map((n) => `<li><p class="j-kicker">${n.date}</p><h3 class="j-news__title"><a href="${n.href}">${SITE.esc(n.title)}</a></h3><p>${SITE.esc(n.lede)}</p></li>`).join('')}</ul>`;
write('news/index.html', page('News (' + NAME + ')', SITE.pageHead(R, NAME, 'News', 'What changes at the journal, with its date. Also as a feed: news.xml.', [['Journal', '/about/'], ['News', '/news/']])
  + `<div class="u-container j-page">${newsList(NEWS)}<p class="app-meta">Follow the news with a feed reader: <a href="/news.xml">news.xml</a> (Atom). <a href="/alerts/">All the ways to follow</a>.</p></div>`, { description: 'The news of ' + NAME + '.', scripts: ['app.js'] }));
{
  const x = (t) => SITE.esc(t);
  const updated = NEWS.length ? NEWS[0].date + 'T00:00:00Z' : '2026-12-14T00:00:00Z';
  fs.writeFileSync(path.join(OUT, 'news.xml'), `<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>${x(NAME)}: news</title><id>https://journals.openscicode.org/news/</id><link href="https://journals.openscicode.org/news/"/><updated>${updated}</updated>`
    + NEWS.map((n) => `<entry><id>https://journals.openscicode.org${n.href}</id><title>${x(n.title)}</title><link href="https://journals.openscicode.org${n.href}"/><updated>${n.date}T00:00:00Z</updated><summary>${x(n.lede)}</summary></entry>`).join('') + '</feed>');
}
// The home page's news block, written now that the news are read (the home page is rendered at the end).
for (const p of PENDING) if (p[0] === 'index.html') p[1].body = p[1].body.replace('<!--NEWS-->', NEWS.length ? `<section class="j-block" aria-labelledby="home-news"><h2 class="section-title" id="home-news">News</h2>${newsList(NEWS.slice(0, 3))}<p class="j-more"><a href="/news/">All news</a></p></section>` : '');

// ---- Journal metrics: what the journal counts, read from /api/stats when the page opens (public.js).
write('about/metrics/index.html', page('Journal metrics (' + NAME + ')', SITE.pageHead(R, NAME, 'Journal metrics', 'What the journal counts about its own work, from its own database, each time this page is opened.', [['Journal', '/about/'], ['Journal metrics', '/about/metrics/']])
 + `<div class="u-container j-page"><dl class="j-figures j-figures--page"><div><dt>Reports published</dt><dd id="m-reports">...</dd></div><div><dt>Peer reviewed (level 2)</dt><dd id="m-level2">...</dd></div><div><dt>Machine-checked (level 1)</dt><dd id="m-level1">...</dd></div><div><dt>Signed reviews</dt><dd id="m-reviews">...</dd></div>
<div><dt>Reviewers in term</dt><dd id="m-reviewers">...</dd></div><div><dt>Alumni</dt><dd id="m-alumni">...</dd></div><div><dt>Cohorts</dt><dd id="m-cohorts">...</dd></div><div><dt>Mean score of level-2 reports</dt><dd id="m-score">...</dd></div><div><dt>Mean agreement between reviewers</dt><dd id="m-agreement">...</dd></div></dl>
<div class="j-prose"><h2 class="section-title">What each figure means</h2>
<ul class="j-list"><li><strong>Reports published</strong>: every report an editor signed and published, at either level.</li><li><strong>Signed reviews</strong>: the finished, signed reviews of submitted papers, including those whose report is not published yet. The 3 training reviews each new reviewer does first are not counted.</li><li><strong>Reviewers in term</strong>: the reviewers whose 6-month term is running. <strong>Alumni</strong>: the reviewers whose term ended.</li><li><strong>Mean score</strong>: the mean of the scores of the level-2 reports, out of 100. The score is explained in <a href="/standard.html">the review standard</a>.</li><li><strong>Mean agreement</strong>: for each level-2 report, the share of the questions to which two reviewers gave the same answer, among the questions both could judge (an answer "I cannot tell" is left out); then the mean over the reports.</li></ul>
<h2 class="section-title">What the journal does not publish</h2><p>The journal has no impact factor and publishes none. It is not indexed in a citation database yet. It does not rank papers or reviewers. When one of these changes, this page will say so, with the date.</p></div></div>`,
 { page: 'metrics', scripts: ['app.js', 'public.js'], description: 'What ' + NAME + ' counts about its own work.' }));

// ---- Contact: every message goes to the editor's desk (contact.ts), never by email.
const TOPIC_OPTS = [['question', 'A question about the journal'], ['correction', 'An error in a report'], ['appeal', 'An appeal by the authors of a reviewed paper'], ['withdraw', 'Withdraw my submission'], ['press', 'Press'], ['accessibility', 'A page is hard to use'], ['other', 'Something else']];
write('contact/index.html', page('Contact (' + NAME + ')', SITE.pageHead(R, NAME, 'Contact the editors', 'Your message goes to the editors\' desk. Signed in with ORCID, you read the answer in your account.', [['Journal', '/about/'], ['Contact', '/contact/']])
 + `<div class="u-container j-page"><div class="j-prose"><p>The editors read every message. Sign in with ORCID to get an answer: it appears in <a href="/account.html">your account</a>. Without signing in, your message reaches the editors, but they cannot answer you privately, since the journal asks for no email address.</p></div>
<p id="contact-say" class="app-say" role="status" hidden></p>
<div id="contact-closed" class="panel" hidden><p>Sign in with ORCID to write to the editors.</p>` + button('Sign in with ORCID', { linkUrl: '/api/auth/orcid/start?return=/contact/', id: 'contact-sign-in' }) + `</div>
<form id="contact-form" class="app-form j-contact" novalidate hidden>
<div class="eds-c-form__field"><label class="eds-c-form__label" for="contact-topic">What your message is about</label><select id="contact-topic"><option value="">Choose one</option>${TOPIC_OPTS.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}</select></div>
<div class="eds-c-form__field"><label class="eds-c-form__label" for="contact-report">The report's number, if your message is about one (optional)</label><input id="contact-report" type="text" maxlength="20" placeholder="OSCR-CR-2027-0001" autocomplete="off"></div>
<div class="eds-c-form__field"><label class="eds-c-form__label" for="contact-text">Your message, 30 to 4,000 characters, without any email address</label><textarea id="contact-text" rows="8" maxlength="4000"></textarea></div>
<div id="contact-human" class="j-human" hidden></div>
<p><button class="eds-c-button eds-c-button--primary" type="submit">Send to the editors</button></p></form></div>`,
 { page: 'contact', scripts: ['app.js', 'contact.js'], description: 'Write to the editors of ' + NAME + '.' }));

// ---- The editors read and answer the messages (contact.ts): a page of its own, with its own script.
write('editor-messages.html', page('Messages (' + NAME + ')', `<div class="u-container"><h1 class="app-title">Messages to the editors</h1>${say('messages-say')}
<p>A signed-in person reads your answer in their account. A visitor who did not sign in gets no answer: write one only to keep a note. Closed messages are deleted 12 months after they are closed.</p>
<p><a href="/editor.html">Back to the editor's desk</a></p><ul id="messages-list" class="j-message-queue"></ul><p id="messages-none" class="app-meta" hidden>No message.</p></div>`,
 { scripts: ['app.js', 'editor-messages.js'] }));

// ---- The portraits of the people the cohorts are named after (journals/content/portraits/<cohort>.json and
// its picture): public domain only, each one checked by hand, with its source and credit (rule J-7).
{
  const PORTRAITS = path.join(__dirname, '../content/portraits');
  const index = {};
  fs.mkdirSync(path.join(OUT, 'portraits'), { recursive: true });
  for (const f of fs.existsSync(PORTRAITS) ? fs.readdirSync(PORTRAITS).filter((n) => n.endsWith('.json')).sort() : []) {
    const p = JSON.parse(fs.readFileSync(path.join(PORTRAITS, f), 'utf8'));
    if (!/^(public domain|cc0)$/i.test(p.licence) || !/^https:\/\/commons\.wikimedia\.org\//.test(p.source) || !/^[\w-]+\.(jpg|png|webp)$/.test(p.file)) {
      console.error('portrait ' + f + ': public domain or CC0, a Wikimedia Commons source and a picture file are needed'); process.exit(1);
    }
    fs.copyFileSync(path.join(PORTRAITS, p.file), path.join(OUT, 'portraits', p.file));
    index[f.replace(/\.json$/, '')] = { name: p.name, file: p.file, credit: p.credit, source: p.source };
  }
  fs.writeFileSync(path.join(OUT, 'portraits', 'index.json'), JSON.stringify(index));
}

// ---- Write every page, now that the build knows every file: the menu and the footer link only to pages that
// exist. Then every link of every page is checked: a link to a file that was never built stops the build.
fs.copyFileSync(path.join(__dirname, '../../website/public/favicon-32.png'), path.join(OUT, 'favicon.png'));
fs.copyFileSync(path.join(__dirname, 'share.png'), path.join(OUT, 'share.png'));
const BUILT = new Set(PENDING.map(([f]) => f));
(function walk(d, rel) { for (const f of fs.readdirSync(d)) { const p = path.join(d, f); if (fs.statSync(p).isDirectory()) walk(p, rel + f + '/'); else BUILT.add(rel + f); } })(OUT, '');
for (const [file, p] of PENDING) {
  fs.mkdirSync(path.dirname(path.join(OUT, file)), { recursive: true });
  fs.writeFileSync(path.join(OUT, file), render(file, p, BUILT));
}
// The Worker answers these paths itself (journals/worker/index.ts); every other site link is a built file.
const WORKER = [/^\/api\//, /^\/badge\//, /^\/feed\.xml$/, /^\/news\.xml$/, /^\/reports\/OSCR-CR-/, /^\/figures\//];
// Pages written by a later phase of the public site's plan; empty once every phase is in (the last phase checks it).
const LATER = SITE.LATER;
const broken = [];
for (const file of BUILT) {
  if (!file.endsWith('.html')) continue;
  const html = fs.readFileSync(path.join(OUT, file), 'utf8');
  for (const m of html.matchAll(/(?:href|src)="(\/[^"]*)"/g)) {
    const href = m[1].replace(/&amp;/g, '&');
    if (WORKER.some((r) => r.test(href)) || href.startsWith('//') || LATER.includes(href.split('#')[0])) continue;
    const target = SITE.fileOf(href);
    if (target !== null && target !== '' && !BUILT.has(target)) broken.push(file + ' -> ' + href);
  }
}
if (broken.length) { console.error('links to files that were never built:\n  ' + broken.join('\n  ')); process.exit(1); }

// The sitemap's fixed pages (the Worker adds every report, /sitemap.xml) and robots.txt. Pages for a signed-in
// person, the review page and the shells are left out.
const PRIVATE = /^(account|apply|author|editor|editor-photos|editor-messages|review|submit|certificate|404)\.html$|^templates\//;
const PUBLIC_PAGES = [...BUILT].filter((f) => f.endsWith('.html') && !PRIVATE.test(f))
  .map((f) => '/' + f.replace(/(^|\/)index\.html$/, '$1')).sort();
fs.writeFileSync(path.join(OUT, 'site-pages.json'), JSON.stringify(PUBLIC_PAGES));
fs.writeFileSync(path.join(OUT, 'robots.txt'), 'User-agent: *\nDisallow: /api/\nDisallow: /account.html\nDisallow: /editor.html\nDisallow: /review.html\nSitemap: https://journals.openscicode.org/sitemap.xml\n');
// The static pages' headers (phase 7). Cloudflare serves a page no Worker code answers with these: the same
// policy as the Worker's own answers (worker/index.ts SECURE, held equal by tests/test_journals_ui.py); the
// contact page adds Cloudflare Turnstile, the check that a visitor who does not sign in is a person.
const CSP = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self' https://orcid.org https://sandbox.orcid.org";
const CSP_CONTACT = CSP.replace("script-src 'self'", "script-src 'self' https://challenges.cloudflare.com").replace("frame-ancestors", "frame-src https://challenges.cloudflare.com; frame-ancestors");
const SAFE = "  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin-when-cross-origin\n  Permissions-Policy: camera=(), microphone=(), geolocation=()\n  Strict-Transport-Security: max-age=31536000\n";
fs.writeFileSync(path.join(OUT, '_headers'), '/*\n' + SAFE + '  Content-Security-Policy: ' + CSP + '\n'
  + ['/contact', '/contact/'].map((p) => p + '\n  ! Content-Security-Policy\n  Content-Security-Policy: ' + CSP_CONTACT + '\n').join(''));

// The PDF maker of the review (reviewpdf.js), loaded only when a reviewer asks for the file: pdf-lib and its
// font reader, both MIT, pinned in package.json, with their licence.
fs.mkdirSync(path.join(OUT, 'vendor'), { recursive: true });
const NM = path.join(__dirname, 'node_modules');
fs.copyFileSync(path.join(NM, 'pdf-lib/dist/pdf-lib.min.js'), path.join(OUT, 'vendor/pdf-lib.min.js'));
fs.copyFileSync(path.join(NM, '@pdf-lib/fontkit/dist/fontkit.umd.min.js'), path.join(OUT, 'vendor/fontkit.min.js'));
fs.writeFileSync(path.join(OUT, 'vendor/LICENSES.txt'), 'pdf-lib.min.js: pdf-lib ' + require(path.join(NM, 'pdf-lib/package.json')).version
  + ' (with pako, MIT, and tslib, 0BSD).\nfontkit.min.js: @pdf-lib/fontkit ' + require(path.join(NM, '@pdf-lib/fontkit/package.json')).version
  + ', MIT, Copyright (c) Andrew Dillon, a fork of fontkit by Devon Govett, MIT.\n\n' + fs.readFileSync(path.join(NM, 'pdf-lib/LICENSE.md'), 'utf8'));
// The review's PDF embeds the same open fonts as the pages, as TrueType: the PDF library cannot cut a WOFF2 file
// down to the letters used, so the build unpacks the WOFF2 files (wawoff2, MIT, Google's woff2 decoder).
const PDF_FONTS = ['Lora-Regular', 'Lora-Bold', 'Lora-Italic', 'SourceSansPro-Regular', 'SourceSansPro-Bold'];
fs.mkdirSync(path.join(OUT, 'fonts/pdf'), { recursive: true });
(async () => {
  // One at a time, each copied out at once: the decoder's answers share one memory, so a second call overwrites the first.
  for (const f of PDF_FONTS) {
    const ttf = Buffer.from(await require('wawoff2').decompress(fs.readFileSync(path.join(OUT, 'fonts', f + '.woff2'))));
    if (ttf.readUInt32BE(0) !== 0x00010000) throw new Error(f + ': not a TrueType font after unpacking');
    fs.writeFileSync(path.join(OUT, 'fonts/pdf', f + '.ttf'), ttf);
  }
})().catch((e) => { console.error('the PDF fonts could not be unpacked:', e); process.exitCode = 1; });

console.log('built ' + OUT);
