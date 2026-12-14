// OSCR Journals: the account page. Who you are (ORCID), where your application stands, the dossiers
// assigned to you, the papers of yours that have a dossier, and the editor's desk for the editors.
(function () {
  'use strict';
  const J = window.journals, $ = (id) => document.getElementById(id);
  const ROLE = {
    none: 'You have not applied to review yet.',
    candidate: 'Your application is with the editors.',
    reviewer: 'You are a reviewer.',
    alumni: 'You are an alumnus or alumna of the reviewers.',
  };
  const STATUS = { authors: 'with the authors', review: 'open for review', decided: 'decided', published: 'published' };

  async function load() {
    const q = new URLSearchParams(location.search);
    if (q.get('error')) J.say($('account-say'), q.get('error') === 'denied' ? 'You did not allow the sign-in on ORCID.' : 'The sign-in did not work. Please try again.', false);
    const me = await J.whoami(true);
    if (!me || !me.available) { $('account-out').hidden = false; $('account-unavailable').hidden = false; return; }
    if (!me.signed_in) { $('account-out').hidden = false; $('sign-in').href = J.signInUrl(); return; }
    $('account-in').hidden = false;
    $('account-name').textContent = me.person.name || '(no name on ORCID)';
    const orcid = $('account-orcid');
    orcid.textContent = me.person.orcid;
    orcid.href = 'https://orcid.org/' + me.person.orcid;
    let role = ROLE[me.person.role] || '';
    if (me.person.role === 'reviewer' && me.person.term_ends) role += ' Your term ends on ' + J.date(me.person.term_ends) + '.';
    if (me.person.cohort) role += ' Cohort: ' + (me.person.cohort_name || me.person.cohort) + '.';
    if (me.person.role === 'reviewer' && me.training) role += ' Training reviews finished: ' + me.training.done + ' of ' + me.training.needed + (me.training.done < me.training.needed ? '. Your real reviews start after them.' : '.');
    if (me.application && me.application.status === 'declined') role = 'Your application was not accepted this time.';
    $('account-role').textContent = role;
    $('apply-link').hidden = me.person.role !== 'none' && !(me.application && me.application.status === 'pending');
    $('apply-link').textContent = me.application ? 'Read or edit your application' : 'Apply to review';
    $('editor-link').hidden = !me.editor;

    const reviews = await J.api('/api/my/reviews');
    const list = $('my-reviews');
    list.replaceChildren();
    for (const r of (reviews.ok && reviews.data.reviews) || []) {
      const li = J.el('li');
      li.append(J.link('/review.html?id=' + r.id, (r.training ? 'Training: ' : '') + (r.title || r.doi)));
      if (r.feedback_at) li.append(J.el('span', 'app-meta', ' The editor wrote you a note.'));
      li.append(J.el('span', 'app-meta', ' ' + (r.finished_at ? 'Finished on ' + J.date(r.finished_at) + '.' : r.answered + ' of ' + r.questions + ' questions answered, due ' + J.date(r.due_at) + ', dossier ' + (STATUS[r.status] || r.status) + '.')));
      list.append(li);
    }
    $('my-reviews-none').hidden = list.children.length > 0;

    const mine = await J.api('/api/author/dossiers');
    const papers = $('my-papers');
    papers.replaceChildren();
    for (const d of (mine.ok && mine.data.dossiers) || []) {
      const li = J.el('li');
      li.append(J.link('/author.html?id=' + d.id, d.title || d.doi));
      li.append(J.el('span', 'app-meta', ' ' + (d.status === 'authors' ? 'Your answers are welcome until ' + J.date(d.authors_due) + '.' : 'Dossier ' + (STATUS[d.status] || d.status) + '.')));
      papers.append(li);
    }
    $('my-papers-section').hidden = papers.children.length === 0;

    const subs = await J.api('/api/my/submissions');
    const sl = $('my-submissions');
    sl.replaceChildren();
    for (const s of (subs.ok && subs.data.submissions) || []) {
      const li = J.el('li');
      li.append(s.dossier_id ? J.link('/author.html?id=' + s.dossier_id, s.title) : J.el('span', '', s.title));
      li.append(J.el('span', 'app-meta', ' ' + (SUBMISSION[s.status] || s.status) + (s.note ? ' ' + s.note : '')));
      sl.append(li);
    }
    $('my-submissions-section').hidden = sl.children.length === 0;
  }

  const SUBMISSION = {
    waiting_file: 'The file was not received: submit again.',
    received: 'Received. The machine reads it within the hour.',
    taken: 'The machine is reading it.',
    dossier: 'The findings are ready: answer them.',
    closed: 'Closed.',
  };

  $('sign-out').addEventListener('click', async () => {
    await J.api('/api/signout', {});
    location.href = '/index.html';
  });
  load();
})();
