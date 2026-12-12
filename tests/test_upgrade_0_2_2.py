"""The real upgrade from 0.2.1 to 0.2.2 (REL022 T-T) on the fixture of tests/test_upgrade_0_2_1.py: the version
chain holds, config.ini, bot storages and logins keep their bytes, an attestation stored by 0.2.1 keeps its bytes and
its signature, and the shipped .agents/upgrade/0.2.2.md names every behaviour change an existing team meets."""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_upgrade_0_2_1 as fixture  # noqa: E402  (a module, so its own tests do not run again here)

ROOT = Path(__file__).resolve().parents[1]
NOTE = ROOT / '.agents' / 'upgrade' / '0.2.2.md'
RELEASE = (ROOT / '.agents' / 'VERSION').read_text(encoding='utf-8').strip()  # the pack's own release, no longer 0.2.2
GOLDEN = ROOT / 'tests' / 'golden' / 'receipt-v1.json'
SIGNERS = ROOT / 'tests' / 'golden' / 'allowed_signers'
LANDED = '244aa29cec4b87bec3cacd2f5ad03201d9d33ff1'  # change.landed of the golden file: its commit is not in the fixture
STORED = f'.agents/team/receipts/{LANDED}.json'
# Every config key new since 244aa29 (release 0.2.1): the keys the helpers read with get(ini, SECTION, KEY), compared
# between the two trees, and the [SECTION] KEY lines of the config.ini comment. 0.2.2 adds this one; [gate] main is
# newly documented in that comment but read since 0.2.1, and [federation] signing_key and [guard] write_roots are old.
NEW_KEYS = ('[gate] config_paths',)


def setUpModule() -> None:
    fixture.setUpModule()


class UpgradeTo022Test(fixture.UpgradeTo021Test):
    """setUp and its helpers come from the 0.2.1 test; that module runs the 0.2.0 path, this class the 0.2.1 one."""
    test_the_real_path_from_0_2_0_to_0_2_1 = None  # not collected here: it runs in its own module

    def setUp(self) -> None:
        super().setUp()
        (self.project / '.agents/VERSION').write_text('0.2.1\n', encoding='utf-8')
        self.commit(self.project)

    def test_the_real_path_from_0_2_1_to_0_2_2(self) -> None:
        self.assertEqual((self.source / '.agents/VERSION').read_text(encoding='utf-8'), RELEASE + '\n')
        env_before = self.snapshot(self.project / '.agents/team/env')
        result = self.update()
        self.assertIn('Upgrade path: 0.2.1 -> 0.2.2', result.stdout)
        self.assertEqual((self.project / '.agents/VERSION').read_text(encoding='utf-8'), RELEASE + '\n')
        self.assertEqual((self.project / fixture.CONFIG).read_bytes(), self.config.encode('utf-8'))
        self.assertEqual(self.snapshot(self.project / '.agents/team/env'), env_before)

    def test_a_second_update_changes_nothing(self) -> None:
        self.update()
        self.commit(self.project)  # update refuses uncommitted managed files
        after_first = self.snapshot(self.project)
        result = self.update()
        self.assertIn('Added: 0\nChanged: 0\nRetired: 0\n', result.stdout)
        after_second = self.snapshot(self.project)
        # As in the 0.2.1 test: the second run adds exactly one backup, and nothing else changes.
        old_backups, new_backups = self.backups(after_first), self.backups(after_second)
        self.assertEqual(len(new_backups), len(old_backups) + 1, sorted(new_backups))
        self.assertEqual({k: new_backups.get(k) for k in old_backups}, old_backups)
        self.assertEqual(self.backups(after_second, inside=False), self.backups(after_first, inside=False))
        self.assertEqual((self.project / '.agents/VERSION').read_text(encoding='utf-8'), RELEASE + '\n')

    def test_an_attestation_stored_by_0_2_1_keeps_its_bytes_and_its_signature(self) -> None:
        data = GOLDEN.read_bytes()
        stored = self.project / STORED
        stored.parent.mkdir(parents=True, exist_ok=True)
        stored.write_bytes(data)
        self.commit(self.project)
        self.update()
        self.assertEqual(stored.read_bytes(), data)
        if not shutil.which('ssh-keygen'):
            self.skipTest("the bytes are equal; the signature check needs OpenSSH's ssh-keygen (8.7 or newer)")
        for command in (['attest', 'verify'], ['verify']):
            with self.subTest(command=command):
                done = subprocess.run([sys.executable, str(self.project / '.agents/bin/team'), *command, STORED,
                                       '--signers', str(SIGNERS)],
                                      cwd=self.project, env=self.env, capture_output=True, text=True)
                lines = done.stdout.splitlines()
                self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
                self.assertIn('ok signature: SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47+Zvauk5Ac1w', lines)
                self.assertTrue(lines[-1].startswith(f'partial {LANDED[:12]} '), lines[-1])
        self.assertEqual(stored.read_bytes(), data)


class NoteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = NOTE.read_text(encoding='utf-8')

    def test_the_note_is_a_release_entry_without_steps(self) -> None:
        self.assertTrue(self.text.startswith('# 0.2.2\n'))
        self.assertEqual(re.findall(r'^From: (\S+)\s*$', self.text, re.MULTILINE), ['0.2.1'])
        self.assertEqual(re.findall(r'^\s*Step:', self.text, re.MULTILINE), [])
        self.assertEqual(list((ROOT / '.agents' / 'upgrade').glob('0.2.2/*')), [])
        self.assertNotIn('—', self.text)
        self.assertNotIn('–', self.text)

    def test_the_note_names_every_behaviour_change_an_existing_team_meets(self) -> None:
        flat = ' '.join(self.text.split())  # line breaks of the Markdown source do not matter
        for group, phrases in (
            ('the new name and its aliases', ('landing attestation', '`team attest ', '`team receipt ...`',
                                              '`team verify`', 'stay as aliases')),
            ('what the update leaves alone', ('`.agents/team/config.ini` is kept as it is', 'storages', 'logins',
                                              'keys', 'without a re-sign', 'There are no upgrade steps')),
            ('the signers line (DECISIONS 24, 28)', (
                'namespaces="wouf-receipt-v1,wouf-receipt-v2"', 'wouf-receipt-v1', 'wouf-receipt-v2',
                '`<team> namespaces="wouf-receipt-v1,wouf-receipt-v2" ssh-ed25519 AAAA... comment`',
                'team/federation/allowed_signers', '`<peer> namespaces="wouf-a2a" ssh-ed25519 AAAA... comment`',
                'note signature:', 'FAIL signature')),
            ('the gate denies host-executed configuration, and how to allow a path', (
                'host-executed configuration', 'Class: security', 'Paths', 'exactly', '[flow] gate',
                'symbolic link', 'blocked')),
            ('gates and runs fail closed', ('fail closed', 'the gate did not run', 'sandbox did not start',
                                            'gate_network', 'none', 'bridge')),
            ('the key-location refusal and what an existing team does', (
                '[federation] signing_key', 'the project, the team folder', '[guard] write_roots', 'team doctor',
                '~/.ssh/', 'SSH_AUTH_SOCK', 'ssh-add', '`ssh-keygen ... -Y sign`', 'exits 1', 'teamlib/signer.py')),
            ('signing runs without the SSH agent', ('passphrase', 'fails to sign', 'or `[guard] write_roots` is refused',
                                                    'SSH_ASKPASS_REQUIRE')),
            ('what team doctor says about the key', ('fails (exit 1)', 'is missing', 'a CI job without the key file',
                                                     'refuses the whole run', 'no `.pub` next to it',
                                                     'is not Ed25519', '`chmod 600`', 'In `mode = host` doctor',
                                                     'a file tool on the key\'s path', '120 seconds')),
            ('the new verify lines', ('verified-tree', '--commit <full id>', '--key SHA256:', 'partial',
                                      'no commit named', 'bot approval(s)', 'authority unknown',
                                      'note: countersignature present, no human signers given',
                                      'never asks a remote', 'PASS (attestation step skipped)')),
            ('landings in flight', ('in flight', '`box`', '`unknown`', 'writer none')),
            ('config keys new since 0.2.1', NEW_KEYS),
            ('where the details are', ('CHANGELOG.md', '`[0.2.2]`', 'docs/RECEIPTS.md'))):
            for phrase in phrases:
                with self.subTest(group=group, phrase=phrase):
                    self.assertIn(phrase, flat)
        self.assertIn('optional', flat)


if __name__ == '__main__':
    unittest.main()
