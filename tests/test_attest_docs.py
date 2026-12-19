"""The wording of the reference page, the design note, the guide and two skills (REL022 T-D): the signed record of a
landed change is a "landing attestation" and its commands are `team attest ...`. "receipt" stays in the stored
identifiers, which the reference page lists once in its section "Names", and as the word for a run's log line."""

from __future__ import annotations

import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents" / "bin"))
from teamlib import demo  # noqa: E402

TEAM = ROOT / ".agents" / "bin" / "team"
REFERENCE = ROOT / "docs" / "RECEIPTS.md"
GUIDE = ROOT / "docs" / "guide"
SKILLS = ROOT / ".agents" / "skills"
# The sections of the reference page before 0.2.2, in their order; "Names" is the one new section.
SECTIONS = ["Names", "Canonical form: wouf-cj1", "Fields", "DSSE form", "Secret rule", "Signature and trust",
            "A person's countersignature", "Events", "Library", "Export as in-toto", "Offline verification and limits",
            "Checking without WOUF"]
NAMES = ("`team attest make`", "`resign`", "`export`", "`need`", "`verify`", "`team receipt", "`team verify`",
         "`wouf.receipt.v1`", "`wouf-receipt-v1`", "`team/receipts/`", "`refs/notes/wouf-receipts`",
         "`receipt.signed`", "`receipt.resigned`", "`https://wouf.dev/receipt/v1`", '"change receipt"', "0.2.1")
# The only places where the guide pages and the two skills may still say "receipt": stored identifiers and one path.
KEPT = ("team/receipts/", "refs/notes/wouf-receipts", "receipt.signed", "receipt.resigned", "docs/RECEIPTS.md")
WORDED = (GUIDE / "first-ten-minutes.md", GUIDE / "limits.md", SKILLS / "review-merge.md", SKILLS / "setup.md")
# Bytes of skills/review-merge.md and skills/setup.md before T-D (release/0.2.2 efb9fff).
SKILL_BYTES_BEFORE = 4173 + 7795


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def parts(text: str) -> dict:
    """The page by '## ' heading: the text before the first one under '', each section under its title."""
    pieces = re.split(r"^## (.+)\n", text, flags=re.M)
    return {"": pieces[0], **dict(zip(pieces[1::2], pieces[2::2]))}


class ReferencePageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = read(REFERENCE)
        self.parts = parts(self.text)

    def test_the_page_keeps_its_path_and_gets_the_new_title(self) -> None:
        headings = [line for line in self.text.splitlines() if line.startswith("#")]
        self.assertEqual(headings[0], "# Landing attestations")
        self.assertEqual(self.text.splitlines()[0], headings[0])

    def test_the_sections_keep_their_order_and_names_is_the_new_one(self) -> None:
        self.assertEqual([title for title in self.parts if title], SECTIONS)

    def test_names_says_once_which_names_keep_the_old_word(self) -> None:
        names = self.parts["Names"]
        for words in NAMES:
            self.assertIn(words, names, words)
        self.assertRegex(names, r'Up to version 0\.2\.1 [^.]*"change receipt"')

    def test_the_old_names_occur_only_in_names(self) -> None:
        for title, body in self.parts.items():
            if title != "Names":
                for old in ("change receipt", "team receipt", "`team verify"):
                    self.assertNotIn(old, body.lower(), f"{old!r} in section {title!r}")

    def test_the_page_calls_the_record_an_attestation(self) -> None:
        self.assertIn("A landing attestation is a signed record of one landed change.", self.parts[""])
        for command in ("`team attest make`", "`team attest resign`", "`team attest verify`",
                        "`team attest export --in-toto`"):
            self.assertIn(command, self.parts[""], command)
        self.assertIn("team attest verify COMMIT --signers", self.parts["Offline verification and limits"])
        self.assertIn("`team attest export SHA --in-toto [--repo PATH]`", self.parts["Export as in-toto"])


class WordingTest(unittest.TestCase):
    def test_receipt_occurs_only_in_the_kept_identifiers(self) -> None:
        for path in WORDED:
            text = read(path)
            for kept in KEPT:
                text = text.replace(kept, "")
            lines = [line for line in text.splitlines() if "receipt" in line.lower()]
            self.assertEqual(lines, [], path.name)

    def test_the_guide_and_the_skills_name_the_attest_commands(self) -> None:
        for path in WORDED:
            self.assertNotRegex(read(path), r"team verify\b", path.name)
        self.assertIn("`team attest make`", read(GUIDE / "first-ten-minutes.md"))
        self.assertIn("`team attest verify`", read(GUIDE / "first-ten-minutes.md"))
        self.assertIn("`team attest make` refuses", read(SKILLS / "setup.md"))

    def test_the_design_note_has_no_old_name(self) -> None:
        text = read(ROOT / "docs" / "DESIGN.md")
        for old in ("change receipt", "team receipt"):
            self.assertNotIn(old, text.lower())
        for words in ("**The attestation store** (`team/receipts/<landed>.json`, in git) holds one signed landing "
                      "attestation per landed commit", "`team attest make` signs", "`team attest resign SHA`",
                      "`receipt.signed`", "`receipt.resigned`", "`refs/notes/wouf-receipts`"):
            self.assertIn(words, text, words)

    def test_the_run_log_line_is_still_a_receipt(self) -> None:
        # The other meaning of the word is untouched: a run's line in the log.
        text = read(ROOT / "docs" / "DESIGN.md")
        for words in ("Only the bot's own receipts come back", "so each leaves its receipt", "The receipt index is"):
            self.assertIn(words, text, words)


class SkillTest(unittest.TestCase):
    def test_team_skill_review_merge_prints_the_attest_command_and_its_refusal(self) -> None:
        shown = subprocess.run([sys.executable, str(TEAM), "skill", "review-merge"], capture_output=True, text=True,
                               timeout=60)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        for words in ("`team attest make <task> --reviewed <H> --landed <L> --pr <N>`",
                      "`attestation <task>: refused: <why>`",
                      "`team attest make` printed `attestation <L>: stored team/receipts/<L>.json, …`"):
            self.assertIn(words, read(SKILLS / "review-merge.md"), words)
        for words in ("team attest make <task> --reviewed <H> --landed <L> --pr <N>",
                      "attestation <task>: refused: <why>"):
            self.assertIn(words, shown.stdout, words)

    def test_step_5_keeps_the_merge_yes_sentence(self) -> None:
        [step] = [line for line in read(SKILLS / "review-merge.md").splitlines() if line.startswith("5. ")]
        self.assertIn("On yes: `team merge yes <task> --head <sha> --by <handle>` records who decided (a standing "
                      "yes: `--standing D-<n>`, an approved owner decision titled `merge authority …`), a claim, not "
                      "proof; then merge the way the repository merges, never by force.", step)

    def test_the_two_skills_grow_by_at_most_300_bytes(self) -> None:
        size = sum(len((SKILLS / name).read_bytes()) for name in ("review-merge.md", "setup.md"))
        self.assertLessEqual(size, SKILL_BYTES_BEFORE + 300, f"{size} bytes")


class DemoSampleTest(unittest.TestCase):
    def test_the_sample_holds_the_part_4_title_and_the_skip_line_demo_prints(self) -> None:
        with mock.patch.object(demo.shutil, "which", return_value=None):
            step = demo.receipt_step(None, None, "", "")
        self.assertTrue(step["skipped"])
        guide = read(GUIDE / "first-ten-minutes.md")
        sample = guide[guide.index("Offline demo:"):]
        self.assertIn("\n" + step["name"] + "\nattestation ", sample)
        self.assertIn("`attestation: skipped, " + step["reason"] + "`", guide)
        self.assertIn("\nattestation 9cee1746f9c2: stored team/receipts/9cee1746f9c2.json, note "
                      "refs/notes/wouf-receipts, event receipt.signed\n", sample)


class SiteTest(unittest.TestCase):
    def test_the_limits_heading_is_renamed_and_the_old_anchor_stays(self) -> None:
        self.assertIn("\n### Landing attestations\n", read(GUIDE / "limits.md"))
        page = read(ROOT / "site" / "docs-limits.html")
        for anchor in ("limits-landing-attestations", "limits-change-receipts"):
            self.assertEqual(len(re.findall(r'\bid="' + anchor + '"', page)), 1, anchor)
        self.assertNotIn("Change receipts", page)

    def test_the_checked_in_page_is_current(self) -> None:
        check = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_site_docs.py"), "--check"],
                               capture_output=True, text=True, timeout=120)
        self.assertEqual(check.returncode, 0, check.stderr)


if __name__ == "__main__":
    unittest.main()
