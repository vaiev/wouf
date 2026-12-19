"""team doctor names a git older than 2.31, or one whose version it cannot read, as one item and goes on."""
import configparser
import contextlib
import io
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '.agents/bin'))
from teamlib import core, status  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402

SECRET = 'SYNTHETIC-doctor-git-value-0123456789'
CAT = shutil.which('cat')  # before the tests narrow PATH to their fakes
FIX = "install git 2.31 or newer: the import of a bot's commits uses git fetch --atomic"


def setUpModule() -> None:
    isolate_wouf_env()


class DoctorGitVersionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.fake('fake-cli', 'exit 0')
        self.ini = configparser.ConfigParser(interpolation=None)
        self.ini.read_dict({'environment': {'mode': 'host'}, 'team': {'runner': 'fake'},
                            'runner.fake': {'command': 'fake-cli {prompt}', 'auth': ''}})
        # Only the fakes on PATH: the computer's own git is never asked. The last doctor item records that it ran.
        self.later = []
        for mock in (patch.dict(os.environ, {'PATH': str(self.bin), 'HOME': str(self.root),
                                             'WOUF_TEAM_DIR': str(self.root)}),
                     patch.object(status, 'active_bots', return_value=[]),
                     patch.object(status, 'DOCTOR', [lambda ini, check: self.later.append(1)])):
            mock.start()
            self.addCleanup(mock.stop)

    def fake(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)
        return path

    def git(self, printed: bytes, code: int = 0):
        (self.root / 'git-version.out').write_bytes(printed)
        self.fake('git', f'{CAT} {self.root / "git-version.out"}\nexit {code}')

    def doctor(self):
        self.later.clear()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = status.cmd_doctor(self.ini)
        text = out.getvalue()
        self.assertEqual(self.later, [1], 'doctor stopped before its last checks')
        self.assertIn('ok   runner: fake', text.splitlines())
        return code, text

    @staticmethod
    def count(text):
        found = re.search(r'^(\d+) item\(s\) to fix$', text, re.M)
        return int(found[1]) if found else (0 if 'all good' in text.splitlines() else None)

    def items(self, text):
        return [line for line in text.splitlines() if line.startswith('fix') and 'git' in line]

    def test_old_git_is_one_item_naming_both_versions(self):
        self.git(b'git version 2.47.3\n')
        new = self.count(self.doctor()[1])
        self.git(b'git version 2.30.2\n')
        code, text = self.doctor()
        self.assertEqual(code, 1, text)
        self.assertEqual(self.items(text), ['fix  git 2.30.2 is older than 2.31'], text)
        self.assertIn('ok   git', text.splitlines())
        self.assertIn(f'     → {FIX}', text.splitlines())
        self.assertEqual(self.count(text), new + 1, text)
        lines = text.splitlines()
        self.assertLess(lines.index('fix  git 2.30.2 is older than 2.31'), lines.index('ok   runner: fake'))

    def test_supported_gits_add_nothing(self):
        for printed in (b'git version 2.31.0\n', b'git version 2.47.3\n', b'git version 2.39.5 (Apple Git-154)\n',
                        b'git version 3.0.0\n'):
            with self.subTest(printed=printed):
                self.git(printed)
                code, text = self.doctor()
                self.assertEqual(self.items(text), [], text)
                self.assertIn('ok   git', text.splitlines())
                self.assertNotIn('2.31', text)
                self.assertEqual(code, 0, text)

    def test_unreadable_version_is_the_same_item(self):
        for printed, shown in ((b'', 'no version'), (b'git version\n', 'git version'),
                               (b'git version abc\n', 'git version abc'),
                               (b'git version \xff\xfe\n', 'git version \\udcff\\udcfe'),
                               (b'git version ' + b'9' * 5000 + b'.1\n', None),
                               (b'git version \x1b]0;owned\x07abc\r\n', 'git version \\x1b]0;owned\\x07abc')):
            with self.subTest(printed=printed[:40]):
                self.git(printed)
                code, text = self.doctor()
                self.assertEqual(code, 1, text)
                items = self.items(text)
                self.assertEqual(len(items), 1, text)
                self.assertIn('2.31', items[0])
                if shown:
                    self.assertIn(shown, items[0])
                self.assertLess(len(items[0]), 120, items[0])
                self.assertIn(f'     → {FIX}', text.splitlines())
                self.assertFalse(any(c in text for c in '\x1b\x07\r'), repr(text))

    def test_a_long_digit_run_is_read_once(self):
        # A run of digits with no dot once made the version search retry at every digit: minutes, not milliseconds.
        self.git(b'git version ' + b'7' * 100_000 + b'\n')
        began = time.monotonic()
        code, text = self.doctor()
        self.assertLess(time.monotonic() - began, 5, 'doctor took too long over a long digit run')
        self.assertEqual(code, 1, text)
        items = self.items(text)
        self.assertEqual(len(items), 1, text)
        self.assertIn('names no version', items[0])
        self.assertLess(len(items[0]), 120, items[0])
        self.assertIn(f'     → {FIX}', text.splitlines())

    def test_what_git_printed_is_masked_before_it_is_shortened(self):
        # A registered value, as a run registers its keys; the list is changed in place, never replaced.
        with patch.object(core, 'KNOWN', core.KNOWN[:]) as known, patch.object(status, 'KNOWN', known):
            core.register([SECRET])
            self.git(b'git version ' + b'x' * 20 + SECRET.encode() + b'\n')
            code, text = self.doctor()
        self.assertEqual(code, 1, text)
        self.assertNotIn(SECRET[:6], text)
        self.assertEqual(len(self.items(text)), 1, text)

    def test_many_unmatched_key_headers_are_cut_before_they_are_masked(self):
        # Each header without an END line once made the mask search the rest of the line: seconds, not milliseconds.
        header = b'-----BEGIN RSA PRIVATE KEY-----'
        began = time.monotonic()
        item = status.git_too_old(b'git version \x1b]0;owned\x07' + header * 6000 + b'\n')
        self.assertLess(time.monotonic() - began, 1, 'git_too_old took too long over unmatched key headers')
        self.assertIn('names no version', item)
        self.assertNotIn('BEGIN', item)
        self.assertNotIn('PRIVATE KEY', item)
        self.assertIn('***', item)
        self.assertFalse(any(ord(c) < 32 or ord(c) == 127 for c in item), repr(item))
        self.assertLess(len(item), 120, item)

    def test_missing_or_failing_git_keeps_the_one_install_item(self):
        for setup in ('missing', 'failing'):
            with self.subTest(git=setup):
                if setup == 'failing':
                    self.git(b'git version 2.47.3\n', code=1)
                code, text = self.doctor()
                self.assertEqual(code, 1, text)
                self.assertEqual(self.items(text), ['fix  git'], text)
                self.assertIn('     → install git (on macOS: xcode-select --install)', text.splitlines())


if __name__ == '__main__':
    unittest.main()
