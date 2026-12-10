"""Tests for the DSSE core in .agents/bin/teamlib/intoto.py: the in-toto Statement of a receipt body, the DSSE
pre-authentication encoding and the strict envelope parser. Nothing here signs: no ssh-keygen is needed."""

from __future__ import annotations

import ast
import base64
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".agents" / "bin"
INTOTO = BIN / "teamlib" / "intoto.py"
sys.path.insert(0, str(BIN))
from teamlib import intoto, receipt  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_receipt import AWS, LANDED, OTHER, TREE, sample  # noqa: E402

Refused = receipt.Refused
MARK = "Zq7marker"  # an input value no refusal may repeat
SIG_A = base64.b64encode(b"first signature bytes").decode()
SIG_B = base64.b64encode(b"second signature bytes").decode()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def cj(value) -> bytes:
    """The canonical form, made with the SPEC's own formula (not the module's)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def body() -> dict:
    return sample()


def statement(change=None) -> dict:
    value = {"_type": "https://in-toto.io/Statement/v1",
             "subject": [{"name": "wouf", "digest": {"gitCommit": LANDED, "gitTree": TREE}}],
             "predicateType": "https://wouf.dev/receipt/v2", "predicate": body()}
    if change:
        change(value)
    return value


def signatures(count: int = 1) -> list:
    return [{"keyid": f"key-{n}", "sig": b64(b"signature %d" % n)} for n in range(count)]


def envelope(inner=None, change=None, **fields) -> bytes:
    """An envelope around a statement (or raw payload bytes), compact but not through the module."""
    if inner is None:
        inner = statement(change)
    raw = inner if isinstance(inner, bytes) else cj(inner)
    value = {"payload": b64(raw), "payloadType": "application/vnd.in-toto+json", "signatures": signatures()}
    value.update(fields)
    return cj(value)


class PaeTest(unittest.TestCase):
    def test_the_dsse_specification_vector(self):
        self.assertEqual(intoto.pae(b"http://example.com/HelloWorld", b"hello world"),
                         b"DSSEv1 29 http://example.com/HelloWorld 11 hello world")

    def test_lengths_count_bytes_and_an_empty_payload_has_length_zero(self):
        self.assertEqual(intoto.pae(b"t", b""), b"DSSEv1 1 t 0 ")
        self.assertEqual(intoto.pae("ä".encode(), b"\xff\x00"), b"DSSEv1 2 \xc3\xa4 2 \xff\x00")

    def test_only_bytes(self):
        for pair in (("text", b"x"), (b"x", "text"), (b"x", bytearray(b"x")), (None, b"x")):
            with self.subTest(pair=pair), self.assertRaises(Refused):
                intoto.pae(*pair)


class StatementTest(unittest.TestCase):
    def test_statement_of_a_body(self):
        made = intoto.statement(body())
        self.assertEqual(made, statement())
        self.assertEqual(intoto.PREDICATE_TYPE, "https://wouf.dev/receipt/v2")
        self.assertEqual(made["predicateType"], intoto.PREDICATE_TYPE)
        self.assertEqual(set(made), {"_type", "subject", "predicateType", "predicate"})
        self.assertNotIn(b'"sig"', receipt.canonical(made))
        self.assertNotIn(b"SSH SIGNATURE", receipt.canonical(made))

    def test_payload_bytes_are_the_canonical_statement(self):
        self.assertEqual(intoto.payload(body()), receipt.canonical(intoto.statement(body())))
        self.assertEqual(intoto.payload(body()), cj(statement()))

    def test_the_predicate_type_is_one_constant(self):
        tree = ast.parse(INTOTO.read_text(encoding="utf-8"))
        hits = [node for node in ast.walk(tree) if isinstance(node, ast.Constant)
                and isinstance(node.value, str) and "receipt/v2" in node.value]
        self.assertEqual(len(hits), 1)

    def test_a_body_without_the_subject_fields_is_refused(self):
        def drop(*path):
            value = body()
            item = value
            for key in path[:-1]:
                item = item[key]
            del item[path[-1]]
            return value
        cases = {"no repo": drop("repo"), "no change": drop("change"), "no landed": drop("change", "landed"),
                 "no tree": drop("change", "tree"), "not an object": [], "stored file": {"receipt": body(), "sig": "x"},
                 "repo no text": {**body(), "repo": 7}, "change no object": {**body(), "change": MARK}}
        for name, value in cases.items():
            with self.subTest(name), self.assertRaises(Refused) as caught:
                intoto.statement(value)
            self.assertNotIn(MARK, str(caught.exception))

    def test_the_body_is_not_changed(self):
        value = body()
        before = copy.deepcopy(value)
        intoto.statement(value)
        self.assertEqual(value, before)


class EncodeTest(unittest.TestCase):
    def test_round_trip(self):
        payload = intoto.payload(body())
        data = intoto.envelope(payload, signatures(2))
        self.assertEqual(data, cj({"payload": b64(payload), "payloadType": "application/vnd.in-toto+json",
                                   "signatures": signatures(2)}) + b"\n")
        parsed = intoto.parse_envelope(data)
        self.assertEqual(parsed.predicate, body())
        self.assertEqual(parsed.signatures, signatures(2))
        self.assertEqual(parsed.pae, intoto.pae(b"application/vnd.in-toto+json", payload))
        self.assertEqual(tuple(parsed), (body(), signatures(2), parsed.pae))

    def test_encode_writes_only_what_the_parser_accepts(self):
        payload = intoto.payload(body())
        bad = {"no signature": [], "five": signatures(5), "repeated sig": signatures(1) * 2,
               "extra key": [{**signatures()[0], "cert": "x"}], "payload no statement": None}
        for name, entries in bad.items():
            with self.subTest(name), self.assertRaises(Refused):
                intoto.envelope(b"{}" if entries is None else payload, signatures() if entries is None else entries)


class ParseTest(unittest.TestCase):
    def refused(self, data: bytes, *words: str) -> str:
        with self.assertRaises(Refused) as caught:
            intoto.parse_envelope(data)
        message = str(caught.exception)
        for value in (MARK, AWS, OTHER, "example.org", "v0.1", "receipt/v1", "text/plain"):
            self.assertNotIn(value, message)
        for word in words:
            self.assertIn(word, message)
        return message

    def test_accepts_the_plain_envelope(self):
        parsed = intoto.parse_envelope(envelope())
        self.assertEqual(parsed.predicate, body())
        self.assertEqual(parsed.signatures, signatures())
        self.assertEqual(parsed.pae, b"DSSEv1 28 application/vnd.in-toto+json %d %b"
                         % (len(cj(statement())), cj(statement())))

    def test_one_to_four_signatures_and_a_final_newline(self):
        for count in (1, 2, 3, 4):
            with self.subTest(count=count):
                data = envelope(signatures=signatures(count))
                self.assertEqual(intoto.parse_envelope(data).signatures, signatures(count))
                self.assertEqual(intoto.parse_envelope(data + b"\n").signatures, signatures(count))

    def test_the_envelope_need_not_be_canonical_but_the_payload_must(self):
        loose = json.dumps(json.loads(envelope()), indent=1).encode()
        self.assertEqual(intoto.parse_envelope(loose).predicate, body())
        spaced = json.dumps(statement(), sort_keys=True).encode()
        self.refused(envelope(spaced), "canonical")
        self.refused(envelope(cj(statement()) + b"\n"), "canonical")
        unsorted = json.dumps(statement(), separators=(",", ":")).encode()
        self.assertNotEqual(unsorted, cj(statement()))
        self.refused(envelope(unsorted), "canonical")

    def test_the_predicate_schema_is_not_checked(self):
        def reshape(value):
            value["predicate"]["schema"] = "wouf.receipt.v2"
            value["predicate"]["base_tree"] = TREE
            del value["predicate"]["usage"]
        parsed = intoto.parse_envelope(envelope(change=reshape))
        self.assertEqual(parsed.predicate["base_tree"], TREE)
        self.assertNotIn("usage", parsed.predicate)

    def test_the_predicate_passes_the_secret_rule(self):
        def leak(value):
            value["predicate"]["flags"] = {"note": AWS}
        self.refused(envelope(change=leak), "secret")

    def test_refusals_of_the_brief(self):
        def edit(**fields):
            return lambda value: value.update(fields)

        def subject(**fields):
            return lambda value: value["subject"][0].update(fields)

        def digest(**fields):
            return lambda value: value["subject"][0]["digest"].update(fields)
        plain = cj(statement())
        cases = {
            "float in the payload": envelope(plain.replace(b'"files":5', b'"files":5.5')),
            "float in the envelope": envelope()[:-1] + b',"x":1.5}',
            "non-ASCII in the envelope": envelope().replace(b"key-0", "kéy".encode()),
            "non-ASCII in the payload": envelope(plain.replace(b'"wouf"', '"woüf"'.encode())),
            "non-ASCII escaped in the payload": envelope(plain.replace(b'"wouf"', b'"wo\\u00fcf"')),
            "wrong type string: payloadType": envelope(payloadType="application/" + MARK),
            "wrong type string: _type": envelope(change=edit(_type="https://in-toto.io/Statement/v0.1")),
            "wrong type string: predicateType": envelope(change=edit(predicateType="https://wouf.dev/receipt/v1")),
            "second subject": envelope(change=lambda v: v["subject"].append(copy.deepcopy(v["subject"][0]))),
            "no subject": envelope(change=edit(subject=[])),
            "unknown digest": envelope(change=digest(sha256="ab" * 32)),
            "digest without the tree": envelope(change=lambda v: v["subject"][0]["digest"].pop("gitTree")),
            "mismatching digest: commit": envelope(change=digest(gitCommit=OTHER)),
            "mismatching digest: tree": envelope(change=digest(gitTree=OTHER)),
            "mismatching name": envelope(change=subject(name="example.org")),
            "non-canonical base64: no padding": envelope(signatures=[{"keyid": "k", "sig": "QUJDRA"}]),
            "non-canonical base64: payload, loose bits": envelope(payload="e31="),
            "non-canonical base64: payload, a space": envelope(payload=b64(plain) + " "),
            "non-canonical base64: url alphabet": envelope(signatures=[{"keyid": "k", "sig": "-_-_"}]),
            "non-canonical base64: loose bits": envelope(signatures=[{"keyid": "k", "sig": "QUJDRB=="}]),
            "non-canonical base64: a line break": envelope(signatures=[{"keyid": "k", "sig": "QUJD\nQUJD"}]),
            "oversize": envelope(signatures=[{"keyid": "k" * intoto.MAX_ENVELOPE, "sig": SIG_A}]),
            "a fifth signature": envelope(signatures=signatures(5)),
        }
        for name, data in cases.items():
            with self.subTest(name):
                self.refused(data)

    def test_a_repeated_key_is_refused_though_both_values_are_valid(self):
        """Each case is a valid envelope but for the second reading: nothing else refuses it."""
        other = cj(statement(lambda value: value["predicate"].update(task="T-9999")))
        plain = cj(statement())
        whole = envelope()
        one = b'{"keyid":"key-0","sig":"' + signatures()[0]["sig"].encode() + b'"}'
        task, tree = b'"task":"T-0135"', b'"gitTree":"' + TREE.encode() + b'"'
        for part, data in ((one, whole), (task, plain), (tree, plain)):
            self.assertEqual(data.count(part), 1)
        cases = {
            "payload twice, two valid statements": whole[:-1] + b',"payload":"' + b64(other).encode() + b'"}',
            "payload twice, the same value": whole[:-1] + b',"payload":"' + b64(plain).encode() + b'"}',
            "payloadType twice": whole[:-1] + b',"payloadType":"application/vnd.in-toto+json"}',
            "signatures twice": whole[:-1] + b',"signatures":[' + one + b']}',
            "keyid twice in one entry": whole.replace(one, one[:-1] + b',"keyid":"key-1"}'),
            "sig twice in one entry": whole.replace(one, one[:-1] + b',"sig":"' + SIG_A.encode() + b'"}'),
            "_type twice in the payload": envelope(plain[:-1] + b',"_type":"https://in-toto.io/Statement/v1"}'),
            "task twice in the predicate": envelope(plain.replace(task, task + b',"task":"T-9999"')),
            "gitTree twice in the digest": envelope(plain.replace(tree, tree.replace(TREE.encode(), OTHER.encode()) + b"," + tree)),
        }
        for name, data in cases.items():
            with self.subTest(name):
                self.refused(data, "twice")

    def test_each_refusal_names_its_own_rule(self):
        plain = cj(statement())
        self.refused(envelope(plain.replace(b'"files":5', b'"files":5.5')), "float")
        self.refused(envelope(plain.replace(b'"files":5', b'"files":5e2')), "float")
        self.refused(envelope()[:-1] + b',"x":1.5}', "float")
        self.refused(envelope().replace(b"key-0", "k\u00e9y".encode()), "the envelope", "not ASCII")
        self.refused(envelope(plain.replace(b'"wouf"', '"wo\u00fcf"'.encode())), "the payload", "not ASCII")
        self.refused(envelope(plain.replace(b'"wouf"', b'"wo\\u00fcf"')), "not printable ASCII")
        self.refused(envelope(b"[" * 200 + b"]" * 200), "the payload", "nested too deep")
        self.refused(b"[" * 200 + b"]" * 200, "the envelope", "nested too deep")
        self.refused(envelope(signatures=[{"keyid": "k", "sig": "-_-_"}]), "not padded standard base64")
        self.refused(envelope(signatures=[{"keyid": "k", "sig": "QUJD\nQUJD"}]), "not padded standard base64")
        self.refused(envelope(signatures=[{"keyid": "k", "sig": "QUJDRA"}]), "base64")
        self.refused(envelope(signatures=[{"keyid": "k", "sig": "QUJDRB=="}]), "second form")

    def test_refusal_words(self):
        self.refused(envelope(signatures=signatures(5)), "1 to 4")
        self.refused(envelope(payloadType="text/plain"), "payloadType")
        self.refused(envelope(signatures=[{"keyid": "k", "sig": "QUJDRB=="}]), "base64")
        self.refused(b" " * (intoto.MAX_ENVELOPE + 1), "over")
        self.refused(envelope(change=lambda v: v["subject"][0]["digest"].update(gitTree=OTHER)), "gitTree")

    def test_the_size_cap_is_checked_before_anything_is_decoded(self):
        self.assertEqual(intoto.MAX_ENVELOPE, 128 * 1024)
        pad = intoto.MAX_ENVELOPE - len(envelope())
        self.assertEqual(intoto.parse_envelope(envelope() + b" " * pad).predicate, body())
        self.refused(envelope() + b" " * (pad + 1), "over")

    def test_envelope_shape(self):
        ok = json.loads(envelope())
        one = signatures()[0]
        cases = {
            "not bytes": None, "not JSON": b"{", "an array": b"[]", "empty": b"",
            "extra key": cj({**ok, "extra": MARK}),
            "missing signatures": cj({k: v for k, v in ok.items() if k != "signatures"}),
            "signatures no array": cj({**ok, "signatures": {"0": one}}),
            "no signature": cj({**ok, "signatures": []}),
            "signature no object": cj({**ok, "signatures": [SIG_A]}),
            "signature extra key": cj({**ok, "signatures": [{**one, "cert": MARK}]}),
            "signature without keyid": cj({**ok, "signatures": [{"sig": SIG_A}]}),
            "sig no text": cj({**ok, "signatures": [{"keyid": "k", "sig": 7}]}),
            "sig empty": cj({**ok, "signatures": [{"keyid": "k", "sig": ""}]}),
            "keyid no text": cj({**ok, "signatures": [{"keyid": None, "sig": SIG_A}]}),
            "keyid with a control character": cj({**ok, "signatures": [{"keyid": "a\nb", "sig": SIG_A}]}),
            "keyid too long": cj({**ok, "signatures": [{"keyid": "k" * 257, "sig": SIG_A}]}),
            "two equal sig values": cj({**ok, "signatures": [{"keyid": "a", "sig": SIG_A}, {"keyid": "b", "sig": SIG_B},
                                                             {"keyid": "c", "sig": SIG_A}]}),
            "payload no text": cj({**ok, "payload": 7}),
            "payload empty": cj({**ok, "payload": ""}),
            "payloadType no text": cj({**ok, "payloadType": ["application/vnd.in-toto+json"]}),
            "NaN": envelope()[:-1] + b',"x":NaN}',
            "nested envelope": b'{"payload":' + b"[" * 5000 + b"]" * 5000 + b"}",
        }
        for name, data in cases.items():
            with self.subTest(name):
                if data is None:
                    with self.assertRaises(Refused):
                        intoto.parse_envelope(envelope().decode())
                else:
                    self.refused(data)

    def test_an_empty_keyid_is_fine_and_keyid_carries_no_meaning(self):
        same = [{"keyid": "", "sig": SIG_A}, {"keyid": "", "sig": SIG_B}]
        self.assertEqual(intoto.parse_envelope(envelope(signatures=same)).signatures, same)

    def test_payload_shape(self):
        def edit(**fields):
            return lambda value: value.update(fields)
        deep = b'{"_type":' + b"[" * 200 + b"]" * 200 + b"}"
        cases = {
            "not JSON": envelope(b"{"), "an array": envelope(b"[]"), "nested": envelope(deep),
            "extra key": envelope(change=edit(extra=MARK)),
            "no predicate": envelope(change=lambda v: v.pop("predicate")),
            "predicate no object": envelope(change=edit(predicate=[MARK])),
            "predicate without repo": envelope(change=lambda v: v["predicate"].pop("repo")),
            "predicate without change": envelope(change=lambda v: v["predicate"].pop("change")),
            "predicate change no object": envelope(change=lambda v: v["predicate"].update(change=MARK)),
            "subject no array": envelope(change=edit(subject={"name": "wouf"})),
            "subject item no object": envelope(change=edit(subject=[MARK])),
            "subject extra key": envelope(change=lambda v: v["subject"][0].update(uri=MARK)),
            "digest no object": envelope(change=lambda v: v["subject"][0].update(digest=MARK)),
            "digest value no text": envelope(change=lambda v: (v["subject"][0]["digest"].update(gitTree=7),
                                                               v["predicate"]["change"].update(tree=7))),
            "_type no text": envelope(change=edit(_type=True)),
            "NaN": envelope(cj(statement()).replace(b'"files":5', b'"files":NaN')),
        }
        for name, data in cases.items():
            with self.subTest(name):
                self.refused(data)

    def test_a_signed_secret_in_the_statement_outside_the_predicate_is_never_printed(self):
        def leak(value):
            value["subject"][0]["name"] = AWS
        self.refused(envelope(change=leak))


class ModuleTest(unittest.TestCase):
    def test_no_static_import_of_another_leaf_module(self):
        tree = ast.parse(INTOTO.read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "a relative import would name a leaf unseen")
                names.add(node.module)
                names.update(f"{node.module}.{alias.name}" for alias in node.names)
            elif isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
        teamlib = {name for name in names if name and name.startswith("teamlib")}
        self.assertLessEqual(teamlib, {"teamlib.core", "teamlib.core.die", "teamlib.core.say",
                                       "teamlib.core.team_dir"})

    def test_nothing_signs_or_writes(self):
        source = INTOTO.read_text(encoding="utf-8")
        for word in ("subprocess", "ssh-keygen", "write_bytes", "write_text", "os.replace"):
            self.assertNotIn(word, source)


if __name__ == "__main__":
    unittest.main()
