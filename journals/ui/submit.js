// OSCR Journals: an author submits a paper (a PDF or a Word file) and the address of its code. Two calls:
// the submission's description (POST /api/submit, JSON), then the file as the request's whole body
// (POST /api/submit/<id>/file). Every text from the network is set with textContent.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const TYPES = { pdf: 'application/pdf', docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' };
  let maxMb = 20;

  async function load() {
    const me = await J.whoami(true);
    if (!me || !me.available) { $('submit-closed').hidden = false; return; }
    if (!me.signed_in) { $('submit-out').hidden = false; $('submit-sign-in').href = J.signInUrl(); return; }
    const info = await J.api('/api/submit/info');
    if (!info.ok || !info.data.files) { $('submit-closed').hidden = false; return; }
    maxMb = info.data.max_mb;
    $('sub-email-field').hidden = !info.data.mail;
    $('submit-form').hidden = false;
  }

  function fileType(f) {
    const name = (f && f.name || '').toLowerCase();
    if (name.endsWith('.pdf')) return 'pdf';
    if (name.endsWith('.docx')) return 'docx';
    return '';
  }

  $('submit-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const box = $('submit-say');
    const f = $('sub-file').files[0];
    const type = fileType(f);
    if (!f || !type) { J.say(box, 'Choose your paper as a PDF or a Word .docx file.', false); return; }
    if (f.size > maxMb * 1024 * 1024) { J.say(box, 'The file is over ' + maxMb + ' MB.', false); return; }
    const licence = document.querySelector('input[name="licence"]:checked');
    if (!licence) { J.say(box, 'Say whether the report may quote sentences of your paper.', false); return; }
    const body = {
      title: $('sub-title').value.trim(), doi: $('sub-doi').value.trim(), repo: $('sub-repo').value.trim(),
      licence: licence.value, email: $('sub-email-field').hidden ? '' : $('sub-email').value.trim(),
      consents: { author: $('consent-author').checked, public: $('consent-public').checked, honour: $('consent-honour').checked },
    };
    $('submit-send').disabled = true;
    J.say(box, 'Sending the description...', true);
    const made = await J.api('/api/submit', body);
    if (!made.ok) { J.say(box, J.errorOf(made), false); $('submit-send').disabled = false; return; }
    J.say(box, 'Sending the file...', true);
    const sent = await J.sendFile('/api/submit/' + made.data.id + '/file', f, TYPES[type]);
    if (!sent.ok) {
      J.say(box, J.errorOf(sent) + ' Your submission is on your account page; submit again with the file.', false);
      $('submit-send').disabled = false;
      return;
    }
    $('submit-form').hidden = true;
    J.say(box, 'Your paper is submitted. Within the hour, the machine compares it with your code; you will find the findings on your account page' + (body.email ? ', and an email will tell you' : '') + '.', true);
    box.scrollIntoView();
  });
  load();
})();
