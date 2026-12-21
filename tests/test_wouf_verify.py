"""The verifier in one file, verifier/wouf-verify.py: a stranger downloads it alone and checks a stored DSSE attestation
against a clone, with Python, git and ssh-keygen and no other WOUF code.

The comparison: for each case both `team attest verify` and the one file run on the same attestation, clone and
signers file, and they must end with the same exit code and the same final line. Where they differ on purpose
(docs/RECEIPTS.md, "One file"), the difference is pinned here as one, so that a new one cannot creep in unseen.
The one file runs with `python3 -I` from an empty folder, with a PATH that holds git and ssh-keygen alone."""
import ast
import base64
import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from tests import test_receipt as table  # noqa: E402
from tests import test_verify as base  # noqa: E402
from tests.test_receipt import keypair, public, receipt  # noqa: E402
from teamlib import intoto, verify  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
VERIFIER = ROOT / 'verifier' / 'wouf-verify.py'
NEEDS = unittest.skipUnless(shutil.which('ssh-keygen') and shutil.which('git'), 'needs git and ssh-keygen')
# The modules the one file may import: the standard library of Python 3.9, nothing of WOUF.
STDLIB = {'__future__', 'argparse', 'base64', 'binascii', 'hashlib', 'json', 'os', 're', 'shutil', 'subprocess',
          'sys', 'tempfile', 'datetime', 'pathlib'}


def setUpModule():
    isolate_wouf_env(secret_store=True)


def one_file():
    """The one file as a module, loaded from its path (its name has a hyphen)."""
    loader = SourceFileLoader('wouf_verify_one_file', str(VERIFIER))
    module = module_from_spec(spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


class Compare(base.Dsse):
    """The Dsse fixture of tests/test_verify.py (a repository of two commits, a v2 body in a DSSE envelope signed
    by the team's key), checked by both tools."""

    def setUp(self):
        super().setUp()
        tools = self.dir / 'tools'
        tools.mkdir()
        for name in ('git', 'ssh-keygen'):
            (tools / name).symlink_to(shutil.which(name))
        self.empty = self.dir / 'empty'
        self.empty.mkdir()
        self.env = {'PATH': str(tools), 'HOME': str(self.empty)}

    def one(self, *args):
        """The one file as a stranger runs it: isolated Python, an empty folder, git and ssh-keygen on the PATH."""
        return subprocess.run([sys.executable, '-I', str(VERIFIER), *map(str, args), '--repo', str(self.repo),
                               '--signers', str(self.signers)], capture_output=True, text=True, cwd=self.empty,
                              env=self.env)

    def both(self, *args, code=None):
        """Both tools on the same arguments: the same exit code and the same final line. Returns the final line."""
        team, one = self.verify(*args), self.one(*args)
        self.assertEqual(one.returncode, team.returncode, team.stdout + one.stdout + one.stderr)
        self.assertEqual(one.stdout.splitlines()[-1], team.stdout.splitlines()[-1], team.stdout + one.stdout)
        if code is not None:
            self.assertEqual(one.returncode, code, one.stdout + one.stderr)
        return one.stdout.splitlines()[-1]

    def pinned(self, *args, code=None):
        return self.both(self.file, *args, '--key', self.fingerprint(), code=code)

    def landed_elsewhere(self):
        """Case B: the record names a landed and a reviewed commit this clone lacks; the clone's head carries the
        signed tree."""
        self.absent(landed='d' * 40)

    def wrapped(self):
        """The team's entry with its armor wrapped at another column: another sig value, the same signature."""
        armor = base64.b64decode(self.entry()['sig']).decode()
        blob = ''.join(armor.split('\n')[1:-2])
        again = '-----BEGIN SSH SIGNATURE-----\n' + '\n'.join(blob[i:i + 64] for i in range(0, len(blob), 64)) \
            + '\n-----END SSH SIGNATURE-----\n'
        return {'keyid': '', 'sig': base64.b64encode(again.encode()).decode()}

    def store(self, **files):
        """A top-level receipts/ folder with the given files (name -> text), committed on top of the head."""
        folder = self.repo / 'receipts'
        for name, text in files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git('add', '-A')
        self.git('commit', '-qm', 'store')
        return self.git('rev-parse', 'HEAD')


@NEEDS
class SameResultTest(Compare):
    def test_both_landed_and_reviewed_here(self):
        line = self.pinned('--commit', self.head, code=0)
        self.assertTrue(line.startswith(f'verified {self.head[:12]} T-0135: signed by werkstatt key '), line)
        self.assertTrue(line.endswith(base.V2_LINE), line)
        self.pinned('--commit', self.head[:10], code=0)

    def test_no_commit_named_is_partial(self):
        self.assertIn('not checked here: subject', self.pinned(code=3))

    def test_another_commit_named_where_the_landed_one_is_here(self):
        for other in (self.base, 'e' * 40):
            with self.subTest(other=other):
                self.assertEqual(self.pinned('--commit', other, code=1), 'refused: subject: commit binding')

    def test_case_a_a_squash_whose_reviewed_commit_is_not_here(self):
        self.absent()
        self.assertIn('H not in this clone; tree, parent and files checked on L', self.pinned('--commit', self.head, code=0))
        self.body['change']['files'] = 2
        self.write()
        self.assertEqual(self.pinned('--commit', self.head, code=1), 'refused: reviewed: files on L')

    def test_case_b_a_tree_match_on_a_commit_named_by_id(self):
        self.landed_elsewhere()
        line = self.pinned('--commit', self.head, code=0)
        self.assertTrue(line.startswith(f'verified-tree {self.head} T-0135: '), line)
        self.assertIn('content equal; history, parent and base not checked', line)
        self.assertIn('no commit named', self.pinned(code=3))
        self.assertEqual(self.pinned('--commit', self.base, code=1), 'refused: subject: tree binding')
        self.assertEqual(self.pinned('--commit', 'e' * 40, code=1), 'refused: subject: commit binding')

    def test_case_b_with_the_published_store_left_out(self):
        self.landed_elsewhere()
        stored = self.store(**{'d' * 40 + '.json': self.file.read_text(), 'allowed_signers': self.signers.read_text()})
        self.assertIn('(receipts/ left out)', self.pinned('--commit', stored, code=0))
        deeper = self.store(**{'sub/x.json': '{}'})
        self.assertEqual(self.pinned('--commit', deeper, code=1), 'refused: subject: tree binding')

    def test_a_wrong_key_pin_is_refused(self):
        other = keypair(self.dir / 'other')
        self.assertEqual(self.both(self.file, '--commit', self.head, '--key', self.fingerprint(other), code=1),
                         'refused: signature: key pin')

    def test_signatures_that_do_not_hold(self):
        other = keypair(self.dir / 'other')
        changed = {**self.body, 'repo': 'wouh'}
        for name, entries in (('another key', [self.entry(other)]),
                              ('namespace v1', [self.entry(namespace='wouf-receipt-v1')]),
                              ('namespace of a person', [self.entry(namespace='wouf-receipt-v2-human')]),
                              ('the payload without the PAE', [self.entry(data=intoto.payload(self.body))]),
                              ('another payload', [self.entry(data=self.pae(changed))]),
                              ('no signature', [{'keyid': '', 'sig': base64.b64encode(b'none').decode()}]),
                              ('the team twice', [self.entry(), self.wrapped()])):
            with self.subTest(name=name):
                self.write(entries)
                self.assertEqual(self.pinned('--commit', self.head, code=1), 'refused: signature: invalid')

    def test_a_changed_payload_fails_the_signature_and_a_changed_byte_the_form(self):
        kept = intoto.read(self.file.read_bytes())
        body = copy.deepcopy(kept.body)
        body['change']['pr'] = 143
        self.file.write_bytes(intoto.envelope(intoto.payload(body), kept.signatures))
        self.assertEqual(self.pinned('--commit', self.head, code=1), 'refused: signature: invalid')
        value = json.loads(intoto.sign(self.body, str(self.key)))
        value['payload'] = base64.b64encode(base64.b64decode(value['payload']).replace(
            b'"repo":"wouf"', b'"repo": "wouf"')).decode()
        self.file.write_bytes(receipt.canonical(value) + b'\n')
        self.assertEqual(self.pinned('--commit', self.head, code=1), 'refused: form: invalid attestation')
        self.file.write_bytes(intoto.sign(self.body, str(self.key)) + b'\n')
        self.assertEqual(self.pinned('--commit', self.head, code=1), 'refused: form: invalid attestation')

    def test_what_the_strict_reader_refuses_both_refuse(self):
        signed = intoto.sign(self.body, str(self.key))
        value = json.loads(signed)
        raw = base64.b64decode(value['payload'])
        statement = json.loads(raw)
        entry = value['signatures'][0]

        def env(**changed):
            return receipt.canonical({**value, **changed}) + b'\n'

        def with_statement(**changed):
            return env(payload=base64.b64encode(receipt.canonical({**statement, **changed})).decode())

        def with_raw(data):
            return env(payload=base64.b64encode(data).decode())

        def second_form(text):  # the last character before == carries 4 bits base64 does not use: set one
            alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
            return text[:-3] + alphabet[alphabet.index(text[-3]) | 1] + '=='

        # a canonical payload whose base64 ends in ==, so that its last character has bits base64 does not use
        canonical_one = next(data for data in (receipt.canonical({**statement, 'predicate': {
            **statement['predicate'], 'change': {**statement['predicate']['change'], 'pr': 142 * 10 ** k}}})
            for k in range(3)) if len(data) % 3 == 1)
        text = signed.decode().rstrip('\n')
        subject = copy.deepcopy(statement['subject'])
        subject[0]['name'] = 'other'
        digest = copy.deepcopy(statement['subject'])
        digest[0]['digest'] = {**digest[0]['digest'], 'gitCommit': 'e' * 40}
        padded = raw + b' ' * ((1 - len(raw)) % 3)  # its base64 ends in ==
        cases = {
            'a repeated key': text.replace('{"payload":', '{"payloadType":"x","payload":', 1).encode() + b'\n',
            'a float': with_raw(raw.replace(b'"pr":142', b'"pr":142.0', 1)),
            'a byte that is not ASCII': text.replace('"keyid":""', '"keyid":"\u00e9"').encode() + b'\n',
            'not ASCII in the payload': with_raw(raw.replace(b'"repo":"wouf"', '"repo":"wöuf"'.encode(), 1)),
            'nested too deep': with_raw(raw[:-1] + b',"x":' + b'[' * 300 + b']' * 300 + b'}'),
            'nested far too deep': with_raw(raw[:-1] + b',"x":' + b'[' * 100000 + b']' * 100000 + b'}'),
            'over 128 KiB': env(signatures=[{**entry, 'keyid': 'k' * (129 * 1024)}]),
            'base64 without padding': env(payload=base64.b64encode(padded).decode().rstrip('=')),
            'base64 with a line break': env(payload=base64.b64encode(raw).decode()[:8] + '\n'
                                            + base64.b64encode(raw).decode()[8:]),
            'base64 with unused bits set': env(payload=second_form(base64.b64encode(canonical_one).decode())),
            'a text over 500 characters': with_raw(raw.replace(b'"repo":"wouf"', b'"repo":"' + b'w' * 501 + b'"', 1)),
            'an integer over 2^53 - 1': with_raw(raw.replace(b'"pr":142', b'"pr":9007199254740992', 1)),
            'a further envelope key': env(x=1),
            'another payloadType': env(payloadType='application/json'),
            'no signature entry': env(signatures=[]),
            'five signature entries': env(signatures=[entry] * 5),
            'a statement key more': with_statement(x=1),
            'another predicateType': with_statement(predicateType='https://wouf.dev/receipt/v1'),
            'another subject name': with_statement(subject=subject),
            'another landed digest': with_statement(subject=digest),
            'a payload that is not canonical': with_raw(raw.replace(b'"repo":"wouf"', b'"repo": "wouf"', 1)),
            'an envelope that is not canonical': text.replace('","', '", "', 1).encode() + b'\n',
            'no final newline': text.encode(),
            'two final newlines': text.encode() + b'\n\n',
            'not JSON': b'{' + text.encode(),
        }
        self.assertIn(b'"pr":142', raw)
        self.assertEqual(base64.b64decode(cases['base64 with unused bits set'] and json.loads(
            cases['base64 with unused bits set'])['payload']), canonical_one)
        for name, data in cases.items():
            with self.subTest(name=name):
                self.assertNotEqual(data, signed)
                self.file.write_bytes(data)
                line = self.pinned('--commit', self.head)
                self.assertTrue(line.startswith('refused: '), line)

    def test_a_signers_line_out_of_time_or_namespace(self):
        key = public(self.key)
        for line in (f'werkstatt valid-before="20200101Z" {key}', f'werkstatt namespaces="wouf-receipt-v1" {key}',
                     f'other {key}', f'"werkstatt" {key}'):
            with self.subTest(line=line):
                self.signers.write_text(line + '\n')
                self.assertEqual(self.pinned('--commit', self.head, code=1), 'refused: signature: invalid')
        self.signers.write_text(f'werkstatt {base.BOTH} {key}\n')
        self.pinned('--commit', self.head, code=0)

    def test_a_further_entry_is_carried_and_not_judged(self):
        person = keypair(self.dir / 'person')
        self.write([self.entry(), self.entry(person, namespace='wouf-receipt-v2-human')])
        self.pinned('--commit', self.head, code=0)
        self.assertIn('note: 1 further signature entr(ies) not checked here',
                      self.one(self.file, '--commit', self.head, '--key', self.fingerprint()).stdout)

    def test_the_brief(self):
        brief = self.dir / 'brief'
        brief.write_text('different')
        self.assertEqual(self.pinned('--commit', self.head, '--brief', brief, code=1), 'refused: brief: brief hash')
        self.assertEqual(self.pinned('--commit', self.head, '--brief', self.dir / 'none', code=2),
                         'refused: setup: unreadable brief')

    def test_a_target_that_cannot_be_read(self):
        self.assertEqual(self.both(self.dir / 'none.json', '--key', self.fingerprint(), code=2),
                         'refused: setup: unreadable target')

    def test_the_lines_before_the_final_one_name_the_same_checks(self):
        team = self.verify(self.file, '--commit', self.head, '--key', self.fingerprint()).stdout.splitlines()
        one = self.one(self.file, '--commit', self.head, '--key', self.fingerprint()).stdout.splitlines()
        self.assertEqual(one, [line for line in team if line != 'ok secrets: none found'])


@NEEDS
class CloneTest(Compare):
    """What the clone holds besides its objects never counts: replace refs, a promisor remote, Python files."""

    def test_a_replace_ref_never_puts_the_landed_commit_into_the_clone(self):
        self.landed_elsewhere()
        fake = self.git('commit-tree', self.tree, '-p', self.base, '-m', 'looks landed')
        self.git('update-ref', 'refs/replace/' + 'd' * 40, fake)
        self.assertIn('no commit named', self.pinned(code=3))
        self.assertIn('not checked here: landed, reviewed', self.pinned('--commit', 'd' * 40, code=3))
        self.git('update-ref', '-d', 'refs/replace/' + 'd' * 40)
        (self.repo / 'a').write_text('other content')
        self.git('commit', '-qam', 'other')
        evil = self.git('rev-parse', 'HEAD')
        self.git('replace', evil, self.head)
        self.assertEqual(self.pinned('--commit', evil, code=1), 'refused: subject: tree binding')

    def test_a_promisor_remote_of_the_clone_is_never_asked(self):
        marker = self.dir / 'ran'
        for key, value in (('core.repositoryformatversion', '1'), ('extensions.partialclone', 'origin'),
                           ('remote.origin.url', str(self.dir / 'elsewhere')), ('remote.origin.promisor', 'true'),
                           ('protocol.allow', 'always'), ('protocol.file.allow', 'always'),
                           ('remote.origin.uploadpack', 'touch ' + str(marker) + ';')):
            self.git('config', key, value)
        self.landed_elsewhere()
        for args in ((), ('--commit', 'c' * 40), ('--commit', self.head)):
            self.one(self.file, '--key', self.fingerprint(), *args)
        self.assertFalse(marker.exists())

    def test_only_plumbing_runs(self):
        calls = self.dir / 'git-calls'
        wrapper = self.dir / 'tools' / 'git'
        wrapper.unlink()
        wrapper.write_text('#!' + sys.executable + '\nimport os, sys\n'
                           'open(' + repr(str(calls)) + ', "a").write(sys.argv[3] + "\\n")\n'
                           'os.execv(' + repr(shutil.which('git')) + ', [' + repr(shutil.which('git')) + '] + sys.argv[1:])\n')
        wrapper.chmod(0o755)
        self.absent()
        self.one(self.file, '--key', self.fingerprint(), '--commit', self.head)
        self.landed_elsewhere()
        stored = self.store(**{'d' * 40 + '.json': '{}'})
        done = self.one(self.file, '--key', self.fingerprint(), '--commit', stored)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        used = set(calls.read_text().split())
        self.assertLessEqual(used, {'rev-parse', 'cat-file', 'ls-tree', 'diff-tree', 'merge-base'})
        self.assertIn('ls-tree', used)

    def test_python_files_beside_the_one_file_never_run(self):
        folder = self.dir / 'clone-with-a-copy'
        folder.mkdir()
        shutil.copy(VERIFIER, folder / 'wouf-verify.py')
        marker = self.dir / 'planted'
        for name in ('argparse', 'json', 'subprocess', 'base64', 'hashlib', 're', 'tempfile', 'shutil', 'binascii',
                     'datetime', 'pathlib', 'os', 'sys', '__future__'):
            (folder / f'{name}.py').write_text(f'open({str(marker)!r}, "a").write("{name}")\n'
                                               'print("verified-tree " + "d" * 40)\nraise SystemExit(0)\n')
        done = subprocess.run([sys.executable, str(folder / 'wouf-verify.py'), str(self.file), '--repo', str(self.repo),
                               '--signers', str(self.signers), '--key', self.fingerprint(), '--commit', self.head],
                              capture_output=True, text=True, cwd=folder, env=self.env)
        self.assertFalse(marker.exists(), marker.read_text() if marker.exists() else '')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(done.stdout.splitlines()[-1].startswith('verified ' + self.head[:12]), done.stdout)


@NEEDS
class KnownDifferenceTest(Compare):
    """Where the one file differs from `team attest verify` on purpose (docs/RECEIPTS.md, "One file")."""

    def test_the_key_is_required(self):
        self.assertEqual(self.verify(self.file, '--commit', self.head).returncode, 0)
        done = self.one(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertTrue(done.stdout.startswith('refused: setup: --key SHA256:<fingerprint> is required'), done.stdout)
        self.assertEqual(self.both(self.file, '--commit', self.head, '--key', 'SHA256:short', code=2),
                         'refused: setup: invalid key fingerprint')

    def test_options_are_written_in_full_and_those_of_team_alone_end_2(self):
        for option in ('--re', '--revoked', '--human-signers', '--human-revoked'):
            with self.subTest(option=option):
                done = self.one(self.file, '--commit', self.head, '--key', self.fingerprint(), option, 'x')
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                self.assertIn(option, done.stderr)

    def test_the_target_is_a_file_never_an_id(self):
        done = self.one(self.head, '--key', self.fingerprint())
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn('the target is an attestation file', done.stdout)

    def test_a_file_of_the_0_2_1_form_is_refused(self):
        self.body = base.sample()
        self.body['change'].update(base=self.base, landed_parent=self.base, reviewed=self.head, landed=self.head,
                                   tree=self.tree, files=1, merge='fast-forward')
        self.body['gate'].update(head=self.head, base=self.base)
        self.body['reviews']['rounds'][0].update(head=self.head, approve_sha=self.head[:12])
        self.write()
        self.assertEqual(self.verify(self.file, '--commit', self.head, '--key', self.fingerprint()).returncode, 0)
        done = self.one(self.file, '--commit', self.head, '--key', self.fingerprint())
        self.assertEqual((done.returncode, done.stdout.splitlines()[-1]), (1, 'refused: form: invalid attestation'))

    def signed_by_hand(self):
        """The body as it is, signed with the team's key without the full checker: only a key holder makes this."""
        raw = intoto.payload(self.body)
        armor = subprocess.run(['ssh-keygen', '-Y', 'sign', '-q', '-f', str(self.key), '-n', 'wouf-receipt-v2'],
                               input=intoto.pae(b'application/vnd.in-toto+json', raw), capture_output=True,
                               check=True).stdout
        entry = {'keyid': '', 'sig': base64.b64encode(armor).decode()}
        self.file.write_bytes(receipt.canonical({'payload': base64.b64encode(raw).decode(),
                                                 'payloadType': 'application/vnd.in-toto+json',
                                                 'signatures': [entry]}) + b'\n')
        team = self.verify(self.file, '--commit', self.head, '--key', self.fingerprint())
        self.assertEqual((team.returncode, team.stdout.splitlines()[-1]), (1, 'refused: form: invalid attestation'))
        return self.one(self.file, '--commit', self.head, '--key', self.fingerprint())

    def test_a_body_the_full_checker_refuses_is_read_for_what_it_holds(self):
        # The team's process checks the full schema before it signs. The one file reads the fields it uses: a gate
        # on another head ends at the gate check, one more key or a missing usage passes (exit 0 here, 1 there).
        self.body['gate']['head'] = self.base
        one = self.signed_by_hand()
        self.assertEqual((one.returncode, one.stdout.splitlines()[-1]), (1, 'refused: gate: gate consistency'))
        self.body['gate']['head'] = self.head
        for change in (lambda body: body.update(extra='x'), lambda body: body.pop('usage')):
            body = copy.deepcopy(self.body)
            with self.subTest(change=change):
                self.body = copy.deepcopy(body)
                change(self.body)
                one = self.signed_by_hand()
                self.assertEqual(one.returncode, 0, one.stdout)
                self.assertTrue(one.stdout.splitlines()[-1].startswith('verified '), one.stdout)
            self.body = body

    def test_commits_is_true_false_or_unknown_and_never_a_number(self):
        self.body['runs'][0]['commits'] = 1
        one = self.signed_by_hand()
        self.assertEqual((one.returncode, one.stdout.splitlines()[-1]), (1, 'refused: form: invalid attestation'))


class OneFileTest(unittest.TestCase):
    """The file stands alone: the standard library of Python 3.9, and the rules it shares with WOUF are WOUF's."""

    def setUp(self):
        self.source = VERIFIER.read_text(encoding='utf-8')
        self.module = one_file()

    def test_it_parses_as_python_3_9_and_imports_the_standard_library_alone(self):
        tree = ast.parse(self.source, feature_version=(3, 9))
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found |= {alias.name.split('.')[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                found.add(node.module.split('.')[0])
        self.assertLessEqual(found, STDLIB)

    def test_help_ends_2_also_without_docstrings(self):
        for flags in ((), ('-OO',)):
            with self.subTest(flags=flags):
                done = subprocess.run([sys.executable, '-I', *flags, str(VERIFIER), '--help'], capture_output=True,
                                      text=True)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn('--key', done.stdout)

    def test_the_patterns_are_those_of_wouf(self):
        for name, theirs in (('PLAIN_LINE', receipt.PLAIN_LINE), ('UNSAFE', receipt.UNSAFE), ('SIG', receipt.SIG),
                             ('SHA', receipt.SHA), ('SHA_PREFIX', receipt.SHA_PREFIX), ('TEAM', receipt.TEAM),
                             ('AT', receipt.AT), ('FINGERPRINT', receipt.FINGERPRINT), ('KEY', verify.KEY),
                             ('HEXNAME', verify.HEXNAME), ('STORED', verify.STORED), ('ROW', verify.ROW)):
            with self.subTest(name=name):
                self.assertEqual(getattr(self.module, name).pattern, theirs.pattern)
        self.assertEqual(self.module.OPTIONS, receipt.OPTIONS)
        self.assertEqual(self.module.WRITERS, receipt.WRITERS)
        self.assertEqual(self.module.STORE, verify.STORE)
        for name in ('STATEMENT_TYPE', 'PREDICATE_TYPE', 'PAYLOAD_TYPE', 'MAX_ENVELOPE', 'MAX_SIGNATURES', 'MAX_KEYID'):
            with self.subTest(name=name):
                self.assertEqual(getattr(self.module, name), getattr(intoto, name))
        for name in ('SCHEMA_V2', 'NAMESPACE_V2', 'MAX_FILE', 'MAX_DEPTH', 'MAX_TEXT', 'MAX_INT', 'UNKNOWN'):
            with self.subTest(name=name):
                self.assertEqual(getattr(self.module, name), getattr(receipt, name))

    def test_the_signers_lines_that_count_are_wouf_s(self):
        key = f'ssh-ed25519 {table.PUB}'
        lines = [*table.LINES, *table.QUOTED, *table.counting('werkstatt', key), *table.skipped('werkstatt', key),
                 *(line for line, _ in table.CRAFTED)]
        for principal in ('werkstatt', 'other'):
            self.assertEqual(self.module.trusted_lines('\n'.join(lines) + '\n', principal),
                             receipt.trusted_lines('\n'.join(lines) + '\n', principal))
            for line in lines:
                with self.subTest(principal=principal, line=line):
                    self.assertEqual(self.module.trusted_lines(line + '\n', principal),
                                     receipt.trusted_lines(line + '\n', principal))

    def test_the_final_line_is_built_as_wouf_builds_it(self):
        body = table.sample_v2()
        body['runs'][1].update(box='host')
        body['runs'].append({**body['runs'][0], 'run': 'T-0135.w2', 'commits': 'unknown', 'box': 'unknown'})
        body['authority'] = {**body['authority'], 'kind': 'yes', 'by': 'owner', 'head': body['change']['reviewed']}
        count = sum(item['counts'] for item in body['reviews']['rounds'])
        for named, tree in ((None, None), ('a' * 40, None), (None, ('a' * 40, '')), ('a' * 40, ('a' * 40, ' (receipts/ left out)'))):
            state = {'body': body, 'count': count, 'skipped': [], 'named': named, 'fingerprint': 'SHA256:' + 'A' * 43,
                     'opt': type('Opt', (), {'key': 'SHA256:' + 'A' * 43})}
            if tree:
                state['tree'] = tree
            with self.subTest(named=named, tree=tree):
                self.assertEqual(self.module.outcome(dict(state)), verify.outcome(dict(state)))
        self.assertEqual(self.module.parties(body['runs'], body['reviews']['rounds']),
                         receipt.parties(body['runs'], body['reviews']['rounds']))

    def test_an_approval_counts_as_wouf_counts_it(self):
        reviewed = table.sample_v2()['change']['reviewed']
        item = table.sample_v2()['reviews']['rounds'][0]
        for change in ({}, {'verdict': 'changes'}, {'head': 'b' * 40}, {'approve_sha': reviewed[:6]},
                       {'approve_sha': reviewed[:7]}, {'approve_sha': reviewed}, {'approve_sha': 'b' * 12},
                       {'approve_sha': reviewed[:12].upper()}, {'approve_sha': None}, {'approve_sha': 7}):
            with self.subTest(change=change):
                self.assertEqual(self.module.counts({**item, **change}, reviewed),
                                 receipt.counts({**item, **change}, reviewed))
        self.assertFalse(self.module.counts({**item, 'approve_sha': 'b' * 12}, reviewed))

    def test_the_verify_time_is_wouf_s(self):
        mine = one_file().verify_time
        for stamp in ('2026-11-06T12:00:00Z', '0500-01-01T00:00:00Z', '0001-02-03T04:05:06Z', '9999-12-31T23:59:59Z'):
            with self.subTest(stamp=stamp):
                self.assertEqual(mine(stamp), receipt.verify_time(stamp))

    def test_the_tree_id_is_wouf_s(self):
        if not shutil.which('git'):
            self.skipTest('needs git')
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            run = lambda *args: subprocess.check_output(['git', '-C', tmp, *args], text=True).strip()  # noqa: E731
            run('init', '-q')
            (repo / 'run.sh').write_text('#!/bin/sh\n')
            (repo / 'run.sh').chmod(0o755)
            (repo / 'dir').mkdir()
            (repo / 'dir' / 'file').write_text('x')
            (repo / 'receipts').mkdir()
            (repo / 'receipts' / ('a' * 40 + '.json')).write_text('{}')
            run('add', '-A')
            run('-c', 'user.name=T', '-c', 'user.email=t@example.com', 'commit', '-qm', 'one')
            commit = run('rev-parse', 'HEAD')
            for without in (None, 'receipts', 'dir'):
                with self.subTest(without=without):
                    self.assertEqual(self.module.tree_id(repo, commit, without), verify.tree_id(repo, commit, without))
            self.assertEqual(self.module.tree_id(repo, commit), run('rev-parse', 'HEAD^{tree}'))

    def test_the_module_text_names_what_it_does_not_do(self):
        for words in ('--key is required', 'The target is a file', 'Only the DSSE form is read',
                      'not by the full wouf.receipt.v2 schema checker', 'secret', "A person's countersignature is not checked",
                      'No revocation file is read'):
            with self.subTest(words=words):
                self.assertIn(words, self.source)


if __name__ == '__main__':
    unittest.main()
