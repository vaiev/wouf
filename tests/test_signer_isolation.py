"""Tests for .agents/bin/teamlib/signer.py (REL022 T-H): the signing key stays with the lead.

- the shared rule: no key and no ssh-keygen under the project, the team folder or [guard] write_roots, as written or
  where it resolves;
- the sign call: the checked binary, an environment of its own, a time limit, masked error text;
- no sandbox gets an SSH agent socket or askpass program: host mode drops four names, container, bwrap and the gate
  pass no SSH_* variable at all;
- after make and resign, also when ssh-keygen fails, no byte of the key is in an output, a stored file or an event
  (bin/federate's pack: tests/test_federate.py);
- team doctor: one item on the key, the host-mode line, and the key file is never opened.

Every key here is a throwaway in a temp folder."""

from __future__ import annotations

import ast
import builtins
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".agents" / "bin"
sys.path.insert(0, str(BIN))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from teamlib import bwrap, core, engine, gate, receipt, signer  # noqa: E402
from support import isolate_wouf_env  # noqa: E402
from test_receipt import keypair, sample  # noqa: E402
from test_receipt_store import Store  # noqa: E402
from test_team_cli import KEY as ALPHA, Project  # noqa: E402

AGENT = {"SSH_AUTH_SOCK": "/tmp/agent.sock", "SSH_AGENT_PID": "4242", "SSH_ASKPASS": "/tmp/askpass",
         "SSH_ASKPASS_REQUIRE": "force"}
NEEDS = unittest.skipUnless(shutil.which("ssh-keygen"), "needs OpenSSH's ssh-keygen (8.7 or newer) for -Y sign")
# A planted ssh-keygen: it says that it ran, writes its environment down, prints the key file it was given (argument
# 5 of -Y sign -q -f KEY -n NAMESPACE) on both streams and fails.
PLANTED = '#!/bin/sh\necho ran > "{mark}"\nenv > "{env}"\ncat "$5"\ncat "$5" >&2\nexit 1\n'


def setUpModule() -> None:
    isolate_wouf_env()


def key_lines(key: Path) -> list[str]:
    """The lines of the private key's body: none of them may show up anywhere."""
    lines = [line for line in key.read_text().splitlines() if line and not line.startswith("-----")]
    assert len(lines) >= 4 and all(len(line) >= 20 for line in lines[:-1])
    return [line for line in lines if len(line) >= 20]


def planted(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    tool = folder / "ssh-keygen"
    tool.write_text(PLANTED.format(mark=folder / "ran", env=folder / "env.txt"))
    tool.chmod(0o755)
    return tool


class Folders(unittest.TestCase):
    """A project, a team folder in it, a write root and a folder outside all three; core.PROJECT points here."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.project, self.outside, self.memory = self.tmp / "project", self.tmp / "outside", self.tmp / "memory"
        self.team = self.project / ".agents" / "team"
        for folder in (self.team, self.outside, self.memory):
            folder.mkdir(parents=True)
        (self.team / "config.ini").write_text(f"[guard]\nwrite_roots = {self.memory}\n")
        for patcher in (mock.patch.dict(os.environ, WOUF_TEAM_DIR=str(self.team)),
                        mock.patch.object(core, "PROJECT", self.project)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def path_first(self, folder: Path):
        return mock.patch.dict(os.environ, PATH=f"{folder}{os.pathsep}{os.environ['PATH']}")


class RuleTest(Folders):
    def test_a_path_in_the_project_the_team_folder_or_a_write_root_is_named_with_its_reason(self) -> None:
        cases = ((self.project / "keys" / "k", "the project, where a bot's work lands"),
                 (self.team / "k", "the team folder, which goes into git"),
                 (self.memory / "deep" / "k", "[guard] write_roots, which the lead's session may write"),
                 (self.project, "the project"), (self.memory, "write_roots"))
        for path, why in cases:
            with self.subTest(path=path):
                self.assertIn(why, signer.under(str(path)))
                self.assertEqual(signer.key_problem(str(path)), f"[federation] signing_key must be outside "
                                 f"{signer.under(str(path))}")
        for path in (self.outside / "k", self.tmp / "project-2" / "k", self.tmp):
            with self.subTest(path=path):
                self.assertIsNone(signer.under(str(path)))
                self.assertIsNone(signer.key_problem(str(path)))

    def test_a_link_counts_as_written_and_where_it_resolves(self) -> None:
        (self.outside / "k").write_text("x")
        (self.project / "link").symlink_to(self.outside / "k")  # in the project as written
        (self.outside / "into").symlink_to(self.memory)  # outside as written, in a write root where it resolves
        self.assertIn("the project", signer.under(str(self.project / "link")))
        self.assertIn("write_roots", signer.under(str(self.outside / "into" / "k")))
        self.assertIn("the project", signer.under(str(self.outside / ".." / "project" / "k")))

    def test_a_home_rooted_write_root_and_a_missing_config_are_read_as_the_guard_reads_them(self) -> None:
        with mock.patch.dict(os.environ, HOME=str(self.outside)):
            (self.team / "config.ini").write_text("[guard]\nwrite_roots = ~/memory, ~/notes\n")
            self.assertIn("write_roots", signer.under("~/notes/k"))
            self.assertIsNone(signer.under("~/other/k"))
        (self.team / "config.ini").unlink()
        self.assertIsNone(signer.under(str(self.memory / "k")))
        self.assertIn("the project", signer.under(str(self.project / "k")))

    @NEEDS
    def test_receipt_refuses_a_key_in_each_of_the_three(self) -> None:
        for folder, why in ((self.project / "keys", "outside the project"),
                            (self.memory, "outside [guard] write_roots"),
                            (self.team / "keys", "outside the team folder")):
            key = keypair(folder / "k")
            with self.subTest(folder=folder), self.assertRaises(receipt.Refused) as caught:
                receipt.signing_key(str(key))
            self.assertIn(f"[federation] signing_key must be {why}", str(caught.exception))
        key = keypair(self.outside / "k")
        (self.project / "k").symlink_to(key)
        Path(self.project / "k.pub").symlink_to(f"{key}.pub")
        with self.assertRaises(receipt.Refused) as caught:
            receipt.signing_key(str(self.project / "k"))
        self.assertIn("outside the project", str(caught.exception))
        self.assertEqual(receipt.signing_key(str(key)), str(key))

    def test_an_ssh_keygen_in_each_of_the_three_is_refused(self) -> None:
        for folder in (self.project / "bin", self.team / "bin", self.memory / "bin"):
            tool = planted(folder)
            with self.subTest(folder=folder), self.path_first(folder), self.assertRaises(receipt.Refused) as caught:
                receipt.ssh_keygen()
            self.assertIn("ssh-keygen resolves to", str(caught.exception))
            self.assertIn("refused", str(caught.exception))
            self.assertEqual(signer.keygen(str(tool))[0], str(tool))
        way = self.outside / "bin"
        way.mkdir()
        (way / "ssh-keygen").symlink_to(self.project / "bin" / "ssh-keygen")  # a clean folder, a planted target
        with self.path_first(way), self.assertRaises(receipt.Refused):
            receipt.ssh_keygen()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)
        with mock.patch.dict(os.environ, PATH=f"bin{os.pathsep}{os.environ['PATH']}"), \
                self.assertRaises(receipt.Refused):
            receipt.ssh_keygen()  # a relative PATH entry, from inside the project

    def test_an_ssh_keygen_outside_them_is_run_where_it_resolves(self) -> None:
        tool = planted(self.outside / "real")
        way = self.outside / "bin"
        way.mkdir()
        (way / "ssh-keygen").symlink_to(tool)
        with self.path_first(way):
            self.assertEqual(receipt.ssh_keygen(), str(tool))


@NEEDS
class SignCallTest(Folders):
    def setUp(self) -> None:
        super().setUp()
        self.key = keypair(self.outside / "keys" / "k")

    def test_a_planted_ssh_keygen_in_the_project_never_runs(self) -> None:
        folder = self.project / "tools"
        planted(folder)
        with self.path_first(folder), self.assertRaises(receipt.Refused) as caught:
            receipt.sign(sample(), str(self.key))
        self.assertIn("ssh-keygen resolves to", str(caught.exception))
        self.assertFalse((folder / "ran").exists())

    def test_the_sign_call_gets_an_environment_of_its_own(self) -> None:
        folder = self.outside / "tools"
        planted(folder)
        caller = {**AGENT, "DISPLAY": ":0", "HOME": str(self.project), "GIT_SSH_COMMAND": "x", "WOUF_X": "1"}
        with self.path_first(folder), mock.patch.dict(os.environ, caller), self.assertRaises(receipt.Refused):
            receipt.sign(sample(), str(self.key))
        seen = dict(line.split("=", 1) for line in (folder / "env.txt").read_text().splitlines() if "=" in line)
        self.assertLessEqual(set(seen), {"PATH", "LC_ALL", "HOME", "PWD", "SHLVL", "_", "OLDPWD"})  # from PWD: sh's own
        self.assertEqual((seen["PATH"], seen["LC_ALL"], seen["HOME"]), ("/usr/bin:/bin", "C", str(self.project)))
        with mock.patch.dict(os.environ, AGENT):
            os.environ.pop("HOME", None)
            self.assertEqual(signer.sign_env(), {"PATH": "/usr/bin:/bin", "LC_ALL": "C"})

    def test_a_failing_ssh_keygen_that_prints_the_key_leaves_no_key_byte_in_the_refusal(self) -> None:
        folder = self.outside / "tools"
        planted(folder)
        with self.path_first(folder), self.assertRaises(receipt.Refused) as caught:
            receipt.sign(sample(), str(self.key))
        text = str(caught.exception)
        self.assertTrue((folder / "ran").exists())
        self.assertIn("ssh-keygen could not sign the receipt: ", text)
        self.assertIn(core.MASK, text)
        for line in key_lines(self.key):
            self.assertNotIn(line, text)
            self.assertNotIn(line[:20], text)
        self.assertNotIn("PRIVATE KEY", text)

    def test_the_error_text_is_masked_before_it_is_cut(self) -> None:
        value = "registered-value-" + "9" * 30
        text = b"x" * (signer.SAID - 10) + value.encode()  # the cut falls inside the value
        with mock.patch.object(signer, "KNOWN", [value]):
            said = signer.said(text)
        self.assertEqual(said, "x" * (signer.SAID - 10) + core.MASK)
        self.assertLessEqual(len(signer.said(b"y" * 1000 + b"\x1b[31m")), signer.SAID)

    def test_a_sign_call_that_hangs_is_ended(self) -> None:
        folder = self.outside / "slow"
        folder.mkdir()
        (folder / "ssh-keygen").write_text("#!/bin/sh\nexec sleep 30\n")
        (folder / "ssh-keygen").chmod(0o755)
        with self.path_first(folder), mock.patch.object(signer, "TIMEOUT", 0.3), \
                self.assertRaises(receipt.Refused) as caught:
            receipt.sign(sample(), str(self.key))
        self.assertEqual(str(caught.exception), "ssh-keygen did not sign within 120 seconds (a key with a passphrase?)")

    def test_the_real_ssh_keygen_still_signs(self) -> None:
        signers = self.outside / "signers"
        public = " ".join(Path(f"{self.key}.pub").read_text().split()[:2])
        signers.write_text(f'werkstatt namespaces="wouf-receipt-v1" {public}\n')
        with mock.patch.dict(os.environ, AGENT):
            sig = receipt.sign(sample(), str(self.key))
        self.assertTrue(receipt.signature_ok(sample(), sig, signers))


class EnvironmentTest(unittest.TestCase):
    """What a sandbox gets of the lead's environment."""

    def test_a_host_bot_gets_no_agent_socket_and_no_askpass(self) -> None:
        p = Project(mode="host", runner="fake")
        self.addCleanup(p.close)
        stage = p.root / ".agents" / "team" / "env" / "worker"
        stage.mkdir(parents=True)
        (stage / "fake-cli.sh").write_text("env > out/env.txt\necho 'WOUF Worker · T-1 · ready-for-review'\n")
        p.store_secret("ALPHA_KEY", ALPHA)
        done = p.team("run", "worker", "T-1", "--brief", str(p.brief), **AGENT, KEPT_FOR_THE_BOT="yes",
                      CLAUDECODE="1")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        seen = (stage / "tasks" / "T-1" / "out" / "env.txt").read_text()
        names = {line.split("=", 1)[0] for line in seen.splitlines()}
        self.assertEqual(names & {*AGENT, "CLAUDECODE"}, set())
        self.assertLessEqual({"KEPT_FOR_THE_BOT", "WOUF_LOG_DIR", "WOUF_MASK", "PATH"}, names)

    def test_a_container_is_passed_no_ssh_variable(self) -> None:
        spec = {"container": "c", "run_labels": [], "network": "none", "cpus": "1", "memory": "1g", "storage": "v",
                "image": "i", "script": "true", "argv": [], "where": {"engine": "docker", "docker_host": ""}}
        with mock.patch.dict(os.environ, AGENT):
            for egress in (False, True):
                command = engine.box_command({**spec, "egress": egress})
                self.assertNotIn("SSH_", " ".join(command))
                self.assertFalse([a for a in command if a in ("--env-file", "--env-host")])
        self.assertFalse([name for name in engine.EGRESS_ENV if name.startswith("SSH_")])

    def test_bwrap_clears_the_environment_and_its_scope_gets_no_ssh_variable(self) -> None:
        with mock.patch.dict(os.environ, AGENT):
            self.assertFalse([name for name in bwrap.scope_environment() if name.startswith("SSH_")])
            argv = bwrap.box_argv({name: "/x" for name in ("passwd", "group", "box", "inbox", "pack", "outbox", "ctl",
                                                           "prefix")}, "none", (0, 8, 0))
        self.assertIn("--clearenv", argv)
        self.assertIn("--clearenv", bwrap.FLAGS)
        self.assertNotIn("SSH_", " ".join(argv))

    def test_the_host_gate_gets_no_ssh_variable(self) -> None:
        seen = {}

        def run_masked(argv, log, limit, cwd=None, env=None):
            seen.update(env)
            return 0
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, AGENT), \
                mock.patch.object(gate, "run_masked", run_masked):
            stage = Path(folder)
            gate.gate_host(stage, stage / "cache", stage / "hooks", {}, "ref", "a" * 40, "true", "b" * 40, "true", 5,
                           stage / "log")
        self.assertTrue(seen)
        self.assertFalse([name for name in seen if name.startswith("SSH_")])


class AfterSigningTest(Store):
    """After make and resign, and after a sign call that failed while it printed the key: no key byte anywhere."""

    def everything(self) -> str:
        found = []
        for path in sorted(self.root.rglob("*")):
            if path.is_file() and self.root / "keys" not in path.parents and ".git" not in path.parts:
                found.append(path.read_bytes().decode("utf-8", "replace"))
        for ref in ("refs/notes/wouf-receipts",):
            shown = subprocess.run(["git", "-C", str(self.repo), "log", "-p", ref], capture_output=True, text=True)
            found.append(shown.stdout)
        return "\n".join(found)

    def clean(self, *texts: str) -> None:
        for line in key_lines(self.key):
            for text in (*texts, self.everything()):
                self.assertNotIn(line[:20], text)

    def test_make_and_resign_leave_no_key_byte(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            said = [self.make(), self.resign()]
        self.assertTrue(self.file.exists())
        self.assertEqual(len(self.receipt_events()), 2)
        self.clean(out.getvalue(), *said)

    def test_a_failed_make_and_a_failed_resign_leave_no_key_byte(self) -> None:
        self.make()
        before = self.file.read_bytes()
        folder = self.root / "tools"
        planted(folder)
        out = io.StringIO()
        with mock.patch.dict(os.environ, PATH=f"{folder}{os.pathsep}{os.environ['PATH']}"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            with self.assertRaises(receipt.Refused) as resigned:
                self.resign()
            self.file.unlink()
            subprocess.run(["git", "-C", str(self.repo), "update-ref", "-d", "refs/notes/wouf-receipts"], check=True)
            shutil.rmtree(self.team / "events")
            with self.assertRaises(receipt.Refused) as made:
                self.make()
        self.assertTrue((folder / "ran").exists())
        self.assertFalse(self.file.exists())
        self.assertNotEqual(before, b"")
        self.clean(out.getvalue(), str(resigned.exception), str(made.exception))


class DoctorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.p = Project(mode="host", runner="alpha")
        self.addCleanup(self.p.close)
        self.p.store_secret("ALPHA_KEY", ALPHA)
        self.keys = Path(self.p.tmp.name) / "keys"

    def key(self, folder: Path | None = None, kind: str = "ed25519") -> Path:
        if not shutil.which("ssh-keygen"):
            self.skipTest("needs OpenSSH's ssh-keygen")
        return keypair((folder or self.keys) / "k", kind)

    def doctor(self, key: Path | None) -> subprocess.CompletedProcess:
        if key is not None:
            self.p.config.write_text(self.p.config.read_text().split("\n[federation]")[0]
                                     + f"\n[federation]\nsigning_key = {key}\n")
        return self.p.team("doctor")

    def item(self, done: subprocess.CompletedProcess) -> list[str]:
        lines = done.stdout.splitlines()
        return [line + (lines[i + 1] if i + 1 < len(lines) and lines[i + 1].startswith("     →") else "")
                for i, line in enumerate(lines) if "signing key" in line]

    def test_without_a_key_doctor_says_nothing_about_one(self) -> None:
        done = self.doctor(None)
        self.assertEqual((done.returncode, self.item(done)), (0, []))

    def test_a_good_key_is_one_item_and_host_mode_gets_its_line(self) -> None:
        key = self.key()
        done = self.doctor(key)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(self.item(done), [
            f"ok   signing key {key.resolve()}: outside the project, the team folder and write_roots, .pub next to "
            "it, Ed25519, mode 0600",
            "note signing key: in mode = host a bot runs as this user and can read the key file; mode = container or "
            "bwrap keeps it out of the bot's reach"])
        self.assertNotIn(key_lines(key)[0][:20], done.stdout + done.stderr)

    def test_the_host_mode_line_is_only_for_host_mode(self) -> None:
        key = self.key()
        self.p.set("mode = host", "mode = bwrap")
        self.assertEqual(len([line for line in self.item(self.doctor(key)) if line.startswith("note")]), 0)

    def test_each_thing_wrong_with_the_key_is_named_with_its_fix(self) -> None:
        cases = []
        inside = self.key(self.p.root / "keys")
        cases.append((inside, "must be outside the project, where a bot's work lands"))
        in_team = self.key(self.p.root / ".agents" / "team" / "keys")
        cases.append((in_team, "must be outside the team folder, which goes into git"))
        cases.append((self.keys / "missing", "no such file"))
        (self.p.root / "link").symlink_to(self.key(self.keys / "linked"))  # in the project as written only
        (self.p.root / "link.pub").symlink_to(self.keys / "linked" / "k.pub")
        cases.append((self.p.root / "link", "must be outside the project, where a bot's work lands"))
        cases.append((self.key(self.keys / "rsa", "rsa"), "not an Ed25519 key (ssh-keygen -t ed25519)"))
        lone = self.key(self.keys / "lone")
        Path(f"{lone}.pub").unlink()
        cases.append((lone, "k.pub is not next to it"))
        open_key = self.key(self.keys / "open")
        open_key.chmod(0o644)
        cases.append((open_key, "mode 0644 lets others read it (chmod 600)"))
        for key, words in cases:
            with self.subTest(words=words):
                done = self.doctor(key)
                self.assertEqual(done.returncode, 1, done.stdout)
                found = [line for line in self.item(done) if line.startswith("fix")]
                self.assertEqual(len(found), 1, done.stdout)
                self.assertIn(words, found[0])
                self.assertIn("1 item(s) to fix", done.stdout)

    def test_several_things_wrong_are_still_one_item(self) -> None:
        key = self.key(self.p.root / "keys")
        key.chmod(0o640)
        Path(f"{key}.pub").unlink()
        found = [line for line in self.item(self.doctor(key)) if line.startswith("fix")]
        self.assertEqual(len(found), 1)
        for words in ("outside the project", "k.pub is not next to it", "mode 0640"):
            self.assertIn(words, found[0])

    def test_the_key_file_is_never_opened(self) -> None:
        key = self.key()
        opened, real = [], {"builtins": builtins.open, "io": io.open, "os": os.open}

        def recorder(name):
            def call(file, *args, **kwargs):
                opened.append(os.path.realpath(file) if isinstance(file, (str, os.PathLike)) else file)
                return real[name](file, *args, **kwargs)
            return call
        ini = core.configparser.ConfigParser(interpolation=None)
        ini.read_string(f"[environment]\nmode = host\n[federation]\nsigning_key = {key}\n")
        said = []
        with mock.patch.object(builtins, "open", recorder("builtins")), mock.patch.object(io, "open", recorder("io")), \
                mock.patch.object(os, "open", recorder("os")), contextlib.redirect_stdout(io.StringIO()):
            signer.doctor(ini, lambda ok, what, fix="": said.append((ok, what, fix)))
        self.assertEqual([ok for ok, _, _ in said], [True])
        self.assertIn(os.path.realpath(f"{key}.pub"), opened)
        self.assertNotIn(os.path.realpath(key), opened)


class ModuleTest(unittest.TestCase):
    def test_the_two_signing_helpers_reach_the_rule_by_name_only(self) -> None:
        for path in (BIN / "teamlib" / "receipt.py", BIN / "federate"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            static = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)} | {
                alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
            self.assertNotIn("teamlib.signer", static)
            self.assertIn('importlib.import_module("teamlib.signer")', path.read_text(encoding="utf-8"))
            self.assertNotIn('"-Y", "sign"', path.read_text(encoding="utf-8"), "one sign call, in teamlib.signer")

    def test_run_stays_within_its_line_limit_and_holds_the_hook(self) -> None:
        text = (BIN / "teamlib" / "run.py").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 1200)
        self.assertIn("for hook in SIGNER: hook(ini, o, repo_dir, commit)", text)
        from teamlib import run, status
        self.assertEqual((run.SIGNER, status.DOCTOR), ([signer.staging_check], [signer.doctor]))


if __name__ == "__main__":
    unittest.main()
