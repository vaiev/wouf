"""What the README claims (REL022 T-Q, DECISIONS.md 29): from line 1 to the end of its attestation section every claim is the
owner-approved wording of CLAIMS.md or a sentence whose key phrase is backed by a test in the tree, listed in CLAIMS
below. A sentence without a test is dropped, not weakened. BANNED lists words the README never uses."""

from __future__ import annotations

import ast
import base64
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
RECEIPTS = ROOT / "docs" / "RECEIPTS.md"
GOLDEN_SIGNERS = ROOT / "tests" / "golden" / "allowed_signers"
TEAM = ROOT / ".agents" / "bin" / "team"

# The owner-approved wording (CLAIMS.md, 2026-12-04): line 3 is W1, and S1, S2, S3 and W2 follow in this order
# before the first section.
W1 = "**Verifiable, contained agent work: an agent team in a folder, set up with the AI tool you already use.**"
S1 = ("Before any review, a check without a model compares the changed files with the brief and runs your tests. "
      "An approval counts only for the exact commit it names. Each landed change gets a signed landing attestation "
      "that anyone with the team's public key can check offline, without WOUF code.")
S2 = ("Each bot works in its own sandbox with nothing of your computer mounted, and no sandbox receives the signing "
      "key. With `network = egress` a bot reaches only the hosts on its list. The gate refuses a change to "
      "configuration your computer would execute unless the brief names that file. `mode = host` has no sandbox.")
S3 = ("An attestation shows what the team recorded and signed, not that the code is right. Roles and rules are "
      "instructions to models; only the sandbox, the gate, the exact-commit approval and the signature are checked "
      "by code.")
W2 = "A review by a bot is a review by a model, not by a second person."
SECTION = "A landing attestation for each landed change"

# The scope byte for byte (DECISIONS.md 29): its blocks in order, joined by one blank line. A paragraph is a tuple
# of sentences joined by one space; a code block is a string. Each sentence is owner-approved wording (a heading, W1,
# or a paragraph that is S1, S2, S3 or W2), one of KEPT, or holds the key phrase of a row of CLAIMS. Nothing here
# parses Markdown, so no shape of an added fence, line or byte escapes the comparison.
BLOCKS = (
    (
     '# WOUF',),
    (
     '**Verifiable, contained agent work: an agent team in a folder, set up with the AI tool you already use.**',),
    (
     'Before any review, a check without a model compares the changed files with the brief and runs your tests.',
     'An approval counts only for the exact commit it names.',
     "Each landed change gets a signed landing attestation that anyone with the team's public key can check offline, without WOUF code.",),
    (
     'Each bot works in its own sandbox with nothing of your computer mounted, and no sandbox receives the signing key.',
     'With `network = egress` a bot reaches only the hosts on its list.',
     'The gate refuses a change to configuration your computer would execute unless the brief names that file.',
     '`mode = host` has no sandbox.',),
    (
     'An attestation shows what the team recorded and signed, not that the code is right.',
     'Roles and rules are instructions to models; only the sandbox, the gate, the exact-commit approval and the signature are checked by code.',),
    (
     'A review by a bot is a review by a model, not by a second person.',),
    '```bash\ngit clone https://github.com/vaiev/wouf.git && cd wouf && python3 .agents/bin/team demo\n```',
    (
     'The demo runs offline with a fake agent CLI and needs Python 3.9+ and git; part 4, the landing attestation, also needs `ssh-keygen` and is skipped without it (the run then ends `PASS (attestation step skipped)`).',
     'Lines it prints, with the others left out:',),
    "```text\nOffline demo: disposable git repository, fake agent CLI, no model or network calls.\n\n1. Gate stops work outside Paths before review\nteam: gate T-1 red: outside Paths: outside.txt\n\n2. Approval on A does not cover B\nReview parser: stale\n\n3. Within Paths and approved exact head\nT-1 proposed: demo 264b665381cd, review approve; nothing merged\n\n4. Every landed change comes with a landing attestation\nverified 9cee1746f9c2 T-1: signed by demo-team key SHA256:MX2E7vAywDaXW+E4G+W/uHDQMHXbYzt9tzJNIIe/YvI; tree of L = tree of H 264b665381cd; gate green (network host); 1 bot approval(s) on H; authority (lead's record): unknown; writer none; reviewer fake/unknown/fake (configured, not observed); 1 host-box run(s)\nrefused: signature: invalid\nverified-tree f4b3c51797ee0bf37ac2fb903e5cb464672b9940 T-1: signed by demo-team key SHA256:MX2E7vAywDaXW+E4G+W/uHDQMHXbYzt9tzJNIIe/YvI; tree = signed tree of L 9cee1746f9c2; content equal; history, parent and base not checked; gate green (network host); 1 bot approval(s) on H; authority (lead's record): unknown; writer none; reviewer fake/unknown/fake (configured, not observed); 1 host-box run(s)\nrefused: subject: tree binding\nPASS\n```",
    (
     'WOUF is a folder of plain instructions plus six small standard-library Python helpers (`team`, `log`, `secret`, `project`, `federate`, `guard`), which you copy into a project and use with Claude Code, Codex CLI, Antigravity (agy), Grok Build or any agent CLI that reads `AGENTS.md`.',
     'You talk to one lead in your own agent CLI; a worker bot makes the change and a review bot checks it, each in a Docker or Podman container, or `bwrap` on Linux.',
     'Bots run on Claude Code, Codex CLI or Antigravity.',
     'WOUF is only the example name; call your team whatever you like.',),
    (
     '## A landing attestation for each landed change',),
    (
     "Once the team has a signing key, the lead runs `team attest make` after each change lands: it stores a landing attestation, a small file signed with the team's SSH key.",
     '`team attest verify` checks with it that the files that landed are the files that were tested and reviewed, which bots approved that exact commit, and that the gate passed on it; a copy with one field changed is refused, as the demo shows.',
     'For 0.2.2 the stored file is an in-toto Statement in a DSSE envelope, and `team attest export <id> --in-toto` prints it.',
     'The names before 0.2.2, `team receipt ...` and `team verify`, stay as aliases of the same commands.',),
    (
     "The fingerprint of the key that signs WOUF's own attestations is `SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47+Zvauk5Ac1w` (key type ED25519); take it from a source other than the clone you check, for example wouf.dev or the release note of the tag.",
     'An attestation shows what the team recorded and signed, not that the code is right ([docs/RECEIPTS.md](docs/RECEIPTS.md) says what else it does not prove).',
     'Checking needs the WOUF pack (Python 3.9+), git and `ssh-keygen` from OpenSSH 8.7 or newer; the check without WOUF needs `jq`, `base64` and `printf` beside `ssh-keygen`, run by bash.',),
    (
     "In your own team's clone the landed commit is there, and `team attest verify` checks the record against that commit.",
     'There exit 0 does not mean a pinned key: compare the fingerprint it prints, or pass `--key` there too.',
     "In a clone of the public vaiev/wouf repository, an export with a history of its own, only an attestation whose landed tree equals the tree of a released commit verifies, by tree, and only when you name that commit by its id and give the key's fingerprint from a source other than the clone:",),
    '```sh\nteam attest verify receipts/<landed id>.json --commit <full id of the release commit> --key SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47+Zvauk5Ac1w\n```',
    (
     'Accept it only when it ends 0 and its final line starts `verified-tree` followed by the full id you passed.',
     'Checked without a named commit, the other attestations end `partial` (exit 3): the signature and the record check out, but no commit of the clone carries what they name; named against a release commit with another tree, they are refused (`refused: subject: tree binding`).',),
    (
     '[Checking without WOUF](docs/RECEIPTS.md#checking-without-wouf) is a recipe for bash with `jq`, `base64`, `printf` and `ssh-keygen` and no WOUF code; CI runs it on every pull request.',
     'It shows that this key signed these bytes for this team, with the fingerprint you take from outside the repository, and compares nothing with a clone.',
     'Generic DSSE tools such as cosign cannot check the SSH signature an attestation carries.',
     'A person can countersign the stored bytes with their own SSH key, which the lead adds with `team attest countersign`, and the option `--human-signers FILE` of `team attest verify` checks it against a file of people you keep yourself: it shows that a key holder countersigned.',),
)
PROSE = tuple(block for block in BLOCKS if isinstance(block, tuple))
# The section after the scope.
NEXT = "## Quickstart (no technical background needed)"

# Two sentences in scope that stand as they stood before T-Q (release/0.2.2 208aa59) and claim nothing that is checked.
KEPT = ("Bots run on Claude Code, Codex CLI or Antigravity.",
        "WOUF is only the example name; call your team whatever you like.")
# Dashes no README line holds (CLAIMS.md W3a); a plain hyphen is allowed.
DASHES = ("\u2014", "\u2013")

# Words the README never uses, compared lowercased.
BANNED = ("out of reach", "cannot be changed", "independent review", "two-person", "four-eyes", "dual control",
          "tamper-proof", "audit-proof", "provably", "unforgeable", "guarantees")
# What the attestation section never says: a countersignature is a key holder's, and the outside check shows what a
# key signed, not who checked it.
NEVER = ("verified by anyone", "a person approved", "a human approved")

# Each new or changed sentence of the README up to the end of SECTION: its key phrase and the tests that back it.
CLAIMS = (
    ("Verifiable, contained agent work", (
        "tests/test_demo.py::DemoTest::test_receipt_step_makes_and_verifies_a_receipt_and_refuses_a_tampered_copy",
        "tests/test_engine_calls.py::EngineArgvTest::test_every_container_uses_only_allow_listed_flags_and_volume_name_mounts")),
    # S1
    ("a check without a model compares the changed files with the brief and runs your tests", (
        "tests/test_team_cli_gate.py::GateTest::test_red_for_files_outside_the_paths_before_anything_runs",
        "tests/test_team_cli_gate.py::GateTest::test_red_when_the_command_fails")),
    ("An approval counts only for the exact commit it names", (
        "tests/test_flow_parts.py::ReviewVerdictTest::test_approve_on_another_commit_is_no_approve",
        "tests/test_state_cmd.py::MergeTest::test_proposal_rejects_stale_or_incomplete_approval")),
    ("anyone with the team's public key can check offline, without WOUF code", (
        "tests/test_dsse_outside.py::RecipeTest::test_the_stored_attestation_verifies_and_the_payload_says_what_it_attests",
        "tests/test_dsse_outside.py::RecipeTest::test_the_recipe_names_no_wouf_command_and_runs_under_set_eu")),
    # S2
    ("its own sandbox with nothing of your computer mounted", (
        "tests/test_engine_calls.py::EngineArgvTest::test_every_container_uses_only_allow_listed_flags_and_volume_name_mounts",
        "tests/test_bwrap_isolation.py::BoxArgvTest::test_exactly_the_mount_table_is_bound_and_nothing_else")),
    ("no sandbox receives the signing key", (
        "tests/test_signer_isolation.py::RuleTest::test_receipt_refuses_a_key_in_each_of_the_three",
        "tests/test_signer_isolation.py::EnvironmentTest::test_a_container_is_passed_no_ssh_variable",
        "tests/test_signer_isolation.py::EnvironmentTest::test_bwrap_clears_the_environment_and_its_scope_gets_no_ssh_variable")),
    ("a bot reaches only the hosts on its list", (
        "tests/test_egress_run.py::TopologyTest::test_two_networks_the_proxy_on_both_and_the_bot_on_the_internal_one_only",
        "tests/test_bwrap_egress.py::BwrapEgressTest::test_the_bot_reaches_its_list_through_the_proxy_and_nothing_else")),
    ("refuses a change to configuration your computer would execute unless the brief names that file", (
        "tests/test_gate_paths.py::DenyTest::test_only_class_security_with_the_exact_file_in_paths_is_allowed",
        "tests/test_gate_paths.py::CommandFileTest::test_the_file_the_gate_command_executes_is_denied_when_changed")),
    ("`mode = host` has no sandbox", (
        "tests/test_gate_fail_closed.py::NonceAndRemovalTest::test_a_host_gate_says_that_it_runs_without_a_sandbox",)),
    # S3
    ("shows what the team recorded and signed, not that the code is right", (
        "tests/test_verify.py::RecordLineTest::test_a_v2_record_names_authority_tools_and_host_runs",)),
    ("only the sandbox, the gate, the exact-commit approval and the signature are checked by code", (
        "tests/test_engine_calls.py::EngineArgvTest::test_every_container_uses_only_allow_listed_flags_and_volume_name_mounts",
        "tests/test_team_cli_gate.py::GateTest::test_red_for_files_outside_the_paths_before_anything_runs",
        "tests/test_flow_parts.py::ReviewVerdictTest::test_approve_on_another_commit_is_no_approve",
        "tests/test_verify.py::VerifyTest::test_bad_signature_and_wrong_subject")),
    # W2
    ("a review by a model, not by a second person", (
        "tests/test_verify.py::RecordLineTest::test_a_v1_record_has_bot_approvals_and_no_authority",
        "tests/test_demo.py::DemoTest::test_receipt_step_makes_and_verifies_a_receipt_and_refuses_a_tampered_copy")),
    # The demo
    ("The demo runs offline", ("tests/test_demo.py::DemoTest::test_receipt_step_needs_no_network",)),
    ("part 4, the landing attestation, also needs `ssh-keygen`", (
        "tests/test_demo.py::DemoTest::test_receipt_step_is_skipped_without_ssh_keygen",)),
    ("Lines it prints, with the others left out", (
        "tests/test_demo.py::DemoTest::test_every_sample_line_is_a_line_of_a_real_run",
        "tests/test_readme_claims.py::ReadmeTest::test_every_line_of_the_sample_is_a_line_of_a_real_run")),
    # What WOUF is
    ("six small standard-library Python helpers", ("tests/test_pack.py::OpenSourceFilesTest::test_helpers_are_executable",)),
    ("a Docker or Podman container, or `bwrap` on Linux", (
        "tests/test_engine_calls.py::EngineArgvTest::test_every_container_uses_only_allow_listed_flags_and_volume_name_mounts",
        "tests/test_bwrap_isolation.py::BoxArgvTest::test_exactly_the_mount_table_is_bound_and_nothing_else")),
    # The attestation section
    ("the lead runs `team attest make`", (
        "tests/test_demo.py::DemoTest::test_receipt_step_prints_its_commands_and_no_private_key",)),
    ("the files that landed are the files that were tested and reviewed", (
        "tests/test_verify.py::VerifyTest::test_inconsistent_records_fail",
        "tests/test_verify_tree.py::CaseA::test_the_landed_commit_carries_the_check")),
    ("a copy with one field changed is refused", (
        "tests/test_demo.py::DemoTest::test_receipt_step_makes_and_verifies_a_receipt_and_refuses_a_tampered_copy",)),
    ("an in-toto Statement in a DSSE envelope", (
        "tests/test_attest_cli.py::EqualUnderBothNamesTest::test_export_in_toto_is_byte_equal_under_both_names",
        "tests/test_dsse_sign.py::SignTest::test_sign_writes_envelope_bytes_the_parser_and_the_reader_accept")),
    ("stay as aliases of the same commands", (
        "tests/test_attest_cli.py::RegistryTest::test_attest_and_receipt_are_one_handler_and_verify_keeps_its_own_name",
        "tests/test_attest_cli.py::EqualUnderBothNamesTest::test_every_action_gives_the_same_under_both_names")),
    ("`SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47+Zvauk5Ac1w`", (
        "tests/test_readme_claims.py::ReadmeTest::test_the_fingerprint_is_that_of_the_published_signer_line",
        "tests/test_receipt_golden.py::GoldenV1Test::test_the_published_signature_is_good_against_its_signer_line")),
    ("`ssh-keygen` from OpenSSH 8.7 or newer", ("tests/test_receipt.py::SignatureTest::test_without_ssh_keygen_signing_refuses",)),
    ("the check without WOUF needs `jq`", (
        "tests/test_dsse_outside.py::RequireTest::test_with_the_variable_a_missing_tool_fails_and_without_it_skips",)),
    ("checks the record against that commit", (
        "tests/test_verify.py::VerifyTest::test_complete_and_partial",
        "tests/test_verify_tree.py::CaseA::test_the_landed_commit_carries_the_check")),
    ("exit 0 does not mean a pinned key", ("tests/test_verify.py::VerifyTest::test_complete_and_partial",)),
    ("only an attestation whose landed tree equals the tree of a released commit verifies, by tree", (
        "tests/test_verify_tree.py::CaseB::test_a_named_commit_with_the_signed_tree",)),
    ("only when you name that commit by its id and give the key's fingerprint from a source other than the clone", (
        "tests/test_verify_tree.py::Pin::test_the_result_is_the_same_wherever_the_signers_file_lies",
        "tests/test_verify_tree.py::CaseB::test_head_with_the_signed_tree_is_compared_but_no_commit_was_named")),
    ("its final line starts `verified-tree` followed by the full id you passed", (
        "tests/test_verify_tree.py::CaseB::test_a_named_commit_with_the_signed_tree",)),
    ("the other attestations end `partial`", (
        "tests/test_verify_tree.py::CaseB::test_no_named_commit_and_no_match_is_partial_without_a_search",)),
    ("refused (`refused: subject: tree binding`)", (
        "tests/test_verify_tree.py::CaseB::test_a_named_commit_with_another_tree_is_refused",)),
    ("this key signed these bytes for this team", (
        "tests/test_dsse_outside.py::RecipeTest::test_a_signed_statement_of_another_kind_or_team_fails",
        "tests/test_dsse_outside.py::RecipeTest::test_one_changed_payload_byte_fails")),
    ("the fingerprint you take from outside the repository", (
        "tests/test_dsse_outside.py::RecipeTest::test_another_key_or_another_fingerprint_fails",)),
    ("CI runs it on every pull request", (
        "tests/test_dsse_outside.py::WorkflowTest::test_the_job_runs_the_three_modules_and_fails_on_a_skip",)),
    ("Generic DSSE tools", (
        "tests/test_dsse_sign.py::SignTest::test_the_team_signature_is_an_ssh_signature_over_the_pae_under_the_v2_namespace",)),
    ("a key holder countersigned", (
        "tests/test_countersign.py::AddTest::test_one_entry_is_added_and_payload_and_team_signature_stay_equal",
        "tests/test_countersign_verify.py::GoodTest::test_a_countersignature_by_a_listed_key_is_printed_with_its_fingerprint_and_name",
        "tests/test_dsse_outside.py::CountersignedTest::test_a_person_of_your_signers_file_countersigned")),
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def scope() -> str:
    """The README from line 1 to the end of the attestation section."""
    text = read(README)
    start = text.index(f"\n## {SECTION}\n")
    end = text.find("\n## ", start + 1)
    return text if end < 0 else text[:end + 1]


def joined(blocks) -> str:
    """The scope as BLOCKS spell it, up to the blank line before the next section."""
    return "\n\n".join(block if isinstance(block, str) else " ".join(block) for block in blocks) + "\n\n"


def defined(spec: str) -> bool:
    """Whether `file::Class::test` names a test method of that class in that file."""
    path, cls, name = spec.split("::")
    tree = ast.parse(read(ROOT / path))
    return any(isinstance(node, ast.ClassDef) and node.name == cls and
               any(isinstance(item, ast.FunctionDef) and item.name == name for item in node.body)
               for node in tree.body)


class ReadmeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = read(README)
        self.scope = scope()

    def test_line_3_is_the_approved_line(self) -> None:
        self.assertEqual(self.text.splitlines()[:3], ["# WOUF", "", W1])

    def test_the_approved_paragraphs_follow_in_order_before_the_first_section(self) -> None:
        head = self.text[:self.text.index("\n## ")]
        places = [head.find("\n\n" + part + "\n\n") for part in (S1, S2, S3, W2)]
        self.assertNotIn(-1, places, places)
        self.assertEqual(places, sorted(places))
        self.assertLess(places[0], head.index("```"))

    def test_the_demo_block_is_the_first_code_block(self) -> None:
        first = re.search(r"^```[^\n]*\n(.*?)^```$", self.text, flags=re.M | re.S)
        self.assertEqual(first.group(1).strip(),
                         "git clone https://github.com/vaiev/wouf.git && cd wouf && python3 .agents/bin/team demo")

    def test_every_claim_is_in_a_sentence_of_prose_and_every_test_behind_it_exists(self) -> None:
        every = [one for part in PROSE for one in part]
        for phrase, tests in CLAIMS:
            with self.subTest(phrase=phrase):
                self.assertTrue(any(phrase in one for one in every), phrase)  # within one sentence (DECISIONS.md 29)
                self.assertTrue(tests)
                for spec in tests:
                    self.assertTrue(defined(spec), spec)

    def test_the_scope_is_blocks_byte_for_byte_and_quickstart_follows(self) -> None:
        self.assertEqual(self.scope, joined(BLOCKS))
        self.assertTrue(self.text[len(self.scope):].startswith(NEXT + "\n"))

    def test_every_sentence_of_prose_is_approved_kept_or_holds_a_backed_claim(self) -> None:
        approved = {"# WOUF", W1, f"## {SECTION}", S1, S2, S3, W2}
        for part in PROSE:
            if " ".join(part) in approved:
                continue
            for one in part:
                with self.subTest(sentence=one[:60]):
                    self.assertTrue(one in KEPT or any(phrase in one for phrase, _ in CLAIMS), one)

    def test_any_added_text_in_scope_changes_the_scope(self) -> None:
        where = self.scope.index("stay as aliases of the same commands.") + len("stay as aliases of the same commands.")
        fence = self.scope.index("```sh\n")
        for added, at in ((" 100% of attacks are stopped.", where), (' "Secure."', where), (" *it is certified.*", where),
                          ("\n\n**It meets every level there is.**", where), ("\n\n## Proven\n\nIt is.", where),
                          ("``` Audited ``` by an outside firm.\n\n", fence), ("  ```\n\nCertified.\n\n  ```\n", fence),
                          ("```text\nproves the code is right\n```\n\n", fence)):
            with self.subTest(added=added):
                self.assertNotEqual(self.scope[:at] + added + self.scope[at:], joined(BLOCKS))

    def test_no_line_holds_a_long_dash(self) -> None:
        for dash in DASHES:
            self.assertNotIn(dash, self.text, repr(dash))

    def test_the_demo_test_compares_this_sample(self) -> None:
        sys.path.insert(0, str(ROOT / "tests"))
        import test_demo  # noqa: E402  (the module's own tests run only under unittest)
        self.assertIn(README, test_demo.SAMPLES)

    @unittest.skipUnless(shutil.which("ssh-keygen"), "needs ssh-keygen for part 4 of the demo")
    def test_every_line_of_the_sample_is_a_line_of_a_real_run(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([sys.executable, str(TEAM), "demo"], cwd=folder, capture_output=True, text=True,
                                  timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        if "\nattestation: skipped" in done.stdout:
            self.skipTest("ssh-keygen cannot make a key here")

        def plain(line):  # commit ids and key fingerprints differ on every run
            return re.sub(r"\b[0-9a-f]{7,40}\b", "ID", re.sub(r"SHA256:[A-Za-z0-9+/]{43}", "SHA256:KEY", line))

        real = iter([plain(line) for line in done.stdout.splitlines()])
        sample = self.text[self.text.index("```text\nOffline demo:") + len("```text\n"):]
        lines = [line for line in sample[:sample.index("\n```\n")].splitlines() if line]
        self.assertGreaterEqual(len(lines), 13)
        for line in lines:  # in the order of the run: each line is found after the one before it
            self.assertIn(plain(line), real, line)

    def test_no_banned_word(self) -> None:
        lowered = self.text.lower()
        for word in BANNED + NEVER:
            self.assertNotIn(word, lowered, word)

    def test_the_attestation_section_says_what_it_shows_and_needs(self) -> None:
        section = self.scope[self.scope.index(f"## {SECTION}"):]
        for words in ("`team attest make`", "`team attest verify`", "`team attest export", "`team attest countersign`",
                      "`team receipt ...`", "`team verify`", "aliases", "SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47",
                      "shows what the team recorded and signed, not that the code is right", "OpenSSH 8.7 or newer",
                      "`jq`", "--key SHA256:", "`partial`", "exit 0 does not mean a pinned key",
                      "cannot check the SSH signature", "a key holder countersigned",
                      "this key signed these bytes for this team", "outside the repository",
                      "(docs/RECEIPTS.md#checking-without-wouf)"):
            self.assertIn(words, section, words)

    def test_the_link_to_the_outside_check_names_a_section_of_the_reference_page(self) -> None:
        self.assertIn("\n## Checking without WOUF\n", read(RECEIPTS))

    def test_every_verify_call_names_the_commit_by_id_and_pins_the_key(self) -> None:
        calls = re.findall(r"team attest verify [^`\n]+", self.text)
        self.assertGreaterEqual(len(calls), 1)
        for call in calls:
            with self.subTest(call=call):
                self.assertIn(" --commit <full id", call)
                self.assertIn(" --key SHA256:", call)

    def test_the_fingerprint_is_that_of_the_published_signer_line(self) -> None:
        words = read(GOLDEN_SIGNERS).split()
        blob = base64.b64decode(words[words.index("ssh-ed25519") + 1])
        print_ = "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
        self.assertEqual(print_, "SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47+Zvauk5Ac1w")
        self.assertIn(f"`{print_}` (key type ED25519)", self.scope)

    def test_the_demo_sample_says_part_4_needs_ssh_keygen(self) -> None:
        before = self.text[:self.text.index("```text\nOffline demo:")].rstrip()
        paragraph = before[before.rindex("\n\n"):]
        self.assertIn("part 4, the landing attestation, also needs `ssh-keygen`", paragraph)
        self.assertIn("`PASS (attestation step skipped)`", paragraph)


if __name__ == "__main__":
    unittest.main()
