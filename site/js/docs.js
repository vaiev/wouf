/* Supplement site.js's single current-section controller. Native links and details
   work without JavaScript; no IntersectionObserver or network access is needed. */
(() => {
  const nav = document.querySelector('.docs-nav');
  if (!nav) return;
  // site.js owns aria-current and scroll position. Ask it to remeasure after
  // history navigation or a disclosure changes the document's geometry.
  const refresh = () => dispatchEvent(new Event('scroll'));
  let queued = false;
  function keepCurrentVisible() {
    queued = false;
    if (nav.scrollHeight <= nav.clientHeight + 2 || nav.contains(document.activeElement)) return;
    const current = nav.querySelector('a[aria-current="location"]');
    if (!current) return;
    const box = nav.getBoundingClientRect(), item = current.getBoundingClientRect();
    if (item.top < box.top) nav.scrollTop += item.top - box.top;
    else if (item.bottom > box.bottom) nav.scrollTop += item.bottom - box.bottom;
  }
  function scheduleVisibility() {
    if (!queued) { queued = true; requestAnimationFrame(keepCurrentVisible); }
  }
  function revealHash() {
    let id;
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (_) { return; }
    const target = document.getElementById(id);
    if (target) {
      let parent = target.parentElement, opened = false;
      while (parent) {
        if (parent.tagName === 'DETAILS' && !parent.open) { parent.open = true; opened = true; }
        parent = parent.parentElement;
      }
      if (opened) target.scrollIntoView({ block: 'start', behavior: 'instant' });
    }
    requestAnimationFrame(refresh);
  }
  document.querySelectorAll('.docs-details').forEach(detail => detail.addEventListener('toggle', refresh));
  addEventListener('hashchange', revealHash);
  addEventListener('popstate', () => requestAnimationFrame(revealHash));
  addEventListener('pageshow', revealHash);
  addEventListener('load', revealHash);
  addEventListener('scroll', scheduleVisibility, { passive: true });
  addEventListener('resize', scheduleVisibility);
  revealHash();
})();

/* The guide's pages. docs.html was once the whole guide: an old link such as docs.html#method-one-lead goes to the
   page that holds that id now (the map is in the page, written by scripts/build_site_docs.py). On phones the list of
   pages is a menu, closed until asked for; without this script it stays open. "Copy page as Markdown" fetches the
   page's Markdown copy from this site and reports the result in words. */
(() => {
  const paged = document.querySelector('.docs-paged');
  if (!paged) return;
  // a Map, not an object: an id such as "constructor" must find nothing
  const table = text => new Map((text || '').split(';').filter(Boolean).map(pair => pair.split('=')));
  function movedTo(id) {
    if (!id || document.getElementById(id)) return null;
    const ids = table(paged.getAttribute('data-moved-ids')), parts = table(paged.getAttribute('data-moved-parts'));
    if (ids.has(id)) return ids.get(id);
    const part = [...parts.keys()].find(name => id === name || id.startsWith(name + '-'));
    return part ? parts.get(part) : null;
  }
  function follow() {
    let id;
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (_) { return; }
    const page = movedTo(id);
    if (page) location.replace(page + '#' + encodeURIComponent(id));
  }
  if (paged.hasAttribute('data-moved-parts')) { follow(); addEventListener('hashchange', follow); }

  const menu = paged.querySelector('.docs-menu');
  const phone = matchMedia('(max-width: 959px)');
  if (menu) {
    const fit = () => { menu.open = !phone.matches; };
    fit();
    if (phone.addEventListener) phone.addEventListener('change', fit);
  }

  const status = document.getElementById('md-status');
  const say = text => { if (status) status.textContent = text; };
  paged.querySelectorAll('[data-copy-md]').forEach(button => {
    if (!navigator.clipboard) return;
    button.hidden = false;
    button.addEventListener('click', async () => {
      const text = fetch(button.getAttribute('data-copy-md')).then(reply => {
        if (!reply.ok) throw new Error('not found');
        return reply.text();
      });
      text.catch(() => {});  // reported below; a refused clipboard must not leave this one unhandled
      try {
        // Safari allows a clipboard write only inside the click: hand it the promise, not the awaited text.
        if (typeof ClipboardItem === 'function' && navigator.clipboard.write) {
          const blob = text.then(t => new Blob([t], { type: 'text/plain' }));
          blob.catch(() => {});  // same for the promise the clipboard item holds
          await navigator.clipboard.write([new ClipboardItem({ 'text/plain': blob })]);
        } else {
          await navigator.clipboard.writeText(await text);
        }
        say('Copied. Paste it into your AI tool.');
      } catch (_) {
        say('Could not copy. Open "View as Markdown" and copy from there.');
      }
    });
  });
})();
