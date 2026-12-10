"""Tests for `team attest countersign` (REL022 T-M): the holder of a human Ed25519 key adds a second signature, made
outside WOUF, over the bytes the team signed. `--payload` prints those bytes (the PAE of the stored DSSE attestation)
and writes nothing; `--sig FILE --signer NAME --signers FILE` adds one signatures entry when ssh-keygen verifies FILE
over them under the namespace wouf-receipt-v2-human, and file, note and the event receipt.countersigned hold one set of
bytes. A real git repository and real ssh-keygen keys (test_receipt_store's fixture); the person's signature is made
here by ssh-keygen itself, as a person makes it, never by a WOUF function."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from test_receipt import keypair, public
from test_receipt_build import TASK
from test_receipt_store import FIRST, LATER, NOTES, Store

from teamlib import attest, core, intoto, receipt, verify  # noqa: E402
from support import isolate_wouf_env  # noqa: E402

HUMAN, V2, V1, A2A = "wouf-receipt-v2-human", "wouf-receipt-v2", "wouf-receipt-v1", "wouf-a2a"
MARK = "Zq7marker-keyid"  # a keyid no command may print or read
TEAM_CLI = Path(__file__).resolve().parents[1] / ".agents" / "bin" / "team"


def setUpModule() -> None:
    isolate_wouf_env()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def cj(value) -> bytes:
    """The canonical form, made with the SPEC's own formula (not the module's)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def outside_sig(key: Path, data: bytes, namespace: str = HUMAN, *more: str) -> bytes:
    """An armored SSH signature as a person makes it in their own terminal."""
    return subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(key), "-n", namespace, *more], input=data,
                          capture_output=True, check=True).stdout


@unittest.skipUnless(shutil.which("ssh-keygen"), "needs OpenSSH's ssh-keygen (8.7 or newer) for -Y sign and verify")
class Counter(Store):
    """A stored DSSE attestation of the landed commit, and a person (owner) with a key and a signers file outside the
    project and the team folder."""

    def setUp(self) -> None:
        super().setUp()
        self.make()
        self.data = self.file.read_bytes()
        self.kept = intoto.read(self.data)
        self.pae = self.kept.signed
        self.human = keypair(self.root / "keys" / "human")
        self.trust = self.signers_of("owner", self.human)

    # ------------------------------------------------------------ the person's side

    def signers_of(self, name: str, *keys: Path, options: str = f'namespaces="{HUMAN}"') -> Path:
        path = self.root / f"people-{len(list(self.root.glob('people-*')))}"
        path.write_text("".join(f"{name} {options} {public(key)}\n" for key in keys))
        return path

    def sig_file(self, data: bytes) -> Path:
        path = self.root / f"sig-{len(list(self.root.glob('sig-*')))}"
        path.write_bytes(data)
        return path

    # ------------------------------------------------------------ calls

    def add(self, sig: bytes | None = None, name: str = "owner", trust=None, sig_path=None) -> str:
        sig = outside_sig(self.human, self.pae) if sig is None else sig
        o = {"--sig": str(sig_path or self.sig_file(sig)), "--signer": name, "--signers": str(trust or self.trust),
             "--repo": None}
        return attest.countersign(self.ini, self.landed, o)

    def run_cmd(self, *args: str) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(attest, "config", return_value=self.ini):
            try:
                code = attest.do_receipt(list(args))
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def verify(self, *args: str) -> tuple:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = verify.do_verify([self.landed, "--repo", str(self.repo), "--signers", str(self.signers(self.key)),
                                     *args])
        return code, out.getvalue()

    # ------------------------------------------------------------ what is stored

    def state(self) -> tuple:
        """Every byte a store command could change: the files of the team folder and the notes ref."""
        files = {str(path.relative_to(self.team)): path.read_bytes() for path in sorted(self.team.rglob("*"))
                 if path.is_file() and "state.sqlite" not in path.name}
        return files, self.notes_head(), self.note()

    def record(self, data: bytes, kind: str = "receipt.signed") -> None:
        """data as the stored attestation the lead's newest event records: file, note, event."""
        self.file.write_bytes(data)
        self.git("notes", f"--ref={NOTES}", "add", "-f", "-F", str(self.file), self.landed)
        attest.receipt_event(kind, intoto.read(data).body, data)

    def refused_unchanged(self, call, text: str) -> None:
        before = self.state()
        self.refused(call, text)
        self.assertEqual(self.state(), before)

    def entries(self) -> list:
        return json.loads(self.file.read_bytes())["signatures"]


class PayloadTest(Counter):
    def test_payload_prints_the_pae_of_the_stored_attestation_and_writes_nothing(self) -> None:
        before = self.state()
        code, out, err = self.run_cmd("countersign", self.landed, "--payload")
        self.assertEqual((code, err), (0, ""))
        raw = base64.b64decode(json.loads(self.data)["payload"])
        self.assertEqual(out.encode("ascii"), b"DSSEv1 28 application/vnd.in-toto+json %d %b" % (len(raw), raw))
        self.assertEqual(out.encode("ascii"), self.pae)  # exactly: no newline follows
        self.assertEqual(self.state(), before)

    def test_the_command_line_prints_those_bytes_under_both_names(self) -> None:
        env = {k: v for k, v in os.environ.items() if not k.startswith("WOUF_")}
        before = self.state()
        for name in ("attest", "receipt"):
            done = subprocess.run([sys.executable, str(TEAM_CLI), name, "countersign", self.landed, "--payload"],
                                  capture_output=True, timeout=120, env={**env, "WOUF_TEAM_DIR": str(self.team)})
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, self.pae, b""))
        self.assertEqual(self.state(), before)
        # What a person signs from that output verifies as a countersignature.
        self.assertIn("countersignature added", self.add(outside_sig(self.human, done.stdout)))

    def test_a_v1_file_is_refused_in_one_line(self) -> None:
        self.file.unlink()
        self.git("notes", f"--ref={NOTES}", "remove", self.landed)
        self.make_v1()
        before = self.state()
        code, out, err = self.run_cmd("countersign", self.landed, "--payload")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn("0.2.1 form", err)
        self.assertIn("refused", err)
        self.assertEqual(self.state(), before)
        self.refused_unchanged(self.add, "0.2.1 form")

    def test_payload_without_a_stored_or_with_an_unrecorded_file_is_refused(self) -> None:
        forged = intoto.envelope(intoto.payload({**self.kept.body, "repo": "forged"}), self.kept.signatures)
        self.file.write_bytes(forged)
        code, out, err = self.run_cmd("countersign", self.landed, "--payload")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("not the one the lead's newest attestation event records", err)
        self.file.unlink()
        code, out, err = self.run_cmd("countersign", self.landed, "--payload")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("no stored attestation", err)
        for sha in ("abc", self.landed.upper(), "../" + self.landed, "a\nb", "a\x1b[2Kb"):
            code, out, err = self.run_cmd("countersign", sha, "--payload")
            self.assertEqual((code, out, len(err.splitlines())), (1, "", 1))
            self.assertNotIn("\x1b", err)

    def test_bytes_the_secret_mask_would_change_are_not_printed(self) -> None:
        with mock.patch.object(attest, "KNOWN", [self.landed]):
            code, out, err = self.run_cmd("countersign", self.landed, "--payload")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("secret mask", err)


class AddTest(Counter):
    def test_one_entry_is_added_and_payload_and_team_signature_stay_equal(self) -> None:
        said = self.add()
        data = self.file.read_bytes()
        old, new = json.loads(self.data), json.loads(data)
        self.assertEqual((new["payload"], new["payloadType"]), (old["payload"], old["payloadType"]))
        self.assertEqual(len(new["signatures"]), 2)
        self.assertIn(old["signatures"][0], new["signatures"])  # the team's entry, byte for byte
        [added] = [entry for entry in new["signatures"] if entry not in old["signatures"]]
        self.assertEqual(added["keyid"], "")
        kept = intoto.read(data)  # T-L's one reader takes it
        self.assertEqual((kept.body, kept.signed), (self.kept.body, self.pae))
        self.assertEqual(data, intoto.envelope(intoto.payload(kept.body), kept.signatures))
        self.assertEqual(data, cj(new) + b"\n")
        # The added entry is the person's signature over the PAE under the human namespace and nothing else.
        armor = base64.b64decode(added["sig"]).decode("ascii")
        self.assertIsNotNone(receipt.signer_of(self.pae, armor, "owner", HUMAN, FIRST, self.trust))
        wide = self.signers_of("werkstatt", self.human, self.key, options="")  # every namespace, both keys
        for namespace in (V2, V1, A2A):
            self.assertIsNone(receipt.signer_of(self.pae, armor, "werkstatt", namespace, FIRST, wide))
        self.assertEqual(self.note(), data)
        self.assertEqual(self.receipt_events(), [self.event_of("receipt.signed", self.data),
                                                 self.event_of("receipt.countersigned", data)])
        self.assertIn("countersignature added", said)
        self.assertIn("receipt.countersigned", said)

    def test_a_countersigned_file_has_exactly_one_team_entry_and_still_verifies(self) -> None:
        self.assertEqual(self.verify()[0], 0)
        self.add()
        kept = self.well_signed(self.file.read_bytes(), self.key)  # team_key: exactly one entry verifies as the team's
        team = [entry for entry in kept.signatures
                if receipt.signer_of(self.pae, intoto.armor_of(entry), "werkstatt", V2, FIRST, self.signers(self.key))]
        self.assertEqual(len(team), 1)
        # Even a signers file that lists the person's key for the team under every namespace finds one team entry.
        wide = self.signers_of("werkstatt", self.human, self.key, options="")
        self.assertIsNotNone(intoto.team_key(kept, wide))
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertIn("verified", out.splitlines()[-1])
        env = {k: v for k, v in os.environ.items() if not k.startswith("WOUF_")}
        for words in (("attest", "verify"), ("verify",)):  # the command line, under both names
            done = subprocess.run([sys.executable, str(TEAM_CLI), *words, self.landed, "--repo", str(self.repo),
                                   "--signers", str(self.signers(self.key))], capture_output=True, text=True,
                                  timeout=120, env={**env, "WOUF_TEAM_DIR": str(self.team)})
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.verify("--key", self.fingerprint(self.key))[0], 0)
        self.assertEqual(self.verify("--key", self.fingerprint(self.human))[0], 1)  # never the countersigner's key

    def fingerprint(self, key: Path) -> str:
        return subprocess.check_output(["ssh-keygen", "-l", "-f", f"{key}.pub"], text=True).split()[1]

    def test_a_signature_under_another_namespace_is_refused(self) -> None:
        open_line = self.signers_of("owner", self.human, options="")  # a line that allows every namespace
        for namespace in (V1, V2, A2A, "file", HUMAN + "x"):
            for trust in (self.trust, open_line):
                with self.subTest(namespace=namespace, trust=trust.name):
                    sig = outside_sig(self.human, self.pae, namespace)
                    self.refused_unchanged(lambda: self.add(sig, trust=trust), "no signature over the attestation")

    def test_the_teams_own_key_is_refused(self) -> None:
        sig = outside_sig(self.key, self.pae)  # made here with the test's key file; WOUF has no such path
        for trust in (self.signers_of("owner", self.key), self.signers_of("owner", self.key, options=""),
                      self.signers_of("werkstatt", self.key, options="")):
            with self.subTest(trust=trust.read_text()[:30]):
                name = trust.read_text().split()[0]
                self.refused_unchanged(lambda: self.add(sig, name=name, trust=trust), "the team's own key")

    def test_a_signature_over_other_bytes_is_refused(self) -> None:
        raw = intoto.payload(self.kept.body)
        other = intoto.payload({**self.kept.body, "repo": "other"})
        for name, data in (("the payload alone", raw), ("the stored file", self.data),
                           ("one more byte", self.pae + b"\n"), ("nothing", b""),
                           ("another body", intoto.pae(b"application/vnd.in-toto+json", other))):
            with self.subTest(name=name):
                self.refused_unchanged(lambda: self.add(outside_sig(self.human, data)),
                                       "no signature over the attestation")

    def test_only_a_plain_ed25519_line_for_the_named_signer_counts(self) -> None:
        ecdsa = keypair(self.root / "keys" / "ecdsa", "ecdsa")
        rsa = keypair(self.root / "keys" / "rsa", "rsa")
        other = keypair(self.root / "keys" / "other")
        cases = (
            ("an ecdsa key", outside_sig(ecdsa, self.pae), self.signers_of("owner", ecdsa)),
            ("an rsa key", outside_sig(rsa, self.pae), self.signers_of("owner", rsa)),
            ("a cert-authority line", None, self.signers_of("owner", self.human, options="cert-authority")),
            ("a CERT-AUTHORITY line", None, self.signers_of("owner", self.human,
                                                             options=f'CERT-AUTHORITY,namespaces="{HUMAN}"')),
            ("a key the file does not list", outside_sig(other, self.pae), self.trust),
            ("a line for another name", None, self.signers_of("someone", self.human)),
            ("a line for another namespace", None, self.signers_of("owner", self.human, options=f'namespaces="{V2}"')),
            ("a line no longer valid at the attestation's time", None,
             self.signers_of("owner", self.human, options='valid-before="20260101"')),
            ("a line valid only after the attestation's time", None,  # the body's time counts, not today's
             self.signers_of("owner", self.human, options='valid-after="20261108"')),
            ("an empty file", None, self.signers_of("owner")),
        )
        for name, sig, trust in cases:
            with self.subTest(name=name):
                self.refused_unchanged(lambda: self.add(sig, trust=trust), "no signature over the attestation")
        self.refused_unchanged(lambda: self.add(trust=self.root / "absent"), "--signers names no file")
        self.refused_unchanged(lambda: self.add(trust=self.root), "--signers names no file")
        loop = self.root / "loop"
        loop.symlink_to(loop)
        long_name = self.root / ("n" * 300)
        for path in (loop, long_name, self.root / "absent" / "file", Path(str(self.trust) + "/x")):
            with self.subTest(path=str(path)[-20:]):
                self.refused_unchanged(lambda: self.add(trust=path), "--signers ")
        large = self.root / "large"
        large.write_text(self.trust.read_text() + "#" * (1024 * 1024))
        self.refused_unchanged(lambda: self.add(trust=large), "--signers is over 1024 KiB")

    def test_a_signers_file_inside_the_project_or_the_team_folder_is_refused(self) -> None:
        text = self.trust.read_text()
        inside_team = self.team / "people"
        inside_team.write_text(text)
        inside_project = self.repo / "people"
        inside_project.write_text(text)
        link_out = self.root / "link-to-team"  # written outside, resolves into the team folder
        link_out.symlink_to(inside_team)
        link_in = self.team / "link-out"  # written inside the team folder, resolves outside
        link_in.symlink_to(self.trust)
        folder_link = self.root / "team-link"
        folder_link.symlink_to(self.team, target_is_directory=True)
        with mock.patch.object(core, "PROJECT", self.repo):
            for path in (inside_team, inside_project, link_out, link_in, folder_link / "people",
                         self.root / "x" / ".." / "team" / "people"):
                with self.subTest(path=str(path)):
                    self.refused_unchanged(lambda: self.add(trust=path), "--signers must be outside")
            # The same file outside both is taken, also under a name that only passes through the team folder.
            self.assertIn("countersignature added", self.add(trust=self.team / ".." / self.trust.name))

    def test_the_tripwire_asks_git_nothing(self) -> None:
        calls = []
        real = subprocess.run

        def seen(command, *args, **kwargs):
            calls.append(list(command))
            return real(command, *args, **kwargs)
        inside = self.team / "people"
        inside.write_text(self.trust.read_text())
        sig = outside_sig(self.human, self.pae)
        with mock.patch.object(subprocess, "run", seen):
            self.refused(lambda: self.add(sig, trust=inside), "--signers must be outside")
        self.assertEqual(calls, [])

    def test_a_duplicate_is_refused(self) -> None:
        first = outside_sig(self.human, self.pae)
        self.add(first)
        again = outside_sig(self.human, self.pae, HUMAN, "-O", "hashalg=sha256")  # the same key, another signature
        self.assertNotEqual(first, again)
        lines = first.decode().splitlines()
        rewrapped = "\n".join([lines[0], "".join(lines[1:-1])[:40], "".join(lines[1:-1])[40:], lines[-1]]) + "\n"
        both = self.signers_of("other", self.human)  # the same key under another name
        for name, call in (("the same file", lambda: self.add(first)), ("a second signature of that key",
                                                                        lambda: self.add(again)),
                           ("the same signature wrapped anew", lambda: self.add(rewrapped.encode())),
                           ("the same key under another name", lambda: self.add(again, name="other", trust=both))):
            with self.subTest(name=name):
                self.refused_unchanged(call, "has countersigned this attestation already")
        self.assertEqual(len(self.entries()), 2)

    def test_four_entries_are_the_most(self) -> None:
        people = [keypair(self.root / "keys" / f"person{n}") for n in range(4)]
        trust = self.signers_of("owner", *people)
        for count, key in enumerate(people[:3], 2):
            self.add(outside_sig(key, self.pae), trust=trust)
            self.assertEqual(len(self.entries()), count)
            self.assertEqual(self.verify()[0], 0)
        self.refused_unchanged(lambda: self.add(outside_sig(people[3], self.pae), trust=trust),
                               "holds 4 signatures already")
        data = self.file.read_bytes()
        self.assertEqual([kind for kind, _, _ in self.receipt_events()],
                         ["receipt.signed", *["receipt.countersigned"] * 3])
        self.assertEqual(self.receipt_events()[-1], self.event_of("receipt.countersigned", data))
        self.assertIsNotNone(intoto.team_key(intoto.read(data), self.signers(self.key)))

    def padded(self, size: int) -> bytes:
        """The stored attestation with two entries that are nobody's signature, so large that one more entry, the
        person's signature, makes a file of exactly size bytes."""
        sig = b64(outside_sig(self.human, self.pae))
        value = json.loads(self.data)
        pads = [{"keyid": "", "sig": b64(b"a" * 30000)}, {"keyid": "", "sig": "eA=="}]
        value["signatures"] = [*value["signatures"], *pads]
        rest = size - len(cj({**value, "signatures": [*value["signatures"], {"keyid": "", "sig": sig}]}) + b"\n") + 4
        for keyid in range(4):  # base64 grows four characters at a time: the keyid takes the remainder
            if (rest - keyid) % 4 == 0:
                pads[1].update(keyid="k" * keyid, sig=b64(b"x" * ((rest - keyid) // 4 * 3)))
                return cj(value) + b"\n"
        raise AssertionError("no file of that size")

    def test_the_cap_of_128_kib_holds_with_four_signatures(self) -> None:
        cap = intoto.MAX_ENVELOPE
        self.assertEqual(cap, 128 * 1024)
        self.record(self.padded(cap + 1))
        self.refused_unchanged(self.add, "over 128 KiB")
        self.record(self.padded(cap))
        self.add()
        data = self.file.read_bytes()
        self.assertEqual((len(data), len(self.entries())), (cap, 4))
        self.assertEqual(self.note(), data)
        self.assertEqual(intoto.read(data).signed, self.pae)
        self.assertEqual(self.verify()[0], 0)

    def test_keyid_and_place_of_an_entry_are_never_read(self) -> None:
        value = json.loads(self.data)
        team = {**value["signatures"][0], "keyid": MARK}
        noise = {"keyid": "team " + MARK, "sig": b64(b"nobody's signature")}
        self.record(cj({**value, "signatures": [noise, team]}) + b"\n")  # the team's entry is not the first
        code, out, err = self.run_cmd("countersign", self.landed, "--sig", str(self.sig_file(
            outside_sig(self.human, self.pae))), "--signer", "owner", "--signers", str(self.trust))
        self.assertEqual(code, 0, err)
        self.assertNotIn(MARK, out + err)
        entries = self.entries()
        self.assertEqual(entries[:2], [noise, team])  # carried as stored, and the new entry names no key
        self.assertEqual(entries[2]["keyid"], "")
        self.assertEqual(self.verify()[0], 0)
        self.assertNotIn(MARK, self.verify()[1])
        # A person's signature that stands first is no team entry either.
        self.record(cj({**value, "signatures": [entries[2], team]}) + b"\n")
        self.refused_unchanged(self.add, "has countersigned this attestation already")
        other = keypair(self.root / "keys" / "second")
        self.add(outside_sig(other, self.pae), trust=self.signers_of("owner", other))
        self.assertEqual(self.verify()[0], 0)

    def test_the_signature_file_is_hostile_input(self) -> None:
        good = outside_sig(self.human, self.pae)
        body = b"".join(good.splitlines()[1:-1])
        huge = self.root / "huge"
        with huge.open("wb") as stream:
            stream.truncate(1 << 30)  # sparse: a read of all of it would take a gigabyte
        cases = (b"", b"\n", good[:-30], good + good, good.replace(b"SSH SIGNATURE", b"PGP SIGNATURE"),
                 b"x" + good, good + b"x", good.replace(b"\n", b"\r\n"), "ü".encode() + good, b"\0" + good,
                 b"-----BEGIN SSH SIGNATURE-----\n" + body * 40 + b"\n-----END SSH SIGNATURE-----\n",
                 json.dumps({"sig": good.decode()}).encode(), b" " * 4097, b"A" * 5000)
        for data in cases:
            with self.subTest(data=data[:40]):
                self.refused_unchanged(lambda: self.add(data), "--sig holds no armored SSH signature")
        self.refused_unchanged(lambda: self.add(sig_path=huge), "--sig holds no armored SSH signature")
        loop = self.root / "loop"
        loop.symlink_to(loop)
        for path in (self.root / "absent", self.root, Path(os.devnull), loop, self.root / ("n" * 300)):
            with self.subTest(path=str(path)):
                self.refused_unchanged(lambda: self.add(sig_path=path), "--sig names no plain file")
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        self.refused_unchanged(lambda: self.add(sig_path=fifo), "--sig names no plain file")  # never opened: no wait

    def test_the_signature_is_checked_at_the_time_the_body_states(self) -> None:
        self.assertEqual(self.kept.body["signed_at"], FIRST)  # 2026-11-07; the time of a countersignature is not kept
        window = self.signers_of("owner", self.human, options='valid-after="20261107",valid-before="20261108"')
        self.assertIn("countersignature added", self.add(trust=window))

    def test_the_signer_name_is_one_plain_name(self) -> None:
        for name in ("", "*", "own*", "owner,other", "!owner", "owner other", '"owner"', "o" * 101, "-owner", "ö"):
            with self.subTest(name=name):
                self.refused_unchanged(lambda: self.add(name=name), "--signer takes one name")
        mail = self.signers_of("owner@example.org", self.human)
        self.assertIn("countersignature added", self.add(name="owner@example.org", trust=mail))

    def test_only_the_recorded_file_with_its_note_and_the_current_key_is_countersigned(self) -> None:
        forged = intoto.envelope(intoto.payload({**self.kept.body, "repo": "forged"}), self.kept.signatures)
        self.file.write_bytes(forged)
        self.refused_unchanged(self.add, "not the one the lead's newest attestation event records")
        self.file.write_bytes(self.data)
        self.git("notes", f"--ref={NOTES}", "add", "-f", "-m", "replaced", self.landed)
        self.refused_unchanged(self.add, "the attestation note on the landed commit is not the stored file")
        self.git("notes", f"--ref={NOTES}", "remove", self.landed)  # a missing note is added with the new bytes
        self.use_key(keypair(self.root / "keys" / "rotated"))
        self.refused_unchanged(self.add, "not signed by the current key")
        self.use_key(None)
        self.refused_unchanged(self.add, "set [federation] signing_key")
        self.use_key(self.key)
        self.add()
        self.assertEqual(self.note(), self.file.read_bytes())
        self.file.unlink()
        self.refused(self.add, "no stored attestation")

    def test_a_note_that_cannot_be_written_leaves_the_stored_file_as_it_was(self) -> None:
        def failing(*args, **kwargs):
            raise receipt.Refused("git notes add failed for the attestation note")
        with mock.patch.object(attest, "add_note", failing):
            self.refused_unchanged(self.add, "git notes add failed")
        self.assertIn("unchanged", self.make(at=LATER))

    def test_the_store_lock_is_held_while_it_writes_and_payload_takes_none(self) -> None:
        held = []
        real_lock, real_write = attest.receipts_lock, attest.write_receipt

        @contextlib.contextmanager
        def lock():
            with real_lock() as handle:
                held.append("in")
                yield handle
                held.append("out")

        def write(*args, **kwargs):
            held.append("write")
            return real_write(*args, **kwargs)
        with mock.patch.object(attest, "receipts_lock", lock), mock.patch.object(attest, "write_receipt", write):
            self.add()
            self.assertEqual(held, ["in", "write", "out"])
            self.assertEqual(self.run_cmd("countersign", self.landed, "--payload")[0], 0)
            self.assertEqual(held, ["in", "write", "out"])

    def test_no_function_of_the_pack_signs_while_a_countersignature_is_stored(self) -> None:
        with mock.patch.object(receipt, "armored", side_effect=AssertionError("signed")), \
                mock.patch.object(receipt.signer(), "sign", side_effect=AssertionError("signed")):
            self.add()
        self.assertEqual(len(self.entries()), 2)


class AfterTest(Counter):
    def test_make_after_a_countersign_is_unchanged_and_writes_no_event(self) -> None:
        self.add()
        before = self.state()
        said = self.make(at=LATER)
        self.assertIn("unchanged", said)
        self.assertEqual(self.state(), before)
        self.assertEqual([kind for kind, _, _ in self.receipt_events()], ["receipt.signed", "receipt.countersigned"])

    def test_resign_drops_the_countersignatures_and_says_so(self) -> None:
        other = keypair(self.root / "keys" / "second")
        self.add()
        self.add(outside_sig(other, self.pae), trust=self.signers_of("owner", other))
        said = self.resign()
        self.assertIn("2 other signature entries dropped: a countersignature covered the old bytes", said)
        data = self.file.read_bytes()
        kept = self.well_signed(data, self.key)
        self.assertEqual(len(kept.signatures), 1)
        self.assertEqual(kept.body, {**self.kept.body, "resigned_at": LATER})
        self.assertEqual(self.note(), data)
        self.assertEqual(self.receipt_events()[-1], self.event_of("receipt.resigned", data))
        # The old signature covers the old bytes: the person signs the new ones.
        self.refused_unchanged(self.add, "no signature over the attestation")
        self.add(outside_sig(self.human, kept.signed))
        self.assertEqual(len(self.entries()), 2)
        self.assertEqual(self.verify()[0], 0)
        self.assertIn("1 other signature entry dropped", self.resign(at="2026-11-09T08:00:00Z"))

    def test_resign_without_a_countersignature_says_nothing_of_one(self) -> None:
        self.assertNotIn("countersign", self.resign())

    def test_a_second_person_countersigns_the_countersigned_file(self) -> None:
        self.add()
        first = self.file.read_bytes()
        other = keypair(self.root / "keys" / "second")
        self.add(outside_sig(other, self.pae), name="second", trust=self.signers_of("second", other))
        data = self.file.read_bytes()
        self.assertEqual(self.entries()[:2], json.loads(first)["signatures"])
        self.assertEqual(len(self.entries()), 3)
        self.assertEqual(self.receipt_events()[1:], [self.event_of("receipt.countersigned", first),
                                                     self.event_of("receipt.countersigned", data)])
        self.assertEqual(self.event_of("receipt.countersigned", data)[2]["sha256"], hashlib.sha256(data).hexdigest())


class CommandTest(Counter):
    def good(self) -> list:
        return ["countersign", self.landed, "--sig", str(self.sig_file(outside_sig(self.human, self.pae))),
                "--signer", "owner", "--signers", str(self.trust)]

    def test_any_key_option_or_other_word_is_a_usage_error_and_nothing_is_written(self) -> None:
        good = self.good()
        before = self.state()
        bad = ([*good, "-f", str(self.key)], [*good, "--key", str(self.key)], [*good, "--key"],
               [*good, "--namespace", V2], [*good, "--payload"], [*good[:2], "--payload", "--sig", good[3]],
               [*good, "--sig", good[3]], good[:6], good[:7], [*good[:3], "", *good[4:]], [*good, "--repo"],
               ["countersign"], ["countersign", self.landed], ["countersign", "--payload"],
               ["countersign", "--payload", self.landed], [*good, "extra"], [*good, "--revoked", str(self.trust)])
        for args in bad:
            with self.subTest(args=args[2:]):
                code, out, err = self.run_cmd(*args)
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(len(err.splitlines()), 1)
                self.assertIn("usage: team attest countersign SHA --payload", err)
                self.assertNotIn("receipt", err)
        self.assertEqual(self.state(), before)

    def test_the_action_and_its_alias_store_a_countersignature(self) -> None:
        code, out, err = self.run_cmd(*self.good(), "--repo", str(self.repo))
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"team/receipts/{self.landed}.json", out)
        self.assertEqual(len(self.entries()), 2)
        other = keypair(self.root / "keys" / "second")
        code, out, err = self.run_cmd("countersign", self.landed, "--signers", str(self.signers_of("second", other)),
                                      "--signer", "second", "--sig",
                                      str(self.sig_file(outside_sig(other, self.pae))))  # any order
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(self.entries()), 3)
        code, out, err = self.run_cmd(*self.good())
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertIn(f"attestation {self.landed}: refused: ", err)

    def test_help_lists_the_action(self) -> None:
        env = {k: v for k, v in os.environ.items() if not k.startswith("WOUF_")}
        done = subprocess.run([sys.executable, str(TEAM_CLI), "help"], capture_output=True, text=True, timeout=120,
                              env={**env, "WOUF_TEAM_DIR": str(self.team)})
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = [line for line in done.stdout.splitlines() if line.startswith("  team attest countersign ")]
        self.assertEqual(len(lines), 1)
        self.assertIn("--payload", lines[0])
        self.assertIn("team attest countersign SHA", attest.USAGE)
        self.assertIn("six attest commands", attest.USAGE)


if __name__ == "__main__":
    unittest.main()
