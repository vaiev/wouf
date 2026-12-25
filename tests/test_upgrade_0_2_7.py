"""The upgrade to 0.2.7 for a team from 0.2.6 (T-82), in the form of tests/test_upgrade_0_2_6.py: a team at 0.2.6
takes `team update --from` a local folder of release files signed with a throwaway key, and a folder another key
signed does not start; the team's own `config.ini` and bots are kept, byte for byte, and so is a release signers
file that `.pack-files` does not name; one it names (as `team init` writes it) takes the release's bytes. The
updater of 0.2.6 is the first that checks a signature by itself; `teamlib/update.py` has not changed since 0.2.6
(7c5ed4b), so the updater of this tree is the one a team at 0.2.6 has.

0.2.7 has no upgrade step; three things are done by hand, each only where it applies, and the shipped
.agents/upgrade/0.2.7.md says which: `[egress] ech` for agy with `network = egress`, the new `host_command` of
`[runner.claude]` for host mode (`{pack}` and `{log}` are filled in only by the new pack), and `@AGENTS.md` in a
`CLAUDE.md` of the team's own. The tests below tie each one to the code or the shipped config it names."""
from __future__ import annotations

import configparser
import hashlib
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_team_update_release as signed  # noqa: E402  (modules, so their own tests do not run again here)
import test_upgrade_0_2_1 as fixture  # noqa: E402
import test_upgrade_0_2_6 as previous  # noqa: E402
from test_readme_claims import BANNED, DASHES, NEVER  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.agents' / 'bin'))
from teamlib import init, usage  # noqa: E402

NOTE = ROOT / '.agents' / 'upgrade' / '0.2.7.md'
SHIPPED = ROOT / '.agents' / 'team' / 'config.ini'
CONFIG = fixture.CONFIG
MANIFEST = fixture.MANIFEST
SIGNERS = signed.SIGNERS
BOTS = '.agents/team/bots/'
# The release signers file of 0.2.6 (a6e23f7, the release key and the date of 0.2.6); 0.2.7 ships it unchanged, so a
# managed file a team left as 0.2.6 shipped it stays the same. A new key line changes this digest, and the note must
# then say what it changes.
SIGNERS_0_2_6 = 'fd66cdfa03cb271a8e0869dea8759013aea490c2e3a1f11e09d623c85c956f4c'
# The host_command of [runner.claude] as 0.2.6 shipped it, and what 0.2.7 adds to its end (T-79).
OLD_HOST = 'claude -p {prompt} --permission-mode acceptEdits'
RULES = ' --allowedTools "Read(/{pack}/**)" "Bash(python3 {log} add:*)"'
# The hosts a full agy run needed as ECH exceptions in the check of 2026-12-24 (T-70), as the shipped config says.
ECH = ('oauth2.googleapis.com', 'daily-cloudcode-pa.googleapis.com', 'www.googleapis.com')


def setUpModule() -> None:
    fixture.setUpModule()


def shipped() -> configparser.ConfigParser:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(SHIPPED, encoding='utf-8')
    return ini


class UpgradeTo027Test(fixture.UpgradeTo021Test):
    """setUp and its helpers come from the 0.2.1 test (a team in host mode with a config edited by hand, bot storages
    and logins), the signing helpers from the 0.2.6 test; this class runs none of their paths."""
    test_the_real_path_from_0_2_0_to_0_2_1 = None
    test_a_second_update_changes_nothing = None

    key, trust, fingerprint, team = (previous.UpgradeTo026Test.key, previous.UpgradeTo026Test.trust,
                                     previous.UpgradeTo026Test.fingerprint, previous.UpgradeTo026Test.team)
    pack_files, make_release, sign = (signed.ReleaseTest.pack_files, signed.ReleaseTest.make_release,
                                      signed.ReleaseTest.sign)

    def setUp(self) -> None:
        super().setUp()
        (self.project / '.agents/VERSION').write_text('0.2.6\n', encoding='utf-8')
        # The team's config keeps the host_command of [runner.claude] that 0.2.6 shipped.
        new = f'\nhost_command = {OLD_HOST}{RULES}\n'
        self.assertEqual(self.config.count(new), 1)
        self.config = self.config.replace(new, f'\nhost_command = {OLD_HOST}\n')
        (self.project / CONFIG).write_bytes(self.config.encode('utf-8'))
        # A bot of the team's own and a note the team wrote into a shipped bot.
        bots = self.project / BOTS
        (bots / 'archivist.md').write_text('---\nid: archivist\nname: Archivist\nrole: worker\nstatus: proposed\n'
                                           'runner: auto\ntier: light\nconnectors: none\n---\n\n# Archivist\n',
                                           encoding='utf-8')
        with (bots / 'worker.md').open('a', encoding='utf-8') as out:
            out.write('\n- Learned: the suite runs in parallel.\n')
        self.owner = self.key('owner')
        self.line = self.trust('owner', self.owner)  # commits both; the release carries the same signers file
        if (self.source / '.agents/VERSION').read_text() != '0.2.7\n':
            # The release is 0.2.7, whatever release this tree is at: ahead of it before the bump, behind it after.
            (self.source / '.agents/VERSION').write_text('0.2.7\n', encoding='utf-8')
            self.commit(self.source)

    def kept(self) -> dict:
        """What the update must leave as it is: the team's config, its bots, storages and logins, and here its signers
        file too, which is the release's byte for byte (trust writes the same file on both sides)."""
        files = self.snapshot(self.project)
        return {name: data for name, data in files.items()
                if name in (CONFIG, SIGNERS) or name.startswith((BOTS, '.agents/team/env/'))}

    def test_a_team_at_0_2_6_takes_a_signed_release_folder_and_keeps_its_own_files(self) -> None:
        before, kept = self.snapshot(self.project), self.kept()
        self.assertEqual(len([name for name in kept if name.startswith(BOTS)]),
                         len(list((self.project / BOTS).glob('*.md'))))
        self.release = self.root / 'release-other'
        self.make_release(version='0.2.7', key=self.key('other'))
        refused = self.team('update', '--from', str(self.release), '--yes')
        self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
        self.assertEqual(refused.stderr.strip().splitlines()[-1],
                         'refused: signature: not by a key of the installed .agents/release_signers', refused.stderr)
        self.assertNotIn('Upgrade path', refused.stdout)
        self.assertEqual(self.snapshot(self.project), before)
        self.release = self.root / 'release'
        self.make_release(version='0.2.7')
        plan = self.team('update', '--from', str(self.release))
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        self.assertEqual(self.snapshot(self.project), before)
        result = self.team('update', '--from', str(self.release), '--yes')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for said in (plan.stdout, result.stdout):
            self.assertIn(f'Source: release 0.2.7, signed by owner ({self.fingerprint(self.owner)})', said)
            self.assertIn('Upgrade path: 0.2.6 -> 0.2.7', said)
            self.assertNotIn('unsigned source', said)
            self.assertNotIn('release signers change', said)
        self.assertEqual((self.project / '.agents/VERSION').read_text(encoding='utf-8'), '0.2.7\n')
        self.assertEqual((self.project / '.agents/upgrade/0.2.7.md').read_bytes(), NOTE.read_bytes())
        self.assertEqual(self.kept(), kept)
        self.assertEqual((self.project / CONFIG).read_bytes(), self.config.encode('utf-8'))
        self.assertIn(self.line, (self.project / SIGNERS).read_text(encoding='utf-8'))

    def test_a_signers_file_the_pack_manages_takes_the_release_bytes_and_one_it_does_not_is_kept(self) -> None:
        """The review of T-82: config.ini and bots live under .agents/team/, which no update writes; the signers file
        is a pack file when .pack-files names it (team init names it), so a signed update gives it the release's
        bytes, a comment the team committed in it included. Only a signers file that .pack-files does not name is
        kept as it is."""
        self.release = self.root / 'release'
        self.make_release(version='0.2.7')
        ours = (self.project / SIGNERS).read_text(encoding='utf-8') + '# our own comment\n'
        (self.project / SIGNERS).write_text(ours, encoding='utf-8')
        self.commit(self.project)
        self.assertIn(SIGNERS, (self.project / MANIFEST).read_text(encoding='utf-8').splitlines())
        result = self.team('update', '--from', str(self.release), '--yes')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f'release signers change: {self.fingerprint(self.owner)}', result.stdout)
        self.assertEqual((self.project / SIGNERS).read_bytes(), (self.source / SIGNERS).read_bytes())
        self.assertNotIn('# our own comment', (self.project / SIGNERS).read_text(encoding='utf-8'))
        self.assertEqual((self.project / CONFIG).read_bytes(), self.config.encode('utf-8'))

    def test_a_signers_file_the_pack_does_not_manage_is_kept_byte_for_byte(self) -> None:
        self.release = self.root / 'release'
        self.make_release(version='0.2.7')
        ours = (self.project / SIGNERS).read_text(encoding='utf-8') + '# our own comment\n'
        (self.project / SIGNERS).write_text(ours, encoding='utf-8')
        names = (self.project / MANIFEST).read_text(encoding='utf-8').splitlines()
        (self.project / MANIFEST).write_text('\n'.join(n for n in names if n != SIGNERS) + '\n', encoding='utf-8')
        self.commit(self.project)
        result = self.team('update', '--from', str(self.release), '--yes')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('release signers kept: the installed file is not managed by the pack', result.stdout)
        self.assertNotIn('release signers change', result.stdout)
        self.assertEqual((self.project / SIGNERS).read_text(encoding='utf-8'), ours)

    def test_the_new_host_command_copied_after_the_update_names_the_pack(self) -> None:
        self.release = self.root / 'release'
        self.make_release(version='0.2.7')
        done = self.team('update', '--from', str(self.release), '--yes')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        team = configparser.ConfigParser(interpolation=None)
        team.read(self.project / CONFIG, encoding='utf-8')
        self.assertEqual(team['runner.claude']['host_command'], OLD_HOST)  # the update kept the team's line
        released = configparser.ConfigParser(interpolation=None)
        released.read(self.source / CONFIG, encoding='utf-8')
        self.assertEqual(released['runner.claude']['host_command'], OLD_HOST + RULES)
        # The step by hand: the shipped line into the team's config, Claude Code as the team's runner.
        text = self.config.replace(f'\nhost_command = {OLD_HOST}\n', f'\nhost_command = {OLD_HOST}{RULES}\n', 1)
        (self.project / CONFIG).write_bytes(text.replace('\nrunner = fake\n', '\nrunner = claude\n', 1)
                                            .encode('utf-8'))
        brief = self.root / 'brief.md'
        brief.write_text('Objective: nothing\n', encoding='utf-8')
        run = self.team('run', 'worker', 'T-1', '--brief', str(brief), '--dry-run')
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        argv = json.loads(run.stdout)['argv']
        pack = str((self.project / '.agents').resolve())
        self.assertIn(f'Read(/{pack}/**)', argv)
        self.assertIn(f'Bash(python3 {pack}/bin/log add:*)', argv)
        self.assertFalse([part for part in argv if '{pack}' in part or '{log}' in part], argv)


class ByHandTest(unittest.TestCase):
    """What each step by hand rests on, in this tree."""

    def test_the_shipped_host_command_is_the_old_one_with_the_two_rules(self) -> None:
        self.assertEqual(shipped()['runner.claude']['host_command'], OLD_HOST + RULES)

    def test_the_shipped_config_names_the_three_ech_hosts_and_sets_none(self) -> None:
        text = SHIPPED.read_text(encoding='utf-8')
        comments = ' '.join(line.lstrip('#').strip() for line in text.splitlines() if line.startswith('#'))
        self.assertIn('a full agy run needed ECH exceptions for %s, %s and %s.' % ECH, comments)
        self.assertNotRegex(text, r'(?m)^\s*ech\s*=')

    def test_only_an_import_of_agents_md_counts_not_a_mention(self) -> None:
        for text in (b'@AGENTS.md\n', b'# Notes\n\n@AGENTS.md\n'):
            with self.subTest(text=text):
                self.assertTrue(init.leads('CLAUDE.md', text))
        for text in (b'Read AGENTS.md first.\n', b'See `AGENTS.md`.\n', b'```\n@AGENTS.md\n```\n'):
            with self.subTest(text=text):
                self.assertFalse(init.leads('CLAUDE.md', text))

    def test_the_release_signers_file_is_the_one_of_0_2_6(self) -> None:
        self.assertEqual(hashlib.sha256((ROOT / SIGNERS).read_bytes()).hexdigest(), SIGNERS_0_2_6)


class NoteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = NOTE.read_text(encoding='utf-8')
        self.flat = ' '.join(self.text.split())

    def test_the_note_is_a_release_entry_without_a_step(self) -> None:
        self.assertTrue(self.text.startswith('# 0.2.7\n\nFrom: 0.2.6\n\n**The first update that checks a signature '
                                             'by itself.** '))
        self.assertEqual(re.findall(r'^From: (\S+)\s*$', self.text, re.MULTILINE), ['0.2.6'])
        self.assertEqual(re.findall(r'^Step: ', self.text, re.MULTILINE), [])
        self.assertFalse((ROOT / '.agents' / 'upgrade' / '0.2.7').exists())
        long = [line for line in self.text.splitlines() if len(line) > 120]
        self.assertEqual(long, [])

    def test_the_note_says_what_the_signature_check_checks(self) -> None:
        for phrase in ('The updater that does this update is the one of 0.2.6',
                       'before it unpacks anything', '`SHA256SUMS.sig`', 'the namespace `wouf-release`',
                       'a key of the installed `.agents/release_signers`, not one the release brings',
                       '`wouf-0.2.7.tar.gz` and the tar inside it', 'the digests that `SHA256SUMS` lists',
                       'a plain file or folder below `wouf-0.2.7/`',
                       '`Source: release 0.2.7, signed by NAME (SHA256:...)`',
                       "the release key's fingerprint in `README.md`",
                       'A signature says who published the bytes, not that the code is safe',
                       'With `--unsigned` none of this is checked'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)

    def test_the_note_says_what_is_kept(self) -> None:
        self.assertNotIn('`.agents/release_signers` are kept', self.flat)  # the review of T-82: it is managed
        for phrase in ('`.agents/team/config.ini` and your `team/bots/*.md` are kept as they are',
                       'the update gives it the bytes of the release, and a line or comment you added to it is gone',
                       '`release signers change:`',
                       'the `.agents/release_signers` of 0.2.6',
                       '`release signers kept: the installed file is not managed by the pack`',
                       'the upgrade never touches bot storages or logins',
                       'each only where it applies', 'A team that none of them applies to has nothing to do'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)

    def test_the_note_names_the_three_steps_by_hand_and_what_goes_on_without_them(self) -> None:
        blocks = re.findall(r'^  ```ini\n((?:  .*\n)*?)  ```\n', self.text, re.MULTILINE)
        self.assertEqual(len(blocks), 1)
        block = configparser.ConfigParser(interpolation=None)
        block.read_string(''.join(line[2:] + '\n' for line in blocks[0].splitlines()))
        self.assertEqual(block.sections(), ['egress'])
        self.assertEqual(usage.egress_ech(block), list(ECH))  # the way a run reads it
        for phrase in ('**agy with `network = egress`: set `[egress] ech`.**',
                       'Without it agy cannot sign in', '`result=refused reason=ech`',
                       'checks the visible server name only',
                       '**Host mode with Claude Code: take the new `host_command`.**',
                       '`[runner.claude]`', '`--permission-mode acceptEdits`', '`%s`' % RULES.strip(),
                       '`wouf-0.2.7/.agents/team/config.ini`',
                       'after the update, not before', '`{pack}` and `{log}`',
                       'Without it the bot stays refused reading its rules and its role and writing its log line',
                       "two rules on top of the CLI's own permissions",
                       'still runs as your own user, with no sandbox',
                       '**A `CLAUDE.md` of your own: add `@AGENTS.md`.**',
                       'on a line of its own, outside a code block',
                       '`AGENTS.md` named in words or in backticks loads nothing',
                       'does not read `AGENTS.md`, so it does not meet the team'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)
        steps = [self.flat.index(p) for p in ('`[egress] ech`.**', '`host_command`.**', '`@AGENTS.md`.**')]
        self.assertNotIn('no more', self.flat)  # the two rules add to the CLI's permissions; they fence in nothing
        self.assertEqual(steps, sorted(steps))

    def test_the_note_names_what_else_an_existing_team_meets(self) -> None:
        for phrase in ('a script that reads the list of commands from bare `team` must call `team help`',
                       'whose TLS server name is not the name the bot asked for',
                       '`[egress] key_ca`', '`[runner.<runner>] key_route` takes `host=ADDRESS:PORT`',
                       'sets none of them',
                       '`CHANGELOG.md`, `[0.2.7]`'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)

    def test_no_word_claims_more_than_a_check_shows_and_no_long_dash(self) -> None:
        lower = self.text.lower()
        for word in BANNED + NEVER + ('compliant', 'secure', 'verified install', 'only tool'):
            with self.subTest(word=word):
                self.assertNotIn(word, lower)
        for dash in DASHES:
            self.assertNotIn(dash, self.text)


if __name__ == '__main__':
    unittest.main()
