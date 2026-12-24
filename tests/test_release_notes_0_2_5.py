"""The release notes of 0.2.5 (T-57), in the form of tests/test_release_notes_0_2_4.py, which keeps the 0.2.4 pins: the
body of the changelog section is pinned byte for byte, nothing from `## [0.2.5]` down changed, every task of the
release has its entry, no banned word and no long dash, the roadmap's section "New in 0.2.5" stands as pinned, and
every item of it cites a `file::symbol` that is defined. The pins of the texts that name the latest release moved to
tests/test_release_notes_0_2_6.py with 0.2.6."""

from __future__ import annotations

import hashlib
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_readme_claims import BANNED, DASHES, NEVER  # noqa: E402
from test_release_notes import read, section, symbols  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HEADING = re.compile(r"^## \[0\.2\.5\] - (2026-12-DD|\d{4}-\d{2}-\d{2})\n", re.M)
NEXT = "## [0.2.4] - 2026-12-19\n"
OLD = "## [0.2.5] - 2026-12-21\n"
# sha256 of CHANGELOG.md from its line `## [0.2.5] - 2026-12-21` to the end, as at 35b5d01, the base of 0.2.6.
OLD_SHA256 = "82f5f0ea6c2fa74c9b8bb20e2328d1c0ae7f7b82b5a4e36424cf3f910517a359"
TASKS = ('T-47', 'T-48', 'T-50', 'T-51', 'T-52', 'T-53', 'T-54')

# The body of the section `## [0.2.5] - DATE`, after its heading line and up to `## [0.2.4]`, line by line. A long
# line is a string split at blanks; "{date}" stands for the date of the heading.
BODY = (
    '',
    ('The seventh release; it follows 0.2.4 and has no upgrade step (`.agents/upgrade/0.2.5.md`). '
     '`.agents/team/config.ini` is kept as it is, and the upgrade never touches bot storages or logins. One '
     'config key is new and optional, `[runner.<runner>] version`, documented in the comments of the shipped '
     "`config.ini`, which sets it for Claude Code and Codex: a team's own `config.ini` pins nothing until the "
     'team sets the key, and its runs take whatever their install line got, as before. One thing changes '
     'without a config edit: a runner command that starts Claude Code with `--bare` no longer gets '
     '`CLAUDE_CODE_OAUTH_TOKEN` (T-50).'),
    '',
    '### Added',
    '',
    ('- Each run records the version its runner CLI reports as `cli_version` in its `run.json` (asked in the '
     'box before the agent CLI starts in container and bwrap mode, `unknown` in host mode), and `team result` '
     'shows it (T-48)'),
    ('- One version per runner CLI: `[runner.X] version`, which an install line takes as `{version}`; the '
     'shipped config pins Claude Code and Codex, a boxed run stops before the agent CLI starts when the CLI '
     'reports another version (unknown included), and `team doctor` compares the pin where the bots run (T-50)'),
    ('- `team update-cli [RUNNER]`, the checked update step: the release npm offers, the releases since the '
     'pin and their changelog lines about headless runs, keys, sandbox and removals, then the steps that take '
     'it; it changes nothing (T-50)'),
    ('- A runner command that starts Claude Code with `--bare` never gets `CLAUDE_CODE_OAUTH_TOKEN`, which '
     'bare mode does not read: without another stored key the run stops before anything is staged, and `team '
     'doctor` names it (T-50)'),
    ('- `verifier/wouf-verify.py`, the verifier in one file for people without WOUF: it needs Python 3.9 or '
     'newer (the standard library alone), git and `ssh-keygen` from OpenSSH 8.7 or newer, and no other WOUF '
     'code. For an attestation of the DSSE form that `team attest make` stored, given the same `--key` and '
     '`--signers`, it ends with the same exit code and final line as `team attest verify`; '
     '`tests/test_wouf_verify.py` runs both on the same attestations, clones and signers files, also in the CI '
     'job `interop`. Where it differs on purpose is listed in `docs/RECEIPTS.md` under "One file" (T-51)'),
    ('- `skills/dispatch.md`, step 10, shared usage: where bots and the lead share one usage window, one lead '
     'session and at most two reviewed flows at once, and no dispatch once it runs low, so that no review gets '
     'cut; `[budget]` caps bots only. An instruction to the lead, which no code enforces (T-52)'),
    ('- `team status` and `team context` list the claims gone quiet: every task in state working with no state '
     'change, run or flow step for 24 hours or more, oldest first, each with its owner, the hours and the time '
     'of its last change in UTC, at most 10 and then a count; the heading names the way out, `team task todo '
     '<task> --reason "claim gone quiet"` or let it run on, and step 12 of `skills/dispatch.md` tells the lead '
     'to check each one. Nothing is freed by itself (T-53)'),
    ('- `skills/dispatch.md`, step 11, blind reviews: a later review round gives each reviewer the head and '
     'the brief, never the other verdict; a test pins that the brief `team flow` writes for a later review '
     "round is the first round's but for the head and the round (T-54)"),
    '',
    '### Changed',
    '',
    ("- README: the two sentences on where bots run now say that WOUF's own team runs its bots in `bwrap` and "
     'that the container flow is tested with Docker and a stand-in agent CLI (T-47)'),
    '',
    '### Known limits',
    '',
    ('What 0.2.5 does not show or does not hold, from the texts of its pull requests, each checked again on '
     'this release.'),
    '',
    'Runner versions and `--bare`:',
    '',
    ("- A runner's pin is a check of what `<cli> --version` prints, in the box before the agent CLI starts, "
     "not of the binary's bytes: `npm install` at a version pins the package, not the digests of what it "
     'downloads, and a program that prints the pinned version passes (T-50).'),
    ('- The shipped `config.ini` pins no version of Antigravity (agy), because its installer takes no version: '
     'a team sets `[runner.agy] version` itself to what `agy --version` names, and a run then stops when the '
     'CLI reports another one (T-50).'),
    ('- Only a boxed run (`bwrap`, container) has the check: a host run starts whatever CLI this computer has '
     'and records `unknown` as its `cli_version`; `team doctor` names a host CLI that differs from the pin, '
     'and nothing stops such a run. `team bot login` starts the CLI in its box without the check (T-48, T-50).'),
    ('- A pinned CLI whose `--version` fails or takes longer than 10 seconds stops the run like one that '
     "reports another version: exit 78, with the reason in the `wouf-cli-pin` line of the run's output. Only "
     'the first line the CLI prints counts, 80 characters of it, error output included: a CLI that prints a '
     'warning before its version stops the run too (T-50).'),
    ("- `team doctor` asks the CLI outside a run, in the team prefix's sandbox (`bwrap`), the team image "
     '(container) or on this computer (host): where it cannot ask, it says so in a note line and compares '
     'nothing, and in container mode its question has only the 10 seconds inside the container, no time limit '
     'on the container engine itself (T-50).'),
    ("- A `--bare` is found in the text of the runner's command, wrappers, quoting and nested quoted scripts "
     'included; it is not found in a script file the command calls, where the shell builds it by expansion, or '
     'where only `effort_arg`, `mcp_arg` or `model_flag` adds it: such a run gets the OAuth token, which bare '
     'mode ignores. The check reads text: a command that holds `claude` and the word `--bare` counts, whatever '
     'program takes the flag, and bare mode reached another way is not seen, a later Claude Code that makes it '
     'the default included; against that a team has only its pin (T-50).'),
    ("- For a command with `--bare`, any stored key that the runner's `auth` names, other than the OAuth "
     "token, lets the run start, though for Anthropic's own API bare mode reads only `ANTHROPIC_API_KEY` or an "
     "`apiKeyHelper` from `--settings`, by Claude Code's own help text. A bare command that relies on an "
     "`apiKeyHelper` or on another provider's credentials, with no such stored key, is stopped (T-50)."),
    ("- `team update-cli` is a reading aid and changes nothing: it reads npm's registry and, for Claude Code "
     'and Codex, their changelog over https from this computer; it shows only the changelog lines that match '
     'its list of keywords, at most 12 for a release and 80 in all, then counts; a change that names none of '
     'the keywords is not shown, a pre-release on either side is not compared, and a runner whose install line '
     'takes no npm package at `{version}` gets no registry check. Nothing checks that a person read the lines '
     '(T-50).'),
    ('- Inside a box, the commands an agent CLI runs share its process tree and can read its environment, the '
     'stored key included: a boxed Claude Code worker printed its OAuth token this way on 2026-12-17. Claude '
     "Code's `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` would hide it, but it starts a sandbox of its own for each "
     'command, and in a WOUF box every command then failed closed (a probe on 2026-12-19), so WOUF leaves it '
     'off. The structural answer is the key proxy of 0.2.4, where the bot holds a stand-in only; it takes API '
     "keys, not a subscription's token (T-50)."),
    '',
    "Claims gone quiet and the lead's rules:",
    '',
    ('- The list of claims gone quiet is a display: nothing frees a claim, the 24 hours are fixed, with no '
     "config key, and at most 10 claims are listed before a count. Only tasks in the team's event store are "
     'listed: a team without events gets no list, and a row set to working by hand in `board.md` is not listed '
     '(T-53).'),
    ("- A run's or a flow step's time up to five minutes ahead of now counts as a change, for a clock that "
     'runs a little ahead; one further ahead is ignored. The task ids and times are those the records state, a '
     "bot's records included: a record that names a task, or one record after another dated a little ahead, "
     "keeps that task's claim off the list. A task whose own time cannot be read is left out of the list "
     '(T-53).'),
    ("- A task whose own id has the form of a flow's run, such as `T-1.r2`, `T-1.scout` or `T-1.research`, "
     'counts as activity of `T-1` (T-53).'),
    ('- The three new steps of `skills/dispatch.md` are instructions to the lead, which no code enforces: '
     "nothing limits the lead to one session or to two flows at once, `[budget]` does not count the lead's own "
     'usage, and a review round the lead briefs by hand is blind only when the lead keeps the other verdict '
     'out of its brief; the test pins only the briefs `team flow` writes (T-52, T-54).'),
    '',
    'The verifier in one file:',
    '',
    ('- `verifier/wouf-verify.py` differs from `team attest verify` on purpose, as `docs/RECEIPTS.md` lists '
     'under "One file", among them: `--key` is required, the target is a file, a file of the 0.2.1 form is '
     "refused, a person's countersignature is not checked, no revocation file is read, and `--help` ends 2. "
     'The body is checked for the fields it reads, not by the full checker of `wouf.receipt.v2`: a signed body '
     'that checker refuses, which only a key holder can make, ends `refused: form: invalid attestation` with '
     '`team attest verify` and can pass here (T-51).'),
    ('- The same final line and exit code hold for an attestation of the DSSE form that `team attest make` '
     'stored, given the same `--key` and `--signers`; the test compares the two tools on the attestations, '
     'clones and signers files it builds, not on every input (T-51).'),
    ('- In a clone of the public repository, whose history is rebuilt for each release, both tools end '
     '`partial` (exit 3) for the two attestations that 0.2.4 added, without `--commit` or with their own '
     'landed id, and `refused: subject: tree binding` (exit 1) with the release commit: the export holds '
     'neither commit they name, and the release tree is not theirs. This was checked by hand on 2026-12-20, '
     'not by a test (T-51).'),
    '',
)

# The roadmap's section "New in 0.2.5", as it stands in its file; "{date}" stands for the date of the heading. The
# texts that name the latest release or what comes after it moved to tests/test_release_notes_0_2_6.py.
ROADMAP_NEW = (
    '## New in 0.2.5\n'
    '\n'
    'Not in 0.2.4; `CHANGELOG.md` lists them under "[0.2.5] - {date}", with the known limits. There is no '
    "upgrade step. One config key is new and optional, `[runner.<runner>] version`: a team's own `config.ini` "
    'is kept, so it pins nothing until the team sets the key (`.agents/upgrade/0.2.5.md`).\n'
    '\n'
    "- The version each run's runner CLI reports, as `cli_version` in the run's `run.json`, and in `team "
    'result`: in container and bwrap mode the run script asks the boxed CLI once with `--version`, in the '
    'box, before the agent CLI starts; a host run, a run skipped over its budget and one that never started '
    'record `unknown` (`teamlib/usage.py::cli_version_step`, `teamlib/usage.py::cli_version_kept`, '
    '`teamlib/usage.py::cli_version_line`, `teamlib/run.py::stage_run`, `teamlib/run.py::collect`).\n'
    '- One version per runner CLI, `[runner.X] version`: the shipped config pins Claude Code and Codex (their '
    'install lines take `{version}`), a boxed run stops before the agent CLI starts when the CLI reports '
    'another version, unknown included, and `team doctor` compares the pin where the bots run; a host run is '
    'not checked (`teamlib/core.py::runner_pin`, `teamlib/core.py::install_line`, '
    '`teamlib/core.py::pin_matches`, `teamlib/usage.py::cli_version_step`, `teamlib/status.py::pin_doctor`, '
    '`teamlib/status.py::observed_version`).\n'
    '- A runner command that starts Claude Code with `--bare` never gets the OAuth token, which bare mode '
    'does not read: without another stored key of its `auth` the run stops before anything is staged, and '
    '`team doctor` names it (`teamlib/keyroute.py::bare_claude`, `teamlib/keyroute.py::bare_secrets`, '
    '`teamlib/keyroute.py::bare_check`, `teamlib/keyroute.py::key_choice`).\n'
    '- `team update-cli` is the checked update step of the runner CLIs: for each pinned runner whose install '
    'line takes an npm package at `{version}`, the release npm offers, the releases since the pin and the '
    'lines of their changelog to read, then the steps that take it; it changes nothing '
    '(`teamlib/upkeep.py::do_update_cli`, `teamlib/upkeep.py::runner_report`, `teamlib/upkeep.py::marked`).\n'
    '- `team status` and `team context` list the claims gone quiet: every task in state working with no state '
    'change, run or flow step for 24 hours or more, with how to free one by hand; nothing frees itself '
    '(`teamlib/status.py::quiet_claims`, `teamlib/status.py::last_change`).\n'
    "- The lead's dispatch skill has three more steps: shared usage, blind reviews and claims gone quiet. "
    'They are instructions to the lead; the brief `team flow` writes for a later review round is the first '
    "round's but for the head and the round (`skills/dispatch.md`, `teamlib/flow.py::flow_brief`).\n"
    '- The verifier in one file, `verifier/wouf-verify.py`, for people without WOUF: Python 3.9 or newer, git '
    'and `ssh-keygen`, no other WOUF code. For an attestation of the DSSE form that `team attest make` '
    'stored, given the same `--key` and `--signers`, it ends with the same exit code and final line as `team '
    'attest verify`, and `tests/test_wouf_verify.py` compares the two; where it differs on purpose is listed '
    'in `docs/RECEIPTS.md` under "One file" (`verifier/wouf-verify.py::main`, '
    '`teamlib/verify.py::do_verify`).\n'
    '\n'
)


def date() -> str:
    found = HEADING.findall(read("CHANGELOG.md"))
    if len(found) != 1:
        raise AssertionError("CHANGELOG.md needs exactly one heading `## [0.2.5] - 2026-12-DD` or with a real date")
    return found[0]


class ChangelogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = read("CHANGELOG.md")
        self.date = date()

    def body(self) -> str:
        start = HEADING.search(self.text).end()
        return self.text[start:self.text.index(NEXT)]

    def test_the_section_body_is_pinned_byte_for_byte(self) -> None:
        self.assertEqual(self.body(), "\n".join(BODY).replace("{date}", self.date) + "\n")

    def test_nothing_from_0_2_5_down_changed(self) -> None:
        old = self.text[self.text.index(OLD):]
        self.assertEqual(hashlib.sha256(old.encode("utf-8")).hexdigest(), OLD_SHA256)
        self.assertLess(HEADING.search(self.text).start(), self.text.index(NEXT))

    def test_every_task_of_the_release_has_its_entry(self) -> None:
        changes = self.body()[:self.body().index("### Known limits\n")]
        entries = [line for line in changes.splitlines() if line.startswith("- ")]
        for task in TASKS:
            with self.subTest(task=task):
                self.assertTrue(any(re.search(r"\((T-\w+, )*%s[,)]" % re.escape(task), line) for line in entries))

    def test_the_sections_are_those_of_the_collected_entries(self) -> None:
        headings = [line for line in self.body().splitlines() if line.startswith("### ")]
        self.assertEqual(headings, ["### Added", "### Changed", "### Known limits"])

    def test_each_known_limit_ends_with_its_task_ids(self) -> None:
        limits = self.body()[self.body().index("### Known limits\n"):]
        bullets = [line for line in limits.splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(bullets), 12)
        for line in bullets:
            with self.subTest(line=line[:60]):
                found = re.search(r"\(((?:T-\d+, )*T-\d+)\)\.$", line)
                self.assertIsNotNone(found)
                for task in found.group(1).split(", "):
                    self.assertIn(task, TASKS)

    def test_no_banned_word(self) -> None:
        body = self.body().lower()
        for word in BANNED + NEVER:
            with self.subTest(word=word):
                self.assertNotIn(word, body)

    def test_no_long_dash_in_the_changelog(self) -> None:
        for dash in DASHES:
            self.assertNotIn(dash, self.text)


class OtherTextTest(unittest.TestCase):
    def test_the_new_roadmap_section_stands_as_pinned(self) -> None:
        self.assertEqual(read("docs/ROADMAP.md").count("".join(ROADMAP_NEW).replace("{date}", date())), 1)

    def test_the_new_roadmap_section_has_no_long_dash_and_names_defined_symbols(self) -> None:
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.5")
        for dash in DASHES:
            self.assertNotIn(dash, new)
        cited = re.findall(r"`([\w./-]+)::(\w+)`", new)
        self.assertGreaterEqual(len(cited), 7)
        for name, symbol in cited:
            if name.startswith("verifier/"):  # the verifier in one file is no part of the pack
                path = ROOT / name
            else:
                path = ROOT / ".agents" / "bin" / name if name.startswith("teamlib/") else ROOT / ".agents" / name
            with self.subTest(cited=f"{name}::{symbol}"):
                self.assertTrue(name.startswith(("teamlib/", "bin/", "verifier/")), name)
                self.assertTrue(path.is_file(), path)
                self.assertIn(symbol, symbols(path))

    def test_each_item_of_the_new_roadmap_section_cites_a_symbol(self) -> None:
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.5")
        items = [line for line in new.splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(items), 7)
        for item in items:
            self.assertRegex(item, r"`[\w./-]+::\w+`", item[:60])


if __name__ == "__main__":
    unittest.main()
