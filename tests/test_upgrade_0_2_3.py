"""The real upgrade from 0.2.2 to 0.2.3 (T-6) on the fixture of tests/test_upgrade_0_2_2.py: the version chain holds,
config.ini, bot storages and logins keep their bytes, a second update changes nothing, and the shipped
.agents/upgrade/0.2.3.md is a release entry without steps that names the three things an existing team meets."""
from __future__ import annotations

from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_upgrade_0_2_2 as fixture  # noqa: E402  (a module, so its own tests do not run again here)

ROOT = Path(__file__).resolve().parents[1]
NOTE = ROOT / '.agents' / 'upgrade' / '0.2.3.md'
RELEASE = fixture.RELEASE  # the pack's own release: 0.2.3, or a later one once it ships


def setUpModule() -> None:
    fixture.setUpModule()


class UpgradeTo023Test(fixture.UpgradeTo022Test):
    """setUp and its helpers come from the 0.2.2 test, which takes them from the 0.2.1 one; this class runs the
    0.2.2 path. The tests of the earlier paths run in their own modules."""
    test_the_real_path_from_0_2_1_to_0_2_2 = None
    test_an_attestation_stored_by_0_2_1_keeps_its_bytes_and_its_signature = None

    def setUp(self) -> None:
        super().setUp()
        (self.project / '.agents/VERSION').write_text('0.2.2\n', encoding='utf-8')
        self.commit(self.project)

    def test_the_real_path_from_0_2_2_to_0_2_3(self) -> None:
        self.assertEqual((self.source / '.agents/VERSION').read_text(encoding='utf-8'), RELEASE + '\n')
        env_before = self.snapshot(self.project / '.agents/team/env')
        result = self.update()
        self.assertIn('Upgrade path: 0.2.2 -> 0.2.3', result.stdout)
        self.assertEqual((self.project / '.agents/VERSION').read_text(encoding='utf-8'), RELEASE + '\n')
        self.assertTrue((self.project / '.agents/upgrade/0.2.3.md').is_file())
        self.assertEqual((self.project / fixture.fixture.CONFIG).read_bytes(), self.config.encode('utf-8'))
        self.assertEqual(self.snapshot(self.project / '.agents/team/env'), env_before)

    def test_a_second_update_changes_nothing(self) -> None:
        self.update()
        self.commit(self.project)  # update refuses uncommitted managed files
        after_first = self.snapshot(self.project)
        result = self.update()
        self.assertIn('Added: 0\nChanged: 0\nRetired: 0\n', result.stdout)
        after_second = self.snapshot(self.project)
        # As in the 0.2.1 and 0.2.2 tests: the second run adds exactly one backup, and nothing else changes.
        old_backups, new_backups = self.backups(after_first), self.backups(after_second)
        self.assertEqual(len(new_backups), len(old_backups) + 1, sorted(new_backups))
        self.assertEqual({k: new_backups.get(k) for k in old_backups}, old_backups)
        self.assertEqual(self.backups(after_second, inside=False), self.backups(after_first, inside=False))
        self.assertEqual((self.project / '.agents/VERSION').read_text(encoding='utf-8'), RELEASE + '\n')
        self.assertTrue((self.project / '.agents/upgrade/0.2.3.md').is_file())


class NoteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = NOTE.read_text(encoding='utf-8')

    def test_the_note_is_a_release_entry_without_steps(self) -> None:
        self.assertTrue(self.text.startswith('# 0.2.3\n'))
        self.assertEqual(re.findall(r'^From: (\S+)\s*$', self.text, re.MULTILINE), ['0.2.2'])
        self.assertEqual(re.findall(r'^\s*Step:', self.text, re.MULTILINE), [])
        self.assertEqual(list((ROOT / '.agents' / 'upgrade').glob('0.2.3/*')), [])
        self.assertIn('\nThere are no upgrade steps for this release.\n', self.text)
        self.assertNotIn('—', self.text)
        self.assertNotIn('–', self.text)

    def test_the_note_names_each_of_the_three_points(self) -> None:
        flat = ' '.join(self.text.split())  # line breaks of the Markdown source do not matter
        for group, phrases in (
            ('what the update leaves alone', ('`.agents/team/config.ini` is kept as it is', 'storages', 'logins',
                                              'No config key is new')),
            ('1. [egress] proxy outside the project, through a link or .., is refused (T-4b)', (
                '`[egress] proxy`', 'outside the project', 'link', '`..`', 'refused', '`team doctor`',
                'prefix build', 'egress_proxy.py', '`team doctor` checks `[egress] proxy` only with `network = egress`')),
            ('2. team bot login in bwrap mode has network only through [egress] proxy (T-4)', (
                '`team bot login`', '`bwrap`', '`[egress] needs.<runner>`', 'never `[egress] allow`',
                'no network', 'login-egress.log', 'whatever `network` is',
                "The catalog's `egress_proxy.py` lets only those hosts through", 'If the proxy does not start')),
            ('3. git 2.31 or newer (T-5)', ('2.31', '`git fetch --atomic`', '`git --version`', 'INSTALL.md',
                                           '`team doctor` does not check the version')),
            ('where the details are', ('CHANGELOG.md', '`[0.2.3]`', 'Known limits'))):
            for phrase in phrases:
                with self.subTest(group=group, phrase=phrase):
                    self.assertIn(phrase, flat)


if __name__ == '__main__':
    unittest.main()
