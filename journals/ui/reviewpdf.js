// OSCR Journals: a review as a PDF file, made in the reviewer's browser (review.html, "Download my review (PDF)").
// The page looks like a LaTeX article: A4, wide margins, numbered sections, justified paragraphs, the page
// number at the foot. Fonts: Lora and Source Sans Pro, the journals' own open fonts, embedded from this site
// (J-6), as TrueType files the build unpacks from the WOFF2 ones; the code's lines in Courier, a font every PDF reader carries (nothing is embedded for it).
// The PDF library (pdf-lib, MIT, with @pdf-lib/fontkit, MIT) is loaded from this site only when a reviewer asks
// for the file. Every text of the dossier and of the review is drawn as text: nothing is read as markup.
(function () {
  'use strict';
  const J = window.journals;
  const PAGE = [595.28, 841.89]; // A4, in points
  const M = { left: 78, right: 78, top: 84, bottom: 76 };
  const WIDTH = PAGE[0] - M.left - M.right;
  const FONTS = { serif: 'Lora-Regular', bold: 'Lora-Bold', italic: 'Lora-Italic', sans: 'SourceSansPro-Regular', sansBold: 'SourceSansPro-Bold' };
  let lib = null;

  function script(src) {
    return new Promise((ok, no) => {
      const s = document.createElement('script');
      s.src = src;
      s.onload = ok;
      s.onerror = () => no(new Error('The PDF maker could not be loaded. Check your connection and try again.'));
      document.head.append(s);
    });
  }
  async function load() {
    if (lib) return lib;
    if (!window.PDFLib) await script('/vendor/pdf-lib.min.js');
    if (!window.fontkit) await script('/vendor/fontkit.min.js');
    lib = { PDFLib: window.PDFLib, fontkit: window.fontkit };
    return lib;
  }

  // Text as it may be drawn: no control character, tabs as spaces, one kind of line end.
  const clean = (s) => String(s == null ? '' : s).replace(/\r\n?/g, '\n').replace(/\t/g, '    ').replace(/[\u0000-\u0009\u000b-\u001f\u007f-\u009f\u200b\ufeff]/g, '');
  // Courier knows the Latin-1 letters only: the others become a question mark.
  const latin1 = (s) => clean(s).replace(/[\u2018\u2019]/g, "'").replace(/[\u201c\u201d]/g, '"').replace(/[\u2013\u2014]/g, '-')
    .replace(/[^ -~\u00a0-\u00ff]/g, '?');
  const day = (iso) => { const d = iso ? new Date(iso) : null; return d && !isNaN(d) ? d.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' }) : ''; };
  const duration = (s) => { s = Math.round(s || 0); const m = Math.floor(s / 60); return (m ? m + ' min ' : '') + (s % 60) + ' s'; };

  // ---- The writer: a cursor that goes down the page and opens a new page when the next block does not fit.
  function Writer(doc, f, rgb) {
    const INK = rgb(0.1, 0.1, 0.12), GREY = rgb(0.38, 0.38, 0.42), BLUE = rgb(7 / 255, 63 / 255, 140 / 255);
    const PALE = rgb(0.94, 0.955, 0.98), CODEBG = rgb(0.965, 0.965, 0.97), MARK = rgb(0.86, 0.91, 0.98), RULE = rgb(0.75, 0.77, 0.8);
    const w = { doc, f, INK, GREY, BLUE, PALE, RULE, pages: [], page: null, y: 0 };

    w.newPage = () => { w.page = doc.addPage(PAGE); w.pages.push(w.page); w.y = PAGE[1] - M.top; };
    w.need = (h) => { if (w.y - h < M.bottom) w.newPage(); };
    w.space = (h) => { w.y -= h; };

    // Lines of a text in a width: words kept whole, a word wider than the line cut, "\n" starts a paragraph.
    w.wrap = (text, font, size, width) => {
      const out = [], sp = font.widthOfTextAtSize(' ', size);
      for (const para of clean(text).split('\n')) {
        const pieces = [];
        for (const word of para.split(/ +/).filter(Boolean)) {
          let rest = word;
          while (font.widthOfTextAtSize(rest, size) > width && rest.length > 1) {
            let i = rest.length - 1;
            while (i > 1 && font.widthOfTextAtSize(rest.slice(0, i), size) > width) i--;
            pieces.push(rest.slice(0, i)); rest = rest.slice(i);
          }
          pieces.push(rest);
        }
        let line = [], used = 0;
        for (const p of pieces) {
          const pw = font.widthOfTextAtSize(p, size);
          if (line.length && used + sp + pw > width) { out.push({ words: line, used, last: false }); line = []; used = 0; }
          used += (line.length ? sp : 0) + pw; line.push(p);
        }
        out.push({ words: line, used, last: true });
      }
      return out;
    };

    // A paragraph. o: font, size, lead, indent, right, color, justify, align ('left' | 'center' | 'right'), after.
    w.para = (text, o = {}) => {
      const font = o.font || f.serif, size = o.size || 10.5, lead = o.lead || size * 1.38;
      const x = M.left + (o.indent || 0), width = WIDTH - (o.indent || 0) - (o.right || 0), color = o.color || INK;
      const lines = w.wrap(text, font, size, width);
      lines.forEach((L, i) => {
        // Keep the last two lines of a paragraph together (no widow line alone on a new page).
        w.need(lead * (i === lines.length - 2 ? 2 : 1));
        const base = w.y - size;
        if (o.justify && !L.last && L.words.length > 1) {
          const sum = L.words.reduce((a, t) => a + font.widthOfTextAtSize(t, size), 0);
          const gap = (width - sum) / (L.words.length - 1);
          let at = x;
          for (const t of L.words) { w.page.drawText(t, { x: at, y: base, size, font, color }); at += font.widthOfTextAtSize(t, size) + gap; }
        } else if (L.words.length) {
          const s = L.words.join(' ');
          const at = o.align === 'center' ? x + (width - L.used) / 2 : o.align === 'right' ? x + width - L.used : x;
          w.page.drawText(s, { x: at, y: base, size, font, color });
        }
        w.y -= lead;
      });
      w.y -= o.after == null ? 5 : o.after;
    };

    w.rule = (thick, color, before, after) => {
      w.y -= before || 0;
      w.page.drawLine({ start: { x: M.left, y: w.y }, end: { x: M.left + WIDTH, y: w.y }, thickness: thick || 0.5, color: color || RULE });
      w.y -= after || 0;
    };

    // \section and \subsection: a number, two spaces, the title; kept with the first lines that follow.
    w.section = (n, title) => {
      w.space(12); w.need(60);
      w.para(n + '   ' + title, { font: f.bold, size: 13, lead: 16, after: 7 });
    };
    w.subsection = (n, title) => {
      w.space(5); w.need(48);
      w.para(n + '   ' + title, { font: f.bold, size: 10.8, lead: 14, after: 4 });
    };

    // A box with a pale background: a big number on the left, a text on the right.
    w.scoreBox = (big, small, text) => {
      const size = 9.5, lead = 13, pad = 12, left = 104;
      const lines = w.wrap(text, f.sans, size, WIDTH - left - pad * 2);
      const h = Math.max(62, lines.length * lead + pad * 2);
      w.need(h + 6);
      const top = w.y;
      w.page.drawRectangle({ x: M.left, y: top - h, width: WIDTH, height: h, color: PALE, borderColor: BLUE, borderWidth: 0.6 });
      const bw = f.bold.widthOfTextAtSize(big, 28);
      w.page.drawText(big, { x: M.left + pad + (left - pad - bw) / 2 - 4, y: top - h / 2 - 4, size: 28, font: f.bold, color: BLUE });
      const sw = f.sans.widthOfTextAtSize(small, 8.5);
      w.page.drawText(small, { x: M.left + pad + (left - pad - sw) / 2 - 4, y: top - h / 2 - 18, size: 8.5, font: f.sans, color: GREY });
      let y = top - pad - size + (h - pad * 2 - lines.length * lead) / 2 + 2;
      for (const L of lines) { w.page.drawText(L.words.join(' '), { x: M.left + left + pad, y, size, font: f.sans, color: INK }); y -= lead; }
      w.y = top - h - 8;
    };

    // Lines of code, numbered, the line the machine read marked; a line too long goes on under itself.
    w.code = (lines, read, indent) => {
      const size = 7.6, lead = 10, x = M.left + indent, width = WIDTH - indent, num = 26;
      const per = Math.max(10, Math.floor((width - num - 8) / (size * 0.6)));
      for (const l of lines) {
        const text = latin1(l.text || '');
        const parts = [];
        for (let i = 0; i < Math.max(1, text.length); i += per) parts.push(text.slice(i, i + per));
        parts.forEach((p, i) => {
          w.need(lead);
          w.page.drawRectangle({ x, y: w.y - lead, width, height: lead, color: l.n === read ? MARK : CODEBG });
          if (i === 0) {
            const n = String(l.n), nw = f.mono.widthOfTextAtSize(n, size);
            w.page.drawText(n, { x: x + num - nw, y: w.y - lead + 2.8, size, font: f.mono, color: GREY });
          }
          if (p) w.page.drawText(p, { x: x + num + 8, y: w.y - lead + 2.8, size, font: f.mono, color: INK });
          w.y -= lead;
        });
      }
      w.y -= 6;
    };

    // At the end: the running head of every page but the first, and the page number at the foot of each.
    w.finish = (head) => {
      const n = w.pages.length;
      w.pages.forEach((p, i) => {
        if (i > 0) {
          const y = PAGE[1] - M.top + 28;
          p.drawText(clean(head.left), { x: M.left, y, size: 8.5, font: f.italic, color: GREY });
          const r = clean(head.right), rw = f.sans.widthOfTextAtSize(r, 8.5);
          p.drawText(r, { x: M.left + WIDTH - rw, y, size: 8.5, font: f.sans, color: GREY });
          p.drawLine({ start: { x: M.left, y: y - 6 }, end: { x: M.left + WIDTH, y: y - 6 }, thickness: 0.4, color: RULE });
        }
        const foot = (i + 1) + ' of ' + n, fw = f.serif.widthOfTextAtSize(foot, 9);
        p.drawText(foot, { x: (PAGE[0] - fw) / 2, y: M.bottom - 34, size: 9, font: f.serif, color: GREY });
      });
    };
    return w;
  }

  /**
   * The review as a PDF (a Blob). r: { dossier, state, score: score(), names, groups, summary(fact),
   * online: {id, training, replies} or null, finished: true when the review is sent or done }.
   */
  async function make(r) {
    const { PDFLib, fontkit } = await load();
    const doc = await PDFLib.PDFDocument.create();
    doc.registerFontkit(fontkit);
    const f = {};
    // The pages' own fonts, unpacked to TrueType by the build; only the letters used are embedded.
    for (const [k, name] of Object.entries(FONTS)) f[k] = await doc.embedFont(await J.bytes('/fonts/pdf/' + name + '.ttf'), { subset: true });
    f.mono = await doc.embedFont(PDFLib.StandardFonts.Courier);
    const w = Writer(doc, f, PDFLib.rgb);
    const d = r.dossier, s = r.state, sc = r.score, p = d.paper;
    const name = clean(s.name).trim();
    const factOf = (id) => d.facts.find((x) => x.id === id);
    w.newPage();

    // ---- The title block.
    w.page.drawText(clean(r.journal), { x: M.left, y: w.y - 12, size: 12.5, font: f.bold, color: w.BLUE });
    const kind = 'Structured code review', kw = f.sans.widthOfTextAtSize(kind, 9.5);
    w.page.drawText(kind, { x: M.left + WIDTH - kw, y: w.y - 12, size: 9.5, font: f.sans, color: w.GREY });
    w.y -= 18;
    w.rule(0.8, w.BLUE, 0, 26);
    w.para('A review of the link between a paper and its code', { font: f.sans, size: 9.5, color: w.GREY, align: 'center', after: 6 });
    w.para(p.title || p.doi, { font: f.bold, size: 17, lead: 21.5, align: 'center', after: 6 });
    w.para([p.journal, p.published, 'DOI ' + p.doi].filter(Boolean).join('. ') + '.', { font: f.italic, size: 10, align: 'center', after: 14 });
    w.para(name ? 'Reviewed by ' + name : 'Reviewer not named yet', { font: f.sans, size: 11, align: 'center', after: 2 });
    const when = [s.started ? 'Started on ' + day(s.started) : '', s.finished ? 'finished on ' + day(s.finished) : 'not finished'].filter(Boolean).join(', ') + '.';
    w.para(when, { font: f.sans, size: 9, color: w.GREY, align: 'center', after: 2 });
    const notes = [];
    if (d.demo) notes.push('An example dossier: the paper, the code and the findings are invented.');
    if (r.online && r.online.training) notes.push('A training review: it never counts in a report and is never published.');
    if (!r.online) notes.push('Made offline in the reviewer\'s browser: the journals do not hold this review.');
    if (!r.finished) notes.push('A draft: this review is not finished.');
    for (const n of notes) w.para(n, { font: f.sans, size: 9, color: w.BLUE, align: 'center', after: 2 });
    w.space(14);
    const flagged = Object.values(s.flags || {}).filter((x) => x.wrong).length;
    w.scoreBox(sc.score == null ? '-' : String(sc.score), 'out of 100',
      (sc.score == null ? 'There is nothing to score yet. ' : 'The score of this review. ')
      + 'Each of the ' + sc.matches + ' settings that the machine found the same in the paper and in the code counts 1 point. '
      + 'Each answer counts its points times the weight of its question. '
      + (sc.coverage == null ? '' : 'The answers cover ' + sc.coverage + ' % of the questions. ')
      + (flagged ? 'The reviewer marked the machine wrong on ' + flagged + (flagged === 1 ? ' fact' : ' facts') + ': the editor reads them before the score is final.' : 'The reviewer marked no fact of the machine wrong.'));

    // ---- 1. The assessment.
    w.section('1', 'Assessment');
    if (clean(s.assessment).trim()) w.para(s.assessment.trim(), { justify: true, after: 4 });
    else w.para('No assessment is written yet.', { font: f.italic, color: w.GREY });

    // ---- 2. The answers.
    w.section('2', 'Answers to the questions');
    w.para('The machine does the mechanical work: it compares the values of the paper with the code. The reviewer answers what only a researcher can judge, and writes why.', { font: f.italic, size: 9.5, color: w.GREY, after: 6 });
    d.cards.forEach((c, i) => {
      const a = (s.answers || {})[c.id] || {};
      w.subsection('2.' + (i + 1), (r.names[c.type] || c.type) + (c.setting ? ' ' + c.setting : ''));
      w.para(c.question, { font: f.italic, after: 3 });
      if (c.type === 'impact' && factOf(c.fact)) w.para(r.summary(factOf(c.fact)) + '.', { font: f.sans, size: 9, color: w.GREY, after: 3 });
      if (c.type === 'missing') {
        const miss = (c.facts || []).map(factOf).filter(Boolean);
        w.para(miss.length ? 'Stated in the paper, no code found: ' + miss.map((x) => x.setting + ' (' + x.paper.says + ')').join(', ') + '.' : 'The machine found code for every setting it read in the paper.', { font: f.sans, size: 9, color: w.GREY, after: 3 });
      }
      const o = (c.options || []).find((x) => x.value === a.answer);
      if (!o) { w.para('Not answered yet.', { font: f.sans, size: 10, color: w.GREY, after: 4 }); return; }
      w.para('Answer: ' + o.label + '.', { font: f.sansBold, size: 10.5, after: 2 });
      w.para(o.points == null ? 'Out of the score (weight ' + c.weight + ').' : 'Points: ' + (c.weight * o.points) + ' of ' + c.weight + ' (weight ' + c.weight + ').', { font: f.sans, size: 9, color: w.GREY, after: 4 });
      if (clean(a.justification).trim()) w.para(a.justification.trim(), { justify: true, indent: 14, after: 3 });
      w.para('Time on this question: ' + duration(a.seconds) + '.' + (a.recorded ? ' Recorded on ' + day(a.recorded) + '.' : ''), { font: f.sans, size: 8.5, color: w.GREY, indent: 14, after: 4 });
    });

    // ---- 3. What the machine missed.
    w.section('3', 'Problems the machine missed');
    if (clean(s.missed).trim()) w.para(s.missed.trim(), { justify: true });
    else w.para('The reviewer wrote none.', { font: f.italic, color: w.GREY });

    // ---- 4. What the machine checked, with its evidence.
    w.section('4', 'What the machine checked');
    w.para('The machine read the values the paper states (filters, epochs, baseline, ICA, statistics thresholds) and looked for them in the code. Method ' + clean(d.method) + '. The line the machine read is marked in blue.', { font: f.italic, size: 9.5, color: w.GREY, after: 6 });
    for (const text of (r.online && r.online.replies['']) || []) w.para('The authors wrote about the whole dossier: ' + text, { font: f.sans, size: 9.5, after: 6 });
    let k = 0;
    for (const [status, title] of r.groups) {
      const group = d.facts.filter((x) => x.status === status);
      if (!group.length) continue;
      w.subsection('4.' + (++k), title + ' (' + group.length + ')');
      for (const x of group) {
        w.space(2); w.need(60);
        w.para(r.summary(x) + '.', { font: f.bold, size: 10, after: 2 });
        w.para(x.words + (x.model_words ? ' ' + x.model_words : ''), { font: f.sans, size: 9, color: w.GREY, after: 3 });
        if (x.paper && x.paper.sentence) w.para('The paper: \u201c' + x.paper.sentence + '\u201d', { font: f.italic, size: 9.5, indent: 14, after: 3 });
        if (x.code && x.code.lines && x.code.lines.length) {
          w.need(18 + Math.min(x.code.lines.length * 10, 420)); // the path and its lines on one page when they fit
          w.para('The code: ' + x.code.repo + ', ' + x.code.path + (x.code.line ? ', line ' + x.code.line : '') + '.', { font: f.sans, size: 9, indent: 14, after: 3 });
          w.code(x.code.lines, x.code.line, 14);
        } else if (x.code && x.code.path) w.para('The code: ' + x.code.repo + ', ' + x.code.path + (x.code.line ? ', line ' + x.code.line : '') + '.', { font: f.sans, size: 9, indent: 14, after: 3 });
        if (x.code && x.code.others && x.code.others.length) w.para('Elsewhere the code also sets ' + x.code.others.join(', ') + '.', { font: f.sans, size: 9, color: w.GREY, indent: 14, after: 3 });
        for (const text of (r.online && r.online.replies[x.id]) || []) w.para('The authors answered: ' + text, { font: f.sans, size: 9.5, indent: 14, after: 3 });
        const flag = (s.flags || {})[x.id];
        if (flag && flag.wrong) w.para('The reviewer marked the machine wrong here' + (clean(flag.why).trim() ? ': ' + flag.why.trim() : '.'), { font: f.sansBold, size: 9.5, color: w.BLUE, indent: 14, after: 3 });
        w.space(4);
      }
    }

    // ---- 5. The signature.
    w.section('5', 'Signature');
    w.para('Honour code: I looked at the paper and the code myself, my answers and my words are my own judgement, and I have no conflict of interest with the authors.', { justify: true, after: 8 });
    w.para(s.honour && name ? 'Signed: ' + name + (s.finished ? ', on ' + day(s.finished) : '') + '.' : 'Not signed yet.', { font: f.italic, size: 11, after: 18 });
    w.rule(0.4, w.RULE, 0, 8);
    w.para('Made by ' + r.journal + ' in the reviewer\'s browser on ' + day(new Date().toISOString()) + '. '
      + (r.online ? 'The journals keep this review (review ' + r.online.id + '); what they keep is the reference.' : 'The journals do not hold this review.')
      + ' ' + location.host, { font: f.sans, size: 8.5, color: w.GREY });

    // The running head must fit: a long title is cut.
    let head = 'Review of ' + clean(p.title || p.doi);
    if (f.italic.widthOfTextAtSize(head, 8.5) > WIDTH * 0.72) {
      while (head.length > 10 && f.italic.widthOfTextAtSize(head + '...', 8.5) > WIDTH * 0.72) head = head.slice(0, -1);
      head = head.trimEnd() + '...';
    }
    w.finish({ left: head, right: r.journal });
    doc.setTitle('Review of ' + clean(p.title || p.doi));
    if (name) doc.setAuthor(name);
    doc.setSubject('A structured code review, DOI ' + clean(p.doi));
    doc.setCreator(r.journal);
    doc.setProducer(r.journal);
    doc.setCreationDate(new Date());
    const bytes = await doc.save();
    return new Blob([bytes], { type: 'application/pdf' });
  }

  window.journalsPdf = { make };
})();
