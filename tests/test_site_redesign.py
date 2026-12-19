"""wouf.dev on VAIEV UI v8 (T-0111, round 2): a full first screen with the demo, flat glass bands with a real lock
that keeps every band reachable, a grouped docs nav that marks the current section, and the examples placeholder."""
import re
import shutil
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path

from test_readme_claims import BANNED, NEVER

SITE = Path(__file__).resolve().parents[1] / 'site'
DOC_SECTIONS = ['overview', 'method', 'safety', 'getting-started', 'limits', 'sources']
# CLAIMS.md W5 and W6 (owner-approved, 2026-12-04): the strength titles in order, and the two limits T-R adds or renames.
W5 = ('Evidence you can check yourself', 'Each bot in its own workspace', 'A check before review',
      'No sandbox gets the signing key', 'What the lead recorded: who decided, who reviewed', 'Work you can follow')
W6 = ('A review bot is not a second person', 'An attestation is not a proof of quality')
# The six strengths of index.html byte for byte (owner-approved 2026-12-18: one sentence each, with one example):
# each sentence is a sentence, or a whole part of one, of the text approved for 0.2.2, and site/README.md names the
# README heading it stands under (test_every_strength_names_its_readme_source). The limits stay as they were, word for word.
STRENGTHS = (
    '      <li class="lp-tile wide" data-rise><span class="lp-tag">Evidence</span><h3>Evidence you can check yourself</h3><p>Each landed change gets a signed landing attestation that anyone with the team\'s public key can check offline, without WOUF code.</p>\n'
    '      <li class="lp-tile" data-rise><span class="lp-tag">Containment</span><h3>Each bot in its own workspace</h3><p>Choose a sandboxed setup to give each bot its own workspace, separate from your project and home folders.</p>\n'
    '      <li class="lp-tile" data-rise data-late><span class="lp-tag">Gate</span><h3>A check before review</h3><p>Before any review, a check without a model compares the changed files with the brief and runs your tests.</p>\n'
    '      <li class="lp-tile" data-rise><span class="lp-tag">Signing key</span><h3>No sandbox gets the signing key</h3><p>Once the team has a signing key, the lead runs <code class="mono">team attest make</code> after each change lands.</p>\n'
    '      <li class="lp-tile" data-rise data-late><span class="lp-tag">Approval</span><h3>What the lead recorded: who decided, who reviewed</h3><p>An approval counts only for the exact commit it names.</p>\n'
    '      <li class="lp-tile wide" data-rise><span class="lp-tag">History</span><h3>Work you can follow</h3><p>Team events and readable summaries can live in your Git repository, so you can follow the work over time.</p>\n')
# What each tile shows beside its sentence. The first tile shows tests/test_site.py::DEMO_FIGURE; these are the others.
EXHIBITS = (
    '        <figure class="lp-ex"><figcaption>For example, in .agents/team/config.ini</figcaption><p class="dim">[environment]</p><p>mode = <span class="pr">container</span></p><p>network = <span class="pr">egress</span></p></figure></li>\n'
    '        <figure class="lp-ex"><figcaption><code class="mono">team demo</code>, part 1</figcaption><p class="dim">1. Gate stops work outside Paths before review</p><p>team: gate T-1 <span class="no">red</span>: outside Paths: outside.txt</p></figure></li>\n'
    '        <figure class="lp-ex"><figcaption>Who holds the key</figcaption><div class="lp-boxes"><p><b>worker</b><span>sandbox, no key</span></p><p><b>review</b><span>sandbox, no key</span></p><p class="key"><b>lead</b><span>signs</span></p></div></figure></li>\n'
    '        <figure class="lp-ex"><figcaption><code class="mono">team demo</code>, parts 2 and 3</figcaption><p class="dim">2. Approval on A does not cover B</p><p>Review parser: <span class="no">stale</span></p><p>T-1 proposed: demo 264b665381cd, review <span class="ok">approve</span>; nothing merged</p></figure></li>\n'
    '        <figure class="lp-ex"><figcaption>WOUF\'s own signing key</figcaption><p class="lp-plain">The fingerprint of the key that signs WOUF\'s own attestations is <code class="mono">SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47+Zvauk5Ac1w</code> (key type ED25519); take it from a source other than the clone you check, for example wouf.dev or the release note of the tag.</p></figure></li>\n')
LIMITS = (
    '    <ul class="limits" role="list">\n'
    '      <li><h3 class="title-m">Host mode has no sandbox</h3><p>Docker, Podman and bubblewrap runs give a bot a separate workspace. Host mode runs without a sandbox and can reach your computer with your permissions.</p></li>\n'
    '      <li><h3 class="title-m">What you give a bot, it has</h3><p>Inputs, repository content and keys you hand to a bot can still reach it. A sandbox is not a guarantee against every exploit or leak.</p></li>\n'
    '      <li><h3 class="title-m">The network is open by default</h3><p>The shipped container setting gives open network access. Cloud models need the internet, so what a bot works on goes to the model provider.</p></li>\n'
    '      <li><h3 class="title-m">Rules are instructions</h3><p>Roles and questions are instructions to the models, not a guarantee that they comply.</p></li>\n'
    '      <li><h3 class="title-m">A review bot is not a second person</h3><p>A review by a bot is a review by a model, not by a second person.</p></li>\n'
    '      <li><h3 class="title-m">Legal rules are yours to check</h3><p>Whether a setup meets the law where you work depends on the model and how you run it. WOUF does not settle that for you.</p></li>\n'
    '      <li><h3 class="title-m">An attestation is not a proof of quality</h3><p>An attestation shows what the team recorded and signed, not that the code is right.</p></li>\n'
    '    </ul>\n')
README = SITE.parent / 'README.md'


class LandingParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.bands = []
        self.ids = set()
        self.text = []
        self.card_icons = []
        self.copy_targets = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get('class', '').split()
        self.ids.add(attrs.get('id'))
        if tag == 'section' and 'band' in classes:
            self.bands.append({'labels': [], 'headings': [], 'first': None})
        elif self.bands and self.bands[-1]['first'] is None and self.stack and self.stack[-1][0] == 'section':
            self.bands[-1]['first'] = (tag, classes, attrs.get('aria-hidden'))
        if tag == 'button' and 'data-copy' in attrs:
            self.copy_targets.append(attrs['data-copy'])
        # every card, glass or flat, and every step or limit tile counts: none of them carries an icon
        card = 'card' in classes or (tag == 'li' and bool({'plate', 'plane'} & set(classes)))
        if (tag in ('svg', 'use', 'img') or 'icon' in classes) and any(x[2] for x in self.stack):
            self.card_icons.append(tag)
        if tag not in ('meta', 'link', 'img', 'br', 'input', 'use'):
            self.stack.append((tag, classes, card))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.text.append(data)
        if self.bands and self.stack and any(t == 'section' and 'band' in c for t, c, _ in self.stack):
            tag, classes, _ = self.stack[-1]
            if 'band-index' in classes:
                self.bands[-1]['labels'].append(data.strip())
            if tag == 'h2':
                self.bands[-1]['headings'].append(data.strip())


def css():
    return (SITE / 'css/site.css').read_text(encoding='utf-8')


def home_css():
    return (SITE / 'css/home.css').read_text(encoding='utf-8')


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
        at = j + 1
    return found


LOCK = '@media (prefers-reduced-motion: no-preference)'


class SiteRedesignTest(unittest.TestCase):
    def test_landing_index_and_content(self):
        parser = LandingParser()
        html = (SITE / 'index.html').read_text(encoding='utf-8')
        parser.feed(html)
        # the hero, how it works, six strengths, then three bands: get started, limits, it builds itself (with the
        # sentence); none numbered (no section index, no step counter)
        self.assertEqual(re.findall(r'<section class="[^"]*" id="([\w-]+)"', html), ['how', 'strengths', 'start', 'limits', 'built'])
        self.assertEqual(len(parser.bands), 3)
        self.assertEqual([b['labels'] for b in parser.bands], [[] for _ in range(3)])
        self.assertNotIn('band-index', html)
        for kicker in re.findall(r'<p class="(?:band|lp)-kicker">(.*?)</p>', html):
            self.assertNotRegex(re.sub(r'<[^>]+>', '', kicker), r'\d')
        self.assertNotRegex(css() + home_css(), r'counter-(?:reset|increment)\s*:\s*step|counter\(step')
        self.assertEqual(len(re.findall(r'<h2\b', html)), 5)
        self.assertTrue(all(len(b['headings']) == 1 for b in parser.bands))
        self.assertTrue({'how', 'strengths', 'start', 'limits', 'built', 'setup-line'} <= parser.ids)
        self.assertEqual(parser.copy_targets, ['#setup-line', '#setup-line'])
        text = ' '.join(parser.text)
        for phrase in ('It builds itself.', 'Have an AI assistant for the terminal',
                       'Make a folder and open it in the terminal', 'Paste one sentence'):
            self.assertIn(phrase, text)
        self.assertEqual(parser.card_icons, [])
        # T-R: the six strengths (CLAIMS.md W5) and the limits (W6) byte for byte; every sentence is README.md's
        from test_site import DEMO_FIGURE
        at = 0
        for tile in STRENGTHS:
            at = html.index(tile, at) + 1
        at = html.index(DEMO_FIGURE)
        for exhibit in EXHIBITS:
            at = html.index(exhibit, at) + 1
        self.assertEqual(html.count('<li class="lp-tile'), 6)
        self.assertEqual(html.count('<figure class="lp-ex">'), 5)
        self.assertIn(LIMITS, html)
        self.assertEqual(re.findall(r'<h3>(.*?)</h3>', ''.join(STRENGTHS)), list(W5))
        for title in W6:
            self.assertIn(f'<h3 class="title-m">{title}</h3>', LIMITS)
        self.assertNotIn('receipt', html.lower())
        # nothing from CLAIMS.md's "must not appear" list, no word the README never uses, and no legal promise
        for page in ('index.html', 'docs.html', 'examples.html'):
            low = (SITE / page).read_text(encoding='utf-8').lower()
            for banned in ('never mounted', 'nothing of your computer', 'all modes are sandboxed', 'no ai cost',
                           'guarantees quality', 'cannot conflict', 'permanently recorded', 'almost no other',
                           'masterstroke', 'compliant', 'ensures compliance', 'cloud act prohibits') + BANNED + NEVER:
                self.assertNotIn(banned, low, page)
        # F13: no v8 cards in the bands; F12: no v8 plate (gradient, light edge) and no lip. The six strengths are the
        # home page's own tiles (css/home.css), outside the bands.
        self.assertNotRegex(html, r'class="[^"]*\b(?:card|plate|band-plate|band-lip|node)\b')
        self.assertEqual(len(re.findall(r'</section>\s*<section class="band', html)), 2)
        # "It builds itself" without hashes or counts of the development history: the public export has a fresh one
        for private in ('e838ca4', 'f968367', '75e55ad', '73 of the 134', 'git log'):
            self.assertNotIn(private, html)
        self.assertIn('In its development repository, more than half of the commits name the task they came from.', text)

    def test_every_strength_names_its_readme_source(self):
        text = (SITE / 'README.md').read_text(encoding='utf-8')
        table = text[text.index('## Text changes'):]
        table = table[:table.index('\n## ', 3)]
        rows = [[cell.strip() for cell in line.strip('|').split('|')] for line in table.splitlines()
                if line.startswith('| `')]
        headings = {line.lstrip('#').strip() for line in README.read_text(encoding='utf-8').splitlines()
                    if re.match(r'#{1,6} ', line)}
        cited = [h.strip() for row in rows for h in re.findall(r'README\.md::([^;`]+)', row[-1])]
        self.assertTrue(cited)
        for heading in cited:
            self.assertIn(heading, headings)
        for title in W5 + W6:
            named = [row for row in rows if f'"{title}"' in row[0]]
            self.assertTrue(named, title)
            self.assertTrue(all('README.md::' in row[-1] for row in named), title)

    def test_only_the_home_hero_takes_the_screen(self):
        sheet = re.sub(r'/\*.*?\*/', '', css(), flags=re.S)
        # F6: the home hero fills the first screen; every other section takes the height of its content
        for rule in re.findall(r'([^{}]+)\{[^{}]*\d+d?s?l?vh[^{}]*\}', sheet):
            self.fail(rule.strip())
        home = re.sub(r'/\*.*?\*/', '', home_css(), flags=re.S)
        self.assertEqual([r.strip() for r in re.findall(r'([^{}]+)\{[^{}]*\d+d?s?l?vh[^{}]*\}', home)], ['.lp-hero'])
        self.assertNotRegex(home, r'scroll-snap|position:\s*(?:fixed|sticky)')
        self.assertRegex(re.search(r'\.hero\s*\{([^}]*)\}', sheet).group(1), r'min-height:\s*0')
        self.assertNotRegex(sheet, r'scroll-snap|position:\s*fixed')

    def test_bands_are_flat_glass_with_clear_air(self):
        sheet = css()
        band = re.search(r'\n\.band\s*\{([^}]*)\}', sheet).group(1)
        self.assertNotRegex(band, r'gradient|box-shadow')
        self.assertRegex(band, r'background:\s*color-mix')
        self.assertNotIn('band-lip', sheet)
        gap = re.search(r'\.deck\s*\{[^}]*gap:\s*var\(--space-(\d+)\)', sheet).group(1)
        self.assertGreaterEqual(int(gap), 12)
        self.assertNotRegex(sheet, r'\.band \+ \.band\s*\{[^}]*margin-top:\s*calc')

    def test_nothing_sticks_and_the_home_page_is_whole_without_its_script(self):
        # the section lock is gone (2026-12-18): bands scroll as a plain column and rise in once
        self.assertNotRegex(css(), r'position:\s*sticky|data-lock|band-recede')
        self.assertNotIn('data-lock', (SITE / 'js/site.js').read_text(encoding='utf-8'))
        self.assertNotIn('class="deck" data-lock', (SITE / 'index.html').read_text(encoding='utf-8'))
        self.assertEqual(home_css().count('{'), home_css().count('}'))
        # css/home.css hides or dims something only under a mark that js/home.js sets: [data-rise-on] on the root
        # for what rises in, [data-play] on the run. Without the script, and with reduced motion, all of it shows.
        sheet = re.sub(r'/\*.*?\*/', '', home_css(), flags=re.S)
        for selector, body in re.findall(r'([^{}@]+)\{([^{}]*)\}', sheet):
            if re.search(r'opacity:\s*(?:0|\.\d+)\s*[;}]', body + '}'):
                for one in selector.split(','):
                    one = one.strip()
                    self.assertTrue(one.startswith(('[data-rise-on] ', '.lp-run[data-play] ')) 
                                    or one.endswith('.lp-dot::after'), one)
        # the lights behind the hero drift only under the same mark, so reduced motion leaves them still
        for selector, body in re.findall(r'([^{}@]+)\{([^{}]*)\}', sheet):
            if re.search(r'animation:', body):
                for one in selector.split(','):
                    self.assertTrue(one.strip().startswith('[data-rise-on] '), one)
        # on a phone the guide's row of sections scrolls with the page: no bar that sticks, no ground of its own
        docs = (SITE / 'css/docs.css').read_text(encoding='utf-8')
        narrow = docs.split('@media (min-width: 960px)')[0]
        self.assertNotRegex(narrow, r'position:\s*sticky')
        self.assertNotRegex(narrow, r'\.docs-nav\s*\{[^}]*background')
        script = (SITE / 'js/home.js').read_text(encoding='utf-8')
        self.assertIn("matchMedia('(prefers-reduced-motion: reduce)')", script)
        for mark in ("setAttribute('data-rise-on', '')", "setAttribute('data-play', '')"):
            at = script.index(mark)
            self.assertRegex(script[:at], r'!still')  # set only where motion is welcome
        # the home page's sheet and script load on the home page only
        for page in SITE.glob('*.html'):
            text = page.read_text(encoding='utf-8')
            self.assertEqual('css/home.css' in text, page.name == 'index.html', page.name)
            self.assertEqual('js/home.js' in text, page.name == 'index.html', page.name)

    def test_site_animations_run_only_without_reduced_motion(self):
        sheet = css()
        for body in blocks(sheet, '@media (prefers-reduced-motion: no-preference)'):
            sheet = sheet.replace(body, '')
        for keyframes in blocks(sheet, '@keyframes'):
            sheet = sheet.replace(keyframes, '')
        self.assertEqual(re.findall(r'animation(?:-name)?:\s*(?!none)[^;]+', sheet), [])

    def test_no_caps_and_no_small_text(self):
        # F14: no uppercase labels, nothing under 14px from the site's own styles
        sheet = css()
        self.assertNotIn('uppercase', sheet)
        self.assertNotRegex(sheet, r'--fs-(?:label-s|label-m|body-s)\b|font-size:\s*1[0-3]px')
        # the home page's sheet sets short labels in capitals (owner-approved 2026-12-18), still never under 14px
        self.assertNotRegex(home_css(), r'--fs-(?:label-s|label-m|body-s)\b|font-size:\s*1[0-3]px|font:\s*\d+\s+1[0-3]px')
        for page in SITE.glob('*.html'):
            self.assertNotRegex(page.read_text(encoding='utf-8'), r'class="[^"]*\bcaps\b', page.name)

    def test_docs_nav_is_grouped_and_follows_the_article(self):
        # The guide is one page for each part: the pages are grouped beside the article (tests/test_site_docs.py pins
        # the groups), and "On this page" follows the article's sections in reading order.
        from test_site import GUIDE_PAGES, tree
        for name in GUIDE_PAGES:
            with self.subTest(page=name):
                root = tree(name)
                groups = list(next(root.all('nav', 'docs-pages')).all('div', 'docs-nav-group'))
                self.assertEqual([next(g.all('p', 'docs-group')).text() for g in groups], ['Start', 'Understand', 'Reference'])
                article = next(root.all('article'))
                self.assertEqual([a.attrs['href'] for a in next(root.all('nav', 'docs-nav')).all('a')],
                                 ['#' + n.attrs['id'] for n in article.all('h2')])
        self.assertRegex(css(), r'\.docs-nav a\[aria-current="location"\]')

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for the docs behaviour test')
    def test_docs_marks_exactly_one_current_section(self):
        script = r"""
const assert = require('assert');
const ids = %s;
const el = (extra) => Object.assign({attrs: {}, handlers: {}, addEventListener(n, f) { this.handlers[n] = f; },
  setAttribute(n, v) { this.attrs[n] = String(v); }, removeAttribute(n) { delete this.attrs[n]; },
  hasAttribute(n) { return n in this.attrs; }, getAttribute(n) { return this.attrs[n] ?? null; },
  toggleAttribute(n, on) { on ? this.setAttribute(n, '') : this.removeAttribute(n); }}, extra);
let y = 0;
const heads = Object.fromEntries(ids.map((id, i) => [id, el({id, getBoundingClientRect: () => ({top: 600 + i * 800 - y})})]));
const links = ids.map((id, i) => el({offsetLeft: i * 120, offsetWidth: 110}));
links.forEach((a, i) => a.setAttribute('href', '#' + ids[i]));
const docsNav = el({scrollWidth: 400, clientWidth: 400, scrollLeft: 0, scrollTo() {}, querySelectorAll: () => links});
const root = {dataset: {}, scrollHeight: 9000};
global.document = {documentElement: root, querySelector: s => s === '.docs-nav' ? docsNav : null,
  querySelectorAll: () => [], getElementById: id => heads[id] || null, activeElement: null};
const handlers = {};
global.addEventListener = (n, f) => { handlers[n] = f; };
global.matchMedia = () => ({matches: false});
global.requestAnimationFrame = f => f();
global.innerHeight = 800;
Object.defineProperty(global, 'scrollY', {get: () => y});
require(process.argv[1]);
const current = () => links.filter(a => a.attrs['aria-current'] === 'location').map(a => a.attrs.href);
const at = top => { y = top; handlers.scroll(); return current(); };
assert.deepStrictEqual(at(0), ['#overview']);                 // before the first heading: the first item
assert.deepStrictEqual(at(600 - 104), ['#overview']);
assert.deepStrictEqual(at(600 + 800 - 104), ['#method']);
assert.deepStrictEqual(at(600 + 3 * 800 - 90), ['#getting-started']);
assert.deepStrictEqual(at(600 + 3 * 800 - 200), ['#safety']);     // and back up again
assert.deepStrictEqual(at(9000 - 800), ['#sources']);           // at the very bottom: the last item
""" % repr(DOC_SECTIONS).replace("'", '"')
        subprocess.run([shutil.which('node'), '-e', script, str(SITE / 'js/site.js')], check=True,
                       capture_output=True, text=True)

    def test_header_marks_the_page_it_is_on(self):
        for name, label in (('index.html', 'Home'), ('docs.html', 'Docs'), ('examples.html', 'Examples')):
            nav = re.search(r'<nav class="site-links"[^>]*>(.*?)</nav>', (SITE / name).read_text(encoding='utf-8'), re.S).group(1)
            self.assertEqual(re.findall(r'<a [^>]*aria-current="page"[^>]*>([^<]+)</a>', nav), [label], name)

    def test_copy_results_are_spoken(self):
        html = (SITE / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(len(re.findall(r'id="copy-status"[^>]*role="status"|role="status"[^>]*id="copy-status"', html)), 1)
        js = (SITE / 'js/site.js').read_text(encoding='utf-8')
        self.assertIn("getElementById('copy-status')", js)
        self.assertIn('selectNodeContents', js)  # when the clipboard is blocked the sentence is selected instead

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for the copy behaviour test')
    def test_each_copy_attempt_reports_its_own_result(self):
        script = r"""
const assert = require('assert');
const mk = () => ({attrs: {}, handlers: {}, dataset: {copy: '#setup-line'}, addEventListener(n, f) { this.handlers[n] = f; },
  setAttribute(n, v) { this.attrs[n] = v; }, removeAttribute(n) { delete this.attrs[n]; }, hasAttribute(n) { return n in this.attrs; }});
const a = mk(), b = mk();
const status = {textContent: ''};
const source = {textContent: ' the sentence '};
let selected = 0;
global.document = {documentElement: {dataset: {}, hasAttribute: () => false}, querySelector: s => s === '#setup-line' ? source : null,
  querySelectorAll: s => s === '[data-copy]' ? [a, b] : [], getElementById: id => id === 'copy-status' ? status : null,
  createRange: () => ({selectNodeContents() {}})};
global.getSelection = () => ({removeAllRanges() {}, addRange() { selected += 1; }});
global.matchMedia = () => ({matches: false});
global.addEventListener = () => {}; global.requestAnimationFrame = () => {}; global.scrollY = 0; global.innerHeight = 800;
const pending = [];
Object.defineProperty(global, 'navigator', {configurable: true, value: {clipboard: {writeText: text => new Promise((ok, no) => pending.push({text, ok, no}))}}});
const realTimeout = setTimeout;
global.setTimeout = (f, ms) => (ms === 50 ? f() : 0);
require(process.argv[1]);
const flush = () => new Promise(r => realTimeout(r, 0));
(async () => {
  // a slow success is reported as success, however long it takes
  a.handlers.click(); assert.strictEqual(pending[0].text, 'the sentence');
  await flush(); assert.strictEqual(status.textContent, '');
  pending[0].ok(); await flush();
  assert.match(status.textContent, /^Copied/); assert.ok(a.hasAttribute('data-done'));
  // a refusal selects the sentence and says so, even right after a success
  b.handlers.click(); assert.ok(!a.hasAttribute('data-done'));
  pending[1].no(new Error('denied')); await flush();
  assert.match(status.textContent, /not allowed/); assert.strictEqual(selected, 1); assert.ok(!b.hasAttribute('data-done'));
  // two quick presses: only the newer one speaks, whatever order the clipboard answers in
  a.handlers.click(); b.handlers.click();
  pending[3].no(new Error('denied')); await flush();
  pending[2].ok(); await flush();
  assert.match(status.textContent, /not allowed/); assert.ok(!a.hasAttribute('data-done'));
})().catch(e => { console.error(e); process.exit(1); });
"""
        subprocess.run([shutil.which('node'), '-e', script, str(SITE / 'js/site.js')], check=True, capture_output=True, text=True)


if __name__ == '__main__':
    unittest.main()
