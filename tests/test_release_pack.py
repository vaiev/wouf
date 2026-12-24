"""scripts/release_pack.py: the release files of a commit are the same bytes every time, and a folder of release
files checks only against a signers file whose key signed its SHA256SUMS in the namespace wouf-release.

Every repository, key and signature here is made in a temporary folder; no test signs with a real key. The check
tests need ssh-keygen and fail without it: a release check that was never run must not look green."""
import gzip
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "release_pack.py"
SHIPPED = ROOT / ".agents" / "release_signers"
ENV = {"PATH": os.environ.get("PATH", ""), "HOME": "/nonexistent", "GIT_CONFIG_GLOBAL": os.devnull,
       "GIT_CONFIG_SYSTEM": os.devnull, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
       "GIT_AUTHOR_DATE": "2026-01-02T03:04:05+00:00", "GIT_COMMITTER_DATE": "2026-01-02T03:04:05+00:00"}
ARCHIVE_GIT = ("-c", "core.autocrlf=false", "-c", "core.eol=lf", "-c", "tar.umask=0022")
PATHS = (".agents", "INSTALL.md", "LICENSE", "NOTICE")


def run(*argv, cwd=None, data=None):
    return subprocess.run([str(a) for a in argv], cwd=cwd, input=data, capture_output=True, env=ENV)


def pack(*argv):
    done = run(sys.executable, "-I", SCRIPT, *argv)
    return done.returncode, done.stdout.decode(), done.stderr.decode()


def last(text: str) -> str:
    return text.strip().splitlines()[-1] if text.strip() else ""


class Fixture(unittest.TestCase):
    """A throwaway repository shaped like the pack's, with one commit, and a folder for the release files."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="wouf-relpack-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo, self.out = self.tmp / "repo", self.tmp / "out"
        files = {".agents/VERSION": "0.9.1\n", ".agents/START.md": "start\n", ".agents/bin/team": "#!/bin/sh\n",
                 ".agents/team/config.ini": "[team]\r\nname = x\r\n", "INSTALL.md": "install\n", "LICENSE": "l\n",
                 "NOTICE": "n\n", "README.md": "not in the pack\n", "catalog/x.md": "not in the pack\n",
                 "verifier/wouf-verify.py": "#!/usr/bin/env python3\nprint('verifier')\n"}
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
        os.chmod(self.repo / ".agents/bin/team", 0o755)
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "one")
        self.commit = self.git("rev-parse", "HEAD").strip()

    def git(self, *args) -> str:
        done = run("git", "-C", self.repo, *args)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return done.stdout.decode()

    def build(self, out=None, commit=None) -> Path:
        out = out or self.out
        code, text, err = pack("build", "--repo", self.repo, "--commit", commit or self.commit, "--out", out)
        self.assertEqual(code, 0, text + err)
        return out


class BuildTest(Fixture):
    def test_the_files_and_their_names(self) -> None:
        out = self.build()
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["SHA256SUMS", "wouf-0.9.1.tar.gz", "wouf-verify.py"])
        self.assertEqual((out / "wouf-verify.py").read_bytes(), (self.repo / "verifier/wouf-verify.py").read_bytes())

    def test_two_builds_of_one_commit_are_the_same_bytes(self) -> None:
        first, second = self.build(), self.build(self.tmp / "again")
        for name in ("SHA256SUMS", "wouf-0.9.1.tar.gz", "wouf-verify.py"):
            with self.subTest(name=name):
                self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())

    def test_the_gzip_header_holds_no_time_and_does_not_depend_on_the_python_version(self) -> None:
        # Two builds in one second cannot show a time in the header; the header itself can. Byte 9 is the system:
        # Python's gzip module writes 3 from 3.11 to 3.12 and 255 otherwise, so the script writes the header itself.
        archive = (self.build() / "wouf-0.9.1.tar.gz").read_bytes()
        self.assertEqual(archive[:10], b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff")
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("import gzip", source)
        self.assertNotIn("gzip.compress", source.split('"""', 2)[2])
        tar = gzip.decompress(archive)
        self.assertEqual(run("gzip", "-dc", data=archive).stdout, tar, "the gzip command reads it too")

    def test_the_build_is_of_the_commit_not_of_the_folder(self) -> None:
        (self.repo / ".agents/VERSION").write_text("7.7.7\n")
        (self.repo / "verifier/wouf-verify.py").write_text("print('changed after the commit')\n")
        (self.repo / "LICENSE").write_text("changed after the commit\n")
        out = self.build()
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["SHA256SUMS", "wouf-0.9.1.tar.gz", "wouf-verify.py"])
        self.assertEqual((out / "wouf-verify.py").read_bytes(), b"#!/usr/bin/env python3\nprint('verifier')\n")
        tar = run("git", "-C", self.repo, *ARCHIVE_GIT, "archive", "--format=tar", "--prefix=wouf-0.9.1/",
                  self.commit, "--", *PATHS).stdout
        self.assertEqual(gzip.decompress((out / "wouf-0.9.1.tar.gz").read_bytes()), tar)

    def test_the_builders_line_end_and_umask_settings_do_not_change_the_tar(self) -> None:
        plain = gzip.decompress((self.build() / "wouf-0.9.1.tar.gz").read_bytes())
        for key, value in (("core.autocrlf", "true"), ("core.eol", "crlf"), ("tar.umask", "0077")):
            self.git("config", key, value)
        # A text attribute alone changes nothing where the line end is lf; with the builder's crlf it would.
        info = self.repo / ".git" / "info"
        info.mkdir(exist_ok=True)
        (info / "attributes").write_text("LICENSE text\n")
        self.assertNotEqual(run("git", "-C", self.repo, "archive", "--format=tar", "--prefix=wouf-0.9.1/",
                                self.commit, "--", *PATHS).stdout, plain, "the settings do change a plain git archive")
        again = self.build(self.tmp / "again")
        self.assertEqual(gzip.decompress((again / "wouf-0.9.1.tar.gz").read_bytes()), plain)

    def test_an_attribute_that_changes_or_drops_a_file_stops_the_build(self) -> None:
        info = self.repo / ".git" / "info"
        info.mkdir(exist_ok=True)
        elsewhere = self.tmp / "attributes"
        elsewhere.write_text("NOTICE export-ignore\n")
        cases = (("LICENSE export-ignore\n", None, "LICENSE"), ("INSTALL.md text eol=crlf\n", None, "INSTALL.md"),
                 ("", str(elsewhere), "NOTICE"))
        for text, attributes_file, name in cases:
            with self.subTest(text=text, attributes_file=attributes_file):
                (info / "attributes").write_text(text)
                self.git("config", "core.attributesFile", attributes_file or os.devnull)
                code, out, _ = pack("build", "--repo", self.repo, "--commit", self.commit, "--out", self.out)
                self.assertEqual((code, last(out)), (1, f"refused: the archive would not hold {name} as committed (a "
                                                        "git attribute or filter changes or drops it); build where "
                                                        "none does"))
                self.assertFalse(self.out.exists())
        (info / "attributes").write_text("")
        self.git("config", "core.attributesFile", os.devnull)
        self.build()

    def test_an_attribute_in_the_commit_that_rewrites_a_file_stops_the_build(self) -> None:
        (self.repo / ".gitattributes").write_text("NOTICE export-subst\n")
        (self.repo / "NOTICE").write_text("$Format:%H$\n")
        self.git("add", "-A")
        self.refused("refused: the archive would not hold NOTICE as committed (a git attribute or filter changes or "
                     "drops it); build where none does")

    def test_a_link_in_the_pack_stops_the_build(self) -> None:
        (self.repo / ".agents" / "pw").symlink_to("/etc/passwd")
        self.git("add", "-A")
        self.refused("refused: the commit's .agents/pw is not a regular file")

    def test_a_refusal_is_one_line_without_a_traceback(self) -> None:
        (self.tmp / "afile").write_text("x")
        for argv in (("build", "--repo", self.repo, "--commit", self.commit, "--out", self.tmp / "afile" / "sub"),
                     ("build", "--repo", self.tmp / "none", "--commit", self.commit, "--out", self.out),
                     ("build", "--repo", self.repo, "--commit=--output=x", "--out", self.out)):
            with self.subTest(argv=argv[1:]):
                code, out, err = pack(*argv)
                self.assertEqual((code, err), (1, ""), out)
                self.assertTrue(last(out).startswith("refused: "), out)

    def test_a_version_is_three_plain_numbers(self) -> None:
        for text in ("01.2.3\n", "1.2\n", "1.2.3.4.5\n", "1.2.3-rc1\n", "9" * 300 + ".1.1\n"):
            with self.subTest(text=text[:12]):
                (self.repo / ".agents/VERSION").write_text(text)
                self.refused("refused: .agents/VERSION of the commit is not a version X.Y.Z")

    def test_the_tar_is_what_git_archive_prints_for_the_commit(self) -> None:
        out = self.build()
        tar = run("git", "-C", self.repo, *ARCHIVE_GIT, "archive", "--format=tar", "--prefix=wouf-0.9.1/",
                  self.commit, "--", *PATHS).stdout
        self.assertEqual(gzip.decompress((out / "wouf-0.9.1.tar.gz").read_bytes()), tar)
        sums = dict(reversed(line.split("  ")) for line in (out / "SHA256SUMS").read_text().splitlines())
        self.assertEqual(sums["wouf-0.9.1.tar"], hashlib.sha256(tar).hexdigest())  # the line an outsider can rebuild
        self.assertEqual(sorted(sums), ["wouf-0.9.1.tar", "wouf-0.9.1.tar.gz", "wouf-verify.py"])
        for name in ("wouf-0.9.1.tar.gz", "wouf-verify.py"):
            self.assertEqual(sums[name], hashlib.sha256((out / name).read_bytes()).hexdigest())

    def test_the_archive_holds_the_pack_only_with_bytes_and_modes_as_committed(self) -> None:
        out = self.build()
        (self.tmp / "x").mkdir()
        self.assertEqual(run("tar", "-xzf", out / "wouf-0.9.1.tar.gz", "-C", self.tmp / "x").returncode, 0)
        top = self.tmp / "x" / "wouf-0.9.1"
        self.assertEqual(sorted(p.name for p in top.iterdir()), [".agents", "INSTALL.md", "LICENSE", "NOTICE"])
        self.assertEqual((top / ".agents/team/config.ini").read_bytes(), b"[team]\r\nname = x\r\n")  # no line-end change
        self.assertTrue(os.access(top / ".agents/bin/team", os.X_OK))
        self.assertFalse(os.access(top / ".agents/VERSION", os.X_OK))

    def test_install_sh_joins_the_archive_where_the_commit_has_it(self) -> None:
        """...and beside it as the released copy, its version and key lines written (T-64)."""
        key = 'owner namespaces="wouf-release" ssh-ed25519 ' + "A" * 68
        (self.repo / "install.sh").write_text("#!/bin/sh\nVERSION=unreleased\nSIGNERS=''\nrun\n")
        (self.repo / ".agents/release_signers").write_text(f"# signers\n{key}\n")
        self.git("add", "install.sh", ".agents/release_signers")
        self.git("commit", "-q", "-m", "two")
        out = self.build(commit="HEAD")
        listing = run("tar", "-tzf", out / "wouf-0.9.1.tar.gz").stdout.decode()
        self.assertIn("wouf-0.9.1/install.sh\n", listing)
        self.assertEqual((out / "install.sh").read_text(), f"#!/bin/sh\nVERSION=0.9.1\nSIGNERS='{key}'\nrun\n")
        self.assertIn("  install.sh\n", (out / "SHA256SUMS").read_text())

    def test_install_sh_needs_a_release_key_and_its_two_lines(self) -> None:
        cases = {"no key": ("VERSION=unreleased\nSIGNERS=''\n", "# none\n", ".agents/release_signers"),
                 "no line": ("VERSION=0.1\nSIGNERS=''\n", 'k namespaces="wouf-release" ssh-ed25519 ' + "A" * 68 + "\n",
                             "VERSION=unreleased")}
        for case, (script, signers, reason) in cases.items():
            with self.subTest(case=case):
                (self.repo / "install.sh").write_text("#!/bin/sh\n" + script)
                (self.repo / ".agents/release_signers").write_text(signers)
                self.git("add", "install.sh", ".agents/release_signers")
                self.git("commit", "-q", "-m", case)
                out = self.tmp / case.replace(" ", "-")
                code, text, err = pack("build", "--repo", self.repo, "--commit", "HEAD", "--out", out)
                self.assertEqual(code, 1, text + err)
                self.assertIn(reason, text.strip().splitlines()[-1])

    def test_build_reads_no_key_and_signs_nothing(self) -> None:
        source = SCRIPT.read_text(encoding="utf-8")
        code = source.split('"""', 2)[2]  # the code without the module text
        self.assertNotIn('"sign"', code)
        self.assertEqual(re.findall(r'"-Y", "(\w+)"', code), ["verify"])
        code, text, _ = pack("build", "--repo", self.repo, "--commit", self.commit, "--out", self.out)
        self.assertEqual(code, 0)
        self.assertFalse((self.out / "SHA256SUMS.sig").exists())
        self.assertIn(f"ssh-keygen -Y sign -f KEY -n wouf-release {self.out / 'SHA256SUMS'}", text)
        self.assertIn("Not signed. The owner builds again on a computer no agent runs on and signs that folder", text)

    def test_a_folder_name_with_a_space_is_quoted_in_the_printed_commands(self) -> None:
        out = self.tmp / "my release"
        code, text, _ = pack("build", "--repo", self.repo, "--commit", self.commit, "--out", out)
        self.assertEqual(code, 0)
        self.assertIn(f"-n wouf-release '{out / 'SHA256SUMS'}'\n", text)
        self.assertIn(f"check '{out}' --signers", text)

    def test_a_folder_with_files_is_refused(self) -> None:
        self.out.mkdir()
        (self.out / "old").write_text("x")
        code, text, _ = pack("build", "--repo", self.repo, "--commit", self.commit, "--out", self.out)
        self.assertEqual((code, last(text)), (1, f"refused: {self.out} is not an empty folder"))
        self.assertEqual([p.name for p in self.out.iterdir()], ["old"])

    def refused(self, reason: str) -> None:
        self.git("commit", "-q", "-am", "changed")
        code, text, _ = pack("build", "--repo", self.repo, "--commit", "HEAD", "--out", self.out)
        self.assertEqual((code, last(text)), (1, reason))
        self.assertFalse(self.out.exists())

    def test_a_commit_without_a_version_is_refused(self) -> None:
        (self.repo / ".agents/VERSION").write_text("next\n")
        self.refused("refused: .agents/VERSION of the commit is not a version X.Y.Z")

    def test_a_commit_without_a_pack_file_is_refused(self) -> None:
        self.git("rm", "-q", "NOTICE")
        self.refused("refused: the commit has no NOTICE")

    def test_usage_errors_end_2(self) -> None:
        for argv in ((), ("build",), ("check",), ("check", self.out), ("sign", self.out)):
            with self.subTest(argv=argv):
                self.assertEqual(pack(*argv)[0], 2)


class CheckTest(Fixture):
    def setUp(self) -> None:
        super().setUp()
        self.build()
        self.key, self.signers = self.new_key("owner"), self.tmp / "signers"
        self.signers.write_text("# release signers\n\n" + self.line("owner", self.key))
        self.sign(self.key)

    def new_key(self, name: str) -> Path:
        key = self.tmp / f"key-{name}"
        done = run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", key)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return key

    def line(self, name: str, key: Path, namespace: str = "wouf-release") -> str:
        kind, blob = Path(str(key) + ".pub").read_text().split()[:2]
        return f'{name} namespaces="{namespace}" {kind} {blob}\n'

    def sign(self, key: Path, namespace: str = "wouf-release") -> None:
        (self.out / "SHA256SUMS.sig").unlink(missing_ok=True)
        done = run("ssh-keygen", "-Y", "sign", "-q", "-f", key, "-n", namespace, self.out / "SHA256SUMS")
        self.assertEqual(done.returncode, 0, done.stderr.decode())

    def check(self, signers=None):
        code, text, _ = pack("check", self.out, "--signers", signers or self.signers)
        return code, last(text)

    def fingerprint(self, key: Path) -> str:
        return run("ssh-keygen", "-l", "-f", str(key) + ".pub").stdout.decode().split()[1]

    def test_a_signed_folder_verifies_and_names_the_key(self) -> None:
        code, line = self.check()
        self.assertEqual(code, 0, line)
        self.assertEqual(line, f"verified-release 0.9.1: SHA256SUMS signed by owner ({self.fingerprint(self.key)}); "
                               "2 of 3 listed files here, each with its digest")

    def test_the_archive_alone_with_sums_and_signature_verifies(self) -> None:
        (self.out / "wouf-verify.py").unlink()
        code, line = self.check()
        self.assertEqual(code, 0, line)
        self.assertIn("1 of 3 listed files here", line)

    def test_one_changed_byte_is_refused(self) -> None:
        for name in ("wouf-0.9.1.tar.gz", "wouf-verify.py"):
            with self.subTest(name=name):
                path = self.out / name
                kept = path.read_bytes()
                path.write_bytes(kept[:-1] + bytes([kept[-1] ^ 1]))
                self.assertEqual(self.check(), (1, f"refused: digest: {name}"))
                path.write_bytes(kept)
        self.assertEqual(self.check()[0], 0)

    def test_changed_sums_are_refused_by_the_signature(self) -> None:
        sums = self.out / "SHA256SUMS"
        archive = self.out / "wouf-0.9.1.tar.gz"
        archive.write_bytes(archive.read_bytes() + b"\0")
        text = sums.read_text().replace(hashlib.sha256(archive.read_bytes()[:-1]).hexdigest(),
                                        hashlib.sha256(archive.read_bytes()).hexdigest())
        sums.write_text(text)  # an attacker who changes the archive and its line, without the key
        self.assertEqual(self.check(), (1, "refused: signature: not by a key of the signers file"))

    def test_a_missing_signature_is_refused(self) -> None:
        (self.out / "SHA256SUMS.sig").unlink()
        self.assertEqual(self.check(), (1, "refused: signature: no SHA256SUMS.sig"))

    def test_another_key_is_refused(self) -> None:
        self.sign(self.new_key("other"))
        self.assertEqual(self.check(), (1, "refused: signature: not by a key of the signers file"))

    def test_another_namespace_is_refused(self) -> None:
        self.sign(self.key, "wouf-receipt-v2")  # the owner's key, used for something else
        self.assertEqual(self.check(), (1, "refused: signature: not by a key of the signers file"))

    def test_a_file_the_sums_do_not_list_is_refused(self) -> None:
        (self.out / "extra.txt").write_text("x")
        self.assertEqual(self.check(), (1, "refused: unlisted file: extra.txt"))

    def test_a_file_name_cannot_write_the_last_line(self) -> None:
        forged = "a\nverified-release 0.9.1: SHA256SUMS signed by owner; 2 of 3 listed files here"
        (self.out / forged).write_text("x")
        code, text, err = pack("check", self.out, "--signers", self.signers)
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(text, "refused: unlisted file: a\\nverified-release 0.9.1: SHA256SUMS signed by owner; "
                               "2 of 3 listed files here\n")
        (self.out / forged).unlink()
        for name, said in (("\x1b[2K\rverified-release 9.9.9", "\\x1b[2K\\rverified-release 9.9.9"),
                           (b"x\xff".decode("utf-8", "surrogateescape"), "x\\udcff"), ("b\\n", "b\\\\n")):
            with self.subTest(said=said):
                (self.out / name).write_text("x")
                code, text, err = pack("check", self.out, "--signers", self.signers)
                self.assertEqual((code, text, err), (1, f"refused: unlisted file: {said}\n", ""))
                (self.out / name).unlink()

    def test_a_comment_cannot_carry_a_key_line(self) -> None:
        # Characters that str.splitlines takes for a line end and ssh-keygen does not: a reader that splits on them
        # would find the other key's line inside the comment.
        other = self.new_key("other")
        self.sign(other)
        for mark in ("\x0b", "\x0c", "\r", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
            with self.subTest(mark=repr(mark)):
                self.signers.write_bytes((self.line("owner", self.key) + "# kept for reference:" + mark
                                          + self.line("evil", other)).encode())
                self.assertEqual(self.check(), (1, "refused: signers: line 2 holds a character that is not printable"))
        self.signers.write_bytes(self.line("owner", self.key).encode() + b"# \xff\n")
        self.assertEqual(self.check(), (1, "refused: signers: not UTF-8 text"))

    def test_a_signers_file_with_carriage_returns_or_words_of_another_language_is_read(self) -> None:
        self.signers.write_bytes(("# Schl\u00fcssel der Ver\u00f6ffentlichung\r\n"
                                  + self.line("owner", self.key).rstrip("\n") + "\r\n").encode())
        self.assertEqual(self.check()[0], 0)

    def test_sums_and_signature_are_small_files(self) -> None:
        for name in ("SHA256SUMS", "SHA256SUMS.sig"):
            with self.subTest(name=name):
                path = self.out / name
                kept = path.read_bytes()
                with path.open("wb") as handle:
                    handle.truncate(64 * 1024 + 1)
                self.assertEqual(self.check(), (1, f"refused: {name}: too large"))
                path.write_bytes(kept)
        self.signers.write_bytes(b"#" * (64 * 1024 + 1))
        self.assertEqual(self.check(), (1, "refused: signers: too large"))

    def test_a_signature_file_is_one_armored_signature(self) -> None:
        sig = self.out / "SHA256SUMS.sig"
        kept = sig.read_bytes()
        for data in (b"", b"not a signature\n", kept + kept, kept.replace(b"\n", b"\r\n")):
            with self.subTest(size=len(data)):
                sig.write_bytes(data)
                self.assertEqual(self.check(), (1, "refused: signature: not one SSH signature"))

    def resigned(self, change) -> tuple:
        """check's answer for sums changed by `change` (a function of its lines) and signed again by the owner."""
        sums = self.out / "SHA256SUMS"
        sums.write_text("".join(line + "\n" for line in change(sums.read_text().splitlines())))
        self.sign(self.key)
        return self.check()

    def test_signed_sums_of_another_shape_are_refused(self) -> None:
        kept = (self.out / "SHA256SUMS").read_text()
        zero = "0" * 64
        for change, reason in ((lambda ls: ls + [ls[0]], "refused: sums: line 4"),
                               (lambda ls: ls + [f"{zero}  SHA256SUMS"], "refused: sums: line 4"),
                               (lambda ls: ls + [f"{zero}  SHA256SUMS.sig"], "refused: sums: line 4"),
                               (lambda ls: ls + [f"{zero} *other"], "refused: sums: line 4"),
                               (lambda ls: ls + [f"{zero}  ../x"], "refused: sums: line 4"),
                               (lambda ls: ls + [f"{zero}  wouf-0.9.2.tar.gz"],
                                "refused: sums: one archive line and its .tar line are required"),
                               (lambda ls: [line for line in ls if not line.endswith(".tar")],
                                "refused: sums: one archive line and its .tar line are required")):
            with self.subTest(reason=reason):
                (self.out / "SHA256SUMS").write_text(kept)
                self.assertEqual(self.resigned(change), (1, reason))
        (self.out / "SHA256SUMS").write_text(kept.rstrip("\n"))
        self.sign(self.key)
        self.assertEqual(self.check(), (1, "refused: sums: no final line end"))

    def test_an_archive_of_two_gzip_members_or_with_bytes_after_it_is_refused(self) -> None:
        archive = self.out / "wouf-0.9.1.tar.gz"
        kept = archive.read_bytes()
        for data in (kept + gzip.compress(b"more"), kept + b"\0"):
            with self.subTest(size=len(data)):
                archive.write_bytes(data)
                self.assertEqual(self.resigned(lambda ls: [
                    hashlib.sha256(data).hexdigest() + "  wouf-0.9.1.tar.gz" if line.endswith(".tar.gz") else line
                    for line in ls]), (1, "refused: archive: not one gzip member of a sane size"))

    def test_a_system_that_cannot_refuse_a_link_ends_in_one_refusal(self) -> None:
        # Windows has neither flag: the check of links is never dropped there, the check is refused (T-81).
        for name in ("O_NOFOLLOW", "O_NONBLOCK"):
            with self.subTest(attribute=name):
                done = run(sys.executable, "-I", "-c",
                           f"import os, runpy, sys; del os.{name}; sys.argv = sys.argv[1:]; "
                           "runpy.run_path(sys.argv[0], run_name='__main__')",
                           SCRIPT, "check", self.out, "--signers", self.signers)
                text, err = done.stdout.decode(), done.stderr.decode()
                self.assertEqual((done.returncode, err), (1, ""), text + err)
                self.assertEqual(text.strip().splitlines(), [
                    f"refused: this system cannot open a file without following a link (os.{name}); "
                    "run the check on Linux, macOS or WSL"])

    def test_a_folder_that_is_a_link_is_refused(self) -> None:
        (self.tmp / "linked").symlink_to(self.out)
        code, text, err = pack("check", self.tmp / "linked", "--signers", self.signers)
        self.assertEqual((code, last(text), err), (1, f"refused: {self.tmp / 'linked'}: not a folder", ""))

    def test_a_missing_archive_is_refused(self) -> None:
        (self.out / "wouf-0.9.1.tar.gz").unlink()
        self.assertEqual(self.check(), (1, "refused: archive: no wouf-0.9.1.tar.gz"))

    def test_the_tar_line_is_checked_against_the_unpacked_archive(self) -> None:
        sums = self.out / "SHA256SUMS"
        lines = sums.read_text().splitlines()
        tar = next(line for line in lines if line.endswith("  wouf-0.9.1.tar"))
        sums.write_text("\n".join("0" * 64 + "  wouf-0.9.1.tar" if line == tar else line for line in lines) + "\n")
        self.sign(self.key)  # signed, so only the digest can refuse it
        self.assertEqual(self.check(), (1, "refused: digest: wouf-0.9.1.tar (the archive unpacked)"))

    def test_a_tar_in_the_folder_does_not_stand_in_for_the_unpacked_archive(self) -> None:
        archive = self.out / "wouf-0.9.1.tar.gz"
        (self.out / "wouf-0.9.1.tar").write_bytes(gzip.decompress(archive.read_bytes()))
        code, line = self.check()
        self.assertEqual(code, 0, line)
        self.assertIn("3 of 3 listed files here", line)
        other = b"another tar"
        (self.out / "wouf-0.9.1.tar").write_bytes(other)
        sums = self.out / "SHA256SUMS"
        lines = sums.read_text().splitlines()
        sums.write_text("\n".join(hashlib.sha256(other).hexdigest() + "  wouf-0.9.1.tar"
                                  if line.endswith("  wouf-0.9.1.tar") else line for line in lines) + "\n")
        self.sign(self.key)  # sums that disagree with themselves: the .tar file has its digest, the archive does not
        self.assertEqual(self.check(), (1, "refused: digest: wouf-0.9.1.tar (the archive unpacked)"))

    def test_a_folder_under_a_listed_name_is_refused_in_one_line(self) -> None:
        (self.out / "wouf-verify.py").unlink()
        (self.out / "wouf-verify.py").mkdir()
        code, text, err = pack("check", self.out, "--signers", self.signers)
        self.assertEqual((code, last(text), err), (1, "refused: wouf-verify.py: not a plain file", ""))

    def test_a_signers_file_that_is_not_there_is_refused(self) -> None:
        self.assertEqual(self.check(self.tmp / "none"), (1, "refused: none: not a readable plain file"))

    def test_a_link_in_the_folder_is_refused(self) -> None:
        archive = self.out / "wouf-0.9.1.tar.gz"
        shutil.move(archive, self.tmp / "elsewhere.tar.gz")
        archive.symlink_to(self.tmp / "elsewhere.tar.gz")
        self.assertEqual(self.check(), (1, "refused: wouf-0.9.1.tar.gz: not a readable plain file"))

    def test_a_signers_file_without_a_key_is_refused(self) -> None:
        self.signers.write_text("# no key yet\n")
        self.assertEqual(self.check(), (1, "refused: signers: no release signer in the file"))

    def test_only_release_signer_lines_count(self) -> None:
        other = self.line("owner", self.key, "wouf-receipt-v2")
        for text, reason in ((other, "refused: signers: line 1 is not a release signer line"),
                             (self.line("owner", self.key).replace("namespaces", 'cert-authority namespaces'),
                              "refused: signers: line 1 is not a release signer line"),
                             ("# c\n" + self.line("owner", self.key).rstrip("\n") + " trailing words\n",
                              "refused: signers: line 2 is not a release signer line")):
            with self.subTest(text=text[:40]):
                self.signers.write_text(text)
                self.assertEqual(self.check(), (1, reason))

    def test_a_second_signer_in_the_file_is_tried_too(self) -> None:
        other = self.new_key("other")
        self.signers.write_text(self.line("first", other) + self.line("owner", self.key))
        code, line = self.check()
        self.assertEqual(code, 0, line)
        self.assertIn(f"signed by owner ({self.fingerprint(self.key)})", line)


class ShippedSignersTest(unittest.TestCase):
    def test_the_shipped_file_holds_comments_and_release_signer_lines_only(self) -> None:
        # Read by the script's own reader, so this test and a check never disagree on what a key line is. The file
        # ships without a key until the owner adds one; with one, every line that is not a comment is a key line.
        spec = importlib.util.spec_from_file_location("release_pack", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        data = SHIPPED.read_bytes()
        self.assertTrue(data.endswith(b"\n") and b"\r" not in data)
        try:
            names = [name for name, _ in module.signers_of(data)]
        except module.Refused as why:
            self.assertEqual(str(why), "signers: no release signer in the file")
            names = []
        self.assertEqual(len(names), len([line for line in data.decode().split("\n") if line and line[0] != "#"]))
        text = data.decode()
        self.assertIn("wouf-release", text)
        self.assertIn("docs/RELEASING.md in the publisher's repository", text)

    def test_the_owner_document_names_the_steps_and_the_limits(self) -> None:
        flat = " ".join((ROOT / "docs" / "RELEASING.md").read_text(encoding="utf-8").split())
        for phrase in ("on a computer no agent runs on", "ssh-keygen -Y sign -f", "-n wouf-release",
                       "scripts/release_pack.py build", "scripts/release_pack.py check", "`.agents/release_signers`",
                       "git archive", "A stolen release key", "A first install", "zlib",
                       "run step 1 again", "sign that folder", "the verifier's line included",
                       "reports the `.tar` line as a file it cannot open"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, flat)
        self.assertNotIn("\u2014", flat)

    def test_the_owner_document_runs_docs_ci_between_push_and_tag(self) -> None:
        # T-81: docs-ci never runs after a push, a release tag cannot move, and only GitHub's own runners run the
        # container tests with Docker: one manual run on the public main, all green, then the tag.
        flat = " ".join((ROOT / "docs" / "RELEASING.md").read_text(encoding="utf-8").split())
        step = flat.split("Check the new commits, push,", 1)[1].split("then build and sign", 1)[0]
        for phrase in ("`docs-ci`", "public `main`", "`workflow_dispatch`", "every job", "green", "cannot move",
                       "never runs after a push", "GitHub's own runners", "Docker"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, step)
        self.assertLess(step.index("`workflow_dispatch`"), step.index("tag the last one"))

    def test_the_owner_document_names_the_systems_the_check_runs_on(self) -> None:
        flat = " ".join((ROOT / "docs" / "RELEASING.md").read_text(encoding="utf-8").split())
        self.assertIn("The check runs on Linux, macOS or WSL", flat)
        self.assertIn("`os.O_NOFOLLOW`", flat)


if __name__ == "__main__":
    unittest.main()
