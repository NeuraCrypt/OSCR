// The journal's own drawings (rule J-7): inline SVG written at build time, so they use the page's own fonts
// (Lora, Source Sans Pro) and carry no file of their own. Each one is a figure with a text alternative
// (role="img", <title>, <desc>) and a caption; colours are attributes (the page's policy refuses style
// attributes), and every meaning is also written in words, never left to colour alone.
//
//   steps()   the five steps of a review (About, the home page)
//   levels()  the four levels, the two offered and the two that are not (Levels and badge)
//   seal()    the seal of a peer-reviewed report (Levels and badge, the certificate)

const BLUE = '#073f8c';
const NIGHT = '#05305f';
const PALE = '#eef3fa';
const LINE = '#c9d3e1';
const INK = '#1b1f24';
const GREY = '#5b6472';
const GOLD = '#9a7b1c';
const INK2 = '#3d4550';
const SANS = "'Source Sans Pro', 'Helvetica Neue', Arial, sans-serif";
const SERIF = "Lora, Georgia, serif";

const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);

/** An inline SVG as a figure: its title and description for screen readers, its caption for everyone. With
 *  `narrow` (the inner markup and viewBox of a tall version), a phone shows that one instead (theme.scss). */
function figure(id, viewBox, title, desc, inner, caption, narrow) {
  const svg = (suffix, box, body, cls) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${box}" role="img" class="${cls}" aria-labelledby="drawing-${id}${suffix}-t drawing-${id}${suffix}-d">`
    + `<title id="drawing-${id}${suffix}-t">${esc(title)}</title><desc id="drawing-${id}${suffix}-d">${esc(desc)}</desc>${body}</svg>`;
  return `<figure class="j-drawing" id="drawing-${id}">`
    + svg('', viewBox, inner, narrow ? 'j-drawing__wide' : 'j-drawing__one')
    + (narrow ? svg('-narrow', narrow[0], narrow[1], 'j-drawing__narrow') : '')
    + (caption ? `<figcaption>${esc(caption)}</figcaption>` : '') + '</figure>';
}

/** Lines of text, one tspan a line, centred on x. */
function lines(x, y, list, size, opts = {}) {
  const lh = Math.round(size * 1.27);
  return `<text x="${x}" y="${y}" text-anchor="${opts.anchor || 'middle'}" font-family="${opts.font || SANS}" font-size="${size}" font-weight="${opts.weight || 400}" fill="${opts.fill || INK}">`
    + list.map((l, i) => `<tspan x="${x}" dy="${i ? lh : 0}">${esc(l)}</tspan>`).join('') + '</text>';
}

const STEPS = [
  ['Software compares', ['Each setting the paper', 'states (filters, windows,', 'thresholds) with the code,', 'read as text, never run.']],
  ['The authors reply', ['They see the settings', 'that differ first and', 'have 14 days to reply', 'to each one.']],
  ['Reviewers judge', ['Two or more, each on', 'their own, judge if the', 'code does what the paper', 'says, with a reason.']],
  ['An editor signs', ['Reads the reviews and', 'the replies, writes a', 'summary and signs', 'the report.']],
  ['Report published', ['Free to read, with a', 'certificate, a badge for', 'the code\'s page and,', 'at level 2, a DOI.']],
];

function steps() {
  const w = 190, gap = 12, top = 44, h = 222;
  let inner = '';
  STEPS.forEach(([head, body], i) => {
    const x = i * (w + gap);
    const cx = x + w / 2;
    inner += `<rect x="${x + 1}" y="${top}" width="${w - 2}" height="${h}" rx="6" fill="#fff" stroke="${i === 2 ? BLUE : LINE}" stroke-width="${i === 2 ? 2 : 1.5}"${i === 2 ? ' stroke-dasharray="6 5"' : ''}/>`;
    if (i === 2) inner += lines(cx, top + h - 12, ['Level 2 reports only'], 13, { weight: 700, fill: BLUE });
    inner += `<circle cx="${cx}" cy="${top + 36}" r="20" fill="${BLUE}"/>`;
    inner += lines(cx, top + 43, [String(i + 1)], 20, { weight: 700, fill: '#fff' });
    inner += lines(cx, top + 92, [head], 18, { font: SERIF, weight: 700 });
    inner += lines(cx, top + 122, body, 15, { fill: INK });
    if (i < 4) {
      const ax = x + w + 1;
      inner += `<path d="M${ax - 3} ${top + h / 2 - 11} L${ax + gap} ${top + h / 2} L${ax - 3} ${top + h / 2 + 11} Z" fill="${BLUE}"/>`;
    }
  });
  const total = 5 * w + 4 * gap;
  inner = lines(0, 22, ['How a paper\'s Methods are checked against its code, in five steps'], 19, { anchor: 'start', font: SERIF, weight: 700 }) + inner;
  // The tall version, for a phone: one row a step, the number on the left, the text wrapped at 40 characters.
  const wrap = (t, n) => t.split(' ').reduce((acc, word) => {
    const last = acc[acc.length - 1];
    if (last && (last + ' ' + word).length <= n) acc[acc.length - 1] = last + ' ' + word; else acc.push(word);
    return acc;
  }, []);
  let tall = '', ty = 0;
  STEPS.forEach(([head, body], i) => {
    const text = wrap(body.join(' '), 40);
    const bh = 50 + text.length * 19;
    tall += `<rect x="1" y="${ty + 1}" width="398" height="${bh}" rx="6" fill="#fff" stroke="${i === 2 ? BLUE : LINE}" stroke-width="${i === 2 ? 2 : 1.5}"${i === 2 ? ' stroke-dasharray="6 5"' : ''}/>`;
    tall += `<circle cx="36" cy="${ty + bh / 2}" r="18" fill="${BLUE}"/>` + lines(36, ty + bh / 2 + 7, [String(i + 1)], 18, { weight: 700, fill: '#fff' });
    tall += lines(68, ty + 30, [i === 2 ? head + ' (level 2 only)' : head], 18, { font: SERIF, weight: 700, anchor: 'start' });
    tall += lines(68, ty + 54, text, 15, { fill: INK, anchor: 'start' });
    if (i < 4) tall += `<path d="M28 ${ty + bh + 2} L36 ${ty + bh + 14} L44 ${ty + bh + 2} Z" fill="${BLUE}"/>`;
    ty += bh + 16;
  });
  return figure('steps', `0 0 ${total} ${top + h + 10}`, 'How a review is made, in five steps',
    'Five boxes in a row, from left to right. 1, software compares each setting the paper states, such as filters, windows and thresholds, with the code, read as text and never run. '
    + '2, the authors see the settings that differ first and have 14 days to reply to each one. 3, for level 2 reports only, two reviewers or more, each on their own, judge if the code does what the paper says, with a reason. '
    + '4, an editor reads the reviews and the replies, writes a summary and signs the report. 5, the report is published, free to read, with a certificate, a badge for the code\'s page and, at level 2, a DOI.',
    inner, 'Two levels of report: level 1 is checked by the software and signed by an editor; level 2 adds step 3, the reviewers. The dashed box marks that step.', [`0 0 400 ${ty}`, tall]);
}

const LEVELS = [
  [1, 'Machine-checked', ['Software checks that', 'the paper\'s numbers', 'match the code. Authors', 'reply. An editor signs.'], true],
  [2, 'Code peer reviewed', ['Level 1, plus two', 'reviewers or more judge', 'the code and sign.', 'The report gets a DOI.'], true],
  [3, 'Code executed', ['Level 2, plus someone', 'runs the code in a', 'clean environment.'], false],
  [4, 'Results reproduced', ['Level 3, plus someone', 'computes the paper\'s', 'main numbers again.'], false],
];

function levels() {
  const w = 230, gap = 14, base = 360;
  let inner = '';
  LEVELS.forEach(([n, name, body, offered], i) => {
    const x = i * (w + gap);
    const h = 250 + i * 22;
    const y = base - h;
    const cx = x + w / 2;
    inner += `<rect x="${x + 1}" y="${y}" width="${w - 2}" height="${h}" rx="6" fill="${offered ? PALE : '#fff'}" stroke="${offered ? BLUE : INK2}" stroke-width="2"${offered ? '' : ' stroke-dasharray="7 6"'}/>`;
    const fg = INK;
    inner += lines(cx, y + 34, ['Level ' + n], 16, { weight: 700, fill: offered ? BLUE : INK2 });
    inner += lines(cx, y + 64, [name], 20, { font: SERIF, weight: 700, fill: fg });
    inner += lines(cx, y + 96, body, 15, { fill: INK });
    inner += lines(cx, base - 18, [offered ? 'Offered now' : 'Not offered'], 15, { weight: 700, fill: offered ? BLUE : INK2 });
  });
  const total = 4 * w + 3 * gap;
  inner = lines(0, 22, ['Four levels of checking a report. Each level adds to the one before.'], 19, { anchor: 'start', font: SERIF, weight: 700 }) + inner;
  return figure('levels', `0 0 ${total} ${base + 6}`, 'The four levels of a report',
    'Four columns of growing height, from level 1 to level 4. Level 1, machine-checked: a program compares the paper\'s values with the code, the authors answer and an editor signs; offered now. '
    + 'Level 2, code peer reviewed: level 1, plus two reviewers or more judge the code and sign, and the report gets a DOI; offered now. Level 3, code executed, and level 4, results reproduced, are drawn with a dashed line: '
    + 'they are not offered, because they need running the authors\' code and the journal never runs it.',
    inner, 'Levels 1 and 2 read the code without running it. Levels 3 and 4 would need running it, and the journal never runs the authors\' code.');
}

/** The seal of a level-2 report. `small` drops the figure and the caption, for the certificate. */
function seal(small) {
  const inner = `<circle cx="110" cy="110" r="104" fill="#fff" stroke="${GOLD}" stroke-width="4"/>`
    + `<circle cx="110" cy="110" r="92" fill="none" stroke="${GOLD}" stroke-width="1.5"/>`
    + `<path d="M78 112 L100 134 L144 88" fill="none" stroke="${NIGHT}" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>`
    + lines(110, 58, ['OSCR Journals'], 17, { font: SERIF, weight: 700, fill: NIGHT })
    + lines(110, 166, ['Code peer'], 15, { weight: 700, fill: GOLD })
    + lines(110, 184, ['reviewed'], 15, { weight: 700, fill: GOLD });
  const title = 'Seal of OSCR Journals: code peer reviewed';
  const desc = 'A round seal with a gold ring, a tick in the centre, the name OSCR Journals above it and the words code peer reviewed below it.';
  if (small) return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 220" class="j-seal" role="img" aria-label="${esc(title)}"><title>${esc(title)}</title>${inner}</svg>`;
  return figure('seal', '0 0 220 220', title, desc, inner, 'The seal shown on the certificate of a level-2 report.');
}

const DRAWINGS = { steps, levels, seal: () => seal(false) };

module.exports = { DRAWINGS, steps, levels, seal };
