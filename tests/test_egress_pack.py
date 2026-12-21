"""The egress proxy and the key proxy ship in the pack (T-60): `.agents/tools/egress_proxy.py` and `key_proxy.py`.
With `[egress] proxy` (or `key_proxy`) empty, every reader takes the pack's file, by the unchanged rule of
core.egress_proxy_text (below the project, no link, no ..); a name written in the config still wins, and a refused
name is never replaced by the pack's file. `team doctor` says in one line which file is used. No bubblewrap needed."""

from __future__ import annotations

import configparser
import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents" / "bin"))
from teamlib import bwrap, core, flow, keyroute, status  # noqa: E402

PACKS, OWN = "# the pack's proxy stand-in\n", "# the team's own copy\n"


def ini_of(egress: dict, **sections) -> configparser.ConfigParser:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read_dict({"egress": egress, **sections})
    return ini


class ShippedFilesTest(unittest.TestCase):
    def test_the_pack_holds_the_two_programs_and_no_test(self) -> None:
        tools = ROOT / ".agents" / "tools"
        tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--", ".agents/tools"], capture_output=True,
                                 text=True, check=True).stdout.split()
        self.assertEqual(sorted(tracked), [".agents/tools/egress_proxy.py", ".agents/tools/key_proxy.py"])
        for name in ("egress_proxy.py", "key_proxy.py"):
            self.assertTrue((tools / name).is_file() and not (tools / name).is_symlink(), name)

    def test_the_catalog_keeps_a_readme_that_points_to_the_pack(self) -> None:
        tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--", "catalog/tools/egress-proxy"],
                                 capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(tracked, ["catalog/tools/egress-proxy/README.md"])
        readme = (ROOT / "catalog/tools/egress-proxy/README.md").read_text(encoding="utf-8")
        for words in ("`.agents/tools/egress_proxy.py`", "`.agents/tools/key_proxy.py`", "`tests/test_egress_proxy.py`",
                      "`tests/test_key_proxy.py`"):
            self.assertIn(words, readme)
        self.assertNotIn("discover -s catalog/tools/egress-proxy", readme)

    def test_the_shipped_config_sets_neither_name_and_says_what_empty_means(self) -> None:
        text = (ROOT / ".agents/team/config.ini").read_text(encoding="utf-8")
        ini = configparser.ConfigParser(interpolation=None)
        ini.read_string(text)
        self.assertEqual((core.get(ini, "egress", "proxy"), core.get(ini, "egress", "key_proxy")), ("", ""))
        for words in ("proxy = <path>: empty, the pack's own .agents/tools/egress_proxy.py",
                      "key_proxy = <path>: empty, the pack's own .agents/tools/key_proxy.py"):
            self.assertIn(words, " ".join(line.lstrip("# ") for line in text.splitlines()))


class Project(unittest.TestCase):
    """A project folder with the pack's two programs and a copy of each the team made itself."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        (self.root / ".agents" / "tools").mkdir(parents=True)
        (self.root / "tools").mkdir()
        for name in ("egress_proxy.py", "key_proxy.py"):
            (self.root / ".agents" / "tools" / name).write_text(PACKS + f"# {name}\n")
            (self.root / "tools" / name).write_text(OWN + f"# {name}\n")
        saved = core.PROJECT
        core.PROJECT = self.root
        self.addCleanup(setattr, core, "PROJECT", saved)
        self.pack = self.root / ".agents" / "tools"


class FallbackTest(Project):
    def test_an_empty_name_is_the_packs_file(self) -> None:
        for egress in ({}, {"proxy": "", "key_proxy": ""}, {"proxy": "  "}):
            with self.subTest(egress=egress):
                ini = ini_of(egress)
                self.assertEqual(core.egress_proxy_file(ini), self.pack / "egress_proxy.py")
                self.assertEqual(core.key_proxy_file(ini), self.pack / "key_proxy.py")
                self.assertEqual(core.egress_proxy_text(core.egress_proxy_name(ini)), PACKS + "# egress_proxy.py\n")
                self.assertEqual(core.egress_proxy_text(core.egress_proxy_name(ini, "key_proxy")),
                                 PACKS + "# key_proxy.py\n")

    def test_a_name_in_the_config_wins(self) -> None:
        ini = ini_of({"proxy": "tools/egress_proxy.py", "key_proxy": "tools/key_proxy.py"})
        self.assertEqual(core.egress_proxy_file(ini), self.root / "tools" / "egress_proxy.py")
        self.assertEqual(core.key_proxy_file(ini), self.root / "tools" / "key_proxy.py")
        self.assertEqual(core.egress_proxy_text(core.egress_proxy_name(ini)), OWN + "# egress_proxy.py\n")

    def test_a_refused_name_is_never_replaced_by_the_packs_file(self) -> None:
        outside = self.root.parent / "outside.py"
        outside.write_text("# outside\n")
        (self.root / "tools" / "linked.py").symlink_to(outside)
        for name in ("tools/missing.py", "tools/linked.py", "../outside.py", str(outside), "tools"):
            with self.subTest(name=name):
                ini = ini_of({"proxy": name, "key_proxy": name})
                self.assertIsNone(core.egress_proxy_file(ini))
                self.assertIsNone(core.key_proxy_file(ini))
                self.assertIsNone(core.egress_proxy_text(core.egress_proxy_name(ini)))

    def test_the_packs_file_is_read_by_the_same_rule(self) -> None:
        # A link where the pack's file should be, or at its folder: refused like any other name, never followed.
        elsewhere = self.root.parent / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "egress_proxy.py").write_text("# not the pack's\n")
        (self.pack / "egress_proxy.py").unlink()
        (self.pack / "egress_proxy.py").symlink_to(elsewhere / "egress_proxy.py")
        self.assertIsNone(core.egress_proxy_file(ini_of({})))
        self.assertIsNone(core.egress_proxy_text(core.egress_proxy_name(ini_of({}))))
        (self.pack / "egress_proxy.py").unlink()
        self.assertIsNone(core.egress_proxy_file(ini_of({})), "a pack without the file: no proxy")
        self.pack.rename(self.root / ".agents" / "kept")
        self.pack.symlink_to(elsewhere)
        self.assertIsNone(core.egress_proxy_file(ini_of({})))
        self.assertIsNone(core.egress_proxy_text(core.egress_proxy_name(ini_of({}))))


class ReadersTest(Project):
    """The login, the prefix build, a run's check and the key route take the pack's file with an empty name."""

    def test_a_login_and_a_build_stage_the_packs_program(self) -> None:
        ini = ini_of({"needs.fake": "api.example.com"}, **{"runner.fake": {"command": "fake {prompt}"}})
        stage, built = self.root.parent / "stage", self.root.parent / "built"
        for folder in (stage, built):
            (folder / "ctl").mkdir(parents=True)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            login = bwrap.login_proxy(ini, "bot-a", "fake", stage)
        self.assertIsNotNone(login, err.getvalue())
        self.assertEqual((stage / "ctl" / "egress_proxy.py").read_text(), PACKS + "# egress_proxy.py\n")
        with contextlib.redirect_stderr(err):
            build = bwrap.build_proxy(ini, [], built)
        self.assertIsNotNone(build, err.getvalue())
        self.assertEqual((built / "ctl" / "egress_proxy.py").read_text(), PACKS + "# egress_proxy.py\n")

    def test_a_login_and_a_build_never_take_the_packs_file_for_a_refused_name(self) -> None:
        ini = ini_of({"proxy": "tools/missing.py", "needs.fake": "api.example.com"},
                     **{"runner.fake": {"command": "fake {prompt}"}})
        stage = self.root.parent / "stage"
        (stage / "ctl").mkdir(parents=True)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIsNone(bwrap.login_proxy(ini, "bot-a", "fake", stage))
            self.assertIsNone(bwrap.build_proxy(ini, [], stage))
        self.assertFalse((stage / "ctl" / "egress_proxy.py").exists())
        self.assertIn("[egress] proxy tools/missing.py is not a regular file in this project", err.getvalue())

    def test_without_the_packs_file_a_login_says_where_it_looked(self) -> None:
        (self.pack / "egress_proxy.py").unlink()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIsNone(bwrap.login_proxy(ini_of({}), "bot-a", "fake", self.root.parent / "stage"))
        self.assertIn("the pack's .agents/tools/egress_proxy.py is not a regular file in this project", err.getvalue())
        self.assertIn("the login of bot-a has no network", err.getvalue())

    def test_a_runs_check_names_the_packs_file_as_its_source(self) -> None:
        ini = ini_of({"allow": "pypi.org", "needs.fake": "api.example.com"},
                     environment={"mode": "bwrap", "network": "egress"},
                     **{"runner.fake": {"command": "fake {prompt}"}})
        o, decl = {"--egress": "", "--brief": None, "task": "T-1"}, {"id": "worker"}
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            found = flow.prepare_egress(ini, o, decl, "bwrap", "fake")
        self.assertEqual(found["source"], str(self.pack / "egress_proxy.py"))
        self.assertEqual(found["allow"], ["pypi.org", "api.example.com"])
        (self.pack / "egress_proxy.py").unlink()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            flow.prepare_egress(ini, o, decl, "bwrap", "fake")
        self.assertIn("the pack's .agents/tools/egress_proxy.py is not a regular file in this project",
                      err.getvalue())

    def test_the_key_route_refusal_names_the_packs_file(self) -> None:
        (self.pack / "key_proxy.py").unlink()
        self.assertIsNone(core.key_proxy_file(ini_of({})))
        self.assertEqual(keyroute.proxy_said(ini_of({})), "the pack's .agents/tools/key_proxy.py")
        self.assertEqual(keyroute.proxy_said(ini_of({"key_proxy": "tools/x.py"})), "[egress] key_proxy 'tools/x.py'")


class DoctorLineTest(Project):
    def line(self, egress: dict, key: str = "proxy") -> tuple[bool, str]:
        return status.proxy_line(ini_of(egress), key)

    def test_the_packs_file(self) -> None:
        self.assertEqual(self.line({}), (True, "egress proxy: the pack's"))
        self.assertEqual(self.line({}, "key_proxy"), (True, "key proxy: the pack's"))

    def test_a_copy_that_differs_and_one_that_does_not(self) -> None:
        own = {"proxy": "tools/egress_proxy.py", "key_proxy": "tools/key_proxy.py"}
        self.assertEqual(self.line(own), (True, "egress proxy: tools/egress_proxy.py (your copy; it differs from "
                                                "the pack's, and a copy never updates itself)"))
        self.assertEqual(self.line(own, "key_proxy"), (True, "key proxy: tools/key_proxy.py (your copy; it differs "
                                                             "from the pack's, and a copy never updates itself)"))
        for name in ("egress_proxy.py", "key_proxy.py"):
            (self.root / "tools" / name).write_text((self.pack / name).read_text())
        self.assertEqual(self.line(own), (True, "egress proxy: tools/egress_proxy.py (your copy, the same as the "
                                                "pack's)"))

    def test_a_refused_name_and_a_missing_pack_file_are_items_to_fix(self) -> None:
        self.assertEqual(self.line({"proxy": "tools/missing.py"}), (False, "egress proxy: tools/missing.py"))
        (self.pack / "egress_proxy.py").unlink()
        self.assertEqual(self.line({}), (False, "egress proxy: the pack's"))
        self.assertEqual(self.line({"proxy": "tools/egress_proxy.py"}),
                         (True, "egress proxy: tools/egress_proxy.py (your copy; the pack has none)"))

    def test_container_mode_with_egress_says_the_line_and_other_networks_do_not(self) -> None:
        said = []
        status.container_proxy_doctor(ini_of({}, environment={"mode": "container", "network": "egress"}),
                                      lambda ok, what, fix="": said.append((ok, what)))
        self.assertEqual(said, [(True, "egress proxy: the pack's")])
        for network in ("bridge", "none"):
            said.clear()
            status.container_proxy_doctor(ini_of({}, environment={"mode": "container", "network": network}),
                                          lambda ok, what, fix="": said.append((ok, what)))
            self.assertEqual(said, [], network)

    def test_a_name_with_control_characters_is_shown_made_visible(self) -> None:
        ok, line = self.line({"proxy": "tools/\x1b[31mx.py"})
        self.assertFalse(ok)
        self.assertNotIn("\x1b", line)


if __name__ == "__main__":
    unittest.main()
