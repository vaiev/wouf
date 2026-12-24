"""team doctor with [egress] keys = proxy, step 6 of docs/plans/KEY-PROXY.md: for each runner a bot uses, whether
its runs would be served by the key proxy or refused, and why; the key proxy's file, checked like the egress proxy's;
nothing at all with the switch off. Doctor runs in bwrap mode against fake bwrap and systemd-run programs, the
secret store is a stand-in holding dummies, and no output is ever printed: a hidden value is checked by value."""

from __future__ import annotations

import configparser
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents" / "bin"))
from teamlib import bwrap, core, status  # noqa: E402,F401 (bwrap plugs into run.BOX)

# Dummy stand-ins for stored values: no key shape.
DUMMIES = {"ANTHROPIC_API_KEY": "dummy-doctor-anthropic-3317", "OPENAI_API_KEY": "dummy-doctor-openai-9021",
           "CLAUDE_CODE_OAUTH_TOKEN": "dummy-doctor-oauth-6650", "OTHER_API_KEY": "dummy-doctor-other-1184"}
REFUSED = "; its runs are refused while [egress] keys = proxy"
RUNNERS = {"runner.claude": {"command": "claude -p {prompt}", "auth": "CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY"},
           "runner.codex": {"command": "codex exec {prompt}", "auth": "OPENAI_API_KEY"},
           "runner.other": {"command": "othercli {prompt}", "auth": "OTHER_API_KEY"},
           "runner.sub": {"command": "claude -p {prompt}", "auth": "login"}}


def setUpModule() -> None:
    isolate_wouf_env()


class DoctorKeyProxyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, body in (("bwrap", 'if [ "$1" = --version ]; then echo "bubblewrap 0.8.0"; exit; fi\nexit 0'),
                           ("systemd-run", "exit 0")):
            (bin_dir / name).write_text("#!/bin/sh\n" + body + "\n")
            (bin_dir / name).chmod(0o755)
        env = patch.dict(os.environ, {"HOME": str(self.root), "WOUF_TEAM_DIR": str(self.root),
                                      "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", "")})
        env.start()
        self.addCleanup(env.stop)
        saved = core.PROJECT
        core.PROJECT = self.root
        self.addCleanup(setattr, core, "PROJECT", saved)
        (self.root / "tools").mkdir()
        (self.root / "tools" / "key_proxy.py").write_text("# key proxy stand-in\n")
        (self.root / "tools" / "egress_proxy.py").write_text("# egress proxy stand-in\n")
        self.store = dict(DUMMIES)

    def ini(self, egress: dict, mode: str = "bwrap", **runners) -> configparser.ConfigParser:
        ini = configparser.ConfigParser(interpolation=None)
        ini.read_dict({"environment": {"mode": mode, "network": "egress"}, "team": {"runner": "claude"},
                       "egress": {"proxy": "tools/egress_proxy.py", **egress}, **RUNNERS, **runners})
        return ini

    def doctor(self, ini, bots=("claude",)) -> tuple[int, str, str]:
        """(exit code, stdout, stderr) of cmd_doctor; never printed."""
        out, err = io.StringIO(), io.StringIO()
        decls = [{"id": f"bot-{runner}", "runner": runner} for runner in bots]
        fake_store = lambda names: {n: self.store[n] for n in names if n in self.store}  # noqa: E731
        with patch.object(status, "active_bots", return_value=decls), patch.object(status, "stored", fake_store), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = status.cmd_doctor(ini)
        return code, out.getvalue(), err.getvalue()

    def assertLine(self, line: str, text: str) -> None:
        self.assertTrue(line in text.splitlines(), line)  # the output itself is never shown

    def assertNoValue(self, *texts: str) -> None:
        for name, value in DUMMIES.items():
            self.assertFalse(any(value in text for text in texts), f"the stored value of {name} is in the output")

    def test_doctor_names_a_runner_without_a_route_as_an_item_to_fix(self):
        on = {"keys": "proxy", "key_proxy": "tools/key_proxy.py"}
        code, out, err = self.doctor(self.ini(on), bots=("other", "codex", "sub"))
        self.assertEqual(code, 1)
        self.assertLine(f"fix  other: no key route{REFUSED}", out)
        self.assertLine("ok   codex: key proxy (route /openai to api.openai.com:443)", out)
        self.assertLine(f"fix  sub: signs in with auth = login; the key proxy holds API keys only{REFUSED}", out)
        self.assertLine("ok   key proxy: tools/key_proxy.py (your copy; the pack has none)", out)
        self.assertTrue(out.splitlines()[-1].endswith("item(s) to fix"))
        self.assertNoValue(out, err)
        # A route of its own serves it; a refusal inside keyroute (a bad key_route) is an item, not the end of doctor.
        routed = {"auth": "OTHER_API_KEY", "command": "othercli {prompt}",
                  "key_route": "prefix=/gw host=api.example.com header=x-api-key key=OTHER_API_KEY dummy=OTHER_API_KEY "
                               "paths=/v1/a"}
        code, out, err = self.doctor(self.ini(on, **{"runner.other": routed}), bots=("other",))
        self.assertLine("ok   other: key proxy (route /gw to api.example.com:443)", out)
        broken = dict(routed, key_route="prefix=gw")
        code, out, err = self.doctor(self.ini(on, **{"runner.other": broken}), bots=("other", "codex"))
        lines = [line for line in out.splitlines() if line.startswith("fix  other: ")]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].endswith(REFUSED) and "key_route" in lines[0], "names the refusal of its route")
        self.assertLine("ok   codex: key proxy (route /openai to api.openai.com:443)", out)
        self.assertTrue(out.splitlines()[-1].endswith("item(s) to fix"))
        # mode = container: an item to fix for each runner until step 11, and doctor goes on.
        with patch.object(status, "image_runners", return_value=({"codex"}, [])), \
                patch.object(status.shutil, "which", return_value=None):
            code, out, err = self.doctor(self.ini(on, mode="container"), bots=("codex",))
        lines = [line for line in out.splitlines() if line.startswith("fix  codex: ")]
        self.assertEqual(len(lines), 1)
        self.assertTrue("mode = container" in lines[0] and "step 11" in lines[0] and lines[0].endswith(REFUSED))
        self.assertNoValue(out, err)

    def test_doctor_names_the_end_of_a_route_to_a_private_pair(self):
        # T-71: a route to a model gateway on the team's own network, a host:port pair [egress] private names too.
        gateway = ".".join(map(str, (10, 20, 30, 40))) + ":8443"  # built: tests/test_pack.py scans for literals
        routed = {"auth": "OTHER_API_KEY", "command": "othercli {prompt}",
                  "key_route": f"prefix=/gw host={gateway} header=authorization key=OTHER_API_KEY "
                               "dummy=OTHER_API_KEY paths=/v1/a"}
        on = {"keys": "proxy", "key_proxy": "tools/key_proxy.py", "private": gateway}
        code, out, err = self.doctor(self.ini(on, **{"runner.other": routed}), bots=("other", "codex"))
        self.assertLine(f"ok   other: key proxy (route /gw to {gateway}, private)", out)
        self.assertLine("ok   codex: key proxy (route /openai to api.openai.com:443)", out)
        self.assertNoValue(out, err)
        # The pair not written in [egress] private: an item to fix, with the line to add.
        code, out, err = self.doctor(self.ini(dict(on, private=""), **{"runner.other": routed}), bots=("other",))
        self.assertEqual(code, 1)
        lines = [line for line in out.splitlines() if line.startswith("fix  other: ")]
        self.assertEqual(len(lines), 1)
        self.assertTrue(f"private = {gateway}" in lines[0] and lines[0].endswith(REFUSED), lines)
        self.assertNoValue(out, err)

    def test_doctor_names_a_claude_with_only_a_token(self):
        on = {"keys": "proxy", "key_proxy": "tools/key_proxy.py"}
        del self.store["ANTHROPIC_API_KEY"]
        code, out, err = self.doctor(self.ini(on), bots=("claude",))
        self.assertEqual(code, 1)
        self.assertLine("fix  claude: has only CLAUDE_CODE_OAUTH_TOKEN stored, not ANTHROPIC_API_KEY, the API key of "
                        f"its route{REFUSED}", out)
        self.assertNoValue(out, err)
        # Both stored: the API key through the proxy, the token stays out (decision 6).
        self.store["ANTHROPIC_API_KEY"] = DUMMIES["ANTHROPIC_API_KEY"]
        code, out, err = self.doctor(self.ini(on), bots=("claude",))
        self.assertLine("ok   claude: key proxy (route /anthropic to api.anthropic.com:443)", out)
        self.assertFalse(any(line.startswith("fix  claude:") for line in out.splitlines()))
        self.assertNoValue(out, err)

    def test_doctor_checks_key_proxy_like_the_egress_proxy(self):
        elsewhere = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: (elsewhere / "key_proxy.py").unlink(missing_ok=True) or elsewhere.rmdir())
        (elsewhere / "key_proxy.py").write_text("# outside the project\n")
        (self.root / "tools" / "linked.py").symlink_to(elsewhere / "key_proxy.py")
        (self.root / "tools" / "folder.py").mkdir()
        fix = ("leave [egress] key_proxy empty for the pack's own .agents/tools/key_proxy.py (team update restores "
               "it), or name a regular file in this project (no link or .. is followed)")
        # This project has no pack: an empty name finds no file, and the team's own copy is said as one.
        for name in ("", "tools/linked.py", "tools/folder.py", "tools/missing.py", "../key_proxy.py",
                     "tools/../tools/key_proxy.py", str(elsewhere / "key_proxy.py")):
            with self.subTest(name=name):
                code, out, _ = self.doctor(self.ini({"keys": "proxy", "key_proxy": name}), bots=("codex",))
                self.assertEqual(code, 1)
                self.assertLine(f"fix  key proxy: {name or 'the pack' + chr(39) + 's'}", out)
                self.assertTrue(fix in out)
                self.assertFalse(any(line.startswith("ok   key proxy") for line in out.splitlines()))
        for name in ("tools/key_proxy.py", str(self.root / "tools" / "key_proxy.py")):
            with self.subTest(name=name):
                code, out, _ = self.doctor(self.ini({"keys": "proxy", "key_proxy": name}), bots=("codex",))
                self.assertLine(f"ok   key proxy: {name} (your copy; the pack has none)", out)
        (self.root / ".agents" / "tools").mkdir(parents=True)
        (self.root / ".agents" / "tools" / "key_proxy.py").write_text("# the pack's key proxy stand-in\n")
        code, out, _ = self.doctor(self.ini({"keys": "proxy", "key_proxy": ""}), bots=("codex",))
        self.assertLine("ok   key proxy: the pack's", out)

    def test_doctor_is_silent_on_keys_with_the_switch_off(self):
        # The project main sees: no keys, key_proxy or key_route at all. Every switch-off spelling, with the key
        # proxy's settings left in (a broken route and file included), prints that output byte for byte.
        plain = self.doctor(self.ini({}), bots=("claude", "codex", "other", "sub"))
        broken = {"key_route": "prefix=gw", "auth": "OTHER_API_KEY", "command": "othercli {prompt}"}
        for egress in ({"keys": ""}, {"keys": "bot"}, {"key_proxy": "tools/key_proxy.py"},
                       {"keys": "bot", "key_proxy": ""}, {"keys": "", "key_proxy": "tools/linked.py"}):
            with self.subTest(egress=egress):
                self.assertTrue(self.doctor(self.ini(egress), bots=("claude", "codex", "other", "sub")) == plain)
                self.assertTrue(self.doctor(self.ini(egress, **{"runner.other": broken}),
                                            bots=("claude", "codex", "other", "sub")) == plain)
        self.assertFalse("key proxy" in plain[1] or "key route" in plain[1] or "keys = proxy" in plain[1])


if __name__ == "__main__":
    unittest.main()
