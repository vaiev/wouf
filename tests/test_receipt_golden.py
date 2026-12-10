"""The frozen v1 record (REL022 T-K): tests/golden/receipt-v1.json is one attestation the team published before
0.2.2, and tests/golden/allowed_signers its signer line. Whatever a later schema adds, these bytes parse as they are
and their signature stays good: wouf.receipt.v1 is accepted byte for byte."""

from __future__ import annotations

import json
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents" / "bin"))
from teamlib import receipt  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402

GOLDEN = ROOT / "tests" / "golden" / "receipt-v1.json"
SIGNERS = ROOT / "tests" / "golden" / "allowed_signers"


def setUpModule() -> None:
    isolate_wouf_env()


class GoldenV1Test(unittest.TestCase):
    def setUp(self) -> None:
        self.data = GOLDEN.read_bytes()

    def test_the_published_bytes_parse_and_are_their_own_canonical_form(self) -> None:
        parsed = receipt.parse(self.data)
        self.assertEqual(set(parsed), {"receipt", "sig"})
        self.assertEqual(parsed["receipt"]["schema"], "wouf.receipt.v1")
        self.assertEqual(receipt.canonical(parsed) + b"\n", self.data)
        self.assertEqual(receipt.stored(parsed["receipt"], parsed["sig"]), self.data)

    def test_the_v1_key_sets_are_the_published_ones(self) -> None:
        body = receipt.parse(self.data)["receipt"]
        self.assertEqual(tuple(sorted(body)), tuple(sorted(receipt.TOP_KEYS)))
        self.assertEqual(sorted(body["change"]), sorted(receipt.CHANGE_KEYS))
        self.assertEqual(sorted(body["gate"]), sorted(receipt.GATE_KEYS))
        self.assertTrue(body["runs"])
        for run in body["runs"]:
            self.assertEqual(sorted(run), sorted(receipt.RUN_KEYS))
        for name, keys in (("top", receipt.TOP_KEYS), ("change", receipt.CHANGE_KEYS), ("gate", receipt.GATE_KEYS),
                           ("run", receipt.RUN_KEYS)):
            self.assertEqual(receipt.keys_of(receipt.SCHEMA, name), keys)
            self.assertEqual(receipt.keys_of(receipt.SCHEMA_V2, name)[:len(keys)], keys)

    def test_every_check_passes_under_its_own_schema_and_never_as_v2(self) -> None:
        body = receipt.parse(self.data)["receipt"]
        receipt.check_receipt(body)
        receipt.check_fields(body)
        receipt.check_fields(body, receipt.SCHEMA)
        with self.assertRaises(receipt.Refused) as caught:
            receipt.check_fields(body, receipt.SCHEMA_V2)
        self.assertIn("predicate misses the key", str(caught.exception))

    def test_a_refusal_of_the_published_body_names_receipt(self) -> None:
        body = receipt.parse(self.data)["receipt"]
        body["change"]["files"] = 0
        with self.assertRaises(receipt.Refused) as caught:
            receipt.check_receipt(body)
        self.assertEqual(str(caught.exception), "receipt.change.files must be a whole number from 1")

    @unittest.skipUnless(shutil.which("ssh-keygen"), "needs OpenSSH's ssh-keygen (8.7 or newer) for -Y verify")
    def test_the_published_signature_is_good_against_its_signer_line(self) -> None:
        parsed = receipt.parse(self.data)
        self.assertTrue(receipt.signature_ok(parsed["receipt"], parsed["sig"], SIGNERS))
        changed = json.loads(receipt.canonical(parsed["receipt"]))
        changed["change"]["files"] += 1
        self.assertFalse(receipt.signature_ok(changed, parsed["sig"], SIGNERS))


if __name__ == "__main__":
    unittest.main()
