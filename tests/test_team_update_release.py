"""team update from signed release files (T-63): a release counts only when a key of the INSTALLED
.agents/release_signers signed its SHA256SUMS in the namespace wouf-release and the archive has the listed digest;
nothing is unpacked before that. A git source is still possible, named as unsigned.

Every key and signature is made in a temporary folder; no test downloads anything (a local folder, or an HTTP server
on this computer). The signing tests need ssh-keygen and fail without it: a check that never ran must not look green."""
from __future__ import annotations

import base64
import functools
import hashlib
import http.server
import io
import os
from pathlib import Path
import socket
import socketserver
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_install_sh as installer  # noqa: E402
import test_team_update as base  # noqa: E402

MANIFEST = base.MANIFEST
SIGNERS = '.agents/release_signers'
NAMESPACE = 'wouf-release'


def tar_of(files: dict, stem: str, extra=()) -> bytes:
    """A tar of files (name -> (bytes, mode)) below stem/, plus extra raw members (TarInfo, data or None)."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w', format=tarfile.PAX_FORMAT) as tar:
        folders = sorted({str(Path(name).parent) for name in files} - {'.'})
        for folder in [stem, *(f'{stem}/{f}' for f in folders)]:
            info = tarfile.TarInfo(folder)
            info.type, info.mode = tarfile.DIRTYPE, 0o755
            tar.addfile(info)
        for name, (data, mode) in sorted(files.items()):
            info = tarfile.TarInfo(f'{stem}/{name}')
            info.size, info.mode = len(data), mode
            tar.addfile(info, io.BytesIO(data))
        for info, data in extra:
            tar.addfile(info, io.BytesIO(data) if data is not None else None)
    return out.getvalue()


class ReleaseTest(unittest.TestCase):
    setUp_base = base.UpdateTest.setUp
    git, commit, write, managed, snapshot = (base.UpdateTest.git, base.UpdateTest.commit, base.UpdateTest.write,
                                             base.UpdateTest.managed, base.UpdateTest.snapshot)

    def setUp(self):
        self.setUp_base()
        self.keys = self.root / 'keys'
        self.keys.mkdir()
        self.owner = self.key('owner')
        self.set_signers(self.project, [('owner', self.owner)])
        self.write(self.project, MANIFEST, '\n'.join(self.managed(self.project)) + '\n')
        self.commit(self.project)
        self.set_signers(self.source, [('owner', self.owner)])
        self.release = self.root / 'release'

    # ---- fixtures

    def key(self, name):
        path = self.keys / name
        done = subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', name, '-f', str(path)],
                              capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return path

    def public(self, key):
        return ' '.join(Path(str(key) + '.pub').read_text().split()[:2])

    def fingerprint(self, key):
        blob = base64.b64decode(self.public(key).split()[1])
        return 'SHA256:' + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip('=')

    def set_signers(self, directory, signers):
        lines = ''.join(f'{name} namespaces="{NAMESPACE}" {self.public(key)}\n' for name, key in signers)
        self.write(directory, SIGNERS, '# release signers\n' + lines)

    def pack_files(self):
        """The source pack's files as a release holds them: .agents/ without .agents/team/ except config.ini."""
        files = {}
        for path in sorted((self.source / '.agents').rglob('*')):
            name = path.relative_to(self.source).as_posix()
            if path.is_file() and (not name.startswith('.agents/team/') or name == '.agents/team/config.ini'):
                files[name] = (path.read_bytes(), 0o755 if os.access(path, os.X_OK) else 0o644)
        files['INSTALL.md'] = (b'install\n', 0o644)
        return files

    def make_release(self, version='0.1.1', key=None, namespace=NAMESPACE, extra=(), sums_version=None,
                     folder=None):
        folder = folder or self.release
        folder.mkdir(parents=True, exist_ok=True)
        stem = f'wouf-{version}'
        tar = tar_of(self.pack_files(), stem, extra)
        archive = gzip_of(tar)
        named = f'wouf-{sums_version or version}'
        (folder / f'{named}.tar.gz').write_bytes(archive)
        sums = (f'{hashlib.sha256(archive).hexdigest()}  {named}.tar.gz\n'
                f'{hashlib.sha256(tar).hexdigest()}  {named}.tar\n')
        (folder / 'SHA256SUMS').write_text(sums)
        self.sign(folder, key or self.owner, namespace)
        return folder

    def sign(self, folder, key, namespace=NAMESPACE):
        sig = folder / 'SHA256SUMS.sig'
        if sig.exists():
            sig.unlink()
        done = subprocess.run(['ssh-keygen', '-Y', 'sign', '-f', str(key), '-n', namespace,
                               str(folder / 'SHA256SUMS')], capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def team(self, *args, env=None):
        result = subprocess.run([sys.executable, str(self.project / '.agents/bin/team'), 'update', *args],
                                cwd=self.project, env={**self.env, **(env or {})}, capture_output=True, text=True)
        self.assertEqual(list(self.scratch.iterdir()), [], result.stdout + result.stderr)
        return result

    def assert_refused(self, result, reason):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        last = result.stderr.strip().splitlines()[-1]
        self.assertTrue(last.startswith('refused: '), result.stderr)
        self.assertIn(reason, last)

    def assert_nothing_written(self, before):
        self.assertEqual(before, self.snapshot(self.project))

    # ---- the signed release

    def test_a_signed_release_folder_is_planned_and_applied(self):
        self.make_release()
        before = self.snapshot(self.project)
        plan = self.team('--from', str(self.release))
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        self.assertIn(f'Source: release 0.1.1, signed by owner ({self.fingerprint(self.owner)})', plan.stdout)
        self.assertIn('Upgrade path: 0.1.0 -> 0.1.1', plan.stdout)
        self.assertNotIn('unsigned source', plan.stdout)
        self.assert_nothing_written(before)
        done = self.team('--from', str(self.release), '--yes')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual((self.project / '.agents/VERSION').read_text(), '0.1.1\n')
        self.assertEqual((self.project / '.agents/skills/new.md').read_text(), 'normalized skill\n')
        self.assertEqual((self.project / '.agents/team/config.ini').read_text(), base.CONFIG)

    def test_to_names_the_version_the_sums_must_name(self):
        self.make_release()
        before = self.snapshot(self.project)
        self.assert_refused(self.team('--from', str(self.release), '--to', '0.1.2'), '0.1.1')
        self.assert_nothing_written(before)
        self.assertEqual(self.team('--from', str(self.release), '--to', '0.1.1').returncode, 0)

    def test_what_the_owner_did_not_sign_is_refused_before_anything_is_unpacked(self):
        cases = {
            'a changed byte': lambda: self.flip_byte(),
            'no signature': lambda: (self.release / 'SHA256SUMS.sig').unlink(),
            'another key': lambda: self.sign(self.release, self.key('stranger')),
            'another namespace': lambda: self.sign(self.release, self.owner, 'file'),
            'sums of another version': lambda: self.make_release(sums_version='0.1.2'),
        }
        reasons = {'a changed byte': 'digest', 'no signature': 'signature', 'another key': 'signature',
                   'another namespace': 'signature', 'sums of another version': '0.1.2'}
        for case, spoil in cases.items():
            with self.subTest(case=case):
                for path in self.release.glob('*') if self.release.exists() else ():
                    path.unlink()
                self.make_release()
                spoil()
                before = self.snapshot(self.project)
                self.assert_refused(self.team('--from', str(self.release), '--to', '0.1.1', '--yes'),
                                    reasons[case])
                self.assert_nothing_written(before)

    def flip_byte(self):
        archive = next(self.release.glob('*.tar.gz'))
        data = bytearray(archive.read_bytes())
        data[len(data) // 2] ^= 1
        archive.write_bytes(bytes(data))

    def test_an_archive_member_outside_its_folder_or_not_a_plain_file_is_refused(self):
        def member(name, kind=tarfile.REGTYPE, link=''):
            info = tarfile.TarInfo(name)
            info.type, info.linkname, info.mode = kind, link, 0o644
            data = b'x\n' if kind == tarfile.REGTYPE else None
            info.size = len(data) if data else 0
            return info, data
        for case, extra in (('link', member('wouf-0.1.1/.agents/link', tarfile.SYMTYPE, '/etc/passwd')),
                            ('hard link', member('wouf-0.1.1/.agents/hard', tarfile.LNKTYPE, 'wouf-0.1.1/INSTALL.md')),
                            ('absolute', member('/tmp/wouf-escape')),
                            ('dot dot', member('wouf-0.1.1/../escape')),
                            ('other folder', member('other/file')),
                            ('fifo', member('wouf-0.1.1/.agents/fifo', tarfile.FIFOTYPE))):
            with self.subTest(case=case):
                for path in self.release.glob('*') if self.release.exists() else ():
                    path.unlink()
                self.make_release(extra=[extra])
                before = self.snapshot(self.project)
                self.assert_refused(self.team('--from', str(self.release), '--yes'), 'archive')
                self.assert_nothing_written(before)
                self.assertFalse(Path('/tmp/wouf-escape').exists())

    def test_an_older_release_is_a_downgrade_and_needs_force(self):
        self.write(self.source, '.agents/VERSION', '0.0.9\n')
        self.make_release(version='0.0.9')
        before = self.snapshot(self.project)
        for args in ((), ('--force',)):  # --force alone (also the flag for uncommitted files) takes no older release
            with self.subTest(args=args):
                result = self.team('--from', str(self.release), '--yes', *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('downgrade refused', result.stderr)
                self.assert_nothing_written(before)
        done = self.team('--from', str(self.release), '--to', '0.0.9', '--force', '--yes')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual((self.project / '.agents/VERSION').read_text(), '0.0.9\n')

    # ---- the signers file

    def test_installed_signers_without_a_key_stop_with_the_ways_out(self):
        self.write(self.project, SIGNERS, '# no key yet\n')
        self.commit(self.project)
        self.make_release()
        result = self.team('--from', str(self.release))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        last = result.stderr.strip().splitlines()[-1]
        for words in ('--from DIR', '--unsigned', 'docs/RELEASING.md'):
            self.assertIn(words, last)

    def test_a_release_that_changes_the_signers_says_so_in_its_own_line(self):
        successor = self.key('successor')
        self.set_signers(self.source, [('owner', self.owner), ('successor', successor)])
        self.make_release()
        plan = self.team('--from', str(self.release))
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        line = next(l for l in plan.stdout.splitlines() if l.startswith('release signers change: '))
        self.assertIn(self.fingerprint(successor), line)
        self.assertIn(self.fingerprint(self.owner), line)
        self.assertEqual(self.team('--from', str(self.release), '--yes').returncode, 0)
        self.assertIn('successor', (self.project / SIGNERS).read_text())

    def test_a_signers_file_the_pack_does_not_manage_is_kept_and_the_plan_says_so(self):
        self.write(self.project, MANIFEST, ''.join(f'{name}\n' for name in self.managed(self.project)
                                                   if name != SIGNERS))
        self.commit(self.project)
        self.set_signers(self.source, [('owner', self.owner), ('successor', self.key('successor'))])
        self.make_release()
        installed = (self.project / SIGNERS).read_bytes()
        plan = self.team('--from', str(self.release))
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        self.assertIn('release signers kept: the installed file is not managed by the pack', plan.stdout)
        self.assertNotIn('release signers change', plan.stdout)
        self.assertEqual(self.team('--from', str(self.release), '--yes').returncode, 0)
        self.assertEqual((self.project / SIGNERS).read_bytes(), installed)

    def test_a_release_built_by_release_pack_and_signed_as_released_is_planned(self):
        """The owner's way end to end: scripts/release_pack.py build of this repository's pack (with the owner's key
        line, which install.sh needs), ssh-keygen -Y sign."""
        root = Path(__file__).resolve().parents[1]
        built = self.root / 'built'
        repo = installer.release_repo(self.root, [installer.signer_line('owner', self.owner)])
        done = subprocess.run([sys.executable, str(root / 'scripts/release_pack.py'), 'build', '--repo', str(repo),
                               '--commit', 'HEAD', '--out', str(built)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.sign(built, self.owner)
        version = (root / '.agents/VERSION').read_text().strip()
        plan = self.team('--from', str(built), '--to', version)
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        self.assertIn(f'Source: release {version}, signed by owner ({self.fingerprint(self.owner)})', plan.stdout)

    def test_the_refusal_is_the_last_line_when_both_streams_go_to_one_file(self):
        self.make_release()
        self.flip_byte()
        result = subprocess.run([sys.executable, str(self.project / '.agents/bin/team'), 'update', '--from',
                                 str(self.release)], cwd=self.project, env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertTrue(result.stdout.strip().splitlines()[-1].startswith('refused: digest'), result.stdout)

    # ---- unsigned git sources

    def test_a_git_source_needs_unsigned_and_says_so_first(self):
        self.commit(self.source)
        before = self.snapshot(self.project)
        for args in (('--from', str(self.source)), ('--ref', 'HEAD')):
            with self.subTest(args=args):
                result = self.team(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('--unsigned', result.stderr)
                self.assert_nothing_written(before)
        plan = self.team('--from', str(self.source), '--unsigned')
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        self.assertEqual(plan.stdout.splitlines()[0], 'unsigned source: no release signature was checked')

    def test_an_unsigned_source_cannot_change_the_signers(self):
        self.set_signers(self.source, [('stranger', self.key('stranger'))])
        self.commit(self.source)
        installed = (self.project / SIGNERS).read_bytes()
        plan = self.team('--from', str(self.source), '--unsigned')
        self.assertIn('release signers kept: an unsigned source cannot change them', plan.stdout)
        result = self.team('--from', str(self.source), '--unsigned', '--yes')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.project / SIGNERS).read_bytes(), installed)

    def test_an_unsigned_source_does_not_add_a_signers_file(self):
        (self.project / SIGNERS).unlink()
        self.write(self.project, MANIFEST, ''.join(f'{name}\n' for name in self.managed(self.project)))
        self.commit(self.project)
        self.commit(self.source)
        plan = self.team('--from', str(self.source), '--unsigned')
        self.assertIn('release signers not added: an unsigned source cannot set them', plan.stdout)
        self.assertNotIn('release signers kept', plan.stdout)
        result = self.team('--from', str(self.source), '--unsigned', '--yes')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.project / SIGNERS).exists())

    # ---- the release host

    def test_the_newest_release_and_a_named_one_come_from_the_release_host(self):
        root = self.root / 'host'
        self.make_release(folder=root / 'download' / 'v0.1.1')
        latest = root / 'latest' / 'download'
        latest.mkdir(parents=True)
        for name in ('SHA256SUMS', 'SHA256SUMS.sig'):
            (latest / name).write_bytes((root / 'download' / 'v0.1.1' / name).read_bytes())
        handler = functools.partial(Quiet, directory=str(root))
        server = http.server.ThreadingHTTPServer(('localhost', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = {'WOUF_RELEASE_URL': f'http://localhost:{server.server_address[1]}'}
        for args in ((), ('--to', '0.1.1')):
            with self.subTest(args=args):
                plan = self.team(*args, env=env)
                self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
                self.assertIn('Source: release 0.1.1, signed by owner', plan.stdout)
        self.assert_refused(self.team('--to', '0.1.2', env=env), 'download')

    def test_a_release_host_without_https_elsewhere_is_refused(self):
        result = self.team(env={'WOUF_RELEASE_URL': 'http://releases.example'})
        self.assert_refused(result, 'https')

    def test_a_password_in_the_release_address_is_refused_and_never_shown(self):
        for url in ('https://user:s3cretTOKEN@mirror.invalid/releases', 'https://s3cretTOKEN@mirror.invalid'):
            with self.subTest(url=url):
                result = self.team(env={'WOUF_RELEASE_URL': url})
                self.assert_refused(result, 'password')
                self.assertNotIn('s3cretTOKEN', result.stdout + result.stderr)

    def test_a_hostile_host_is_refused_without_its_words(self):
        """A broken answer and a redirect to plain http elsewhere both end in refused: download, quietly."""
        for answer in (b'GARBAGE-ANSWER\r\n\r\n',
                       b'HTTP/1.0 302 Found\r\nLocation: http://elsewhere.invalid/GARBAGE-ANSWER\r\n\r\n'):
            with self.subTest(answer=answer[:20]):
                server = socketserver.ThreadingTCPServer(('localhost', 0), functools.partial(Raw, answer))
                threading.Thread(target=server.serve_forever, daemon=True).start()
                self.addCleanup(server.server_close)
                self.addCleanup(server.shutdown)
                result = self.team(env={'WOUF_RELEASE_URL': f'http://localhost:{server.server_address[1]}'})
                self.assert_refused(result, 'download')
                self.assertNotIn('GARBAGE', result.stdout + result.stderr)


class ReleasePackParityTest(unittest.TestCase):
    """What scripts/release_pack.py builds from this repository, team update reads: the sums, the archive, the
    pack files below wouf-X.Y.Z/ (git archive's own header included)."""

    def test_the_built_release_reads_as_the_committed_pack(self):
        root = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(root / 'scripts'))
        sys.path.insert(0, str(root / '.agents/bin'))
        try:
            import release_pack
            from teamlib import update
        finally:
            del sys.path[:2]
        with tempfile.TemporaryDirectory() as folder:
            repo = installer.release_repo(Path(folder), [installer.signer_line('k', installer.key(Path(folder), 'k'))])
            version, files = release_pack.build_files(repo, 'HEAD')
            committed = subprocess.run(['git', '-C', str(repo), 'ls-tree', '-r', '--name-only', 'HEAD', '--',
                                        '.agents'], capture_output=True, text=True, check=True).stdout.split()
        listed_version, listed = update.sums_of(files['SHA256SUMS'])
        self.assertEqual(listed_version, version)
        tar = update.gunzip(files[f'wouf-{version}.tar.gz'])
        self.assertEqual(hashlib.sha256(tar).hexdigest(), listed[f'wouf-{version}.tar'])
        unpacked = update.unpack(tar, version)
        self.assertEqual(sorted(name for name in unpacked if name.startswith('.agents/')), sorted(committed))
        self.assertEqual(unpacked['.agents/VERSION'][0].decode().strip(), version)
        self.assertEqual(unpacked['.agents/bin/team'][1], 0o755)
        for name in ('ARCHIVE', 'SUM_LINE', 'SIGNER', 'ARMOR', 'FINGERPRINT', 'NAMESPACE', 'SMALL'):
            mine, theirs = getattr(update, name), getattr(release_pack, name)
            self.assertEqual(getattr(mine, 'pattern', mine), getattr(theirs, 'pattern', theirs), name)


class RedirectTest(unittest.TestCase):
    """A redirect to plain http elsewhere is refused before anything connects there (a name that never resolves
    would fail anyway, so the test watches the connections urllib asks for)."""

    def test_a_redirect_is_followed_only_where_the_release_host_could_be(self):
        root = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(root / '.agents/bin'))
        try:
            from teamlib import update
        finally:
            del sys.path[0]
        answer = b'HTTP/1.0 302 Found\r\nLocation: http://elsewhere.invalid/SHA256SUMS\r\n\r\n'
        server = socketserver.ThreadingTCPServer(('localhost', 0), functools.partial(Raw, answer))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        asked, original = [], socket.create_connection

        def watched(address, *args, **kwargs):
            asked.append(address[0])
            return original(address, *args, **kwargs)
        socket.create_connection = watched
        try:
            with self.assertRaises(update.Refused):
                update.fetch(f'http://localhost:{server.server_address[1]}/SHA256SUMS', 'SHA256SUMS', 1024)
        finally:
            socket.create_connection = original
        self.assertEqual(asked, ['localhost'])


class Raw(socketserver.StreamRequestHandler):
    def __init__(self, answer, *args, **kwargs):
        self.answer = answer
        super().__init__(*args, **kwargs)

    def handle(self):
        self.rfile.readline()
        self.wfile.write(self.answer)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def gzip_of(data: bytes) -> bytes:
    import gzip
    return gzip.compress(data, mtime=0)


if __name__ == '__main__':
    unittest.main()
