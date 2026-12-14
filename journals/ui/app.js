// OSCR Journals: what every page's script shares. The journals' API on the same site (journals/worker),
// the session's CSRF token for a POST, and small helpers that write text, never markup.
// No dependency; every text from the network is set with textContent.
(function () {
  'use strict';
  let me = null;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const link = (href, text, cls) => { const a = el('a', cls || '', text); a.href = href; return a; };
  const date = (t) => (t ? new Date(t * 1000).toISOString().slice(0, 10) : '');
  const words = (s) => (String(s || '').trim().match(/\S+/g) || []).length;

  /** The person signed in, as /api/me answers ({signed_in: false} otherwise; null when the API is away). */
  async function whoami(fresh) {
    if (me && !fresh) return me;
    try {
      const r = await fetch('/api/me', { credentials: 'same-origin' });
      me = r.ok ? await r.json() : null;
    } catch (e) { me = null; }
    return me;
  }

  /** A call to the API. A POST carries the session's CSRF token; an error comes back as {error: {message}}. */
  async function api(path, body) {
    const init = { credentials: 'same-origin', headers: {} };
    if (body !== undefined) {
      const m = await whoami();
      init.method = 'POST';
      init.headers['Content-Type'] = 'application/json';
      if (m && m.csrf) init.headers['X-CSRF-Token'] = m.csrf;
      init.body = JSON.stringify(body);
    }
    let r;
    try { r = await fetch(path, init); } catch (e) { return { ok: false, status: 0, data: { error: { message: 'The journals cannot be reached. Check your connection and try again.' } } }; }
    let data = null;
    try { data = await r.json(); } catch (e) { data = { error: { message: 'The journals answered something unexpected.' } }; }
    return { ok: r.ok, status: r.status, data };
  }
  /** A file as the request's whole body (a submitted paper), with the session's CSRF token. */
  async function sendFile(path, file, type) {
    const m = await whoami();
    let r;
    try {
      r = await fetch(path, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': type, 'X-CSRF-Token': (m && m.csrf) || '' }, body: file });
    } catch (e) { return { ok: false, status: 0, data: { error: { message: 'The journals cannot be reached. Check your connection and try again.' } } }; }
    let data = null;
    try { data = await r.json(); } catch (e) { data = { error: { message: 'The journals answered something unexpected.' } }; }
    return { ok: r.ok, status: r.status, data };
  }
  /** A file of this site as bytes (the fonts the review's PDF embeds). */
  async function bytes(path) {
    const r = await fetch(path, { credentials: 'same-origin' });
    if (!r.ok) throw new Error(path + ' could not be read (' + r.status + ').');
    return r.arrayBuffer();
  }
  const errorOf = (res) => (res.data && res.data.error && res.data.error.message) || 'Something went wrong.';

  /** The sign-in address, coming back to this page. */
  const signInUrl = () => '/api/auth/orcid/start?return=' + encodeURIComponent(location.pathname + location.search);

  /** The header's account link: "Sign in" or the person's name. */
  async function header() {
    const a = document.querySelector('.eds-c-header__link[href*="/api/auth/orcid/start"], a[data-account]');
    if (!a) return;
    const m = await whoami();
    if (m && m.signed_in) {
      a.href = '/account.html';
      const span = a.querySelector('span');
      (span || a).textContent = m.person.name || m.person.orcid;
    } else if (m && m.available) a.href = signInUrl();
  }

  /** A message in a box (Elements' status message, its text replaced). */
  function say(box, text, ok) {
    if (!box) return;
    box.hidden = false;
    box.textContent = text;
    box.className = ok ? 'app-say is-ok' : 'app-say is-error';
  }

  window.journals = { el, link, date, words, whoami, api, sendFile, bytes, errorOf, signInUrl, say };
  document.addEventListener('DOMContentLoaded', header);
})();
