// OSCR Journals: the masthead's menu. Each group is a <details> element, so the menu works without this script.
// With it: one group open at a time, Escape or a click elsewhere closes it, and on a narrow screen the four groups
// hide behind a "Menu" button. No network, no markup written.
(function () {
  'use strict';
  const groups = Array.from(document.querySelectorAll('[data-j-nav]'));
  const close = (except) => { for (const d of groups) if (d !== except) d.open = false; };
  for (const d of groups) d.addEventListener('toggle', () => { if (d.open) close(d); });
  document.addEventListener('click', (e) => { if (!e.target.closest('[data-j-nav]')) close(null); });
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    const open = groups.find((d) => d.open);
    if (open) { open.open = false; open.querySelector('summary').focus(); }
  });
  // A narrow screen: the groups fold behind one button.
  const toggle = document.querySelector('.j-nav__toggle'), list = document.getElementById('j-nav-groups');
  if (!toggle || !list) return;
  const narrow = window.matchMedia('(max-width: 760px)');
  const fit = () => {
    toggle.hidden = !narrow.matches;
    list.classList.toggle('is-folded', narrow.matches && toggle.getAttribute('aria-expanded') !== 'true');
  };
  toggle.addEventListener('click', () => {
    toggle.setAttribute('aria-expanded', toggle.getAttribute('aria-expanded') === 'true' ? 'false' : 'true');
    fit();
  });
  narrow.addEventListener('change', fit);
  fit();
})();
