"""Offline receipt verification against real Git objects."""
import base64
import copy
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from tests.test_receipt import sample, sample_v2, keypair, public, receipt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TEAM = ROOT / '.agents/bin/team'
intoto = importlib.import_module('teamlib.intoto')
V2_LINE = ("; gate green (network none); 1 bot approval(s) on H; authority (lead's record): unknown; "
           'writer claude/anthropic/default; reviewer codex/openai/default (configured, not observed); '
           '0 host-box run(s)')
BOTH = 'namespaces="wouf-receipt-v1,wouf-receipt-v2"'
MARK = 'Zq7marker-keyid'  # a keyid no line may print


def setUpModule():
    isolate_wouf_env(secret_store=True)


class Fixture(unittest.TestCase):
    """A repository of two commits and a signed attestation of the second; tests/test_verify_tree.py builds on it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.repo = self.dir / 'repo'
        self.repo.mkdir()
        (self.dir / 'team').mkdir()
        (self.dir / 'team' / 'config.ini').write_text('[team]\nname = test\n')
        self.git('init', '-q')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.com')
        (self.repo / 'a').write_text('base')
        self.git('add', 'a')
        self.git('commit', '-qm', 'base')
        self.base = self.git('rev-parse', 'HEAD')
        (self.repo / 'a').write_text('change')
        self.git('commit', '-qam', 'change')
        self.head = self.git('rev-parse', 'HEAD')
        self.tree = self.git('rev-parse', 'HEAD^{tree}')
        self.key = keypair(self.dir / 'key')
        self.signers = self.dir / 'signers'
        self.signers.write_text('werkstatt ' + public(self.key) + '\n')
        self.body = sample()
        c = self.body['change']
        c.update(base=self.base, landed_parent=self.base, reviewed=self.head, landed=self.head, tree=self.tree, files=1, merge='fast-forward')
        self.body['gate'].update(head=self.head, base=self.base)
        self.body['reviews']['rounds'][0].update(head=self.head, approve_sha=self.head[:12])
        self.file = self.dir / 'receipt.json'
        self.write()

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], text=True).strip()

    def write(self):
        sig = receipt.sign(self.body, str(self.key))
        self.file.write_bytes(receipt.stored(self.body, sig))

    def verify(self, *args):
        return subprocess.run([sys.executable, str(TEAM), 'verify', *map(str, args), '--repo', str(self.repo), '--signers', str(self.signers)], capture_output=True, text=True, env={**os.environ, 'WOUF_TEAM_DIR': str(self.dir / 'team')})

    def fingerprint(self, key=None):
        out = subprocess.check_output(['ssh-keygen', '-l', '-f', str(key or self.key) + '.pub'], text=True)
        return out.split()[1]

    def absent(self, landed=None):
        """The record names a reviewed commit this clone lacks (a squash); with landed, a landed one it lacks too."""
        self.body['change'].update(reviewed='a' * 40, merge='squash', **({'landed': landed} if landed else {}))
        self.body['gate']['head'] = 'a' * 40
        self.body['reviews']['rounds'][0].update(head='a' * 40, approve_sha='a' * 7)
        self.write()

    def logged_git(self):
        """A PATH folder whose git writes each subcommand to a file: (folder, file)."""
        tools = self.dir / 'tools'
        tools.mkdir()
        for name in ('ssh-keygen', 'python3'):
            (tools / name).symlink_to(shutil.which(name))
        calls = self.dir / 'git-calls'
        wrapper = tools / 'git'
        wrapper.write_text('#!' + str(tools / 'python3') + '\n' +
                           'import os, sys\n' +
                           'with open(' + repr(str(calls)) + ', \"a\") as f: f.write(sys.argv[3] + \"\\n\")\n' +
                           'os.execv(' + repr(shutil.which('git')) + ', [' + repr(shutil.which('git')) + '] + sys.argv[1:])\n')
        wrapper.chmod(0o755)
        return tools, calls


class RecordLineTest(unittest.TestCase):
    """What the final line says of the record (REL022 T-K), on a body that passed every check. A v2 body reaches
    verify only inside a DSSE envelope (T-L), so the line is built here from the state verify holds at its end."""

    verify = importlib.import_module('teamlib.verify')

    def final(self, body, **state):
        receipt.check_receipt(body)
        count = sum(x['counts'] for x in body['reviews']['rounds'])
        held = {'body': body, 'count': count, 'skipped': [], 'named': None, 'fingerprint': 'SHA256:' + 'A' * 43,
                'opt': types.SimpleNamespace(key=None), **state}
        status, subject, detail, code = self.verify.outcome(held)
        self.assertNotIn('independent', detail)
        return status, detail, code

    def hosted(self):
        """sample_v2() with its counting review on the host, and a scout whose box no record holds."""
        body = sample_v2()
        body['runs'][1].update(box='host')
        body['runs'][1]['egress']['mode'] = 'host'
        body['runs'].append({**body['runs'][0], 'run': 'T-0135.scout', 'role': 'scout', 'bot': 'scout',
                             'runner': 'local', 'cli': 'llama', 'vendor': 'unknown', 'model': 'unknown',
                             'box': 'unknown', 'tokens': 'unknown'})
        body['usage']['unknown_runs'] = 2
        body['independence'] = receipt.independence_of(body['runs'], body['reviews']['rounds'])
        return body

    def test_a_v1_record_has_bot_approvals_and_no_authority(self):
        status, detail, code = self.final(sample())
        self.assertEqual((status, code), ('verified', 0))
        self.assertTrue(detail.endswith('; gate green (network none); 1 bot approval(s) on H (openai); '
                                        'authority unknown'), detail)

    def test_a_v2_record_names_authority_tools_and_host_runs(self):
        status, detail, code = self.final(sample_v2())
        self.assertEqual((status, code), ('verified', 0))
        self.assertTrue(detail.endswith(
            "; gate green (network none); 1 bot approval(s) on H; authority (lead's record): unknown; "
            'writer claude/anthropic/default; reviewer codex/openai/default (configured, not observed); '
            '0 host-box run(s)'), detail)

    def test_the_authority_is_the_leads_record_standing_yes_or_unknown(self):
        head = sample_v2()['change']['reviewed']
        none = sample_v2()['authority']
        for found, words in (({**none, 'kind': 'standing', 'decision': 'D-12', 'decision_sha256': 'ab' * 32,
                               'head': head}, "authority (lead's record): standing D-12; "),
                             ({**none, 'kind': 'yes', 'by': 'owner', 'head': head},
                              "authority (lead's record): yes by owner; "),
                             (none, "authority (lead's record): unknown; ")):
            body = sample_v2()
            body['authority'] = found
            self.assertIn(words, self.final(body)[1])

    def test_host_runs_and_runs_without_a_box_are_counted_apart(self):
        detail = self.final(self.hosted())[1]
        self.assertTrue(detail.endswith('; writer claude/anthropic/default; reviewer '
                                        'codex/openai/default (configured, not observed); 1 host-box run(s), '
                                        '1 run(s) with no box recorded'), detail)

    def test_a_run_that_only_reads_is_never_named_writer(self):
        # From review A, round 1: with no writing run in the record, the line says so and names no scout's tool.
        body = self.hosted()
        del body['runs'][0]
        body['usage'].update(known_runs=0, tokens=0)
        body['independence'] = receipt.independence_of(body['runs'], body['reviews']['rounds'])
        self.assertEqual(set(body['independence'].values()), {'unknown'})
        detail = self.final(body)[1]
        self.assertIn('; writer none; reviewer codex/openai/default (configured, not observed); ', detail)
        self.assertNotIn('local/unknown/unknown', detail)

    def test_a_run_that_may_have_written_is_named_apart_and_never_writer(self):
        # From review F, round 3: beside a writer, a run of a writer's role whose commits is unknown is compared
        # (DECISIONS 22). The line names it as what the record holds: it may have written, and is no writer.
        body = sample_v2()
        review = body['runs'][1]
        body['runs'].append({**body['runs'][0], 'run': 'T-0135.fix', 'role': 'bugfixer', 'bot': 'bugfixer',
                             'commits': 'unknown', **{k: review[k] for k in ('runner', 'cli', 'vendor')}})
        body['usage'].update(tokens=200, known_runs=2)
        body['independence'] = receipt.independence_of(body['runs'], body['reviews']['rounds'])
        self.assertIs(body['independence']['same_runner'], True)
        detail = self.final(body)[1]
        self.assertIn('; writer claude/anthropic/default; may have written codex/openai/default; '
                      'reviewer codex/openai/default (configured, not observed); ', detail)
        self.assertNotIn('may have written', self.final(sample_v2())[1])

    def test_without_a_run_shown_to_commit_the_line_names_no_writer(self):
        # DECISIONS 22 (reviews C and D, round 2): `team run scout T-9` is role worker by its run id. The line
        # names a writer only where the run's record shows it could commit.
        for commits in (False, 'unknown'):
            with self.subTest(commits=commits):
                body = sample_v2()
                body['runs'][0].update(bot='scout', commits=commits)
                body['independence'] = receipt.independence_of(body['runs'], body['reviews']['rounds'])
                self.assertEqual(set(body['independence'].values()), {'unknown'})
                detail = self.final(body)[1]
                self.assertIn('; writer none; reviewer codex/openai/default (configured, not observed); ', detail)
                self.assertNotIn('claude/anthropic', detail)
                self.assertNotIn('may have written', detail)

    def test_the_reviewers_are_the_runs_of_the_rounds_that_count(self):
        body = sample_v2()
        body['reviews'].update(required=0, approved=0)
        body['reviews']['rounds'][0].update(counts=False)
        body['independence'] = receipt.independence_of(body['runs'], body['reviews']['rounds'])
        self.assertIn('0 bot approval(s) on H; ', self.final(body)[1])
        self.assertIn('; reviewer none (configured, not observed); ', self.final(body)[1])

    def test_a_tree_match_carries_the_same_record(self):
        commit = 'c' * 40
        named = {'tree': (commit, ''), 'named': commit, 'opt': types.SimpleNamespace(key='SHA256:' + 'A' * 43)}
        status, detail, code = self.final(sample_v2(), **named)
        self.assertEqual((status, code), ('verified-tree', 0))
        self.assertIn("1 bot approval(s) on H; authority (lead's record): unknown; writer ", detail)
        status, detail, code = self.final(sample(), **named)
        self.assertTrue(detail.endswith('1 bot approval(s) on H (openai); authority unknown'), detail)
        status, detail, code = self.final(sample_v2(), **{**named, 'named': None})
        self.assertEqual((status, code), ('partial', 3))
        self.assertNotIn('authority', detail)


@unittest.skipUnless(shutil.which('ssh-keygen') and shutil.which('git'), 'needs git and ssh-keygen')
class VerifyTest(Fixture):
    def test_complete_and_partial(self):
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('verified ', done.stdout)
        self.assertIn('SHA256:', done.stdout.splitlines()[-1])
        # REL022 T-K: an approval is a bot's, and a v1 record holds no authority.
        self.assertTrue(done.stdout.splitlines()[-1].endswith(
            '; gate green (network none); 1 bot approval(s) on H (openai); authority unknown'), done.stdout)
        self.assertNotIn('independent', done.stdout)
        self.assertEqual(self.verify(self.file).returncode, 3)

    def test_bad_signature_and_wrong_subject(self):
        data = self.file.read_bytes().replace(b'"repo":"wouf"', b'"repo":"wouh"')
        self.file.write_bytes(data)
        self.assert_failure('signature')
        self.write()
        self.assert_failure('subject', self.base)

    def raw_write(self):
        sig = subprocess.run(['ssh-keygen', '-Y', 'sign', '-q', '-f', str(self.key), '-n', 'wouf-receipt-v1'], input=receipt.canonical(self.body), capture_output=True, check=True).stdout.decode()
        self.file.write_bytes(receipt.canonical({'receipt': self.body, 'sig': sig}) + b'\n')

    def assert_failure(self, check, commit=None, *args):
        done = self.verify(self.file, '--commit', commit or self.head, *args)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        details = {'signature': 'untrusted or invalid signature', 'subject': 'commit binding',
                   'landed': 'tree and parent', 'reviewed': 'tree, base and files',
                   'form': 'invalid attestation', 'reviews': 'approval consistency',
                   'flags': 'flag consistency', 'brief': 'brief hash'}
        self.assertIn('FAIL ' + check + ': ' + details[check], done.stdout.splitlines())

    def test_inconsistent_records_fail(self):
        import copy
        original = copy.deepcopy(self.body)
        cases = [
            ('landed tree', 'landed', lambda b: b['change'].update(tree='a' * 40)),
            ('landed parent and gate base against real parent', 'landed', lambda b: (b['change'].update(merge='squash', base=self.head, landed_parent=self.head), b['gate'].update(base=self.head))),
            ('reviewed tree', 'reviewed', lambda b: (b['change'].update(merge='squash', reviewed=self.base), b['gate'].update(head=self.base), b['reviews']['rounds'][0].update(head=self.base, approve_sha=self.base[:12]))),
            ('red gate', 'form', lambda b: b['gate'].update(state='red')),
            ('gate base differs from change base', 'form', lambda b: b['gate'].update(base=self.head)),
            ('approval on another real head', 'form', lambda b: b['reviews']['rounds'][0].update(head=self.base, approve_sha=self.base[:12])),
            ('forged counts', 'form', lambda b: b['reviews']['rounds'][0].update(approve_sha='a' * 7)),
            ('too few approvals', 'reviews', lambda b: b['reviews'].update(required=2)),
            ('sovereign public host', 'flags', lambda b: (b['flags'].update(sovereign=True), [r['egress'].update(mode='proxy', log='ab' * 32) for r in b['runs']])),
            ('sovereign bridge gate', 'flags', lambda b: (b['flags'].update(sovereign=True), b['gate'].update(network='bridge'), [r['egress'].update(mode='proxy', log='ab' * 32, hosts=[]) for r in b['runs']])),
        ]
        for name, check, mutate in cases:
            with self.subTest(case=name):
                self.body = copy.deepcopy(original)
                mutate(self.body)
                self.raw_write()
                self.assert_failure(check)

    def test_secret_refused_without_disclosure(self):
        secret = 'AKIA' + 'IOSFODNN7EXAMPL0'
        self.body['repo'] = secret
        self.raw_write()
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 1)
        self.assertIn('FAIL secrets: invalid attestation', done.stdout.splitlines())
        self.assertNotIn(secret, done.stdout + done.stderr)

    def test_missing_objects_and_brief(self):
        self.absent()
        squash = self.verify(self.file, '--commit', self.head)  # case A: L here, H not
        self.assertEqual(squash.returncode, 0, squash.stdout + squash.stderr)
        self.assertRegex(squash.stdout.splitlines()[-1], r'^verified .*H not in this clone')
        self.absent(landed='b' * 40)
        unpinned = self.verify(self.file)  # case B: L not here, HEAD has the signed tree, no key named
        self.assertEqual(unpinned.returncode, 3, unpinned.stdout)
        self.assertIn('key not pinned', unpinned.stdout.splitlines()[-1])
        by_tree = self.verify(self.file, '--key', self.fingerprint(), '--commit', self.head)  # key and commit named
        self.assertEqual(by_tree.returncode, 0, by_tree.stdout + by_tree.stderr)
        self.assertTrue(by_tree.stdout.splitlines()[-1].startswith('verified-tree ' + self.head), by_tree.stdout)
        self.assertEqual(self.verify(self.file, '--commit', 'b' * 40).returncode, 3)  # the named L has no tree here
        self.body['change'].update(landed=self.head, reviewed=self.head, merge='fast-forward')
        self.body['gate']['head'] = self.head
        self.body['reviews']['rounds'][0].update(head=self.head, approve_sha=self.head[:12])
        self.write()
        brief = self.dir / 'brief'
        brief.write_text('different')
        self.assert_failure('brief', None, '--brief', brief)

    def test_note_pr_and_no_receipt(self):
        store = self.dir / 'team' / 'receipts'
        store.mkdir()
        (store / (self.head + '.json')).write_bytes(self.file.read_bytes())
        self.assertEqual(self.verify('pr:142').returncode, 0)
        self.assertEqual(self.verify(self.head[:8]).returncode, 0)
        self.assertEqual(self.verify(self.base).returncode, 1)
        self.git('notes', '--ref=wouf-receipts', 'add', '-F', str(self.file), self.base)
        copied = self.verify(self.base)
        self.assertEqual(copied.returncode, 1)
        self.assertIn('FAIL subject: commit binding', copied.stdout.splitlines())

    def test_untrusted_revoked_and_other_namespace(self):
        other = keypair(self.dir / 'other')
        self.signers.write_text('werkstatt ' + public(other) + '\n')
        self.assert_failure('signature')
        self.signers.write_text('werkstatt ' + public(self.key) + '\n')
        revoked = self.dir / 'revoked'
        revoked.write_text(Path(str(self.key) + '.pub').read_text())
        self.assert_failure('signature', None, '--revoked', revoked)
        sig = subprocess.run(['ssh-keygen', '-Y', 'sign', '-q', '-f', str(self.key), '-n', 'wouf-a2a'], input=receipt.canonical(self.body), capture_output=True, check=True).stdout.decode()
        self.file.write_bytes(receipt.canonical({'receipt': self.body, 'sig': sig}) + b'\n')
        self.assert_failure('signature')

    def test_an_empty_revoked_value_is_passed_over(self):
        # as in 0.2.1: no revocation file is in use, and the record verifies as it does without the option
        plain = self.verify(self.file, '--commit', self.head)
        done = self.verify(self.file, '--commit', self.head, '--revoked', '')
        self.assertEqual((done.returncode, done.stdout), (0, plain.stdout), done.stdout + done.stderr)

    def test_offline_tool_path_and_imports(self):
        import ast
        source = (ROOT / '.agents/bin/teamlib/verify.py').read_text()
        imports = [n for n in ast.walk(ast.parse(source)) if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = [alias.name for node in imports for alias in node.names] + [node.module or '' for node in imports if isinstance(node, ast.ImportFrom)]
        self.assertFalse(any(n.split('.')[0] in ('socket', 'urllib', 'http') for n in names))
        tools, calls = self.logged_git()
        done = subprocess.run([str(tools / 'python3'), str(TEAM), 'verify', str(self.file), '--repo', str(self.repo), '--commit', self.head, '--signers', str(self.signers)], capture_output=True, text=True, env={**os.environ, 'PATH': str(tools), 'WOUF_TEAM_DIR': str(self.dir / 'team')})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(calls.read_text().splitlines())
        self.assertEqual(set(calls.read_text().splitlines()) - {'rev-parse', 'cat-file', 'merge-base', 'notes', 'ls-tree', 'diff-tree'}, set())

    def test_setup_errors(self):
        self.assertEqual(self.verify(self.file, '--commit', 'not-a-sha').returncode, 2)
        self.signers.unlink()
        self.assertEqual(self.verify(self.file).returncode, 2)

    def test_missing_ssh_keygen(self):
        tools = self.dir / 'no_ssh'
        tools.mkdir()
        for name in ('git', 'python3'):
            (tools / name).symlink_to(shutil.which(name))
        done = subprocess.run([str(tools / 'python3'), str(TEAM), 'verify', str(self.file), '--repo', str(self.repo), '--signers', str(self.signers)], capture_output=True, text=True, env={**os.environ, 'PATH': str(tools), 'WOUF_TEAM_DIR': str(self.dir / 'team')})
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)


def filled(body, entry, size):
    """A stored envelope of exactly size bytes: entry first, then three entries that are nobody's signature."""
    raw = intoto.payload(body)
    pads = [{'keyid': '', 'sig': base64.b64encode(bytes([97 + n]) * 30000).decode()} for n in range(2)]
    rest = size - len(intoto.envelope(raw, [entry, *pads, {'keyid': '', 'sig': 'eA=='}])) + 4
    for keyid in range(4):  # base64 grows four characters at a time: the keyid takes the remainder
        if (rest - keyid) % 4 == 0:
            last = {'keyid': 'k' * keyid, 'sig': base64.b64encode(b'x' * ((rest - keyid) // 4 * 3)).decode()}
            return intoto.envelope(raw, [entry, *pads, last])
    raise AssertionError('no file of that size')


class Dsse(Fixture):
    """REL022 T-L: the fixture's repository, its attestation a v2 body in a DSSE envelope with the team's signature.
    tests/test_countersign_verify.py builds on it."""

    def setUp(self):
        super().setUp()
        v1, self.body = self.body, sample_v2()
        for key in ('change', 'gate'):
            self.body[key].update(v1[key])
        self.body['change']['base_tree'] = self.git('rev-parse', self.base + '^{tree}')
        self.body['reviews'] = v1['reviews']
        self.body['runs'][1]['commit'] = self.head  # a round is exactly one run, its head the run's commit
        self.write()

    def write(self, entries=None):
        if self.body['schema'] != receipt.SCHEMA_V2:  # Fixture.setUp writes its v1 body first
            return super().write()
        data = intoto.sign(self.body, str(self.key))
        if entries is not None:
            data = intoto.envelope(intoto.payload(self.body), entries)
        self.file.write_bytes(data)

    def absent(self, landed=None):
        self.body['runs'][1]['commit'] = 'a' * 40
        super().absent(landed)

    def pae(self, body=None):
        return intoto.pae(b'application/vnd.in-toto+json', intoto.payload(body or self.body))

    def entry(self, key=None, namespace='wouf-receipt-v2', data=None, keyid=''):
        armor = subprocess.run(['ssh-keygen', '-Y', 'sign', '-q', '-f', str(key or self.key), '-n', namespace],
                               input=self.pae() if data is None else data, capture_output=True, check=True).stdout
        return {'keyid': keyid, 'sig': base64.b64encode(armor).decode()}

    def fails(self, *args, check='signature', detail='untrusted or invalid signature', last='signature: invalid'):
        done = self.verify(self.file, '--commit', self.head, *args)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        lines = done.stdout.splitlines()
        self.assertIn('FAIL ' + check + ': ' + detail, lines)
        self.assertEqual(lines[-1], 'refused: ' + last)
        self.assertEqual(sum(line.startswith('refused: ') for line in lines), 1)
        self.assertFalse(any(line.startswith(('verified', 'partial')) for line in lines), lines)
        return lines


@unittest.skipUnless(shutil.which('ssh-keygen') and shutil.which('git'), 'needs git and ssh-keygen')
class DsseVerifyTest(Dsse):
    """The first end-to-end runs of verify's v2 line."""

    def test_a_dsse_attestation_verifies_and_the_line_is_the_v2_line(self):
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[:3], ['ok form: canonical attestation', 'ok secrets: none found',
                                     'ok signature: ' + self.fingerprint()])
        self.assertTrue(lines[-1].startswith(f'verified {self.head[:12]} T-0135: signed by werkstatt key '
                                             + self.fingerprint() + '; tree of L = tree of H '), lines[-1])
        self.assertTrue(lines[-1].endswith(V2_LINE), lines[-1])
        self.assertEqual(self.verify(self.file).returncode, 3)
        brief = self.dir / 'brief'
        brief.write_text('different')
        self.fails('--brief', brief, check='brief', detail='brief hash', last='brief: brief hash')

    def test_a_changed_payload_byte_fails_the_signature(self):
        kept = intoto.read(self.file.read_bytes())
        for name, change in (('repo', lambda b: b.update(repo='wouh')),
                             ('authority', lambda b: b['authority'].update(kind='yes', by='owner', head=self.head)),
                             ('pr', lambda b: b['change'].update(pr=143)),
                             ('signed_at', lambda b: b.update(signed_at='2026-11-06T12:00:01Z'))):
            with self.subTest(name=name):
                body = copy.deepcopy(kept.body)
                change(body)
                self.file.write_bytes(intoto.envelope(intoto.payload(body), kept.signatures))
                self.fails()
        value = json.loads(self.file.read_bytes())  # a byte changed in place: the payload is no canonical Statement
        value['payload'] = base64.b64encode(base64.b64decode(value['payload']).replace(b'"repo":"wouf"', b'"repo": "wouf"')).decode()
        self.file.write_bytes(receipt.canonical(value) + b'\n')
        self.fails(check='form', detail='invalid attestation', last='form: invalid attestation')

    def test_a_signature_replaced_or_from_another_namespace_fails(self):
        other = keypair(self.dir / 'other')
        changed = {**self.body, 'repo': 'wouh'}
        for name, entries in (('another key', [self.entry(other)]),
                              ('namespace v1', [self.entry(namespace='wouf-receipt-v1')]),
                              ('namespace a2a', [self.entry(namespace='wouf-a2a')]),
                              ('namespace of a human', [self.entry(namespace='wouf-receipt-v2-human')]),
                              ('the payload without the PAE', [self.entry(data=intoto.payload(self.body))]),
                              ('the v1 bytes of the body', [self.entry(data=receipt.canonical(self.body))]),
                              ('another payload', [self.entry(data=self.pae(changed))]),
                              ('no signature', [{'keyid': '', 'sig': base64.b64encode(b'none').decode()}])):
            with self.subTest(name=name):
                self.write(entries)
                self.fails()

    def test_the_team_twice_is_two_entries_that_verify(self):
        # Ed25519 signs one message one way, so the second entry is the first with its armor wrapped at another
        # column: another sig value, the same signature. Exactly one entry must verify.
        first = self.entry()
        armor = base64.b64decode(first['sig']).decode()
        blob = ''.join(armor.split('\n')[1:-2])
        again = '-----BEGIN SSH SIGNATURE-----\n' + '\n'.join(blob[i:i + 64] for i in range(0, len(blob), 64)) \
            + '\n-----END SSH SIGNATURE-----\n'
        twin = {'keyid': '', 'sig': base64.b64encode(again.encode()).decode()}
        self.write([twin])
        self.assertEqual(self.verify(self.file, '--commit', self.head).returncode, 0)
        self.write([first, twin])
        self.fails()

    def test_past_valid_before_and_revoked_fail(self):
        key = public(self.key)  # signed_at is 2026-11-06T12:00:00Z
        self.signers.write_text(f'werkstatt valid-before="20261106115959Z" {key}\n')
        self.fails()
        self.signers.write_text(f'werkstatt valid-before="20261106120000Z" {key}\n')
        self.assertEqual(self.verify(self.file, '--commit', self.head).returncode, 0)
        self.signers.write_text(f'werkstatt valid-after="20261106120001Z" {key}\n')
        self.fails()
        self.signers.write_text(f'werkstatt {key}\n')
        revoked = self.dir / 'revoked'
        revoked.write_text(Path(str(self.key) + '.pub').read_text())
        self.fails('--revoked', revoked)
        self.assertEqual(self.verify(self.file, '--commit', self.head, '--revoked', self.dir / 'none').returncode, 0)
        done = self.verify(self.file, '--commit', self.head, '--revoked', '')  # an empty value, as for a v1 file
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.signers.write_text(f'werkstatt namespaces="wouf-receipt-v1" {key}\n')
        lines = self.fails('--revoked', '')  # no revocation file is in use, so the note is given
        self.assertTrue(lines[-3].startswith('note signature: '), lines)

    def test_a_file_one_byte_over_the_cap_is_not_read_as_its_first_128_kib(self):
        data = filled(self.body, self.entry(), intoto.MAX_ENVELOPE)
        self.assertEqual(len(data), 128 * 1024)
        self.file.write_bytes(data)
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.file.write_bytes(data + b'\n')
        self.fails(check='form', detail='invalid attestation', last='form: invalid attestation')
        store = self.dir / 'team' / 'receipts'
        store.mkdir()
        (store / (self.head + '.json')).write_bytes(data)
        self.assertEqual(self.verify(self.head).returncode, 0)
        (store / (self.head + '.json')).write_bytes(data + b'\n')
        self.assertEqual(self.verify(self.head).returncode, 1)

    def test_the_team_entry_is_found_by_verifying_never_by_index_or_keyid(self):
        other = keypair(self.dir / 'other')
        want = self.fingerprint()
        junk = {'keyid': want, 'sig': base64.b64encode(b'no signature').decode()}
        for entries in ([self.entry(other, keyid=want), self.entry(keyid=MARK)],
                        [junk, self.entry(other, keyid='team'), self.entry(keyid=self.fingerprint(other)),
                         self.entry(namespace='wouf-receipt-v1', keyid=MARK)]):
            self.write(entries)
            done = self.verify(self.file, '--commit', self.head, '--key', want)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn('ok signature: ' + want, done.stdout.splitlines())
            self.assertNotIn(MARK, done.stdout + done.stderr)
            self.assertNotIn(self.fingerprint(other), done.stdout + done.stderr)
        self.write([self.entry(other, keyid=MARK), junk])  # no entry verifies: the keyid names the team's key
        self.assertNotIn(MARK, '\n'.join(self.fails()))

    def test_key_is_compared_with_the_key_of_the_entry_that_verified(self):
        other = keypair(self.dir / 'other')
        self.signers.write_text(f'werkstatt {public(self.key)}\nsomeone {public(other)}\n')
        self.write([self.entry(other), self.entry()])  # a second signer the file knows, under another name
        good = self.verify(self.file, '--commit', self.head, '--key', self.fingerprint())
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        lines = self.fails('--key', self.fingerprint(other), detail='key pin', last='signature: key pin')
        self.assertIn('ok signature: ' + self.fingerprint(), lines)  # compared after the signature verified
        self.assertEqual(self.verify(self.file, '--commit', self.head, '--key', 'SHA256:short').returncode, 2)
        self.write([self.entry(other)])  # the pinned key signed, but not as the team: nothing verified
        self.fails('--key', self.fingerprint(other))
        self.signers.write_text(f'werkstatt {public(self.key)}\nwerkstatt {public(other)}\n')
        self.write([self.entry(other), self.entry()])  # two team keys, two entries that verify: not exactly one
        self.fails('--key', self.fingerprint())

    def test_no_form_carries_the_other_forms_body(self):
        v1 = sample()
        v1['change'].update(self.body['change'])
        del v1['change']['base_tree']
        v1['gate'].update(head=self.head, base=self.base)
        v1['reviews'] = self.body['reviews']
        receipt.check_receipt(v1, receipt.SCHEMA)
        raw = receipt.canonical({'_type': 'https://in-toto.io/Statement/v1', 'predicate': v1,
                                 'predicateType': 'https://wouf.dev/receipt/v2',
                                 'subject': [{'name': 'wouf', 'digest': {'gitCommit': self.head, 'gitTree': self.tree}}]})
        pae = intoto.pae(b'application/vnd.in-toto+json', raw)
        self.file.write_bytes(intoto.envelope(raw, [self.entry(data=pae)]))  # a good v2 signature over a v1 body
        self.fails(check='form', detail='invalid attestation', last='form: invalid attestation')
        sig = subprocess.run(['ssh-keygen', '-Y', 'sign', '-q', '-f', str(self.key), '-n', 'wouf-receipt-v1'],
                             input=receipt.canonical(self.body), capture_output=True, check=True).stdout.decode()
        self.file.write_bytes(receipt.canonical({'receipt': self.body, 'sig': sig}) + b'\n')  # v2 in the v1 file
        self.fails(check='form', detail='invalid attestation', last='form: invalid attestation')
        value = json.loads(intoto.sign(self.body, str(self.key)))
        self.file.write_bytes(receipt.canonical({**value, 'receipt': v1, 'sig': receipt.sign(v1, str(self.key))}) + b'\n')
        self.fails(check='form', detail='invalid attestation', last='form: invalid attestation')
        self.file.write_bytes(json.dumps(value).encode() + b'\n')  # the envelope in another byte form
        self.fails(check='form', detail='invalid attestation', last='form: invalid attestation')
        self.file.write_bytes(b' ' * (128 * 1024) + b'{}\n')
        self.fails(check='form', detail='invalid attestation', last='form: invalid attestation')

    def test_a_signers_line_without_the_v2_namespace_fails_and_the_fix_is_named(self):
        key = public(self.key)
        hint = ('note signature: a key the signers file lists for werkstatt signed this, but its line does not allow '
                'the namespace wouf-receipt-v2: add it to the namespaces of that line, as in ' + BOTH)
        self.signers.write_text(f'werkstatt namespaces="wouf-receipt-v1" {key}\n')  # the line 0.2.1 documented
        lines = self.fails()
        self.assertEqual(lines[-3:], [hint, 'FAIL signature: untrusted or invalid signature',
                                      'refused: signature: invalid'])
        self.assertEqual(self.fails('--key', self.fingerprint())[-3], hint)
        for line in (f'werkstatt valid-before="20271231Z",namespaces="wouf-receipt-v1" {key}',  # among other options,
                     f'werkstatt NAMESPACES="wouf-a2a,wouf-receipt-v1" {key} comment',  # names, and in any case
                     f'other namespaces="wouf-a2a" {key}\nwerkstatt,other namespaces="wouf-receipt-v1" {key}'):
            with self.subTest(line=line):
                self.signers.write_text(line + '\n')
                self.assertEqual(self.fails()[-3], hint)
        self.signers.write_text(f'werkstatt valid-before="20271231Z",{BOTH} {key}\n')
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn('note signature', done.stdout)

    def test_which_lines_already_allow_the_namespace_of_0_2_1(self):
        # The rule behind the note, asked directly: one word of options, read strictly, with one namespaces option
        # that lists wouf-receipt-v1 by name, before an Ed25519 key.
        verify = importlib.import_module('teamlib.verify')
        key = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeFakeFakeFakeFakeFakeFakeFakeFakeFake'
        v1, a2a = 'namespaces="wouf-receipt-v1"', 'namespaces="wouf-a2a"'
        for line in (f'werkstatt {v1} {key}', f'werkstatt {v1} {key} a comment', f'  a,b  {v1}  {key}',
                     f'werkstatt valid-after="20260101Z",namespaces="wouf-a2a,wouf-receipt-v1",valid-before="20270101Z" {key}',
                     f'werkstatt Namespaces="wouf-receipt-v1,wouf-receipt-v2" {key}'):
            self.assertTrue(verify.allows_v1(line), line)
        for line in (f'werkstatt {a2a} {key}', f'werkstatt {key}', f'werkstatt {key} {v1}', '', 'werkstatt',
                     f'werkstatt {v1} ssh-rsa AAAA', f'werkstatt {v1} cert-authority {key}',
                     f'werkstatt cert-authority {v1} {key}', f'werkstatt {v1},{a2a} {key}',
                     f'werkstatt {a2a},{v1} {key}', f'werkstatt {v1}, {key}', f'werkstatt ,{v1} {key}',
                     f'werkstatt namespaces=wouf-receipt-v1 {key}', f'werkstatt namespaces="wouf-receipt-v1 {key}',
                     f'werkstatt namespaces="wouf-receipt-v1*" {key}', f'werkstatt namespaces="wouf-receipt-v10" {key}',
                     f'werkstatt x="namespaces="wouf-receipt-v1"" {key}',
                     f'werkstatt valid-after="1,namespaces=",wouf-receipt-v1," {key}',
                     f'werkstatt namespaces="wouf-a2a, wouf-receipt-v1" {key}'):
            self.assertFalse(verify.allows_v1(line), line)

    def test_a_revoked_name_the_system_cannot_stat_ends_as_a_refused_signature(self):
        # T-L's leftover: 300 characters and more are no name a file can have, and the lines of 0.2.1 still follow.
        key = public(self.key)
        v1 = Fixture.__dict__['write']
        for name in ('x' * 300, 'x' * 5000, 'a/' * 3000):  # a name, and a path, longer than the system takes
            for signers in (f'werkstatt {key}\n', f'werkstatt namespaces="wouf-receipt-v1" {key}\n'):
                with self.subTest(name=len(name), signers=signers):
                    self.signers.write_text(signers)
                    done = self.verify(self.file, '--commit', self.head, '--revoked', name)
                    self.assertEqual((done.returncode, done.stderr), (1, ''), done.stdout + done.stderr)
                    self.assertEqual(done.stdout.splitlines()[-2:], ['FAIL signature: untrusted or invalid signature',
                                                                     'refused: signature: invalid'])
        self.body = sample()  # and for a file of 0.2.1
        self.body['change'].update(base=self.base, landed_parent=self.base, reviewed=self.head, landed=self.head,
                                   tree=self.tree, files=1, merge='fast-forward')
        self.body['gate'].update(head=self.head, base=self.base)
        self.body['reviews']['rounds'][0].update(head=self.head, approve_sha=self.head[:12])
        v1(self)
        done = self.verify(self.file, '--commit', self.head, '--revoked', 'x' * 300)
        self.assertEqual((done.returncode, done.stderr), (1, ''), done.stdout + done.stderr)
        self.assertEqual(done.stdout.splitlines()[-2:], ['FAIL signature: untrusted or invalid signature',
                                                         'refused: signature: invalid'])

    def test_a_revoked_name_is_looked_up_the_same_way_on_every_python(self):
        # From Python 3.14 on pathlib answers False for a name the system refuses, where it raised before, and the
        # name would be passed over like a missing file. verify looks the name up itself, before any signature.
        from unittest import mock
        verify = importlib.import_module('teamlib.verify')
        (self.dir / 'dangling').symlink_to(self.dir / 'nowhere')
        names = (self.signers, self.dir, self.dir / 'dangling', self.dir / 'nowhere', self.signers / 'below', 'a\0b')
        self.assertEqual([verify.in_use(str(name)) for name in names], [True, True, True, False, False, False])
        for name in ('x' * 300, 'a/' * 3000):
            self.assertRaises(OSError, verify.in_use, name)
        with mock.patch.object(verify.intoto, 'team_key', return_value='SHA256:x') as asked:
            self.assertIsNone(verify.signature(None, self.signers, 'x' * 300))
            asked.assert_not_called()
            self.assertEqual(verify.signature(None, self.signers, str(self.dir / 'nowhere')), 'SHA256:x')
            self.assertEqual(asked.call_args.args[2], str(self.dir / 'nowhere'))
            self.assertEqual(verify.signature(None, self.signers, ''), 'SHA256:x')
            self.assertIsNone(asked.call_args.args[2])

    def test_the_namespace_note_is_given_for_no_other_failure(self):
        key = public(self.key)
        other = keypair(self.dir / 'other')
        only_v1 = f'werkstatt namespaces="wouf-receipt-v1" {key}\n'
        revoked = self.dir / 'revoked'
        revoked.write_text(Path(str(self.key) + '.pub').read_text())
        good = [self.entry()]
        cases = [('another key signed', only_v1, [self.entry(other)], ()),
                 ('another payload', only_v1, [self.entry(data=self.pae({**self.body, 'repo': 'wouh'}))], ()),
                 ('a v1 signature', only_v1, [self.entry(namespace='wouf-receipt-v1')], ()),
                 ('the key is past valid-before', f'werkstatt valid-before="20261106115959Z",'
                  f'namespaces="wouf-receipt-v1" {key}\n', good, ()),
                 ('the key is not yet valid at the time of the body', f'werkstatt valid-after="20261106120001Z",'
                  f'namespaces="wouf-receipt-v1" {key}\n', good, ()),
                 ('the line is another team\'s', f'other namespaces="wouf-receipt-v1" {key}\n', good, ()),
                 ('a cert-authority line', f'werkstatt cert-authority,namespaces="wouf-receipt-v1" {key}\n', good, ()),
                 ('a line that also negates the team', f'werkstatt,!werkstatt namespaces="wouf-receipt-v1" {key}\n',
                  good, ()),
                 ('a revocation file is in use', only_v1, good, ('--revoked', revoked)),
                 ('two entries by listed keys', only_v1 + f'werkstatt namespaces="wouf-receipt-v1" {public(other)}\n',
                  [self.entry(), self.entry(other)], ()),
                 ('the line allows v2 and the key is revoked', f'werkstatt {key}\n', good, ('--revoked', revoked)),
                 # DECISIONS 25: a line restricted on purpose to another namespace is never told to add the team's.
                 ('a line for federation alone', f'werkstatt namespaces="wouf-a2a" {key}\n', good, ()),
                 ('a line for a person\'s countersignature alone', f'werkstatt namespaces="wouf-receipt-v2-human" '
                  f'{key}\n', good, ()),
                 ('both of them', f'werkstatt namespaces="wouf-a2a,wouf-receipt-v2-human" {key}\n', good, ()),
                 ('a longer name', f'werkstatt namespaces="wouf-receipt-v1x,xwouf-receipt-v1" {key}\n', good, ()),
                 ('a pattern that takes v1 and not v2', f'werkstatt namespaces="*-v1" {key}\n', good, ()),
                 ('the name stands in the principals', f'werkstatt,namespaces="wouf-receipt-v1" '
                  f'namespaces="wouf-a2a" {key}\n', good, ()),
                 ('the name stands in another option', f'werkstatt valid-before="wouf-receipt-v1",'
                  f'namespaces="wouf-a2a" {key}\n', good, ()),
                 ('the name stands in the comment', f'werkstatt namespaces="wouf-a2a" {key} '
                  f'namespaces="wouf-receipt-v1"\n', good, ()),
                 ('two namespaces options', f'werkstatt namespaces="wouf-a2a",namespaces="wouf-receipt-v1" {key}\n',
                  good, ())]
        for name, signers, entries, args in cases:
            with self.subTest(name=name):
                self.signers.write_text(signers)
                self.write(entries)
                self.assertFalse(any(line.startswith('note') for line in self.fails(*args)))
        # a v1 file whose line allows v2 alone: the note is for a DSSE record only
        v1 = Fixture.__dict__['write']
        self.body = sample()
        self.body['change'].update(base=self.base, landed_parent=self.base, reviewed=self.head, landed=self.head,
                                   tree=self.tree, files=1, merge='fast-forward')
        self.body['gate'].update(head=self.head, base=self.base)
        self.body['reviews']['rounds'][0].update(head=self.head, approve_sha=self.head[:12])
        v1(self)
        self.signers.write_text(f'werkstatt namespaces="wouf-receipt-v2" {key}\n')
        self.assertFalse(any(line.startswith('note') for line in self.fails()))

    def test_note_store_pr_and_a_tree_match_read_the_envelope(self):
        store = self.dir / 'team' / 'receipts'
        store.mkdir()
        (store / (self.head + '.json')).write_bytes(self.file.read_bytes())
        for target in ('pr:142', self.head[:8], self.head):
            done = self.verify(target)
            self.assertEqual(done.returncode, 0, target + done.stdout + done.stderr)
            self.assertTrue(done.stdout.splitlines()[-1].endswith(V2_LINE), done.stdout)
        self.assertEqual(self.verify('pr:143').returncode, 1)
        (store / (self.head + '.json')).unlink()
        self.git('notes', '--ref=wouf-receipts', 'add', '-F', str(self.file), self.head)
        self.assertEqual(self.verify(self.head).returncode, 0)
        self.git('notes', '--ref=wouf-receipts', 'add', '-F', str(self.file), self.base)
        copied = self.verify(self.base)  # the note of another commit: the envelope names L
        self.assertEqual(copied.returncode, 1)
        self.assertIn('FAIL subject: commit binding', copied.stdout.splitlines())
        self.absent(landed='b' * 40)  # case B: L is not here, HEAD has the signed tree
        unpinned = self.verify(self.file, '--commit', self.head)
        self.assertEqual(unpinned.returncode, 3, unpinned.stdout)
        by_tree = self.verify(self.file, '--key', self.fingerprint(), '--commit', self.head)
        self.assertEqual(by_tree.returncode, 0, by_tree.stdout + by_tree.stderr)
        self.assertTrue(by_tree.stdout.splitlines()[-1].startswith('verified-tree ' + self.head), by_tree.stdout)
        other = keypair(self.dir / 'other')
        self.assertEqual(self.verify(self.file, '--key', self.fingerprint(other), '--commit', self.head).returncode, 1)
