"""The outside check (REL022 T-O): a third party verifies a stored WOUF attestation with public tools and no WOUF code.

docs/RECEIPTS.md, "Checking without WOUF", holds one shell recipe marked for this test. It is run here as written, with
bash and a PATH that holds jq, base64, printf and ssh-keygen and nothing else, on a DSSE attestation stored by the
handler of `team attest make` in a temporary repository (T-M's fixture, which also countersigns as a person does).
It must end 0 on that file and non-zero after one payload byte, the signature, the key, the fingerprint or the name
changes. With WOUF_REQUIRE_OUTSIDE=1 a missing jq or ssh-keygen fails these tests instead of skipping them (the CI
job `interop` sets it)."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_countersign import Counter, outside_sig  # noqa: E402
from test_receipt import keypair, public  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "RECEIPTS.md"
WORKFLOW = ROOT / ".github" / "workflows" / "docs-ci.yml"
SECTION = "Checking without WOUF"
MARK = "<!-- outside-check -->"
TOOLS = ("jq", "base64", "printf", "ssh-keygen")  # printf is a bash builtin; the PATH copy is linked where present
NEEDED = ("bash", "jq", "base64", "ssh-keygen")
V2, HUMAN = "wouf-receipt-v2", "wouf-receipt-v2-human"


def recipe() -> str:
    """The one block of the page marked for this test."""
    text = DOCS.read_text(encoding="utf-8")
    blocks = re.findall(re.escape(MARK) + r"\n```sh\n(.*?)```\n", text, flags=re.S)
    if text.count(MARK) != 1 or len(blocks) != 1:
        raise AssertionError(f"docs/RECEIPTS.md needs exactly one {MARK} line before a sh block")
    return blocks[0]


def section(title: str) -> str:
    text = DOCS.read_text(encoding="utf-8")
    part = text.split(f"\n## {title}\n", 1)[1]
    return " ".join(part.split("\n## ", 1)[0].split())


def needs(case: unittest.TestCase) -> None:
    """Skip without the tools, or fail where WOUF_REQUIRE_OUTSIDE=1 says that they must be there."""
    missing = [tool for tool in NEEDED if not shutil.which(tool)]
    if not missing:
        return
    if os.environ.get("WOUF_REQUIRE_OUTSIDE") == "1":
        case.fail("WOUF_REQUIRE_OUTSIDE=1 and missing: " + ", ".join(missing))
    case.skipTest("needs " + ", ".join(missing))


class Outside(Counter):
    """A stored DSSE attestation (made by attest.store, the handler of `team attest make`), the recipe saved as a
    file, and a folder of its own whose PATH holds the four tools alone."""

    # Counter is skipped where ssh-keygen is missing; here `needs` decides, so that WOUF_REQUIRE_OUTSIDE=1 fails.
    __unittest_skip__ = False

    def setUp(self) -> None:
        needs(self)
        super().setUp()
        self.work = self.root / "outside"
        self.work.mkdir()
        tools = self.root / "tools"
        tools.mkdir()
        for name in TOOLS:
            if shutil.which(name):
                (tools / name).symlink_to(shutil.which(name))
        self.path = str(tools)
        self.script = self.root / "check.sh"
        self.script.write_text(recipe(), encoding="utf-8")
        self.keyline = public(self.key)
        self.fp = self.fingerprint(self.key)
        self.body = self.kept.body

    def check(self, file: Path | None = None, keyline: str | None = None, name: str = "werkstatt",
              fp: str | None = None, *more: str) -> subprocess.CompletedProcess:
        """The recipe as a stranger runs it: bash, an empty folder of their own, nothing of WOUF on the PATH."""
        for old in self.work.iterdir():
            old.unlink()
        args = [str(file or self.file), self.keyline if keyline is None else keyline, name,
                self.fp if fp is None else fp, *more]
        return subprocess.run([shutil.which("bash"), str(self.script), *args], cwd=self.work, capture_output=True,
                              text=True, env={"PATH": self.path, "HOME": str(self.work)})

    def ok(self, done: subprocess.CompletedProcess) -> None:
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def refused(self, done: subprocess.CompletedProcess, why: str) -> None:
        """Exit 1 with the one FAIL line of the check that refused (named, so that each check is pinned), and none of
        the three lines that tell what was signed."""
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertTrue(done.stderr.splitlines()[-1].startswith(f"FAIL {why}"), done.stderr)
        for value in (self.body["task"], self.body["change"]["tree"]):
            self.assertNotIn(value, done.stdout)

    def variant(self, change) -> Path:
        """A copy of the stored envelope with change(envelope) applied; written plainly, the recipe reads any JSON."""
        envelope = json.loads(self.file.read_bytes())
        change(envelope)
        path = self.root / f"variant-{len(list(self.root.glob('variant-*')))}.json"
        path.write_text(json.dumps(envelope), encoding="utf-8")
        return path

    def fingerprint(self, key: Path) -> str:
        return subprocess.check_output(["ssh-keygen", "-l", "-f", f"{key}.pub"], text=True).split()[1]

    def signed(self, statement: bytes, key: Path | None = None) -> Path:
        """An envelope of these Statement bytes with one entry: key (the team's) over their PAE under the v2
        namespace, as another program with the same key could sign them."""
        pae = b"DSSEv1 28 application/vnd.in-toto+json %d %b" % (len(statement), statement)
        entry = self.entry(outside_sig(key or self.key, pae, V2))
        return self.variant(lambda e: e.update(payload=base64.b64encode(statement).decode("ascii"),
                                               signatures=[entry]))

    def statement(self) -> bytes:
        return base64.b64decode(json.loads(self.file.read_bytes())["payload"])

    def entry(self, armor: bytes, keyid: str = "") -> dict:
        return {"keyid": keyid, "sig": base64.b64encode(armor).decode("ascii")}


class RecipeTest(Outside):
    def test_the_stored_attestation_verifies_and_the_payload_says_what_it_attests(self) -> None:
        done = self.check()
        self.ok(done)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[-3:], [f"task {self.body['task']}", f"landed {self.body['change']['landed']}",
                                      f"tree {self.body['change']['tree']}"])
        self.assertIn(f"ok key {self.fp}", done.stdout)
        self.assertEqual((self.work / "pae").read_bytes(), self.pae)  # the bytes the team signed

    def test_the_byte_length_holds_for_each_padding_of_the_payload(self) -> None:
        for blanks in range(3):  # JSON allows blanks after the value: three lengths, three paddings
            raw = self.statement() + b" " * blanks
            with self.subTest(padding=(-len(raw)) % 3):
                done = self.check(self.signed(raw))
                self.ok(done)
                self.assertEqual((self.work / "pae").read_bytes(), b"DSSEv1 28 application/vnd.in-toto+json %d %b"
                                 % (len(raw), raw))

    def test_payload_type_is_not_read_and_a_nul_or_a_final_newline_drops_out(self) -> None:
        """REL022 T-S, the documented limit: the PAE names the in-toto type whatever payloadType says, and bash command
        substitution drops a NUL and a final newline of the payload string, so the same bytes verify."""
        for label, change in (("another payloadType", lambda e: e.update(payloadType="text/plain")),
                              ("an empty payloadType", lambda e: e.update(payloadType="")),
                              ("a final newline", lambda e: e.update(payload=e["payload"] + "\n")),
                              ("a NUL", lambda e: e.update(payload=e["payload"][:8] + "\x00" + e["payload"][8:]))):
            with self.subTest(label):
                done = self.check(self.variant(change))
                self.ok(done)
                self.assertEqual((self.work / "pae").read_bytes(), self.pae)

    def test_a_signed_statement_of_another_kind_or_team_fails(self) -> None:
        body = json.loads(self.statement())
        for label, change in (("another predicate type", lambda b: b.update(predicateType="https://wouf.dev/receipt/v1")),
                              ("another team", lambda b: b["predicate"].update(team="other")),
                              ("no team", lambda b: b["predicate"].pop("team"))):
            changed = json.loads(json.dumps(body))
            change(changed)
            with self.subTest(label):
                self.refused(self.check(self.signed(json.dumps(changed).encode())), "statement:")

    def test_one_changed_payload_byte_fails(self) -> None:
        raw = base64.b64decode(json.loads(self.file.read_bytes())["payload"])
        for at in (0, len(raw) // 2, raw.index(self.body["change"]["tree"].encode()), len(raw) - 1):
            changed = bytearray(raw)
            changed[at] ^= 0x01
            with self.subTest(at=at):
                self.refused(self.check(self.variant(
                    lambda e: e.update(payload=base64.b64encode(bytes(changed)).decode("ascii")))), "signature:")
        self.refused(self.check(self.variant(lambda e: e.update(payload=e["payload"][:-4]))), "signature:")
        for label, change in (("a padding sign first", lambda p: "=" + p[1:]), ("a character outside base64",
                              lambda p: "%" + p[1:]), ("a length that is no multiple of 4", lambda p: p[4:-1]),
                              ("a line break", lambda p: p[:8] + "\n" + p[9:]), ("no payload", lambda p: "")):
            with self.subTest(label):
                self.refused(self.check(self.variant(lambda e: e.update(payload=change(e["payload"])))), "form:")

    def test_a_changed_signature_fails(self) -> None:
        other = keypair(self.root / "keys" / "other")
        armor = base64.b64decode(json.loads(self.file.read_bytes())["signatures"][0]["sig"])
        body = armor.split(b"\n")
        body[2] = body[2][:10] + (b"A" if body[2][10:11] != b"A" else b"B") + body[2][11:]
        for label, entries in (
                ("one armor character", [self.entry(b"\n".join(body))]),
                ("another key", [self.entry(outside_sig(other, self.pae, V2))]),
                ("the v1 namespace", [self.entry(outside_sig(self.key, self.pae, "wouf-receipt-v1"))]),
                ("the human namespace", [self.entry(outside_sig(self.key, self.pae, HUMAN))]),
                ("the payload without the PAE", [self.entry(outside_sig(
                    self.key, base64.b64decode(json.loads(self.file.read_bytes())["payload"]), V2))]),
                ("no entry", []),
                ("not base64", [{"keyid": "", "sig": "%%%"}])):
            with self.subTest(label):
                self.refused(self.check(self.variant(lambda e: e.update(signatures=entries))), "signature:")

    def test_another_key_or_another_fingerprint_fails(self) -> None:
        other = keypair(self.root / "keys" / "other")
        theirs = self.fingerprint(other)
        word = self.keyline.split()[1]
        for label, keyline, fp, why in (
                ("another key with its own fingerprint", public(other), theirs, "signature:"),
                ("another key, the team's fingerprint", public(other), self.fp, "key: its fingerprint"),
                ("the team's key, another fingerprint", self.keyline, theirs, "key: its fingerprint"),
                ("a fingerprint changed in one character", self.keyline, self.fp[:-1] + "AB"[self.fp[-1] == "A"],
                 "key: its fingerprint"),
                # REL022 T-S: the comparison is of strings, never of a pattern ([[ == ]] would take these).
                ("a pattern for the fingerprint", self.keyline, "SHA256:*", "key: its fingerprint"),
                ("a glob character in the fingerprint", self.keyline, self.fp[:-1] + "?", "key: its fingerprint"),
                ("no fingerprint", self.keyline, "", "fingerprint:"),
                ("a fingerprint of another form", self.keyline, self.fp.replace("SHA256:", "MD5:"), "fingerprint:"),
                ("another key on the first line", public(other) + "\n" + self.keyline, self.fp, "key: its fingerprint"),
                ("a certificate authority", "cert-authority " + self.keyline, self.fp, "key: not an ssh-ed25519"),
                ("another key type", "ssh-rsa " + word, self.fp, "key: not an ssh-ed25519"),
                ("a key word of another type", "ssh-ed25519 AAAAB3NzaC1yc2E" + word[15:], self.fp,
                 "key: not an Ed25519 key"),
                ("a character outside base64", "ssh-ed25519 " + word[:-1] + "%", self.fp, "key: not base64"),
                ("a key word cut short", "ssh-ed25519 " + word[:-1], self.fp, "key: not the length"),
                ("a key word too long", "ssh-ed25519 " + word + "A", self.fp, "key: not the length"),
                ("no key", "", self.fp, "key: not an ssh-ed25519")):
            with self.subTest(label):
                self.refused(self.check(keyline=keyline, fp=fp), why)
        # A comment after the key, and lines after the first, are dropped.
        self.ok(self.check(keyline=self.keyline + " someone@example.org\n" + public(other)))

    def test_the_name_is_the_one_the_body_names_and_a_plain_one(self) -> None:
        for name in ("werkstatt2", "Werkstatt", "-x"):  # the signature holds; the Statement names another team
            with self.subTest(name=name):
                self.refused(self.check(name=name), "statement:")
        for name in ("*", "werkstatt,other", 'werkstatt namespaces="x"', "", "werk\nstatt", "werkstatt "):
            with self.subTest(name=name):
                self.refused(self.check(name=name), "name:")

    def test_a_0_2_1_file_is_refused_with_the_way_it_is_checked(self) -> None:
        self.file.unlink()
        self.git("notes", "--ref=refs/notes/wouf-receipts", "remove", self.landed)
        self.make_v1()
        done = self.check()
        self.refused(done, "form: not a DSSE envelope")
        self.assertIn("0.2.1", done.stderr)

    def test_each_entry_is_tried_and_keyid_and_place_mean_nothing(self) -> None:
        team = json.loads(self.file.read_bytes())["signatures"][0]
        other = keypair(self.root / "keys" / "other")
        for label, entries in (
                ("junk first", [{"keyid": "", "sig": "bm8="}, team]),
                ("another key's entry first", [self.entry(outside_sig(other, self.pae, V2), "team"), team]),
                ("a keyid that claims to be someone", [{**team, "keyid": "SHA256:" + "A" * 43}])):
            with self.subTest(label):
                self.ok(self.check(self.variant(lambda e: e.update(signatures=entries))))

    def test_the_recipe_names_no_wouf_command_and_runs_under_set_eu(self) -> None:
        text = recipe()
        self.assertEqual(text.splitlines()[0], "set -eu")
        self.assertNotIn("python", text.lower())
        # "team" only as the key the jq filter reads (.predicate.team), never as a word of its own.
        self.assertEqual(re.findall(r"(?<![.\w])team", text, flags=re.I), [])
        code = re.sub(r"#.*", "", text)
        words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_-]*", code))
        for word in ("eval", "source", "exec", "trap", "curl", "wget", "git"):
            self.assertNotIn(word, words)
        self.assertIsNone(re.search(r"(^|[;&|(]\s*)\.\s", code, flags=re.M))  # no `. file`
        calls = re.findall(r"ssh-keygen ([^\n]*)", code)
        self.assertEqual(len(calls), 2, calls)
        self.assertRegex(calls[0], r"^-l -f signer\.pub\)$")
        self.assertRegex(calls[1], r'^-Y verify -f "\$signers" -I "\$principal" -n "\$namespace" -s sig "\$@" < pae ')
        # The one verify call takes its namespace from the two calls of `tried`, and they name only these two; the
        # person's is checked at the body's time.
        self.assertEqual(re.findall(r"^ *tried \S+ \S+ (.*?) \|\|$", code, flags=re.M),
                         [V2, HUMAN + ' -O verify-time="$at"'])


class CountersignedTest(Outside):
    """A countersigned file: two entries. The team's is found by trying each; the person's only with both options."""

    def setUp(self) -> None:
        super().setUp()
        self.add()
        self.assertEqual(len(self.entries()), 2)

    def test_the_team_signature_is_found_among_the_entries(self) -> None:
        done = self.check()
        self.ok(done)
        self.assertNotIn("countersign", done.stdout)
        swapped = self.variant(lambda e: e.update(signatures=e["signatures"][::-1]))
        self.ok(self.check(swapped))

    def test_a_person_of_your_signers_file_countersigned(self) -> None:
        done = self.check(None, None, "werkstatt", None, str(self.trust), "owner")
        self.ok(done)
        self.assertIn("ok countersignature", done.stdout)
        swapped = self.variant(lambda e: e.update(signatures=e["signatures"][::-1]))
        self.ok(self.check(swapped, None, "werkstatt", None, str(self.trust), "owner"))

    def test_no_countersignature_of_that_person_fails(self) -> None:
        stranger = keypair(self.root / "keys" / "stranger")
        theirs = self.signers_of("owner", stranger)
        team_as_person = self.signers_of("owner", self.key)
        alone = self.variant(lambda e: e.update(signatures=e["signatures"][:1]))
        none = "countersignature: no entry"
        for label, args, why in (
                ("another name", (None, str(self.trust), "someone"), none),
                ("a file that lists another key", (None, str(theirs), "owner"), none),
                ("the team's key listed as the person", (alone, str(team_as_person), "owner"), none),
                ("no countersignature", (alone, str(self.trust), "owner"), none),
                ("no such file", (None, str(self.root / "nowhere"), "owner"), none),
                ("a file and no name", (None, str(self.trust), ""), "countersignature: give"),
                ("a name and no file", (None, "", "owner"), "countersignature: give"),
                ("a pattern for a name", (None, str(self.trust), "*"), "countersignature: one plain name"),
                ("two names", (None, str(self.trust), "owner,someone"), "countersignature: one plain name")):
            file, people, person = args
            with self.subTest(label):
                self.refused(self.check(file, None, "werkstatt", None, people, person), why)

    def test_the_countersignature_is_checked_at_the_bodys_time(self) -> None:
        """The body says 2026-11-07: a key valid only before 2026-12-01 counts, one valid only from 2026-11-08 not."""
        then = self.signers_of("owner", self.human, options=f'namespaces="{HUMAN}",valid-before="20261201Z"')
        self.ok(self.check(None, None, "werkstatt", None, str(then), "owner"))
        later = self.signers_of("owner", self.human, options=f'namespaces="{HUMAN}",valid-after="20261108Z"')
        self.refused(self.check(None, None, "werkstatt", None, str(later), "owner"), "countersignature: no entry")

    def test_after_a_resign_the_countersignature_is_checked_at_resigned_at(self) -> None:
        """REL022 T-S: signed_at says 2026-11-07, resigned_at 2026-11-08 09:30; the recipe takes resigned_at."""
        self.resign()
        raw = self.statement()
        self.add(outside_sig(self.human, b"DSSEv1 28 application/vnd.in-toto+json %d %b" % (len(raw), raw)))
        self.assertEqual(len(self.entries()), 2)
        for label, valid, done in (("a key valid from 2026-11-08 counts", 'valid-after="20261108Z"', self.ok),
                                   ("a key valid before 2026-11-08 does not", 'valid-before="20261108Z"',
                                    lambda d: self.refused(d, "countersignature: no entry"))):
            people = self.signers_of("owner", self.human, options=f'namespaces="{HUMAN}",{valid}')
            with self.subTest(label):
                done(self.check(None, None, "werkstatt", None, str(people), "owner"))

    def test_verify_prints_the_countersignature_lines_between_signature_and_subject(self) -> None:
        """What the docs tell a script that parses `team attest verify`."""
        for args, wanted in (((), "note: countersignature present"), (("--human-signers", str(self.trust)),
                                                                       "ok countersignature: key ")):
            code, out = self.verify(*args)
            self.assertEqual(code, 0, out)
            lines = out.splitlines()
            first = [i for i, line in enumerate(lines) if line.startswith("ok signature")]
            subject = [i for i, line in enumerate(lines) if line.startswith("ok subject")]
            mine = [i for i, line in enumerate(lines) if line.startswith(wanted)]
            self.assertEqual((len(first), len(subject), len(mine)), (1, 1, 1), out)
            self.assertLess(first[0], mine[0])
            self.assertLess(mine[0], subject[0])
            self.assertEqual(lines[-1].split()[:2], ["verified", self.landed[:12]], out)


class RequireTest(unittest.TestCase):
    def test_with_the_variable_a_missing_tool_fails_and_without_it_skips(self) -> None:
        for tool in ("jq", "ssh-keygen"):
            gone = mock.patch.object(shutil, "which", side_effect=lambda name, t=tool: None if name == t else "/x")
            with self.subTest(tool=tool), gone, mock.patch.dict(os.environ, {"WOUF_REQUIRE_OUTSIDE": "1"}):
                with self.assertRaises(self.failureException):
                    needs(self)
            with self.subTest(tool=tool), gone, mock.patch.dict(os.environ, {"WOUF_REQUIRE_OUTSIDE": ""}):
                with self.assertRaises(unittest.SkipTest):
                    needs(self)


class DocsTest(unittest.TestCase):
    def test_the_section_says_what_the_check_proves_and_what_not(self) -> None:
        text = section(SECTION)
        for words in ("jq", "base64", "printf", "ssh-keygen", "`set -eu`", "fingerprint", "outside the repository",
                      "transparency log", "cosign", "cannot check an SSH signature", "`keyid`", "each entry",
                      "countersigned", "`wouf-receipt-v2-human`", "both", 'namespaces="wouf-receipt-v1,wouf-receipt-v2"',
                      "0.2.1", "this key signed these bytes", "`--human-signers`"):
            self.assertIn(words, text, words)

    def test_every_verify_call_the_page_shows_names_the_commit_by_id_and_pins_the_key(self) -> None:
        calls = [line for line in DOCS.read_text(encoding="utf-8").splitlines()
                 if line.startswith("team attest verify ")]
        self.assertGreaterEqual(len(calls), 3)
        for call in calls:
            self.assertIn("--key SHA256:", call)
            target = call.split()[3]
            if not re.fullmatch(r"<[A-Za-z ]+>|[A-Z]+", target):  # not a commit id: an explicit file path and --commit
                self.assertTrue(target.startswith(("./", "receipts/")), call)
                self.assertIn("--commit <", call)

    def test_scripts_are_told_where_the_countersignature_lines_are(self) -> None:
        text = section("Offline verification and limits")
        self.assertIn("between `ok signature` and `ok subject`", text)
        self.assertIn("first two words of the final line", text)


class WorkflowTest(unittest.TestCase):
    """The CI job `interop`: host-executed configuration, so pinned here word by word where it matters."""

    def job(self) -> str:
        text = WORKFLOW.read_text(encoding="utf-8")
        part = text.split("\n  interop:\n", 1)[1]
        return re.split(r"\n  [a-z][a-z0-9_-]*:\n", part, maxsplit=1)[0]

    def test_the_job_runs_the_three_modules_and_fails_on_a_skip(self) -> None:
        job = self.job()
        self.assertIn("python3 -m unittest tests.test_dsse_outside tests.test_dsse_sign tests.test_verify "
                      "tests.test_wouf_verify -v", job)
        self.assertRegex(job, r"WOUF_REQUIRE_OUTSIDE: ['\"]?1['\"]?\n")
        self.assertIn("permissions:\n      contents: read\n", job)
        self.assertIn("skipped", job)
        self.assertIn("exit 1", job)

    def test_the_job_holds_no_secret_and_downloads_nothing(self) -> None:
        job = self.job()
        for word in ("secrets.", "curl", "wget", "apt-get", "pip", "setup-python", "GITHUB_TOKEN", "github.token"):
            self.assertNotIn(word, job)
        self.assertEqual(re.findall(r"uses: (\S+)", job), [re.findall(r"uses: (actions/checkout\S+)", job)[0]])
        self.assertIn("persist-credentials: false", job)


if __name__ == "__main__":
    unittest.main()
