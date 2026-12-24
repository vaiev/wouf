"""The README's "Status" section: what ran for real, what was only tried with stand-ins, what does not exist yet.

The section is pinned byte for byte, and every line of "Not checked yet" and "Not built yet" names the sentence of
the README, the roadmap or the limits page it repeats: the list makes those visible at a glance and says nothing new.
"""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STATUS = """## Status

What ran for real, what was only tried with stand-ins, and what does not exist yet.

**Checked in real use or by CI on every pull request**

- The team flow and the gate: WOUF's own hardening tasks ran through `team flow` on WOUF's own repository (see "Built with WOUF" in the README).
- `team demo`: it runs offline in a throwaway folder, and `tests/test_demo.py` checks the README's sample against a real run.
- Checking an attestation with no WOUF code: CI runs the recipe on every pull request.

**Not checked yet**

- The container flow with the real agent CLIs: it is tested with Docker and a stand-in CLI.
- A whole team run on a local model with tool calls.
- Gemini CLI as the lead: it gets an adapter file, nothing more.
- An upgrade with `team update` in real use: no upgrade step from one release to the next has run yet.
- The key proxy outside its tests: it is behind a switch, off by default, and its trial on bwrap comes next.
- Use by anyone but its author: WOUF has been used so far by its author. If you try it, an issue that says what broke is the most useful thing you can send.

**Not built yet**

- The key proxy in container mode.
- A sandbox without a container engine on macOS.
- Connector wiring for Codex CLI.
- Signatures that generic DSSE tools such as cosign can check.
- Hardware-backed keys for a person's countersignature.
- Tool results bound into the attestation by their digest.

These are plans, not promises: see [the roadmap](docs/ROADMAP.md).

"""

# line of the section (its first words) -> the file and the words there that it repeats
SOURCES = (
    ("- The team flow and the gate", "README.md", "its own hardening tasks ran through `team flow` on this repository"),
    ("- Checking an attestation with no WOUF code", "README.md", "no WOUF code; CI runs it on every pull request"),
    ("- The container flow with the real agent CLIs", "README.md",
     "The container flow is tested with Docker and a stand-in CLI."),
    ("- A whole team run on a local model", "README.md",
     "A whole team run on a local model with tool calls is not tested yet."),
    ("- Gemini CLI as the lead", "README.md", "Gemini CLI gets an adapter file for the lead but is not tested."),
    ("- An upgrade with `team update`", "docs/ROADMAP.md#In progress",
     "no upgrade step from one release to the next has run yet"),
    ("- The key proxy outside its tests", "docs/ROADMAP.md#New in 0.2.4",
     "behind the switch `[egress] keys = proxy`, off by default"),
    ("- The key proxy outside its tests", "docs/ROADMAP.md#After 0.2.6", "the trial on bwrap, which comes next"),
    ("- The key proxy in container mode", "docs/ROADMAP.md#After 0.2.6", "the key proxy in container mode"),
    ("- A sandbox without a container engine on macOS", "docs/ROADMAP.md#After 0.2.6",
     "A sandbox without a container engine on macOS"),
    ("- Connector wiring for Codex CLI", "docs/ROADMAP.md#After 0.2.6", "Connector wiring for Codex CLI"),
    ("- Signatures that generic DSSE tools", "docs/ROADMAP.md#After 0.2.6",
     "so that generic DSSE tools such as cosign can check an attestation"),
    ("- Hardware-backed keys", "docs/ROADMAP.md#After 0.2.6", "for a person's countersignature"),
    ("- Tool results bound into the attestation", "docs/ROADMAP.md#After 0.2.6",
     "bound into the attestation by their digest"),
)


# The guide's Limits page carries the same lists under its own "Status" heading (wouf.dev shows that page). Its last
# line names the roadmap as a file, since the guide links only to its own pages.
BODY = STATUS[len("## Status\n\n"):STATUS.index("These are plans, not promises")]
GUIDE = "## Status\n\n" + BODY + "These are plans, not promises; `docs/ROADMAP.md` in the repository lists them.\n\n"


def flat(name: str) -> str:
    """A file with its white space folded; `file#Heading` is that `## Heading` section alone, so a plan that moved
    to another section (because it was built) no longer backs a "not yet" line."""
    name, _, heading = name.partition("#")
    text = (ROOT / name).read_text(encoding="utf-8")
    if heading:
        start = text.index(f"\n## {heading}\n")
        end = text.find("\n## ", start + 1)
        text = text[start:end if end != -1 else len(text)]
    return " ".join(text.split())


class ReadmeStatusTest(unittest.TestCase):
    def setUp(self) -> None:
        self.readme = (ROOT / "README.md").read_text(encoding="utf-8")

    def test_the_section_is_these_bytes_and_limits_follows(self) -> None:
        self.assertEqual(self.readme.count("## Status\n"), 1)
        at = self.readme.index("## Status\n")
        self.assertTrue(self.readme[at:].startswith(STATUS + "## Limits\n"))
        self.assertTrue(self.readme[:at].endswith("\n\n"))

    def test_every_line_repeats_a_sentence_that_stands_elsewhere(self) -> None:
        lines = [line for line in STATUS.splitlines() if line.startswith("- ")]
        for start, name, words in SOURCES:
            self.assertEqual(sum(line.startswith(start) for line in lines), 1, start)
            # the README's own sentence must stand outside the section too
            text = flat(name)
            if name == "README.md":
                self.assertEqual(text.count(" ".join(STATUS.split())), 1)
                text = text.replace(" ".join(STATUS.split()), "")
            self.assertIn(words, text, f"{start}: {name}")
        named = {start for start, _name, _words in SOURCES}
        free = [line for line in lines if not any(line.startswith(start) for start in named)]
        # two lines need no other sentence: the demo line names its own test, and the line on who uses WOUF
        self.assertEqual([line.split(":")[0] for line in free], ["- `team demo`", "- Use by anyone but its author"])
        self.assertTrue((ROOT / "tests/test_demo.py").is_file())

    def test_the_guides_limits_page_carries_the_same_lists(self) -> None:
        self.assertIn("**Not built yet**", BODY)
        limits = (ROOT / "docs/guide/limits.md").read_text(encoding="utf-8")
        self.assertEqual(limits.count("## Status\n"), 1)
        self.assertIn("\n\n" + GUIDE + "## Version ", limits)
        # and the page of sources names where its lines come from
        sources = (ROOT / "docs/guide/SOURCES.md").read_text(encoding="utf-8")
        part = sources[sources.index("\n## Limits\n"):sources.index("\n## Examples\n")]
        self.assertIn("\n### Status\n\n- ", part)
        entry = part[part.index("\n### Status\n"):part.index("\n### Version ")]
        for file, heading in (("README.md", "Status"), ("README.md", "Limits"), ("docs/ROADMAP.md", "In progress"),
                              ("docs/ROADMAP.md", "New in 0.2.4"), ("docs/ROADMAP.md", "After 0.2.6")):
            self.assertIn(f"`{file}::{heading}`", entry)
            self.assertIn(f"\n## {heading}\n", (ROOT / file).read_text(encoding="utf-8"))
        for method in ("test_the_guides_limits_page_carries_the_same_lists",
                       "test_every_line_repeats_a_sentence_that_stands_elsewhere"):
            self.assertIn(f"`tests/test_readme_status.py::ReadmeStatusTest.{method}`", entry)
            self.assertTrue(hasattr(self, method))

    def test_the_section_claims_nothing_it_should_not(self) -> None:
        low = STATUS.lower()
        for word in ("guarantee", "proven", "production", "\u2014", "\u2013", "secure"):
            self.assertNotIn(word, low)
        self.assertTrue((ROOT / "docs/ROADMAP.md").is_file())


if __name__ == "__main__":
    unittest.main()
