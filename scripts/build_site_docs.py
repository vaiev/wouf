#!/usr/bin/env python3
"""Build the static docs pages with Python 3.9+ and no dependencies: one page for each guide part, the changelog and
the contribute page, a Markdown copy of each page for AI tools, and llms.txt / llms-full.txt.

Run from any directory; --check compares bytes without writing. --root selects a
fixture checkout for tests. The supported Markdown subset is ATX headings,
paragraphs, backtick code spans, * / ** emphasis (also _ / __), inline links and
HTTP(S) autolinks, nested unordered / ordered lists, backtick fenced code and
blockquotes. Backslash escapes punctuation. Images, raw HTML, tables, reference
links, task lists, indented code, setext headings and other extensions fail with
source locations. Add syntax deliberately, with a failing fixture first.

The page shell comes from index.html, so header/footer and security metadata
follow the site. Guide inputs are read-only. examples.html belongs to T-0115.

docs.html was one combined page until the guide got one page for each part. Its old anchors
(docs.html#method-one-lead, docs.html#quickstart) still arrive: every part keeps its ids, and
docs.html carries the map from an id's part to the page that now holds it (js/docs.js).
"""
import argparse
from collections import Counter
import hashlib
from html import escape
from pathlib import Path
import re
import string
import sys
import unicodedata
from urllib.parse import quote, unquote, urlsplit

# The guide, one page for each part, in reading order: source in docs/guide, page, name in the navigation, name in
# the title (`WOUF: <name>`), group in the navigation, and the one plain sentence under the page's heading.
PAGES = (
    ('overview.md', 'docs.html', 'Overview', 'Guide', 'Start',
     'What WOUF is, in plain words, and where to go next.'),
    ('getting-started.md', 'docs-getting-started.html', 'Getting started', 'Getting started', 'Start',
     'What the install adds, adapters, runners and tiers, and your first steps.'),
    ('install.md', 'docs-install.html', 'Install', 'Install', 'Start',
     'Three commands, no AI needed: download, check, set up.'),
    ('first-ten-minutes.md', 'docs-first-ten-minutes.html', 'The first ten minutes', 'The first ten minutes', 'Start',
     'A guided first try: the demo without a model, then a first task.'),
    ('method.md', 'docs-method.html', 'Method', 'Method', 'Understand',
     'How the team works: one lead, a brief, a fresh review, and your yes where it counts.'),
    ('safety.md', 'docs-safety.html', 'Safety', 'Safety', 'Understand',
     'Where the bots run, what they can reach, and where your data goes.'),
    ('limits.md', 'docs-limits.html', 'Limits', 'Limits', 'Understand',
     'The known gaps, one by one.'),
    ('public-sector.md', 'docs-public-sector.html', 'Public sector', 'Public sector in detail', 'Understand',
     'For an authority, its suppliers and regulated teams: what WOUF can show, what it cannot, and how to set it up.'),
    ('models.md', 'docs-models.html', 'Models', 'Models behind your own door', 'Understand',
     'Config blocks for a model reached through your gateway, a cloud provider or your own server, each checked by a test.'),
    ('SOURCES.md', 'docs-sources.html', 'Sources', 'Sources', 'Reference',
     'Each claim in this guide, with the file that backs it and, where there is one, the test that checks it.'),
)
PARTS = tuple(page[0] for page in PAGES)
# Pages of their own in the same navigation; examples.html is hand-written (T-0115).
EXTRA = (('Start', 'examples.html', 'Examples', 4), ('Reference', 'changelog.html', 'Changelog', None),
         ('Reference', 'contribute.html', 'Contribute', None))
OTHER = {'changelog.html': ('CHANGELOG.md', 'Changelog', 'Reference', 'What changed in each release.'),
         'contribute.html': ('docs/guide/contribute.md', 'Contribute', 'Reference',
                             'How to report a problem or send a change.')}
# Guide sources outside the pages: examples.md belongs to examples.html, hermes.md is read on GitHub (it cites hosts
# the site does not link to).
GUIDES = set(PARTS) | {'examples.md', 'contribute.md', 'hermes.md'}
DESTINATIONS = {**{'docs/guide/' + page[0]: page[1] for page in PAGES},
                'docs/guide/contribute.md': 'contribute.html', 'CHANGELOG.md': 'changelog.html'}
SITE_URL = 'https://wouf.dev/'
SUMMARY = 'Verifiable, contained agent work: an agent team in a folder, set up with the AI tool you already use.'
REPOSITORY = 'https://github.com/vaiev/wouf/blob/main/'
HEADING = re.compile(r'^(#{1,6}) (.+?)(?: +#+)?$')
LIST = re.compile(r'^( *)([-+*]|\d+\.) (.+)$')
# Old anchors of the guide, kept on the heading that took over (and so on that heading's page).
ALIASES = {'overview-what-wouf-is': ('what',), 'method': ('how',),
           'safety-sandbox-modes': ('where',), 'getting-started': ('quickstart',),
           'install-with-your-agent-cli': ('setup',), 'getting-started-first-steps': ('use',),
           'getting-started-tiers-which-model': ('yours',), 'overview-a-plain-folder': ('maintain',),
           'sources-license': ('license',), 'limits-landing-attestations': ('limits-change-receipts',),
           'method-fresh-review': ('method-fresh-independent-review',),
           'sources-fresh-review': ('sources-fresh-independent-review',)}
TECHNICAL = {'getting-started-agentsmd-and-adapters', 'getting-started-runners-which-cli-runs-the-bots',
             'getting-started-tiers-which-model', 'safety-network-and-egress'}


def error(file, line, message):
    raise ValueError(f'{file}:{line}: {message}')


def slug(text):
    plain = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', '-', re.sub(r'[`*_\[\].]', '', plain)).strip('-') or 'section'


def safe_url(url, file, line):
    decoded = unquote(url)
    if (not url or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in decoded)
            or '\\' in decoded or decoded.startswith('//')):
        error(file, line, 'unsafe or unsupported URL')
    try:
        parts = urlsplit(decoded)
    except ValueError:
        error(file, line, 'invalid URL')
    if parts.scheme and parts.scheme.lower() not in ('http', 'https', 'mailto'):
        error(file, line, 'unsafe URL scheme: ' + parts.scheme)
    if parts.scheme in ('http', 'https') and not parts.netloc:
        error(file, line, 'HTTP URL needs a host')
    return url


def link_end(text, start, file, line):
    depth, at = 1, start
    while at < len(text):
        if text[at] == '\\':
            at += 2
            continue
        depth += (text[at] == '(') - (text[at] == ')')
        if depth == 0:
            return at
        at += 1
    error(file, line, 'unclosed link destination')


def inline_code(text, at, file, line):
    fence = re.match(r'`+', text[at:])[0]
    end = text.find(fence, at + len(fence))
    if end == -1:
        error(file, line, 'unclosed inline code')
    return '<code>' + escape(text[at + len(fence):end]) + '</code>', end + len(fence)


def inline_link(text, at, file, line, resolve, in_link):
    end = text.find(']', at + 1)
    if end == -1 or text[end + 1:end + 2] not in ('(', '['):
        return '[', at + 1
    if in_link or text[end + 1] == '[':
        error(file, line, 'nested or reference links are unsupported')
    stop = link_end(text, end + 2, file, line)
    url = safe_url(text[end + 2:stop], file, line)
    if resolve:
        url = resolve(url, line)
    label = inline(text[at + 1:end], file, line, resolve, True)
    return f'<a href="{escape(url, quote=True)}">{label}</a>', stop + 1


def inline_angle(text, at, file, line, in_link):
    if re.match(r'<https?://', text[at:]):
        end = text.find('>', at)
        if end == -1 or in_link:
            error(file, line, 'invalid autolink')
        url = safe_url(text[at + 1:end], file, line)
        return f'<a href="{escape(url, quote=True)}">{escape(url)}</a>', end + 1
    if re.match(r'<(?:[A-Za-z/!?])', text[at:]):
        error(file, line, 'raw HTML is unsupported')
    return '&lt;', at + 1


def inline_emphasis(text, at, file, line, resolve, in_link):
    char = text[at]
    marker = char * (2 if text.startswith(char * 2, at) else 1)
    start = at + len(marker)
    if start == len(text) or text[start].isspace():
        return char, at + 1
    end = text.find(marker, start)
    if end == -1:
        error(file, line, 'unclosed emphasis')
    tag = 'strong' if len(marker) == 2 else 'em'
    content = inline(text[start:end], file, line, resolve, in_link)
    return f'<{tag}>' + content + f'</{tag}>', end + len(marker)


def inline_token(text, at, file, line, resolve, in_link):
    char = text[at]
    if char == '\\' and at + 1 < len(text) and text[at + 1] in string.punctuation:
        return escape(text[at + 1]), at + 2
    if char == '`':
        return inline_code(text, at, file, line)
    if text.startswith(('![', '~~'), at):
        error(file, line, 'unsupported image or strikethrough syntax')
    if char == '[':
        return inline_link(text, at, file, line, resolve, in_link)
    if char == '<':
        return inline_angle(text, at, file, line, in_link)
    if char in '*_' and not (char == '_' and at and text[at - 1].isalnum()):
        return inline_emphasis(text, at, file, line, resolve, in_link)
    return escape(char), at + 1


def inline(text, file, line, resolve=None, in_link=False):
    out, at = [], 0
    while at < len(text):
        fragment, at = inline_token(text, at, file, line, resolve, in_link)
        out.append(fragment)
    return ''.join(out)


class Block:
    def __init__(self, kind, line, text='', level=0, children=None):
        self.kind, self.line, self.text, self.level = kind, line, text, level
        self.children = children or []
        self.id = ''


def special(text):
    return bool(HEADING.match(text) or LIST.match(text) or text.startswith(('>', '```')))


def unsupported(text, file, line):
    if ('\t' in text or re.match(r' {4}\S', text) or text.startswith(('|', '~~~'))
            or re.fullmatch(r'\s*(?:[-*_]\s*){3,}|\s*=+\s*', text)
            or re.match(r'\s*\[[^]]+\]:', text) or re.match(r'[-+*] \[[ xX]\]', text)):
        error(file, line, 'unsupported Markdown block syntax')


def parse_fence(lines, at, file):
    number, text = lines[at]
    opening = re.fullmatch(r'(`{3,})([\w+-]*)\s*', text)
    if not opening:
        error(file, number, 'unsupported code fence')
    code, at = [], at + 1
    while at < len(lines) and lines[at][1] != opening[1]:
        code.append(lines[at][1])
        at += 1
    if at == len(lines):
        error(file, number, 'unclosed code fence')
    return Block('code', number, '\n'.join(code) + ('\n' if code else '')), at + 1


def parse_quote(lines, at, file):
    number, quoted = lines[at][0], []
    while at < len(lines) and lines[at][1].startswith('>'):
        n, value = lines[at]
        quoted.append((n, value[1:].removeprefix(' ')))
        at += 1
    return Block('quote', number, children=parse_blocks(quoted, file)), at


def paragraph_line(lines, at, file):
    number, value = lines[at]
    if at + 1 < len(lines):
        following = lines[at + 1][1]
        if re.fullmatch(r'(?:=+|-+)\s*', following):
            error(file, number, 'setext headings are unsupported; use # headings')
        if re.fullmatch(r'\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?', following):
            error(file, number, 'tables are unsupported')
    unsupported(value, file, number)
    if value.endswith(('  ', '\\')):
        error(file, number, 'hard line breaks are unsupported')
    # Validate each source line separately to keep precise diagnostics.
    inline(value, file, number)
    return value


def parse_paragraph(lines, at, file):
    number, paragraph = lines[at][0], []
    while at < len(lines) and lines[at][1].strip() and not special(lines[at][1]):
        paragraph.append(paragraph_line(lines, at, file))
        at += 1
    return Block('paragraph', number, '\n'.join(paragraph)), at


def parse_blocks(lines, file):
    blocks, at = [], 0
    while at < len(lines):
        number, text = lines[at]
        if not text.strip():
            at += 1
            continue
        unsupported(text, file, number)
        heading = HEADING.match(text)
        if heading:
            block = Block('heading', number, heading[2], len(heading[1]))
            at += 1
        elif text.startswith('```'):
            block, at = parse_fence(lines, at, file)
        elif text.startswith('>'):
            block, at = parse_quote(lines, at, file)
        elif LIST.match(text):
            block, at = parse_list(lines, at, file)
        else:
            block, at = parse_paragraph(lines, at, file)
        blocks.append(block)
    return blocks


def parse_list(lines, at, file):
    first = LIST.match(lines[at][1])
    indent, ordered = len(first[1]), first[2].endswith('.')
    block = Block('ol' if ordered else 'ul', lines[at][0], first[2][:-1] if ordered else '')
    while at < len(lines):
        match = LIST.match(lines[at][1])
        if not match or len(match[1]) != indent or match[2].endswith('.') != ordered:
            break
        n, _ = lines[at]
        if re.match(r'\[[ xX]\] ', match[3]):
            error(file, n, 'task lists are unsupported')
        item = [(n, match[3])]
        width, at = len(match[1]) + len(match[2]) + 1, at + 1
        while at < len(lines):
            number, value = lines[at]
            if not value.strip():
                if at + 1 < len(lines) and lines[at + 1][1].startswith(' ' * width):
                    item.append((number, ''))
                    at += 1
                    continue
                break
            if not value.startswith(' ' * width):
                break
            item.append((number, value[width:]))
            at += 1
        block.children.append(Block('li', n, children=parse_blocks(item, file)))
    return block, at


def walk(blocks):
    for block in blocks:
        yield block
        yield from walk(block.children)


def render_blocks(blocks, file, resolve=None, demote=0):
    out = []
    for block in blocks:
        kind, text = block.kind, block.text
        if kind == 'heading':
            level = block.level + demote
            if level > 6:
                error(file, block.line, 'heading is too deep for the combined guide')
            out.append(f'<h{level} id="{block.id}">' + inline(text, file, block.line, resolve) + f'</h{level}>')
        elif kind == 'paragraph':
            content = '\n'.join(inline(t, file, block.line + i, resolve) for i, t in enumerate(text.split('\n')))
            out.append('<p>' + content + '</p>')
        elif kind == 'code':
            out.append('<pre><code>' + escape(text) + '</code></pre>')
        else:
            tag = 'blockquote' if kind == 'quote' else kind
            attr = f' start="{int(text)}"' if kind == 'ol' and text != '1' else ''
            out.append(f'<{tag}{attr}>' + render_blocks(block.children, file, resolve, demote) + f'</{tag}>')
    return '\n'.join(out)


def unique_id(base, counts, used):
    while True:
        counts[base] += 1
        candidate = base + (f'-{counts[base]}' if counts[base] > 1 else '')
        if candidate not in used:
            used.add(candidate)
            return candidate


def assign_ids(blocks, prefix=''):
    counts, html_counts, anchors = Counter(), Counter(), {}
    local_ids, html_ids = set(), {'doc', 'top', 'end', 'setup-line', 'copy-status'}
    for block in walk(blocks):
        if block.kind != 'heading':
            continue
        base = slug(block.text)
        local = unique_id(base, counts, local_ids)
        desired = prefix if prefix and block.level == 1 else (prefix + '-' if prefix else '') + local
        block.id = unique_id(desired, html_counts, html_ids)
        anchors[local] = block.id
    return anchors


def render_markdown(text, filename='fixture.md'):
    blocks = parse_blocks(list(enumerate(text.splitlines(), 1)), filename)
    assign_ids(blocks)
    return render_blocks(blocks, filename)


class Document:
    def __init__(self, root, name):
        self.name = name
        self.raw = (root / name).read_text(encoding='utf-8')
        self.blocks = parse_blocks(list(enumerate(self.raw.splitlines(), 1)), name)
        headings = [b for b in walk(self.blocks) if b.kind == 'heading']
        if not self.blocks or self.blocks[0].kind != 'heading' or self.blocks[0].level != 1:
            error(name, 1, 'source must start with one level-one heading')
        if sum(h.level == 1 for h in headings) != 1:
            error(name, next(h.line for h in headings[1:] if h.level == 1), 'source must have exactly one level-one heading')
        self.title = self.blocks[0].text
        self.combined = name.startswith('docs/guide/') and Path(name).name in PARTS
        self.anchors = assign_ids(self.blocks, slug(Path(name).stem) if self.combined else '')


def source_target(root, source, parts, line):
    if not parts.path:
        path = root / source.name
    elif parts.path.startswith('/'):
        path = root / unquote(parts.path).lstrip('/')
    else:
        path = root / Path(source.name).parent / unquote(parts.path)
    try:
        return path, path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        error(source.name, line, 'relative link escapes repository')


def resolve_link(root, documents, source, url, line):
    safe_url(url, source.name, line)
    parts = urlsplit(url)
    if parts.scheme:
        return url
    path, name = source_target(root, source, parts, line)
    if name in documents:
        target = documents[name]
        fragment = unquote(parts.fragment)
        if fragment and fragment not in target.anchors:
            error(source.name, line, 'unknown source fragment: ' + url)
        return DESTINATIONS[name] + ('?' + parts.query if parts.query else '') + ('#' + target.anchors[fragment] if fragment else '')
    if name == 'docs/guide/examples.md':
        if parts.fragment:
            error(source.name, line, 'examples fragments are owned by the examples page; link its stable URL')
        return 'examples.html'
    if not path.is_file():
        error(source.name, line, 'relative source target is missing: ' + url)
    site = name.removeprefix('site/')
    dest = site if name.startswith('site/') else REPOSITORY + quote(name, safe='/')
    return dest + ('?' + parts.query if parts.query else '') + ('#' + parts.fragment if parts.fragment else '')


def page_shell(root, name, title, description, content):
    home = (root / 'site/index.html').read_text(encoding='utf-8')
    prefix = home.split('<main ', 1)[0]
    prefix = re.sub(r'<title>.*?</title>', '<title>' + escape(title) + '</title>', prefix)
    prefix = re.sub(r'(<meta (?:name="(?:description|twitter:description)"|property="og:description") content=")[^"]*',
                    lambda m: m[1] + escape(description, quote=True), prefix)
    prefix = re.sub(r'(<meta (?:name="twitter:title"|property="og:title") content=")[^"]*',
                    lambda m: m[1] + escape(title, quote=True), prefix)
    prefix = prefix.replace('https://wouf.dev/"', 'https://wouf.dev/' + name + '"')
    prefix = prefix.replace('<body data-page="home">', '<body>')
    # the home page's own sheet and script stay on the home page
    prefix = prefix.replace('<link rel="stylesheet" href="css/home.css">\n', '').replace('<script src="js/home.js" defer></script>\n', '')
    prefix = prefix.replace('href="#top">Skip', 'href="#doc">Skip')
    prefix = prefix.replace(' aria-current="page"', '')
    # every page of the guide's navigation is in the Docs section of the site
    prefix = prefix.replace('href="docs.html">Docs', 'href="docs.html" aria-current="page">Docs')
    prefix = prefix.replace('<link rel="expect"', '<link rel="stylesheet" href="css/docs.css">\n<link rel="expect"')
    prefix = prefix.replace('</head>', '<script src="js/docs.js" defer></script>\n</head>')
    footer = '<footer class="site-foot">' + home.split('<footer class="site-foot">', 1)[1]
    if name == 'docs.html':
        footer = footer.replace('<a href="docs.html">Docs</a>', '<a href="index.html">Home</a>')
    else:
        footer = footer.replace('<a href="docs.html">Docs</a>', '<a href="index.html">Home</a><a href="docs.html">Docs</a>')
    return prefix + '<main class="page site wide" id="top">\n' + content + '\n  ' + footer


def fork():
    return ('<div class="docs-fork" aria-label="Choose your path">'
            '<a class="btn btn-filled press" href="docs-getting-started.html">Just get started</a>'
            '<a class="btn btn-tonal press" href="docs-method.html">Understand and adapt</a></div>')


def glossary():
    return ('<p class="docs-note">A <dfn>sandbox</dfn> is a separate workspace that limits what a bot can access. '
            'Host mode has no sandbox. <dfn>Headless</dfn> means the bot runs the assistant without an interactive chat window.</p>')


def privacy():
    # F19: bounded explanatory copy, matching the qualified data-flow claims in in/CLAIMS.md.
    return ('<section class="docs-privacy" aria-labelledby="privacy-data">'
            '<h2 id="privacy-data">Privacy and where your data goes</h2>'
            '<p>You choose where the team and model run. WOUF does not require its own cloud or server.</p>'
            '<ul><li><strong>Cloud model:</strong> the agent CLI sends the content it uses to its model provider. '
            'An allowed network destination can receive data.</li>'
            '<li><strong>Compatible local model:</strong> the CLI sends content to the model server you configure. '
            'Verify model support, authentication, tool use and network reachability in your chosen environment. '
            'Other configured services, including Git hosting and external engines, may still receive data.</li></ul>'
            '<p>Docker, Podman and bubblewrap stage inputs and a repository copy into a separate workspace. '
            'Host mode runs under your user permissions without a sandbox. Choose what inputs, keys and connectors to provide.</p>'
            '<p><a href="#safety-network-and-egress">Read the network settings and their limits</a>; '
            '<a href="docs-limits.html">read the limits before using real data</a>.</p></section>')


def compatibility_anchors(doc):
    """Keep aliases in their guide part if a source heading is renamed."""
    ids = {b.id for b in walk(doc.blocks) if b.kind == 'heading'}
    root = doc.blocks[0].id
    anchors = {}
    for target, aliases in ALIASES.items():
        if target == root or target.startswith(root + '-'):
            closest = target if target in ids else root
            anchors.setdefault(closest, []).extend(aliases)
    return anchors


def page_head(doc, block, resolve, anchors, group, lead, markdown):
    """A page's top: its group, its heading, one plain sentence, and the Markdown copy for AI tools."""
    heading = render_blocks([block], doc.name, resolve)
    aliases = ''.join(f'<span class="docs-anchor" id="{alias}"></span>' for alias in anchors.get(block.id, ()))
    return ('<p class="docs-crumb">' + escape(group) + '</p>\n' + heading.replace('>', '>' + aliases, 1) + '\n'
            '<p class="docs-lead">' + escape(lead) + '</p>\n'
            '<div class="docs-tools"><button class="btn btn-tonal press" type="button" data-copy-md="' + markdown + '" hidden>'
            'Copy page as Markdown</button><a class="btn btn-text press" href="' + markdown + '">View as Markdown</a>'
            '<p id="md-status" role="status" aria-live="polite"></p></div>')


def decorate(doc, root, documents, group, lead):
    resolve = lambda url, line: resolve_link(root, documents, doc, url, line)
    anchors = compatibility_anchors(doc)
    out, details, setup_quote = [], False, False
    for block in doc.blocks:
        if block.kind == 'heading' and block.level == 1:
            out.append(page_head(doc, block, resolve, anchors, group, lead, markdown_name(DESTINATIONS[doc.name])))
        elif block.kind == 'heading':
            if details:
                out.append('</details>')
                details = False
            heading = render_blocks([block], doc.name, resolve)
            aliases = ''.join(f'<span class="docs-anchor" id="{alias}"></span>' for alias in anchors.get(block.id, ()))
            heading = heading.replace('>', '>' + aliases, 1)
            if block.id == 'overview-a-plain-folder':
                # The fork follows all paragraphs in "What WOUF is".
                out.append(fork())
            out.append(heading)
            if block.id in TECHNICAL:
                out.append('<details class="docs-details"><summary>Technical details</summary>')
                details = True
            if block.id == 'install-with-your-agent-cli':
                setup_quote = True
                # Share the redesigned site's existing terminal help, without another copy.
                home = (root / 'site/index.html').read_text(encoding='utf-8')
                help_block = re.search(r'<details class="terminal-help">.*?</details>', home, re.S)
                if help_block:
                    out.append(help_block[0])
        elif setup_quote and block.kind == 'quote':
            content = render_blocks(block.children, doc.name, resolve)
            out.append('<div class="docs-setup"><div class="copyline lens"><div id="setup-line">' + content + '</div>'
                       '<button class="btn btn-filled press" type="button" data-copy="#setup-line">Copy the setup sentence</button>'
                       '</div><p>The assistant sets up the team in this folder, asks for your choices, then runs its checks.</p>'
                       '<p id="copy-status" role="status" aria-live="polite"></p></div>')
            setup_quote = False
        else:
            out.append(render_blocks([block], doc.name, resolve))
        if block.kind == 'heading' and block.id == 'overview':
            out.append(glossary())
    if details:
        out.append('</details>')
    html = '\n'.join(out)
    if doc.name.endswith('/safety.md'):
        html += '\n' + privacy()
    return html


def markdown_name(page):
    return page[:-len('.html')] + '.md'


def pages_nav(current):
    """The guide's pages in their groups; the same list on every page, with the page it is on marked."""
    entries = {}
    for _, page, label, _, group, _ in PAGES:
        entries.setdefault(group, []).append((page, label))
    for group, page, label, at in EXTRA:
        entries[group].insert(len(entries[group]) if at is None else at, (page, label))
    here = next((label for links in entries.values() for page, label in links if page == current), 'Guide')
    groups = []
    for group, links in entries.items():
        anchors = ''.join('<a href="' + page + '"' + (' aria-current="page"' if page == current else '') + '>' +
                          escape(label) + '</a>' for page, label in links)
        groups.append('<div class="docs-nav-group"><p class="docs-group">' + escape(group) + '</p>' + anchors + '</div>')
    return ('<details class="docs-menu" open><summary><span class="docs-menu-label">Guide</span>' + escape(here) +
            '</summary><nav class="docs-pages" aria-label="Guide pages">' + '\n'.join(groups) + '</nav></details>')


def section_nav(doc, extra=''):
    """"On this page": the page's second-level headings, the ones js/site.js follows while you read."""
    links = [b for b in doc.blocks if b.kind == 'heading' and b.level == 2]
    anchors = ''.join(f'<a href="#{b.id}">' + inline(b.text, doc.name, b.line) + '</a>' for b in links) + extra
    if not anchors:
        return ''
    return '<nav class="docs-nav" aria-label="On this page"><p class="docs-group">On this page</p>' + anchors + '</nav>'


def neighbours(current):
    order = [page[1:3] for page in PAGES]
    at = next((i for i, (page, _) in enumerate(order) if page == current), None)
    if at is None:
        return ''
    before = ('<a class="docs-prev" href="%s"><span>Previous</span>%s</a>' % (order[at - 1][0], escape(order[at - 1][1]))
              if at else '<span></span>')
    after = ('<a class="docs-next" href="%s"><span>Next</span>%s</a>' % (order[at + 1][0], escape(order[at + 1][1]))
             if at + 1 < len(order) else '<span></span>')
    return '\n<nav class="docs-neighbours" aria-label="Previous and next page">' + before + after + '</nav>'


def moved(documents):
    """For docs.html, once the whole guide: which page holds an id now. A part's ids start with the part's own id, so
    the map names each part once, and each old alias that lives on another page."""
    parts, ids = {}, {}
    for source, page, *_ in PAGES[1:]:
        doc = documents['docs/guide/' + source]
        parts[doc.blocks[0].id] = page
        for aliases in compatibility_anchors(doc).values():
            ids.update((alias, page) for alias in aliases)
    ids['privacy-data'] = DESTINATIONS['docs/guide/safety.md']
    return ';'.join(f'{k}={v}' for k, v in sorted(parts.items())), ';'.join(f'{k}={v}' for k, v in sorted(ids.items()))


def layout(page, article, toc, extra=''):
    return ('<div class="docs docs-generated docs-paged"' + extra + '>' + pages_nav(page) + toc +
            '<article class="prose" id="doc" tabindex="-1">\n' + article + neighbours(page) + '\n</article></div>')


def guide_page(root, documents, entry):
    source, page, _, _, group, lead = entry
    doc = documents['docs/guide/' + source]
    extra = ''
    if page == 'docs.html':
        parts, ids = moved(documents)
        extra = ' data-moved-parts="' + escape(parts, quote=True) + '" data-moved-ids="' + escape(ids, quote=True) + '"'
    toc = section_nav(doc, '<a href="#privacy-data">Privacy and where your data goes</a>' if source == 'safety.md' else '')
    return layout(page, decorate(doc, root, documents, group, lead), toc, extra)


def other_page(root, documents, page):
    name, _, group, lead = OTHER[page]
    doc = documents[name]
    resolve = lambda url, line: resolve_link(root, documents, doc, url, line)
    head = page_head(doc, doc.blocks[0], resolve, {}, group, lead, markdown_name(page))
    return layout(page, head + '\n' + render_blocks(doc.blocks[1:], name, resolve), section_nav(doc))


def markdown_link(root, documents, source, url, line):
    """A relative link of a source, as an absolute one: a Markdown copy is read away from the repository."""
    parts = urlsplit(url)
    if parts.scheme:
        return url
    path, name = source_target(root, source, parts, line)
    if not parts.path:
        return url
    if name in documents:
        # the copy keeps the source's headings, so a fragment of the source still names one of them
        return SITE_URL + markdown_name(DESTINATIONS[name]) + ('#' + parts.fragment if parts.fragment else '')
    if name == 'docs/guide/examples.md':
        return SITE_URL + 'examples.html'
    if name.startswith('site/'):
        return SITE_URL + name[len('site/'):] + ('#' + parts.fragment if parts.fragment else '')
    return REPOSITORY + quote(name, safe='/') + ('#' + parts.fragment if parts.fragment else '')


def markdown_copy(root, documents, doc):
    """The source as it is, with its relative links made absolute; code spans and fences are left alone."""
    out, fence = [], None
    for number, line in enumerate(doc.raw.splitlines(), 1):
        opening = re.match(r'\s*(`{3,})', line)
        if opening and (fence is None or line.strip() == fence):
            fence = None if fence else opening[1]
            out.append(line)
            continue
        if fence:
            out.append(line)
            continue
        text, at = [], 0
        while at < len(line):
            if line[at] == '`':
                run = re.match(r'`+', line[at:])[0]
                end = line.find(run, at + len(run))
                end = len(line) if end == -1 else end + len(run)
                text.append(line[at:end])
                at = end
            elif line.startswith('](', at):
                stop = link_end(line, at + 2, doc.name, number)
                text.append('](' + markdown_link(root, documents, doc, line[at + 2:stop], number) + ')')
                at = stop + 1
            else:
                text.append(line[at])
                at += 1
        out.append(''.join(text))
    return '\n'.join(out) + '\n'


def llms(copies):
    """llms.txt: the guide's pages as Markdown, for AI tools. llms-full.txt: the guide in one file, without Sources."""
    index = ['# WOUF', '', '> ' + SUMMARY, '']
    for group in dict.fromkeys(page[4] for page in PAGES):
        index += ['## ' + group, '']
        index += [f'- [{label}]({SITE_URL}{markdown_name(page)}): {lead}' for _, page, label, _, g, lead in PAGES if g == group]
        index += [f'- [{OTHER[page][1]}]({SITE_URL}{markdown_name(page)}): {OTHER[page][3]}' for page in OTHER if OTHER[page][2] == group]
        index.append('')
    index += ['## Optional', '', f'- [The guide in one file]({SITE_URL}llms-full.txt): every page above except Sources, the changelog and Contribute.',
              f'- [Source repository]({REPOSITORY.rsplit("/blob/", 1)[0]})', '']
    full = '\n'.join(copies[markdown_name(page)] for source, page, *_ in PAGES if source != 'SOURCES.md')
    return '\n'.join(index), full


def outputs(root):
    directory = root / 'docs/guide'
    unexpected = sorted(p.name for p in directory.iterdir() if p.is_file() and p.name not in GUIDES)
    if unexpected:
        error('docs/guide', 1, 'unexpected guide filename: ' + ', '.join(unexpected))
    for filename in sorted(GUIDES):
        if not (directory / filename).is_file():
            error('docs/guide/' + filename, 1, 'required guide source is missing')
    documents = {name: Document(root, name) for name in DESTINATIONS}
    contents, meta = {}, {}
    for entry in PAGES:
        contents[entry[1]] = guide_page(root, documents, entry)
        meta[entry[1]] = (entry[3], entry[5])
    for page, (_, title, _, lead) in OTHER.items():
        contents[page] = other_page(root, documents, page)
        meta[page] = (title, lead)
    result, copies = {}, {}
    for name, content in contents.items():
        source = next(d for d in documents.values() if DESTINATIONS[d.name] == name)
        digest = hashlib.sha256((source.name + '\0' + source.raw).encode()).hexdigest()
        title, lead = meta[name]
        html = page_shell(root, name, 'WOUF: ' + title, lead,
                          f'<!-- Generated by scripts/build_site_docs.py; source SHA-256 {digest}. -->\n' + content)
        result[name] = html.encode('utf-8')
        copies[markdown_name(name)] = markdown_copy(root, documents, source)
    index, full = llms(copies)
    for name, text in {**copies, 'llms.txt': index, 'llms-full.txt': full}.items():
        result[name] = text.encode('utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='compare all outputs without writing')
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1], help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        generated = outputs(args.root)
        stale = []
        for name, data in generated.items():
            path = args.root / 'site' / name
            if args.check:
                if not path.is_file() or path.read_bytes() != data:
                    stale.append('site/' + name)
            else:
                path.write_bytes(data)
        if stale:
            print('Stale generated docs: ' + ', '.join(stale) + '. Run python3 scripts/build_site_docs.py', file=sys.stderr)
            return 1
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
