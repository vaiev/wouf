"""Tests for .agents/bin/teamlib/receipt.py: canonical JSON wouf-cj1, the strict parser, the fields of
wouf.receipt.v1, and signing and checking with ssh-keygen -Y in the namespace wouf-receipt-v1. V2Test (REL022 T-K):
the body wouf.receipt.v2, which is v1 and the new evidence fields, and which the v1 file and signature never hold."""

from __future__ import annotations

import ast
import builtins
import copy
import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".agents" / "bin"
RECEIPT = BIN / "teamlib" / "receipt.py"
sys.path.insert(0, str(BIN))
from teamlib import core, receipt  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402

Refused = receipt.Refused
BASE = "0123456789abcdef0123456789abcdef01234567"
HEAD = "89abcdef0123456789abcdef0123456789abcdef"
LANDED = "fedcba9876543210fedcba9876543210fedcba98"
TREE = "00112233445566778899aabbccddeeff00112233"
OTHER = "5555555555555555555555555555555555555555"
FAKE_SIG = "-----BEGIN SSH SIGNATURE-----\nU1NIU0lHAAAAAQ==\nAAAA\n-----END SSH SIGNATURE-----\n"
# Built from parts so this file holds no contiguous key; the shapes of an AWS key id and of a random token.
AWS = "AKIA" + "IOSFODNN7EXAMPL0"
TOKEN = "aB3dE5gH7jK9mN1p" + "Q3sT5vW7yZ9bC2dF"


def helper(path: Path, name: str):
    loader = SourceFileLoader(name, str(path))
    module = module_from_spec(spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


def sample() -> dict:
    """A receipt that passes every check: one counting review, a worker run with proxy egress, a review run."""
    return {
        "schema": "wouf.receipt.v1", "team": "werkstatt", "signed_at": "2026-11-06T12:00:00Z", "resigned_at": None,
        "repo": "wouf", "task": "T-0135", "class": "security",
        "brief": {"sha256": "ab" * 32, "source": "flow"},
        "change": {"base": BASE, "reviewed": HEAD, "landed": LANDED, "landed_parent": BASE, "tree": TREE,
                   "files": 5, "merge": "squash", "pr": 142},
        "gate": {"state": "green", "head": HEAD, "base": BASE, "code": 0, "network": "none",
                 "command_sha256": "cd" * 32,
                 "complexity": {"files": 2, "functions": 30, "failures": 0, "accepted": 0}},
        "reviews": {"required": 1, "approved": 1, "rounds": [
            {"run": "T-0135.r1", "index": 1, "bot": "review", "runner": "codex", "cli": "codex", "vendor": "openai",
             "model": "default", "verdict": "approve", "head": HEAD, "approve_sha": HEAD[:12], "counts": True,
             "source": "flow"}]},
        "runs": [
            {"run": "T-0135", "role": "worker", "bot": "worker", "runner": "claude", "cli": "claude",
             "vendor": "anthropic", "model": "default", "tier": "strong", "commit": BASE,
             "outcome": "ready-for-review", "tokens": "10/20/30/40",
             "egress": {"mode": "proxy", "log": "ef" * 32, "hosts": ["api.example.com:443", "pypi.org:443"],
                        "private": 0, "refused": 1}},
            {"run": "T-0135.r1", "role": "review", "bot": "review", "runner": "codex", "cli": "codex",
             "vendor": "openai", "model": "default", "tier": "mid->strong", "commit": HEAD, "outcome": "approve",
             "tokens": "unknown", "egress": {"mode": "none", "log": None, "hosts": [], "private": 0, "refused": 0}}],
        "usage": {"tokens": 100, "known_runs": 1, "unknown_runs": 1, "cost": "unknown"},
        "flags": {},
    }


BASE_TREE = "aabbccddeeff00112233445566778899aabbccdd"
NO_AUTHORITY = {"kind": "unknown", "decision": None, "decision_sha256": None, "by": None, "head": "unknown"}
# Every key wouf.receipt.v2 adds, by the object that holds it (the path into sample_v2()).
V2_ADDS = {(): ("authority", "independence"), ("change",): ("base_tree",),
           ("gate",): ("sandbox", "limits", "config_paths", "config_sha256"), ("runs", 0): ("box", "commits"),
           ("runs", 1): ("box", "commits")}


def sample_v2() -> dict:
    """sample() as a wouf.receipt.v2 body: v1 and every key v2 adds. A gate in a container that changed no
    configuration path, both runs in a container, no authority recorded; the worker and the one counting review
    differ in bot, runner and vendor, and both run the runner's default model, which is not known. The worker's
    record shows it could commit, the review's that it could not."""
    value = sample()
    value["schema"] = "wouf.receipt.v2"
    value["change"]["base_tree"] = BASE_TREE
    value["gate"].update(sandbox="container", limits="yes", config_paths=0,
                         config_sha256=hashlib.sha256(b"").hexdigest())
    for run in value["runs"]:
        run["box"] = "container"
        run["commits"] = run["role"] == "worker"
    value["authority"] = dict(NO_AUTHORITY)
    value["independence"] = {"same_bot": False, "same_runner": False, "same_vendor": False, "same_model": "unknown",
                             "boxed": True}
    return value


def file_bytes(value=None, sig: str = FAKE_SIG) -> bytes:
    """The canonical stored file, made with the SPEC's own formula (not the module's)."""
    obj = {"receipt": sample() if value is None else value, "sig": sig}
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode() + b"\n"


def objects(value: dict, path: tuple = ()) -> list[tuple]:
    """The path of every object of a receipt (the receipt itself included)."""
    found = [path]
    for key, item in value.items():
        if isinstance(item, dict):
            found += objects(item, (*path, key))
        elif isinstance(item, list):
            for index, element in enumerate(item):
                if isinstance(element, dict):
                    found += objects(element, (*path, key, index))
    return found


def at(value, path: tuple):
    for key in path:
        value = value[key]
    return value


def setUpModule() -> None:
    isolate_wouf_env()


class CanonicalTest(unittest.TestCase):
    def test_canonical_is_the_spec_formula(self) -> None:
        value = sample()
        self.assertEqual(receipt.canonical(value), json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii"))
        self.assertEqual(receipt.canonical({"b": 1, "a": [True, False, None, "x"]}),
                         b'{"a":[true,false,null,"x"],"b":1}')
        self.assertEqual(receipt.canonical({"k": "café"}), b'{"k":"caf\\u00e9"}')

    def test_canonical_refuses_what_has_no_single_byte_form(self) -> None:
        for value in (1.0, float("nan"), float("inf"), {"a": 1.5}, {1: "a"}, ("a",), {"a": {"b"}}, b"x"):
            with self.subTest(value=repr(value)), self.assertRaises(Refused):
                receipt.canonical(value)
        huge = sample()
        huge["change"]["files"] = 10 ** 5000  # no digits are made for the scan; the domain refuses it
        with self.assertRaises(Refused):
            receipt.check_receipt(huge)

    def test_the_regexes_are_federate_and_log_written_again(self) -> None:
        log = helper(BIN / "log", "wouf_log_for_receipt")
        federate = helper(BIN / "federate", "wouf_federate_for_receipt")
        self.assertEqual(receipt.TOKEN_LIKE.pattern, log.TOKEN_LIKE.pattern)
        self.assertEqual(receipt.SIG.pattern, federate.SIG.pattern)
        for text in ("", TOKEN, TOKEN.lower(), "a" * 64, BASE, "snake_case_name_that_is_long_enough_x1",
                     "x " + TOKEN + " y", "0123456789ABCDEF" * 4):
            self.assertEqual(receipt.token_like(text), log.token_like(text), text)

    def test_a_library_without_commands_that_team_help_still_lists_cleanly(self) -> None:
        # bin/team imports every teamlib module and reads its COMMANDS and USAGE.
        self.assertFalse(hasattr(receipt, "COMMANDS") or hasattr(receipt, "USAGE"))
        done = subprocess.run([sys.executable, str(BIN / "team"), "help"], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_module_imports_only_the_standard_library_and_teamlib_core(self) -> None:
        names = set()
        for node in ast.walk(ast.parse(RECEIPT.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module or "")
        teamlib = {n for n in names if n.split(".")[0] == "teamlib"}
        self.assertEqual(teamlib, {"teamlib.core"})
        stdlib = getattr(sys, "stdlib_module_names", None)
        if stdlib is None:  # Python 3.9
            stdlib = {"__future__", "importlib", "json", "re", "shlex", "shutil", "subprocess", "tempfile", "datetime",
                      "pathlib"}
        self.assertEqual({n for n in names - teamlib if n.split(".")[0] not in stdlib}, set())


class ParseTest(unittest.TestCase):
    def refused(self, data: bytes, words: str) -> None:
        with self.assertRaises(Refused) as caught:
            receipt.parse(data)
        self.assertIn(words, str(caught.exception))

    def test_the_canonical_file_parses_and_round_trips(self) -> None:
        data = file_bytes()
        self.assertEqual(receipt.parse(data), {"receipt": sample(), "sig": FAKE_SIG})
        self.assertEqual(receipt.stored(sample(), FAKE_SIG), data)
        self.assertEqual(receipt.parse(file_bytes(sig=FAKE_SIG.rstrip("\n")))["sig"], FAKE_SIG.rstrip("\n"))

    def test_a_duplicate_key_is_refused(self) -> None:
        data = file_bytes().replace(b'"repo":"wouf"', b'"repo":"wouf","repo":"wouf"')
        self.refused(data, "a key appears twice")
        self.refused(file_bytes().replace(b'{"receipt":', b'{"sig":"x","receipt":'), "a key appears twice")

    def test_a_float_is_refused(self) -> None:
        for number in (b"5.0", b"5e0", b"5E0", b"0.5", b"-1.5"):
            with self.subTest(number=number):
                self.refused(file_bytes().replace(b'"files":5', b'"files":' + number), "a float")

    def test_nan_and_infinity_are_refused(self) -> None:
        for constant in (b"NaN", b"Infinity", b"-Infinity"):
            with self.subTest(constant=constant):
                self.refused(file_bytes().replace(b'"files":5', b'"files":' + constant), "NaN or Infinity")

    def test_a_bool_where_an_int_is_due_is_refused(self) -> None:
        for old, new, words in ((b'"files":5', b'"files":true', "receipt.change.files must be a whole number"),
                                (b'"pr":142', b'"pr":true', "receipt.change.pr must be a whole number"),
                                (b'"code":0', b'"code":false', "receipt.gate.code must be 0 or null"),
                                (b'"private":0', b'"private":false', "egress.private must be a whole number"),
                                (b'"approved":1', b'"approved":true', "receipt.reviews.approved must be a whole"),
                                (b'"tokens":100', b'"tokens":true', "receipt.usage.tokens must be a whole")):
            with self.subTest(new=new):
                data = file_bytes().replace(old, new, 1)
                self.assertNotEqual(data, file_bytes())
                self.refused(data, words)

    def test_a_non_ascii_or_control_character_in_the_receipt_is_refused(self) -> None:
        self.refused(file_bytes().replace(b'"repo":"wouf"', '"repo":"wöuf"'.encode()), "a byte that is not ASCII")
        self.refused(b"\xef\xbb\xbf" + file_bytes(), "a byte that is not ASCII")
        for escape in (b"\\u00f6", b"\\u0007", b"\\n", b"\\t", b"\\r", b"\\u007f", b"\\u2028", b"\\u0000"):
            with self.subTest(escape=escape):
                self.refused(file_bytes().replace(b'"repo":"wouf"', b'"repo":"wo' + escape + b'uf"'),
                             "receipt.repo holds a character that is not printable ASCII")
        self.refused(file_bytes().replace(b'"source":"flow"}', b'"source":"flow","x\\u00e9":1}', 1),
                     "a key of receipt.brief holds a character that is not printable ASCII")

    def test_nesting_over_eight_is_refused(self) -> None:
        deep = sample()
        deep["flags"] = {"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}}  # receipt=1, flags=2 ... g's object=8
        with self.assertRaises(Refused) as caught:  # eight levels: the domain passes, the flags rule does not
            receipt.parse(file_bytes(deep))
        self.assertIn("receipt.flags has an unknown key", str(caught.exception))
        at(deep, ("flags", "a", "b", "c", "d", "e", "f"))["g"] = [1]
        self.refused(file_bytes(deep), "is nested deeper than 8 levels")
        self.refused(b"[" * 5000 + b"]" * 5000 + b"\n", "nested too deep")

    def test_over_64_kib_is_refused(self) -> None:
        big = sample()
        big["runs"] = big["runs"] * 200
        big["usage"].update(tokens=20000, known_runs=200, unknown_runs=200)
        data = file_bytes(big)
        self.assertGreater(len(data), 64 * 1024)
        self.refused(data, "over 64 KiB")
        with self.assertRaises(Refused) as caught:
            receipt.stored(big, FAKE_SIG)
        self.assertIn("over 64 KiB", str(caught.exception))
        self.refused(file_bytes()[:-1] + b" " * (64 * 1024) + b"\n", "over 64 KiB")

    def test_bytes_that_are_not_their_canonical_form_are_refused(self) -> None:
        data = file_bytes()
        pretty = json.dumps(json.loads(data), sort_keys=True, ensure_ascii=True).encode() + b"\n"
        unsorted = json.dumps({"sig": FAKE_SIG, "receipt": sample()}, separators=(",", ":")).encode() + b"\n"
        for variant in (data[:-1], data + b"\n", data[:-1] + b"\r\n", b" " + data, data[:-1] + b" \n", pretty,
                        unsorted, data.replace(b'"repo":"wouf"', b'"repo":"\\u0077ouf"'),
                        data.replace(b'"repo":"wouf"', b'"repo":"wou\\f"'.replace(b"\\f", b"\\u0066")),
                        data.replace(b'"repo":"wouf"', b'"repo" : "wouf"'),
                        data.replace(b'"files":5', b'"files":-0'), data.replace(b'"files":5', b'"files":05')):
            with self.subTest(variant=variant[:40]):
                with self.assertRaises(Refused) as caught:
                    receipt.parse(variant)
                self.assertRegex(str(caught.exception), "not in its canonical form|not JSON")

    def test_integers_outside_the_domain_and_long_text_are_refused(self) -> None:
        self.refused(file_bytes().replace(b'"files":5', b'"files":9007199254740992'), "outside 0 to 2^53-1")
        self.refused(file_bytes().replace(b'"files":5', b'"files":-1'), "outside 0 to 2^53-1")
        self.refused(file_bytes().replace(b'"repo":"wouf"', b'"repo":"' + b"w" * 501 + b'"'), "longer than 500")
        self.assertEqual(receipt.parse(file_bytes().replace(b'"repo":"wouf"', b'"repo":"' + b"w" * 500 + b'"'))[
            "receipt"]["repo"], "w" * 500)

    def test_the_file_holds_exactly_receipt_and_sig(self) -> None:
        for data in (b"[]\n", b'"x"\n', b'{"receipt":{}}\n', json.dumps(
                {"extra": 1, "receipt": sample(), "sig": FAKE_SIG}, sort_keys=True, separators=(",", ":")).encode()):
            with self.subTest(data=data[:30]):
                self.refused(data, "exactly receipt and sig")
        self.refused(b"not json\n", "not JSON")
        self.refused("text".encode(), "not JSON")
        with self.assertRaises(Refused):
            receipt.parse("{}")  # text, not bytes

    def test_sig_must_match_federate_sig_newlines_included(self) -> None:
        begin, end = "-----BEGIN SSH SIGNATURE-----\n", "-----END SSH SIGNATURE-----"
        for sig in (FAKE_SIG.replace("\n", "\r\n"), FAKE_SIG + "\n", FAKE_SIG + "x", "x" + FAKE_SIG,
                    begin + "AAAA AAAA\n" + end + "\n", begin + end + "\n", begin + "A" * 4001 + end,
                    FAKE_SIG.replace(begin, "-----BEGIN SSH SIGNATURE-----"), begin + "AAAA\n" + end + "\n\n", ""):
            with self.subTest(sig=sig[-40:]):
                self.refused(file_bytes(sig=sig), "sig is not one armored SSH signature")
        for sig in (1, None, [FAKE_SIG]):
            data = json.dumps({"receipt": sample(), "sig": sig}, sort_keys=True, separators=(",", ":")).encode()
            self.refused(data + b"\n", "sig is not one armored SSH signature")
        self.assertTrue(receipt.parse(file_bytes(sig=begin + "A" * 4000 + end)))


class FieldTest(unittest.TestCase):
    def refused(self, value, words: str) -> None:
        with self.assertRaises(Refused) as caught:
            receipt.check_receipt(value)
        self.assertIn(words, str(caught.exception))

    def changed(self, path: tuple, value) -> dict:
        r = sample()
        at(r, path[:-1])[path[-1]] = value
        return r

    def test_the_sample_passes(self) -> None:
        receipt.check_receipt(sample())

    def test_an_unknown_key_at_every_level_is_refused(self) -> None:
        paths = objects(sample())
        self.assertGreaterEqual(len(paths), 11)
        for path in paths:
            with self.subTest(path=path):
                r = sample()
                at(r, path)["extra"] = 1
                self.refused(r, "has an unknown key")

    def test_a_missing_key_at_every_level_is_refused(self) -> None:
        for path in objects(sample()):
            for key in list(at(sample(), path)):
                with self.subTest(path=path, key=key):
                    r = sample()
                    del at(r, path)[key]
                    self.refused(r, f"misses the key {key}")

    def test_a_sha_that_is_not_40_lower_case_hex_is_refused(self) -> None:
        fields = [("change", k) for k in ("base", "reviewed", "landed", "landed_parent", "tree")] + [
            ("gate", "head"), ("gate", "base"), ("reviews", "rounds", 0, "head"), ("runs", 0, "commit")]
        for path in fields:
            for bad in (HEAD.upper(), HEAD[:39], HEAD + "0", "ab" * 32, "g" * 40, 1, None, "", HEAD[:12]):
                with self.subTest(path=path, bad=bad):
                    self.refused(self.changed(path, bad), "must be 40 lower-case hex")
        receipt.check_receipt(self.changed(("runs", 0, "commit"), "unknown"))
        for path in fields[:7]:
            with self.subTest(path=path):
                self.refused(self.changed(path, "unknown"), "must be 40 lower-case hex")

    def test_files_zero_is_refused(self) -> None:
        for bad in (0, True, "5", None):
            with self.subTest(bad=bad):
                self.refused(self.changed(("change", "files"), bad),
                             "receipt.change.files must be a whole number from 1")
        self.refused(self.changed(("change", "files"), -1), "receipt.change.files is an integer outside 0 to 2^53-1")
        receipt.check_receipt(self.changed(("change", "files"), 1))

    def test_merge_is_squash_or_fast_forward(self) -> None:
        for bad in ("merge", "rebase", "Squash", "fast_forward", "", None, 1):
            with self.subTest(bad=bad):
                self.refused(self.changed(("change", "merge"), bad), "merge must be one of: squash, fast-forward")
        forward = self.changed(("change", "merge"), "fast-forward")
        forward["change"]["landed_parent"] = OTHER  # only a fast-forward may land on another parent
        receipt.check_receipt(forward)
        self.refused(self.changed(("change", "landed_parent"), OTHER), "landed_parent must equal receipt.change.base")

    def test_a_counting_round_must_meet_the_rule(self) -> None:
        breaks = {"verdict": "changes", "head": OTHER, "approve_sha": None}
        cases = [{"verdict": "changes"}, {"verdict": "stale"}, {"head": OTHER, "approve_sha": OTHER[:12]},
                 {"head": "unknown"}, {"approve_sha": None},
                 {"approve_sha": OTHER[:12]}, {"approve_sha": "0" * 7}]
        for case in cases:
            with self.subTest(case=case):
                r = sample()
                r["reviews"]["rounds"][0].update(case)
                self.refused(r, "receipt.reviews.rounds[0].counts is true")
        for typed in (HEAD[:7], HEAD):
            r = sample()
            r["reviews"]["rounds"][0]["approve_sha"] = typed
            receipt.check_receipt(r)
        r = sample()
        for typed in (HEAD[:12].upper(), HEAD[:6], HEAD + "0", 7):
            r["reviews"]["rounds"][0].update(approve_sha=typed)
            self.refused(r, "approve_sha must be 7 to 40 lower-case hex or null")
        # A round that meets the rule may still not count (a later gate or round replaced it).
        r = sample()
        r["reviews"]["rounds"][0]["counts"] = False
        r["reviews"]["approved"] = 0
        receipt.check_receipt(r)
        r = sample()
        r["reviews"]["rounds"][0].update(breaks, counts=False)
        r["reviews"]["approved"] = 0
        receipt.check_receipt(r)

    def test_approved_is_the_number_of_counting_rounds(self) -> None:
        for bad in (0, 2):
            with self.subTest(bad=bad):
                self.refused(self.changed(("reviews", "approved"), bad),
                             "receipt.reviews.approved must be the number of rounds that count")
        r = sample()
        second = dict(r["reviews"]["rounds"][0], run="T-0135.r2", index=2, approve_sha=HEAD)
        r["reviews"]["rounds"].append(second)
        self.refused(r, "approved must be the number of rounds that count")
        r["reviews"]["approved"] = 2
        receipt.check_receipt(r)

    def test_the_other_rules_of_the_fields(self) -> None:
        cases = [
            (("schema",), "wouf.receipt.v3", "receipt.schema must be wouf.receipt.v1"),
            (("schema",), "wouf.receipt.v2", "predicate misses the key"),  # REL022 T-K: v2 is a schema of its own
            (("team",), "Werkstatt", "receipt.team must be"), (("team",), "w", "receipt.team must be"),
            (("signed_at",), "2026-11-06 12:00:00", "receipt.signed_at must be a real UTC time"),
            (("signed_at",), "2026-02-30T12:00:00Z", "receipt.signed_at must be a real UTC time"),
            (("resigned_at",), "2026-11-05T12:00:00Z", "resigned_at must not be earlier"),
            (("resigned_at",), "", "receipt.resigned_at must be a real UTC time"),
            (("repo",), "", "receipt.repo must be a label"), (("repo",), None, "receipt.repo must be a label"),
            (("task",), "../x", "receipt.task must be a task id"), (("class",), "Security", "receipt.class must be"),
            (("brief", "sha256"), "AB" * 32, "receipt.brief.sha256 must be 64 lower-case hex"),
            (("brief", "source"), "git", "receipt.brief.source must be one of: flow, file"),
            (("change", "pr"), 0, "receipt.change.pr must be a whole number from 1"),
            (("gate", "state"), "red", "receipt.gate.state must be one of: green"),
            (("gate", "head"), OTHER, "receipt.gate.head must equal receipt.change.reviewed"),
            (("gate", "base"), OTHER, "receipt.gate.base must equal receipt.change.base"),
            (("gate", "code"), 1, "receipt.gate.code must be 0 or null"),
            (("gate", "network"), "egress", "receipt.gate.network must be one of"),
            (("gate", "command_sha256"), "x", "command_sha256 must be 64 lower-case hex or unknown"),
            (("gate", "complexity"), "none", "receipt.gate.complexity must be an object"),
            (("gate", "complexity", "failures"), -1, "outside 0 to 2^53-1"),
            (("reviews", "rounds"), {}, "receipt.reviews.rounds must be a list"),
            (("reviews", "rounds", 0, "index"), 0, "rounds[0].index must be a whole number from 1"),
            (("reviews", "rounds", 0, "bot"), "Review", "rounds[0].bot must be a bot id"),
            (("reviews", "rounds", 0, "cli"), "/usr/bin/codex", "rounds[0].cli must be the basename"),
            (("reviews", "rounds", 0, "vendor"), "anthropic", "rounds[0].vendor must be the vendor of"),
            (("reviews", "rounds", 0, "verdict"), "APPROVE", "rounds[0].verdict must be one of"),
            (("reviews", "rounds", 0, "counts"), 1, "rounds[0].counts must be true or false"),
            (("reviews", "rounds", 0, "source"), "file", "rounds[0].source must be one of: flow, run"),
            (("runs",), {}, "receipt.runs must be a list"),
            (("runs", 0, "tier"), "mid→strong", "not printable ASCII"),
            (("runs", 0, "tier"), "max", "receipt.runs[0].tier must be"),
            (("runs", 0, "tokens"), "10/20/30", "receipt.runs[0].tokens must be"),
            (("runs", 0, "egress", "mode"), "proxied", "egress.mode must be one of"),
            (("runs", 0, "egress", "log"), "egress.log", "egress.log must be 64 lower-case hex"),
            (("runs", 0, "egress", "hosts"), ["pypi.org:443", "api.example.com:443"], "must be sorted, each once"),
            (("runs", 0, "egress", "hosts"), ["pypi.org:443", "pypi.org:443"], "must be sorted, each once"),
            (("runs", 0, "egress", "hosts"), ["pypi.org"], "must be a list of host:port"),
            (("usage", "cost"), 0, "receipt.usage.cost must be unknown"),
            (("usage", "tokens"), 99, "receipt.usage.tokens must be the sum"),
            (("usage", "known_runs"), 2, "known_runs and unknown_runs must count"),
            (("flags",), {"sovereign": False}, "receipt.flags must be"),
            (("flags",), {"sovereign": 1}, "receipt.flags must be"),
            (("flags",), {"other": True}, "receipt.flags has an unknown key"),
        ]
        for path, bad, words in cases:
            with self.subTest(path=path, bad=bad):
                self.refused(self.changed(path, bad), words)
        for path, good in ((("flags",), {"sovereign": True}), (("gate", "complexity"), "unknown"),
                           (("gate", "code"), None), (("change", "pr"), None), (("gate", "command_sha256"), "unknown"),
                           (("runs", 0, "egress", "log"), "unknown"), (("resigned_at",), "2026-11-07T08:00:00Z")):
            with self.subTest(path=path, good=good):
                receipt.check_receipt(self.changed(path, good))


class V2Test(unittest.TestCase):
    """wouf.receipt.v2 (REL022 T-K): v1 and the new evidence fields, all required. A value that is not known is
    `unknown`, and no rule lets it stand as a claim."""

    def refused(self, value, words: str, schema=None) -> str:
        with self.assertRaises(Refused) as caught:
            receipt.check_receipt(value, schema)
        self.assertIn(words, str(caught.exception))
        return str(caught.exception)

    def changed(self, path: tuple, value) -> dict:
        r = sample_v2()
        at(r, path[:-1])[path[-1]] = value
        return r

    def reviewed_by(self, **changes) -> dict:
        """sample_v2() with its one counting review (round and run alike) changed."""
        r = sample_v2()
        r["runs"][1].update(changes)
        r["reviews"]["rounds"][0].update({k: v for k, v in changes.items() if k in r["reviews"]["rounds"][0]})
        return r

    def test_the_v2_sample_passes_and_the_v1_sample_still_does(self) -> None:
        receipt.check_receipt(sample_v2())
        receipt.check_receipt(json.loads(receipt.canonical(sample_v2())))
        receipt.check_receipt(sample())
        self.assertEqual((receipt.SCHEMA, receipt.SCHEMA_V2), ("wouf.receipt.v1", "wouf.receipt.v2"))
        self.assertEqual(receipt.NO_PATHS_SHA256, hashlib.sha256(b"").hexdigest())

    def test_v2_is_v1_and_exactly_the_added_keys_all_required(self) -> None:
        v2 = sample_v2()
        for path, keys in V2_ADDS.items():
            for key in keys:
                del at(v2, path)[key]
        self.assertEqual({**v2, "schema": "wouf.receipt.v1"}, sample())
        for path, keys in V2_ADDS.items():
            for key in keys:
                with self.subTest(path=path, key=key):
                    missing = sample_v2()
                    value = at(missing, path).pop(key)
                    self.refused(missing, "misses the key")
                    extra = sample()  # and a v1 body holds none of them
                    at(extra, path)[key] = value
                    self.refused(extra, "has an unknown key")

    def test_an_unknown_or_a_missing_key_at_every_level_is_refused(self) -> None:
        paths = objects(sample_v2())
        self.assertEqual(len(paths), len(objects(sample())) + 2)  # authority and independence
        for path in paths:
            with self.subTest(path=path):
                r = sample_v2()
                at(r, path)["extra"] = 1
                self.refused(r, "has an unknown key")
            for key in list(at(sample_v2(), path)):
                with self.subTest(path=path, key=key):
                    r = sample_v2()
                    del at(r, path)[key]
                    # Without its schema a body is read as v1, which holds none of the added keys.
                    self.refused(r, "has an unknown key" if (path, key) == ((), "schema") else "misses the key")

    def test_a_refusal_names_a_v2_body_predicate_and_a_v1_body_receipt(self) -> None:
        defects = [(("team",), "W", "team must be"), (("signed_at",), "x", "signed_at must be"),
                   (("repo",), "", "repo must be a label"), (("task",), "t 1", "task must be"),
                   (("class",), "S", "class must be"), (("brief", "sha256"), "ab", "brief.sha256 must be"),
                   (("change", "files"), 0, "change.files must be"), (("change", "base"), OTHER, "change.base"),
                   (("gate", "head"), OTHER, "change.reviewed"), (("gate", "network"), "lan", "gate.network must be"),
                   (("reviews", "approved"), 5, "reviews.approved must be"),
                   (("reviews", "rounds", 0, "approve_sha"), "abc", "reviews.rounds[0].approve_sha must be"),
                   (("runs", 0, "tier"), "huge", "runs[0].tier must be"),
                   (("runs", 0, "egress", "hosts"), ["b:1", "a:1"], "runs[0].egress.hosts must be"),
                   (("usage", "tokens"), 1, "runs"), (("usage", "cost"), "1", "usage.cost must be"),
                   (("flags",), {"other": True}, "flags has an unknown key"), (("runs",), {}, "runs must be a list")]
        for path, bad, words in defects:
            for make, root, other in ((sample, "receipt", "predicate"), (sample_v2, "predicate", "receipt")):
                with self.subTest(path=path, root=root):
                    r = make()
                    at(r, path[:-1])[path[-1]] = bad
                    message = self.refused(r, words)
                    self.assertIn(f"{root}.", message)
                    self.assertNotIn(other, message.replace("a receipt holds", ""))
        self.assertEqual(self.refused([], "must be an object", receipt.SCHEMA_V2), "predicate must be an object")
        self.assertEqual(self.refused([], "must be an object"), "receipt must be an object")

    def test_the_value_domain_holds_for_a_v2_body(self) -> None:
        # From T-G's reviews: 500 characters per string and depth 8, pinned for the v2 predicate.
        receipt.check_receipt(self.changed(("repo",), "r" * 500))
        self.refused(self.changed(("repo",), "r" * 501), "predicate.repo is longer than 500 characters")
        eight = sample_v2()
        eight["flags"] = {"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}}  # the body is level 1, g's object level 8
        receipt.check_domain(eight)
        nine = sample_v2()
        nine["flags"] = {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": 1}}}}}}}}
        for check in (receipt.check_domain, receipt.check_receipt):
            with self.assertRaises(Refused) as caught:
                check(nine)
            self.assertEqual(str(caught.exception), "predicate.flags.a.b.c.d.e.f.g is nested deeper than 8 levels")
        self.refused(self.changed(("repo",), "caf\u00e9"), "predicate.repo holds a character that is not printable")
        self.refused(self.changed(("gate", "config_paths"), 2 ** 53), "predicate.gate.config_paths is an integer")
        self.refused(self.changed(("gate", "config_paths"), 1.0), "predicate.gate.config_paths is a float")

    def test_a_secret_in_a_v2_body_is_refused_as_predicate_without_its_value(self) -> None:
        for path in (("runs", 0, "model"), ("authority", "by"), ("repo",)):
            with self.subTest(path=path):
                message = self.refused(self.changed(path, AWS), "looks like it contains a secret (AWS access key)")
                self.assertTrue(message.startswith("predicate."), message)
                self.assertNotIn(AWS, message)

    def test_the_stored_file_and_its_signature_hold_v1_alone(self) -> None:
        # v2 exists only as the predicate of a DSSE envelope: no v1 form reads, stores, signs or believes one.
        v2 = sample_v2()
        with self.assertRaises(Refused):
            receipt.parse(file_bytes(v2))
        with self.assertRaises(Refused):
            receipt.stored(v2, FAKE_SIG)
        with patch.object(receipt.subprocess, "run", side_effect=AssertionError("ssh-keygen was started")), \
                patch.object(receipt, "signing_key", side_effect=AssertionError("the key was looked up")):
            with self.assertRaises(Refused):
                receipt.sign(v2, "/nonexistent/key")
            self.assertFalse(receipt.signature_ok(v2, FAKE_SIG, RECEIPT))
        self.refused(v2, "receipt has an unknown key", receipt.SCHEMA)
        self.refused(sample(), "predicate misses the key", receipt.SCHEMA_V2)
        named_v1 = {**sample_v2(), "schema": "wouf.receipt.v1"}  # v2's keys under v1's name, in either form
        self.refused(named_v1, "receipt has an unknown key")
        self.refused(named_v1, "predicate.schema must be wouf.receipt.v2", receipt.SCHEMA_V2)

    def test_the_team_name_holds_no_colon(self) -> None:
        # From T-J: verify's key pin reads the first SHA256: of ssh-keygen's line, where the team name stands first.
        for name in ("we:rk", "SHA256:" + "A" * 43, "werk statt"):
            self.refused(self.changed(("team",), name), "predicate.team must be")

    def test_the_base_tree_and_the_box_of_a_run(self) -> None:
        for bad in ("unknown", BASE_TREE[:39], BASE_TREE.upper(), "a" * 64, None):
            self.refused(self.changed(("change", "base_tree"), bad), "predicate.change.base_tree must be 40")
        for box in ("container", "bwrap", "host", "unknown"):
            r = self.changed(("runs", 0, "box"), box)
            r["runs"][0]["egress"] = {"mode": "unknown", "log": None, "hosts": [], "private": 0, "refused": 0}
            r["independence"] = receipt.independence_of(r["runs"], r["reviews"]["rounds"])
            receipt.check_receipt(r)
        for bad in ("Container", "vm", "", None, True, ["host"]):
            self.refused(self.changed(("runs", 0, "box"), bad), "predicate.runs[0].box must be one of")
        # A run on the host has no sandbox: box and egress.mode never disagree on host.
        self.refused(self.changed(("runs", 0, "box"), "host"), "predicate.runs[0].egress.mode must agree on host")
        self.refused(self.changed(("runs", 1, "egress", "mode"), "host"), "predicate.runs[1].box and")
        hosted = self.reviewed_by(box="host")
        hosted["runs"][1]["egress"]["mode"] = "host"
        hosted["independence"]["boxed"] = False
        receipt.check_receipt(hosted)

    def test_the_sandbox_the_limits_and_the_config_paths_of_the_gate(self) -> None:
        some = "12" * 32
        for sandbox, limits in (("container", "yes"), ("bwrap", "yes"), ("bwrap", "no"), ("container", "unknown"),
                                ("none", "no"), ("none", "unknown"), ("unknown", "unknown"), ("unknown", "no")):
            r = sample_v2()
            r["gate"].update(sandbox=sandbox, limits=limits)
            receipt.check_receipt(r)
        self.refused(self.changed(("gate", "sandbox"), "host"), "predicate.gate.sandbox must be one of")
        self.refused(self.changed(("gate", "limits"), True), "predicate.gate.limits must be one of")
        for sandbox in ("none", "unknown"):  # a limit is a claim about a sandbox
            self.refused(self.changed(("gate", "sandbox"), sandbox), "predicate.gate.limits must not be yes unless")
        for count, digest in ((0, receipt.NO_PATHS_SHA256), (3, some), ("unknown", "unknown")):
            r = sample_v2()
            r["gate"].update(config_paths=count, config_sha256=digest)
            receipt.check_receipt(r)
        for count, digest, words in ((-1, some, "config_paths is an integer outside 0 to 2^53-1"),
                                     (True, some, "config_paths must be a whole number"),
                                     ("3", some, "config_paths must be a whole number"),
                                     (3, "12" * 31, "config_sha256 must be 64 lower-case hex or unknown"),
                                     ("unknown", some, "must be unknown together"),
                                     (3, "unknown", "must be unknown together"),
                                     (0, "unknown", "must be unknown together"),
                                     (0, some, "the count 0 goes with the sha256 of no path"),
                                     (3, receipt.NO_PATHS_SHA256, "the count 0 goes with the sha256 of no path")):
            with self.subTest(count=count, digest=digest):
                r = sample_v2()
                r["gate"].update(config_paths=count, config_sha256=digest)
                self.refused(r, words)

    def test_authority_is_standing_yes_or_unknown_each_with_exactly_its_parts(self) -> None:
        digest = "34" * 32
        standing = {**NO_AUTHORITY, "kind": "standing", "decision": "D-12", "decision_sha256": digest, "head": HEAD}
        yes = {**NO_AUTHORITY, "kind": "yes", "by": "owner", "head": HEAD}
        for good in (standing, yes, NO_AUTHORITY):
            receipt.check_receipt(self.changed(("authority",), dict(good)))
        parts = "standing holds decision and decision_sha256, yes holds by, unknown holds none"
        cases = [
            ("standing without its decision", {**standing, "decision": None}, parts),
            ("standing without its hash", {**standing, "decision_sha256": None}, parts),
            ("standing with a name", {**standing, "by": "owner"}, parts),
            ("yes without a name", {**yes, "by": None}, parts),
            ("yes with a decision", {**yes, "decision": "D-12"}, parts),
            ("yes with a hash", {**yes, "decision_sha256": digest}, parts),
            ("unknown with a name", {**NO_AUTHORITY, "by": "owner"}, parts),
            ("unknown with a decision", {**NO_AUTHORITY, "decision": "D-12", "decision_sha256": digest}, parts),
            ("unknown with a hash", {**NO_AUTHORITY, "decision_sha256": digest}, parts),
            ("another kind", {**yes, "kind": "owner"}, "predicate.authority.kind must be one of"),
            ("a kind that is no text", {**yes, "kind": ["yes"]}, "predicate.authority.kind must be one of"),
            ("a decision of another shape", {**standing, "decision": "12"}, "authority.decision must be a decision"),
            ("a decision as a number", {**standing, "decision": 12}, "authority.decision must be a decision"),
            ("a hash of another shape", {**standing, "decision_sha256": "unknown"}, "decision_sha256 must be 64"),
            ("a name that is free text", {**yes, "by": "the owner"}, "predicate.authority.by must be a handle"),
            ("an empty name", {**yes, "by": ""}, "predicate.authority.by must be a handle"),
            ("standing for another head", {**standing, "head": OTHER}, "authority.head must equal"),
            ("yes for another head", {**yes, "head": BASE}, "authority.head must equal"),
            ("yes for an unknown head", {**yes, "head": "unknown"}, "authority.head must equal"),
            ("standing for an unknown head", {**standing, "head": "unknown"}, "authority.head must equal"),
            ("unknown for the reviewed head", {**NO_AUTHORITY, "head": HEAD}, "be unknown where kind is unknown"),
            ("no head", {**yes, "head": None}, "authority.head must equal"),
            ("a missing key", {k: v for k, v in yes.items() if k != "decision"}, "misses the key decision"),
            ("an extra key", {**yes, "note": "x"}, "predicate.authority has an unknown key"),
            ("no object", "unknown", "predicate.authority must be an object")]
        for name, bad, words in cases:
            with self.subTest(case=name):
                self.refused(self.changed(("authority",), bad), words)

    def test_each_round_is_exactly_one_run_of_the_body(self) -> None:
        words = "predicate.reviews.rounds[0] must be exactly one entry of predicate.runs"
        for key, other in (("runner", "claude"), ("model", "other"), ("bot", "review2"), ("commit", BASE),
                           ("role", "worker"), ("run", "T-0135.r2")):
            with self.subTest(key=key):
                self.refused(self.changed(("runs", 1, key), other), words)
        self.refused(self.changed(("runs", 1, "cli"), "claude"), "vendor")  # v1's own rule comes first
        twice = sample_v2()
        twice["runs"].append(copy.deepcopy(twice["runs"][1]))
        twice["usage"]["unknown_runs"] = 2
        self.refused(twice, words)
        receipt.check_receipt({**sample(), "runs": sample()["runs"][:1],  # v1 has no such rule, as before
                               "usage": {"tokens": 100, "known_runs": 1, "unknown_runs": 0, "cost": "unknown"}})

    def test_independence_is_computed_again_from_the_writer_runs_and_the_counting_rounds(self) -> None:
        def given(r: dict) -> dict:
            return receipt.independence_of(r["runs"], r["reviews"]["rounds"])
        base = {"same_bot": False, "same_runner": False, "same_vendor": False, "same_model": "unknown", "boxed": True}
        self.assertEqual(given(sample_v2()), base)
        cases = [
            ("the same bot", self.reviewed_by(bot="worker"), {"same_bot": True}),
            ("the same runner", self.reviewed_by(runner="claude"), {"same_runner": True}),
            ("the same vendor", self.reviewed_by(cli="claude", vendor="anthropic"), {"same_vendor": True}),
            ("an unknown vendor", self.reviewed_by(cli="other", vendor="unknown"), {"same_vendor": "unknown"}),
            ("an unknown runner", self.reviewed_by(runner="unknown"), {"same_runner": "unknown"}),
            ("an unknown bot", self.reviewed_by(bot="unknown"), {"same_bot": "unknown"}),
            ("one named model, one default", self.reviewed_by(model="m-1"), {"same_model": "unknown"}),
            ("an unknown model", self.reviewed_by(model="unknown"), {"same_model": "unknown"}),
            ("a review on the host", self.reviewed_by(box="host"), {"boxed": False}),
            ("a review under bwrap", self.reviewed_by(box="bwrap"), {}),
            ("a review with no box recorded", self.reviewed_by(box="unknown"), {"boxed": "unknown"})]
        both_named = self.reviewed_by(model="m-1")
        both_named["runs"][0]["model"] = "m-2"
        cases.append(("two named models", both_named, {"same_model": False}))
        same_named = self.reviewed_by(model="m-1")
        same_named["runs"][0]["model"] = "m-1"
        cases.append(("the same named model", same_named, {"same_model": True}))
        host_writer = sample_v2()
        host_writer["runs"][0]["box"] = "host"
        cases.append(("a writer on the host", host_writer, {"boxed": False}))
        host_and_unknown = self.reviewed_by(box="unknown")
        host_and_unknown["runs"][0]["box"] = "host"
        cases.append(("a writer on the host and a review with no box", host_and_unknown, {"boxed": False}))
        for name, r, expected in cases:
            with self.subTest(case=name):
                self.assertEqual(given(r), {**base, **expected})
        # A known value on both sides is true whatever else is unknown; unknown otherwise wins over false.
        second = {**sample_v2()["runs"][0], "run": "T-0135.fix", "role": "bugfixer", "bot": "bugfixer",
                  "model": "m-1", "box": "unknown"}
        mixed = self.reviewed_by(model="m-1")
        mixed["runs"].append(second)
        self.assertEqual(given(mixed), {**base, "same_model": True, "boxed": "unknown"})
        mixed["runs"][1]["model"] = mixed["reviews"]["rounds"][0]["model"] = "m-2"
        self.assertEqual(given(mixed)["same_model"], "unknown")
        # Without a writer run or a counting round nothing is known.
        nothing = dict.fromkeys(base, "unknown")
        no_writer = sample_v2()
        del no_writer["runs"][0]
        self.assertEqual(given(no_writer), nothing)
        no_round = sample_v2()
        no_round["reviews"]["rounds"][0].update(counts=False)
        self.assertEqual(given(no_round), nothing)
        # A review that does not count is no reviewer and no writer.
        other = sample_v2()
        other["runs"].append({**other["runs"][1], "run": "T-0135.r2", "bot": "worker", "runner": "claude",
                              "box": "host"})
        self.assertEqual(given(other), base)

    def test_a_run_that_only_reads_stands_in_for_no_writer(self) -> None:
        # From review A, round 1: a scout or research run is a read-only preflight. Where no run with a writing
        # role is recorded, nothing is known of the writer, and no other run's tool, box or bot fills the gap.
        nothing = dict.fromkeys(receipt.INDEPENDENCE_KEYS, "unknown")
        self.assertEqual(receipt.WRITERS, ("worker", "bugfixer"))
        for role in ("scout", "research", "specialist", "planner", "decide", "unknown", "Worker", "writer"):
            with self.subTest(role=role):
                body = sample_v2()
                body["runs"][0].update(run="T-0135.pre", role=role, bot="scout")  # commits stays true: no writer
                self.assertEqual(receipt.independence_of(body["runs"], body["reviews"]["rounds"]), nothing)
                self.refused(body, "predicate.independence must be what predicate.runs and the counting rounds give")
                body["independence"] = nothing
                receipt.check_receipt(body)
        # Beside a writer, a reading run changes nothing: it shares the reviewer's bot, tool and model, on the host.
        beside = sample_v2()
        review = beside["runs"][1]
        beside["runs"].append({**review, "run": "T-0135.scout", "role": "scout", "box": "host", "tokens": "unknown",
                               "egress": {**review["egress"], "mode": "host"}})
        beside["usage"]["unknown_runs"] += 1
        self.assertEqual(receipt.independence_of(beside["runs"], beside["reviews"]["rounds"]),
                         sample_v2()["independence"])
        receipt.check_receipt(beside)
        for role in receipt.WRITERS:
            with self.subTest(writer=role):
                body = sample_v2()
                body["runs"][0]["role"] = role
                receipt.check_receipt(body)
                self.assertEqual(receipt.parties(body["runs"], body["reviews"]["rounds"]),
                                 ([body["runs"][0]], [], [body["runs"][1]]))

    def test_a_writer_is_a_run_whose_record_shows_it_could_commit(self) -> None:
        # DECISIONS 22, after review round 2: nothing but commits true names a writer. A role, a run id or a bot
        # name does not: `team run scout T-9` is role worker by its run id, and a planner runs the worker step.
        nothing = dict.fromkeys(receipt.INDEPENDENCE_KEYS, "unknown")
        stated = sample_v2()["independence"]

        def given(r: dict) -> dict:
            return receipt.independence_of(r["runs"], r["reviews"]["rounds"])
        for role in receipt.WRITERS:
            for commits, expected in ((True, stated), (False, nothing), ("unknown", nothing)):
                with self.subTest(role=role, commits=commits):
                    body = sample_v2()
                    body["runs"][0].update(role=role, commits=commits)
                    self.assertEqual(given(body), expected)
                    self.assertEqual(receipt.parties(body["runs"], body["reviews"]["rounds"])[0],
                                     [body["runs"][0]] if commits is True else [])
                    if expected is nothing:
                        self.refused(body, "predicate.independence must be what predicate.runs and the counting "
                                           "rounds give")
                    body["independence"] = expected
                    receipt.check_receipt(body)
        # A review that could commit is a reviewer still, and never a writer: it shows no writer for a run of a
        # writer's role either, whether that run could not commit or nothing is known of it (review F, round 3).
        for commits in (False, "unknown"):
            with self.subTest(review_commits=True, worker=commits):
                body = sample_v2()
                body["runs"][0]["commits"] = commits
                body["runs"][1]["commits"] = True
                self.assertEqual(given(body), nothing)
                self.assertEqual(receipt.parties(body["runs"], body["reviews"]["rounds"])[:2], ([], []))

        def second(**more) -> dict:
            body = sample_v2()
            body["runs"].append({**body["runs"][0], "run": "T-0135.fix", "role": "bugfixer", "bot": "bugfixer",
                                 **more})
            body["usage"].update(tokens=200, known_runs=2)
            return body
        like_review = {key: sample_v2()["runs"][1][key] for key in ("runner", "cli", "vendor")}
        # Beside a writer, a run with a writer's role whose commits is unknown is compared too: it may have written.
        possible = second(commits="unknown", **like_review)
        self.assertEqual(given(possible), {**stated, "same_runner": True, "same_vendor": True})
        self.assertEqual(receipt.parties(possible["runs"], possible["reviews"]["rounds"])[:2],
                         ([possible["runs"][0]], [possible["runs"][2]]))  # compared, and no writer for that
        possible["independence"] = given(possible)
        receipt.check_receipt(possible)
        host = second(commits="unknown", box="host")
        host["runs"][2]["egress"] = {**host["runs"][2]["egress"], "mode": "host"}
        self.assertIs(given(host)["boxed"], False)
        # One whose record shows it could not commit is not compared, whatever it shares.
        reader = second(commits=False, **like_review)
        self.assertEqual(given(reader), stated)
        self.assertEqual(receipt.parties(reader["runs"], reader["reviews"]["rounds"])[:2], ([reader["runs"][0]], []))
        receipt.check_receipt(reader)
        # And two runs that may have written, neither shown to, name no writer.
        neither = second(commits="unknown", **like_review)
        neither["runs"][0]["commits"] = "unknown"
        self.assertEqual(given(neither), nothing)
        self.assertEqual(receipt.parties(neither["runs"], neither["reviews"]["rounds"])[:2], ([], []))

    def test_commits_is_true_false_or_the_word_unknown(self) -> None:
        for good in (True, False, "unknown"):
            body = self.changed(("runs", 1, "commits"), good)  # the review: no writer either way
            receipt.check_receipt(body)
        for bad in (1, 0, None, "true", "false", "yes", "no", "", [], {}, [True], "Unknown"):
            for at in (0, 1):
                with self.subTest(bad=bad, at=at):
                    self.refused(self.changed(("runs", at, "commits"), bad),
                                 f"predicate.runs[{at}].commits must be true, false or unknown")

    def test_no_two_rounds_are_the_same_run(self) -> None:
        # From review D, round 2: one review run listed twice read as two bot approvals.
        body = sample_v2()
        body["reviews"]["rounds"].append(dict(body["reviews"]["rounds"][0]))
        body["reviews"]["approved"] = 2
        self.refused(body, "predicate.reviews.rounds must not name a run twice")

    def test_the_reference_page_states_the_limits_of_the_v2_values(self) -> None:
        # From review B, round 1: the page said for every step what holds for a review step alone. These sentences
        # are the page's statement of what a v2 value does not prove, so they are pinned.
        page = " ".join((ROOT / "docs" / "RECEIPTS.md").read_text(encoding="utf-8").split())
        for sentence in (
                "For a review step the run's own `run.json` confirms the box while it is still there",
                "a review step that names another box than its own `run.json` is refused as evidence",
                "The box of every other step (worker, bugfixer, scout, research) is the step's word alone, and "
                "nothing confirms it",
                "A writer is a run whose role is `worker` or `bugfixer` and whose `commits` is `true`",
                "No role, run id or bot name makes a run a writer",
                "it may have written, but it is no writer",
                "a commit made outside any run, by the lead or by a person, is in no run, and a writer run that "
                "failed still counts as a writer",
                "a bot review is not a two-person review, and `independence` does not make it one",
                "`authority` is the lead's claim that a human said yes, typed by the lead itself, and never proof",
                "It speaks only of the runs this body lists. The body does not list every run of the task",
                "so `false` means \"none of the listed runs\", never \"no run at all\"",
                "`independence` compares the runs the body lists, and a run the lead's events hold beside them",
                "It does not show that the listed writer runs produced the change",
                "Where that file is gone, or the step names another bot than the one that ran, the value is the "
                "step's word alone",
                "`team receipt verify` works as well: it is the same handler as `team attest verify`"):
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, page)
        self.assertNotIn("whose role is not `review`", page)

    def test_a_yes_names_a_handle_never_the_word_unknown(self) -> None:
        body = sample_v2()
        body["authority"] = {**NO_AUTHORITY, "kind": "yes", "by": "owner", "head": body["change"]["reviewed"]}
        receipt.check_receipt(body)
        body["authority"]["by"] = "unknown"
        self.refused(body, "predicate.authority.by must name a handle")

    def test_a_stated_independence_that_is_not_the_computed_one_is_refused(self) -> None:
        words = "predicate.independence must be what predicate.runs and the counting rounds give"
        for key, claim in (("same_bot", "unknown"), ("same_vendor", True), ("same_model", False), ("boxed", "unknown"),
                           ("same_runner", True)):
            with self.subTest(key=key):
                self.refused(self.changed(("independence", key), claim), words)
        hosted = self.reviewed_by(box="host")
        hosted["runs"][1]["egress"]["mode"] = "host"
        self.refused(hosted, words)  # boxed still says true
        unknown_box = self.reviewed_by(box="unknown")
        self.refused(unknown_box, words)  # a box that is not known is no claim of a sandbox
        unknown_box["independence"]["boxed"] = "unknown"
        receipt.check_receipt(unknown_box)
        for bad in (0, 1, "false", "no", None, "true"):  # 0 == False and 1 == True in Python, never here
            for key in ("same_bot", "boxed"):
                with self.subTest(key=key, bad=bad):
                    self.refused(self.changed(("independence", key), bad),
                                 "predicate.independence holds true, false or unknown")


class SecretTest(unittest.TestCase):
    def test_a_planted_key_shape_is_refused_with_the_path_and_the_kind_and_never_signed(self) -> None:
        for path, value, kind, where in (
                (("repo",), AWS, "AWS access key", "receipt.repo"),
                (("runs", 0, "model"), "m-" + AWS, "AWS access key", "receipt.runs[0].model"),
                (("reviews", "rounds", 0, "runner"), TOKEN, "a token", "receipt.reviews.rounds[0].runner"),
                (("runs", 1, "egress", "hosts"), [TOKEN + ".example:443"], "a token",
                 "receipt.runs[1].egress.hosts[0]")):
            with self.subTest(where=where):
                r = sample()
                at(r, path[:-1])[path[-1]] = value
                with patch.object(receipt.subprocess, "run", side_effect=AssertionError("ssh-keygen ran")):
                    with self.assertRaises(Refused) as caught:
                        receipt.sign(r, "/nonexistent/key")
                message = str(caught.exception)
                self.assertIn(f"{where} looks like it contains a secret ({kind})", message)
                self.assertNotIn(AWS, message)
                self.assertNotIn(TOKEN, message)
        r = sample()
        r["flags"] = {AWS: True}
        with self.assertRaises(Refused) as caught:
            receipt.check_receipt(r)
        self.assertIn("a key of receipt.flags looks like it contains a secret (AWS access key)", str(caught.exception))
        self.assertNotIn(AWS, str(caught.exception))

    def test_a_registered_value_is_refused_too(self) -> None:
        r = sample()
        r["repo"] = "repo-plain-registered-7731"
        with patch.object(core, "KNOWN", ["plain-registered-7731"]), patch.object(receipt, "KNOWN",
                                                                                  ["plain-registered-7731"]):
            with self.assertRaises(Refused) as caught:
                receipt.check_receipt(r)
        self.assertIn("receipt.repo looks like it contains a secret (a registered secret value)", str(caught.exception))
        self.assertNotIn("7731", str(caught.exception))

    def test_the_sig_is_not_scanned(self) -> None:
        sig = "-----BEGIN SSH SIGNATURE-----\n" + TOKEN + "\n-----END SSH SIGNATURE-----\n"
        self.assertEqual(receipt.parse(file_bytes(sig=sig))["sig"], sig)

    def test_the_value_reaches_no_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            r = sample()
            r["runs"][0]["model"] = AWS
            planted = Path(tmp) / "receipt.json"
            planted.write_text(json.dumps(r))
            (Path(tmp) / "planted.receipt").write_bytes(file_bytes(r))
            script = (
                "import json, sys\n"
                f"sys.path.insert(0, {str(BIN)!r})\n"
                "from teamlib import receipt\n"
                "value = json.loads(open(sys.argv[1]).read())\n"
                "for step in (lambda: receipt.sign(value, sys.argv[2]),\n"
                "             lambda: receipt.parse(open(sys.argv[3], 'rb').read()),\n"
                "             lambda: receipt.stored(value, sys.argv[4])):\n"
                "    try:\n"
                "        step()\n"
                "    except receipt.Refused as problem:\n"
                "        print(problem, file=sys.stderr)\n"
                "        print('refused')\n"
                "    print(receipt.signature_ok(value, sys.argv[4], sys.argv[1]))\n")
            done = subprocess.run([sys.executable, "-c", script, str(planted), str(Path(tmp) / "key"),
                                   str(Path(tmp) / "planted.receipt"), FAKE_SIG], capture_output=True, text=True,
                                  timeout=60, env={**os.environ, "WOUF_TEAM_DIR": str(Path(tmp) / "team")})
        self.assertEqual(done.returncode, 0, done.stderr[-300:])
        self.assertEqual(done.stdout.split(), ["refused", "False"] * 3)
        self.assertEqual(done.stderr.count("receipt.runs[0].model looks like it contains a secret (AWS access key)"),
                         3)
        self.assertNotIn(AWS, done.stdout + done.stderr)


# One table of allowed_signers lines for receipt's and federate's trusted-line rule.
PUB = "AAAAC3NzaC1lZDI1NTE5AAAAI" + "Fake" * 10 + "Key"  # 68 characters, as an Ed25519 key has
LINES = [
    f'werkstatt namespaces="wouf-receipt-v1" ssh-ed25519 {PUB}',
    f"werkstatt ssh-ed25519 {PUB} comment",
    f'werkstatt,other valid-before="20261231Z",namespaces="wouf-receipt-v1" ssh-ed25519 {PUB}',
    f"  werkstatt ssh-ed25519 {PUB}",
    f"werkstatt cert-authority ssh-ed25519 {PUB}",
    f'werkstatt cert-authority,namespaces="wouf-receipt-v1" ssh-ed25519 {PUB}',
    f'werkstatt namespaces="x",cert-authority ssh-ed25519 {PUB}',
    f"werkstatt ecdsa-sha2-nistp256 {PUB}",
    f"werkstatt ssh-rsa {PUB}",
    f"werkstatt sk-ssh-ed25519@openssh.com {PUB}",
    f"werkstatt ssh-ed25519-cert-v01@openssh.com {PUB}",
    f"other ssh-ed25519 {PUB}",
    f"werkstatt-2 ssh-ed25519 {PUB}",
    f"*@werkstatt ssh-ed25519 {PUB}",
    f"# werkstatt ssh-ed25519 {PUB}",
    "",
    "   ",
    f'werkstatt namespaces="unclosed ssh-ed25519 {PUB}',
    f"werkstatt {PUB}",
    f"werkstatt CERT-AUTHORITY ssh-ed25519 {PUB}",  # ssh-keygen reads option names in any case
    f"werkstatt Cert-Authority ssh-ed25519 {PUB}",
]


def crafted(namespace: str, decoy: str, other: str, ca: str, name: str = "werkstatt") -> list:
    """Signers lines that the two tools read differently (review A of pull request 204 and both reviews of pull
    request 205; DECISIONS 27 and 28), each with what ssh-keygen itself reads from it. The line rule of 0.2.1 split
    with shlex and took the first word that looks like a key type: shlex takes a single quote as a quote, a
    backslash as an escape and a double quote inside a word as part of it, and OpenSSH's signers parser does none
    of that. Read that way, each line trusts a plain Ed25519 key for name (decoy, or the CA's own key); ssh-keygen
    reads `other`, an RSA key, or a certificate authority `ca` from it. decoy, other and ca are a key's two words,
    type and base64."""
    return [(f"""{name},'x namespaces="{namespace},' {decoy} '",cert-authority {ca} '""",
             "ca: the principals end at the first blank, the option value runs to its closing double quote"),
            (f"""{name},'x namespaces="{namespace},' {decoy} '" {other} '""",
             "other: the same, and the key is the first key after the options"),
            (f"{name},x\\ cert-authority {ca}", "ca: a blank ends the principals, backslash or not"),
            (f"{name},x\\ {other} {decoy}", "other: the Ed25519 words are its comment"),
            (f'{name},"x"{other} {decoy}', "other: the principals end at the closing double quote"),
            (f'{name},""{other} {decoy}', "other: the same with nothing between the quotes"),
            (f'{name},""cert-authority {ca}', "ca: the same, and the option follows the quote"),
            (f"{name} rsa-sha2-256 {other.split()[1]} {decoy}", "other: rsa-sha2-256 names an RSA key too"),
            (f"{name} rsa-sha2-512 {other.split()[1]} {decoy}", "other: and so does rsa-sha2-512")]


def counting(name: str, key: str, namespace: str = "wouf-receipt-v1") -> list:
    """Every form of a signers line that counts for name (DECISIONS 28), with key, a key's two words. A test with a
    real key shows that ssh-keygen reads that key for that name from each of them."""
    kind, base = key.split()
    return [f"{name} {key}", f"{name}\t{kind}\t{base}", f"  {name}  {kind}  {base}  a laptop",
            f"{name} {key} ", f'{name},other namespaces="{namespace}" {key}',
            f'other,{name} namespaces="{namespace},x" {key}',
            f'{name} NAMESPACES="{namespace}",Valid-Before="20991231Z",valid-after="20200101Z" {key} comment',
            f'{name} valid-before="20991231Z" {key}', f'{name} namespaces="{namespace}" {key} "a" comment # = ,',
            receipt.signers_line(name, [kind, base]), f"\t{name} {key}", f'{name}\tnamespaces="{namespace}"\t{key}',
            f"{name} {key}\tcomment"]


def skipped(name: str, key: str, namespace: str = "wouf-receipt-v1") -> list:
    """Forms that do not count (DECISIONS 28), although ssh-keygen may read the same key from some of them: the rule
    names the one form that counts, and every other line is skipped."""
    kind, base = key.split()
    option = f'namespaces="{namespace}"'
    return [f'"{name}" {key}', f'{name},"x" {key}', f'{name}" {key}', f'{name} namespaces="{namespace}, x" {key}',
            f'{name} namespaces="{namespace} x" {key}', f"{name} namespaces={namespace} {key}",
            f'{name} {option} valid-before="20991231Z" {key}', f"{name} {option},{option} {key}",
            f'{name} {option},NAMESPACES="x" {key}', f"{name} {option}, {key}", f"{name} ,{option} {key}",
            f"{name} {option},cert-authority {key}", f"{name} no-touch-required {key}", f'{name} x="y" {key}',
            f'{name} cert-authority="" {key}',
            f'{name} namespaces="a"b" {key}', f'{name} {option}x {key}', f"{name} {kind} {base[:-1]}",
            f"{name} {kind} {base}A", f"{name} {kind} {base}=", f"{name} {kind} {base[:-1]}-",
            f"{name} {kind} AAAAB3NzaC1yc2E{base[15:]}", f"{name} {kind} {kind} {base}", f"{name} {kind}{base}",
            f"{name} SSH-ED25519 {base}", f"{name} {kind}@openssh.com {base}", f"{name} {key}\r",
            f"{name} {key} a\x07comment", f"{name}\x0b{key}", f"{name} {kind}\x0c{base}", f"{name}\x00 {key}",
            f"{name} {key}\x7f", f"{name} {key} \x85", f"{name}\r {key}", f"#{name} {key}", f" # {name} {key}",
            f"{name} {key} it's", f"{name} {key} a\\b",
            # Each of these is skipped for one clause alone: the name is listed and the rest has the form.
            f'"x,{name},y {key}', f'"x,{name},y {key} " ssh-rsa {base}', f"#x,{name} {key}", f" #x,{name} {key}",
            f'{name} namespaces="a b",valid-before="20991231Z" {key}',
            f'{name} namespaces="a\tb",valid-before="20991231Z" {key}', f'{name} namespaces="a\tb" {key}',
            f"{name},x\rcert-authority {key}", f"{name},x\x0by {key}", f"{name},x\x0cy {key}", f"{name},\x00 {key}",
            f"{name},x\x7f {key}", f"{name} {key} a\rb", f"{name} {key} a\x0bb", f"{name} {key} a\x0cb",
            f"{name} {key} a\x1fb", f"{name} {key} a\x00b", f"{name} {key} a\x7fb",
            # Review D of round 2: a quote inside an option value that is not the last one, where the line behind it
            # would be a CA line; and one line for each further change of the pattern that no other line notices.
            f'{name} {option},cert-authority,valid-after="20200101",valid-before="20991231" {key}',
            f'{name} namespaces="a"b",valid-before="20991231Z" {key}', f'{name} namespaces="a"valid-before="b" {key}',
            f"{name} {kind} {base[:-1]}=", f"{name} {kind} {base[:19]}6{base[20:]}", f"{name.upper()} {key}",
            f'{name} xnamespaces="a" {key}', f'{name} namespace="a" {key}', f'{name} valid-after-x="a" {key}',
            f"{name} {key} a\x01b", f"{name} {key} a\x08b", f"{name} {key} a\x0eb", f"{name} {key} a\x80b",
            f"{name} {key} a\x9fb"]


def crafted_lines(reads: str, *keys: str) -> list:
    """The lines of crafted() from which ssh-keygen reads `ca` or `other`."""
    return [line for line, said in crafted(*keys) if said.startswith(reads)]


def plain_for_shlex(line: str, name: str = "werkstatt") -> bool:
    """The line rule as it was before DECISIONS 27, for the table: a plain Ed25519 line for name, read with shlex."""
    words = shlex.split(line)
    kind = next((w for w in words[1:] if w.startswith(("ssh-", "ecdsa-", "sk-"))), None)
    options = words[1:words.index(kind)] if kind else []
    return name in words[0].split(",") and kind == "ssh-ed25519" and not any("cert-authority" in o.lower()
                                                                               for o in options)


CRAFTED = crafted("wouf-receipt-v1", f"ssh-ed25519 {PUB}", f"ssh-rsa {PUB}", f"ssh-ed25519 {PUB}")
# A single quote or a backslash anywhere drops the line, also where both tools would read the same key from it.
QUOTED = [f"werkstatt ssh-ed25519 {PUB} the owner\\s key", f"werkstatt\\ ssh-ed25519 {PUB}",
          f"'werkstatt' ssh-ed25519 {PUB}", f"werkstatt ssh-ed25519 '{PUB}'", f"werkstatt 'ssh-ed25519' {PUB}",
          f"werkstatt namespaces=\"it\\\"s\" ssh-ed25519 {PUB}", f"wer\\kstatt,werkstatt ssh-ed25519 {PUB}"]


class TrustedLinesTest(unittest.TestCase):
    def test_receipt_and_federate_agree_on_one_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            team = Path(tmp) / "team"
            (team / "federation").mkdir(parents=True)
            with patch.dict(os.environ, WOUF_TEAM_DIR=str(team)):
                federate = helper(BIN / "federate", "wouf_federate_trust")
                signers = team / "federation" / "allowed_signers"
                for principal in ("werkstatt", "other"):
                    signers.write_text("\n".join(LINES) + "\n")
                    self.assertEqual(receipt.trusted_lines("\n".join(LINES) + "\n", principal),
                                     federate.trusted_lines(principal))
                    for line in LINES:
                        with self.subTest(principal=principal, line=line):
                            signers.write_text(line + "\n")
                            self.assertEqual(receipt.trusted_lines(line + "\n", principal),
                                             federate.trusted_lines(principal))
        self.assertEqual(receipt.trusted_lines("\n".join(LINES), "werkstatt"), LINES[:4])

    def test_only_the_one_plain_form_counts_for_both(self) -> None:
        # DECISIONS 28: no shlex and no search for a key type. One pattern, the same text in both helpers.
        counts, others = counting("werkstatt", f"ssh-ed25519 {PUB}"), skipped("werkstatt", f"ssh-ed25519 {PUB}")
        self.assertEqual((len(counts), len(set(counts)), len(others), len(set(others))), (13, 13, 70, 70))
        with tempfile.TemporaryDirectory() as tmp:
            team = Path(tmp) / "team"
            (team / "federation").mkdir(parents=True)
            with patch.dict(os.environ, WOUF_TEAM_DIR=str(team)):
                federate = helper(BIN / "federate", "wouf_federate_form")
                signers = team / "federation" / "allowed_signers"
                self.assertEqual(federate.PLAIN_LINE.pattern, receipt.PLAIN_LINE.pattern)
                self.assertEqual(federate.UNSAFE.pattern, receipt.UNSAFE.pattern)
                for line in counts + others:
                    with self.subTest(line=line):
                        text = line + "\n" + LINES[1] + "\n"
                        expected = ([line] if line in counts else []) + [LINES[1]]
                        self.assertEqual(receipt.trusted_lines(text, "werkstatt"), expected)
                        self.assertEqual(receipt.trusted_lines(line, "werkstat"), [])
                        signers.write_bytes(text.encode())
                        if "\r" not in line:  # a file is read as text: see the test on line ends below
                            self.assertEqual(federate.trusted_lines("werkstatt"), expected)
                        self.assertEqual(federate.trusted_lines("werkstatt"),
                                         receipt.trusted_lines(signers.read_text(encoding="utf-8"), "werkstatt"))
        for module in (BIN / "teamlib" / "receipt.py", BIN / "federate"):
            self.assertNotIn("shlex", module.read_text(), module.name)

    def test_a_crafted_line_is_skipped_by_both(self) -> None:
        for line, _ in CRAFTED:
            self.assertTrue(plain_for_shlex(line), line)  # what made the line dangerous: shlex calls it plain
        with tempfile.TemporaryDirectory() as tmp:
            team = Path(tmp) / "team"
            (team / "federation").mkdir(parents=True)
            with patch.dict(os.environ, WOUF_TEAM_DIR=str(team)):
                federate = helper(BIN / "federate", "wouf_federate_quotes")
                signers = team / "federation" / "allowed_signers"
                for line in [line for line, _ in CRAFTED] + QUOTED:
                    with self.subTest(line=line):
                        signers.write_text(line + "\n")
                        self.assertEqual(receipt.trusted_lines(line + "\n", "werkstatt"), [])
                        self.assertEqual(federate.trusted_lines("werkstatt"), [])
                        signers.write_text(LINES[0] + "\n" + line + "\n" + LINES[1] + "\n")  # only that line goes
                        self.assertEqual(receipt.trusted_lines(signers.read_text(), "werkstatt"), LINES[:2])
                        self.assertEqual(federate.trusted_lines("werkstatt"), LINES[:2])


def keypair(path: Path, kind: str = "ed25519") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ssh-keygen", "-q", "-t", kind, "-N", "", "-C", "test", "-f", str(path)], check=True)
    return path


def public(key: Path) -> str:
    return " ".join(Path(f"{key}.pub").read_text().split()[:2])


@unittest.skipUnless(shutil.which("ssh-keygen"), "needs OpenSSH's ssh-keygen (8.7 or newer) for -Y sign and verify")
class SignatureTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.team = self.tmp / "team"
        self.team.mkdir()
        env = patch.dict(os.environ, WOUF_TEAM_DIR=str(self.team))
        env.start()
        self.addCleanup(env.stop)
        self.key = keypair(self.tmp / "keys" / "receipt")
        self.signers = self.signers_file(f'werkstatt namespaces="wouf-receipt-v1" {public(self.key)}')

    def signers_file(self, *lines: str) -> Path:
        path = self.tmp / f"signers-{len(list(self.tmp.glob('signers-*')))}"
        path.write_text("".join(f"{line}\n" for line in lines))
        return path

    def raw_sign(self, key: Path, data: bytes, namespace: str = "wouf-receipt-v1", env=None) -> str:
        done = subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(key), "-n", namespace], input=data,
                              capture_output=True, check=True, env=env)
        return done.stdout.decode()

    def raw_verify(self, signers: Path, sig: str, data: bytes, *options: str) -> int:
        sig_path = self.tmp / "raw.sig"
        sig_path.write_text(sig)
        return subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(signers), "-I", "werkstatt", "-n",
                               "wouf-receipt-v1", "-s", str(sig_path), *options], input=data,
                              capture_output=True).returncode

    def test_sign_and_verify(self) -> None:
        r = sample()
        sig = receipt.sign(r, str(self.key))
        self.assertTrue(receipt.SIG.match(sig))
        self.assertTrue(receipt.signature_ok(r, sig, self.signers))
        self.assertTrue(receipt.signature_ok(**receipt.parse(receipt.stored(r, sig)), signers=self.signers))
        self.assertFalse(receipt.signature_ok(r, sig, self.tmp / "no-such-file"))
        self.assertFalse(receipt.signature_ok(r, FAKE_SIG, self.signers))

    def test_a_v2_body_really_signed_in_the_v1_namespace_is_not_well_signed(self) -> None:
        # From review A, round 1: a fake signature fails for any body. This one is good for ssh-keygen (the trusted
        # key, the namespace wouf-receipt-v1, the body's canonical bytes), and still no v1 form believes a v2 body.
        v2 = sample_v2()
        receipt.check_receipt(v2, receipt.SCHEMA_V2)
        sig = self.raw_sign(self.key, receipt.canonical(v2))
        self.assertEqual(self.raw_verify(self.signers, sig, receipt.canonical(v2)), 0)
        self.assertFalse(receipt.signature_ok(v2, sig, self.signers))
        r = sample()  # the control: the same key, file and call accept a v1 body
        self.assertTrue(receipt.signature_ok(r, self.raw_sign(self.key, receipt.canonical(r)), self.signers))

    def test_the_key_comes_from_the_federation_config(self) -> None:
        (self.team / "config.ini").write_text(f"[federation]\nname = werkstatt\nsigning_key = {self.key}\n")
        r = sample()
        self.assertTrue(receipt.signature_ok(r, receipt.sign(r), self.signers))

    def test_one_changed_byte_of_the_body_fails(self) -> None:
        r = sample()
        sig = receipt.sign(r, str(self.key))
        body = receipt.canonical(r)
        for old, new in ((b'"repo":"wouf"', b'"repo":"wouh"'), (b'"files":5', b'"files":6'),
                         (LANDED.encode(), LANDED[:-1].encode() + b"9"), (b"12:00:00Z", b"12:00:01Z"),
                         (b'"model":"default","outcome":"ready', b'"model":"defaulu","outcome":"ready')):
            with self.subTest(new=new):
                changed = body.replace(old, new, 1)
                self.assertEqual(len(changed), len(body))
                self.assertEqual(sum(a != b for a, b in zip(body, changed)), 1)
                other = json.loads(changed)
                receipt.check_receipt(other)
                self.assertFalse(receipt.signature_ok(other, sig, self.signers))
                self.assertNotEqual(self.raw_verify(self.signers, sig, changed), 0)

    def test_a_signature_in_another_namespace_fails(self) -> None:
        r = sample()
        for namespace in ("wouf-a2a", "wouf-receipt-v2", "file"):
            with self.subTest(namespace=namespace):
                sig = self.raw_sign(self.key, receipt.canonical(r), namespace)
                self.assertFalse(receipt.signature_ok(r, sig, self.signers))
        open_line = self.signers_file(f"werkstatt {public(self.key)}")  # a line without namespaces= limits nothing
        self.assertFalse(receipt.signature_ok(r, self.raw_sign(self.key, receipt.canonical(r), "wouf-a2a"), open_line))
        self.assertTrue(receipt.signature_ok(r, receipt.sign(r, str(self.key)), open_line))
        a2a_line = self.signers_file(f'werkstatt namespaces="wouf-a2a" {public(self.key)}')
        self.assertFalse(receipt.signature_ok(r, receipt.sign(r, str(self.key)), a2a_line))

    def test_a_non_ed25519_line_is_ignored(self) -> None:
        r = sample()
        ecdsa = keypair(self.tmp / "keys" / "ecdsa", "ecdsa")
        sig = self.raw_sign(ecdsa, receipt.canonical(r))
        signers = self.signers_file(f'werkstatt namespaces="wouf-receipt-v1" {public(ecdsa)}')
        self.assertEqual(self.raw_verify(signers, sig, receipt.canonical(r)), 0)  # ssh-keygen alone would accept it
        self.assertFalse(receipt.signature_ok(r, sig, signers))
        with self.assertRaises(Refused) as caught:
            receipt.sign(r, str(ecdsa))
        self.assertIn("must be an Ed25519 key", str(caught.exception))

    def test_ssh_keygen_reads_the_same_key_from_every_line_that_counts(self) -> None:
        # DECISIONS 28, the test that keeps the rule honest on another OpenSSH: for every form that counts,
        # ssh-keygen itself, given the line as written, finds this key for this name and accepts its signature.
        r = sample()
        sig = receipt.sign(r, str(self.key))
        show = subprocess.run(["ssh-keygen", "-l", "-f", f"{self.key}.pub"], capture_output=True, text=True)
        mine = show.stdout.split()[1]
        for line in counting("werkstatt", public(self.key)):
            with self.subTest(line=line[:40]):
                signers = self.signers_file(line)
                self.assertEqual(receipt.trusted_lines(signers.read_text(), "werkstatt"), [line])
                (self.tmp / "raw.sig").write_text(sig)
                done = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(signers), "-I", "werkstatt", "-n",
                                       "wouf-receipt-v1", "-s", str(self.tmp / "raw.sig")],
                                      input=receipt.canonical(r), capture_output=True)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn(f"signature for werkstatt with ED25519 key {mine}", done.stdout.decode())
                self.assertEqual(receipt.signer_of(receipt.canonical(r), sig, "werkstatt", "wouf-receipt-v1",
                                                   r["signed_at"], signers), mine)

    def test_a_file_with_windows_line_ends_is_read_as_its_lines(self) -> None:
        # The rule skips a line that holds a carriage return, and a file never hands it one: both helpers read the
        # file as text, where \r\n and a lone \r end a line, judge each piece alone and give ssh-keygen only the
        # lines that count, written again with \n. So ssh-keygen never reads a line the rule did not read.
        r = sample()
        sig = receipt.sign(r, str(self.key))
        rsa = keypair(self.tmp / "keys" / "rsa", "rsa")
        line = f'werkstatt namespaces="wouf-receipt-v1" {public(self.key)}'
        self.assertEqual(receipt.trusted_lines(line + "\r\n", "werkstatt"), [])
        windows = self.tmp / "windows"
        windows.write_bytes(f"# kept by hand\r\n{line}\r\n".encode())
        self.assertTrue(receipt.signature_ok(r, sig, windows))
        windows.write_bytes(f"werkstatt {public(rsa)}\r{line}\rwerkstatt cert-authority {public(self.key)}\n".encode())
        self.assertEqual(receipt.trusted_lines(windows.read_text(encoding="utf-8"), "werkstatt"), [line])
        self.assertTrue(receipt.signature_ok(r, sig, windows))
        self.assertFalse(receipt.signature_ok(r, self.raw_sign(rsa, receipt.canonical(r)), windows))

    def test_a_line_that_hides_another_key_type_is_ignored(self) -> None:
        # DECISIONS 27 and 28: ssh-keygen reads the RSA key from each of these lines and accepts its signature; read
        # as 0.2.1 did, the line is a plain Ed25519 line for the team. Both rules skip it.
        r = sample()
        rsa = keypair(self.tmp / "keys" / "rsa", "rsa")
        sig = self.raw_sign(rsa, receipt.canonical(r))
        lines = crafted_lines("other", "wouf-receipt-v1", public(self.key), public(rsa), public(self.key))
        self.assertEqual(len(lines), 6)
        for line in lines:
            with self.subTest(line=line[:30]):
                signers = self.signers_file(line)
                self.assertTrue(plain_for_shlex(line))
                self.assertEqual(self.raw_verify(signers, sig, receipt.canonical(r)), 0)
                self.assertFalse(receipt.signature_ok(r, sig, signers))
                self.assertIsNone(receipt.signer_of(receipt.canonical(r), sig, "werkstatt", "wouf-receipt-v1",
                                                    r["signed_at"], signers))
                both = self.signers_file(line, f'werkstatt namespaces="wouf-receipt-v1" {public(self.key)}')
                self.assertFalse(receipt.signature_ok(r, sig, both))  # the honest line beside it changes nothing
                self.assertTrue(receipt.signature_ok(r, receipt.sign(r, str(self.key)), both))

    @unittest.skipUnless(shutil.which("ssh-agent") and shutil.which("ssh-add"),
                         "needs ssh-agent and ssh-add to sign with a certificate")
    def test_a_cert_authority_line_is_ignored(self) -> None:
        r = sample()
        ca = keypair(self.tmp / "keys" / "ca")
        subprocess.run(["ssh-keygen", "-q", "-s", str(ca), "-I", "test", "-n", "werkstatt", f"{self.key}.pub"],
                       check=True)
        sock = Path(tempfile.mkdtemp(prefix="agent-", dir="/tmp")) / "s"
        self.addCleanup(shutil.rmtree, sock.parent)
        agent = subprocess.Popen(["ssh-agent", "-D", "-a", str(sock)], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
        self.addCleanup(agent.wait)
        self.addCleanup(agent.terminate)
        env = {**os.environ, "SSH_AUTH_SOCK": str(sock)}
        for _ in range(100):
            if sock.exists():
                break
            time.sleep(0.05)
        subprocess.run(["ssh-add", "-q", str(self.key)], env=env, check=True, capture_output=True)
        sig = self.raw_sign(Path(f"{self.key}-cert.pub"), receipt.canonical(r), env=env)
        for option in ("cert-authority", "CERT-AUTHORITY"):
            with self.subTest(option=option):
                signers = self.signers_file(f'werkstatt {option},namespaces="wouf-receipt-v1" {public(ca)}')
                self.assertEqual(self.raw_verify(signers, sig, receipt.canonical(r), "-O",
                                                 "verify-time=20261106120000Z"), 0)
                self.assertFalse(receipt.signature_ok(r, sig, signers))
        # Review D of round 2: cert-authority between two quoted options is a CA line for ssh-keygen; the rule skips it.
        signers = self.signers_file(f'werkstatt namespaces="wouf-receipt-v1",cert-authority,valid-after="20200101",'
                                    f'valid-before="20991231" {public(ca)}')
        self.assertEqual(self.raw_verify(signers, sig, receipt.canonical(r), "-O", "verify-time=20261106120000Z"), 0)
        self.assertEqual(receipt.trusted_lines(signers.read_text(), "werkstatt"), [])
        self.assertFalse(receipt.signature_ok(r, sig, signers))
        # DECISIONS 27 and 28: the CA line behind a quote or a backslash, which shlex reads as a plain Ed25519 line.
        lines = crafted_lines("ca", "wouf-receipt-v1", public(self.key), public(ca), public(ca))
        self.assertEqual(len(lines), 3)
        for line in lines:
            with self.subTest(line=line[:30]):
                signers = self.signers_file(line)
                self.assertTrue(plain_for_shlex(line))
                self.assertEqual(self.raw_verify(signers, sig, receipt.canonical(r), "-O",
                                                 "verify-time=20261106120000Z"), 0)
                self.assertFalse(receipt.signature_ok(r, sig, signers))

    def test_a_revoked_key_fails(self) -> None:
        r = sample()
        sig = receipt.sign(r, str(self.key))
        revoked = self.tmp / "revoked_keys"
        revoked.write_text(Path(f"{self.key}.pub").read_text())
        self.assertFalse(receipt.signature_ok(r, sig, self.signers, revoked))
        revoked.write_text(Path(f"{keypair(self.tmp / 'keys' / 'other')}.pub").read_text())
        self.assertTrue(receipt.signature_ok(r, sig, self.signers, revoked))
        self.assertTrue(receipt.signature_ok(r, sig, self.signers, self.tmp / "no-revocation-file"))
        (self.tmp / "dangling").symlink_to(self.tmp / "nowhere")
        self.assertFalse(receipt.signature_ok(r, sig, self.signers, self.tmp / "dangling"))

    def test_a_valid_before_earlier_than_the_receipt_time_fails(self) -> None:
        r = sample()
        sig = receipt.sign(r, str(self.key))
        expired = self.signers_file(f'werkstatt valid-before="20261106115959Z",namespaces="wouf-receipt-v1" '
                                    f'{public(self.key)}')
        self.assertFalse(receipt.signature_ok(r, sig, expired))
        still = self.signers_file(f'werkstatt valid-before="20261106120000Z",namespaces="wouf-receipt-v1" '
                                  f'{public(self.key)}')
        self.assertTrue(receipt.signature_ok(r, sig, still))
        later = self.signers_file(f'werkstatt valid-after="20261106120001Z",namespaces="wouf-receipt-v1" '
                                  f'{public(self.key)}')
        self.assertFalse(receipt.signature_ok(r, sig, later))

    def test_resigned_at_is_the_time_used(self) -> None:
        line = f'namespaces="wouf-receipt-v1" {public(self.key)}'
        after = self.signers_file(f'werkstatt valid-after="20261201Z",{line}')
        before = self.signers_file(f'werkstatt valid-before="20261130Z",{line}')
        r = sample()
        self.assertEqual(receipt.signature_time(r), "2026-11-06T12:00:00Z")
        sig = receipt.sign(r, str(self.key))
        self.assertFalse(receipt.signature_ok(r, sig, after))
        self.assertTrue(receipt.signature_ok(r, sig, before))
        r["resigned_at"] = "2026-12-02T00:00:00Z"
        self.assertEqual(receipt.signature_time(r), "2026-12-02T00:00:00Z")
        sig = receipt.sign(r, str(self.key))
        self.assertTrue(receipt.signature_ok(r, sig, after))
        self.assertFalse(receipt.signature_ok(r, sig, before))

    def test_verify_time_is_the_form_ssh_keygen_takes(self) -> None:
        self.assertEqual(receipt.verify_time("2026-11-06T12:00:00Z"), "20261106120000Z")
        self.assertEqual(receipt.verify_time("0999-01-02T03:04:05Z"), "09990102030405Z")
        for bad in ("2026-11-06 12:00:00", "2026-11-06T12:00:00+00:00", "2026-13-01T00:00:00Z", None):
            with self.subTest(bad=bad), self.assertRaises(Refused):
                receipt.verify_time(bad)
        r = sample()
        data = receipt.canonical(r)
        sig = receipt.sign(r, str(self.key))
        self.assertEqual(self.raw_verify(self.signers, sig, data, "-O", "verify-time=20261106120000Z"), 0)
        self.assertNotEqual(self.raw_verify(self.signers, sig, data, "-O", "verify-time=2026-11-06T12:00:00Z"), 0)

    def test_the_signing_key_is_checked_as_federate_does_and_never_opened(self) -> None:
        r = sample()
        inside = keypair(self.team / "keys" / "inside")
        for key, words in ((inside, "outside the team folder"), (self.tmp / "missing", "no such file"),
                           (keypair(self.tmp / "keys" / "rsa", "rsa"), "must be an Ed25519 key")):
            with self.subTest(words=words), self.assertRaises(Refused) as caught:
                receipt.sign(r, str(key))
            self.assertIn(words, str(caught.exception))
        Path(f"{inside}.pub").rename(self.tmp / "moved.pub")
        lone = self.tmp / "keys" / "lone"
        shutil.copy(inside, lone)
        with self.assertRaises(Refused) as caught:
            receipt.sign(r, str(lone))
        self.assertIn(".pub next to it", str(caught.exception))
        with self.assertRaises(Refused) as caught:
            receipt.sign(r)  # no config.ini, so no [federation] signing_key
        self.assertIn("set [federation] signing_key", str(caught.exception))
        opened = []
        real = {"builtins": builtins.open, "io": io.open, "os": os.open}

        def recorder(name):
            def call(file, *args, **kwargs):
                opened.append(os.fspath(file) if isinstance(file, (str, os.PathLike)) else file)
                return real[name](file, *args, **kwargs)
            return call

        with patch.object(builtins, "open", recorder("builtins")), patch.object(io, "open", recorder("io")), \
                patch.object(os, "open", recorder("os")):
            sig = receipt.sign(r, str(self.key))
        self.assertIn(f"{self.key}.pub", opened)
        self.assertNotIn(str(self.key), opened)
        self.assertTrue(receipt.signature_ok(r, sig, self.signers))

    def test_without_ssh_keygen_signing_refuses(self) -> None:
        with patch.object(receipt.shutil, "which", return_value=None), self.assertRaises(Refused) as caught:
            receipt.sign(sample(), str(self.key))
        self.assertIn("ssh-keygen (OpenSSH 8.7 or newer) is needed", str(caught.exception))

    def test_a_key_in_the_project_or_a_write_root_never_signs(self) -> None:
        # REL022 T-H: the rule is teamlib.signer's (tests/test_signer_isolation.py); here, that sign keeps it.
        (self.team / "config.ini").write_text(f"[guard]\nwrite_roots = {self.tmp / 'memory'}\n")
        for folder, words in (("project", "outside the project, where a bot's work lands"),
                              ("memory", "outside [guard] write_roots, which the lead's session may write")):
            key = keypair(self.tmp / folder / "keys" / "k")
            with self.subTest(folder=folder), patch.object(core, "PROJECT", self.tmp / "project"), \
                    patch.object(receipt.subprocess, "run", side_effect=AssertionError("ssh-keygen ran")), \
                    self.assertRaises(Refused) as caught:
                receipt.sign(sample(), str(key))
            self.assertEqual(str(caught.exception), f"[federation] signing_key must be {words}")

    def test_a_planted_ssh_keygen_in_the_project_never_signs_or_checks(self) -> None:
        tools = self.tmp / "project" / "tools"
        tools.mkdir(parents=True)
        (tools / "ssh-keygen").write_text(f"#!/bin/sh\necho ran > {tools}/ran\nexit 0\n")
        (tools / "ssh-keygen").chmod(0o755)
        sig = receipt.sign(sample(), str(self.key))
        with patch.object(core, "PROJECT", self.tmp / "project"), \
                patch.dict(os.environ, PATH=f"{tools}{os.pathsep}{os.environ['PATH']}"):
            with self.assertRaises(Refused) as caught:
                receipt.sign(sample(), str(self.key))
            self.assertIn("ssh-keygen resolves to", str(caught.exception))
            with self.assertRaises(Refused):
                receipt.signature_ok(sample(), sig, self.signers)
        self.assertFalse((tools / "ran").exists())


class BracketDepthTest(unittest.TestCase):
    def test_brackets_inside_strings_and_escapes_do_not_count(self) -> None:
        cases = [({"a": "[[[\"]]", "b": [1, {"c": 2}]}, 3), ([[[]]], 3), ({"x": "\\"}, 1),
                 ({"x": "\\\"{{{"}, 1), ("plain", 0)]
        for value, depth in cases:
            with self.subTest(value=value):
                self.assertEqual(receipt.bracket_depth(json.dumps(value)), depth)

    def test_depth_is_refused_before_the_decoder_on_every_python(self) -> None:
        # Python 3.14's decoder parses 5000 levels without RecursionError; the pre-check must not depend on it.
        with self.assertRaises(receipt.Refused) as caught:
            receipt.parse(b"[" * 40 + b"]" * 40 + b"\n")
        self.assertIn("nested too deep", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
