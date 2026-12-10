"""Tests for the signed DSSE form of a landing attestation (REL022 T-L): intoto.sign, the one reader of a stored
file (intoto.read) and the classification of signature entries by verification (intoto.team_key). Real ssh-keygen
keys; the bodies are test_receipt's samples."""

from __future__ import annotations

import ast
import base64
import copy
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_receipt import FAKE_SIG, file_bytes, keypair, public, sample, sample_v2

from teamlib import intoto, receipt  # noqa: E402
from support import isolate_wouf_env  # noqa: E402

Refused = receipt.Refused
BIN = Path(__file__).resolve().parents[1] / ".agents" / "bin"
MARK = "Zq7marker-keyid"  # a keyid no command may print, keep or compare
V2, V1, A2A = "wouf-receipt-v2", "wouf-receipt-v1", "wouf-a2a"
TYPE = b"application/vnd.in-toto+json"


def setUpModule() -> None:
    isolate_wouf_env()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def cj(value) -> bytes:
    """The canonical form, made with the SPEC's own formula (not the module's)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def parts(data: bytes) -> tuple:
    """(payload bytes, signature entries) of envelope bytes, read with json alone."""
    value = json.loads(data)
    return base64.b64decode(value["payload"]), value["signatures"]


def padded(size: int, measure) -> dict:
    """sample_v2() with a scout run whose egress names hosts until measure(body) is exactly size."""
    body = sample_v2()
    scout = {**copy.deepcopy(body["runs"][0]), "run": "T-0135.scout", "role": "scout", "bot": "scout",
             "tokens": "unknown", "commits": False}
    body["runs"].append(scout)
    body["usage"]["unknown_runs"] += 1
    hosts = scout["egress"]["hosts"] = []
    while measure(body) < size - 200:
        hosts.append(f"h{len(hosts):04d}" + "a" * 90 + ":1")
    hosts.append("")
    for pad in range(1, 250):
        for repo in ("wouf", "wouf-"):  # the repo label stands twice in a Statement: one more byte of host or two
            hosts[-1], body["repo"] = "z" + "a" * pad + ":1", repo
            if measure(body) == size:
                receipt.check_receipt(body, receipt.SCHEMA_V2)
                return body
    raise AssertionError("no body of that size")


@unittest.skipUnless(shutil.which("ssh-keygen"), "needs OpenSSH's ssh-keygen (8.7 or newer) for -Y sign and verify")
class Signed(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "team").mkdir()
        env = mock.patch.dict("os.environ", WOUF_TEAM_DIR=str(self.tmp / "team"))
        env.start()
        self.addCleanup(env.stop)
        self.key = keypair(self.tmp / "keys" / "team")
        self.signers = self.signers_file(f"werkstatt {public(self.key)}")  # no namespaces option: limits nothing

    def signers_file(self, *lines: str) -> Path:
        path = self.tmp / f"signers-{len(list(self.tmp.glob('signers-*')))}"
        path.write_text("".join(f"{line}\n" for line in lines))
        return path

    def raw_sign(self, key: Path, data: bytes, namespace: str = V2) -> str:
        done = subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(key), "-n", namespace], input=data,
                              capture_output=True, check=True)
        return done.stdout.decode()

    def raw_verify(self, sig: str, data: bytes, namespace: str) -> int:
        path = self.tmp / "raw.sig"
        path.write_text(sig)
        return subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(self.signers), "-I", "werkstatt", "-n",
                               namespace, "-s", str(path)], input=data, capture_output=True).returncode

    def fingerprint(self, key: Path) -> str:
        return subprocess.check_output(["ssh-keygen", "-l", "-f", f"{key}.pub"], text=True).split()[1]

    def entry(self, key: Path, data: bytes, namespace: str = V2, keyid: str = "") -> dict:
        return {"keyid": keyid, "sig": b64(self.raw_sign(key, data, namespace).encode())}

    def signed(self, body: dict | None = None) -> bytes:
        return intoto.sign(sample_v2() if body is None else body, str(self.key))

    def refused(self, data: bytes, text: str) -> None:
        with self.assertRaises(Refused) as caught:
            intoto.read(data)
        self.assertIn(text, str(caught.exception))
        self.assertNotIn(MARK, str(caught.exception))


class SignTest(Signed):
    def test_the_team_signature_is_an_ssh_signature_over_the_pae_under_the_v2_namespace(self) -> None:
        body = sample_v2()
        data = self.signed(body)
        raw, entries = parts(data)
        self.assertEqual(raw, cj({"_type": "https://in-toto.io/Statement/v1", "predicate": body,
                                  "predicateType": "https://wouf.dev/receipt/v2",
                                  "subject": [{"name": body["repo"], "digest": {
                                      "gitCommit": body["change"]["landed"], "gitTree": body["change"]["tree"]}}]}))
        self.assertEqual([set(entry) for entry in entries], [{"keyid", "sig"}])
        self.assertEqual(entries[0]["keyid"], "")  # an unsigned hint: the pack writes none
        armor = base64.b64decode(entries[0]["sig"], validate=True).decode("ascii")
        self.assertTrue(receipt.SIG.match(armor))
        pae = b"DSSEv1 %d %b %d %b" % (len(TYPE), TYPE, len(raw), raw)
        self.assertEqual(pae, intoto.pae(TYPE, raw))
        self.assertEqual(self.raw_verify(armor, pae, V2), 0)
        for namespace in (V1, A2A):
            self.assertNotEqual(self.raw_verify(armor, pae, namespace), 0, namespace)
        self.assertNotEqual(self.raw_verify(armor, raw, V2), 0)  # the payload alone is not what is signed
        self.assertNotEqual(self.raw_verify(armor, receipt.canonical(body), V2), 0)

    def test_sign_writes_envelope_bytes_the_parser_and_the_reader_accept(self) -> None:
        data = self.signed()
        raw, entries = parts(data)
        self.assertEqual(data, intoto.envelope(raw, entries))
        self.assertEqual(intoto.parse_envelope(data).predicate, sample_v2())
        kept = intoto.read(data)
        self.assertEqual((kept.form, kept.body, kept.sig, kept.signatures), (intoto.DSSE, sample_v2(), None, entries))
        self.assertEqual(kept.signed, intoto.pae(TYPE, raw))
        receipt.check_receipt(kept.body, receipt.SCHEMA_V2)
        self.assertEqual(intoto.team_key(kept, self.signers), self.fingerprint(self.key))

    def test_only_a_body_that_passes_the_v2_checker_is_signed(self) -> None:
        missing = sample_v2()
        del missing["authority"]
        claimed = {**sample(), "schema": "wouf.receipt.v2"}
        boxed = sample_v2()
        boxed["independence"]["boxed"] = False  # not what runs[] gives
        with mock.patch.object(receipt.subprocess, "run", side_effect=AssertionError("ssh-keygen ran")):
            for body in (sample(), missing, claimed, boxed, [], None):
                with self.subTest(body=str(body)[:40]), self.assertRaises(Refused):
                    intoto.sign(body, str(self.key))

    def test_the_key_is_checked_as_for_v1(self) -> None:
        inside = keypair(self.tmp / "team" / "keys" / "inside")
        with self.assertRaises(Refused) as caught:
            intoto.sign(sample_v2(), str(inside))
        self.assertIn("outside the team folder", str(caught.exception))
        with self.assertRaises(Refused) as caught:
            intoto.sign(sample_v2())  # no config.ini, so no [federation] signing_key
        self.assertIn("set [federation] signing_key", str(caught.exception))

    def test_the_v2_namespace_signs_only_through_intoto_sign(self) -> None:
        """receipt.armored signs any bytes in any namespace: its only callers are receipt.sign (the v1 body) and
        intoto.sign (the PAE of a checked v2 body), and intoto.py itself runs no process.

        REL022 T-M adds a third namespace, wouf-receipt-v2-human, and on purpose no third caller: a countersignature
        is made outside WOUF, and the pack only verifies one. The name is read by intoto.human_key, which calls the
        checking primitive receipt.signer_of and nothing that signs, and by attest.countersigned_by, which names it
        in a refusal and calls nothing that signs either."""
        def calls_of(func) -> set:
            return {call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
                    for call in ast.walk(func) if isinstance(call, ast.Call)}

        def reads(tree, name: str) -> int:
            return len([node for node in ast.walk(tree)
                        if name in (getattr(node, "attr", None), getattr(node, "id", None))])

        def literals(tree, text: str) -> int:
            return len([node for node in ast.walk(tree) if isinstance(node, ast.Constant)
                        and isinstance(node.value, str) and text in node.value])

        callers, readers, calls = {}, {}, {}
        for path in [*(BIN / "teamlib").glob("*.py"), BIN / "team", BIN / "federate", BIN / "log", BIN / "guard"]:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for func in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
                if "armored" in calls_of(func):
                    callers.setdefault(path.name, set()).add(func.name)
                if reads(func, "NAMESPACE_HUMAN"):
                    readers.setdefault(path.name, set()).add(func.name)
                    calls[func.name] = calls_of(func)
            # The name itself stands once, as intoto's constant; attest.py holds it in its help text and nowhere else.
            # The constant is named where it is set and in the two functions, never at module level elsewhere.
            self.assertEqual((literals(tree, "wouf-receipt-v2-human"), reads(tree, "NAMESPACE_HUMAN")),
                             {"intoto.py": (1, 2), "attest.py": (1, 1), "verify.py": (0, 1)}.get(path.name, (0, 0)),
                             path.name)
        self.assertEqual(callers, {"receipt.py": {"sign"}, "intoto.py": {"sign"}})
        self.assertEqual(intoto.NAMESPACE_HUMAN, "wouf-receipt-v2-human")
        self.assertEqual(readers, {"intoto.py": {"human_key"}, "attest.py": {"countersigned_by"},
                                   "verify.py": {"human_entry"}})
        self.assertEqual(calls["human_key"], {"lib", "signer_of", "signature_time"})
        self.assertEqual(calls["countersigned_by"], {"lib", "team_signer", "refuse", "human_key", "armor_of", "any",
                                                     "countersigned", "read"})
        from teamlib import attest  # here alone: this file's other tests need no store
        self.assertIn("wouf-receipt-v2-human", attest.USAGE)
        source = (BIN / "teamlib" / "intoto.py").read_text(encoding="utf-8")
        for word in ("subprocess", "ssh-keygen", "write_bytes", "write_text", "os.replace"):
            self.assertNotIn(word, source)

    def test_statement_returns_a_deep_copy_of_the_body(self) -> None:
        body = sample_v2()
        made = intoto.statement(body)
        self.assertEqual(made["predicate"], body)
        made["predicate"]["change"]["landed"] = "0" * 40
        made["predicate"]["runs"][0]["egress"]["hosts"].append("evil.example:1")
        made["predicate"]["team"] = "other"
        made["subject"][0]["digest"]["gitCommit"] = "0" * 40
        self.assertEqual(body, sample_v2())


class ReaderTest(Signed):
    """intoto.read: the one function that decides what a stored file is."""

    def test_the_two_shapes_and_nothing_else(self) -> None:
        v1 = receipt.stored(sample(), receipt.sign(sample(), str(self.key)))
        kept = intoto.read(v1)
        self.assertEqual((kept.form, kept.body, kept.signatures, kept.signed),
                         (intoto.V1, sample(), [], receipt.canonical(sample())))
        self.assertEqual(kept.sig, receipt.parse(v1)["sig"])
        self.assertEqual(intoto.read(self.signed()).form, intoto.DSSE)
        raw, entries = parts(self.signed())
        both = {"payload": b64(raw), "payloadType": TYPE.decode(), "signatures": entries, "receipt": sample(),
                "sig": FAKE_SIG}
        for keys in (("payload", "payloadType"), ("receipt",), ("receipt", "sig", "signatures"), tuple(both), ()):
            with self.subTest(keys=keys):
                self.refused(cj({key: both[key] for key in keys}) + b"\n", "holds exactly receipt and sig, or")
        for data in (b"[]\n", b'"text"\n', b"null\n", b"7\n"):
            self.refused(data, "holds exactly receipt and sig, or")
        for data, text in ((b"", "not JSON"), (b"{", "not JSON"), (b"\xff", "not ASCII"),
                           (b"[" * 5000 + b"]" * 5000, "nested too deep"),
                           (b'{"receipt":1,"receipt":2,"sig":""}', "a key appears twice")):
            self.refused(data, text)
        with self.assertRaises(Refused):
            intoto.read("text")

    def test_no_form_carries_the_other_forms_body(self) -> None:
        """The downgrade both ways: a v2 body is never a {receipt, sig} file, and a v1 body is never a predicate,
        whatever its own schema field says."""
        self.refused(file_bytes(sample_v2()), "receipt has an unknown key")
        for body in (sample(), {**sample_v2(), "schema": "wouf.receipt.v1"}):
            raw = cj({"_type": "https://in-toto.io/Statement/v1", "predicate": body,
                      "predicateType": "https://wouf.dev/receipt/v2",
                      "subject": [{"name": "wouf", "digest": {"gitCommit": body["change"]["landed"],
                                                               "gitTree": body["change"]["tree"]}}]})
            data = cj({"payload": b64(raw), "payloadType": TYPE.decode(),
                       "signatures": [self.entry(self.key, intoto.pae(TYPE, raw))]}) + b"\n"
            intoto.parse_envelope(data)  # the envelope parser does not check the predicate's schema
            self.refused(data, "predicate")

    def test_a_stored_envelope_has_one_byte_form(self) -> None:
        data = self.signed()
        raw, entries = parts(data)
        value = {"payload": b64(raw), "payloadType": TYPE.decode(), "signatures": entries}
        other = [data[:-1], data + b"\n", data.replace(b'"payloadType":', b'"payloadType": '),
                 json.dumps(value).encode() + b"\n",
                 json.dumps(dict(reversed(list(value.items()))), separators=(",", ":")).encode() + b"\n",
                 b'{"payload":"%s","payloadType":"%s","signatures":[{"sig":"%s","keyid":""}]}\n'
                 % (b64(raw).encode(), TYPE, entries[0]["sig"].encode())]
        for changed in other:
            with self.subTest(changed=changed[-60:]):
                self.assertNotEqual(changed, data)
                intoto.parse_envelope(changed)  # T-G accepts a non-canonical outer form
                self.refused(changed, "not in its canonical form")

    def test_a_v1_file_of_exactly_64_kib_is_read_and_one_byte_more_is_refused(self) -> None:
        def padded_v1(size: int) -> bytes:
            body = sample()
            hosts = body["runs"][0]["egress"]["hosts"] = []
            while len(file_bytes(body)) < size - 200:
                hosts.append(f"h{len(hosts):04d}" + "a" * 90 + ":1")
            hosts.append("")
            for pad in range(1, 250):
                hosts[-1] = "z" + "a" * pad + ":1"
                if len(file_bytes(body)) == size:
                    return file_bytes(body)
            raise AssertionError("no file of that size")

        self.assertEqual(receipt.MAX_FILE, 64 * 1024)
        data = padded_v1(receipt.MAX_FILE)
        self.assertEqual(len(data), 65536)
        self.assertEqual(intoto.read(data).form, intoto.V1)
        self.refused(padded_v1(receipt.MAX_FILE + 1), "over 64 KiB")

    def test_a_decoded_payload_of_exactly_64_kib_is_read_and_one_byte_more_is_refused(self) -> None:
        def payload_size(body: dict) -> int:
            return len(intoto.payload(body))

        for size, good in ((receipt.MAX_FILE, True), (receipt.MAX_FILE + 1, False)):
            raw = intoto.payload(padded(size, payload_size))
            self.assertEqual(len(raw), size)
            data = intoto.envelope(raw, [{"keyid": "", "sig": b64(FAKE_SIG.encode())}])
            self.assertLess(len(data), intoto.MAX_ENVELOPE)
            if good:
                self.assertEqual(intoto.read(data).form, intoto.DSSE)
            else:
                self.refused(data, "payload is over 64 KiB")
                with self.assertRaises(Refused) as caught:
                    self.signed(padded(size, payload_size))  # make never signs what its reader would refuse
                self.assertIn("payload is over 64 KiB", str(caught.exception))

    def test_an_envelope_file_of_exactly_128_kib_is_read_and_one_byte_more_is_refused(self) -> None:
        self.assertEqual(intoto.MAX_ENVELOPE, 128 * 1024)
        raw = intoto.payload(padded(receipt.MAX_FILE, lambda body: len(intoto.payload(body))))

        def sized(size: int) -> bytes:
            """Four entries; the last sig and keyid are padded until the file is exactly size bytes."""
            entries = [{"keyid": "", "sig": b64(b"signature %d" % n)} for n in range(3)]
            rest = size - len(cj({"payload": b64(raw), "payloadType": TYPE.decode(),
                                  "signatures": [*entries, {"keyid": "", "sig": ""}]})) - 1
            for keyid in range(4):  # base64 grows four characters at a time: the keyid takes the remainder
                if (rest - keyid) % 4 == 0:
                    last = {"keyid": "k" * keyid, "sig": b64(b"x" * ((rest - keyid) // 4 * 3))}
                    return cj({"payload": b64(raw), "payloadType": TYPE.decode(),
                               "signatures": [*entries, last]}) + b"\n"
            raise AssertionError("no file of that size")

        data = sized(intoto.MAX_ENVELOPE)
        self.assertEqual(len(data), 131072)
        self.assertEqual(len(intoto.read(data).signatures), 4)
        over = sized(intoto.MAX_ENVELOPE + 1)
        self.assertEqual(len(over), 131073)
        self.refused(over, "over 128 KiB")
        with self.assertRaises(Refused):
            intoto.envelope(*parts(over))

    def test_a_secret_in_a_stored_file_is_refused_without_its_value(self) -> None:
        aws = "AKIA" + "IOSFODNN7EXAMPL0"
        body = {**sample_v2(), "repo": aws}
        raw = cj({"_type": "https://in-toto.io/Statement/v1", "predicate": body,
                  "predicateType": "https://wouf.dev/receipt/v2",
                  "subject": [{"name": aws, "digest": {"gitCommit": body["change"]["landed"],
                                                       "gitTree": body["change"]["tree"]}}]})
        data = cj({"payload": b64(raw), "payloadType": TYPE.decode(),
                   "signatures": [{"keyid": "", "sig": b64(b"x")}]}) + b"\n"
        with self.assertRaises(Refused) as caught:
            intoto.read(data)
        self.assertIn("looks like it contains a secret", str(caught.exception))
        self.assertNotIn(aws, str(caught.exception))


class TeamKeyTest(Signed):
    """intoto.team_key: which key signed as the team, found by verifying, never by an entry's place or keyid."""

    def envelope(self, *entries: dict, body: dict | None = None) -> intoto.Stored:
        return intoto.read(intoto.envelope(intoto.payload(sample_v2() if body is None else body), list(entries)))

    def pae(self, body: dict | None = None) -> bytes:
        return intoto.pae(TYPE, intoto.payload(sample_v2() if body is None else body))

    def test_the_team_entry_is_found_at_any_index_and_under_any_keyid(self) -> None:
        team = self.entry(self.key, self.pae())
        other = keypair(self.tmp / "keys" / "other")
        junk = [{"keyid": MARK, "sig": b64(b"no signature at all")}, self.entry(other, self.pae()),
                self.entry(self.key, self.pae(), V1)]
        want = self.fingerprint(self.key)
        for entries in ([team], [junk[0], team], [junk[1], junk[2], team], [junk[0], junk[1], team, junk[2]],
                        [{**team, "keyid": self.fingerprint(other)}], [{**team, "keyid": MARK}, junk[1]]):
            with self.subTest(count=len(entries)):
                self.assertEqual(intoto.team_key(self.envelope(*entries), self.signers), want)
        claimed = {**junk[1], "keyid": want}  # another key's signature under the team key's name
        self.assertIsNone(intoto.team_key(self.envelope(claimed), self.signers))
        self.assertIsNone(intoto.team_key(self.envelope(*junk), self.signers))

    def test_exactly_one_entry_must_verify_as_the_team(self) -> None:
        team = self.entry(self.key, self.pae())
        armor = base64.b64decode(team["sig"]).decode()
        blob = "".join(armor.split("\n")[1:-2])
        again = "-----BEGIN SSH SIGNATURE-----\n" + "\n".join(blob[i:i + 64] for i in range(0, len(blob), 64)) \
            + "\n-----END SSH SIGNATURE-----\n"
        self.assertNotEqual(again, armor)
        twin = {"keyid": "", "sig": b64(again.encode())}  # the same signature, its armor wrapped at another column
        self.assertEqual(intoto.team_key(self.envelope(twin), self.signers), self.fingerprint(self.key))
        self.assertIsNone(intoto.team_key(self.envelope(team, twin), self.signers))
        second = keypair(self.tmp / "keys" / "second")
        two = self.signers_file(f"werkstatt {public(self.key)}", f"werkstatt {public(second)}")
        both = self.envelope(team, self.entry(second, self.pae()))
        self.assertIsNone(intoto.team_key(both, two))
        self.assertEqual(intoto.team_key(both, self.signers), self.fingerprint(self.key))

    def test_a_signature_of_other_bytes_another_namespace_or_another_key_is_not_the_teams(self) -> None:
        other_body = {**sample_v2(), "repo": "wouh"}
        untrusted = keypair(self.tmp / "keys" / "untrusted")
        for name, entry in (("another payload", self.entry(self.key, self.pae(other_body))),
                            ("the payload without the PAE", self.entry(self.key, intoto.payload(sample_v2()))),
                            ("the v1 bytes", self.entry(self.key, receipt.canonical(sample_v2()))),
                            ("namespace v1", self.entry(self.key, self.pae(), V1)),
                            ("namespace a2a", self.entry(self.key, self.pae(), A2A)),
                            ("namespace human", self.entry(self.key, self.pae(), "wouf-receipt-v2-human")),
                            ("an untrusted key", self.entry(untrusted, self.pae())),
                            ("no armor", {"keyid": "", "sig": b64(b"\xff\xfe not text")}),
                            ("a v1 armor of the v1 body", {"keyid": "", "sig": b64(
                                receipt.sign(sample(), str(self.key)).encode())})):
            with self.subTest(name=name):
                self.assertIsNone(intoto.team_key(self.envelope(entry), self.signers))

    def test_the_signers_line_decides_namespace_time_and_revocation(self) -> None:
        kept = intoto.read(self.signed())  # signed_at 2026-11-06T12:00:00Z
        key = public(self.key)
        want = self.fingerprint(self.key)
        for line, good in ((f'werkstatt namespaces="{V2}" {key}', True),
                           (f'werkstatt namespaces="{V1},{V2}" {key}', True),
                           (f'werkstatt namespaces="{V1}" {key}', False),  # a 0.2.1 line: it names v1 alone
                           (f'werkstatt namespaces="{A2A}" {key}', False),
                           (f"other {key}", False),
                           (f'werkstatt valid-before="20261106115959Z" {key}', False),
                           (f'werkstatt valid-before="20261106120000Z" {key}', True),
                           (f'werkstatt valid-after="20261106120001Z" {key}', False),
                           (f"werkstatt cert-authority {key}", False)):
            with self.subTest(line=line[:60]):
                self.assertEqual(intoto.team_key(kept, self.signers_file(line)), want if good else None)
        revoked = self.tmp / "revoked"
        revoked.write_text(Path(f"{self.key}.pub").read_text())
        self.assertIsNone(intoto.team_key(kept, self.signers, revoked))
        self.assertEqual(intoto.team_key(kept, self.signers, self.tmp / "no-such-file"), want)
        resigned = intoto.read(self.signed({**sample_v2(), "resigned_at": "2027-01-01T00:00:00Z"}))
        late = self.signers_file(f'werkstatt valid-after="20261231Z" {key}')
        self.assertEqual(intoto.team_key(resigned, late), want)  # checked at resigned_at when it is set
        self.assertIsNone(intoto.team_key(kept, late))

    def test_a_v1_file_is_checked_under_the_v1_namespace_alone(self) -> None:
        body = sample()
        good = intoto.read(receipt.stored(body, receipt.sign(body, str(self.key))))
        self.assertEqual(intoto.team_key(good, self.signers), self.fingerprint(self.key))
        for namespace in (V2, A2A):  # a signature over the very v1 bytes, made under another namespace
            wrong = intoto.read(receipt.stored(body, self.raw_sign(self.key, receipt.canonical(body), namespace)))
            self.assertIsNone(intoto.team_key(wrong, self.signers), namespace)
        only_v2 = self.signers_file(f'werkstatt namespaces="{V2}" {public(self.key)}')
        self.assertIsNone(intoto.team_key(good, only_v2))


if __name__ == "__main__":
    unittest.main()
