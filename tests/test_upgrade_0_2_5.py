"""The upgrade from 0.2.4 to 0.2.5 (the release) on the fixture of tests/test_upgrade_0_2_4.py: the version chain
holds, config.ini, bot storages and logins keep their bytes, a second update changes nothing, a team whose config.ini
pins no runner gets no pin line from `team doctor` after the update, and the shipped .agents/upgrade/0.2.5.md is a
release entry without steps that names what an existing team meets: the optional pin `[runner.<runner>] version`,
Claude Code with `--bare`, and what the records and the lead get."""
from __future__ import annotations

import configparser
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_upgrade_0_2_4 as fixture  # noqa: E402  (a module, so its own tests do not run again here)

ROOT = Path(__file__).resolve().parents[1]
NOTE = ROOT / '.agents' / 'upgrade' / '0.2.5.md'
CONFIG = fixture.CONFIG
SHIPPED = ROOT / CONFIG
# The words of the pin's doctor lines (teamlib/status.py::pin_doctor); none is printed for a team that pins nothing.
PIN_WORDS = ('the pin', 'is pinned', 'version is not a version', 'install names {version}')


def setUpModule() -> None:
    fixture.setUpModule()


class UpgradeTo025Test(fixture.UpgradeTo024Test):
    """setUp and its helpers come from the 0.2.4 test and the ones before it; this class runs the 0.2.4 path."""
    test_the_path_from_0_2_3_to_0_2_4_keeps_the_config_bytes = None
    test_nothing_changes_until_the_team_sets_the_switch = None
    test_a_team_with_the_switch_on_and_no_key_proxy_copy_is_named = None

    def setUp(self) -> None:
        super().setUp()
        (self.project / '.agents/VERSION').write_text('0.2.4\n', encoding='utf-8')
        # A team from before the pin: its config.ini has no [runner.X] version and no {version} in an install line.
        self.config = re.sub(r'(?m)^version = .*\n', '', self.config).replace('@{version}', '')
        (self.project / CONFIG).write_bytes(self.config.encode('utf-8'))
        self.commit(self.project)
        if fixture.version((self.source / '.agents/VERSION').read_text(encoding='utf-8')) < (0, 2, 5):
            (self.source / '.agents/VERSION').write_text('0.2.5\n', encoding='utf-8')  # the release, ahead of it
            self.commit(self.source)
        self.release = (self.source / '.agents/VERSION').read_text(encoding='utf-8')

    def test_the_path_from_0_2_4_to_0_2_5_keeps_the_config_bytes(self) -> None:
        env_before = self.snapshot(self.project / '.agents/team/env')
        result = self.update()
        self.assertIn('Upgrade path: 0.2.4 -> 0.2.5', result.stdout)
        self.assertEqual((self.project / '.agents/VERSION').read_text(encoding='utf-8'), self.release)
        self.assertTrue((self.project / '.agents/upgrade/0.2.5.md').is_file())
        self.assertEqual((self.project / CONFIG).read_bytes(), self.config.encode('utf-8'))
        self.assertEqual(self.snapshot(self.project / '.agents/team/env'), env_before)

    def test_a_team_that_pins_no_runner_gets_no_pin_line_from_doctor(self) -> None:
        ini = configparser.ConfigParser(interpolation=None, strict=False)
        ini.read_string(self.config)
        for section in ini.sections():
            if section.startswith('runner.'):
                with self.subTest(section=section):  # the fixture's team is one from before the pin
                    self.assertEqual(ini.get(section, 'version', fallback=''), '')
                    self.assertNotIn('{version}', ini.get(section, 'install', fallback=''))
        before = self.doctor()
        self.update()
        out = self.doctor()
        for words in PIN_WORDS:
            with self.subTest(words=words):
                self.assertNotIn(words, out)
        self.assertEqual(out.replace(self.release.strip(), '0.2.4'), before.replace(self.release.strip(), '0.2.4'))


class NoteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = NOTE.read_text(encoding='utf-8')
        self.flat = ' '.join(self.text.split())  # line breaks of the Markdown source do not matter

    def test_the_note_is_a_release_entry_without_steps(self) -> None:
        self.assertTrue(self.text.startswith('# 0.2.5\n\nFrom: 0.2.4\n\n'))
        self.assertEqual(re.findall(r'^From: (\S+)\s*$', self.text, re.MULTILINE), ['0.2.4'])
        self.assertEqual(re.findall(r'^\s*Step:', self.text, re.MULTILINE), [])
        self.assertEqual(list((ROOT / '.agents' / 'upgrade').glob('0.2.5/*')), [])
        self.assertIn('\nThere are no upgrade steps for this release.\n', self.text)
        self.assertNotIn('\u2014', self.text)
        self.assertNotIn('\u2013', self.text)
        self.assertNotIn('catalog/', self.text)  # the pack never names the catalog's path (tests/test_catalog.py)
        self.assertTrue(all(len(line) <= 120 for line in self.text.splitlines()))

    def test_the_note_names_what_an_existing_team_meets(self) -> None:
        for group, phrases in (
            ('what the update leaves alone', ('`.agents/team/config.ini` is kept as it is', 'storages', 'logins',
                                              'One config key is new and optional, `[runner.<runner>] version`',
                                              'a team that does not set it runs its CLIs as in 0.2.4, except as the '
                                              'second point below says')),
            ('1. the pin (T-50)', (
                '`[runner.<runner>] version`', '`<cli> --version`', '`{version}`',
                "a team's own `config.ini` is kept, so after the update it pins nothing",
                'in the box, before the agent CLI starts', 'unknown included', 'exit 78', '`wouf-cli-pin`',
                'A host run is not checked', 'to the version your bots run now',
                'after a boxed run under 0.2.5, `team result` shows it', '`version` takes the number alone',
                'From then on `.agents/bin/team update-cli` shows the releases since the pin',
                'it changes nothing', 'for a runner without a pin it reads nothing',
                '`npm install -g @anthropic-ai/claude-code@{version}`', '`.agents/bin/team image`',
                '`.agents/bin/team update --bots --yes`', '`team doctor`',
                'An install line that names `{version}` while `version` is empty')),
            ('2. Claude Code with --bare (T-50)', (
                '`--bare`', '`CLAUDE_CODE_OAUTH_TOKEN`', 'which bare mode does not read',
                'the run stops before anything is staged', '`ANTHROPIC_API_KEY`', 'In 0.2.4 such a run got the token')),
            ('3. the records and the lead', (
                '`cli_version`', '`run.json`', '`unknown` in host mode', '`team result`', '`team status`',
                '`team context`', 'claims gone quiet', '24 hours or more', 'nothing frees itself',
                'three more steps', 'blind reviews')),
            ('where the details are', ('CHANGELOG.md', '`[0.2.5]`', 'known limits'))):
            for phrase in phrases:
                with self.subTest(group=group, phrase=phrase):
                    self.assertIn(phrase, self.flat)


    def test_the_pins_the_note_names_are_the_shipped_ones(self) -> None:
        # A team's own config is kept, so the note is where an upgraded team reads the versions this release ships.
        ini = configparser.ConfigParser(interpolation=None, strict=False)
        ini.read_string(SHIPPED.read_text(encoding='utf-8'))
        named = dict(re.findall(r'`\[(runner\.[a-z]+)\] version = ([0-9][0-9A-Za-z.+-]*)`', self.flat))
        shipped = {section: ini.get(section, 'version') for section in ini.sections()
                   if section.startswith('runner.') and ini.get(section, 'version', fallback='')}
        self.assertEqual(named, shipped)
        self.assertEqual(sorted(named), ['runner.claude', 'runner.codex'])

    def test_the_way_to_a_pin_starts_where_an_upgraded_team_is(self) -> None:
        # Without a pin `team update-cli` reads nothing (upkeep.runner_report), so the note names it after the pin.
        self.assertLess(self.flat.index('set `version` in each `[runner.<runner>]` you pin'),
                        self.flat.index('`.agents/bin/team update-cli`'))


class ShippedConfigTest(unittest.TestCase):
    """The shipped config.ini documents the pin in comments and pins the two runners npm installs at a version."""

    def setUp(self) -> None:
        self.text = SHIPPED.read_text(encoding='utf-8')
        self.ini = configparser.ConfigParser(interpolation=None, strict=False)
        self.ini.read_string(self.text)

    def test_the_pin_is_documented_in_comments(self) -> None:
        comments = ' '.join(line.lstrip('#').strip() for line in self.text.splitlines() if line.startswith('#'))
        for phrase in ('version:', '{version} = the runner\'s version', 'Empty = no pin', '.agents/bin/team update-cli'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, comments)

    def test_claude_code_and_codex_are_pinned_and_agy_is_not(self) -> None:
        for name in ('claude', 'codex'):
            with self.subTest(runner=name):
                self.assertRegex(self.ini.get(f'runner.{name}', 'version'), r'^[0-9]+\.[0-9]+\.[0-9]+$')
                self.assertIn('@{version}', self.ini.get(f'runner.{name}', 'install'))
        self.assertEqual(self.ini.get('runner.agy', 'version'), '')
        self.assertNotIn('{version}', self.ini.get('runner.agy', 'install'))


if __name__ == '__main__':
    unittest.main()
