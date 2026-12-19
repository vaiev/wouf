"""Tests for .agents/bin/guard: the pre-tool tripwire for the lead's session (exit 2 = block)."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / ".agents" / "bin" / "guard"
KEY_REASON = "the signing key: only team signs with it"
# Brief T-35 a): every dump in a line must itself pipe straight into cut -d= -f1 (field list exactly 1).
ENV_DUMP_TABLE = (
    ('env; echo "| cut -d= -f1"', 2), ("env | cut -d= -f1; env", 2), ("env | cut -d= -f1; env | grep KEY", 2),
    ("env | cut -d= -f1,2", 2), ("env | cut -d= -f1-", 2), ("printenv TOKEN | cut -d= -f1", 2),
    ("env | cut -d= -f1 && printenv", 2), ("env || cut -d= -f1", 2), ("env | cut -d= -f1 --complement", 2),
    ("env | cut -d= -f1", 0), ("printenv | cut -d= -f1", 0), ("env | cut -d= -f1 | sort", 0),
    # The review of T-35: a redirected dump is a dump, and the whole cut invocation counts, not its first words.
    ("env | cut -d= -f1; env > out", 2), ("env | cut -d= -f1 > out --complement", 2), ("env > out", 2),
    ("set >> out", 2), ("env | cut -d= -f1 2>/dev/null -s", 2), ("env | cut -d= -f1 < out", 2),
    # Round 3 (the lead's answer of 2026-12-17): shlex simple commands; after cut -d= -f1 only a separator, a further
    # pipe or the end, so an output redirection there is refused too; anything unparsable counts as a dump.
    ("env --;env | cut -d= -f1", 2), ("env | cut -d= -f1\n  env", 2), ("env | cut -d= -f1\n\tprintenv", 2),
    ("env | cut -d= -f12>out", 2), ("env | cut -d= -f12 >out", 2), ("env >out | cut -d= -f1", 2),
    ("env | cut -d= -f1 > names.txt", 2), ("env | cut -d= -f1 2>/dev/null | sort", 2),
    ("env | cut -d= -f1 \\", 2), ("env | cut -d= -f1; echo 'x", 2),
    # Round 4, Claude's decision (2026-12-18): no shell parsing for an excuse. The excuse is an exact allowlist (the
    # whole text, whitespace collapsed); every other text with env or printenv as a shell word is a dump.
    ("env | cut -d = -f 1", 2), ("env | cut -d= -f1\nls", 2), ("x=$(env | cut -d= -f1)", 2),
    ("env | cut -d= -f1 && echo done", 2), ("  env  |   cut -d= -f1  ", 0), ("printenv | cut -d= -f1 | sort", 0),
    # Codex T-35.r5 and review2 T-35.r6:
    ("env | cut -d= -f1; env # comment", 2), ("env A=B", 2), ("env -u UNUSED", 2),
    ("env | cut -d= -f1`printf ,2`", 2), ("/usr/bin/env", 2), ("command env", 2), ("env -i X=1 env", 2),
    ("export", 2), ("export -p", 2), ("declare -x", 2), ("typeset", 2), ("typeset -p", 2), ("set", 2),
    ("cat /proc/self/task/1/environ", 2), ("echo `env`", 2), ("echo x;env", 2), ("echo x|env", 2),
    ("export X=1", 0), ("set -e", 0), ("set -o pipefail", 0), ("cat .env.example", 0),
    ("docker run --env-file app.env img", 0), ("PYTHONPATH=src make test", 0),
    # Round 5, Claude's decision (2026-12-18): no command positions, plain matching on the whole text. Codex T-35r7:
    ("case x in x)env;; esac", 2), ("case x in x)printenv;; esac", 2), ("{ export -p; }", 2),
    ("if true; then set; fi", 2), ("LC_ALL=C declare -p", 2),
    # review2 T-35r8:
    ("\\env", 2), ("\\printenv", 2), ("{ set; }", 2), ("! set", 2), ("if set; then :; fi", 2), ("time set", 2),
    ("cat /proc/self//environ", 2), ("cat /proc//self/environ", 2), ("cat /proc/self/./environ", 2),
    ("x)env", 2), ("{env", 2), ("export -px", 2), ("typeset -xp; ls", 2), ("echo `set`", 2),
    # allowed: review2's flag accepted, set -x and set -p print no environment; named options and assignments.
    ("set -x", 0), ("set -p", 0), ("declare -p NAME", 0), ("docker run --env-file x", 0), ("cat environ.md", 0),
    ("envsubst < in > out", 0), ("ls .env.sample", 0),
    # Round 6, Claude's decision on round 5 (2026-12-18). Codex T-35r9: a parameter reference keeps its braces.
    ("cat /proc/${pid}/environ", 2), ("cat /proc/${pid}/task/${tid}/environ", 2),
    ('cat "/proc/${pid}/environ"', 2), ('cat "/proc/${pid}/task/${tid}/environ"', 2),
    # review2 T-35r10: a quote ends the word only before the end, whitespace or a separator.
    ("eval 'set'", 2), ('eval "export -p"', 2), ("export \"X=1\"", 0), ("export 'X=1'", 0), ('declare "x=1"', 0),
    ('set "$@"', 0),
    # Round 7, Claude's decision on round 6 (2026-12-18): only what follows the word decides, no look-behind.
    # Codex T-35r11 and review2 T-35r12: a dump at the end of a quoted script.
    ('bash -c "true; export -p"', 2), ("eval 'true; set'", 2), ("bash -c 'cd /tmp; set'", 2),
    ('bash -c "time set"', 2), ('bash -c "true; set "', 2), ("bash -c ' set'", 2), ('eval "$x; set"', 2),
    ("ssh h 'cd x; set'", 2), ('sh -c "ls && export"', 2), ('bash -c "source x; export -p"', 2),
    ("bash -c 'echo; declare -p'", 2), ("set 2>&1", 2), ("set 2>/dev/null", 2), ("export -p 2>err", 2),
    # /proc/ followed by environ inside one word; braces stay inside the word.
    ("echo {/proc/1/environ}", 2), ("x=${a:-/proc/1/environ}", 2), ("cat /proc/1/environ}", 2),
    # A quote followed by anything else opens an argument.
    ('export "PATH=/x:$PATH"', 0), ("set -- a b", 0), ('declare -p "NAME"', 0),
    # Round 8, Claude's decision on round 7 (2026-12-18), review2 T-35r14: a comment after the word is an end, and
    # -- is a last option word of export, declare and typeset.
    ("set # list", 2), ("export -p # x", 2), ("set\t# list", 2), ("export --", 2), ("declare --", 2),
    ("typeset --", 2), ("export -p --", 2), ("declare -- ; ls", 2),
    ("set -e # strict", 0), ("export X=1 # note", 0), ("export -- X=1", 0), ("set#x", 0),
)


def setUpModule() -> None:
    isolate_wouf_env()


class GuardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name) / "project"
        self.secrets = Path(self.tmp.name) / "secret-store"
        self.team = Path(self.tmp.name) / "team"
        self.memory = Path(self.tmp.name) / "memory"
        self.home = Path(self.tmp.name) / "home"
        self.key = self.home / ".ssh" / "wouf-a2a"
        (self.project / ".agents").mkdir(parents=True)
        self.team.mkdir()
        self.secrets.mkdir()
        (self.team / "config.ini").write_text(
            f"[guard]\nsecret_dirs = {self.secrets}\nwrite_roots = {self.memory}\n", encoding="utf-8"
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_guard(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
        env = {**os.environ, "AGENTS_PROJECT_DIR": str(self.project), "WOUF_TEAM_DIR": str(self.team),
               "HOME": str(self.home)}
        return subprocess.run(
            [sys.executable, "-I", str(GUARD), *args],
            input=stdin, capture_output=True, text=True, env=env, cwd=self.project,
        )

    def assert_blocked(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("blocked", result.stderr)

    def test_harmless_commands_pass(self) -> None:
        for cmd in ("git status", "python3 -m unittest -v", "env | cut -d= -f1", "ls -la docs",
                    "PYTHONPATH=src make test", "set -euo pipefail", "cat .env.example"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.run_guard("check-command", cmd).returncode, 0)

    def test_environment_dumps_are_blocked(self) -> None:
        for cmd in ("env", "printenv", "printenv TOKEN", "set", "export -p", "cat .env", "cat /proc/self/environ"):
            with self.subTest(cmd=cmd):
                self.assert_blocked(self.run_guard("check-command", cmd))

    def test_dump_words_in_data(self) -> None:
        # Round 5 (2026-12-18): plain matching on the whole text, data too; the refusal says how to write it instead.
        for cmd in ('grep -n "printenv\\|set)" bin/guard', "git commit -m 'drop env | set'",
                    "python3 - <<'EOF'\nimport os\nenv\nEOF", "cat > notes.md <<EOF\nset\nEOF",
                    "git commit -m 'drop export | set'", 'git commit -m "tests for set"'):
            with self.subTest(cmd=cmd):
                result = self.run_guard("check-command", cmd)
                self.assert_blocked(result)
                self.assertIn("[e]nv", result.stderr)
                self.assertIn("reword", result.stderr)  # round 7: the accepted false positive of quoted prose
        for cmd in ("cat docs/env.md", "git commit -m 'reset the environment'", 'grep -n "[e]nv" bin/guard'):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.run_guard("check-command", cmd).returncode, 0)

    def test_env_with_an_assignment_names_the_plain_form(self) -> None:
        result = self.run_guard("check-command", "env A=B make test")
        self.assert_blocked(result)
        self.assertIn("A=B cmd", result.stderr)

    def test_dumps_run_by_a_shell_are_blocked(self) -> None:
        for cmd in ("bash -c 'env'", 'sh -c "printenv TOKEN"', "eval 'set'", "x=$(env)",
                    "bash <<'EOF'\nenv\nEOF", "ssh host <<EOF\nprintenv\nEOF", "echo ok; env"):
            with self.subTest(cmd=cmd):
                self.assert_blocked(self.run_guard("check-command", cmd))

    def test_secret_store_is_never_read_by_commands(self) -> None:
        self.assert_blocked(self.run_guard("check-command", f"cat {self.secrets}/api.key"))
        self.assert_blocked(self.run_guard("check-command", "cat ~/.ssh/id_ed25519"))

    def test_destructive_commands_are_blocked(self) -> None:
        for cmd in (
            "rm -rf /",
            "rm -rf ~",
            "tofu destroy",
            "terraform destroy -auto-approve",
            "git push --force origin main",
            "git push -f origin main",
            "psql -c 'DROP DATABASE app'",
        ):
            with self.subTest(cmd=cmd):
                self.assert_blocked(self.run_guard("check-command", cmd))

    def test_destructive_push_and_rm_forms(self) -> None:
        # T-0145: forms after git global options, refspec forms, deletes and mirror; rm of home in quoted forms.
        blocked = {
            "force push to main": (
                "git -C /x push --force origin main", "git -c a=b push -f origin main",
                "git --no-pager -C x push -f origin master", "git push origin +main", "git push origin +HEAD:main",
                "git push -f origin HEAD:main", "git push --mirror origin", "echo `git push -f origin main`",
                "git -C /x push -f origin main>/dev/null", "git -C /x push --repo=origin -f main",
                'bash -c "git push -f origin main"', "x && git -C y push -f origin main",
                'git -C "/tmp/a b" push -f origin main', "git -C '/tmp/a b' push -f origin main",
                "echo $(git -C /x push origin main -f)", "a; git --git-dir=/r/.git push -f origin main",
                "a | git --work-tree=/w push -f origin main", "git --git-dir /r/.git push -f origin main",
                "git --bare push -f origin main", "git -p push -f origin main", "git --namespace=n push -f origin main",
                "echo `git -C /x push origin main -f`"),
            "deleting main": (
                "git push origin :main", "git push --delete origin main", "git push -d origin master",
                "git push -dv origin main", "git -C /x push --repo=origin --delete main"),
            "recursive delete of / or home": (
                "rm -rf $HOME/", 'rm -rf "$HOME"', "rm -rf ${HOME}", "rm -rf ~/", "rm -rf ~", "rm -rf /",
                "bash -c 'rm -rf \"$HOME\"'", "sh -c 'cd /; rm -rf \"$HOME\"'", 'bash -c "rm -rf \\"$HOME\\""',
                "bash -c \"rm -rf '$HOME'\"", "echo $(rm -rf ~)"),
        }
        for why, commands in blocked.items():
            for cmd in commands:
                with self.subTest(cmd=cmd):
                    result = self.run_guard("check-command", cmd)
                    self.assert_blocked(result)
                    self.assertIn(why, result.stderr)
        for cmd in (
            "git push origin main", "git push -u origin werkstatt/T-0138", "git push origin refs/notes/wouf-receipts",
            "git -C ref/wouf push origin HEAD:refs/heads/werkstatt/T-1", "git push --force origin werkstatt/T-1",
            "git push --force-with-lease origin feature", "git log --oneline main", "rm -rf build/",
            'rm -rf "$S/gtest"', "rm -fr ~/project", "git push -f origin feature 2>&1",
            "printf '%s' 'git' push origin :main", 'bash -c "echo it\'s"', "git push -f origin feature\ngit log main",
            "git push -f origin werkstatt/main-fix", "git push --follow-tags origin main",
            "git push origin main --dry-run",
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.run_guard("check-command", cmd).returncode, 0)

    def test_project_deny_list_extends_the_rules(self) -> None:
        (self.team / "guard-deny.txt").write_text(
            "# provider APIs only through the wrapper\ncurl\\s+https://api\\.example\\.test\n", encoding="utf-8"
        )
        self.assert_blocked(self.run_guard("check-command", "curl https://api.example.test/v1/zones"))
        self.assertEqual(self.run_guard("check-command", "curl https://docs.example.test/").returncode, 0)

    def test_paths(self) -> None:
        self.assertEqual(self.run_guard("check-path", str(self.project / "docs" / "STAND.md")).returncode, 0)
        self.assertEqual(self.run_guard("check-path", "docs/STAND.md").returncode, 0)
        self.assert_blocked(self.run_guard("check-path", "/etc/passwd"))
        self.assert_blocked(self.run_guard("check-path", "../outside.txt"))
        self.assert_blocked(self.run_guard("check-path", str(self.secrets / "api.key")))
        self.assert_blocked(self.run_guard("check-path", str(GUARD)))
        self.assert_blocked(self.run_guard("check-path", str(self.team / "guard-deny.txt")))
        self.assert_blocked(self.run_guard("check-path", ".env"))
        self.assertEqual(self.run_guard("check-path", str(self.memory / "note.md")).returncode, 0)
        self.assert_blocked(self.run_guard("check-path", str(self.memory) + "-other/note.md"))

    def test_hook_payload_claude_bash(self) -> None:
        payload = {"tool_name": "Bash", "tool_input": {"command": "printenv"}}
        self.assert_blocked(self.run_guard("hook", stdin=json.dumps(payload)))
        payload["tool_input"]["command"] = "git status"
        self.assertEqual(self.run_guard("hook", stdin=json.dumps(payload)).returncode, 0)

    def test_hook_payload_file_write(self) -> None:
        payload = {"tool_name": "Write", "tool_input": {"file_path": "/etc/hosts", "content": "x"}}
        self.assert_blocked(self.run_guard("hook", stdin=json.dumps(payload)))
        payload["tool_input"]["file_path"] = str(self.project / "README.md")
        self.assertEqual(self.run_guard("hook", stdin=json.dumps(payload)).returncode, 0)

    def test_hook_payload_patch_paths(self) -> None:
        patch = "*** Begin Patch\n*** Update File: src/app.py\n@@\n-a\n+b\n*** Add File: ../../escape.txt\n+x\n*** End Patch\n"
        payload = {"tool_name": "apply_patch", "tool_input": {"input": patch}}
        self.assert_blocked(self.run_guard("hook", stdin=json.dumps(payload)))

    def test_unreadable_hook_payload_fails_closed(self) -> None:
        self.assert_blocked(self.run_guard("hook", stdin="not json"))

    def test_unknown_tools_pass(self) -> None:
        payload = {"tool_name": "WebSearch", "tool_input": {"query": "release notes"}}
        self.assertEqual(self.run_guard("hook", stdin=json.dumps(payload)).returncode, 0)

    # ------------------------------------------------------------------------------------------ the signing key
    def set_key(self, value: str = "~/.ssh/wouf-a2a", key: Path | None = None) -> Path:
        """A stand-in for the team's key (never a real one) with its .pub, named by [federation] signing_key."""
        key = key or self.key
        key.parent.mkdir(parents=True, exist_ok=True)
        key.write_text("not a key\n", encoding="utf-8")
        Path(f"{key}.pub").write_text("ssh-ed25519 AAAA test\n", encoding="utf-8")
        with (self.team / "config.ini").open("a", encoding="utf-8") as ini:
            ini.write(f"[federation]\nname = team-a\nsigning_key = {value}\n")
        return key

    def assert_key_blocked(self, result: subprocess.CompletedProcess) -> None:
        self.assert_blocked(result)
        self.assertIn(KEY_REASON, result.stderr)

    def test_commands_naming_the_signing_key_are_blocked(self) -> None:
        self.set_key()
        for cmd in ("cat ~/.ssh/wouf-a2a", "cat $HOME/.ssh/wouf-a2a", 'cat "$HOME"/.ssh/wouf-a2a',
                    "cat ${HOME}/.ssh/wouf-a2a", 'cat "$HOME/.ssh/wouf-a2a"', f"cat {self.key}", f"cat '{self.key}'",
                    "cp ~/.ssh/wouf-a2a docs/k", "base64 < ~/.ssh/wouf-a2a", "cd ~ && cat .ssh/wouf-a2a",
                    "bash -c 'cat ~/.ssh/wouf-a2a'", "ssh-keygen -y -f ~/.ssh/wouf-a2a", "cat ~/.ssh/wouf-a2a;",
                    "cat ~/.ssh/wouf-a2a ~/.ssh/wouf-a2a.pub", "cat ~/.ssh/wouf-a2a.pub ~/.ssh/wouf-a2a",
                    "cat ~/.ssh/wouf-a2a.publ"):
            with self.subTest(cmd=cmd):
                self.assert_key_blocked(self.run_guard("check-command", cmd))

    def test_ssh_add_and_ssh_keygen_sign_are_blocked_once_a_key_is_set(self) -> None:
        commands = ("ssh-add", "ssh-add -l", "ssh-add ~/.ssh/other", "/usr/bin/ssh-add -L", "echo ok; ssh-add",
                    "bash -c 'ssh-add -l'", "ssh-keygen -Y sign -f k -n wouf-a2a file",
                    "ssh-keygen -f k -n wouf-a2a -Y sign file", "ssh-keygen -Ysign -f k -n x f",
                    "/usr/bin/ssh-keygen -Y 'sign' -f k", 'ssh-keygen -Y "sign" -f k', "ssh-keygen -Y  sign -f k",
                    "ssh-keygen -q -Y sign -f k", "x=$(ssh-keygen -Y sign -f k -n x < f)")
        for cmd in commands:
            with self.subTest(cmd=cmd, key="unset"):
                self.assertEqual(self.run_guard("check-command", cmd).returncode, 0)
        self.set_key()
        for cmd in commands:
            with self.subTest(cmd=cmd):
                self.assert_key_blocked(self.run_guard("check-command", cmd))

    def test_the_public_key_and_the_team_commands_stay_allowed(self) -> None:
        self.set_key()
        for cmd in ("cat ~/.ssh/wouf-a2a.pub", f"cat {self.key}.pub", "ssh-keygen -l -f ~/.ssh/wouf-a2a.pub",
                    "ssh-keygen -Y verify -f allowed -I team-a -n wouf-a2a -s x.sig < x",
                    "ssh-keygen -Y check-novalidate -n wouf-a2a -s x.sig < x", "ssh-keygen -Y find-principals -s x -f a",
                    ".agents/bin/team attest make T-1", ".agents/bin/team attest make T-1 --dry-run",
                    ".agents/bin/federate pack team-b T-1", "python3 .agents/bin/team attest verify T-1",
                    "git status", "cat ~/.ssh/wouf-a2a-notes.md", "ssh host uptime"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.run_guard("check-command", cmd).returncode, 0)

    def test_without_a_signing_key_nothing_changes(self) -> None:
        self.assertEqual(self.run_guard("check-command", "cat ~/.ssh/wouf-a2a").returncode, 0)

    def test_a_signing_key_outside_home_is_named_by_its_path(self) -> None:
        key = self.set_key(key=Path(self.tmp.name).resolve() / "keys" / "team-key",
                           value=str(Path(self.tmp.name).resolve() / "keys" / "team-key"))
        self.assert_key_blocked(self.run_guard("check-command", f"cat {key}"))
        self.assert_key_blocked(self.run_guard("check-path", str(key)))
        self.assertEqual(self.run_guard("check-command", f"cat {key}.pub").returncode, 0)

    def test_the_signing_key_is_no_path_for_a_file_tool(self) -> None:
        self.set_key()
        link = self.project / "docs" / "link"
        link.parent.mkdir()
        link.symlink_to(self.key)
        for path in ("~/.ssh/wouf-a2a", str(self.key), str(link), "docs/link"):
            with self.subTest(path=path):
                self.assert_key_blocked(self.run_guard("check-path", path))
            for tool, tool_input in (("Read", {"file_path": path}), ("Grep", {"pattern": "KEY", "path": path}),
                                     ("Glob", {"pattern": "*", "path": path}), ("Write", {"file_path": path}),
                                     ("Edit", {"file_path": path})):
                with self.subTest(path=path, tool=tool):
                    payload = json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": str(self.project)})
                    self.assert_key_blocked(self.run_guard("hook", stdin=payload))

    def test_the_signing_key_rule_comes_before_write_roots(self) -> None:
        key = self.set_key(key=self.memory / "team-key", value=str(self.memory / "team-key"))
        self.assert_key_blocked(self.run_guard("check-path", str(key)))
        self.assertEqual(self.run_guard("check-path", f"{key}.pub").returncode, 0)
        payload = {"tool_name": "Read", "tool_input": {"file_path": f"{key}.pub"}}
        self.assertEqual(self.run_guard("hook", stdin=json.dumps(payload)).returncode, 0)

    def test_a_key_value_that_does_not_resolve_keeps_every_other_rule(self) -> None:
        """A link to itself (Path.resolve raises up to Python 3.12) and a NUL in the value (it raises everywhere):
        the guard answers as it did, never with a traceback, which a hook would take for a yes (review T-I)."""
        (self.home / ".ssh").mkdir(parents=True)
        self.key.symlink_to("wouf-a2a")
        for value in ("~/.ssh/wouf-a2a", "~/.ssh/a\x00b"):
            (self.team / "config.ini").write_text(
                f"[guard]\nsecret_dirs = {self.secrets}\n[federation]\nsigning_key = {value}\n", encoding="utf-8")
            for cmd, code in (("rm -rf ~", 2), ("git push --force origin main", 2), ("git status", 0),
                              (f"cat {self.secrets}/api.key", 2), ("ssh-add -l", 2)):
                with self.subTest(value=value, cmd=cmd):
                    result = self.run_guard("check-command", cmd)
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
            with self.subTest(value=value, path="docs/x.md"):
                self.assertEqual(self.run_guard("check-path", "docs/x.md").returncode, 0)
        (self.team / "config.ini").write_text("[federation]\nsigning_key = ~/.ssh/wouf-a2a\n", encoding="utf-8")
        self.assert_key_blocked(self.run_guard("check-command", "cat ~/.ssh/wouf-a2a"))

    def test_ssh_keygen_sign_after_a_line_continuation_is_blocked(self) -> None:
        self.set_key()
        self.assert_key_blocked(self.run_guard("check-command", "ssh-keygen -f k -n wouf-a2a \\\n  -Y sign file"))
        self.assertEqual(self.run_guard("check-command", "ssh-keygen -l -f k.pub\necho -Y sign").returncode, 0)

    def test_an_unparsable_config_keeps_the_ssh_key_rule(self) -> None:
        self.set_key()
        (self.team / "config.ini").write_text("[guard\nno section here\n", encoding="utf-8")
        for cmd in ("cat ~/.ssh/id_ed25519", "cat ~/.ssh/id_rsa"):
            with self.subTest(cmd=cmd):
                self.assert_blocked(self.run_guard("check-command", cmd))
        # the whole guard refuses then (lead mode counts as on); the rule itself, asked alone, still answers
        loader = importlib.machinery.SourceFileLoader("guard_under_test", str(GUARD))
        guard = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        env = {"AGENTS_PROJECT_DIR": str(self.project), "WOUF_TEAM_DIR": str(self.team), "HOME": str(self.home)}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "dont_write_bytecode", True):
            loader.exec_module(guard)
            self.assertEqual(guard.signing_keys(), [])
            self.assertEqual(guard.check_command("cat ~/.ssh/id_ed25519"), "reads secret material")
            self.assertEqual(guard.check_command("cat .env"), "reads secret material")

    # ------------------------------------------------------------------- brief T-35: dumps, reading tools, guard*
    def hook_payload(self, tool: str, **tool_input) -> str:
        return json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": str(self.project)})

    def read_payloads(self, path: str) -> list[tuple[str, str]]:
        """Read, Grep and Glob on one path."""
        return [("Read", self.hook_payload("Read", file_path=path)),
                ("Grep", self.hook_payload("Grep", pattern="KEY", path=path)),
                ("Glob", self.hook_payload("Glob", pattern="*", path=path))]

    def test_every_environment_dump_pipes_straight_into_cut_names_only(self) -> None:
        """Brief T-35 a): checked by exit code and refusal text only; nothing here runs a command."""
        for cmd, code in ENV_DUMP_TABLE:
            for kind, args, stdin in (("check-command", ("check-command", cmd), ""),
                                      ("hook", ("hook",), self.hook_payload("Bash", command=cmd))):
                with self.subTest(cmd=cmd, kind=kind):
                    result = self.run_guard(*args, stdin=stdin)
                    self.assertEqual(result.returncode, code, result.stderr)
                    if code:
                        self.assertIn("environment dump", result.stderr)

    def secret_read_paths(self) -> dict[str, list[str]]:
        """The refused shapes of brief T-35 b) other than the signing key, inside and outside the project."""
        environ = self.project / "docs" / "environ"
        environ.parent.mkdir(parents=True, exist_ok=True)
        environ.symlink_to("/proc/self/environ")
        return {
            "inside": ["vault/api.key", str(self.project / "vault"), ".ssh/id_ed25519", "app/.ssh/config", ".ssh",
                       ".env", "app/.env.local", str(self.project / ".env.production"), "docs/environ"],
            "outside": [str(self.secrets / "api.key"), str(self.secrets), str(self.home / ".ssh" / "id_ed25519"),
                        "~/.ssh/id_ed25519", "~/.ssh/known_hosts", "~/.ssh", str(self.home / "app" / ".env"),
                        str(self.home / ".env.local"), "/proc/self/environ", "/proc/1/environ"],
        }

    def test_reading_tools_refuse_secret_material_inside_and_outside_the_project(self) -> None:
        (self.team / "config.ini").write_text(
            f"[guard]\nsecret_dirs = {self.secrets} {self.project / 'vault'}\nwrite_roots = {self.memory}\n",
            encoding="utf-8")
        for where, paths in self.secret_read_paths().items():
            for path in paths:
                for tool, payload in self.read_payloads(path):
                    with self.subTest(where=where, path=path, tool=tool):
                        result = self.run_guard("hook", stdin=payload)
                        self.assert_blocked(result)
                        self.assertIn("reads secret material", result.stderr)
                        self.assertNotIn("write", result.stderr)

    def test_a_secret_dir_written_through_a_link_and_dotdot_is_refused_both_ways(self) -> None:
        # Codex T-35r13: abspath dropped link/.. before the link resolved, so the store where the shell finds it
        # (real/store) was readable. Both the path as written, resolved, and its normalised spelling are refused.
        (self.project / "real" / "sub").mkdir(parents=True)
        (self.project / "real" / "store").mkdir()
        (self.project / "real" / "store" / "notes").write_text("x\n", encoding="utf-8")
        (self.project / "store").mkdir()
        (self.project / "store" / "notes").write_text("x\n", encoding="utf-8")
        (self.project / "link").symlink_to(self.project / "real" / "sub")
        for mode in ("off", "on"):
            (self.team / "config.ini").write_text(
                f"[guard]\nlead_mode = {mode}\nsecret_dirs = {self.project}/link/../store\n"
                f"write_roots = {self.memory}\n", encoding="utf-8")
            for path in (str(self.project / "real" / "store" / "notes"), str(self.project / "store" / "notes"),
                         "real/store/notes", "store/notes"):
                for tool, payload in self.read_payloads(path):
                    with self.subTest(mode=mode, path=path, tool=tool):
                        result = self.run_guard("hook", stdin=payload)
                        self.assert_blocked(result)
                        self.assertIn("reads secret material", result.stderr)
            for tool, payload in self.read_payloads(str(self.project / "real" / "sub")):
                with self.subTest(mode=mode, path="real/sub", tool=tool):
                    self.assertEqual(self.run_guard("hook", stdin=payload).returncode, 0)

    def test_reading_tools_refuse_the_signing_key_inside_and_outside_the_project(self) -> None:
        for key in (self.project / "keys" / "team-key", Path(self.tmp.name) / "keys" / "team-key"):
            (self.team / "config.ini").write_text(f"[guard]\nsecret_dirs = {self.secrets}\n", encoding="utf-8")
            self.set_key(key=key, value=str(key))
            for tool, payload in self.read_payloads(str(key)):
                with self.subTest(key=str(key), tool=tool):
                    self.assert_key_blocked(self.run_guard("hook", stdin=payload))
            for tool, payload in self.read_payloads(f"{key}.pub"):
                with self.subTest(key=f"{key}.pub", tool=tool):
                    self.assertEqual(self.run_guard("hook", stdin=payload).returncode, 0)

    def test_reading_tools_read_any_other_path(self) -> None:
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "notes.txt").write_text("x\n", encoding="utf-8")
        for path in ("/usr/share/doc/x", str(outside / "notes.txt"), str(outside), "README.md", "../outside/notes.txt",
                     "~/.ssh/id_ed25519.pub", str(self.home / ".ssh" / "wouf-a2a.pub"), ".env.example",
                     str(self.home / "app" / ".env.sample"), "~/.envrc", "docs/env.md", "/proc/self/status"):
            for tool, payload in self.read_payloads(path):
                with self.subTest(path=path, tool=tool):
                    result = self.run_guard("hook", stdin=payload)
                    self.assertEqual(result.returncode, 0, result.stderr)

    def test_writing_tools_outside_the_project_stay_refused(self) -> None:
        for path in ("/usr/share/doc/x", str(Path(self.tmp.name) / "outside" / "notes.txt"), "../outside.txt"):
            for tool, payload in (("Write", self.hook_payload("Write", file_path=path, content="x")),
                                  ("Edit", self.hook_payload("Edit", file_path=path, old_string="a", new_string="b"))):
                with self.subTest(path=path, tool=tool):
                    result = self.run_guard("hook", stdin=payload)
                    self.assert_blocked(result)
                    self.assertIn("write outside the project", result.stderr)

    def test_every_guard_file_is_refused_as_a_write_target(self) -> None:
        for path in (".agents/bin/guardlib_lead.py", ".agents/bin/guard", ".agents/bin/guard-extra",
                     str(GUARD.parent / "guardlib_lead.py"), str(GUARD.parent / "guard_new.py"), str(GUARD)):
            for kind, args, stdin in (
                    ("check-path", ("check-path", path), ""),
                    ("Write", ("hook",), self.hook_payload("Write", file_path=path, content="x")),
                    ("Edit", ("hook",), self.hook_payload("Edit", file_path=path, old_string="a", new_string="b"))):
                with self.subTest(path=path, kind=kind):
                    result = self.run_guard(*args, stdin=stdin)
                    self.assert_blocked(result)
                    self.assertIn("the guard and its rules", result.stderr)
        self.assertEqual(self.run_guard("check-path", ".agents/bin/team").returncode, 0)
        self.assertEqual(self.run_guard("check-path", ".agents/guard.md").returncode, 0)



class SigningKeyDocsTest(unittest.TestCase):
    """The docs say who can reach the signing key, in one sentence each, and promise no more (REL022 T-I)."""

    def test_three_docs_say_who_reaches_the_key(self) -> None:
        for name in ("docs/FEDERATION.md", "docs/guide/safety.md", "docs/guide/limits.md"):
            text = " ".join((ROOT / name).read_text(encoding="utf-8").split())
            with self.subTest(doc=name):
                sentence = next((part for part in text.split(". ") if "signing socket" in part), "")
                for phrase in ("No sandbox (container, `bwrap`) receives the signing key or a signing socket",
                               "the lead process signs",
                               "in `host` mode a bot runs as your own user and can read the key file"):
                    self.assertIn(phrase, sentence)
                self.assertIn("a string tripwire, not a boundary", text)
                self.assertNotIn("out of reach", text.lower())

    def test_setup_names_where_the_key_lies(self) -> None:
        setup = (ROOT / ".agents" / "skills" / "setup.md").read_text(encoding="utf-8")
        step = next(line for line in setup.splitlines() if "signing_key = ~/.ssh/wouf-a2a" in line)
        self.assertIn("outside the project with mode 600", step)
        self.assertEqual(len(re.findall(r"^## ", setup, re.M)), 6)


if __name__ == "__main__":
    unittest.main()
