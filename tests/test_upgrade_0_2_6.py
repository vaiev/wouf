"""The upgrade to 0.2.6 for a team from 0.2.5 (T-67): the pack no longer ships example bots and connectors, and a
connector is read in team/connectors alone. The update itself is done by the updater the team has (0.2.5's), which
retires the pack's connectors and can copy nothing into the team; its backup holds them. So `team doctor`, which that
updater runs afterwards, names each connector an active bot lost and the command that brings it back, and
`team connector restore` copies every connector a team bot names from the pack's old folder or the newest backup
that holds it into team/connectors: a preview first, nothing over a file the team has. The shipped
.agents/upgrade/0.2.6.md says so. Nothing here reads the repository's extras/ folder: the pack suite passes
without it.

The release notes (T-68) add: the same upgrade from a folder of release files signed with a throwaway key, which a
folder signed by another key does not start; the check by hand that the note shows for the last unsigned step, run
on such a release; and what else the note tells an existing team. The team of this fixture is at 0.2.5 with this
tree's updater. The updater 0.2.5 shipped, which clones and checks no signature, is not run by any test."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_team_update_release as signed  # noqa: E402  (modules, so their own tests do not run again here)
import test_upgrade_0_2_1 as fixture  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NOTE = ROOT / '.agents' / 'upgrade' / '0.2.6.md'
MANIFEST = fixture.MANIFEST
CONFIG = ROOT / '.agents' / 'team' / 'config.ini'
SIGNERS = signed.SIGNERS
OLD = '.agents/connectors/'
TEAM = '.agents/team/connectors/'
BLOCK = '```json\n{"transport": "http", "url": "https://mcp.example.invalid/%s", "headers": {}}\n```\n'


def connector(name: str) -> bytes:
    """A connector as the pack shipped one until 0.2.5: no secret, no install line, one server block."""
    return (f'---\nname: {name}\nkind: mcp\nsecrets:\ninstall:\naccess: read-only\n---\n\n# Connector: {name}\n\n'
            + BLOCK % name).encode('utf-8')


def setUpModule() -> None:
    fixture.setUpModule()


class UpgradeTo026Test(fixture.UpgradeTo021Test):
    """setUp and its helpers come from the 0.2.1 test; this class runs none of its paths."""
    test_the_real_path_from_0_2_0_to_0_2_1 = None
    test_a_second_update_changes_nothing = None

    def setUp(self) -> None:
        super().setUp()
        (self.project / '.agents/VERSION').write_text('0.2.5\n', encoding='utf-8')
        # A pack as 0.2.5 installed it: example connectors and bots in the pack, named in the manifest.
        self.old = {OLD + 'README.md': b'# Connectors\n', '.agents/bots/writer.md': b'---\nid: writer\n---\n'}
        self.old.update({f'{OLD}{name}.md': connector(name) for name in ('context7', 'github', 'memory')})
        for name, data in self.old.items():
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        # An active bot names one connector, a proposed bot another; nobody names the third.
        self.name_connectors('worker', 'github', status='active')
        self.name_connectors('research', 'context7, github', status='proposed')
        (self.project / MANIFEST).write_text('\n'.join(self.managed(self.project)) + '\n', encoding='utf-8')
        self.commit(self.project)
        if (self.source / '.agents/VERSION').read_text() != '0.2.6\n':
            # The release is 0.2.6, whatever release this tree is at now (0.2.7 since T-82): its path stops there.
            (self.source / '.agents/VERSION').write_text('0.2.6\n', encoding='utf-8')
            self.commit(self.source)
        self.assertFalse((self.source / '.agents/connectors').exists())
        self.assertFalse((self.source / '.agents/bots').exists())

    def name_connectors(self, member: str, value: str, status: str) -> None:
        path = self.project / '.agents/team/bots' / f'{member}.md'
        text = re.sub(r'(?m)^connectors:.*$', f'connectors: {value}', path.read_text(encoding='utf-8'), count=1)
        path.write_text(re.sub(r'(?m)^status:.*$', f'status: {status}', text, count=1), encoding='utf-8')

    def team(self, *args: str, env=None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.project / '.agents/bin/team'), *args],
                              cwd=self.project, env={**self.env, **(env or {})}, capture_output=True, text=True, timeout=300)

    def updated(self) -> subprocess.CompletedProcess:
        """The update as the team's updater does it: the pack's connectors retire, then team doctor runs."""
        return self.team('update', '--unsigned', '--from', str(self.source), '--yes')

    # ---- a release signed with a throwaway key (T-68)

    pack_files, make_release, sign = (signed.ReleaseTest.pack_files, signed.ReleaseTest.make_release,
                                      signed.ReleaseTest.sign)

    def key(self, name: str) -> Path:
        path = self.root / f'key-{name}'
        done = subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', name, '-f', str(path)],
                              capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return path

    def trust(self, name: str, key: Path) -> str:
        """The team and the release carry one signers file with this key; returns its line."""
        public = ' '.join(Path(str(key) + '.pub').read_text().split()[:2])
        line = f'{name} namespaces="{signed.NAMESPACE}" {public}'
        for folder in (self.project, self.source):
            (folder / SIGNERS).write_text('# release signers\n' + line + '\n', encoding='utf-8')
        (self.project / MANIFEST).write_text('\n'.join(self.managed(self.project)) + '\n', encoding='utf-8')
        self.commit(self.project)
        self.commit(self.source)
        return line

    def fingerprint(self, key: Path) -> str:
        done = subprocess.run(['ssh-keygen', '-l', '-E', 'sha256', '-f', str(key) + '.pub'], capture_output=True,
                              text=True, check=True)
        return done.stdout.split()[1]

    def test_a_team_at_0_2_5_takes_a_signed_release_folder_and_not_one_another_key_signed(self) -> None:
        self.owner, other = self.key('owner'), self.key('other')
        self.trust('owner', self.owner)
        before = self.snapshot(self.project)
        self.release = self.root / 'release-other'
        self.make_release(version='0.2.6', key=other)
        refused = self.team('update', '--from', str(self.release), '--yes')
        self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
        self.assertEqual(refused.stderr.strip().splitlines()[-1],
                         'refused: signature: not by a key of the installed .agents/release_signers', refused.stderr)
        self.assertNotIn('Upgrade path', refused.stdout)
        self.assertEqual(self.snapshot(self.project), before)
        self.release = self.root / 'release'
        self.make_release(version='0.2.6')
        result = self.team('update', '--from', str(self.release), '--yes')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)  # doctor has an item to fix
        self.assertIn(f'Source: release 0.2.6, signed by owner ({self.fingerprint(self.owner)})', result.stdout)
        self.assertNotIn('unsigned source', result.stdout)
        self.assertIn('Upgrade path: 0.2.5 -> 0.2.6', result.stdout)
        for name in self.old:
            self.assertIn('  ' + name + '\n', result.stdout.split('Retired: ', 1)[1])
        self.assertEqual((self.project / '.agents/VERSION').read_text(encoding='utf-8'), '0.2.6\n')
        self.assertIn('fix  worker: connector github is not in team/connectors/\n'
                      '     → .agents/bin/team connector restore', result.stdout)

    def test_the_notes_check_by_hand_passes_on_a_signed_release_and_gives_a_source_the_update_takes(self) -> None:
        self.owner = self.key('owner')
        line = self.trust('owner', self.owner)
        self.release = self.root / 'hand'
        self.make_release(version='0.2.6')
        (self.release / 'release_signers').write_text(line + '\n', encoding='utf-8')
        block = re.search(r'```bash\n(.*?)```', NOTE.read_text(encoding='utf-8'), re.DOTALL).group(1)
        commands = [c.replace(' -I NAME ', ' -I owner ') for c in block.splitlines()]
        self.assertEqual([c.split()[0] for c in commands], ['ssh-keygen', 'grep', 'tar', 'git', 'git', 'git'])
        if not shutil.which('sha256sum'):  # the note names the other tool for a computer without it
            commands[1] = commands[1].replace('sha256sum -c -', 'shasum -a 256 -c -')
        said = []
        for command in commands:
            done = subprocess.run(['sh', '-c', command], cwd=self.release, env=self.env, capture_output=True,
                                  text=True, timeout=120)
            self.assertEqual(done.returncode, 0, command + '\n' + done.stdout + done.stderr)
            said.append(done.stdout)
        self.assertEqual(said[0], f'Good "wouf-release" signature for owner with ED25519 key '
                                  f'{self.fingerprint(self.owner)}\n')
        self.assertEqual(said[1], 'wouf-0.2.6.tar.gz: OK\n')
        # The folder is now a git repository, the kind of source the updater of 0.2.5 takes; this tree's updater
        # takes it as an unsigned one.
        result = self.team('update', '--unsigned', '--from', str(self.release / 'wouf-0.2.6'), '--yes')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)  # doctor has an item to fix
        self.assertIn('Upgrade path: 0.2.5 -> 0.2.6', result.stdout, result.stdout + result.stderr)
        self.assertEqual((self.project / '.agents/VERSION').read_text(encoding='utf-8'), '0.2.6\n')

    def test_the_update_retires_the_pack_connectors_and_doctor_names_the_way_back(self) -> None:
        result = self.updated()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)  # doctor has an item to fix
        self.assertIn('Upgrade path: 0.2.5 -> 0.2.6', result.stdout)
        for name in self.old:
            self.assertIn('  ' + name + '\n', result.stdout.split('Retired: ', 1)[1])
        for folder in ('.agents/connectors', '.agents/bots'):  # the update leaves an emptied folder in place
            self.assertEqual([p for p in (self.project / folder).rglob('*') if not p.is_dir()], [], folder)
        self.assertEqual((self.project / '.agents/VERSION').read_text(encoding='utf-8'), '0.2.6\n')
        self.assertFalse((self.project / TEAM).exists())
        self.assertIn('fix  worker: connector github is not in team/connectors/\n'
                      '     → .agents/bin/team connector restore', result.stdout)
        self.assertNotIn('context7', result.stdout.split('Running team doctor:', 1)[1])  # a proposed bot: no item
        self.assertIn('1 item(s) to fix', result.stdout)

    def test_restore_previews_then_copies_from_the_backup_and_doctor_is_content(self) -> None:
        self.updated()
        before = self.snapshot(self.project)
        backup = sorted(k for k in self.backups(before))[-1].rsplit('/', 1)[1][:-len('.tar.gz')]
        preview = self.team('connector', 'restore')
        self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
        def shown(name: str, bots: str) -> str:
            return (f'team/connectors/{name}.md  from backup {backup} (.agents/connectors/{name}.md)\n'
                    f'    named by: {bots}\n    install: nothing\n    secrets: none\n'
                    f'    server: {{"transport": "http", "url": "https://mcp.example.invalid/{name}", "headers": {{}}}}\n')

        self.assertEqual(preview.stdout, shown('context7', 'research (proposed)')
                         + shown('github', 'research (proposed), worker (active)')
                         + '2 connector(s) to copy; nothing written. Run with --yes to copy.\n')
        self.assertEqual(self.snapshot(self.project), before)
        done = self.team('connector', 'restore', '--yes')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('2 connector(s) copied into team/connectors/', done.stdout)
        for name in ('context7', 'github'):
            with self.subTest(connector=name):
                self.assertEqual((self.project / TEAM / f'{name}.md').read_bytes(), self.old[f'{OLD}{name}.md'])
                self.assertEqual((self.project / TEAM / f'{name}.md').stat().st_mode & 0o777, 0o644)
        self.assertEqual(sorted(p.name for p in (self.project / TEAM).iterdir()), ['context7.md', 'github.md'])
        self.assertNotIn('team/connectors', (self.project / MANIFEST).read_text(encoding='utf-8'))
        after = self.snapshot(self.project)
        self.assertEqual({k: v for k, v in after.items() if not k.startswith(TEAM)}, before)
        doctor = self.team('doctor')
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertNotIn('connector', doctor.stdout)
        brief = self.root / 'brief.md'
        brief.write_text('Objective: nothing\n', encoding='utf-8')
        run = self.team('run', 'worker', 'T-1', '--brief', str(brief), '--dry-run')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)['connectors'], ['github'])
        again = self.team('connector', 'restore', '--yes')
        self.assertEqual((again.returncode, again.stdout), (0, 'every connector your bots name is in team/connectors/\n'))

    def test_a_connector_the_team_wrote_itself_is_kept(self) -> None:
        own = b'# the team wrote this one\n\n' + connector('github')
        (self.project / TEAM).mkdir()
        (self.project / TEAM / 'github.md').write_bytes(own)
        result = self.updated()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)  # the active bot has its connector
        done = self.team('connector', 'restore', '--yes')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual((self.project / TEAM / 'github.md').read_bytes(), own)
        self.assertNotIn('github', done.stdout)
        self.assertEqual((self.project / TEAM / 'context7.md').read_bytes(), self.old[OLD + 'context7.md'])

    def test_a_connector_the_team_kept_in_the_pack_folder_is_copied_from_there(self) -> None:
        # A file the team wrote into .agents/connectors/ was found there until 0.2.5; it is no pack file, so the
        # update keeps it, and restore copies it to where 0.2.6 reads (the file itself stays).
        mine = connector('mine').replace(b'install:\n', b'install: npx -y example@1.0.0 setup\n') \
            .replace(b'secrets:\n', b'secrets: MINE_TOKEN\n')
        (self.project / OLD / 'mine.md').write_bytes(mine)
        self.name_connectors('worker', 'mine', status='active')
        self.commit(self.project)
        self.assertEqual(self.updated().returncode, 1)
        done = self.team('connector', 'restore', '--yes')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('team/connectors/mine.md  from .agents/connectors/mine.md\n    named by: worker (active)\n'
                      '    install: npx -y example@1.0.0 setup\n    secrets: MINE_TOKEN\n    server: {"transport"',
                      done.stdout)
        self.assertEqual((self.project / TEAM / 'mine.md').read_bytes(), mine)
        self.assertEqual((self.project / OLD / 'mine.md').read_bytes(), mine)

    def test_a_connector_nobody_shipped_is_named_and_the_command_fails(self) -> None:
        self.name_connectors('worker', 'github, elsewhere', status='active')
        self.commit(self.project)
        self.updated()
        before = self.snapshot(self.project)
        for args in ((), ('--yes',)):
            with self.subTest(args=args):
                done = self.team('connector', 'restore', *args)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn('elsewhere: not in .agents/connectors/ and in no update backup; write '
                              'team/connectors/elsewhere.md', done.stderr)
        self.assertEqual((self.project / TEAM / 'github.md').read_bytes(), self.old[OLD + 'github.md'])
        self.assertFalse((self.project / TEAM / 'elsewhere.md').exists())
        self.assertEqual({k: v for k, v in self.snapshot(self.project).items() if not k.startswith(TEAM)}, before)

    def test_the_backup_is_found_where_the_updater_wrote_it_with_the_team_folder_elsewhere(self) -> None:
        self.updated()
        elsewhere = self.root / 'team-elsewhere'
        shutil.copytree(self.project / '.agents/team', elsewhere, ignore=shutil.ignore_patterns('backups'))
        done = self.team('connector', 'restore', '--yes', env={'WOUF_TEAM_DIR': str(elsewhere)})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual((elsewhere / 'connectors/github.md').read_bytes(), self.old[OLD + 'github.md'])
        self.assertFalse((self.project / TEAM).exists())

    def test_a_linked_team_connectors_folder_or_target_is_refused_and_nothing_is_written(self) -> None:
        self.updated()
        outside = self.root / 'outside'
        outside.mkdir()
        (self.project / '.agents/team/connectors').symlink_to(outside, target_is_directory=True)
        done = self.team('connector', 'restore', '--yes')
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn('team/connectors is not a plain folder', done.stderr)
        self.assertEqual(list(outside.iterdir()), [])
        (self.project / '.agents/team/connectors').unlink()
        (self.project / TEAM).mkdir()
        (self.project / TEAM / 'github.md').symlink_to(outside / 'github.md')  # doctor calls a dangling link missing
        done = self.team('connector', 'restore', '--yes')
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('github: team/connectors/github.md is there but is no file; remove it and run again', done.stderr)
        self.assertNotIn('every connector', done.stdout)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertTrue((self.project / TEAM / 'github.md').is_symlink())
        self.assertEqual((self.project / TEAM / 'context7.md').read_bytes(), self.old[OLD + 'context7.md'])

    def test_a_backup_that_is_no_archive_or_holds_a_link_under_the_name_is_passed_over(self) -> None:
        self.updated()
        folder = self.project / '.agents/team/backups'
        real = sorted(folder.glob('*.tar.gz'))[-1]
        (folder / '99991231T000000.000000Z-00000000.tar.gz').write_bytes(b'not an archive')
        with tarfile.open(folder / '99991231T000001.000000Z-00000001.tar.gz', 'w:gz') as archive:
            info = tarfile.TarInfo('.agents/connectors/github.md')
            info.type, info.linkname = tarfile.SYMTYPE, '/etc/hostname'
            archive.addfile(info)
        done = self.team('connector', 'restore', '--yes')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(f'team/connectors/github.md  from backup {real.name[:-len(".tar.gz")]} ', done.stdout)
        self.assertEqual((self.project / TEAM / 'github.md').read_bytes(), self.old[OLD + 'github.md'])

    def test_a_key_shaped_value_in_a_restored_connector_is_refused(self) -> None:
        self.updated()
        leaky = connector('mine') + ('token: sk-' + 'ant-api03-' + 'A' * 40 + '\n').encode('ascii')
        (self.project / OLD).mkdir(exist_ok=True)
        (self.project / OLD / 'mine.md').write_bytes(leaky)
        self.name_connectors('worker', 'mine', status='active')
        done = self.team('connector', 'restore', '--yes')
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('mine: .agents/connectors/mine.md holds a value that looks like a key', done.stderr)
        self.assertNotIn('A' * 40, done.stdout + done.stderr)
        self.assertFalse((self.project / TEAM / 'mine.md').exists())

    def test_other_arguments_are_refused(self) -> None:
        for args in (('connector',), ('connector', 'restore', 'x'), ('connector', 'add', 'x'),
                     ('connector', 'restore', '--yes', '--yes')):
            with self.subTest(args=args):
                done = self.team(*args)
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                self.assertIn('team connector restore [--yes]', done.stderr)

    def test_a_team_that_names_no_connector_updates_cleanly_and_gets_no_folder(self) -> None:
        self.name_connectors('worker', 'none', status='active')
        self.name_connectors('research', 'none', status='proposed')
        self.commit(self.project)
        result = self.updated()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        done = self.team('connector', 'restore', '--yes')
        self.assertEqual((done.returncode, done.stdout), (0, 'every connector your bots name is in team/connectors/\n'))
        self.assertFalse((self.project / TEAM).exists())


class NoteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = NOTE.read_text(encoding='utf-8')
        self.flat = ' '.join(self.text.split())

    def test_the_note_is_a_release_entry_with_one_manual_step(self) -> None:
        self.assertTrue(self.text.startswith('# 0.2.6\n\nFrom: 0.2.5\n\n'))
        self.assertEqual(re.findall(r'^From: (\S+)\s*$', self.text, re.MULTILINE), ['0.2.5'])
        self.assertEqual(re.findall(r'^Step: ', self.text, re.MULTILINE), [])
        self.assertTrue(self.text.startswith('# 0.2.6\n\nFrom: 0.2.5\n\n**The upgrade step: your connectors.** '))
        self.assertTrue(all(len(line) <= 120 for line in self.text.splitlines()))

    def test_the_note_names_what_an_existing_team_meets(self) -> None:
        for phrase in ('`.agents/bots/`', '`.agents/connectors/`', '`extras/`', '`team/connectors/<name>.md`',
                       '**The upgrade step: your connectors.**', '`.agents/bin/team connector restore`', '`--yes`',
                       'every connector a team bot names', 'a proposed bot',
                       "the update's backup", 'is kept', '`team doctor` names',
                       '`team bot add ID --from DIR`'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)

    def test_the_note_shows_the_check_by_hand_for_the_last_unsigned_step(self) -> None:
        for phrase in ('**The step from 0.2.5 is the last one without a signature.**',
                       'it clones a git repository and checks no signature', 'In a new, empty folder',
                       '`SHA256SUMS`, `SHA256SUMS.sig` and `wouf-0.2.6.tar.gz`',
                       "`install.sh` between the quotes after `SIGNERS=`",
                       '`.agents/release_signers` at the tag',
                       '`Good "wouf-release" signature for NAME with ED25519 key SHA256:...`',
                       '`wouf-0.2.6.tar.gz: OK`', 'That line alone proves little',
                       'Compare the fingerprint it prints with the one wouf.dev shows and the one in the text of '
                       'the release tag, and stop if they differ',
                       '`.agents/bin/team update --from /path/to/wouf-0.2.6`',
                       'tried by hand on 2026-12-24', 'no test runs the updater of 0.2.5'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)
        block = re.search(r'```bash\n(.*?)```', self.text, re.DOTALL).group(1)
        self.assertEqual(self.text.count('```bash\n'), 1)
        self.assertIn("grep '  wouf-0.2.6.tar.gz$' SHA256SUMS | sha256sum -c -\n", block)  # one archive's line
        self.assertNotIn('--ignore-missing', self.text)
        self.assertNotRegex(block, r'\|\s*(sh|bash)\b')  # nothing is piped into a shell
        self.assertLess(self.flat.index('Compare the fingerprint'), self.flat.index('`.agents/bin/team update --from'))

    def test_the_note_names_what_else_an_existing_team_meets(self) -> None:
        for phrase in ('From 0.2.6 on, `team update` takes signed release files', '`--to X.Y.Z`', '`--from DIR`',
                       'until a key in the installed `.agents/release_signers` signed `SHA256SUMS`',
                       'now needs `--unsigned`', 'no signature was checked',
                       '**A restored connector is the copy of 0.2.5.**', '`@playwright/mcp@latest`',
                       '`extras/connectors/`', 'copy those two files into `team/connectors/` by hand',
                       '`.agents/tools/egress_proxy.py`', '`.agents/tools/key_proxy.py`',
                       'a copy never updates itself', 'empty `[egress] proxy` and `[egress] key_proxy`',
                       "`egress proxy: the pack's`", 'delete your copies',
                       "**An empty `[egress] proxy` now means the pack's file.**",
                       'a `team bot login` and the prefix build', 'where 0.2.5 gave them none',
                       '`CHANGELOG.md`, `[0.2.6]`'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)
        for dash in ('\u2014', '\u2013'):
            self.assertNotIn(dash, self.text)
        self.assertNotIn('catalog/', self.text)


class ShippedConfigTest(unittest.TestCase):
    def test_the_parent_is_documented_in_comments_and_not_set(self) -> None:
        text = CONFIG.read_text(encoding='utf-8')
        comments = ' '.join(line.lstrip('#').strip() for line in text.splitlines() if line.startswith('#'))
        for phrase in ('parent = <host:port>: one upstream HTTP proxy', 'Empty (the default): the proxies connect '
                       'directly', 'Not done: proxy authentication'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, comments)
        self.assertNotRegex(text, r'(?m)^\s*parent\s*=')


if __name__ == '__main__':
    unittest.main()
