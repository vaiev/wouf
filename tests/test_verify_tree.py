"""`team attest verify` by the signed tree (REL022 T-J). A stored attestation names two commits, the reviewed one (H)
and the landed one (L). A clone of main after a squash lacks H (case A); a clone whose history was rebuilt, as a
published export, lacks L too (case B), and then only `change.tree` can bind the record to something in the clone.

Threat model: the attacker controls the clone (its commits, notes, `receipts/` and the allowed_signers in it) and holds
old valid attestations, but not the key. So a tree match says "equal content" and never "this is the landing", and it
ends 0 only with a key the verifier names (--key)."""
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from tests import test_verify as base  # noqa: E402
from tests.test_receipt import keypair, public  # noqa: E402
from teamlib import verify  # noqa: E402

NEEDS = unittest.skipUnless(shutil.which('ssh-keygen') and shutil.which('git'), 'needs git and ssh-keygen')
OTHER = 'c' * 40
CONTENT = 'content equal; history, parent and base not checked'
UNPINNED = 'key not pinned'
UNNAMED = 'no commit named'


def setUpModule():
    isolate_wouf_env(secret_store=True)


class Repo(base.Fixture):
    def commit(self, message='more'):
        self.git('add', '-A')
        self.git('commit', '-qm', message, '--allow-empty')
        return self.git('rev-parse', 'HEAD')

    def store(self, **files):
        """Commit a top-level receipts/ folder with the given files (name -> text) on top of HEAD."""
        folder = self.repo / 'receipts'
        folder.mkdir(exist_ok=True)
        for name, text in files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return self.commit('store')

    def objects(self):
        return sorted(str(p) for p in (self.repo / '.git' / 'objects').rglob('*') if p.is_file())

    def twins(self, first, second, length=7):
        """Write two objects whose ids share their first `length` hex characters: each argument is (type, function of
        a counter giving the object's bytes). Returns the two ids."""
        import hashlib
        seen = {}
        for count in range(1 << 20):
            for index, (kind, make) in enumerate((first, second)):
                data = make(count)
                oid = hashlib.sha1(kind.encode() + b' %d\0' % len(data) + data).hexdigest()
                other = seen.get((1 - index, oid[:length]))
                if other:
                    pair = [None, None]
                    pair[index], pair[1 - index] = (kind, data), other
                    return [subprocess.run(['git', '-C', str(self.repo), 'hash-object', '-t', k, '-w', '--stdin'],
                                           input=d, capture_output=True, check=True).stdout.decode().strip()
                            for k, d in pair]
                seen[(index, oid[:length])] = (kind, data)
        raise AssertionError('no pair found')

    def commit_bytes(self, tree, parent, count):
        who = b'Test <test@example.com> 1796000000 +0000'
        return (b'tree ' + tree.encode() + b'\nparent ' + parent.encode() + b'\nauthor ' + who + b'\ncommitter ' + who
                + b'\n\nmade %d\n' % count)

    def last(self, done):
        return done.stdout.splitlines()[-1]

    def pinned(self, *args):
        """verify with --key naming the fixture's key: the only way a tree match ends 0."""
        return self.verify(*args, '--key', self.fingerprint())


@unittest.skipUnless(shutil.which('git'), 'needs git')
class TreeIdTest(Repo):
    """The helper: a commit's tree id from `git ls-tree` rows and hashlib, writing no object."""

    def setUp(self):
        # No key is needed here, so these tests also run where ssh-keygen is missing.
        self.addCleanup(setattr, base, 'keypair', base.keypair)
        base.keypair = lambda path: path
        self.addCleanup(setattr, base, 'public', base.public)
        base.public = lambda key: 'ssh-ed25519 AAAA'
        self.addCleanup(setattr, base.Fixture, 'write', base.Fixture.write)
        base.Fixture.write = lambda self: None
        super().setUp()

    def test_the_id_of_every_kind_of_entry_equals_gits(self):
        (self.repo / 'dir' / 'deep').mkdir(parents=True)
        (self.repo / 'dir' / 'deep' / 'file').write_text('x')
        (self.repo / 'run.sh').write_text('#!/bin/sh\n')
        (self.repo / 'run.sh').chmod(0o755)
        (self.repo / 'link').symlink_to('a')
        (self.repo / 'a b\tc').write_text('odd name')
        (self.repo / 'zä').write_text('not ascii')
        head = self.commit()
        before = self.objects()
        self.assertEqual(verify.tree_id(self.repo, head), self.git('rev-parse', head + '^{tree}'))
        self.assertEqual(verify.tree_id(self.repo, self.base), self.git('rev-parse', self.base + '^{tree}'))
        self.assertEqual(self.objects(), before)

    def test_a_flat_store_is_left_out_and_nothing_is_written(self):
        stored = self.store(**{'a' * 40 + '.json': '{}', 'b' * 40 + '.json': '{}', 'allowed_signers': 'x'})
        before = self.objects()
        self.assertEqual(verify.tree_id(self.repo, stored, 'receipts'), self.tree)
        self.assertNotEqual(verify.tree_id(self.repo, stored), self.tree)
        self.assertEqual(self.objects(), before)
        # Without such a folder there is nothing to leave out: the plain id.
        self.assertEqual(verify.tree_id(self.repo, self.head, 'receipts'), self.tree)

    def test_a_store_that_is_not_flat_is_never_left_out(self):
        good = 'a' * 40 + '.json'
        cases = {'other name': {'notes.txt': 'x'}, 'short id': {'a' * 39 + '.json': 'x'},
                 'upper case': {'A' * 40 + '.json': 'x'}, 'folder': {'deep/' + good: 'x'},
                 'suffix': {good + '.bak': 'x'}, 'no dot': {'a' * 40 + 'xjson': 'x'},
                 'newline': {good + '\n': 'x'}}
        for name, files in cases.items():
            with self.subTest(case=name):
                self.git('reset', '-q', '--hard', self.head)
                self.assertIsNone(verify.tree_id(self.repo, self.store(**{good: '{}', **files}), 'receipts'))

    def test_only_plain_files_count_in_the_store(self):
        good = self.repo / 'receipts' / ('a' * 40 + '.json')
        for name in ('executable', 'link'):
            with self.subTest(case=name):
                self.git('reset', '-q', '--hard', self.head)
                (self.repo / 'receipts').mkdir()
                if name == 'link':
                    good.symlink_to('../a')
                else:
                    good.write_text('{}')
                    good.chmod(0o755)
                self.assertIsNone(verify.tree_id(self.repo, self.commit(), 'receipts'))
        self.git('reset', '-q', '--hard', self.head)
        (self.repo / 'receipts').write_text('a file, no folder')
        self.assertIsNone(verify.tree_id(self.repo, self.commit(), 'receipts'))

    def test_a_store_that_is_a_submodule_entry_is_never_left_out(self):
        # A gitlink named receipts that points at a commit of this clone whose tree is flat.
        self.git('reset', '-q', '--hard', self.head)
        flat = self.store(**{'a' * 40 + '.json': '{}'})
        inner = self.git('commit-tree', self.git('rev-parse', flat + ':receipts'), '-m', 'a flat tree')
        listing = subprocess.check_output(['git', '-C', str(self.repo), 'ls-tree', self.head])
        tree = subprocess.run(['git', '-C', str(self.repo), 'mktree'], capture_output=True, check=True,
                              input=listing + b'160000 commit ' + inner.encode() + b'\treceipts\n').stdout.decode().strip()
        commit = self.git('commit-tree', tree, '-m', 'a store that is a gitlink')
        self.assertIsNone(verify.tree_id(self.repo, commit, 'receipts'))
        self.assertEqual(verify.tree_id(self.repo, commit), tree)
        # The same commit id behind a tree mode: git lists a commit's tree when asked for the commit.
        raw = b'100644 a\0' + bytes.fromhex(self.git('rev-parse', self.head + ':a')) + b'40000 receipts\0' + bytes.fromhex(inner)
        forged = subprocess.run(['git', '-C', str(self.repo), 'hash-object', '-t', 'tree', '-w', '--literally', '--stdin'],
                                capture_output=True, check=True, input=raw).stdout.decode().strip()
        self.assertFalse(verify.flat(self.repo, inner))
        # A gitlink whose id is the flat tree itself: listed as a commit entry, it is no folder of this tree.
        link = b'100644 a\0' + bytes.fromhex(self.git('rev-parse', self.head + ':a')) + b'160000 receipts\0' + \
            bytes.fromhex(self.git('rev-parse', flat + ':receipts'))
        linked = subprocess.run(['git', '-C', str(self.repo), 'hash-object', '-t', 'tree', '-w', '--literally', '--stdin'],
                                capture_output=True, check=True, input=link).stdout.decode().strip()
        self.assertTrue(verify.flat(self.repo, self.git('rev-parse', flat + ':receipts')))
        self.assertIsNone(verify.tree_id(self.repo, self.git('commit-tree', linked, '-m', 'x'), 'receipts'))
        self.assertIsNone(verify.tree_id(self.repo, self.git('commit-tree', forged, '-m', 'x'), 'receipts'))

    def test_only_the_top_level_store_is_left_out(self):
        for folder in ('sub/receipts', 'xreceipts', 'receipts2', 'Receipts'):
            with self.subTest(folder=folder):
                self.git('reset', '-q', '--hard', self.head)
                (self.repo / folder).mkdir(parents=True)
                (self.repo / folder / ('a' * 40 + '.json')).write_text('{}')
                self.assertNotEqual(verify.tree_id(self.repo, self.commit(), 'receipts'), self.tree)

    def test_a_store_whose_tree_is_not_in_the_clone_is_never_left_out(self):
        listing = subprocess.check_output(['git', '-C', str(self.repo), 'ls-tree', self.head])
        tree = subprocess.run(['git', '-C', str(self.repo), 'mktree', '--missing'], capture_output=True, check=True,
                              input=listing + b'040000 tree ' + b'd' * 40 + b'\treceipts\n').stdout.decode().strip()
        commit = self.git('commit-tree', tree, '-m', 'a store that is not here')
        self.assertFalse(verify.flat(self.repo, 'd' * 40))
        self.assertIsNone(verify.tree_id(self.repo, commit, 'receipts'))
        self.assertEqual(verify.tree_id(self.repo, commit), tree)

    def test_the_id_is_that_of_the_whole_tree_from_any_folder_of_the_clone(self):
        (self.repo / 'sub').mkdir()
        (self.repo / 'sub' / 'a').write_text('change')  # sub/ alone looks like the tree of head
        commit = self.commit()
        self.assertEqual(self.git('rev-parse', commit + ':sub'), self.tree)
        self.assertEqual(verify.tree_id(self.repo / 'sub', commit), self.git('rev-parse', commit + '^{tree}'))
        self.assertNotEqual(verify.tree_id(self.repo / 'sub', commit), self.tree)

    def test_no_commit_no_id(self):
        self.assertIsNone(verify.tree_id(self.repo, OTHER))
        self.assertIsNone(verify.tree_id(self.dir, self.head))


@NEEDS
class CaseA(Repo):
    """L is here, H is not (a clone of main after a squash): tree, parent and file count are checked on L."""

    def test_the_landed_commit_carries_the_check(self):
        self.absent()
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(self.last(done).startswith('verified ' + self.head[:12]), done.stdout)
        self.assertIn('H not in this clone', self.last(done))
        self.assertNotIn('verified-tree', done.stdout)

    def test_another_file_count_on_the_landed_commit_is_refused(self):
        self.body['change']['files'] = 2
        self.absent()
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(self.last(done), 'refused: reviewed: files on L')

    def test_more_files_on_the_landed_commit_than_recorded_are_refused(self):
        (self.repo / 'dir').mkdir()
        (self.repo / 'dir' / 'one').write_text('1')
        (self.repo / 'dir' / 'two').write_text('2')
        self.git('add', '-A')
        self.git('commit', '-q', '--amend', '-m', 'change')  # L: three files changed against base, two in a folder
        landed = self.git('rev-parse', 'HEAD')
        for files, code in ((1, 1), (2, 1), (4, 1), (3, 0)):
            with self.subTest(files=files):
                self.body['change'].update(landed=landed, tree=self.git('rev-parse', 'HEAD^{tree}'), files=files)
                self.absent()
                done = self.verify(self.file, '--commit', landed)
                self.assertEqual(done.returncode, code, done.stdout)
                self.assertEqual(self.last(done) == 'refused: reviewed: files on L', bool(code))

    def test_another_parent_or_tree_on_the_landed_commit_stays_refused(self):
        later = self.commit()  # its parent is head, not base
        self.body['change']['landed'] = later
        self.absent()
        done = self.verify(self.file, '--commit', later)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('FAIL landed: tree and parent', done.stdout.splitlines())
        self.body['change'].update(landed=self.head, tree='d' * 40)
        self.absent()
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('FAIL landed: tree and parent', done.stdout.splitlines())

    def test_another_commit_with_the_same_tree_is_not_the_landed_commit(self):
        self.absent()
        same = self.commit('same tree, another commit')
        done = self.verify(self.file, '--commit', same)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(self.last(done), 'refused: subject: commit binding')

    def test_without_a_named_commit_the_check_stays_partial(self):
        self.absent()
        done = self.verify(self.file)
        self.assertEqual(done.returncode, 3, done.stdout)
        self.assertTrue(self.last(done).startswith('partial '), done.stdout)

    def test_a_missing_base_keeps_the_check_partial(self):
        self.absent()
        shallow = self.dir / 'shallow'
        subprocess.run(['git', 'clone', '-q', '--depth', '1', 'file://' + str(self.repo), str(shallow)], check=True)
        self.repo = shallow
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 3, done.stdout)
        self.assertIn('skip reviewed: tree, base and files', done.stdout.splitlines())

    def test_a_fast_forward_whose_commit_is_here_is_unchanged(self):
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn('tree of L = tree of H', self.last(done))
        self.assertNotIn('not in this clone', done.stdout)


@NEEDS
class CaseB(Repo):
    """L is not here: the candidate is the named commit, else HEAD, and only its tree can match."""

    def setUp(self):
        super().setUp()
        self.absent(landed='b' * 40)

    def assert_tree(self, done, commit, note=''):
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(self.last(done).startswith('verified-tree ' + commit + ' '), done.stdout)
        self.assertIn(CONTENT, self.last(done))
        self.assertIn('ok subject: tree binding' + note, done.stdout.splitlines())
        self.assertNotIn(UNPINNED, done.stdout)

    def assert_unnamed(self, done, commit, more=()):
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertTrue(self.last(done).startswith('partial ' + commit + ' '), done.stdout)
        for words in (UNNAMED, '--commit <full id>', CONTENT, *more):
            self.assertIn(words, self.last(done))
        self.assertNotIn('verified', done.stdout)

    def test_head_with_the_signed_tree_is_compared_but_no_commit_was_named(self):
        # HEAD is the clone's choice: a match on it says what to name and never ends 0, key or no key.
        self.assert_unnamed(self.pinned(self.file), self.head)
        self.assert_unnamed(self.verify(self.file), self.head, [UNPINNED])
        self.assert_tree(self.pinned(self.file, '--commit', self.head), self.head)

    def test_a_second_commit_option_is_a_setup_error(self):
        for values in ((self.head, self.head), (self.base, self.head), (self.head, '')):
            done = self.pinned(self.file, '--commit', values[0], '--commit', values[1])
            self.assertEqual(done.returncode, 2, done.stdout)
            self.assertEqual(self.last(done), 'refused: setup: invalid commit')

    def test_a_named_commit_with_the_signed_tree(self):
        same = self.commit('same tree, another commit')
        (self.repo / 'a').write_text('moved on')
        self.commit()
        self.assert_tree(self.pinned(self.file, '--commit', same), same)
        self.assert_tree(self.pinned(self.file, '--commit', self.head[:10]), self.head)

    def test_a_flat_store_is_left_out(self):
        stored = self.store(**{'b' * 40 + '.json': self.file.read_text(), 'allowed_signers': 'x'})
        note = ' (receipts/ left out)'
        self.assert_tree(self.pinned(self.file, '--commit', stored), stored, note)
        self.assertIn('receipts/ left out', self.last(self.pinned(self.file, '--commit', stored)))
        self.assert_unnamed(self.pinned(self.file), stored, ['receipts/ left out'])

    def test_a_store_with_anything_else_is_not_left_out(self):
        stored = self.store(**{'b' * 40 + '.json': '{}', 'run.sh': 'x'})
        named = self.verify(self.file, '--commit', stored)
        self.assertEqual(named.returncode, 1, named.stdout)
        self.assertEqual(self.last(named), 'refused: subject: tree binding')
        self.assertEqual(self.verify(self.file).returncode, 3)

    def test_a_named_commit_with_another_tree_is_refused(self):
        done = self.verify(self.file, '--commit', self.base)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(self.last(done), 'refused: subject: tree binding')
        self.assertIn('FAIL subject: tree binding', done.stdout.splitlines())

    def test_no_named_commit_and_no_match_is_partial_without_a_search(self):
        (self.repo / 'a').write_text('moved on')
        self.commit()  # head, which has the signed tree, is one commit back: it is not looked for
        done = self.verify(self.file)
        self.assertEqual(done.returncode, 3, done.stdout)
        self.assertTrue(self.last(done).startswith('partial '), done.stdout)
        self.assertIn('skip subject: tree binding', done.stdout.splitlines())
        self.assertNotIn('verified', done.stdout)

    def test_a_named_commit_that_is_not_here(self):
        landed = self.verify(self.file, '--commit', 'b' * 40)  # the landed commit itself: as before, partial
        self.assertEqual(landed.returncode, 3, landed.stdout)
        other = self.verify(self.file, '--commit', OTHER)  # neither the landed commit nor a tree to compare
        self.assertEqual(other.returncode, 1, other.stdout)
        self.assertEqual(self.last(other), 'refused: subject: commit binding')

    def test_an_id_that_is_no_commit_is_refused(self):
        for name in ('tree', 'blob'):
            with self.subTest(kind=name):
                other = self.git('rev-parse', self.head + ('^{tree}' if name == 'tree' else ':a'))
                done = self.verify(self.file, '--commit', other)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertEqual(self.last(done), 'refused: subject: commit binding')
                self.assertNotIn('verified', done.stdout)

    def test_a_commit_target_with_another_commit_option_is_refused(self):
        self.git('notes', '--ref=wouf-receipts', 'add', '-F', str(self.file), self.head)
        same = self.commit('same tree, another commit')
        for other in (self.base, OTHER, same):
            with self.subTest(other=other[:4]):
                done = self.verify(self.head, '--commit', other)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertEqual(self.last(done), 'refused: subject: commit binding')
                self.assertNotIn('verified', done.stdout)
        self.assert_tree(self.pinned(self.head, '--commit', self.head), self.head)
        self.assert_tree(self.pinned(self.head, '--commit', self.head[:9]), self.head)

    def test_a_ref_named_like_a_short_id_does_not_change_the_commit_that_was_named(self):
        (self.repo / 'a').write_text('other content')
        evil = self.commit()
        self.git('notes', '--ref=wouf-receipts', 'add', '-F', str(self.file), self.head)
        for ref in ('refs/heads/', 'refs/tags/'):
            for length in (7, 12, 39):
                self.git('update-ref', ref + evil[:length], self.head)  # points at the commit with the signed tree
        for length in (7, 12, 39, 40):
            with self.subTest(length=length):
                named = self.pinned(self.file, '--commit', evil[:length])
                self.assertEqual(named.returncode, 1, named.stdout)
                self.assertEqual(self.last(named), 'refused: subject: tree binding')
                self.assertNotIn('verified', self.pinned(evil[:length]).stdout)
        self.assert_tree(self.pinned(self.file, '--commit', self.head[:7]), self.head)
        self.assert_tree(self.pinned(self.file, '--commit', self.head[:12].upper()), self.head)

    def test_a_short_id_that_two_commits_share_names_neither(self):
        (self.repo / 'a').write_text('other content')
        evil = self.git('rev-parse', self.commit() + '^{tree}')
        good, bad = self.twins(('commit', lambda n: self.commit_bytes(self.tree, self.base, n)),
                               ('commit', lambda n: self.commit_bytes(evil, self.base, n)))
        self.assertEqual(good[:7], bad[:7])
        for name in (good[:7], bad[:7].upper()):
            done = self.pinned(self.file, '--commit', name)
            self.assertEqual(done.returncode, 2, done.stdout)
            self.assertEqual(self.last(done), 'refused: setup: invalid commit')
            self.assertNotEqual(self.pinned(name).returncode, 0)
        self.assert_tree(self.pinned(self.file, '--commit', good), good)
        self.assertEqual(self.last(self.pinned(self.file, '--commit', bad)), 'refused: subject: tree binding')
        for length in (4, 5, 6):  # git reads an id from four characters
            self.assert_tree(self.pinned(self.file, '--commit', self.head[:length]), self.head)
        self.assertEqual(self.pinned(self.file, '--commit', self.head[:3]).returncode, 2)

    def test_a_commit_target_with_the_absent_landed_commit_as_option_is_refused(self):
        self.git('notes', '--ref=wouf-receipts', 'add', '-F', str(self.file), self.head)
        done = self.pinned(self.head, '--commit', 'b' * 40)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(self.last(done), 'refused: subject: commit binding')

    def test_the_id_of_an_annotated_tag_is_no_commit(self):
        self.git('tag', '-a', 'v1', '-m', 'tag', self.head)
        tag = self.git('rev-parse', 'refs/tags/v1')
        for name in (tag, tag[:12]):
            with self.subTest(length=len(name)):
                done = self.pinned(self.file, '--commit', name)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertNotIn('verified', done.stdout)
        self.assertEqual(self.last(self.pinned(self.file, '--commit', tag)), 'refused: subject: commit binding')

    def test_a_hex_target_that_names_no_commit_is_never_read_as_a_file(self):
        # The clone carries the old record as an untracked file named like an id; HEAD has the signed tree.
        (self.repo / 'a').write_text('other content')
        evil = self.commit()
        self.git('tag', '-a', 'v1', '-m', 'tag', evil)
        self.git('checkout', '-q', '--detach', self.head)
        names = {'tag id': self.git('rev-parse', 'refs/tags/v1'), 'tree id': self.git('rev-parse', evil + '^{tree}'),
                 'unknown id': OTHER, 'unknown short id': OTHER[:7], 'upper case': OTHER[:12].upper(),
                 'four characters': OTHER[:4], 'five': OTHER[:5], 'six': OTHER[:6]}

        def here(name, *more):
            (self.repo / name.lstrip('./')).write_bytes(self.file.read_bytes())
            return subprocess.run([sys.executable, str(base.TEAM), 'attest', 'verify', name, '--signers',
                                   str(self.signers), '--key', self.fingerprint(), *more], capture_output=True,
                                  text=True, cwd=self.repo, env={**os.environ, 'WOUF_TEAM_DIR': str(self.dir / 'team')})
        for what, name in names.items():
            with self.subTest(target=what):
                done = here(name)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertEqual(self.last(done), 'refused: subject: commit binding')
                self.assertNotIn('verified', done.stdout)
        # The clone sets how short git prints an id (core.abbrev): a prefix of four to six characters of a commit with
        # another tree names that commit, and the record the clone put under that name is not read.
        for length in (4, 5, 6):
            with self.subTest(prefix=length):
                done = here(evil[:length])
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertNotIn('verified', done.stdout)
        # A path is a path, and names no commit: HEAD is compared and the result stays partial.
        self.assert_unnamed(here('./' + OTHER), self.head)
        self.assert_tree(here('./' + OTHER, '--commit', self.head), self.head)

    def test_a_name_that_is_no_id_and_reads_as_a_file_never_ends_0_on_head(self):
        # A tag, a branch, a longer hex string: none names a commit here, each is a file name the clone may carry.
        (self.repo / 'a').write_text('other content')
        self.git('tag', 'v1.0', self.commit())
        self.git('checkout', '-q', '--detach', self.head)
        for name in ('v1.0', 'pr:07', 'c' * 41, 'c' * 64):
            with self.subTest(target=name):
                (self.repo / name).write_bytes(self.file.read_bytes())
                done = subprocess.run([sys.executable, str(base.TEAM), 'attest', 'verify', name, '--signers',
                                       str(self.signers), '--key', self.fingerprint()], capture_output=True, text=True,
                                      cwd=self.repo, env={**os.environ, 'WOUF_TEAM_DIR': str(self.dir / 'team')})
                self.assert_unnamed(done, self.head)

    def test_a_replace_ref_of_the_clone_changes_no_tree(self):
        # refs/replace/* is a ref of the clone: git() must read every object as it is (GIT_NO_REPLACE_OBJECTS).
        (self.repo / 'a').write_text('other content')
        evil = self.commit()  # HEAD
        for old, new in ((evil, self.head), (self.git('rev-parse', evil + '^{tree}'), self.tree)):
            with self.subTest(replaced=self.git('cat-file', '-t', old)):
                self.git('replace', old, new)
                named = self.pinned(self.file, '--commit', evil)
                self.assertEqual(named.returncode, 1, named.stdout)
                self.assertEqual(self.last(named), 'refused: subject: tree binding')
                unnamed = self.pinned(self.file)
                self.assertNotIn('verified', unnamed.stdout)
                self.assertNotIn('ok subject: tree binding', unnamed.stdout)
                self.git('replace', '-d', old)

    def test_an_empty_commit_option_is_a_setup_error(self):
        done = self.pinned(self.file, '--commit', '')
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(self.last(done), 'refused: setup: invalid commit')

    def test_a_folder_that_looks_like_the_signed_tree_is_not_the_tree(self):
        (self.repo / 'sub').mkdir()
        (self.repo / 'sub' / 'a').write_text('change')
        (self.repo / 'a').write_text('other content')
        other = self.commit()
        self.assertEqual(self.git('rev-parse', other + ':sub'), self.tree)
        for config in (None, '../..', '..'):
            with self.subTest(worktree=config):
                if config:
                    self.git('config', 'core.worktree', config)
                for repo in (self.repo / 'sub', self.repo):
                    done = subprocess.run([sys.executable, str(base.TEAM), 'attest', 'verify', str(self.file), '--repo',
                                           str(repo), '--signers', str(self.signers), '--key', self.fingerprint(),
                                           '--commit', other], capture_output=True, text=True,
                                          env={**os.environ, 'WOUF_TEAM_DIR': str(self.dir / 'team')})
                    self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                    self.assertEqual(self.last(done), 'refused: subject: tree binding')
                if config:
                    subprocess.run(['git', '--git-dir', str(self.repo / '.git'), 'config', '--unset', 'core.worktree'], check=True)

    def test_a_note_on_a_commit_names_that_commit(self):
        self.git('notes', '--ref=wouf-receipts', 'add', '-F', str(self.file), self.head)
        self.git('notes', '--ref=wouf-receipts', 'add', '-F', str(self.file), self.base)
        self.assert_tree(self.pinned(self.head), self.head)
        copied = self.verify(self.base)
        self.assertEqual(copied.returncode, 1, copied.stdout)
        self.assertEqual(self.last(copied), 'refused: subject: tree binding')

    def test_pr_target_takes_the_named_commit_else_head(self):
        store = self.dir / 'team' / 'receipts'
        store.mkdir()
        (store / ('b' * 40 + '.json')).write_bytes(self.file.read_bytes())
        self.assert_unnamed(self.pinned('pr:142'), self.head)
        self.assert_tree(self.pinned('pr:142', '--commit', self.head), self.head)
        self.assertEqual(self.last(self.verify('pr:142', '--commit', self.base)), 'refused: subject: tree binding')

    def test_the_reviewed_commit_is_still_checked_when_it_is_here(self):
        self.body['change'].update(reviewed=self.base, landed='b' * 40, merge='squash')
        self.body['gate']['head'] = self.base
        self.body['reviews']['rounds'][0].update(head=self.base, approve_sha=self.base[:12])
        self.write()
        done = self.verify(self.file)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('FAIL reviewed: tree, base and files', done.stdout.splitlines())

    def test_a_promisor_remote_of_the_clone_is_never_asked(self):
        # A partial clone fetches a missing object on demand, with a command its own config names.
        marker = self.dir / 'ran'
        for key, value in (('core.repositoryformatversion', '1'), ('extensions.partialclone', 'origin'),
                           ('remote.origin.url', str(self.dir / 'elsewhere')), ('remote.origin.promisor', 'true'),
                           ('protocol.allow', 'always'), ('protocol.file.allow', 'always'),
                           ('remote.origin.uploadpack', 'touch ' + str(marker) + ';')):
            self.git('config', key, value)
        before = self.objects()
        for args in ((), ('--commit', OTHER), ('--commit', 'b' * 40)):
            self.verify(self.file, *args)
        self.assertFalse(marker.exists())
        self.assertEqual(self.objects(), before)
        self.assert_tree(self.pinned(self.file, '--commit', self.head), self.head)

    def test_only_plumbing_runs_and_nothing_is_written(self):
        tools, calls = self.logged_git()
        stored = self.store(**{'b' * 40 + '.json': '{}'})
        before = self.objects()
        done = subprocess.run([str(tools / 'python3'), str(base.TEAM), 'attest', 'verify', str(self.file), '--repo',
                               str(self.repo), '--signers', str(self.signers), '--key', self.fingerprint(),
                               '--commit', stored],
                              capture_output=True, text=True,
                              env={**os.environ, 'PATH': str(tools), 'WOUF_TEAM_DIR': str(self.dir / 'team')})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(set(calls.read_text().splitlines()) - {'rev-parse', 'cat-file', 'ls-tree'}, set())
        self.assertEqual(self.objects(), before)
        self.assertEqual(self.git('status', '--porcelain'), '')


@NEEDS
class Pin(Repo):
    """A tree match ends 0 only when --key names the key that signed; where the signers file lies is never asked."""

    def setUp(self):
        super().setUp()
        self.absent(landed='b' * 40)
        self.outside = self.signers

    def assert_unpinned(self, done):
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertTrue(self.last(done).startswith('partial ' + self.head + ' '), done.stdout)
        self.assertIn(UNPINNED, self.last(done))
        self.assertIn(CONTENT, self.last(done))
        self.assertNotIn('verified', done.stdout)

    def inside(self, name='signers'):
        self.signers = self.repo / name
        self.signers.parent.mkdir(exist_ok=True)
        self.signers.write_text(self.outside.read_text())

    def run_in(self, repo, signers, *args):
        return subprocess.run([sys.executable, str(base.TEAM), 'attest', 'verify', str(self.file), '--repo',
                               str(repo), '--signers', str(signers), *args], capture_output=True, text=True,
                              env={**os.environ, 'WOUF_TEAM_DIR': str(self.dir / 'team')})

    def test_the_result_is_the_same_wherever_the_signers_file_lies(self):
        text = self.outside.read_text()
        shared = self.dir / 'shared'
        subprocess.run(['git', 'clone', '-q', '--shared', str(self.repo), str(shared)], check=True)
        linked = self.dir / 'linked'
        self.git('worktree', 'add', '-q', '--detach', str(linked), self.head)
        (self.repo / 'receipts').mkdir()
        (self.repo / 'receipts' / 'allowed_signers').write_text(text)
        stored = self.commit('store')
        link = self.dir / 'link'
        link.symlink_to(self.repo / 'receipts' / 'allowed_signers')
        places = [('outside the clone', self.repo, self.outside, stored),
                  ('work tree', self.repo, self.repo / 'signers', stored),
                  ('git folder', self.repo, self.repo / '.git' / 'signers', stored),
                  ('committed store', self.repo, self.repo / 'receipts' / 'allowed_signers', stored),
                  ('link to the committed store', self.repo, link, stored),
                  ('store of a shared clone', shared, self.repo / '.git' / 'objects' / 'signers', self.head),
                  ('work tree of a shared clone', shared, shared / 'signers', self.head),
                  ('linked work tree, file in the main one', linked, self.repo / 'signers', self.head),
                  ('linked work tree, file outside', linked, self.outside, self.head),
                  ('main work tree, file in the linked one', self.repo, linked / 'signers', stored)]
        for name, repo, signers, commit in places:
            with self.subTest(place=name):
                if not signers.exists():
                    signers.write_text(text)
                self.head = commit
                self.assert_unpinned(self.run_in(repo, signers, '--commit', commit))
                done = self.run_in(repo, signers, '--commit', commit, '--key', self.fingerprint())
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertTrue(self.last(done).startswith('verified-tree ' + commit + ' '), done.stdout)

    def test_the_default_signers_file_does_not_pin(self):
        for team in (self.repo / '.agents' / 'team', self.dir / 'elsewhere'):
            with self.subTest(team=team.parent.name):
                (team / 'receipts').mkdir(parents=True)
                (team / 'config.ini').write_text('[team]\nname = test\n')
                (team / 'receipts' / 'allowed_signers').write_text(self.outside.read_text())
                done = subprocess.run([sys.executable, str(base.TEAM), 'attest', 'verify', str(self.file), '--repo',
                                       str(self.repo)], capture_output=True, text=True,
                                      env={**os.environ, 'WOUF_TEAM_DIR': str(team)})
                self.assert_unpinned(done)

    def test_the_unpinned_line_holds_the_fingerprint_once_and_never_as_an_argument(self):
        line = self.last(self.verify(self.file))
        self.assertEqual(line.count(self.fingerprint()), 1, line)
        self.assertEqual(line.count('SHA256:'), 1, line)
        self.assertIn('--key', line)
        self.assertIn('a source other than the clone', line)
        self.assertNotRegex(line, r'--key[ =]+SHA256')

    def test_verify_never_asks_where_a_file_lies(self):
        source = (base.ROOT / '.agents/bin/teamlib/verify.py').read_text(encoding='utf-8')
        for words in ('--show-toplevel', '--git-common-dir', '--absolute-git-dir', 'commonpath', 'realpath',
                      'is-bare-repository', 'is-inside'):
            self.assertNotIn(words, source, words)

    def test_a_second_key_in_the_signers_file_does_not_stand_in_for_the_named_one(self):
        mine = keypair(self.dir / 'mine')  # the clone lists the team's real key and adds its own
        self.inside()
        self.signers.write_text(self.outside.read_text() + 'werkstatt ' + public(mine) + '\n')
        real, self.key = self.fingerprint(), mine
        self.write()
        done = self.verify(self.file, '--key', real)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(self.last(done), 'refused: signature: key pin')
        self.assert_unpinned(self.verify(self.file))

    def test_the_key_option_pins(self):
        for place in ('outside', 'inside'):
            with self.subTest(place=place):
                if place == 'inside':
                    self.inside()
                done = self.pinned(self.file, '--commit', self.head)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertTrue(self.last(done).startswith('verified-tree ' + self.head + ' '), done.stdout)
                self.assertNotIn(UNPINNED, done.stdout)

    def test_another_key_is_refused_wherever_the_signers_file_lies(self):
        other = self.fingerprint(keypair(self.dir / 'other'))
        for place in ('outside', 'inside'):
            with self.subTest(place=place):
                if place == 'inside':
                    self.inside()
                done = self.verify(self.file, '--key', other)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertEqual(self.last(done), 'refused: signature: key pin')
                self.assertNotIn('verified', done.stdout)

    def test_the_clone_cannot_add_its_own_key_under_the_pin(self):
        # The attacker's clone: its own key in its own signers file, its own attestation of its own tree.
        mine = keypair(self.dir / 'mine')
        self.inside()
        self.signers.write_text('werkstatt ' + public(mine) + '\n')
        self.key = mine
        self.write()
        self.assert_unpinned(self.verify(self.file))
        done = self.verify(self.file, '--key', self.fingerprint(self.dir / 'key'))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(self.last(done), 'refused: signature: key pin')

    def test_the_key_option_is_checked_where_the_landed_commit_is_here_too(self):
        self.body['change'].update(landed=self.head, reviewed=self.head, merge='fast-forward')
        self.body['gate']['head'] = self.head
        self.body['reviews']['rounds'][0].update(head=self.head, approve_sha=self.head[:12])
        self.write()
        self.assertEqual(self.verify(self.file, '--commit', self.head, '--key', self.fingerprint()).returncode, 0)
        other = self.fingerprint(keypair(self.dir / 'other'))
        done = self.verify(self.file, '--commit', self.head, '--key', other)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(self.last(done), 'refused: signature: key pin')

    def test_a_fingerprint_that_differs_in_one_character_is_another_key(self):
        real = self.fingerprint()
        last = 'A' if real[-1] != 'A' else 'B'
        for value in (real[:-1] + last, real[:7] + real[7:].swapcase()):
            with self.subTest(value=value[-6:]):
                done = self.verify(self.file, '--key', value)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertEqual(self.last(done), 'refused: signature: key pin')

    def test_a_malformed_key_option_is_a_setup_error(self):
        for value in ('', 'kQfx', 'MD5:' + 'a' * 43, 'SHA256:' + 'a' * 42, 'SHA256:' + 'a' * 43 + '\n'):
            with self.subTest(value=value):
                done = self.verify(self.file, '--key', value)
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertEqual(self.last(done), 'refused: setup: invalid key fingerprint')


@NEEDS
class LandedPresent(Repo):
    """L is here: an ordinary name ends as before, and an equal tree never stands in for the commit."""

    def test_another_commit_with_the_same_tree_stays_refused(self):
        same = self.commit('same tree, another commit')
        self.assertEqual(self.git('rev-parse', same + '^{tree}'), self.tree)
        done = self.verify(self.file, '--commit', same)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn('FAIL subject: commit binding', done.stdout.splitlines())
        self.assertEqual(self.last(done), 'refused: subject: commit binding')
        self.assertNotIn('tree binding', done.stdout)

    def test_every_name_given_is_the_subject_or_the_command_refuses(self):
        self.git('notes', '--ref=wouf-receipts', 'add', '-F', str(self.file), self.head)
        store = self.dir / 'team' / 'receipts'
        store.mkdir()
        (store / (self.head + '.json')).write_bytes(self.file.read_bytes())
        same = self.commit('same tree, another commit')
        for target in (self.head, self.head[:9], 'pr:142'):
            with self.subTest(target=target[:6]):
                self.assertEqual(self.verify(target).returncode, 0)
                self.assertEqual(self.verify(target, '--commit', self.head).returncode, 0)
                self.assertEqual(self.verify(target, '--commit', self.head[:10]).returncode, 0)
                for other in (self.base, same, OTHER):
                    done = self.verify(target, '--commit', other)
                    self.assertEqual(done.returncode, 1, done.stdout)
                    self.assertEqual(self.last(done), 'refused: subject: commit binding')

    def test_a_short_id_shared_with_another_kind_of_object_still_names_the_commit(self):
        landed, blob = self.twins(('commit', lambda n: self.commit_bytes(self.tree, self.base, n)),
                                  ('blob', lambda n: b'blob %d\n' % n))
        self.assertEqual(landed[:7], blob[:7])
        self.body['change'].update(landed=landed, reviewed=landed)
        self.body['gate']['head'] = landed
        self.body['reviews']['rounds'][0].update(head=landed, approve_sha=landed[:12])
        self.write()
        self.git('notes', '--ref=wouf-receipts', 'add', '-F', str(self.file), landed)
        self.assertEqual(self.verify(self.file, '--commit', landed[:7]).returncode, 0)
        self.assertEqual(self.verify(landed[:7]).returncode, 0)

    def test_a_second_commit_option_is_refused_here_too(self):
        self.absent()
        done = self.verify(self.file, '--commit', self.base, '--commit', self.head)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(self.last(done), 'refused: setup: invalid commit')

    def test_head_is_no_candidate_while_the_landed_commit_is_here(self):
        done = self.verify(self.file)
        self.assertEqual(done.returncode, 3, done.stdout)
        self.assertIn('skip subject: commit binding', done.stdout.splitlines())
        self.assertNotIn('tree binding', done.stdout)

    def test_a_signers_file_in_the_clone_changes_nothing_here(self):
        self.signers = self.repo / 'signers'
        self.signers.write_text('werkstatt ' + public(self.key) + '\n')
        done = self.verify(self.file, '--commit', self.head)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertTrue(self.last(done).startswith('verified ' + self.head[:12]), done.stdout)


class DocsTest(unittest.TestCase):
    def test_the_reference_page_states_both_cases_pin_exclusion_and_the_limit(self):
        page = (base.ROOT / 'docs' / 'RECEIPTS.md').read_text(encoding='utf-8')
        section = ' '.join(page.split('## Offline verification and limits')[1].split())
        for words in ('**Case A: L is here, H is not.**', '**Case B: L is not here.**', '**Pin.**', '**Exclusion.**',
                      'H not in this clone', 'verified-tree', CONTENT, UNPINNED, 'refused: subject: tree binding',
                      'refused: signature: key pin', '--key SHA256:', 'receipts/ left out', 'There is no search',
                      'named `<40 hex>.json` or `allowed_signers`', 'stays `FAIL subject: commit binding`',
                      'exit 0 does not mean a pinned key', 'a source other than the clone', '`pr:N`', UNNAMED,
                      '`--commit <full id>`', 'An id is 4 to 40 hex characters', 'a second one is a setup error',
                      'It does not say that the candidate is the landing, that it is on main, that it is the current '
                      'state'):
            self.assertIn(words, section, words)


if __name__ == '__main__':
    unittest.main()
