// OSCR Journals: my photo on the reviewers' page (account page). Optional, by consent; an editor approves it
// before it is shown; deleted at once when I ask. Texts set as text; the network through app.js only.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const STATUS = { pending: 'Your photo waits for an editor. It is not shown yet.', approved: 'Your photo is shown on the reviewers\' page.', refused: 'An editor did not approve your last photo, and it was deleted. You can send another one.' };
  const MAX = 300 * 1024;

  async function load() {
    const res = await J.api('/api/my/photo');
    if (!res.ok || !res.data.may) return;
    $('my-photo-section').hidden = false;
    const p = res.data.photo;
    $('my-photo-status').textContent = p ? STATUS[p.status] : 'You have no photo. The reviewers\' page shows your initials.';
    $('my-photo-remove').hidden = !p || p.status === 'refused';
  }

  async function send(e) {
    e.preventDefault();
    const file = $('my-photo-file').files[0];
    if (!file) { J.say($('my-photo-say'), 'Choose a picture first.', false); return; }
    if (!$('my-photo-consent').checked) { J.say($('my-photo-say'), 'Tick the consent box to send your photo.', false); return; }
    if (file.size > MAX) { J.say($('my-photo-say'), 'The picture is over 300 KB. Make it smaller and try again.', false); return; }
    const res = await J.sendFile('/api/my/photo', file, file.type);
    J.say($('my-photo-say'), res.ok ? 'Sent. Your photo waits for an editor.' : J.errorOf(res), res.ok);
    load();
  }

  async function remove() {
    const res = await J.api('/api/my/photo/remove', {});
    J.say($('my-photo-say'), res.ok ? 'Your photo is deleted.' : J.errorOf(res), res.ok);
    load();
  }

  if (!$('my-photo-section')) return;
  $('my-photo-form').addEventListener('submit', send);
  $('my-photo-remove').addEventListener('click', remove);
  load();
})();
