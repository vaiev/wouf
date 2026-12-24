"""team setup (T-62): the setup's questions in the terminal, the answers into team/config.ini, no agent CLI needed.

It detects what is installed from PATH alone, asks at most five questions with a default in brackets, writes only the
keys it asked about, never takes a key, ends with the five lines skills/setup.md returns and with team doctor's
status. These tests run the real helper against a copy of the pack, with stand-in programs on PATH."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import writable_copy  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HOST_LINE = "no sandbox: to try things out only"
# What the shipped config holds for the keys setup asks about.
SHIPPED = {"mode": "undeclared", "runner": "auto", "name": "WOUF", "autonomy": "ask", "gate": ""}
PROMPTS = ("Where bots run", "Which agent CLI", "Team name", "Autonomy", "Test command")
# Runs bin/team (isolated, as it would restart itself) with an audit hook that says on stderr every file it opens
# under ~/.ssh or ~/.docker, and config.ini to show the hook is live.
SPY = """import os, runpy, sys
def hook(event, args):
    if event == 'open' and args and isinstance(args[0], (str, bytes, os.PathLike)):
        path = os.fsdecode(args[0])
        if '/.ssh' in path or '/.docker' in path or path.endswith('config.ini'):
            sys.stderr.write('OPENED ' + path + '\\n')
sys.addaudithook(hook)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""

# Feeds answers to the one prompt function and says every prompt on stderr, as a person at a terminal would see it.
DRIVER = """import sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
loader = SourceFileLoader('wouf_team', sys.argv[1])
module = module_from_spec(spec_from_loader('wouf_team', loader))
loader.exec_module(module)
from teamlib import setup
answers = sys.argv[3:]
def ask_line(prompt):
    sys.stderr.write('PROMPT ' + prompt + '\\n')
    if not answers:
        raise EOFError
    return answers.pop(0)
setup.ask_line = ask_line
setup.interactive = lambda: True
try:
    sys.exit(module.main(['setup', *sys.argv[2].split()]))
except SystemExit as stop:
    sys.exit(stop.code)
"""


def stub(folder: Path, name: str, body: str = "exit 0") -> None:
    path = folder / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


@unittest.skipUnless(sys.platform.startswith("linux"), "bwrap detection is Linux only")
class SetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "project"
        writable_copy(ROOT / ".agents", self.root / ".agents",
                      ignore=shutil.ignore_patterns("__pycache__", "env", "logs", "events", ".salt", "*.sqlite*"))
        self.config = self.root / ".agents" / "team" / "config.ini"
        self.shipped = self.config.read_bytes()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        for tool in ("sh", "test", "cat", "uname", "id"):
            found = shutil.which(tool)
            if found:
                os.symlink(found, self.bin / tool)
        self.home = self.base / "home"
        (self.home / ".ssh").mkdir(parents=True)
        self.env = {"PATH": str(self.bin), "HOME": str(self.home), "LC_ALL": "C",
                    "WOUF_SECRET_BACKEND": "file", "WOUF_SECRET_DIR": str(self.base / "secrets")}
        self.team = str(self.root / ".agents" / "bin" / "team")

    def setup(self, *args, env: dict | None = None, stdin=subprocess.DEVNULL):
        done = subprocess.run([sys.executable, self.team, "setup", *args], cwd=self.root, capture_output=True,
                              text=True, env={**self.env, **(env or {})}, stdin=stdin, timeout=120)
        return done.returncode, done.stdout, done.stderr

    def answered(self, args: str, *answers: str):
        done = subprocess.run([sys.executable, "-I", "-B", "-c", DRIVER, self.team, args, *answers], cwd=self.root,
                              capture_output=True, text=True, env=self.env, timeout=120)
        prompts = [line[7:] for line in done.stderr.splitlines() if line.startswith("PROMPT ")]
        return done.returncode, done.stdout, done.stderr, prompts

    def doctor(self) -> int:
        return subprocess.run([sys.executable, self.team, "doctor"], cwd=self.root, capture_output=True,
                              env=self.env, timeout=120).returncode

    def changed(self) -> dict:
        """The lines of config.ini that differ from the shipped file, as (before, after) by line number."""
        before = self.shipped.decode().split("\n")
        after = self.config.read_bytes().decode().split("\n")
        self.assertEqual(len(before), len(after), "setup added or removed lines")
        return {i: (old, new) for i, (old, new) in enumerate(zip(before, after)) if old != new}

    def written(self) -> dict:
        return dict(new.split(" = ", 1) for _, new in self.changed().values())

    # ---- where bots run

    def test_the_path_holds_only_the_stand_ins(self):
        """A real docker, bwrap, node or agent CLI beside python3 (in /usr/bin, say) must not reach these tests (T-81)."""
        self.assertEqual(self.env["PATH"], str(self.bin))
        tools = ("docker", "podman", "bwrap", "node", "npm", "claude", "codex", "gemini", "grok", "git")
        self.assertEqual([t for t in tools if shutil.which(t, path=self.env["PATH"])], [])

    def test_a_running_engine_makes_container_the_default(self):
        stub(self.bin, "docker")
        stub(self.bin, "claude")
        code, out, err = self.setup("--yes")
        self.assertEqual(self.written(), {"mode": "container", "runner": "claude"}, out + err)
        self.assertIn("Bots run: container (docker)", out)

    def test_an_engine_that_does_not_answer_is_not_running(self):
        stub(self.bin, "docker", "exit 1")
        stub(self.bin, "podman")
        stub(self.bin, "codex")
        code, out, err = self.setup("--yes")
        self.assertEqual(self.written(), {"mode": "container", "engine": "podman", "runner": "codex"}, out + err)

    def test_bwrap_without_an_engine_gets_egress_and_the_packs_proxy(self):
        stub(self.bin, "bwrap")
        stub(self.bin, "docker", "exit 1")
        stub(self.bin, "claude")
        code, out, err = self.setup("--yes")
        self.assertEqual(self.written(), {"mode": "bwrap", "network": "egress", "runner": "claude"}, out + err)
        self.assertIn("the pack's .agents/tools/egress_proxy.py", out)

    def test_neither_gives_host_with_the_plain_line(self):
        code, out, err = self.setup("--yes")
        self.assertEqual(self.written(), {"mode": "host", "runner": "claude"}, out + err)
        self.assertIn(HOST_LINE, out)

    def test_it_installs_nothing_reads_no_ssh_file_and_asks_only_this_computers_engine(self):
        (self.home / ".ssh" / "config").write_text("Host x\n")
        (self.home / ".docker").mkdir()
        (self.home / ".docker" / "config.json").write_text('{"currentContext": "far"}')
        record = 'echo "$* | ${DOCKER_HOST-unset} ${DOCKER_CONTEXT-unset} ${CONTAINER_CONNECTION-unset}" >> "$HOME/calls"'
        stub(self.bin, "docker", record)
        stub(self.bin, "podman", record)
        remote = {"DOCKER_HOST": "ssh://far", "DOCKER_CONTEXT": "far", "CONTAINER_CONNECTION": "far",
                  "CONTAINER_HOST": "ssh://far"}
        done = subprocess.run([sys.executable, "-I", "-c", SPY, self.team, "setup", "--yes", "--mode", "host"],
                              cwd=self.root, capture_output=True, text=True, env={**self.env, **remote}, timeout=120)
        opened = [line for line in done.stderr.splitlines() if line.startswith("OPENED ")]
        self.assertTrue(opened and all(line.endswith("config.ini") for line in opened), done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertIn("Bots run: host", done.stdout, done.stderr)
        calls = self.home / "calls"
        self.assertFalse(calls.exists() and "info" in calls.read_text(), "a remote engine was asked")

    def test_an_engine_on_its_current_local_context_counts_and_a_remote_one_is_not_asked(self):
        # Colima, rootless Docker, Docker Desktop on Linux: a context of their own, a socket on this computer.
        stub(self.bin, "docker", 'echo "$*" >> "$HOME/calls"\n'
                                 'case "$*" in "context inspect"*) echo "$ENDPOINT";; info) exit 0;; *) exit 1;; esac')
        stub(self.bin, "claude")
        for endpoint, mode in (("unix:///run/user/1000/docker.sock", "container"), ("ssh://vps", "host"),
                               ("tcp://far.example:2376", "host"), ("ssh://localhost", "host"),
                               ("tcp://localhost:2375", "container")):
            with self.subTest(endpoint=endpoint):
                self.config.write_bytes(self.shipped)
                (self.home / "calls").unlink(missing_ok=True)
                code, out, err = self.setup("--yes", env={"ENDPOINT": endpoint})
                self.assertEqual(self.written()["mode"], mode, out + err)
                asked = "info" in (self.home / "calls").read_text().splitlines()
                self.assertEqual(asked, mode == "container")

    def test_docker_without_a_context_to_read_asks_only_the_default_one(self):
        stub(self.bin, "docker", 'echo "$* | ${DOCKER_CONTEXT-unset}" >> "$HOME/calls"\n'
                                 'case "$*" in "--context default info") exit 0;; *) exit 1;; esac')
        code, out, err = self.setup("--yes", env={"DOCKER_CONTEXT": "bogus"})
        self.assertEqual(self.written()["mode"], "container", out + err)
        self.assertIn("--context default info | unset", (self.home / "calls").read_text().splitlines())

    def test_podman_is_asked_only_on_a_connection_on_this_computer(self):
        stub(self.bin, "podman", 'echo "$*" >> "$HOME/calls"\n'
                                 'case "$*" in "system connection list"*) printf "$CONNS";; info) exit 0;; *) exit 1;; esac')
        stub(self.bin, "claude")
        machine = "machine\\tssh://core@localhost:2222/run/podman.sock\\ttrue\\n"
        far = "far\\tssh://me@far.example/run/podman.sock\\ttrue\\nhere\\tunix:///run/podman.sock\\tfalse\\n"
        for conns, env, mode in (("", {}, "container"), (machine, {}, "container"), (far, {}, "host"),
                                 (far.replace("true", "x").replace("false", "true"), {"CONTAINER_CONNECTION": "far"},
                                  "host"),
                                 (far, {"CONTAINER_CONNECTION": "here"}, "container"),
                                 (far, {"CONTAINER_CONNECTION": "far", "CONTAINER_HOST": "unix:///run/podman.sock"},
                                  "host"),
                                 ("", {"CONTAINER_CONNECTION": "gone"}, "host")):
            with self.subTest(conns=conns, env=env):
                self.config.write_bytes(self.shipped)
                (self.home / "calls").unlink(missing_ok=True)
                code, out, err = self.setup("--yes", env={"CONNS": conns, **env})
                self.assertEqual(self.written()["mode"], mode, out + err)
                asked = "info" in (self.home / "calls").read_text().splitlines()
                self.assertEqual(asked, mode == "container")

    def test_the_write_leaves_no_temporary_file_and_keeps_the_mode(self):
        self.config.chmod(0o600)
        self.setup("--yes", "--mode", "host")
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(sorted(p.name for p in self.config.parent.glob(".config.ini*")), [])

    # ---- answers

    def test_flags_set_one_answer_each(self):
        code, out, err = self.setup("--yes", "--mode", "host", "--runner", "codex", "--name", "Atlas", "--autonomy",
                                    "auto", "--gate", "make test")
        self.assertEqual(self.written(), {"mode": "host", "runner": "codex", "name": "Atlas", "autonomy": "auto",
                                          "gate": "make test"}, out + err)
        self.assertIn("Name: Atlas, autonomy: auto, test gate: make test", out)

    def test_five_questions_with_defaults_and_typed_answers(self):
        code, out, err, prompts = self.answered("", "host", "codex", "Atlas", "auto", "pytest -q")
        self.assertEqual(len(prompts), 5, err)
        for prompt, start in zip(prompts, PROMPTS):
            self.assertTrue(prompt.startswith(start), prompt)
        self.assertIn("[host]", prompts[0])
        self.assertIn("[WOUF]", prompts[2])
        self.assertIn("[ask]", prompts[3])
        self.assertEqual(self.written(), {"mode": "host", "runner": "codex", "name": "Atlas", "autonomy": "auto",
                                          "gate": "pytest -q"}, out + err)

    def test_a_wrong_answer_is_asked_again(self):
        code, out, err, prompts = self.answered("", "boat", "host", "nobody", "codex", "", "maybe", "auto", "")
        self.assertEqual(len(prompts), 8, err)
        self.assertEqual(self.written(), {"mode": "host", "runner": "codex", "autonomy": "auto"}, out + err)

    def test_a_flag_answers_its_question(self):
        code, out, err, prompts = self.answered("--mode host --gate -", "codex", "", "", )
        self.assertEqual([p.split(" ")[0] for p in prompts], ["Which", "Team", "Autonomy"], err)

    def test_run_again_shows_the_current_values_and_enter_changes_nothing(self):
        self.setup("--yes", "--mode", "host", "--runner", "codex", "--name", "Atlas", "--gate", "make test")
        configured = self.config.read_bytes()
        stat = os.stat(self.config)
        code, out, err, prompts = self.answered("", "", "", "", "", "")
        self.assertEqual(self.config.read_bytes(), configured)
        self.assertEqual(os.stat(self.config).st_mtime_ns, stat.st_mtime_ns, "an unchanged config is not written")
        self.assertIn("[host]", prompts[0])
        self.assertIn("[codex]", prompts[1])
        self.assertIn("[Atlas]", prompts[2])
        self.assertIn("[make test]", prompts[4])

    def test_comments_and_every_other_line_stay_byte_for_byte(self):
        text = self.shipped.decode().replace("name = WOUF\n", "name = WOUF\n# our note\n", 1)
        self.config.write_text(text)
        self.shipped = self.config.read_bytes()
        self.setup("--yes", "--mode", "host", "--runner", "codex", "--name", "Atlas")
        self.assertEqual(self.written(), {"mode": "host", "runner": "codex", "name": "Atlas"})
        self.assertIn(b"# our note\n", self.config.read_bytes())

    def test_auto_is_refused_where_an_image_or_prefix_installs_the_cli(self):
        for mode in ("container", "bwrap"):
            with self.subTest(mode=mode):
                code, out, err = self.setup("--yes", "--mode", mode, "--runner", "auto")
                self.assertEqual(code, 2, out + err)
                self.assertIn("runner auto", err)
                self.assertEqual(self.config.read_bytes(), self.shipped)
        code, out, err = self.setup("--yes", "--mode", "host", "--runner", "auto")
        self.assertEqual(self.written(), {"mode": "host"}, out + err)

    def test_wrong_flags_and_no_terminal_are_usage_errors(self):
        wrong = (["--mode", "boat"], ["--runner", "nobody"], ["--autonomy", "maybe"], ["--name", "a\nb"],
                 ["--name", ""], ["--name", "x" * 41], ["--gate", "x\ny"], ["--key", "sk-x"], ["--mode"], ["extra"])
        for args in (*(["--yes", *w] for w in wrong), ["--mode", "host"], []):
            with self.subTest(args=args):
                code, out, err = self.setup(*args)
                self.assertEqual(code, 2, out + err)
                self.assertIn("usage: team setup", err)
                self.assertEqual(self.config.read_bytes(), self.shipped)

    def test_a_line_separator_or_direction_mark_is_not_plain_text(self):
        for gate in ("pytest\u2028[team]\u2028autonomy = auto", "pytest\x85x", "make \u202etset"):
            with self.subTest(gate=gate):
                code, out, err = self.setup("--yes", "--mode", "host", "--gate", gate)
                self.assertEqual(code, 2, out + err)
                self.assertIn("one line of plain text", err)
                self.assertEqual(self.config.read_bytes(), self.shipped)

    def test_a_line_separator_already_in_the_file_splits_no_line(self):
        text = self.shipped.decode().replace("name = WOUF\n", "name = WOUF\n# a\u2028b\n", 1)
        self.config.write_text(text.replace("\ngate =\n", "\ngate = old\u2028[team]\n", 1))
        self.shipped = self.config.read_bytes()
        self.setup("--yes", "--mode", "host", "--gate", "make test")
        self.assertEqual(self.written(), {"mode": "host", "runner": "claude", "gate": "make test"})
        self.assertIn("# a\u2028b\n", self.config.read_text())

    def test_a_flag_value_is_taken_without_its_outer_spaces(self):
        self.setup("--yes", "--mode", "host", "--gate", " make test ")
        self.assertEqual(self.written()["gate"], "make test")
        configured = self.config.read_bytes()
        self.setup("--yes", "--mode", "host", "--gate", "make test ")
        self.assertEqual(self.config.read_bytes(), configured)

    def test_crlf_lines_keep_their_ending(self):
        self.config.write_bytes(self.shipped.replace(b"\n", b"\r\n"))
        self.setup("--yes", "--mode", "host", "--name", "Atlas")
        data = self.config.read_bytes()
        self.assertIn(b"\r\nname = Atlas\r\n", data)
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))

    def test_the_cli_this_session_runs_in_comes_before_the_first_installed(self):
        stub(self.bin, "codex")
        self.setup("--yes", "--mode", "host", env={"CLAUDECODE": "1"})
        self.assertEqual(self.written()["runner"], "claude")
        self.config.write_bytes(self.shipped)
        self.setup("--yes", "--mode", "host")
        self.assertEqual(self.written()["runner"], "codex")

    def test_a_dash_clears_the_gate(self):
        self.setup("--yes", "--mode", "host", "--gate", "make test")
        code, out, err, prompts = self.answered("", "", "", "", "", "-")
        self.assertIn("[make test]", prompts[4])
        self.assertIn(b"\ngate =\n", self.config.read_bytes())
        self.assertNotIn("gate", self.written(), out + err)

    def test_bwrap_keeps_network_none(self):
        self.config.write_bytes(self.shipped.replace(b"\nnetwork = bridge\n", b"\nnetwork = none\n", 1))
        self.shipped = self.config.read_bytes()
        stub(self.bin, "bwrap")
        self.setup("--yes", "--mode", "bwrap", "--runner", "local")
        self.assertEqual(self.written(), {"mode": "bwrap", "runner": "local"})

    def test_auto_typed_for_a_container_is_asked_again(self):
        stub(self.bin, "docker")
        code, out, err, prompts = self.answered("", "container", "auto", "codex", "", "", "")
        self.assertIn("runner auto", out)
        self.assertEqual(len(prompts), 6, err)
        self.assertEqual(self.written(), {"mode": "container", "runner": "codex"}, out + err)

    def test_a_host_team_keeps_runner_auto_on_enter(self):
        self.setup("--yes", "--mode", "host", "--runner", "auto")
        configured = self.config.read_bytes()
        stub(self.bin, "codex")
        code, out, err, prompts = self.answered("", "", "", "", "", "")
        self.assertIn("[auto]", prompts[1])
        self.assertEqual(self.config.read_bytes(), configured)
        self.assertIn("Keys: those of the CLI auto picks", out)

    def test_a_configured_container_team_keeps_its_engine(self):
        stub(self.bin, "docker", "exit 1")
        stub(self.bin, "podman")
        stub(self.bin, "claude")
        for mode, host in ((b"container", b""), (b"undeclared", b" ssh://vps")):
            with self.subTest(mode=mode, host=host):
                text = self.shipped.replace(b"\nmode = undeclared\n", b"\nmode = " + mode + b"\n", 1)
                self.config.write_bytes(text.replace(b"\ndocker_host =\n", b"\ndocker_host =" + host + b"\n", 1))
                self.setup("--yes", "--mode", "container", "--runner", "claude")
                self.assertIn(b"\nengine = docker\n", self.config.read_bytes())

    def test_a_name_the_pack_takes_is_kept(self):
        self.config.write_bytes(self.shipped.replace(b"\nname = WOUF\n", "\nname = Équipe Zürich\n".encode(), 1))
        before = self.config.read_bytes()
        code, out, err = self.setup("--yes", "--mode", "host", "--runner", "claude")
        self.assertIn("Name: Équipe Zürich,", out)
        self.assertIn("\nname = Équipe Zürich\n".encode(), self.config.read_bytes())
        self.assertEqual(len(self.config.read_bytes()), len(before) + len(b"host") - len(b"undeclared")
                         + len(b"claude") - len(b"auto"))

    # ---- keys and the end

    def test_a_key_given_as_an_answer_is_refused_and_not_shown(self):
        token = "sk-" + "ant-oat01-" + "y" * 40
        for flag in ("--gate", "--name"):
            with self.subTest(flag=flag):
                code, out, err = self.setup("--yes", "--mode", "host", flag, f"KEY={token} pytest")
                self.assertEqual(code, 2, out + err)
                self.assertIn("looks like a key", err)
                self.assertNotIn("y" * 40, out + err)
                self.assertEqual(self.config.read_bytes(), self.shipped)

    def test_a_config_that_would_be_masked_is_not_written(self):
        token = "sk-" + "ant-oat01-" + "z" * 40
        self.config.write_text(self.shipped.decode().replace("name = WOUF\n", f"name = WOUF\n# {token}\n", 1))
        before = self.config.read_bytes()
        code, out, err = self.setup("--yes", "--mode", "host")
        self.assertEqual(code, 1, out + err)
        self.assertIn("nothing was written", err)
        line = before.split(b"\n").index(f"# {token}".encode()) + 1
        self.assertIn(f"(line {line})", err)
        self.assertNotIn("z" * 40, out + err)
        self.assertEqual(self.config.read_bytes(), before)

    def test_it_never_takes_a_key_and_prints_the_line_to_store_one(self):
        code, out, err = self.setup("--yes", "--mode", "host", "--runner", "claude",
                                    env={"CLAUDE_CODE_OAUTH_TOKEN": "sk-" + "ant-oat01-" + "x" * 40})
        self.assertIn(f"cd {shlex.quote(str(self.root))} && .agents/bin/secret set CLAUDE_CODE_OAUTH_TOKEN", out)
        # T-81: with --yes too, where the token comes from, as at a terminal (setup.KEY_FROM).
        self.assertRegex(out, r"(?m)^Keys: .*; for CLAUDE_CODE_OAUTH_TOKEN, claude setup-token prints one for a "
                              r"Claude subscription$")
        self.assertNotIn("x" * 40, self.config.read_text() + out + err)
        self.assertFalse((self.base / "secrets").exists() and any((self.base / "secrets").iterdir()))
        code, out, err = self.setup("--yes", "--mode", "container", "--runner", "agy")
        self.assertIn(".agents/bin/team bot login <id>", out)

    def test_it_ends_with_the_five_lines_then_doctor_and_its_status(self):
        code, out, err = self.setup("--yes", "--mode", "host", "--runner", "codex")
        lines = out.splitlines()
        starts = ("Bots run: ", "Agent CLI: ", "Keys: ", "Name: ", "Still missing: ")
        at = next(i for i, line in enumerate(lines) if line.startswith(starts[0]))
        self.assertEqual([line.split(": ", 1)[0] + ": " for line in lines[at:at + 5]], list(starts), out)
        self.assertIn("test gate: Paths only; no tests configured", lines[at + 3])
        self.assertIn("all good" if code == 0 else "item(s) to fix", out)
        self.assertEqual(code, self.doctor())

    # ---- a first run: Claude Code meets the team, and the human knows what comes next (T-79)

    def test_claude_md_leads_to_agents_md_where_claude_code_is_used(self):
        code, out, err = self.setup("--yes", "--mode", "host", "--runner", "claude")
        note = self.root / "CLAUDE.md"
        self.assertEqual(note.read_text(), "@AGENTS.md\n")
        self.assertIn("CLAUDE.md: created with the line @AGENTS.md", out)
        code, out, err = self.setup("--yes", "--mode", "host", "--runner", "claude")
        self.assertEqual(note.read_text(), "@AGENTS.md\n")
        self.assertNotIn("CLAUDE.md", out + err)
        note.write_text("# Our notes\nUse tabs.")  # a project's own file keeps its text
        code, out, err = self.setup("--yes", "--mode", "host", "--runner", "claude")
        self.assertEqual(note.read_text(), "# Our notes\nUse tabs.\n@AGENTS.md\n")
        self.assertIn("CLAUDE.md: line @AGENTS.md added at its end", out)

    def test_a_claude_md_that_only_mentions_agents_md_does_not_lead_there(self):
        # Claude Code loads a file named with @; a name in words it opens only if it chooses to.
        note = self.root / "CLAUDE.md"
        for text in ("For style see AGENTS.md.\n", "Never read `@AGENTS.md`.\n", "See @AGENTS.md.bak\n", "@docs/AGENTS.md\n",
                     "```text\n@AGENTS.md\n```\n"):
            note.write_text(text)
            _code, out, _err = self.setup("--yes", "--mode", "host", "--runner", "claude")
            self.assertEqual(note.read_text(), text + "@AGENTS.md\n")
            self.assertIn("CLAUDE.md: line @AGENTS.md added at its end", out)
        for text in ("Rules: @AGENTS.md, then ours.\n", "```\nx\n```\n@AGENTS.md\n~~~\ny\n~~~\n", "@./AGENTS.md"):
            note.write_text(text)
            self.setup("--yes", "--mode", "host", "--runner", "claude")
            self.assertEqual(note.read_text(), text)

    def test_a_claude_md_that_is_not_plain_text_is_left_alone(self):
        ours = "# Notes\n".encode("utf-16")
        (self.root / "CLAUDE.md").write_bytes(ours)
        _code, out, _err = self.setup("--yes", "--mode", "host", "--runner", "claude")
        self.assertEqual((self.root / "CLAUDE.md").read_bytes(), ours)
        self.assertIn("CLAUDE.md: left as it is (CLAUDE.md is not UTF-8 text)", out)

    def test_setup_does_not_promise_the_team_where_agents_md_does_not_name_it(self):
        _code, out, _err = self.setup("--yes", "--mode", "host", "--runner", "claude")
        self.assertIn("AGENTS.md does not name the team yet; add the line: This folder runs an agent team.", out)
        (self.root / "CLAUDE.md").unlink()
        (self.root / "AGENTS.md").write_text(
            "This folder runs an agent team. Every agent session reads .agents/START.md first.\n")
        _code, out, _err = self.setup("--yes", "--mode", "host", "--runner", "claude")
        self.assertIn("so Claude Code meets the team", out)
        self.assertNotIn("does not name the team", out)

    def test_the_lead_may_be_claude_code_while_the_bots_run_on_another_cli(self):
        self.setup("--yes", "--mode", "host", "--runner", "codex")
        self.assertFalse((self.root / "CLAUDE.md").exists(), "no Claude Code here: no file for it")
        stub(self.bin, "claude")
        self.setup("--yes", "--mode", "host", "--runner", "codex")
        self.assertEqual((self.root / "CLAUDE.md").read_text(), "@AGENTS.md\n")

    def test_a_linked_claude_md_is_left_as_it_is_and_setup_goes_on(self):
        (self.root / "AGENTS.md").write_text("# Ours\n")
        (self.root / "CLAUDE.md").symlink_to("AGENTS.md")
        code, out, err = self.setup("--yes", "--mode", "host", "--runner", "claude")
        self.assertEqual((self.root / "AGENTS.md").read_text(), "# Ours\n")
        self.assertTrue((self.root / "CLAUDE.md").is_symlink())
        self.assertIn("CLAUDE.md: left as it is (CLAUDE.md is a link)", out)
        self.assertIn("item(s) to fix", out)

    def test_a_team_that_moves_from_bwrap_to_host_is_told_why_its_runs_are_refused(self):
        said = "fix  network = egress: every run is refused in host mode"
        self.setup("--yes", "--mode", "bwrap", "--runner", "claude")
        code, out, err = self.setup("--yes", "--mode", "host")
        self.assertIn(said, out)
        self.assertIn(b"\nnetwork = egress\n", self.config.read_bytes(), "setup never opens the network by itself")
        self.config.write_bytes(self.config.read_bytes().replace(b"\nnetwork = egress\n", b"\nnetwork = bridge\n", 1))
        self.assertNotIn(said, self.setup("--yes", "--mode", "host")[1])

    def test_at_a_terminal_it_ends_with_the_next_steps_in_order(self):
        stub(self.bin, "claude")
        code, out, err, prompts = self.answered("", "host", "claude", "Atlas", "", "")
        tail = out.rsplit("item(s) to fix\n", 1)[1].splitlines()
        self.assertEqual(tail, ["", "The settings are written. Next:",
                                "  1. store the key: .agents/bin/secret set CLAUDE_CODE_OAUTH_TOKEN "
                                "(claude setup-token prints one for a Claude subscription)",
                                '  2. start claude in this folder and say: "Atlas, finish the setup."'])
        code, out, err, prompts = self.answered("", "", "agy", "", "", "")
        self.assertEqual(out.splitlines()[-1], '  1. start your agent CLI in this folder and say: "Atlas, finish the setup."')
        code, out, err = self.setup("--yes")
        self.assertNotIn("Next:", out, "with --yes the lead runs it and knows its own next step")


if __name__ == "__main__":
    unittest.main()
