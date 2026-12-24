"""install.sh (T-64): the first thing a stranger runs installs one fixed release, and only after the signature over
SHA256SUMS (by the key written into the released copy) and the archive's digest check; any mismatch stops it with
`refused: <reason>` and the target folder as it was.

Releases here are built by scripts/release_pack.py from a throwaway repository holding this working tree's pack and a
throwaway key, and signed with ssh-keygen; nothing is downloaded. The checks need ssh-keygen and fail without it: a
check that never ran must not look green. Each case runs under sh, and under dash where it is a separate shell."""
from __future__ import annotations

import functools
import http.server
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import release_pack  # noqa: E402

NAMESPACE = "wouf-release"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
TOOLS = ("sh", "dash", "cat", "cp", "cut", "grep", "head", "mkdir", "mktemp", "rm", "sed", "ssh-keygen", "tar",
         "gzip", "python3", "sha256sum", "shasum", "wc", "env", "curl")


def system_tool(name):
    """The tool as the system has it: the standard folders first (a wrapper earlier on PATH would not survive a PATH
    of links), then PATH."""
    return shutil.which(name, path="/usr/local/bin:/usr/bin:/bin") or shutil.which(name)


def shells():
    found = ["sh"]
    dash = shutil.which("dash")
    if dash and os.path.realpath(dash) != os.path.realpath(shutil.which("sh") or ""):
        found.append("dash")
    return found


def key(folder: Path, name: str) -> Path:
    path = folder / name
    done = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(path)],
                          capture_output=True)
    assert done.returncode == 0, done.stderr
    return path


def public(path: Path) -> str:
    return " ".join(Path(str(path) + ".pub").read_text().split()[:2])


def signer_line(name: str, path: Path) -> str:
    return f'{name} namespaces="{NAMESPACE}" {public(path)}'


def fingerprint(path: Path) -> str:
    done = subprocess.run(["ssh-keygen", "-l", "-E", "sha256", "-f", str(path) + ".pub"], capture_output=True,
                          text=True, check=True)
    return done.stdout.split()[1]


def release_repo(folder: Path, signers: list, version: str | None = None) -> Path:
    """A git repository with this working tree's pack (the paths release_pack ships, and the verifier) in one commit,
    .agents/release_signers holding the given key lines and, if given, .agents/VERSION set to version."""
    repo = folder / "repo"
    names = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--", *release_pack.PATHS,
                            *release_pack.OPTIONAL, release_pack.VERIFIER], capture_output=True, check=True)
    for name in filter(None, names.stdout.decode().split("\0")):
        source = ROOT / name
        if not source.is_file() or source.is_symlink():
            continue
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    for name in ("install.sh", "verifier/wouf-verify.py"):  # new in this change: present before its first commit
        if not (repo / name).exists():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, repo / name)
    signers_file = repo / ".agents/release_signers"
    shipped = (ROOT / ".agents/release_signers").read_text().splitlines()  # its comments only: the tests' keys alone sign
    signers_file.write_text("".join(f"{line}\n" for line in [x for x in shipped if x.startswith("#")] + list(signers)))
    if version:
        (repo / ".agents/VERSION").write_text(version + "\n")
    env = {**os.environ, **GIT_ENV}
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "release"]):
        subprocess.run(["git", "-C", str(repo), *args], env=env, capture_output=True, check=True)
    return repo


def sign(folder: Path, path: Path, namespace: str = NAMESPACE) -> None:
    sig = folder / "SHA256SUMS.sig"
    if sig.exists():
        sig.unlink()
    done = subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(path), "-n", namespace, str(folder / "SHA256SUMS")],
                          capture_output=True)
    assert done.returncode == 0, done.stderr


class InstallTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.base = Path(tempfile.mkdtemp(prefix="wouf-install-sh-"))
        cls.owner = key(cls.base, "owner")
        cls.repo = release_repo(cls.base, [signer_line("owner", cls.owner)])
        cls.version, cls.files = release_pack.build_files(cls.repo, "HEAD")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.base, ignore_errors=True)

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="wouf-install-case-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.release = self.tmp / "release"
        self.release.mkdir()
        for name, data in self.files.items():
            (self.release / name).write_bytes(data)
        sign(self.release, self.owner)
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir()
        self.target = self.tmp / "target"
        self.target.mkdir()
        self.archive = self.release / f"wouf-{self.version}.tar.gz"

    def run_script(self, *args, shell="sh", script=None, env=None, stdin=subprocess.DEVNULL):
        environment = {"PATH": os.environ["PATH"], "HOME": str(self.tmp), "TMPDIR": str(self.scratch),
                       **(env or {})}
        done = subprocess.run([shell, str(script or self.release / "install.sh"), *args], cwd=self.tmp,
                              env=environment, stdin=stdin, capture_output=True, text=True)
        self.assertEqual(list(self.scratch.iterdir()), [], "the temporary folder stayed\n" + done.stdout + done.stderr)
        return done

    def assert_refused(self, done, reason):
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        last = done.stderr.strip().splitlines()[-1]
        self.assertTrue(last.startswith("refused: "), done.stderr)
        self.assertIn(reason, last)
        self.assertEqual(list(self.target.iterdir()), [])

    # ---- the signed release

    def test_a_signed_release_is_checked_shown_and_installed(self):
        for shell in shells():
            with self.subTest(shell=shell):
                for path in self.target.iterdir():
                    shutil.rmtree(path) if path.is_dir() else path.unlink()
                done = self.run_script("--from", str(self.release), "--yes", str(self.target), shell=shell)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn(f"SHA256SUMS signed by owner ({fingerprint(self.owner)})", done.stdout)
                self.assertIn("README, on wouf.dev and in the text of tag v" + self.version, done.stdout)
                self.assertTrue((self.target / ".agents/START.md").is_file())
                self.assertEqual((self.target / ".agents/VERSION").read_text().strip(), self.version)
                self.assertTrue((self.target / ".agents/team/.pack-files").is_file())

    def test_a_missing_folder_is_made_only_after_the_checks(self):
        target = self.tmp / "new"
        done = self.run_script("--from", str(self.release), "--yes", str(target))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue((target / ".agents/START.md").is_file())
        self.flip_byte()
        other = self.tmp / "other"
        self.assert_refused(self.run_script("--from", str(self.release), "--yes", str(other)), "digest")
        self.assertFalse(other.exists())

    def flip_byte(self):
        data = bytearray(self.archive.read_bytes())
        data[len(data) // 2] ^= 1
        self.archive.write_bytes(bytes(data))

    def test_what_the_owner_did_not_sign_is_refused_before_anything_is_unpacked(self):
        def other_version():
            sums = (self.release / "SHA256SUMS").read_text().replace(f"wouf-{self.version}.", "wouf-0.0.1.")
            (self.release / "SHA256SUMS").write_text(sums)
            sign(self.release, self.owner)
        cases = {
            "digest": self.flip_byte,
            "signature (none)": lambda: (self.release / "SHA256SUMS.sig").unlink(),
            "signature (another key)": lambda: sign(self.release, key(self.tmp, "stranger")),
            "signature (another namespace)": lambda: sign(self.release, self.owner, "file"),
            "sums (another version)": other_version,
            "signature (another key, a changed byte too)": lambda: (self.flip_byte(),
                                                                     sign(self.release, key(self.tmp, "other"))),
        }
        for case, spoil in cases.items():
            for shell in shells():
                with self.subTest(case=case, shell=shell):
                    self.setUp()
                    spoil()
                    done = self.run_script("--from", str(self.release), "--yes", str(self.target), shell=shell)
                    self.assert_refused(done, case.split()[0] if case != "signature (none)" else "SHA256SUMS.sig")

    def test_a_folder_with_the_team_is_sent_to_team_update_before_any_download(self):
        done = self.run_script("--from", str(self.release), "--yes", str(self.target))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        before = sorted(p.relative_to(self.target) for p in self.target.rglob("*"))
        again = self.run_script("--yes", str(self.target), env={"WOUF_RELEASE_URL": "https://releases.invalid"})
        self.assertEqual(again.returncode, 1, again.stdout + again.stderr)
        self.assertIn("use .agents/bin/team update", again.stderr)
        self.assertNotIn("download", again.stderr)
        self.assertEqual(sorted(p.relative_to(self.target) for p in self.target.rglob("*")), before)

    def test_no_terminal_and_no_yes_stops_before_it_installs(self):
        done = self.run_script("--from", str(self.release), str(self.target))
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("--yes", done.stderr)
        self.assertIn(fingerprint(self.owner), done.stdout)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_a_missing_tool_is_named_and_nothing_is_installed(self):
        for missing in ("ssh-keygen", "tar", "python3", "sha256sum shasum"):
            with self.subTest(missing=missing):
                bin_dir = self.tmp / f"bin-{missing}"
                bin_dir.mkdir()
                for tool in TOOLS:
                    found = system_tool(tool)
                    if found and tool not in missing.split():
                        (bin_dir / tool).symlink_to(found)
                done = self.run_script("--from", str(self.release), "--yes", str(self.target),
                                       shell=shutil.which("sh"), env={"PATH": str(bin_dir)})
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                self.assertEqual(done.stderr.strip().splitlines()[-1], f"missing tool: {missing.replace(' ', ' or ')}")
                self.assertEqual(list(self.target.iterdir()), [])

    def test_an_old_python_is_named(self):
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        for tool in TOOLS:
            found = system_tool(tool)
            if found and tool != "python3":
                (bin_dir / tool).symlink_to(found)
        (bin_dir / "python3").write_text("#!/bin/sh\nexit 1\n")
        (bin_dir / "python3").chmod(0o755)
        done = self.run_script("--from", str(self.release), "--yes", str(self.target), env={"PATH": str(bin_dir)},
                               shell=shutil.which("sh"))
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertEqual(done.stderr.strip().splitlines()[-1], "missing tool: python3 3.9 or later")

    def test_the_release_files_come_from_the_release_host(self):
        """curl, or python3 where there is no curl, from <host>/vX.Y.Z/<file>; plain http only to localhost."""
        root = self.tmp / "host"
        shutil.copytree(self.release, root / f"v{self.version}")
        handler = functools.partial(Quiet, directory=str(root))
        server = http.server.ThreadingHTTPServer(("localhost", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        host = {"WOUF_RELEASE_URL": f"http://localhost:{server.server_address[1]}", "no_proxy": "*", "NO_PROXY": "*"}
        self.assertTrue(shutil.which("curl"), "curl is needed for this test")
        for tool in ("curl", "python3"):
            with self.subTest(tool=tool):
                bin_dir = self.tmp / f"bin-{tool}"
                bin_dir.mkdir()
                for name in TOOLS:
                    found = system_tool(name)
                    if found and (name != "curl" or tool == "curl"):
                        (bin_dir / name).symlink_to(found)
                target = self.tmp / f"target-{tool}"
                done = self.run_script("--yes", str(target), env={**host, "PATH": str(bin_dir)},
                                       shell=shutil.which("sh"))
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertTrue((target / ".agents/START.md").is_file())
        (root / f"v{self.version}" / "SHA256SUMS.sig").unlink()
        self.assert_refused(self.run_script("--yes", str(self.target), env=host), "download: SHA256SUMS.sig")
        self.assert_refused(self.run_script("--yes", str(self.target),
                                            env={"WOUF_RELEASE_URL": "http://releases.example"}), "https")
        self.assert_refused(self.run_script("--yes", str(self.target),
                                            env={"WOUF_RELEASE_URL": "http://localhost:80@releases.example"}),
                            "no name or password")

    def test_a_localhost_mirror_cannot_redirect_to_another_host(self):
        """Plain http is allowed only to localhost, also after a redirect: curl and python3 both refuse 127.0.0.1."""
        root = self.tmp / "host"
        shutil.copytree(self.release, root / f"v{self.version}")
        files = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(root)))
        elsewhere = f"http://127.0.0.1:{files.server_address[1]}"

        class Away(Quiet):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", elsewhere + self.path)
                self.end_headers()

        mirror = http.server.ThreadingHTTPServer(("localhost", 0), Away)
        for server in (files, mirror):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        host = {"WOUF_RELEASE_URL": f"http://localhost:{mirror.server_address[1]}", "no_proxy": "*", "NO_PROXY": "*"}
        self.assertTrue(shutil.which("curl"), "curl is needed for this test")
        for tool in ("curl", "python3"):
            with self.subTest(tool=tool):
                bin_dir = self.tmp / f"bin-{tool}"
                bin_dir.mkdir()
                for name in TOOLS:
                    found = system_tool(name)
                    if found and (name != "curl" or tool == "curl"):
                        (bin_dir / name).symlink_to(found)
                self.assert_refused(self.run_script("--yes", str(self.target), env={**host, "PATH": str(bin_dir)},
                                                    shell=shutil.which("sh")), "download:")

    def test_the_signature_is_checked_before_the_digest(self):
        log = self.tmp / "calls"
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        for name in TOOLS:
            found = system_tool(name)
            if not found:
                continue
            if name in ("ssh-keygen", "sha256sum", "shasum", "tar"):
                (bin_dir / name).write_text(f'#!/bin/sh\necho {name} >> "{log}"\nexec "{found}" "$@"\n')
                (bin_dir / name).chmod(0o755)
            else:
                (bin_dir / name).symlink_to(found)
        done = self.run_script("--from", str(self.release), "--yes", str(self.target), env={"PATH": str(bin_dir)},
                               shell=shutil.which("sh"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        calls = [line for line in log.read_text().split() if line != "shasum"]
        self.assertEqual(calls[:3], ["ssh-keygen", "sha256sum", "tar"])

    def test_a_hangup_at_the_question_leaves_no_temporary_folder(self):
        import pty
        import select
        import signal
        import time
        primary, secondary = pty.openpty()
        self.addCleanup(os.close, primary)
        process = subprocess.Popen(["sh", str(self.release / "install.sh"), "--from", str(self.release),
                                    str(self.target)], cwd=self.tmp, stdin=secondary, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, env={"PATH": os.environ["PATH"],
                                                                   "TMPDIR": str(self.scratch)})
        os.close(secondary)
        seen = b""
        deadline = time.time() + 60
        while b"[y/N]" not in seen and time.time() < deadline:
            ready, _, _ = select.select([process.stdout], [], [], max(0.0, deadline - time.time()))
            chunk = os.read(process.stdout.fileno(), 4096) if ready else b""
            if not chunk:
                break
            seen += chunk
        self.assertIn(b"[y/N]", seen)
        self.assertNotEqual(list(self.scratch.iterdir()), [])
        process.send_signal(signal.SIGHUP)
        self.assertEqual(process.wait(timeout=30), 129)
        process.stdout.close()
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.target.iterdir()), [])

    # ---- the copy in the repository, and the released copy

    def test_the_repository_copy_is_not_a_release(self):
        done = self.run_script("--yes", str(self.target), script=ROOT / "install.sh")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("this copy is not a release", done.stderr)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_the_released_copy_differs_in_the_version_and_the_key_lines_only(self):
        mine = (ROOT / "install.sh").read_text().split("\n")
        released = self.files["install.sh"].decode().split("\n")
        self.assertEqual(len(mine), len(released))
        changed = [(a, b) for a, b in zip(mine, released) if a != b]
        self.assertEqual(changed, [("VERSION=unreleased", f"VERSION={self.version}"),
                                   ("SIGNERS=''", f"SIGNERS='{signer_line('owner', self.owner)}'")])
        self.assertIn(f"{release_pack.digest(self.files['install.sh'])}  install.sh\n",
                      self.files["SHA256SUMS"].decode())

    def test_a_commit_without_a_release_key_builds_no_installer(self):
        repo = release_repo(self.tmp, [])
        with self.assertRaises(release_pack.Refused) as caught:
            release_pack.build_files(repo, "HEAD")
        self.assertIn(".agents/release_signers", str(caught.exception))

    def test_the_script_is_posix_sh_and_says_how_to_run_it(self):
        for shell in shells():
            with self.subTest(shell=shell):
                done = subprocess.run([shell, "-n", str(ROOT / "install.sh")], capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
        text = (ROOT / "install.sh").read_text()
        head = text.split("\nVERSION=")[0]
        self.assertIn("download this script, read it, then run it", head)
        for command in ("curl -fLO https://github.com/vaiev/wouf/releases/download/vX.Y.Z/install.sh",
                        "less install.sh", "sh install.sh [DIR]"):
            self.assertIn(command, head)
        self.assertNotIn("| sh", text)
        self.assertNotIn("| bash", text)
        self.assertNotIn("local ", text)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


if __name__ == "__main__":
    unittest.main()
