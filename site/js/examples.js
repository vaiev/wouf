/* wouf.dev: examples.html only. The dialogs are the site's demo (js/site.js plays every [data-demo]). This file
   shows one example at a time: the row above them chooses (aria-current="true" on the chosen one), the address
   keeps the choice (#club), and a link to an example, or to anything inside one, opens that example. Without
   this script the four examples stand one under another and the row jumps to them. No inline styles. */
(() => {
  const nav = document.querySelector('.example-nav');
  if (!nav) return;
  const items = [...nav.querySelectorAll('a')]
    .map(a => ({ a, at: document.getElementById((a.getAttribute('href') || '').slice(1)) }))
    .filter(item => item.at);
  if (!items.length) return;
  let current = null;
  const status = document.getElementById('example-status');  // says the change to a screen reader
  function show(item) {
    if (item === current) return;
    items.forEach(other => {
      other.at.hidden = other !== item;
      if (other === item) other.a.setAttribute('aria-current', 'true'); else other.a.removeAttribute('aria-current');
    });
    // the dialog of the example that comes into view starts from its first line
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const restart = current && !calm && item.at.querySelector('[data-demo-restart]');
    if (restart) restart.click();
    current = item;
  }
  // what the address names; a hash that cannot be decoded names nothing
  function aim() {
    if (location.hash.length < 2) return null;
    try { return document.getElementById(decodeURIComponent(location.hash.slice(1))); } catch (_) { return null; }
  }
  function named() {
    const target = aim();
    return (target && items.find(item => item.at === target || item.at.contains(target))) || null;
  }
  items.forEach(item => item.a.addEventListener('click', event => {
    event.preventDefault();
    show(item);
    history.replaceState(null, '', item.a.getAttribute('href'));
    if (status) status.textContent = 'Showing: ' + item.a.textContent.trim();
  }));
  addEventListener('hashchange', () => {
    const item = named();
    if (!item) return;
    show(item);
    const target = aim();
    if (target && target !== item.at) target.scrollIntoView();
  });
  show(named() || items[0]);
})();
