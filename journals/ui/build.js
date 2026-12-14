// The journals' interface: builds the interface into dist/ (the stylesheet, the fonts, the logo and the example pages).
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


const sprite = '<svg xmlns="http://www.w3.org/2000/svg" style="display:none">' + ['eds-i-check-circle-medium','eds-i-info-filled-medium','eds-i-chevron-right-small','eds-i-search-medium','eds-i-menu-medium','eds-i-user-account-medium','eds-i-warning-filled-medium']
  .filter(n => fs.existsSync(ICONS + n + '.svg'))
  .map(n => fs.readFileSync(ICONS + n + '.svg','utf8').replace(/<svg[^>]*viewBox="([^"]+)"[^>]*id="([^"]+)"[^>]*>/, '<symbol viewBox="$1" id="$2">').replace('</svg>','</symbol>')).join('') + '</svg>';
const header = R('eds-c-header', {
  logo: { link: 'index.html', src: 'oscr.png', alt: 'OSCR' }, snid: false, headerAccount: true, loggedIn: false,
  loginLink: { url: '#', text: 'Sign in', icon: '#eds-i-user-account-medium' },
  headerNavigation: { navigationText: 'Menu', iconMenu: '#eds-i-menu-medium', searchText: 'Search', iconSearch: '#eds-i-search-medium',
    links: [{ url: 'index.html', text: 'Reports' }, { url: '#', text: 'The standard' }, { url: '#', text: 'Reviewers' }, { url: '#', text: 'Submit your code' }, { url: '#', text: 'About' }] } });
const footer = R('eds-c-footer', { heading: 'Footer', navigation: { ariaLabel: 'Footer', links: [] }, currentYear: new Date().getFullYear(),
  productGroups: [
    { title: NAME, items: [{ url: '#', text: 'All reports' }, { url: '#', text: 'The OSCR Code Review Standard' }, { url: '#', text: 'Scientific board' }] },
    { title: 'For authors', items: [{ url: '#', text: 'Submit your code' }, { url: '#', text: 'What a certified paper receives' }, { url: '#', text: 'Badges' }] },
    { title: 'For reviewers', items: [{ url: '#', text: 'Apply to review' }, { url: '#', text: 'Cohorts and alumni' }, { url: '#', text: 'Honour code' }] },
    { title: 'OSCR', items: [{ url: '#', text: 'Open Scientific Code Registry' }, { url: '#', text: 'Policies' }, { url: '#', text: 'Privacy' }] }] })
    // Elements' footer writes its owner's copyright: the journals' own pages carry OSCR's (J-5).
  .replace(/&copy; (\d{4}) Springer Nature/, '&copy; $1 Open Scientific Code Registry');
const DEMO_NOTE = '<div class="demo-note">Demonstration page: every paper, name and number on it is invented.</div>';
const page = (title, body, opts = {}) => `<!DOCTYPE html><html lang="en" data-theme="nature"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${title}</title><link rel="stylesheet" href="site.css"></head><body>${sprite}
${opts.note === undefined ? DEMO_NOTE : opts.note}
${header}<main>${body}</main>${footer}${opts.tail || ''}</body></html>`;
const card = (label, title, summary, meta) => '<li>' + R('eds-c-card-with-metadata', { cardLabel: label, title: { headingLevel: '3', text: title, linkUrl: 'report.html' }, summary, metadata: meta }) + '</li>';

const home = R('eds-c-hero-basic', { bgColor: 'oscr-hero',
  title: { headingLevel: '1', text: NAME },
  subtitle: 'Independent, signed peer review of the link between a paper and its code. The machine prepares the evidence in the open; human reviewers decide.',
  metadata: { isMetadataHorizontal: true, isMetadataBig: true, items: [{ text: '12 reports published' }, { text: '48 reviewers in 2 cohorts' }, { text: 'Standard v1.0' }] },
  buttons: [{ linkUrl: '#', text: 'Submit your code', template: 'eds-c-buttonPlain' }, { linkUrl: '#', text: 'Apply to review', variant: 'secondary', template: 'eds-c-buttonPlain' }] })
 + `<div class="u-container"><h2 class="section-title">Latest code review reports</h2><ul class="cards">`
 + card('Code review report', 'Alpha-band phase predicts visual detection in a large EEG cohort (example)', 'Filters, epochs and statistics match the paper. One baseline window differs and was corrected by the authors.', [{ title: 'Level', text: '2, code peer reviewed' }, { title: 'Score', text: '92 / 100' }, { title: 'Published', text: '12 Dec 2026' }])
 + card('Code review report', 'MEG source dynamics of auditory mismatch in children (example)', 'All 14 checked settings match. The code ran in the authors\' own environment.', [{ title: 'Level', text: '2, code peer reviewed' }, { title: 'Score', text: '100 / 100' }, { title: 'Published', text: '9 Dec 2026' }])
 + card('Code review report', 'Sleep spindle density and memory consolidation (example)', 'The paper states a 0.1 Hz high-pass filter; the analysis code applies 1 Hz. The authors have answered.', [{ title: 'Level', text: '1, machine-checked' }, { title: 'Score', text: '78 / 100' }, { title: 'Published', text: '5 Dec 2026' }])
 + `</ul><h2 class="section-title">How a review works</h2><ol class="eds-c-list">
 <li>The machine compares what the paper says with what the code does, and writes every finding with its evidence.</li>
 <li>The authors answer within 14 days and fix their own repository.</li>
 <li>Two reviewers, independently, confirm or reject each finding and write a signed assessment.</li>
 <li>An editor signs; the report is published with a DOI, a certificate and a badge.</li></ol></div>`;
fs.writeFileSync(path.join(OUT, 'index.html'), page(NAME + ' (demonstration)', home));

const report = R('eds-c-hero-basic', { bgColor: 'oscr-hero',
  breadcrumbs: { contrast: true, icon: '#eds-i-chevron-right-small', breadcrumbs: [{ name: NAME, url: 'index.html', position: '1' }, { name: 'Reports', url: 'index.html', position: '2' }, { name: 'OSCR-CR-2026-0012', url: '#', position: '3' }] },
  title: { headingLevel: '1', text: 'Code review report: Alpha-band phase predicts visual detection in a large EEG cohort (example)' },
  subtitle: 'Report OSCR-CR-2026-0012. Paper DOI 10.0000/example.2026.001. Code at commit a1b2c3d.',
  metadata: { isMetadataHorizontal: true, items: [{ text: 'Level 2, code peer reviewed' }, { text: 'Score 92 / 100' }, { text: '2 reviewers, 95 % agreement' }, { text: 'Published 12 Dec 2026' }] },
  buttons: [{ linkUrl: '#', text: 'Download the certificate', template: 'eds-c-buttonPlain' }, { linkUrl: '#', text: 'Cite this report', variant: 'secondary', template: 'eds-c-buttonPlain' }] })
 + `<div class="u-container"><div class="layout"><div>`
 + R('eds-c-status-message', { type: 'success', ariaLabel: 'status', svgTitle: 'Success', iconURL: '#eds-i-check-circle-medium', withTitle: true, title: 'Certified: code peer reviewed', message: 'The code implements the analyses the paper describes. One difference was found and corrected by the authors before publication.' })
 + `<h2 class="section-title">Findings checked by the reviewers</h2>
<table class="findings"><thead><tr><th>Setting</th><th>The paper says</th><th>The code does</th><th>Verdict</th></tr></thead><tbody>
<tr><td>High-pass filter</td><td>0.1 Hz</td><td><code>raw.filter(0.1, 40.)</code><br>preprocess.py, line 42</td><td class="verdict-ok">Same</td></tr>
<tr><td>Low-pass filter</td><td>40 Hz</td><td><code>raw.filter(0.1, 40.)</code><br>preprocess.py, line 42</td><td class="verdict-ok">Same</td></tr>
<tr><td>Epoch window</td><td>-200 to 800 ms</td><td><code>tmin=-0.2, tmax=0.8</code><br>epochs.py, line 17</td><td class="verdict-ok">Same</td></tr>
<tr><td>Baseline</td><td>-200 to 0 ms</td><td><code>baseline=(-0.5, 0)</code><br>epochs.py, line 18</td><td class="verdict-gap">Different, corrected in version 1.1</td></tr>
<tr><td>Permutations</td><td>1,000</td><td><code>n_permutations=1000</code><br>stats.py, line 88</td><td class="verdict-ok">Same</td></tr>
</tbody></table>
<h2 class="section-title">Reviewers' assessment</h2>
<p>"The pipeline is clear and every preprocessing step stated in the Methods is present in the code. The baseline window differed from the paper; the authors corrected the code and documented the change." Signed by the two reviewers (example names).</p>
<h2 class="section-title">Sentence for the paper</h2><p class="cite">The code of this study was peer reviewed by ${NAME} (report OSCR-CR-2026-0012, doi:10.0000/oscr-cr.2026.0012).</p>
</div><aside>
<div class="panel"><h3>Score</h3><p class="score">92</p><p>Weighted share of findings confirmed by both reviewers. 24 of 26 findings checked.</p></div>
<div class="panel"><h3>Certificate and badge</h3><p>Certificate n. 0012, verifiable online. Dynamic badge for the repository README.</p></div>
<div class="panel"><h3>Timeline</h3><p>Submitted 2 Nov 2026<br>Machine dossier 2 Nov 2026<br>Authors' answer 10 Nov 2026<br>Reviews 28 Nov 2026<br>Published 12 Dec 2026</p></div>
</aside></div></div>`;
fs.writeFileSync(path.join(OUT, 'report.html'), page('Code review report (demonstration)', report));


// The structured review page (phase 3). Part 1: what the machine checked (every value of the paper against the
// code, with its evidence; the reviewer may mark it wrong). Part 2: the questions that need a researcher's
// judgement, one at a time. Part 3: the score, the signed assessment, the review file. Elements' own form
// components (fieldset, radio, textarea, checkbox, hint, error message, buttons, status message); review.js
// fills them. A real dossier comes from `oscr findings dossier`.
const errorBox = (id) => `<div id="${id}" hidden>` + R('eds-c-error-message', { errorInputId: id, icon: '#eds-i-warning-filled-medium', text: 'ERRTEXT' })
  .replace('ERRTEXT', `<span id="${id}-text"></span>`) + '</div>';
const button = (text, opts = {}) => R('eds-c-button', Object.assign({ text, template: 'eds-c-buttonPlain' }, opts));
const demoDossier = fs.readFileSync(path.join(__dirname, 'demo-dossier.json'), 'utf8');
JSON.parse(demoDossier); // a broken example stops the build
const templates = '<template id="radio-template">' + R('eds-c-radio', { inputId: 'answer-x', name: 'answer', value: 'x',
    label: { text: 'x', cssClass: 'eds-c-radio__label', emptySuffix: true } }) + '</template>'
  + '<template id="flag-template">' + R('eds-c-checkbox', { inputId: 'wrong-x', name: 'wrong', value: 'yes',
    label: { text: 'The machine is wrong here', cssClass: 'eds-c-checkbox__label', emptySuffix: true } }) + '</template>';
const review = R('eds-c-hero-basic', { bgColor: 'oscr-hero review-hero',
  breadcrumbs: { contrast: true, icon: '#eds-i-chevron-right-small', breadcrumbs: [{ name: NAME, url: 'index.html', position: '1' }, { name: 'Structured review', url: '#', position: '2' }] },
  title: { headingLevel: '1', text: 'Structured review' },
  subtitle: 'The machine has compared every value of the paper with the code. You judge what needs a researcher: whether a difference changes a result, whether a step is missing, whether the method is right, whether the analysis can be redone.' })
 + `<div class="u-container">
<div id="demo-banner" class="review-demo" hidden>This dossier is an example: the paper, the code and the findings are invented.</div>
<div id="load-error" hidden>` + R('eds-c-status-message', { type: 'error', ariaLabel: 'error', svgTitle: 'Error', iconURL: '#eds-i-warning-filled-medium', id: 'load-error-text', message: '' }) + `</div>
<div class="review-paper"><p class="review-kicker">The paper under review</p><h2 id="paper-title" class="review-paper-title"></h2>
<p id="paper-meta" class="review-hint"></p><p><a id="paper-link" href="#" rel="noopener">Open the paper</a>
<span class="review-open"> or <label for="open-file" class="review-file">open another dossier file</label><input id="open-file" type="file" accept=".json,application/json" class="u-visually-hidden"></span></p></div>
<div id="review" class="review-layout" hidden><div>
<section class="review-part"><h2 class="section-title">1. What the machine checked</h2>
<p>The machine read the values the paper states (filters, epochs, baseline, ICA, statistics thresholds) and looked for them in the code. You do not redo this work. Open a line to see its evidence, and mark it when the machine is wrong.</p>
<div id="facts"></div></section>
<section class="review-part"><h2 class="section-title">2. Your judgement</h2>
<form id="card-form" class="review-card" novalidate>
<p id="card-count" class="review-kicker" tabindex="-1"></p><h3 id="card-question" class="review-setting"></h3><p id="card-help" class="review-question"></p>
<div id="card-context" class="review-context"></div>
` + R('eds-c-fieldset', { legend: 'Your answer', inputs: [] }).replace('<div class="eds-l-stack"', '<div id="options" class="eds-l-stack"')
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
 + `<div class="eds-l-cluster review-buttons">` + button('Finish and download my review', { type: 'submit' }) + `<a id="download" class="review-download" hidden>Download it again</a></div></form>
</div><aside class="review-side"><div class="panel"><h3>Questions</h3><p id="progress" class="review-hint"></p><ol id="card-list" class="review-list"></ol>
<p id="saved" class="review-hint" aria-live="polite"></p>` + button('Erase my answers', { type: 'button', id: 'clear', variant: 'tertiary' }) + `</div>
<div class="panel"><h3>How this review works</h3><p>The machine does the mechanical work: it compares the values of the paper with the code. You give what only a researcher can give: a judgement on what the differences mean, on the method, and on whether the work can be redone.</p>
<p>Write why you answer each question. Your words are part of your signed review.</p><p>Your answers stay in this browser until you download your review.</p></div></aside></div></div>` + templates;
const embedded = '<script type="application/json" id="demo-dossier">' + demoDossier.replace(/</g, '\\u003c') + '</script><script src="review.js"></script>';
fs.writeFileSync(path.join(OUT, 'review.html'), page('Structured review (' + NAME + ')', review, { note: '', tail: embedded }));
fs.copyFileSync(path.join(__dirname, 'review.js'), path.join(OUT, 'review.js'));

console.log('built ' + OUT);
