"""wouf.dev on a phone: no page is wider than the screen, a demo line is one bubble, on phones the demo's
composer sits right under its choices (in view while a line is typed), and a long line types in under two
seconds. The browser check runs where Node.js and Playwright with a Chromium are installed and is skipped
elsewhere; the static checks always run."""
import functools
import http.server
import re
import shutil
import subprocess
import threading
import unittest
from pathlib import Path

SITE = Path(__file__).resolve().parents[1] / 'site'
PAGES = ('index.html', 'docs.html', 'docs-getting-started.html', 'docs-install.html', 'docs-first-ten-minutes.html', 'docs-method.html', 'docs-safety.html',
         'docs-limits.html', 'docs-public-sector.html', 'docs-models.html', 'docs-sources.html', 'examples.html', 'changelog.html', 'contribute.html', '404.html')
PHONE = '@media (max-width: 859px)'


def css():
    return re.sub(r'/\*.*?\*/', '', (SITE / 'css/site.css').read_text(encoding='utf-8'), flags=re.S)


def blocks(text, opener):
    """The bodies of every block whose prelude starts with `opener` (brace-matched)."""
    found, at = [], 0
    while (start := text.find(opener, at)) != -1:
        depth, i = 0, text.index('{', start)
        for j in range(i, len(text)):
            depth += {'{': 1, '}': -1}.get(text[j], 0)
            if depth == 0:
                found.append(text[i + 1:j])
                break
        at = j
    return found


def rule(sheet, selector):
    """The body of the top-level rule with exactly this selector."""
    found = re.search(r'(?m)^' + re.escape(selector) + r'\s*\{([^}]*)\}', sheet)
    return found.group(1) if found else ''


def playwright_ready():
    node = shutil.which('node')
    if not node:
        return False
    probe = "const {chromium} = require('playwright'); chromium.launch().then(b => b.close()).catch(() => process.exit(1));"
    try:
        return subprocess.run([node, '-e', probe], capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class SiteFitsAPhone(unittest.TestCase):
    def test_a_long_token_cannot_widen_the_page(self):
        sheet = css()
        # the deck's one column may shrink below its content's longest word (a key fingerprint, a command)
        self.assertRegex(rule(sheet, '.deck'), r'grid-template-columns:\s*minmax\(0, 1fr\)')
        # and inline code in a band or in prose breaks where it has to
        self.assertRegex(rule(sheet, '.band code, .prose code'), r'overflow-wrap:\s*anywhere')

    def test_a_demo_line_is_one_bubble(self):
        # v8's patterns.css paints .msg as a bubble; on the site the bubble is the <p>, so the line itself is bare
        body = rule(css(), '.demo .msg')
        for prop in (r'padding:\s*0', r'background:\s*none', r'border-radius:\s*0'):
            self.assertRegex(body, prop)

    def test_on_phones_the_composer_follows_the_choices(self):
        phone = ''.join(blocks(css(), PHONE))
        self.assertRegex(phone, r'\.demo-bar\s*\{[^}]*order:\s*-2')
        self.assertRegex(phone, r'\.demo-compose\s*\{[^}]*order:\s*-1')
        # the lines stay the size of body text, not smaller
        self.assertRegex(phone, r'\.msg p\s*\{[^}]*font-size:\s*var\(--fs-body-m\)')

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for the typing test')
    def test_a_long_line_types_in_under_two_seconds(self):
        script = r"""
const assert = require('assert');
const line = (kind, text) => ({classList: {contains: c => c === 'msg-' + kind}, querySelector: () => ({textContent: text}),
  toggleAttribute() {}, setAttribute() {}});
const long = 'x'.repeat(130), short = 'Yes.';
const lines = [line('you', long), line('lead', 'ok'), line('you', short), line('done', 'done')];
let once = false;
lines[3].setAttribute = () => { once = true; };
const dialog = {dataset: {scenario: 'a'}, hasAttribute: n => n === 'data-active', toggleAttribute() {}, querySelectorAll: () => lines};
const typed = {textContent: ''};
const demo = {querySelectorAll: s => s === '.demo-dialog' ? [dialog] : [], querySelector: s => s === '[data-demo-typed]' ? typed : null,
  setAttribute() {}, toggleAttribute() {}};
global.document = {documentElement: {dataset: {}, hasAttribute: () => false}, querySelector: () => null,
  querySelectorAll: s => s === '[data-demo]' ? [demo] : [], getElementById: () => null, addEventListener() {}};
global.matchMedia = () => ({matches: false, addEventListener() {}});
global.addEventListener = () => {};
global.requestAnimationFrame = f => f();
const queue = [], typing = {};
global.setTimeout = (f, ms) => {
  if (typed.textContent) { const key = typed.textContent[0] === 'x' ? 'long' : 'short'; typing[key] = (typing[key] || 0) + ms; }
  queue.push(f); return queue.length;
};
global.clearTimeout = () => { queue.length = 0; };
require(process.argv[1]);
// one pass through the dialog, until its last line shows
for (let n = 0; n < 400 && queue.length && !once; n++) queue.shift()();
assert.ok(once, 'the dialog reached its last line');
assert.ok(typing.long > 0 && typing.long <= 2000, 'a 130-character line types in ' + typing.long + ' ms');
assert.ok(typing.short >= 4 * 30, 'a short line keeps its pace: ' + typing.short + ' ms');
"""
        subprocess.run([shutil.which('node'), '-e', script, str(SITE / 'js/site.js')], check=True, capture_output=True, text=True)

    @unittest.skipUnless(playwright_ready(), 'Node.js with Playwright and a Chromium is required for the browser check')
    def test_no_page_is_wider_than_a_phone(self):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
        handler.log_message = lambda *a, **k: None
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        script = r"""
const {chromium} = require('playwright');
const [base, ...pages] = process.argv.slice(1);
(async () => {
  const browser = await chromium.launch();
  const wide = [];
  for (const width of [360, 390]) {
    const context = await browser.newContext({viewport: {width, height: 780}, isMobile: true, hasTouch: true});
    const page = await context.newPage();
    for (const name of pages) {
      await page.goto(base + name, {waitUntil: 'load'});
      const scroll = await page.evaluate(() => document.documentElement.scrollWidth);
      if (scroll > width) wide.push(name + ' at ' + width + 'px is ' + scroll + 'px wide');
    }
    await context.close();
  }
  await browser.close();
  if (wide.length) { console.error(wide.join('\n')); process.exit(1); }
})().catch(e => { console.error(e); process.exit(2); });
"""
        base = 'http://127.0.0.1:%d/' % server.server_address[1]
        done = subprocess.run([shutil.which('node'), '-e', script, base, *PAGES], capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr)

    @unittest.skipUnless(playwright_ready(), 'Node.js with Playwright and a Chromium is required for the browser check')
    def test_the_home_page_moves_only_where_it_may_and_hides_nothing_otherwise(self):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
        handler.log_message = lambda *a, **k: None
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        script = r"""
const {chromium} = require('playwright');
const assert = require('assert');
const url = process.argv[1] + 'index.html';
const faint = () => [...document.querySelectorAll('[data-rise], [data-step], .lp-tile figure > p, [data-words] *')]
  .filter(n => parseFloat(getComputedStyle(n).opacity) < 1).length;
(async () => {
  const browser = await chromium.launch();
  // without the script, and with reduced motion, everything is simply there
  for (const options of [{javaScriptEnabled: false}, {reducedMotion: 'reduce'}]) {
    const page = await (await browser.newContext({viewport: {width: 1280, height: 800}, ...options})).newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    await page.goto(url);
    await page.waitForTimeout(300);
    assert.strictEqual(await page.evaluate(faint), 0, JSON.stringify(options));
    assert.strictEqual(await page.locator('[data-words] .w').count(), 0);
    assert.strictEqual(await page.locator('[data-run-again]').isVisible(), false);
    // no line of an example is cut: the demo's result lines show in full
    assert.strictEqual(await page.evaluate(() => [...document.querySelectorAll('.lp-tile figure p')].filter(p => p.scrollHeight > p.clientHeight + 1).length), 0);
    assert.deepStrictEqual(errors, []);
  }
  // with motion: sections below the fold wait, rise in when reached, the statement lights up, the run plays
  const page = await (await browser.newContext({viewport: {width: 1280, height: 800}})).newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  await page.goto(url);
  await page.waitForTimeout(300);
  const waiting = await page.locator('[data-rise]:not([data-in])').count();
  assert.ok(waiting > 5, 'sections wait below the fold: ' + waiting);
  assert.strictEqual(await page.locator('[data-words] .w[data-lit]').count(), 0);
  const tone = () => page.evaluate(() => getComputedStyle(document.querySelector('[data-words] p .w')).color);
  const unlit = await tone();
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  for (let y = 0; y <= height; y += 300) { await page.evaluate(y => scrollTo(0, y), y); await page.waitForTimeout(40); }
  await page.waitForTimeout(400);
  assert.strictEqual(await page.locator('[data-rise]:not([data-in])').count(), 0);
  const words = await page.locator('[data-words] .w').count();
  await page.waitForTimeout(400);
  assert.notStrictEqual(await tone(), unlit, 'a word that is lit looks different from one that is not');
  assert.ok(words > 30 && await page.locator('[data-words] .w[data-lit]').count() === words, 'every word is lit once read');
  assert.strictEqual((await page.locator('[data-words]').textContent()).replace(/\s+/g, ' ').trim(), 'Like a small company works with a team. You talk to one lead. The lead does not do the work itself: it hands each task to a worker, has a review bot check the result and brings the questions to you.');
  // the run waits until it is seen: on a phone it is below the fold at first
  const phone = await (await browser.newContext({viewport: {width: 390, height: 780}, isMobile: true, hasTouch: true})).newPage();
  await phone.goto(url);
  await phone.waitForTimeout(1500);
  assert.strictEqual(await phone.locator('[data-run] [data-step][data-on]').count(), 0);
  assert.strictEqual(await phone.locator('[data-run][data-play]').count(), 0);
  await phone.locator('[data-run]').scrollIntoViewIfNeeded();
  await phone.waitForFunction(() => document.querySelectorAll('[data-run] [data-step]:not([data-on])').length === 0, null, {timeout: 15000});
  await page.evaluate(() => scrollTo(0, 0));
  await page.waitForFunction(() => document.querySelectorAll('[data-run] [data-step]:not([data-on])').length === 0, null, {timeout: 15000});
  assert.strictEqual(await page.locator('[data-run-again]').isVisible(), true);
  assert.deepStrictEqual(errors, []);
  await browser.close();
})().catch(e => { console.error(e.message); process.exit(1); });
"""
        done = subprocess.run([shutil.which('node'), '-e', script, 'http://127.0.0.1:%d/' % server.server_address[1]],
                              capture_output=True, text=True, timeout=180)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == '__main__':
    unittest.main()
