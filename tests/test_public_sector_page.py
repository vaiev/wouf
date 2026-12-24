"""The guide page for the public sector: its frame, its limits and the sources of what it says about WOUF."""
import ast
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_site_examples import BANNED  # noqa: E402
from test_readme_claims import BANNED as WORDS, NEVER  # noqa: E402

PAGE = ROOT / 'docs/guide/public-sector.md'
SOURCES = ROOT / 'docs/guide/SOURCES.md'
TITLE = 'WOUF in the public sector'


def flat(text):
    return ' '.join(text.split())


def section():
    text = SOURCES.read_text(encoding='utf-8')
    start = text.index(f'## {TITLE}\n')
    return text[start:text.index('\n## ', start + 1)]


def python_names(source):
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.add(node.name)
        if isinstance(node, ast.ClassDef):
            found.update(f'{node.name}.{item.name}' for item in node.body
                         if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)))
    return found


def ini_names(source, symbol):
    """Whether the section exists and, if a key is named, the key stands inside that section."""
    name, _, key = symbol.partition(' ')
    section = re.search(r'(?m)^(?:# )?' + re.escape(name) + r'(?:$|:)', source)
    if not section:
        return False
    rest = source[section.end():]
    following = re.search(r'(?m)^(?:# )?\[', rest)
    block = rest[:following.start()] if following else rest
    return not key or bool(re.search(r'(?m)^#? *' + re.escape(key) + r' *=', block))


def names(path, symbol):
    """Whether the cited symbol exists: a heading in Markdown, a section and key in the config, a name in Python."""
    source = (ROOT / path).read_text(encoding='utf-8')
    if path.endswith('.md'):
        return bool(re.search(r'(?m)^#{1,6} ' + re.escape(symbol) + r'$', source))
    if path.endswith('.ini'):
        return ini_names(source, symbol)
    return symbol in python_names(source)


class FrameTest(unittest.TestCase):
    def setUp(self):
        self.text = flat(PAGE.read_text(encoding='utf-8'))

    def test_the_example_is_a_scenario_and_no_office_is_a_user(self):
        self.assertIn('The example is a scenario: no federal office uses or endorses WOUF.', self.text)

    def test_wouf_does_not_decide_which_model_may_be_used(self):
        for sentence in ('**May this information go to this model?** WOUF does not answer that.',
                         'If information may not leave the office\'s systems, no tool changes that',
                         'So WOUF does not decide which model an office may use.',
                         'not a compliance, legal or sovereignty guarantee'):
            self.assertIn(sentence, self.text)

    def test_no_claim_that_must_not_appear(self):
        low = self.text.lower()
        for pattern in BANNED:
            self.assertNotRegex(low, pattern.lower())
        for word in WORDS + NEVER + ('konform', 'certified', '\u2014', '\u2013'):
            self.assertNotIn(word, low)

    def test_the_limits_an_office_meets_first_are_named(self):
        for sentence in ('runs outside the sandboxes and is not in the record',
                         'For encrypted connections the proxy sees only the host name, and it records no content.',
                         'nothing makes one by itself',
                         'the gate ran without network',
                         # T-81: since T-70 the proxy compares the request's name with the ClientHello's.
                         'compares it with the visible server name of the ClientHello',
                         'What stays unseen is the `Host` header inside TLS',
                         'For a host in `[egress] ech` only the visible name is checked.',
                         'A lead that is taken over can sign a false one.',
                         'an outbound proxy that asks for a sign-in is not supported',
                         'and neither is one that inspects TLS and needs its own CA',
                         'is off by default and works in `bwrap` mode only',
                         'It is maintained by one person.',
                         'there has been no security audit by an outside party'):
            self.assertIn(sentence, self.text)

    def test_the_name_inside_tls_is_not_said_to_be_unchecked(self):
        self.assertNotIn('does not compare it with the name inside the encrypted connection', self.text)

    def test_the_models_page_holds_the_recipes(self):
        # T-72: the recipes for a model behind the office's own door are on their own page, linked twice here.
        raw = PAGE.read_text(encoding='utf-8')
        self.assertNotIn('WOUF has no tested recipe for such an endpoint yet', self.text)
        route = raw[raw.index('## Which model, which route'):raw.index('## Where to start')]
        setup = raw[raw.index('## Set it up'):raw.index('## Check without WOUF')]
        self.assertIn('[Models behind your own door](models.md)', route)
        self.assertIn('[Models behind your own door](models.md)', setup)
        self.assertNotIn('No tested recipe', section())

    def test_the_page_names_no_host_of_a_real_office_or_provider(self):
        hosts = set(re.findall(r'\b[a-z0-9.-]+\.(?:ch|com|org|net|dev|io)\b', self.text.lower()))
        self.assertEqual(hosts - {'github.com', 'wouf.dev', 'gateway.example.org'}, set())


class SourcesTest(unittest.TestCase):
    def test_each_part_of_the_page_has_its_entry(self):
        parts = re.findall(r'^## (.+)$', PAGE.read_text(encoding='utf-8'), re.M)
        self.assertEqual(parts.pop(), 'Public sources')
        self.assertEqual(re.findall(r'^### (.+)$', section(), re.M), parts)

    def test_every_cited_file_and_test_exists(self):
        cited = re.findall(r'`((?:tests|\.agents|catalog|verifier|docs)/[^`:]+|LICENSE|NOTICE|README\.md)(?:::([^`]+))?`', section())
        self.assertGreater(len(cited), 20)
        for path, symbol in cited:
            with self.subTest(path=path, symbol=symbol):
                self.assertTrue((ROOT / path).is_file(), path)
                if symbol:
                    self.assertTrue(names(path, symbol), f'{path}::{symbol}')


class CrossLinkTest(unittest.TestCase):
    """The guide page and the four short pages of the site point at each other."""

    SHORT = ('public-sector.html', 'oeffentliche-hand.html', 'secteur-public.html', 'settore-pubblico.html')

    def test_the_guide_page_names_the_short_page(self):
        self.assertIn('(https://wouf.dev/public-sector.html)', PAGE.read_text(encoding='utf-8'))

    def test_each_short_page_links_the_guide_page(self):
        for name in self.SHORT:
            with self.subTest(page=name):
                self.assertIn('href="docs-public-sector.html"', (ROOT / 'site' / name).read_text(encoding='utf-8'))

    def test_the_two_english_pages_have_different_titles(self):
        guide = (ROOT / 'site' / 'docs-public-sector.html').read_text(encoding='utf-8')
        short = (ROOT / 'site' / 'public-sector.html').read_text(encoding='utf-8')
        self.assertIn('<title>WOUF: Public sector in detail</title>', guide)
        self.assertIn('<title>WOUF: Public sector</title>', short)


if __name__ == '__main__':
    unittest.main()

