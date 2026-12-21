"""The upgrade from 0.2.3 to 0.2.4 (T-34, step 9 of docs/plans/KEY-PROXY.md; the release, T-44) on the fixture of
tests/test_upgrade_0_2_3.py: config.ini keeps its bytes, a second update changes nothing, nothing changes until a team
sets `[egress] keys = proxy`, and a team with the switch on and no copy of `key_proxy.py` is named, by the shipped
.agents/upgrade/0.2.4.md and by the `key proxy` line that `team doctor` has since step 6. The note has one upgrade
step, which a team does by hand in its CLI's settings (the guard hook's command, T-37 and T-43): it comes first, and
there is no `Step:` line, since `team update` runs a release script for each one and edits no CLI's settings. The
source of the update is the pack, whose `.agents/VERSION` is 0.2.4 since the release (or a later one); nothing in
teamlib is new here."""
from __future__ import annotations

import configparser
from pathlib import Path
import re
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_upgrade_0_2_3 as fixture  # noqa: E402  (a module, so its own tests do not run again here)

ROOT = Path(__file__).resolve().parents[1]
NOTE = ROOT / '.agents' / 'upgrade' / '0.2.4.md'
CONFIG = fixture.fixture.fixture.CONFIG
SHIPPED = ROOT / CONFIG
# What `team doctor` says about the key proxy's file with the switch on (teamlib/status.py::key_doctor, step 6).
COPY = 'copy key_proxy.py from the egress-proxy tool into this project and set [egress] key_proxy'
# The words of the key proxy's doctor lines; none is printed with the switch off.
KEY_WORDS = ('key proxy', 'key route', 'keys = proxy', 'key_proxy')


def setUpModule() -> None:
    fixture.setUpModule()


def version(text: str) -> tuple:
    return tuple(int(part) for part in text.strip().split('.'))


class UpgradeTo024Test(fixture.UpgradeTo023Test):
    """setUp and its helpers come from the 0.2.3 test and the ones before it; this class runs the 0.2.3 path."""
    test_the_real_path_from_0_2_2_to_0_2_3 = None

    def setUp(self) -> None:
        super().setUp()
        (self.project / '.agents/VERSION').write_text('0.2.3\n', encoding='utf-8')
        self.commit(self.project)
        if version((self.source / '.agents/VERSION').read_text(encoding='utf-8')) < (0, 2, 4):
            (self.source / '.agents/VERSION').write_text('0.2.4\n', encoding='utf-8')  # the release, ahead of it
            self.commit(self.source)
        self.release = (self.source / '.agents/VERSION').read_text(encoding='utf-8')

    def doctor(self) -> str:
        done = subprocess.run([sys.executable, str(self.project / '.agents/bin/team'), 'doctor'],
                              cwd=self.project, env=self.env, capture_output=True, text=True, timeout=120)
        return done.stdout + done.stderr

    def switch_on(self) -> None:
        with (self.project / CONFIG).open('a', encoding='utf-8') as config:
            config.write('\n[egress]\nkeys = proxy\n')

    def test_the_path_from_0_2_3_to_0_2_4_keeps_the_config_bytes(self) -> None:
        env_before = self.snapshot(self.project / '.agents/team/env')
        result = self.update()
        self.assertIn('Upgrade path: 0.2.3 -> 0.2.4', result.stdout)
        self.assertEqual((self.project / '.agents/VERSION').read_text(encoding='utf-8'), self.release)
        self.assertTrue((self.project / '.agents/upgrade/0.2.4.md').is_file())
        self.assertEqual((self.project / CONFIG).read_bytes(), self.config.encode('utf-8'))
        self.assertEqual(self.snapshot(self.project / '.agents/team/env'), env_before)

    def test_a_second_update_changes_nothing(self) -> None:
        self.update()
        self.commit(self.project)  # update refuses uncommitted managed files
        after_first = self.snapshot(self.project)
        result = self.update()
        self.assertIn('Added: 0\nChanged: 0\nRetired: 0\n', result.stdout)
        after_second = self.snapshot(self.project)
        old_backups, new_backups = self.backups(after_first), self.backups(after_second)
        self.assertEqual(len(new_backups), len(old_backups) + 1, sorted(new_backups))
        self.assertEqual({k: new_backups.get(k) for k in old_backups}, old_backups)
        self.assertEqual(self.backups(after_second, inside=False), self.backups(after_first, inside=False))

    def test_nothing_changes_until_the_team_sets_the_switch(self) -> None:
        before = self.doctor()
        self.update()
        after = self.doctor()
        for words in KEY_WORDS:
            with self.subTest(words=words):
                self.assertNotIn(words, after)
        self.assertEqual(after.replace(self.release.strip(), '0.2.3'), before.replace(self.release.strip(), '0.2.3'))

    def test_a_team_with_the_switch_on_and_no_key_proxy_copy_is_named(self) -> None:
        self.update()
        self.assertFalse(list(self.project.rglob('key_proxy.py')), 'the update copies no key_proxy.py')
        self.switch_on()
        out = self.doctor()
        self.assertIn('fix  key proxy\n', out)
        self.assertIn(COPY, out)
        self.assertNotIn('ok   key proxy\n', out)
        # The note names the same: the switch, the copy and doctor's line.
        flat = ' '.join(NOTE.read_text(encoding='utf-8').split())
        for phrase in ('`[egress] keys = proxy`', '`key_proxy.py`', '`[egress] key_proxy`', '`team doctor`',
                       'fix key proxy'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, flat)


class NoteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = NOTE.read_text(encoding='utf-8')
        self.flat = ' '.join(self.text.split())  # line breaks of the Markdown source do not matter

    def test_the_note_is_a_release_entry_with_one_manual_step(self) -> None:
        self.assertTrue(self.text.startswith('# 0.2.4\n\nFrom: 0.2.3\n\n**The upgrade step: the guard hook.** '))
        self.assertEqual(re.findall(r'^From: (\S+)\s*$', self.text, re.MULTILINE), ['0.2.3'])
        # A manual step: no Step: line (upgrade_path wants a release script for each) and no script for it.
        self.assertEqual(re.findall(r'^\s*Step:', self.text, re.MULTILINE), [])
        self.assertEqual(list((ROOT / '.agents' / 'upgrade').glob('0.2.4/*')), [])
        self.assertNotIn('There are no upgrade steps', self.text)
        first = ' '.join(self.text.split('\n\n')[2].split())  # the paragraph after From:
        for phrase in ('0.2.4 has one upgrade step, and a team does it by hand',
                       "`team update` does not edit a CLI's settings",
                       'changes its command to `python3 -I .agents/bin/guard hook`', "in its CLI's settings",
                       '`.claude/settings.json`', '`INSTALL.md`', '`PYTHONPATH`', '`sitecustomize`',
                       "before the guard's first line", 'A team without the guard hook has nothing to do.'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, first)
        self.assertLess(self.flat.index('guard hook'), self.flat.index('[egress] keys = proxy'))
        self.assertNotIn('—', self.text)
        self.assertNotIn('–', self.text)
        self.assertNotIn('catalog/', self.text)  # the pack never names the catalog's path (tests/test_catalog.py)
        self.assertTrue(all(len(line) <= 120 for line in self.text.splitlines()))

    def test_install_registers_the_guard_hook_as_the_note_says(self) -> None:
        install = ' '.join((ROOT / 'INSTALL.md').read_text(encoding='utf-8').split())
        self.assertIn('"command": "python3 -I .agents/bin/guard hook"', install)
        self.assertNotIn('"command": "python3 .agents/bin/guard hook"', install)

    def test_the_note_says_nothing_changes_how_to_set_the_switch_and_what_refuses(self) -> None:
        for group, phrases in (
            ('what the update leaves alone', ('`.agents/team/config.ini` is kept as it is', 'storages', 'logins',
                                              'Nothing changes until a team sets `[egress] keys = proxy`',
                                              'off by default')),
            ('how to set it', ('`[environment] mode = bwrap`', '`network = egress`', '`key_proxy.py`',
                               '`[egress] key_proxy`', '`[budget] requests_per_run`', '`[runner.<runner>] key_route`',
                               '`team doctor`')),
            ('where the key lives', ('the key proxy process only', 'a dummy key and a base URL')),
            ('what refuses then', ('a runner without a key route', '`auth = login`',
                                   'only `CLAUDE_CODE_OAUTH_TOKEN` stored', '`mode = container`',
                                   '`team bot reset <member>`', '`team bot login`')),
            ('where the details are', ('CHANGELOG.md', '`[0.2.4]`', '`docs/DESIGN.md`'))):
            for phrase in phrases:
                with self.subTest(group=group, phrase=phrase):
                    self.assertIn(phrase, self.flat)

    def test_the_note_tells_a_team_to_register_the_guard_hook_with_dash_i(self) -> None:
        """T-37's follow-up (T-43): a hook registered before 0.2.4 keeps its command; the note says add -I, and why."""
        self.assertIn('A team that registered the guard hook before 0.2.4 changes its command to '
                      '`python3 -I .agents/bin/guard hook`', self.flat)
        for phrase in ('`PYTHONPATH`', '`sitecustomize`', "before the guard's first line"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)


class ShippedConfigTest(unittest.TestCase):
    """The shipped config.ini documents the four keys in comments and sets none of them: the switch stays off."""

    def setUp(self) -> None:
        self.text = SHIPPED.read_text(encoding='utf-8')
        self.ini = configparser.ConfigParser(interpolation=None, strict=False)
        self.ini.read_string(self.text)

    def test_the_four_keys_are_documented_in_comments(self) -> None:
        comments = ' '.join(line.lstrip('#').strip() for line in self.text.splitlines() if line.startswith('#'))
        for phrase in ('keys = proxy', 'key_proxy = <path>', 'requests_per_run', 'key_route',
                       'off by default'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, comments)

    def test_no_key_of_the_key_proxy_is_set(self) -> None:
        self.assertEqual(self.ini.get('egress', 'keys', fallback=''), '')
        self.assertEqual(self.ini.get('egress', 'key_proxy', fallback=''), '')
        self.assertEqual(self.ini.get('budget', 'requests_per_run', fallback=''), '')
        for section in self.ini.sections():
            if section.startswith('runner.'):
                with self.subTest(section=section):
                    self.assertFalse(self.ini.has_option(section, 'key_route'))


if __name__ == '__main__':
    unittest.main()
