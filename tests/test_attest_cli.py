"""`team attest make|resign|export|need|verify` (REL022 T-A): the documented name of `team receipt ...` and of
`team verify`. The old names stay aliases on one handler, so every action gives the same exit code, output, stored
file, note and events under both names; the printed text says "attestation"; no stored byte, identifier or exit code
changes. The records are the fixtures of test_receipt_build, test_receipt_store and test_verify."""

from __future__ import annotations

import ast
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

import test_receipt_build
from test_receipt import keypair
from test_receipt_build import TASK
from test_receipt_store import FIRST, LATER, NOTES, Store

from teamlib import attest, demo, intoto, receipt, verify  # noqa: E402
from support import isolate_wouf_env  # noqa: E402
from tests import test_verify  # noqa: E402

TEAM = Path(__file__).resolve().parents[1] / ".agents" / "bin" / "team"
ACTIONS = ("make", "resign", "countersign", "export", "need", "verify")
# How each action is called under the documented name and under the name of before 0.2.2.
NEW = {action: ["attest", action] for action in ACTIONS}
OLD = {**{action: ["receipt", action] for action in ACTIONS}, "verify": ["verify"]}
# The only places where a string of the four modules may still say "receipt": stored identifiers, never wording.
KEPT = ("https://wouf.dev/receipt/v1", "https://wouf.dev/receipt/v2", "team/receipts", "wouf-receipts",
        "receipt.signed", "receipt.resigned", "teamlib.receipt", "wouf-receipt-v2-human", "receipt.countersigned")
WHOLE = ("receipt", "receipts")  # the module name and the dict key; the folder of team/receipts as a path part
DATES = {"GIT_AUTHOR_DATE": "2026-11-07T09:00:00Z", "GIT_COMMITTER_DATE": "2026-11-07T09:00:00Z"}


def setUpModule() -> None:
    isolate_wouf_env(secret_store=True)


def team_cli(*args: str, team: Path, cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("WOUF_") or k == "WOUF_SECRET_DIR"}
    return subprocess.run([sys.executable, str(TEAM), *args], capture_output=True, text=True, timeout=120,
                          env={**env, "WOUF_TEAM_DIR": str(team)}, cwd=cwd)


def alias_lines(text: str) -> list:
    return [line for line in text.splitlines() if "team receipt" in line or "team verify" in line]


class RegistryTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.team = Path(tmp.name) / "team"
        self.team.mkdir()
        (self.team / "config.ini").write_text("[team]\nname = test\n")

    def test_attest_and_receipt_are_one_handler_and_verify_keeps_its_own_name(self) -> None:
        self.assertEqual(set(attest.COMMANDS), {"attest", "receipt"})
        self.assertIs(attest.COMMANDS["attest"], attest.COMMANDS["receipt"])
        self.assertIs(attest.COMMANDS["attest"], attest.do_receipt)
        self.assertEqual(verify.COMMANDS, {"verify": verify.do_verify})
        self.assertFalse(hasattr(intoto, "COMMANDS"))

    def test_the_registry_loads_without_a_clash(self) -> None:
        done = team_cli("help", team=self.team)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertNotIn("clashes", done.stdout)

    def test_help_lists_six_attest_lines_and_the_old_names_in_one_alias_line(self) -> None:
        lines = team_cli("help", team=self.team).stdout.splitlines()
        listed = [line.split()[2] for line in lines if line.startswith("  team attest ")]
        self.assertEqual(sorted(listed), sorted(ACTIONS))
        old = alias_lines("\n".join(lines))
        self.assertEqual(len(old), 1, old)
        self.assertIn("team receipt", old[0])
        self.assertIn("team verify", old[0])
        self.assertIn("alias", old[0])
        self.assertEqual(alias_lines(attest.USAGE), old)
        self.assertFalse([line for line in lines if line.startswith("usage: team receipt")])

    def test_an_unknown_action_gets_the_usage_of_the_documented_name(self) -> None:
        for name in ("attest", "receipt"):
            for args in ((), ("nope",), ("VERIFY", "x")):
                with self.subTest(name=name, args=args):
                    done = team_cli(name, *args, team=self.team)
                    self.assertEqual((done.returncode, done.stdout), (2, ""))
                    self.assertEqual(len(done.stderr.splitlines()), 1)
                    for action in ACTIONS:
                        self.assertIn(f"team attest {action} ", done.stderr)
                    self.assertNotIn("receipt", done.stderr)


class WordingTest(unittest.TestCase):
    """No string of the four modules, docstrings aside, says "receipt" outside the identifiers that stay."""

    def strings(self, module) -> list:
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        docs = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    docs.add(id(first.value))
        return [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                and isinstance(node.value, str) and id(node) not in docs]

    def test_only_kept_identifiers_and_the_alias_line_say_receipt(self) -> None:
        alias = alias_lines(attest.USAGE)
        self.assertEqual(len(alias), 1)
        for module in (attest, verify, intoto, demo):
            for text in self.strings(module):
                if text in WHOLE:
                    continue
                rest = text.replace(alias[0], "")
                for kept in KEPT:
                    rest = rest.replace(kept, "")
                with self.subTest(module=module.__name__, text=text[:60]):
                    self.assertNotIn("receipt", rest.lower())

    def test_the_usage_texts_name_the_documented_commands(self) -> None:
        self.assertEqual(intoto.USAGE, "usage: team attest export SHA --in-toto [--repo PATH]")
        self.assertTrue(verify.USAGE.startswith("  team attest verify TARGET "))
        self.assertIn("verify an attestation offline", verify.USAGE)
        self.assertTrue(verify.LIMITS.startswith("An attestation records what the team signed; "))


class BothNames(Store):
    """The store fixture with the same commits and key in every folder, so two fixtures give the same bytes."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.shared_key = keypair(Path(tmp.name) / "keys" / "attest")

    def setUp(self) -> None:
        patcher = mock.patch.dict(test_receipt_build.GIT_ENV, DATES)
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()
        self.key = self.shared_key
        self.use_key(self.key)

    def call(self, argv: list, at: str = FIRST) -> tuple:
        """(exit code, stdout, stderr) of `team ARGV`, through the handler the registry holds for its first word."""
        handler = {**attest.COMMANDS, **verify.COMMANDS}[argv[0]]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(attest, "config", return_value=self.ini), \
                mock.patch.object(attest, "stamp", return_value=at):
            try:
                code = handler(argv[1:])
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def stored(self) -> tuple:
        return self.file.read_bytes() if self.file.exists() else None, self.note(), self.receipt_events()

    def script(self, names: dict) -> dict:
        """Every action once, and its refusals, under one set of names; what each printed and what is stored."""
        make = [*names["make"], TASK, "--reviewed", self.reviewed, "--landed", self.landed, "--repo-name", "wouf",
                "--pr", "7"]
        check = [*names["verify"], self.landed, "--repo", str(self.repo), "--signers", str(self.signers(self.key))]
        seen = {"need": self.call([*names["need"], TASK]),
                "need refused": self.call([*names["need"], "T-404"]),
                "dry run": self.call([*make, "--dry-run"]),
                "make refused": self.call([*names["make"], TASK, "--reviewed", self.base, "--landed", self.landed]),
                "make usage": self.call([*names["make"], TASK]),
                "nothing stored yet": self.stored(),
                "export refused": self.call([*names["export"], self.landed, "--in-toto"]),
                "verify nothing": self.call(check),
                "make": self.call(make),
                "after make": self.stored(),
                "make again": self.call(make, at=LATER),
                "export": self.call([*names["export"], self.landed, "--in-toto"]),
                "export usage": self.call([*names["export"], self.landed]),
                "verify": self.call(check),
                "verify by pr": self.call([*names["verify"], "pr:7", *check[len(names["verify"]) + 1:]]),
                "verify usage": self.call(names["verify"]),
                "resign": self.call([*names["resign"], self.landed], at=LATER),
                "after resign": self.stored(),
                "resign refused": self.call([*names["resign"], "0" * 40]),
                "resign usage": self.call(names["resign"]),
                "verify resigned": self.call(check)}
        return seen


@unittest.skipUnless(shutil.which("git"), "needs git")
class EqualUnderBothNamesTest(BothNames):
    def test_every_action_gives_the_same_under_both_names(self) -> None:
        new = self.script(NEW)
        twin = type(self)("script")  # a second fixture: the same commits and key in another folder
        twin.setUp()
        try:
            self.assertEqual((twin.landed, twin.reviewed), (self.landed, self.reviewed))
            old = twin.script(OLD)
        finally:
            twin.doCleanups()
        for step in new:
            with self.subTest(step=step):
                self.assertEqual(new[step], old[step])
        landed = self.landed
        self.assertEqual(new["need"], (0, "reviews 2\n", ""))
        self.assertEqual(new["need refused"][:2], (1, ""))
        self.assertTrue(new["need refused"][2].startswith("team: attestation T-404: "), new["need refused"][2])
        self.assertEqual(new["dry run"][0], 0)
        self.assertEqual(new["make refused"][:2], (1, ""))
        self.assertTrue(new["make refused"][2].startswith(f"team: attestation {TASK}: refused: "))
        self.assertEqual(len(new["make refused"][2].splitlines()), 1)
        self.assertIn("usage: team attest make TASK ", new["make usage"][2])
        self.assertEqual(new["nothing stored yet"], (None, None, []))
        self.assertEqual(new["export refused"], (1, "", "team: attestation export: refused: no stored attestation "
                                                 "for SHA\n"))
        self.assertEqual(new["verify nothing"], (1, "refused: subject: no attestation\n", ""))
        self.assertEqual(new["make"], (0, f"attestation {landed}: stored team/receipts/{landed}.json, note {NOTES}, "
                                       "event receipt.signed\n", ""))
        data, note, events = new["after make"]
        self.assertEqual(note, data)
        self.assertEqual(events, [self.event_of("receipt.signed", data)])
        self.assertEqual(new["make again"], (0, f"attestation {landed}: unchanged (team/receipts/{landed}.json)\n", ""))
        self.assertEqual(new["export"][0], 0)
        self.assertEqual(new["export usage"], (2, "", "team: usage: team attest export SHA --in-toto [--repo PATH]\n"))
        self.assertEqual(new["verify"][0], 0, new["verify"])
        lines = new["verify"][1].splitlines()
        self.assertEqual(lines[:2], ["ok form: canonical attestation", "ok secrets: none found"])
        self.assertTrue(lines[-1].startswith(f"verified {landed[:12]} {TASK}: signed by werkstatt key SHA256:"))
        self.assertEqual(new["verify by pr"], new["verify"])
        self.assertEqual(new["verify usage"][:2], (2, ""))
        self.assertIn("usage: team attest verify ", new["verify usage"][2])
        self.assertEqual(new["resign"], (0, f"attestation {landed}: re-signed at {LATER}, replaced team/receipts/"
                                         f"{landed}.json and note {NOTES}, event receipt.resigned\n", ""))
        self.assertEqual(new["after resign"][2], [events[0], self.event_of("receipt.resigned", new["after resign"][0])])
        self.assertEqual(new["resign refused"][:2], (1, ""))
        self.assertTrue(new["resign refused"][2].startswith("team: attestation " + "0" * 40 + ": refused: no stored "
                                                            "attestation for "))
        self.assertEqual(new["resign usage"], (2, "", "team: usage: team attest resign SHA [--repo PATH]\n"))
        self.assertEqual(new["verify resigned"][0], 0)

    def test_make_under_the_second_name_prints_unchanged(self) -> None:
        make = [TASK, "--reviewed", self.reviewed, "--landed", self.landed, "--repo-name", "wouf"]
        unchanged = (0, f"attestation {self.landed}: unchanged (team/receipts/{self.landed}.json)\n", "")
        self.assertEqual(self.call(["receipt", "make", *make])[0], 0)
        kept = self.stored()
        self.assertEqual(self.call(["attest", "make", *make], at=LATER), unchanged)
        self.assertEqual(self.call(["receipt", "make", *make], at=LATER), unchanged)
        self.assertEqual(self.stored(), kept)

    def test_export_in_toto_is_byte_equal_under_both_names(self) -> None:
        self.make()
        new = self.call(["attest", "export", self.landed, "--in-toto"])
        self.assertEqual(new[0], 0, new)
        self.assertEqual(new[1].encode(), self.call(["receipt", "export", self.landed, "--in-toto"])[1].encode())
        # REL022 T-L (DECISIONS 23): make stores a DSSE envelope, and its export is the stored file, whose
        # Statement names predicate type v2.
        self.assertEqual(new[1].encode(), self.file.read_bytes())
        kept = intoto.read(new[1].encode())  # the reader holds the payload to be the Statement of its predicate
        self.assertEqual(kept.form, intoto.DSSE)
        self.assertIn(b'"predicateType":"https://wouf.dev/receipt/v2"', intoto.payload(kept.body))

    def test_a_refusal_prints_no_value_of_the_refused_record(self) -> None:
        self.make()
        value = "someone-else-9731"
        # REL022 T-L (DECISIONS 23): the stored file is a DSSE envelope, so the edited record is built through
        # intoto, in the one stored form.
        kept = intoto.read(self.file.read_bytes())
        body = {**kept.body, "repo": value, "change": {**kept.body["change"], "landed": "a" * 40}}
        self.file.write_bytes(intoto.envelope(intoto.payload(body), kept.signatures))  # its old signature kept
        for name in ("attest", "receipt"):
            for rest in (["resign", self.landed], ["export", self.landed, "--in-toto"],
                         ["make", TASK, "--reviewed", self.reviewed, "--landed", self.landed, "--repo-name", "wouf"],
                         ["verify", str(self.file), "--commit", self.landed, "--repo", str(self.repo), "--signers",
                          str(self.signers(self.key))]):
                with self.subTest(name=name, action=rest[0]):
                    code, out, err = self.call([name, *rest])
                    self.assertEqual(code, 1, out + err)
                    self.assertNotIn(value, out + err)
                    self.assertNotIn("a" * 40, out + err)
                    self.assertIn("refused: ", out + err)


@unittest.skipUnless(shutil.which("ssh-keygen") and shutil.which("git"), "needs git and ssh-keygen")
class VerifyUnderBothNamesTest(unittest.TestCase):
    """test_verify's fixture: `team attest verify` and `team verify` through the command line."""
    git = test_verify.VerifyTest.git
    write = test_verify.VerifyTest.write

    def setUp(self) -> None:
        test_verify.VerifyTest.setUp(self)

    def both(self, *args, cwd: Path | None = None) -> subprocess.CompletedProcess:
        rest = [*map(str, args), "--repo", str(self.repo), "--signers", str(self.signers)]
        new = team_cli("attest", "verify", *rest, team=self.dir / "team", cwd=cwd)
        for name in (["verify"], ["receipt", "verify"]):  # the alias of the action, and the action under the alias
            old = team_cli(*name, *rest, team=self.dir / "team", cwd=cwd)
            self.assertEqual((new.returncode, new.stdout, new.stderr), (old.returncode, old.stdout, old.stderr))
        return new

    def test_verified_partial_refused_and_setup_errors_are_equal(self) -> None:
        done = self.both(self.file, "--commit", self.head)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stdout.splitlines()[0], "ok form: canonical attestation")
        self.assertTrue(done.stdout.splitlines()[-1].startswith("verified "))
        self.assertEqual(self.both(self.file).returncode, 3)
        done = self.both(self.base)
        self.assertEqual((done.returncode, done.stdout), (1, "refused: subject: no attestation\n"))
        done = self.both("pr:9")
        self.assertEqual((done.returncode, done.stdout), (1, "refused: subject: no attestation\n"))
        self.assertEqual(self.both(self.file, "--commit", "not-a-sha").returncode, 2)
        self.assertEqual(self.both(self.dir / "missing.json").returncode, 2)
        self.file.write_bytes(self.file.read_bytes().replace(b'"repo":"wouf"', b'"repo":"wouh"'))
        done = self.both(self.file, "--commit", self.head)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout.splitlines()[-1], "refused: signature: invalid")
        self.file.write_bytes(b"{}")
        done = self.both(self.file, "--commit", self.head)
        self.assertEqual((done.returncode, done.stdout),
                         (1, "FAIL form: invalid attestation\nrefused: form: invalid attestation\n"))

    def test_a_target_named_like_an_action_is_a_target(self) -> None:
        for name in ACTIONS:
            (self.dir / name).write_bytes(self.file.read_bytes())
        for name in ACTIONS:
            with self.subTest(target=name):
                done = self.both(name, "--commit", self.head, cwd=self.dir)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertTrue(done.stdout.splitlines()[-1].startswith("verified "))

    def test_usage_and_help_name_the_documented_command(self) -> None:
        for args in ((), ("--help",)):
            with self.subTest(args=args):
                new = team_cli("attest", "verify", *args, team=self.dir / "team")
                old = team_cli("verify", *args, team=self.dir / "team")
                self.assertEqual((new.returncode, new.stdout, new.stderr), (old.returncode, old.stdout, old.stderr))
                self.assertIn("usage: team attest verify ", new.stdout + new.stderr)
                self.assertNotIn("receipt", (new.stdout + new.stderr).lower())

    def test_verify_needs_no_team_config(self) -> None:
        (self.dir / "team" / "config.ini").unlink()
        done = self.both(self.file, "--commit", self.head)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
