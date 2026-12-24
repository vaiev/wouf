"""The standard-library docs build, its source contract and checked-in output."""
import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import writable_copy  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/build_site_docs.py'
GUIDE = ('docs.html', 'docs-getting-started.html', 'docs-install.html', 'docs-first-ten-minutes.html', 'docs-method.html', 'docs-safety.html',
         'docs-limits.html', 'docs-public-sector.html', 'docs-models.html', 'docs-sources.html')
GENERATED = GUIDE + ('changelog.html', 'contribute.html')
MARKDOWN = tuple(name[:-len('.html')] + '.md' for name in GENERATED)
SITE = ROOT / 'site'
# the groups of the guide's navigation and their pages, in reading order
GROUPS = (('Start', ['docs.html', 'docs-getting-started.html', 'docs-install.html', 'docs-first-ten-minutes.html', 'examples.html']),
          ('Understand', ['docs-method.html', 'docs-safety.html', 'docs-limits.html', 'docs-public-sector.html', 'docs-models.html']),
          ('Reference', ['docs-sources.html', 'changelog.html', 'contribute.html']))


def renderer():
    spec = importlib.util.spec_from_file_location('build_site_docs', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DocsBuildTest(unittest.TestCase):
    def run_build(self, root=ROOT, check=False):
        return subprocess.run([sys.executable, str(SCRIPT), '--root', str(root)] + (['--check'] if check else []),
                              capture_output=True, text=True)

    def fixture(self, root):
        writable_copy(ROOT / 'docs/guide', root / 'docs/guide')
        (root / 'site').mkdir()
        writable_copy(ROOT / 'site/index.html', root / 'site/index.html')
        writable_copy(ROOT / 'CHANGELOG.md', root / 'CHANGELOG.md')

    def test_checked_in_pages_are_current(self):
        result = self.run_build(check=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_stale_markdown_and_changelog_and_missing_output(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.fixture(root)
            self.assertNotEqual(self.run_build(root, True).returncode, 0)
            self.assertFalse((root / 'site/docs.html').exists(), '--check must not write')
            for source in ('docs/guide/overview.md', 'CHANGELOG.md'):
                self.assertEqual(self.run_build(root).returncode, 0)
                self.assertEqual(self.run_build(root, True).returncode, 0)
                output = {n: (root / 'site' / n).read_bytes() for n in GENERATED}
                self.assertEqual(self.run_build(root).returncode, 0)
                self.assertEqual(output, {n: (root / 'site' / n).read_bytes() for n in GENERATED})
                with (root / source).open('a') as stream:
                    stream.write('\nA changed source & its evidence.\n')
                self.assertNotEqual(self.run_build(root, True).returncode, 0)
                self.assertEqual(output, {n: (root / 'site' / n).read_bytes() for n in GENERATED}, '--check wrote')
                self.assertEqual(self.run_build(root).returncode, 0)
                self.assertEqual(self.run_build(root, True).returncode, 0)
            (root / 'site/contribute.html').unlink()
            self.assertNotEqual(self.run_build(root, True).returncode, 0)
            self.assertEqual(self.run_build(root).returncode, 0)
            with (root / 'site/docs.html').open('ab') as stream:
                stream.write(b'\n')
            self.assertNotEqual(self.run_build(root, True).returncode, 0, 'byte differences must fail')

    def test_new_guide_cannot_be_omitted_and_examples_are_not_written(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.fixture(root)
            examples = root / 'site/examples.html'
            examples.write_text('Owned by the examples package.\n')
            self.assertEqual(self.run_build(root).returncode, 0)
            self.assertEqual(examples.read_text(), 'Owned by the examples package.\n')
            (root / 'docs/guide/new.md').write_text('# New\n')
            result = self.run_build(root)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('unexpected guide filename: new.md', result.stderr)

    def test_each_document_starts_with_exactly_one_h1(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.fixture(root)
            source = root / 'docs/guide/method.md'
            for content in ('No title\n', '# Method\n\n# Another title\n'):
                source.write_text(content)
                result = self.run_build(root)
                self.assertNotEqual(result.returncode, 0)
                self.assertRegex(result.stderr, r'method.md:\d+:')

    def test_relative_source_links_resolve_across_pages_and_duplicate_headings(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.fixture(root)
            (root / 'docs/guide/overview.md').write_text(
                '# Overview\n\n## Same!\n\n## Same!\n\n'
                '[Again](#same-2), [method](method.md#one-lead), '
                '[contribute](contribute.md#license), [changes](../../CHANGELOG.md#010-2026-11-06).\n')
            result = self.run_build(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            html = (root / 'site/docs.html').read_text()
            for ref in ('docs.html#overview-same-2', 'docs-method.html#method-one-lead',
                        'contribute.html#license', 'changelog.html#010-2026-11-06'):
                self.assertIn('href="' + ref + '"', html)

    def test_source_fragment_is_preserved_when_its_html_id_is_reserved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.fixture(root)
            (root / 'CHANGELOG.md').write_text('# Top\n\n[Heading](#top)\n')
            result = self.run_build(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            html = (root / 'site/changelog.html').read_text()
            self.assertIn('id="top-2"', html)
            self.assertIn('href="changelog.html#top-2"', html)


class MarkdownTest(unittest.TestCase):
    def render(self, text):
        return renderer().render_markdown(text, 'fixture.md')

    def test_subset_and_escaping(self):
        html = self.render('# A & B!\n\nText < 3 & "quoted"; `a < b & c` and **bold** and *emphasis*. '
                           '[a *label*](https://github.com/vaiev/wouf?q=a&b=c).\n\n'
                           '- first\n- second\n  - nested\n\n3. third\n4. fourth\n\n'
                           '> A quote.\n>\n> Another paragraph.\n\n```python\n<x>&"\n```\n')
        for fragment in ('A &amp; B!', 'Text &lt; 3 &amp;', '<code>a &lt; b &amp; c</code>',
                         '<strong>bold</strong>', '<em>emphasis</em>', 'q=a&amp;b=c',
                         '<ul>', '<ol start="3">', '<blockquote>', '&lt;x&gt;&amp;&quot;'):
            self.assertIn(fragment, html)

    def test_punctuation_and_balanced_urls(self):
        html = self.render('Words_with_underscores; escaped \\*star\\*. '
                           '[link](https://github.com/a_(b)). <https://github.com/vaiev/wouf>\n')
        self.assertIn('Words_with_underscores; escaped *star*.', html)
        self.assertIn('href="https://github.com/a_(b)"', html)
        self.assertNotIn('<em>', html)

    def test_heading_ids_do_not_collide_with_suffixes_or_the_shell(self):
        html = self.render('# Top\n\n## Repeat\n\n## Repeat\n\n## Repeat-2\n')
        ids = re.findall(r'\bid="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn('top', ids)

    def test_invalid_markup_has_file_and_line(self):
        invalid = ('<script>alert(1)</script>', '<!-- comment -->', '[bad](javascript:alert(1))',
                   '[bad](data:text/html,x)', '[bad](//evil.example/x)', '[bad](java%73cript:x)',
                   '![image](image.png)', '[ref][target]', '~~strike~~', '*unclosed', '`unclosed',
                   '| table |', '---', '    indented code', '- [ ] task', '```python\nunclosed',
                   'A title\n=======', 'A | B\n--- | ---',
                   '[link](https://github.com "title")', 'line break\\\nnext line')
        for source in invalid:
            with self.subTest(source=source):
                with self.assertRaisesRegex(ValueError, r'fixture.md:3:'):
                    self.render('# Title\n\n' + source + '\n')


class GeneratedSiteTest(unittest.TestCase):
    def test_header_docs_is_current_on_every_page_of_the_guide(self):
        from test_site import tree
        for name in GENERATED:
            with self.subTest(page=name):
                header = next(tree(name).all('header', 'site-bar'))
                links = list(header.all('a'))
                docs = [a for a in links if a.attrs.get('href') == 'docs.html']
                self.assertEqual(len(docs), 1)
                self.assertEqual([a for a in links if a.attrs.get('aria-current') == 'page'], docs)

    def test_isolation_claims_qualify_sandbox_and_host_modes(self):
        from test_site import tree
        qualification = ("Docker, Podman and bubblewrap runs stage inputs and a repository copy into a separate workspace; "
                         "host mode runs without a sandbox and can access the host under the user's permissions.")
        for name, page in (('overview.md', 'docs.html'), ('safety.md', 'docs-safety.html')):
            with self.subTest(source=name):
                self.assertIn(qualification, (ROOT / 'docs/guide' / name).read_text())
                self.assertIn(qualification, tree(page).text())
        for page in GUIDE:
            text = tree(page).text()
            for claim in ('nothing of your computer', 'nothing of your project folder or your computer is mounted'):
                self.assertNotIn(claim, text)

    def test_privacy_explains_cloud_local_and_other_services(self):
        from test_site import tree
        section = next(tree('docs-safety.html').all('section', 'docs-privacy'))
        choices = [li.text() for li in section.all('li')]
        self.assertEqual(len(choices), 2)
        self.assertIn('Cloud model:', choices[0])
        self.assertIn('sends the content it uses to its model provider', choices[0])
        self.assertIn('An allowed network destination can receive data.', choices[0])
        self.assertIn('Compatible local model:', choices[1])
        self.assertIn('model server you configure', choices[1])
        self.assertIn('Verify model support, authentication, tool use and network reachability', choices[1])
        self.assertIn('including Git hosting and external engines, may still receive data', choices[1])
        self.assertIn('Host mode runs under your user permissions without a sandbox.', section.text())
        self.assertEqual([a.attrs['href'] for a in section.all('a')], ['#safety-network-and-egress', 'docs-limits.html'])

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for the navigation simulation')
    def test_navigation_scroll_history_deep_links_disclosures_and_no_observer(self):
        script = r"""
const assert = require('assert');
const events = {}, frames = [];
global.addEventListener = (name, fn) => (events[name] ||= []).push(fn);
global.dispatchEvent = event => (events[event.type] || []).forEach(fn => fn(event));
global.Event = class { constructor(type) { this.type = type; } };
const fire = name => dispatchEvent(new Event(name));
global.requestAnimationFrame = fn => frames.push(fn);
const flush = () => { let n = 0; while (frames.length) { assert.ok(n++ < 100); frames.shift()(); } };
let y = 0;
global.innerHeight = 800;
Object.defineProperty(global, 'scrollY', {get: () => y});
global.matchMedia = () => ({matches: true}); // reduced motion; no IntersectionObserver
const el = extra => Object.assign({attrs: {}, handlers: {}, parentElement: null,
  addEventListener(n, fn) { this.handlers[n] = fn; },
  getAttribute(n) { return this.attrs[n] ?? null; },
  setAttribute(n, v) { this.attrs[n] = v; }, removeAttribute(n) { delete this.attrs[n]; },
  toggleAttribute(n, on) { if (on) this.attrs[n] = ''; else delete this.attrs[n]; }}, extra);
const ids = ['first', 'second', 'third', 'last'];
const heads = Object.fromEntries(ids.map((id, i) => [id, el({id,
  getBoundingClientRect: () => ({top: 600 + i * 800 - y})})]));
const links = ids.map((id, i) => el({attrs: {href: '#' + id}, offsetLeft: 0, offsetWidth: 100,
  getBoundingClientRect: () => ({top: 104 + i * 140 - nav.scrollTop, bottom: 148 + i * 140 - nav.scrollTop})}));
const nav = el({scrollWidth: 400, clientWidth: 400, scrollLeft: 0, scrollTop: 0, scrollHeight: 600, clientHeight: 300,
  scrollTo() {}, querySelectorAll: () => links, contains: () => false,
  querySelector: () => links.find(a => a.attrs['aria-current'] === 'location'),
  getBoundingClientRect: () => ({top: 104, bottom: 404})});
const details = el({tagName: 'DETAILS', open: false});
const hidden = el({parentElement: details, scrollIntoView() { y = 600 + 2 * 800 - 104; }});
heads.hidden = hidden;
global.location = {hash: '#hidden'};
global.document = {documentElement: {dataset: {}, scrollHeight: 5000, hasAttribute: () => false},
  querySelector: s => s === '.docs-nav' ? nav : null,
  querySelectorAll: s => s === '.docs-details' ? [details] : [],
  getElementById: id => heads[id] || null, activeElement: null};
require(process.argv[1]);
require(process.argv[2]);
flush();
const current = () => links.filter(a => a.attrs['aria-current'] === 'location').map(a => a.attrs.href);
const at = top => { y = top; fire('scroll'); flush(); return current(); };
assert.ok(details.open); assert.deepStrictEqual(current(), ['#third']); // initial hidden deep link
assert.deepStrictEqual(at(0), ['#first']);
assert.deepStrictEqual(at(1400 - 104), ['#second']);
assert.deepStrictEqual(at(2200 - 104), ['#third']);
assert.deepStrictEqual(at(1400 - 200), ['#first']); // back up
assert.deepStrictEqual(at(4200), ['#last']); // bottom, including footer
assert.ok(nav.scrollTop > 0); // the current entry in a long desktop nav stays visible
location.hash = '#second'; y = 1400 - 104; fire('hashchange'); flush();
assert.deepStrictEqual(current(), ['#second']);
y = 600 - 104; fire('popstate'); flush(); assert.deepStrictEqual(current(), ['#first']);
y = 2200 - 104; fire('pageshow'); flush(); assert.deepStrictEqual(current(), ['#third']);
y = 0; details.handlers.toggle(); flush(); assert.deepStrictEqual(current(), ['#first']);
"""
        result = subprocess.run([shutil.which('node'), '-e', script, str(ROOT / 'site/js/site.js'),
                                 str(ROOT / 'site/js/docs.js')], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_every_page_lists_the_guide_in_three_groups_and_marks_itself(self):
        from test_site import tree
        for name in GENERATED:
            with self.subTest(page=name):
                root = tree(name)
                menu = next(root.all('details', 'docs-menu'))
                self.assertIn('open', menu.attrs, 'the list of pages is open without the script')
                nav = next(menu.all('nav', 'docs-pages'))
                groups = list(nav.all('div', 'docs-nav-group'))
                self.assertEqual([(next(g.all('p', 'docs-group')).text(), [a.attrs['href'] for a in g.all('a')])
                                  for g in groups], [(label, pages) for label, pages in GROUPS])
                current = [a for a in nav.all('a') if a.attrs.get('aria-current') == 'page']
                self.assertEqual([a.attrs['href'] for a in current], [name])
                self.assertIn(current[0].text(), next(menu.all('summary')).text())
                for a in nav.all('a'):
                    self.assertTrue((SITE / a.attrs['href']).is_file(), a.attrs['href'])

    def test_on_this_page_names_the_sections_and_the_pages_follow_each_other(self):
        from test_site import tree
        for at, name in enumerate(GUIDE):
            with self.subTest(page=name):
                html = (SITE / name).read_text()
                ids = re.findall(r'\bid="([^"]+)"', html)
                self.assertEqual(len(ids), len(set(ids)))
                root = tree(name)
                article = next(root.all('article'))
                sections = [h.attrs['id'] for h in article.all('h2')]
                nav = next(root.all('nav', 'docs-nav'))
                self.assertEqual(nav.attrs.get('aria-label'), 'On this page')
                targets = [a.attrs['href'][1:] for a in nav.all('a')]
                self.assertEqual(targets, sections)
                self.assertEqual('privacy-data' in targets, name == 'docs-safety.html')
                self.assertTrue(set(targets) <= set(ids))
                self.assertEqual(len(list(article.all('p', 'docs-crumb'))), 1)
                self.assertEqual(len(list(article.all('p', 'docs-lead'))), 1)
                step = next(article.all('nav', 'docs-neighbours'))
                self.assertEqual([a.attrs['href'] for a in step.all('a')],
                                 [GUIDE[i] for i in (at - 1, at + 1) if 0 <= i < len(GUIDE)])
        self.assertRegex((SITE / 'css/site.css').read_text(), r'\.docs-nav a\[aria-current="location"\]')

    def test_an_old_anchor_of_the_combined_guide_still_arrives(self):
        # docs.html was the whole guide: each old alias is on exactly one page, and docs.html names the page of every
        # id it no longer holds (a part's ids start with the part's id)
        build = renderer()
        ids = {name: re.findall(r'\bid="([^"]+)"', (SITE / name).read_text()) for name in GUIDE}
        every = [i for found in ids.values() for i in found]
        for alias in ('what', 'quickstart', 'how', 'where', 'setup', 'use', 'yours', 'maintain', 'limits', 'license',
                      'privacy-data', 'limits-change-receipts', 'method-fresh-independent-review'):
            self.assertEqual(every.count(alias), 1, alias)
        root = re.search(r'<div class="docs docs-generated docs-paged" data-moved-parts="([^"]*)" data-moved-ids="([^"]*)">',
                         (SITE / 'docs.html').read_text())
        parts, moved = (dict(pair.split('=') for pair in text.split(';')) for text in root.groups())
        self.assertEqual(parts, {'getting-started': 'docs-getting-started.html', 'install': 'docs-install.html', 'first-ten-minutes': 'docs-first-ten-minutes.html',
                                 'method': 'docs-method.html', 'safety': 'docs-safety.html', 'limits': 'docs-limits.html',
                                 'public-sector': 'docs-public-sector.html', 'models': 'docs-models.html',
                                 'sources': 'docs-sources.html'})
        for name in GUIDE[1:]:
            self.assertNotIn('data-moved', (SITE / name).read_text(), name)
            for found in ids[name]:
                if found in ('doc', 'top', 'end', 'md-status', 'setup-line', 'copy-status'):
                    continue
                part = [p for p in parts if found == p or found.startswith(p + '-')]
                self.assertEqual(moved.get(found) or parts[part[0]], name, found)
        for target, aliases in build.ALIASES.items():
            for alias in aliases:
                self.assertEqual(every.count(alias), 1, alias)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for the page behaviour test')
    def test_old_links_are_followed_the_menu_closes_on_phones_and_the_copy_reports(self):
        script = r"""
const assert = require('assert');
const events = {};
global.addEventListener = (name, fn) => (events[name] ||= []).push(fn);
global.dispatchEvent = () => {};
global.Event = class { constructor(type) { this.type = type; } };
global.requestAnimationFrame = () => {};
const replaced = [];
const phone = {matches: true, addEventListener() {}};
global.matchMedia = query => query.includes('max-width') ? phone : {matches: false};
const menu = {open: true};
const status = {textContent: ''};
const button = {hidden: true, attrs: {'data-copy-md': 'docs.md'}, getAttribute(n) { return this.attrs[n]; },
  addEventListener(n, fn) { this.click = fn; }};
const attrs = {'data-moved-parts': 'method=docs-method.html;getting-started=docs-getting-started.html',
  'data-moved-ids': 'quickstart=docs-getting-started.html;how=docs-method.html'};
const paged = {getAttribute: n => attrs[n] ?? null, hasAttribute: n => n in attrs,
  querySelector: s => s === '.docs-menu' ? menu : null, querySelectorAll: s => s === '[data-copy-md]' ? [button] : []};
const here = new Set(['overview', 'what']);
global.location = {hash: '#method-one-lead', replace: to => replaced.push(to)};
global.document = {querySelector: s => s === '.docs-paged' ? paged : null, querySelectorAll: () => [],
  getElementById: id => id === 'md-status' ? status : here.has(id) ? {} : null};
let written = null, fetched = [];
Object.defineProperty(globalThis, 'navigator', {configurable: true, value: {clipboard: {writeText: async text => { written = text; }}}});
global.fetch = async url => { fetched.push(url); return {ok: url === 'docs.md', text: async () => '# Overview\n'}; };
require(process.argv[1]);
assert.deepStrictEqual(replaced, ['docs-method.html#method-one-lead']);   // an id of another part
const go = hash => { location.hash = hash; events.hashchange.forEach(fn => fn()); return replaced[replaced.length - 1]; };
assert.strictEqual(go('#quickstart'), 'docs-getting-started.html#quickstart');   // an old alias
assert.strictEqual(go('#getting-started'), 'docs-getting-started.html#getting-started');   // a part's own id
const before = replaced.length;
go('#what'); go('#methodical'); go('#unknown'); go('');   // on this page, not a part's id, unknown, none
for (const name of ['#constructor', '#toString', '#hasOwnProperty', '#__proto__', '#%E0%A4%A']) go(name);   // no id of the guide
assert.strictEqual(replaced.length, before);
assert.strictEqual(menu.open, false);          // a phone: the list of pages starts closed
assert.strictEqual(button.hidden, false);      // the button shows only where it can work
(async () => {
  await button.click();
  assert.deepStrictEqual(fetched, ['docs.md']);
  assert.strictEqual(written, '# Overview\n');
  assert.match(status.textContent, /^Copied\./);
  button.attrs['data-copy-md'] = 'gone.md';
  await button.click();
  assert.match(status.textContent, /^Could not copy\./);
})().catch(error => { console.error(error); process.exit(1); });
"""
        result = subprocess.run([shutil.which('node'), '-e', script, str(SITE / 'js/docs.js')], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_every_page_has_its_markdown_copy_and_llms_txt_lists_them(self):
        from test_site import tree
        build = renderer()
        generated = build.outputs(ROOT)
        for name, copy in zip(GENERATED, MARKDOWN):
            with self.subTest(page=name):
                tools = next(tree(name).all('div', 'docs-tools'))
                button = next(tools.all('button'))
                self.assertEqual((button.attrs.get('data-copy-md'), button.text()), (copy, 'Copy page as Markdown'))
                self.assertIn('hidden', button.attrs, 'shown by the script, where copying can work')
                self.assertEqual([(a.attrs['href'], a.text()) for a in tools.all('a')], [(copy, 'View as Markdown')])
                self.assertEqual([n.attrs.get('id') for n in tools.all() if n.attrs.get('role') == 'status'], ['md-status'])
                text = (SITE / copy).read_text()
                self.assertEqual(text.encode(), generated[copy])
                source = next(s for s, page in build.DESTINATIONS.items() if page == name)
                # the source itself, only its relative links made absolute
                plain = lambda t: re.sub(r'\]\([^)\s]*\)', ']()', t)
                self.assertEqual(plain(text), plain((ROOT / source).read_text()))
                prose = re.sub(r'```.*?```|`[^`\n]*`', '', text, flags=re.S)
                for url in re.findall(r'\]\(([^)\s]*)\)', prose):
                    self.assertRegex(url, r'^(?:https://(?:wouf\.dev|github\.com)/|#|mailto:)', url)
        index = (SITE / 'llms.txt').read_text()
        self.assertTrue(index.startswith('# WOUF\n\n> ' + build.SUMMARY + '\n'))
        self.assertIn(build.SUMMARY, (ROOT / 'README.md').read_text())
        self.assertEqual(re.findall(r'\]\(https://wouf\.dev/([^)]+\.md)\)', index), list(MARKDOWN))
        self.assertEqual(re.findall(r'^## (.+)$', index, re.M), ['Start', 'Understand', 'Reference', 'Optional'])
        full = (SITE / 'llms-full.txt').read_text()
        self.assertEqual(full, '\n'.join((SITE / copy).read_text() for copy in MARKDOWN[:9]))
        self.assertNotIn('# Sources', full)
        for name in ('llms.txt', 'llms-full.txt'):
            self.assertEqual((SITE / name).read_bytes(), generated[name])
        # what the site serves beside its pages follows the pages' rules: no long dash in llms.txt (the copies keep
        # their sources' text), and no host but github.com and wouf.dev anywhere (localhost: the preview command)
        for dash in ('\u2014', '\u2013'):
            self.assertNotIn(dash, index)
        for name in MARKDOWN + ('llms.txt', 'llms-full.txt'):
            hosts = set(re.findall(r'https?://([A-Za-z0-9.-]+)', (SITE / name).read_text()))
            self.assertLessEqual(hosts, {'github.com', 'wouf.dev', 'localhost'}, name)

    def test_generated_titles_follow_the_approved_form(self):
        # CLAIMS.md W3a: `WOUF: <page name>` in title, og:title and twitter:title; no long dash after the name
        generated = renderer().outputs(ROOT)
        for name, title in (('docs.html', 'WOUF: Guide'), ('changelog.html', 'WOUF: Changelog'),
                            ('contribute.html', 'WOUF: Contribute'), ('docs-getting-started.html', 'WOUF: Getting started'), ('docs-install.html', 'WOUF: Install'),
                            ('docs-first-ten-minutes.html', 'WOUF: The first ten minutes'), ('docs-method.html', 'WOUF: Method'),
                            ('docs-safety.html', 'WOUF: Safety'), ('docs-limits.html', 'WOUF: Limits'),
                            ('docs-public-sector.html', 'WOUF: Public sector in detail'),
                            ('docs-models.html', 'WOUF: Models behind your own door'),
                            ('docs-sources.html', 'WOUF: Sources')):
            with self.subTest(page=name):
                html = generated[name].decode('utf-8')
                head = html[:html.index('</head>')]
                self.assertIn(f'\n<title>{title}</title>\n', head)
                self.assertIn(f'\n<meta property="og:title" content="{title}">\n', head)
                self.assertIn(f'\n<meta name="twitter:title" content="{title}">\n', head)
                self.assertIn('\n<link rel="canonical" href="https://wouf.dev/' + name + '">\n', head)
                self.assertNotIn('\u2014', head)
                self.assertNotIn('\u2013', head)
                lead = re.search(r'<p class="docs-lead">(.*?)</p>', html).group(1)
                self.assertIn(f'\n<meta name="description" content="{lead}">\n', head)
        # the method heading lost "independent" (DECISIONS 30); its old anchors still land on it
        for page, old, new in (('docs-method.html', 'method-fresh-independent-review', 'method-fresh-review'),
                               ('docs-sources.html', 'sources-fresh-independent-review', 'sources-fresh-review')):
            docs = generated[page].decode('utf-8')
            self.assertEqual(re.findall(r'\bid="([^"]+)"', docs).count(old), 1, old)
            self.assertIn(f'id="{new}"', docs)
            self.assertIn(old, renderer().ALIASES[new])

    def test_all_source_blocks_are_present_and_f19_additions_are_accessible(self):
        from test_site import Page, Tree
        build = renderer()
        for name, destination in build.DESTINATIONS.items():
            source, page = Tree(), Tree()
            source.feed(build.render_markdown((ROOT / name).read_text(), name))
            content = (ROOT / 'site' / destination).read_text()
            page.feed(content)
            text = page.root.text()
            for tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'pre'):
                for block in source.root.all(tag):
                    self.assertIn(block.text(), text, (name, tag))
                # a page keeps its source's heading levels: the source's one h1 is the page's
                if tag.startswith('h'):
                    added = ['Privacy and where your data goes'] if (name, tag) == ('docs/guide/safety.md', 'h2') else []
                    self.assertEqual([n.text() for n in next(page.root.all('article')).all(tag)],
                                     [n.text() for n in source.root.all(tag)] + added, (name, tag))
            one = Page()
            one.feed(content)
            self.assertEqual(one.h1, 1, destination)
            self.assertNotIn('Content coming soon.', content)
            for asset in ('css/docs.css', 'js/site.js', 'js/docs.js'):
                self.assertIn(asset, content)

        def page(name):
            tree = Tree()
            tree.feed((ROOT / 'site' / name).read_text())
            return tree.root
        start, started, setup = page('docs.html'), page('docs-getting-started.html'), page('docs-install.html')
        self.assertEqual(len(list(start.all('dfn'))), 2)
        self.assertEqual(len(list(started.all('details', 'docs-details'))), 3)
        self.assertEqual(len(list(page('docs-safety.html').all('details', 'docs-details'))), 1)
        fork = next(start.all('div', 'docs-fork'))
        self.assertEqual([(a.text(), a.attrs['href']) for a in fork.all('a')],
                         [('Just get started', 'docs-getting-started.html'), ('Understand and adapt', 'docs-method.html')])
        copy = next(n for n in setup.all() if n.attrs.get('id') == 'setup-line')
        source = Tree()
        source.feed(build.render_markdown((ROOT / 'docs/guide/install.md').read_text()))
        self.assertEqual(copy.text(), next(source.root.all('blockquote')).text())
        self.assertEqual([n.attrs.get('id') for n in setup.all() if n.attrs.get('role') == 'status'], ['md-status', 'copy-status'])
        self.assertIn('Privacy and where your data goes', page('docs-safety.html').text())

    def test_shared_site_rules_cover_generated_pages(self):
        # The existing checks already iterate every *.html and SITE_PAGES includes all three destinations.
        # Reuse the independent checks, including their single-brand rule and v8 exceptions, unchanged.
        from test_site import Site, SITE_PAGES
        self.assertTrue(set(GENERATED) <= set(SITE_PAGES))
        checks = ('test_every_relative_href_and_src_exists', 'test_every_url_in_the_css_exists',
                  'test_every_page_has_the_two_line_footer',
                  'test_the_only_absolute_hosts_are_github_wouf_dev_and_the_vaiev_footer_link',
                  'test_scripts_stylesheets_and_fonts_come_from_the_site',
                  'test_each_page_has_a_csp_one_h1_a_lang_a_title_and_no_form',
                  'test_the_folder_names_no_other_brand_and_not_the_companion',
                  'test_vendored_v8_digests')
        for name in checks:
            getattr(Site(name), name)()


if __name__ == '__main__':
    unittest.main()
