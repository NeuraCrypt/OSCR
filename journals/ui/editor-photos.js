// OSCR Journals: the editor approves or refuses the photos people send (editor-photos.html, photos.ts).
// Texts set as text; the network through app.js only.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);

  async function decide(orcid, decision, li) {
    const res = await J.api('/api/editor/photo', { orcid, decision });
    J.say($('photos-say'), res.ok ? (decision === 'approve' ? 'Approved: the photo is shown.' : 'Refused: the photo is deleted.') : J.errorOf(res), res.ok);
    if (res.ok) li.remove();
    $('photos-none').hidden = $('photos-list').children.length > 0;
  }

  async function load() {
    const res = await J.api('/api/editor/photos');
    if (!res.ok) { J.say($('photos-say'), J.errorOf(res), false); return; }
    const list = $('photos-list');
    for (const p of res.data.photos) {
      const li = J.el('li', 'j-photo-queue__item');
      const img = J.el('img');
      img.src = '/api/editor/photo/' + p.orcid; img.alt = 'The photo sent by ' + (p.name || p.orcid); img.width = 160; img.height = 160;
      const text = J.el('div');
      text.append(J.el('p', '', (p.name || p.orcid) + ', ORCID ' + p.orcid + '. Sent on ' + J.date(p.uploaded_at) + ', ' + Math.round(p.bytes / 1024) + ' KB.'));
      const yes = J.el('button', 'eds-c-button eds-c-button--primary', 'Approve');
      const no = J.el('button', 'eds-c-button eds-c-button--tertiary', 'Refuse and delete');
      yes.type = 'button'; no.type = 'button';
      yes.addEventListener('click', () => decide(p.orcid, 'approve', li));
      no.addEventListener('click', () => decide(p.orcid, 'refuse', li));
      const row = J.el('p');
      row.append(yes, document.createTextNode(' '), no);
      text.append(row);
      li.append(img, text);
      list.append(li);
    }
    $('photos-none').hidden = list.children.length > 0;
  }
  load();
})();
