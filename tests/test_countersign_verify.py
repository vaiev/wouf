"""Tests for `team attest verify --human-signers FILE [--human-revoked FILE]` (REL022 T-N): a person's countersignature
is checked against the signers file of whoever verifies. An entry is a countersignature because it verified under the
namespace wouf-receipt-v2-human for a name of that file, never by its place or keyid; the team's key is never a
person's; `--key` names the team's key alone; a signers file inside the project, the team folder or the repository
folder is refused as a mistake. The command line is run as a reader runs it; the signatures are made by ssh-keygen
itself, as a person makes them."""
import ast
import base64
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from tests.test_receipt import crafted_lines, keypair, public, receipt, sample  # noqa: E402
from tests.test_verify import MARK, ROOT, TEAM, V2_LINE, Dsse, Fixture  # noqa: E402
from tests.test_countersign import Counter  # noqa: E402

from teamlib import verify  # noqa: E402

HUMAN, V2 = 'wouf-receipt-v2-human', 'wouf-receipt-v2'
ONLY = f'namespaces="{HUMAN}"'
NOTE = 'note: countersignature present, no human signers given'
DOCS = ROOT / 'docs' / 'RECEIPTS.md'
SECTION = "A person's countersignature"


def setUpModule():
    isolate_wouf_env(secret_store=True)


def rewrapped(entry):
    """The same signature with its armor wrapped at another column: another sig value, the same key and bytes."""
    armor = base64.b64decode(entry['sig']).decode()
    blob = ''.join(armor.split('\n')[1:-2])
    again = '-----BEGIN SSH SIGNATURE-----\n' + '\n'.join(blob[i:i + 64] for i in range(0, len(blob), 64)) \
        + '\n-----END SSH SIGNATURE-----\n'
    return {'keyid': '', 'sig': base64.b64encode(again.encode()).decode()}


@unittest.skipUnless(shutil.which('ssh-keygen') and shutil.which('git'), 'needs git and ssh-keygen')
class Human(Dsse):
    """The DSSE fixture, countersigned by a person (owner) whose key and signers file lie outside the repository,
    the team folder and the project."""

    def setUp(self):
        super().setUp()
        self.human = keypair(self.dir / 'human')
        self.people = self.dir / 'people'
        self.people.write_text(f'owner {ONLY} {public(self.human)}\n')
        self.team = self.entry()
        self.write([self.team, self.counter()])

    def counter(self, key=None, **more):
        return self.entry(key or self.human, **{'namespace': HUMAN, **more})

    def check(self, *args, people=None):
        return self.verify(self.file, '--commit', self.head, '--human-signers', people or self.people, *args)

    def ok(self, *args, people=None):
        """The lines of a run that ends verified, exit 0."""
        done = self.check(*args, people=people)
        self.assertEqual((done.returncode, done.stderr), (0, ''), done.stdout + done.stderr)
        self.assertTrue(done.stdout.splitlines()[-1].startswith('verified '), done.stdout)
        return done.stdout.splitlines()

    def line(self, key=None, names='owner'):
        return f'ok countersignature: key {self.fingerprint(key or self.human)}, listed as {names} in your signers file'

    def bad(self, *args, detail='untrusted, revoked or invalid countersignature', people=None):
        """The lines of a run that ends FAIL countersignature, exit 1, with one refused line and no verdict."""
        done = self.check(*args, people=people)
        self.assertEqual((done.returncode, done.stderr), (1, ''), done.stdout + done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[-2:], ['FAIL countersignature: ' + detail, 'refused: countersignature: ' + detail])
        self.assertEqual(sum(line.startswith('refused: ') for line in lines), 1)
        self.assertFalse(any(line.startswith(('verified', 'partial', 'ok countersignature')) for line in lines), lines)
        return lines

    def setup_error(self, *args, text):
        done = self.verify(self.file, '--commit', self.head, *args)
        self.assertEqual((done.returncode, done.stderr), (2, ''), done.stdout + done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith('refused: setup: '), lines)
        self.assertIn(text, lines[0])
        return lines[0]


class GoodTest(Human):
    def test_a_countersignature_by_a_listed_key_is_printed_with_its_fingerprint_and_name(self):
        lines = self.ok()
        self.assertEqual(lines[:4], ['ok form: canonical attestation', 'ok secrets: none found',
                                     'ok signature: ' + self.fingerprint(), self.line()])
        self.assertEqual(sum(line.startswith('ok countersignature') for line in lines), 1)
        self.assertFalse(any(line.startswith(('note', 'skip countersignature')) for line in lines), lines)
        self.assertTrue(lines[-1].endswith(V2_LINE + '; countersigned by 1 key(s) of your signers file'), lines[-1])
        self.assertIn(f'signed by werkstatt key {self.fingerprint()};', lines[-1])
        self.assertNotIn(self.fingerprint(self.human), lines[-1])  # the final line names the team's key alone

    def test_an_entry_is_a_countersignature_by_verifying_never_by_place_or_keyid(self):
        other = keypair(self.dir / 'other')
        team, human = self.fingerprint(), self.fingerprint(self.human)
        for entries in ([self.counter(), self.team],  # the person's entry first
                        [self.counter(keyid=team), self.entry(keyid=human)],  # each keyid names the other's key
                        [self.counter(keyid=MARK), self.entry(keyid=self.fingerprint(other))]):
            with self.subTest(keyids=[entry['keyid'] for entry in entries]):
                self.write(entries)
                lines = self.ok('--key', team)
                self.assertIn('ok signature: ' + team, lines)
                self.assertIn(self.line(), lines)
                self.assertNotIn(MARK, '\n'.join(lines))
                self.assertNotIn(self.fingerprint(other), '\n'.join(lines))

    def test_the_fingerprint_is_of_the_key_that_verified_and_distinct_keys_are_counted(self):
        second = keypair(self.dir / 'second')
        self.people.write_text(f'owner {ONLY} {public(self.human)}\nsecurity-lead {ONLY} {public(second)}\n')
        self.write([self.counter(second), self.team, self.counter()])
        lines = self.ok()
        self.assertEqual([line for line in lines if line.startswith('ok countersignature')],
                         sorted([self.line(), self.line(second, 'security-lead')]))
        self.assertIn('; countersigned by 2 key(s) of your signers file', lines[-1])
        # One key twice (the same signature in another armor) is one countersigner, not two.
        first = self.counter()
        self.write([self.team, first, rewrapped(first)])
        lines = self.ok()
        self.assertEqual([line for line in lines if line.startswith('ok countersignature')], [self.line()])
        self.assertIn('; countersigned by 1 key(s) of your signers file', lines[-1])
        # One key under two names of the file is one key, and both names are said.
        self.people.write_text(f'owner,cto {ONLY} {public(self.human)}\nboard {ONLY} {public(self.human)}\n')
        self.write([self.team, first])
        self.assertIn(self.line(names='board, cto, owner'), self.ok())

    def test_the_time_rule_is_the_bodys_time(self):
        key = public(self.human)  # the body's signed_at is 2026-11-06T12:00:00Z
        self.people.write_text(f'owner valid-before="20261106120000Z",{ONLY} {key}\n')  # long expired today
        self.assertIn(self.line(), self.ok())
        self.people.write_text(f'owner valid-before="20261106115959Z",{ONLY} {key}\n')
        self.bad()
        self.people.write_text(f'owner valid-after="20261106120001Z",{ONLY} {key}\n')
        self.bad()
        self.people.write_text(f'owner valid-after="20261106120000Z",{ONLY} {key}\n')
        self.assertIn(self.line(), self.ok())

    def test_a_tree_match_and_a_partial_result_name_the_countersigners_too(self):
        partial = self.check_file_alone()
        self.assertEqual(partial.returncode, 3, partial.stdout)
        self.assertIn(self.line(), partial.stdout.splitlines())
        self.assertTrue(partial.stdout.splitlines()[-1].endswith('; countersigned by 1 key(s) of your signers file'))
        self.absent(landed='b' * 40)
        self.write([self.entry(), self.counter()])
        done = self.check('--key', self.fingerprint())
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        last = done.stdout.splitlines()[-1]
        self.assertTrue(last.startswith('verified-tree ' + self.head), last)
        self.assertTrue(last.endswith('; countersigned by 1 key(s) of your signers file'), last)

    def check_file_alone(self):
        return self.verify(self.file, '--human-signers', self.people)  # no commit named: the subject is not checked


class BadTest(Human):
    def test_an_entry_that_is_no_countersignature_by_a_listed_key_fails(self):
        other = keypair(self.dir / 'other')
        junk = {'keyid': '', 'sig': base64.b64encode(b'no signature').decode()}
        changed = self.pae({**self.body, 'repo': 'wouh'})
        for name, entry in (('a key the file does not list', self.counter(other)),
                            ('the team\'s namespace', self.entry(self.human)),
                            ('the namespace of 0.2.1', self.counter(namespace='wouf-receipt-v1')),
                            ('federation\'s namespace', self.counter(namespace='wouf-a2a')),
                            ('the payload without the PAE', self.counter(data=self.payload())),
                            ('another attestation\'s bytes', self.counter(data=changed)),
                            ('no signature', junk)):
            with self.subTest(name=name):
                self.write([self.team, entry])
                self.bad()
                self.write([self.team, self.counter(), entry])  # a good one beside it does not help
                self.bad()
                self.write([entry, self.counter(), self.team])
                self.bad()

    def payload(self):
        return verify.intoto.payload(self.body)

    def test_a_name_the_file_lists_otherwise_does_not_count(self):
        key = public(self.human)
        rsa = keypair(self.dir / 'rsa', 'rsa')
        for name, text in (('another namespace', f'owner namespaces="{V2}" {key}\n'),
                           ('federation alone', f'owner namespaces="wouf-a2a" {key}\n'),
                           ('a certificate authority', f'owner cert-authority,{ONLY} {key}\n'),
                           ('a pattern, no name', f'own* {ONLY} {key}\n'),
                           ('a negated name', f'owner,!owner {ONLY} {key}\n'),
                           ('a comment', f'# owner {ONLY} {key}\n'),
                           ('a single quote in the line', f"owner {ONLY} {key} owner's key\n"),
                           ('a backslash in the line', f'owner {ONLY} {key} owner\\key\n'),
                           ('an empty file', '')):
            with self.subTest(name=name):
                self.people.write_text(text)
                self.bad()
        self.people.write_text(f'owner {ONLY} {public(rsa)}\n')  # only a plain Ed25519 key countersigns
        self.write([self.team, self.counter(rsa)])
        self.bad()
        # DECISIONS 28: lines from which ssh-keygen reads the RSA key and accepts this entry; none has the one form.
        for line in crafted_lines('other', HUMAN, key, public(rsa), key, 'owner'):
            with self.subTest(line=line[:30]):
                self.people.write_text(line + '\n')
                self.bad()

    def test_the_teams_own_key_is_never_a_persons(self):
        # The verifier's file lists the team's key as a person's, and that key signed under the human namespace.
        self.people.write_text(f'owner {ONLY} {public(self.key)}\n')
        self.write([self.team, self.counter(self.key)])
        lines = self.bad(detail="the team's own key")
        self.assertIn('ok signature: ' + self.fingerprint(), lines)
        self.people.write_text(f'owner {ONLY} {public(self.key)}\nowner {ONLY} {public(self.human)}\n')
        self.write([self.team, self.counter(self.key), self.counter()])  # also beside a person's
        self.bad(detail="the team's own key")

    def test_without_a_countersignature_the_option_fails(self):
        self.write([self.team])
        self.bad(detail='none present')
        v1 = Fixture.__dict__['write']
        self.body = sample()  # a file of 0.2.1 holds one signature and never a countersignature
        self.body['change'].update(base=self.base, landed_parent=self.base, reviewed=self.head, landed=self.head,
                                   tree=self.tree, files=1, merge='fast-forward')
        self.body['gate'].update(head=self.head, base=self.base)
        self.body['reviews']['rounds'][0].update(head=self.head, approve_sha=self.head[:12])
        v1(self)
        self.assertEqual(self.verify(self.file, '--commit', self.head).returncode, 0)
        self.bad(detail='none present')

    def test_a_revoked_key_fails_and_a_revocation_file_that_is_no_file_is_a_setup_error(self):
        revoked = self.dir / 'human-revoked'
        revoked.write_text(Path(str(self.human) + '.pub').read_text())
        self.bad('--human-revoked', revoked)
        other = keypair(self.dir / 'other')
        revoked.write_text(Path(str(other) + '.pub').read_text())
        self.assertIn(self.line(), self.ok('--human-revoked', revoked))
        # --revoked is the team's list: the person's key there changes nothing, the team's key there fails as before.
        revoked.write_text(Path(str(self.human) + '.pub').read_text())
        self.assertIn(self.line(), self.ok('--revoked', revoked))
        team = self.dir / 'team-revoked'
        team.write_text(Path(str(self.key) + '.pub').read_text())
        self.assertIn(self.line(), self.ok('--human-revoked', team))
        # A revocation file that is given and is no file is a setup fault (the lead's ruling on pull request 205):
        # it is never passed over, as a missing --revoked file is since 0.2.1.
        (self.dir / 'dangling').symlink_to(self.dir / 'nowhere')
        for name in (self.dir / 'none', self.dir / 'dangling', self.dir, '', 'x' * 300, 'x' * 5000, 'a/' * 3000):
            with self.subTest(name=str(name)[:40]):
                self.setup_error('--human-signers', self.people, '--human-revoked', name,
                                 text='--human-revoked names no file that can be read')
        revoked.write_text('no key\n')  # a file ssh-keygen cannot read as a revocation list: nothing verifies
        self.bad('--human-revoked', revoked)

    def test_key_names_the_teams_key_and_never_a_countersigners(self):
        done = self.check('--key', self.fingerprint(self.human))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[-2:], ['FAIL signature: key pin', 'refused: signature: key pin'])
        self.assertFalse(any('countersignature' in line for line in lines), lines)
        self.assertIn(self.line(), self.ok('--key', self.fingerprint()))
        # The person's key signed as the team would: it is no team signature, pinned or not.
        self.signers.write_text(f'werkstatt {public(self.key)}\n')
        self.write([self.entry(self.human), self.counter()])
        done = self.check('--key', self.fingerprint(self.human))
        self.assertEqual(done.returncode, 1)
        self.assertIn('FAIL signature: untrusted or invalid signature', done.stdout.splitlines())


class NoteTest(Human):
    def plain(self):
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.stderr, '')
        return done.returncode, done.stdout.splitlines()

    def test_without_the_option_one_note_line_says_a_countersignature_is_there(self):
        code, lines = self.plain()
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines.count(NOTE), 1)
        self.assertEqual(lines.index(NOTE), 3)  # after ok signature, and no line of the check list
        self.assertFalse(any(line.startswith(('ok', 'skip', 'FAIL', 'refused')) and 'countersign' in line
                             for line in lines), lines)
        self.assertTrue(lines[-1].startswith('verified '), lines[-1])  # not partial for that reason
        self.assertTrue(lines[-1].endswith(V2_LINE), lines[-1])  # and the final line says nothing of it
        self.assertNotIn(self.fingerprint(self.human), '\n'.join(lines))  # nobody's key is named unchecked

    def test_the_note_is_given_once_and_says_nothing_about_who(self):
        other = keypair(self.dir / 'other')
        self.write([self.counter(other, keyid=MARK), self.team, self.counter()])  # two, one by a key nobody lists
        code, lines = self.plain()
        self.assertEqual((code, lines.count(NOTE)), (0, 1), lines)
        self.assertNotIn(MARK, '\n'.join(lines))
        self.assertNotIn(self.fingerprint(other), '\n'.join(lines))

    def test_no_note_without_a_signature_under_the_human_namespace(self):
        other = keypair(self.dir / 'other')
        junk = {'keyid': HUMAN, 'sig': base64.b64encode(b'no signature').decode()}
        for name, entries in (('the team alone', [self.team]),
                              ('a further entry that is no signature', [self.team, junk]),
                              ('another key under the team\'s namespace', [self.team, self.entry(other)]),
                              ('a signature under the human namespace over other bytes',
                               [self.team, self.counter(data=self.pae({**self.body, 'repo': 'wouh'}))]),
                              ('one under federation\'s namespace', [self.team, self.counter(namespace='wouf-a2a')])):
            with self.subTest(name=name):
                self.write(entries)
                code, lines = self.plain()
                self.assertEqual(code, 0, lines)
                self.assertFalse(any('countersign' in line for line in lines), lines)

    def test_no_note_before_a_refused_signature(self):
        self.write([self.counter()])  # a person's signature alone: no team signature, so nothing else is said
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 1)
        self.assertNotIn('countersign', done.stdout)


class TripwireTest(Human):
    def test_a_signers_file_in_the_repository_the_team_folder_or_the_project_is_refused(self):
        text = self.people.read_text()
        (self.repo / 'sub').mkdir()
        (self.dir / 'elsewhere').mkdir()
        (self.dir / 'elsewhere' / 'link').symlink_to(self.repo / 'sub')
        inside = {'the repository': self.repo / 'people', 'a folder of it': self.repo / 'sub' / 'people',
                  'its git folder': self.repo / '.git' / 'people', 'the team folder': self.dir / 'team' / 'people',
                  'a link that leads into it': self.dir / 'elsewhere' / 'link' / 'people'}
        for name, path in inside.items():
            with self.subTest(name=name):
                path.write_text(text)
                line = self.setup_error('--human-signers', path, text='--human-signers must be outside ')
                self.assertNotIn(str(self.dir), line)
        (self.repo / 'out').symlink_to(self.people)  # a link in the repository that leads out of it: as written
        self.setup_error('--human-signers', self.repo / 'out', text='--human-signers must be outside ')
        golden = ROOT / 'tests' / 'golden' / 'allowed_signers'  # the project the pack lies in
        self.assertIn('the project', self.setup_error('--human-signers', golden, text='must be outside '))
        self.assertIn(self.line(), self.ok())  # and the file outside all of them is taken

    def test_the_current_folder_is_the_repository_where_no_repo_is_given(self):
        (self.repo / 'people').write_text(self.people.read_text())
        env = {**os.environ, 'WOUF_TEAM_DIR': str(self.dir / 'team')}
        for people, code in (('people', 2), ('./people', 2), (str(self.repo / 'people'), 2), (str(self.people), 0)):
            done = subprocess.run([sys.executable, str(TEAM), 'verify', str(self.file), '--commit', self.head,
                                   '--signers', str(self.signers), '--human-signers', people],
                                  capture_output=True, text=True, env=env, cwd=self.repo)
            self.assertEqual(done.returncode, code, people + done.stdout + done.stderr)

    def test_the_repository_counts_as_it_is_written_and_where_it_resolves(self):
        (self.repo / 'people').write_text(self.people.read_text())
        (self.repo / 'out').symlink_to(self.people)
        (self.dir / 'clone').symlink_to(self.repo)  # --repo names the repository through a link
        env = {**os.environ, 'WOUF_TEAM_DIR': str(self.dir / 'team')}
        for people, code in ((self.repo / 'people', 2),  # in the folder the link resolves to
                             (self.dir / 'clone' / 'people', 2),
                             (self.dir / 'clone' / 'out', 2),  # under the name as written, though it leads out
                             (self.people, 0)):
            done = subprocess.run([sys.executable, str(TEAM), 'verify', str(self.file), '--commit', self.head,
                                   '--repo', str(self.dir / 'clone'), '--signers', str(self.signers),
                                   '--human-signers', str(people)], capture_output=True, text=True, env=env)
            self.assertEqual(done.returncode, code, str(people) + done.stdout + done.stderr)

    def test_the_path_is_expanded_once_and_check_and_read_use_that_path(self):
        # A folder literally named ~ in the current folder, beside a home that holds another file of the same name.
        home, cwd = self.dir / 'home', self.dir / 'cwd'
        other = keypair(self.dir / 'other')
        for folder in (home, cwd / '~', self.repo / 'home'):
            folder.mkdir(parents=True)
        (home / 'people').write_text(self.people.read_text())
        (cwd / '~' / 'people').write_text(f'owner {ONLY} {public(other)}\n')  # would fail the countersignature
        revoked = Path(str(self.human) + '.pub').read_text()
        (cwd / '~' / 'revoked').write_text(revoked)  # would revoke the person's key

        def run(home, *args):
            env = {**os.environ, 'WOUF_TEAM_DIR': str(self.dir / 'team'), 'HOME': str(home)}
            return subprocess.run([sys.executable, str(TEAM), 'verify', str(self.file), '--commit', self.head,
                                   '--repo', str(self.repo), '--signers', str(self.signers), *args],
                                  capture_output=True, text=True, env=env, cwd=cwd)

        done = run(home, '--human-signers', '~/people')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(self.line(), done.stdout.splitlines())
        (home / 'revoked').write_text(Path(str(other) + '.pub').read_text())
        done = run(home, '--human-signers', '~/people', '--human-revoked', '~/revoked')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        (home / 'revoked').write_text(revoked)
        self.assertEqual(run(home, '--human-signers', '~/people', '--human-revoked', '~/revoked').returncode, 1)
        # The check sees the expanded path too: a home inside the repository is inside the repository.
        (self.repo / 'home' / 'people').write_text(self.people.read_text())
        done = run(self.repo / 'home', '--human-signers', '~/people')
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn('--human-signers must be outside ', done.stdout)
        # A name that expands to nothing (no such user) is the relative path it spells, checked and read as that.
        (cwd / '~nobody-wouf').mkdir()
        (cwd / '~nobody-wouf' / 'people').write_text(self.people.read_text())
        done = run(home, '--human-signers', '~nobody-wouf/people')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # A home that itself begins with ~ would expand a second time: the path that is read is the one checked.
        (cwd / '~' / 'a').mkdir()
        (cwd / '~' / 'a' / 'people').symlink_to(self.repo / 'home' / 'people')  # read, it lies in the repository
        done = run('~/a', '--human-signers', '~/people')
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn('--human-signers must be outside ', done.stdout)

    def test_a_file_that_cannot_be_read_as_a_signers_file_is_a_setup_error(self):
        (self.dir / 'dangling').symlink_to(self.dir / 'nowhere')
        (self.dir / 'loop').symlink_to(self.dir / 'loop')
        for name in (self.dir / 'none', self.dir, self.dir / 'dangling', self.dir / 'loop', self.dir / ('x' * 300),
                     self.dir / ('x' * 5000), self.dir / ('a/' * 3000), '/dev/zero', '/dev/null'):
            with self.subTest(name=str(name)[-40:]):
                self.setup_error('--human-signers', name, text='--human-signers names no file that can be read')
        for name in ('', 'x' * 300):  # relative to the current folder, which here is the project: refused either way
            self.setup_error('--human-signers', name, text='--human-signers ')
        big = self.dir / 'big'
        big.write_text(self.people.read_text() + '# ' + 'x' * (64 * 1024) + '\n')
        self.setup_error('--human-signers', big, text='--human-signers is over 64 KiB')
        big.write_bytes(self.people.read_bytes() + b'\xff\n')
        self.setup_error('--human-signers', big, text='--human-signers names no file that can be read')
        key = public(self.human)
        big.write_text(''.join(f'n{n} {ONLY} {key}\n' for n in range(64)) + f'n0,n1 {ONLY} {key}\n')
        self.write([self.team, self.counter()])
        self.assertEqual(self.check(people=big).returncode, 0)  # 64 names, each once
        big.write_text(''.join(f'n{n} {ONLY} {key}\n' for n in range(65)))
        self.setup_error('--human-signers', big, text='--human-signers lists over 64 names')

    def test_each_option_is_given_once_and_the_revocation_file_only_with_the_signers(self):
        revoked = self.dir / 'human-revoked'
        revoked.write_text(Path(str(keypair(self.dir / 'other')) + '.pub').read_text())
        self.setup_error('--human-revoked', revoked, text='--human-revoked needs --human-signers')
        self.setup_error('--human-signers', self.people, '--human-signers', self.people, text='given once')
        self.setup_error('--human-signers', self.people, '--human-revoked', revoked, '--human-revoked', revoked,
                         text='given once')

    def test_the_tripwire_reads_no_team_config(self):
        (self.dir / 'team' / 'config.ini').write_text('[team\nno config at all\n')
        self.assertIn(self.line(), self.ok())


class SourceTest(unittest.TestCase):
    def setUp(self):
        self.tree = ast.parse((ROOT / '.agents' / 'bin' / 'teamlib' / 'verify.py').read_text())

    def function(self, name):
        [found] = [node for node in ast.walk(self.tree) if isinstance(node, ast.FunctionDef) and node.name == name]
        return found

    def test_the_tripwire_is_signer_under_and_asks_git_nothing(self):
        calls = {call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, 'id', '')
                 for call in ast.walk(self.function('inside')) if isinstance(call, ast.Call)}
        self.assertIn('under', calls)  # teamlib.signer.under: the path as written and where it resolves
        self.assertNotIn('git', calls)

    def test_stored_bytes_go_through_the_one_reader(self):
        # verify.py parses no JSON and decodes no base64 itself, and reads one byte over the cap at most.
        imports = [node for node in ast.walk(self.tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
        names = {alias.name for node in imports for alias in node.names}
        self.assertEqual(names & {'json', 'base64', 'binascii'}, set())
        self.assertIn('MAX_ENVELOPE + 1', ast.unparse(self.function('read_receipt')))

    def test_no_code_names_keyid(self):
        # keyid is hostile text of the stored bytes: verify.py names it in two docstrings and nowhere in its code.
        words = [str(getattr(node, 'value', '')) + getattr(node, 'id', '') + getattr(node, 'attr', '')
                 for node in ast.walk(self.tree) if isinstance(node, (ast.Constant, ast.Name, ast.Attribute))]
        self.assertEqual([word[:40] for word in words if 'keyid' in word and '\n' not in word], [])


@unittest.skipUnless(shutil.which('ssh-keygen') and shutil.which('git'), 'needs git and ssh-keygen')
class StoredTest(Counter):
    """What `team attest countersign` stored verifies with the same signers file (T-M's fixture)."""

    def human_line(self):
        out = subprocess.check_output(['ssh-keygen', '-l', '-f', str(self.human) + '.pub'], text=True)
        return f'ok countersignature: key {out.split()[1]}, listed as owner in your signers file'

    def test_a_stored_countersignature_verifies_with_the_persons_own_file(self):
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertNotIn('countersign', out)
        self.add()
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertIn(NOTE, out.splitlines())
        code, out = self.verify('--human-signers', str(self.trust))
        self.assertEqual(code, 0, out)
        self.assertIn(self.human_line(), out.splitlines())
        self.assertTrue(out.splitlines()[-1].startswith('verified '), out)
        # The store's own event is no evidence for verify: without it the same bytes verify the same.
        for path in (self.team / 'events').glob('*.jsonl'):
            path.unlink()
        self.assertEqual(self.verify('--human-signers', str(self.trust)), (code, out))

    def test_a_check_that_cannot_be_made_is_a_failed_one(self):
        self.add()
        for error in (OSError('no'), UnicodeError('no'), receipt.Refused('no')):
            with self.subTest(error=type(error).__name__), \
                    mock.patch.object(verify.intoto, 'human_key', side_effect=error):
                code, out = self.verify('--human-signers', str(self.trust))
                self.assertEqual(code, 1, out)
                self.assertEqual(out.splitlines()[-2:],
                                 ['FAIL countersignature: untrusted, revoked or invalid countersignature',
                                  'refused: countersignature: untrusted, revoked or invalid countersignature'])
        with mock.patch.object(verify, 'human_entry', side_effect=OSError('no')):  # the note alone is left out
            code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertNotIn('countersign', out)

    def test_the_documented_recipe_makes_a_signature_the_store_and_verify_accept(self):
        """docs/RECEIPTS.md, the person's recipe, run as written: jq, base64, printf and ssh-keygen, no WOUF code."""
        if not shutil.which('jq'):
            self.skipTest('needs jq')
        text = DOCS.read_text(encoding='utf-8')
        section = text[text.index(f'## {SECTION}\n'):]
        recipe = re.findall(r'```sh\n(.*?)```', section, flags=re.S)[0]  # the first block of the section
        for word in ('team ', 'python'):
            self.assertNotIn(word, recipe)
        work = self.root / 'person'
        work.mkdir()
        env = {'PATH': os.environ['PATH'], 'HOME': str(work), 'FILE': str(self.file), 'KEY': str(self.human),
               'MERGED': self.landed, 'REPO': str(self.repo)}
        done = subprocess.run(['sh', '-eu', '-c', recipe], cwd=work, env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual((work / 'pae').read_bytes(), self.pae)  # the bytes --payload prints
        body = self.kept.body
        said = done.stdout.split()
        for value in (body['task'], body['change']['landed'], body['change']['tree']):
            self.assertIn(value, said)
        self.assertEqual(said.count(body['change']['landed']), 2)  # read from the file, and from git
        self.assertEqual(said.count(body['change']['tree']), 2)
        self.assertNotIn('nothing signed', done.stdout)
        self.assertIn('countersignature added', self.add(sig_path=work / 'pae.sig'))
        code, out = self.verify('--human-signers', str(self.trust))
        self.assertEqual(code, 0, out)
        self.assertIn(self.human_line(), out.splitlines())
        # Another commit than the one the Statement names: the recipe signs nothing.
        (work / 'pae.sig').unlink()
        done = subprocess.run(['sh', '-eu', '-c', recipe], cwd=work, env={**env, 'MERGED': self.landed + '~1'},
                              capture_output=True, text=True)
        self.assertIn('nothing signed', done.stdout)
        self.assertFalse((work / 'pae.sig').exists())


class DocsTest(unittest.TestCase):
    def setUp(self):
        self.text = DOCS.read_text(encoding='utf-8')
        pieces = re.split(r'^## (.+)\n', self.text, flags=re.M)
        self.parts = dict(zip(pieces[1::2], pieces[2::2]))
        self.flat = {title: ' '.join(body.split()) for title, body in self.parts.items()}

    def test_the_section_holds_the_recipe_the_two_commands_and_the_limits(self):
        section = self.flat[SECTION]
        for words in ('jq -r .payload', 'base64 -d', 'git -C "$REPO" rev-parse',
                      "printf 'DSSEv1 28 application/vnd.in-toto+json", 'ssh-keygen -Y sign -n wouf-receipt-v2-human',
                      'team attest countersign <L> --payload', 'team attest countersign <L> --sig pae.sig --signer',
                      'team attest verify <L> --human-signers',
                      'ok countersignature: key <fingerprint>, listed as <NAME> in your signers file',
                      'countersignature present, no human signers given',
                      'in their own terminal', 'The lead never runs', 'tripwire', 'never a condition for exit 0',
                      'Your file lists every person whose countersignature you accept',
                      'A `--human-revoked` that names no file is a setup error (exit 2)',
                      'at most 64 KiB and at most 64 names',
                      'A key holder signed these bytes', 'The time of a countersignature is not recorded',
                      'backdated', 'Absence proves nothing', 'A bot review is not a two-person review'):
            self.assertIn(words, section, words)
        self.assertLess(section.index('ssh-keygen -Y sign'), section.index('team attest countersign <L> --payload'))
        self.assertLess(section.index('team attest countersign <L> --payload'),
                        section.index('team attest countersign <L> --sig'))

    def test_the_page_names_three_event_kinds_and_the_keyid_rule(self):
        for title in ('Names', 'Events'):
            for kind in ('`receipt.signed`', '`receipt.resigned`', '`receipt.countersigned`'):
                self.assertIn(kind, self.flat[title], title + kind)
        dsse = self.flat['DSSE form']
        self.assertIn('no command chooses a key by it or reads its value for a decision; it is part of the bytes '
                      'that file comparisons cover', dsse)
        self.assertNotIn('compares it or takes a decision', dsse)

    def test_the_trust_section_says_which_lines_count_and_which_get_the_note(self):
        trust = self.flat['Signature and trust']
        for words in ('single quote', 'backslash', 'only for a line that already allows `wouf-receipt-v1`'):
            self.assertIn(words, trust, words)
        self.assertNotIn("the reader's decision", trust)

    def test_the_skill_names_the_countersignature_in_one_short_sentence(self):
        skill = (ROOT / '.agents' / 'skills' / 'review-merge.md').read_text(encoding='utf-8')
        sentence = (' A person may then countersign it with a key of their own, in their own terminal '
                    '(`docs/RECEIPTS.md`); you never sign for them.')
        self.assertLessEqual(len(sentence.encode()), 150)
        [step] = [line for line in skill.splitlines() if line.startswith('6. ')]
        self.assertTrue(step.endswith('never edit a record to make it pass.' + sentence), step[-200:])
        self.assertEqual(skill.count('countersign'), 1)
        self.assertEqual(re.findall(r'^## (.+)$', skill, flags=re.M),
                         ['When to use', 'Required inputs and access', 'Sequence of work',
                          'How to validate the result', 'What to return', 'What requires approval'])

    def test_help_names_the_two_options(self):
        self.assertIn('[--human-signers FILE [--human-revoked FILE]]', verify.USAGE)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(verify.do_verify(['--help']), 0)
        for option in ('--human-signers', '--human-revoked'):
            self.assertIn(option, out.getvalue())


if __name__ == '__main__':
    unittest.main()
