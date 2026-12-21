"""The release notes of 0.2.5, in the form of tests/test_release_notes_0_2_4.py, which keeps the 0.2.4 pins: the
body of the changelog section is pinned byte for byte, Unreleased is there once and empty and the 0.2.5 section follows
it, every task of the release has its entry, no banned word and no long dash, every version line and every other text
that names the latest release names 0.2.5 and the date of the heading, no text names an earlier release the latest
one, and every item of the roadmap's section "New in 0.2.5" cites a `file::symbol` that is defined. The heading may
say `2026-12-DD` or a real date, so that the date is set without a change to this test."""

from __future__ import annotations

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

# Where each file says that 0.2.5 is the latest release, with the date of the heading.
VERSION_LINES = {
    "SECURITY.md": "Version 0.2.5, dated {date}, is the latest release (`.agents/VERSION`, `CHANGELOG.md`).",
    "docs/ROADMAP.md": "Version 0.2.5 is the latest release, dated {date} (`.agents/VERSION`, `CHANGELOG.md`); it "
                       "follows 0.2.4, dated 2026-12-19, 0.2.3, dated 2026-12-12,",
    "docs/guide/overview.md": "Version 0.2.5, dated {date}, is the latest release.",
    "docs/guide/limits.md": "Version 0.2.5, dated {date}, is the latest release; 0.2.4, dated 2026-12-19,",
    "docs/guide/SOURCES.md": "- Version 0.2.5, dated {date}, is the latest release, guide describes `main`: "
                             "`CHANGELOG.md::[0.2.5] - {date}`",
}

# The texts that name the latest release or what comes after it, moved here from tests/test_release_notes_0_2_4.py
# with the wording of 0.2.5, and the roadmap's new section, as they stand in their files; "{date}" stands for the
# date of the heading.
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

ROADMAP_AFTER = (
    '## After 0.2.5\n'
    '\n'
    'Plans, not promises. Nothing here has a date.\n'
    '\n'
    "- Waves 4 to 6 of the key proxy in `docs/plans/KEY-PROXY.md`, waiting for the owner's decision: step 10, "
    'the trial\n'
    '  on bwrap, which comes next; step 11, the key proxy in container mode; step 12, the trial on Podman and '
    'Docker.\n'
    '  Whether the key proxy becomes the default under `egress` is decided after step 12.\n'
)

LIMITS = (
    '## Version 0.2.5\n'
    '\n'
    'Version 0.2.5, dated {date}, is the latest release; 0.2.4, dated 2026-12-19, 0.2.3, dated 2026-12-12, '
    '0.2.2, dated 2026-12-10, 0.2.1, dated 2026-11-15, 0.2.0, dated 2026-11-12, and 0.1.0, dated 2026-11-06, '
    'came before it. This guide describes `main`; the changelog says what each contains, and lists the known '
    'limits of 0.2.2, 0.2.3, 0.2.4 and 0.2.5.\n'
    '\n'
    '0.2.5 has no upgrade step. One config key is new and optional, `[runner.<runner>] version`, the one '
    "version of a runner's CLI that the team runs: the shipped `config.ini` sets it for Claude Code and "
    "Codex, and a team's own `config.ini` is kept as it is, so it pins nothing until the team sets the key. "
    'With a pin, a run in `bwrap` or container mode asks the CLI for its version in the box, before the agent '
    'CLI starts, and stops when it reports another one; a host run is not checked, and the pin is a check of '
    'what the CLI prints, not of its bytes. `team update-cli` shows the release npm offers and the changelog '
    'lines to read before a team takes it, and changes nothing. A runner command that starts Claude Code with '
    '`--bare` no longer gets `CLAUDE_CODE_OAUTH_TOKEN`, which bare mode does not read. `team status` and '
    '`team context` list the claims gone quiet, tasks in state working with no state change, run or flow step '
    'for 24 hours or more; nothing frees itself.\n'
    '\n'
    '0.2.4 has one upgrade step, done by hand: a team that registered the guard hook before 0.2.4 changes its '
    "command to `python3 -I .agents/bin/guard hook` in its CLI's settings, since a guard started without `-I` "
    'runs code from `PYTHONPATH`, such as a `sitecustomize`, before its first line; `team update` does not '
    "edit a CLI's settings. The key proxy is in, behind `[egress] keys = proxy`, off by default and only in "
    '`bwrap` mode with `network = egress`; with the switch off no key proxy runs and the model key reaches '
    'the bot as before. `.agents/team/config.ini` is kept as it is; its new keys, `[egress] keys`, `[egress] '
    'key_proxy`, `[budget] requests_per_run` and `[runner.<runner>] key_route`, are documented in its '
    'comments and set to nothing. Since 0.2.4, `team doctor` names a git older than 2.31 or one whose version '
    'it cannot read, and in `bwrap` mode checks a set `[egress] proxy` also with `network = none`.\n'
    '\n'
    '0.2.3 needs no config edit, except where an existing team meets one of three things. `[egress] proxy` '
    'must name a regular file in the project, with no `..` and no link on the way: a name outside the '
    'project, through a link or with `..` is refused, so a run with `network = egress` stops before it '
    'starts, and the prefix build and a login get no network. `team bot login` in `bwrap` mode has network '
    "only through that proxy, which is given the runner's own hosts; the catalog's `egress_proxy.py` lets "
    'only those through, and without it the login has none and says so. Git 2.31 or newer is needed, for `git '
    'fetch --atomic`.\n'
    '\n'
)

SOURCES_NEW = (
    '### Version 0.2.5\n'
    '\n'
    '- Dated {date}, the latest release, guide describes `main`: see Overview, Status; `CHANGELOG.md::[0.2.5] '
    '- {date}`. Test not found.\n'
    '- No upgrade step; `[runner.<runner>] version` new and optional, set by the shipped config for Claude '
    "Code and Codex, a team's own config.ini kept: `.agents/upgrade/0.2.5.md::0.2.5`, "
    '`.agents/team/config.ini::[runner.claude]`. Tests: '
    '`tests/test_upgrade_0_2_5.py::UpgradeTo025Test.test_the_path_from_0_2_4_to_0_2_5_keeps_the_config_bytes`, '
    '`tests/test_upgrade_0_2_5.py::NoteTest.test_the_note_is_a_release_entry_without_steps`, '
    '`tests/test_upgrade_0_2_5.py::ShippedConfigTest.test_claude_code_and_codex_are_pinned_and_agy_is_not`.\n'
    '- With a pin, a boxed run asks the CLI in the box before the agent CLI starts and stops on another '
    'version; a host run is not checked; a check of what the CLI prints: '
    '`.agents/bin/teamlib/usage.py::cli_version_step`, `.agents/bin/teamlib/core.py::pin_matches`, '
    '`docs/DESIGN.md::Known gaps (0.2.5)`. Tests: '
    '`tests/test_runner_pin.py::Step.test_the_pin_goes_on_and_another_version_stops`, '
    '`tests/test_runner_pin.py::Step.test_unknown_and_no_cli_stop`, '
    '`tests/test_runner_pin.py::Run.test_a_boxed_run_carries_the_pinned_step`. A run with a real agent CLI '
    'and a pin: test not found; on 2026-12-20 `npm install` at the two shipped pins gave CLIs that report '
    'them (by hand).\n'
    '- `team update-cli` shows the release npm offers and the changelog lines to read, and changes nothing: '
    '`.agents/bin/teamlib/upkeep.py::runner_report`. Tests: '
    '`tests/test_runner_pin.py::UpdateCli.test_newer_releases_their_keyword_lines_and_the_steps`, '
    '`tests/test_runner_pin.py::UpdateCli.test_up_to_date_no_pin_no_npm_and_unread_sources`; they read '
    'stand-in documents, not npm.\n'
    '- Claude Code with `--bare` gets no `CLAUDE_CODE_OAUTH_TOKEN`: '
    '`.agents/bin/teamlib/keyroute.py::bare_check`, `.agents/bin/teamlib/keyroute.py::bare_secrets`. Tests: '
    '`tests/test_runner_pin.py::Bare.test_the_token_is_never_chosen_for_bare_claude`, '
    '`tests/test_runner_pin.py::Bare.test_a_run_stops_before_staging`.\n'
    '- Claims gone quiet in `team status` and `team context`, nothing frees itself: '
    '`.agents/bin/teamlib/status.py::quiet_claims`. Tests: '
    '`tests/test_quiet_claims.py::Lines.test_only_working_tasks_quiet_for_24_hours_oldest_first`, '
    '`tests/test_quiet_claims.py::Commands.test_context_and_status_name_the_quiet_claim_only`.\n'
    "- One upgrade step, done by hand: the guard hook's command `python3 -I .agents/bin/guard hook` in a "
    "CLI's settings, which `team update` does not edit, so the note has no `Step:` line: "
    '`.agents/upgrade/0.2.4.md::0.2.4`, `INSTALL.md::2. Adapters for the CLI`, '
    '`.agents/bin/teamlib/update.py::upgrade_path`. Tests: '
    '`tests/test_upgrade_0_2_4.py::NoteTest.test_the_note_is_a_release_entry_with_one_manual_step`, '
    '`tests/test_upgrade_0_2_4.py::NoteTest.test_the_note_tells_a_team_to_register_the_guard_hook_with_dash_i`.\n'
    '- The key proxy behind `[egress] keys = proxy`, off by default, only in `bwrap` mode with `network = '
    'egress`; config.ini and bot storages kept by the update; its four keys documented in comments and none '
    'set: `.agents/bin/teamlib/keyroute.py::where_served`, `.agents/team/config.ini::[egress]`. Tests: '
    '`tests/test_upgrade_0_2_4.py::UpgradeTo024Test.test_the_path_from_0_2_3_to_0_2_4_keeps_the_config_bytes`, '
    '`tests/test_upgrade_0_2_4.py::UpgradeTo024Test.test_nothing_changes_until_the_team_sets_the_switch`, '
    '`tests/test_upgrade_0_2_4.py::ShippedConfigTest.test_no_key_of_the_key_proxy_is_set`.\n'
    '- No config edit except the three things, no config key new, config.ini and bot storages kept by the '
    'update: `.agents/upgrade/0.2.3.md::0.2.3`. Tests: '
    '`tests/test_upgrade_0_2_3.py::UpgradeTo023Test.test_the_real_path_from_0_2_2_to_0_2_3`, '
    '`tests/test_upgrade_0_2_3.py::NoteTest.test_the_note_names_each_of_the_three_points`.\n'
)

NEW_TEXT = {
    'SECURITY.md': (
        ("- The known gaps of landing attestations and of the gate's config-path rule that `docs/DESIGN.md` lists "
         'under "Known gaps (0.2.2)", those of runner versions and `--bare` that it lists under "Known gaps (0.2.5)", '
         'and the known limits of 0.2.5, of 0.2.4, of 0.2.3 and of 0.2.2 in `CHANGELOG.md`.\n'),
    ),
    'docs/ROADMAP.md': (
        ROADMAP_NEW,
        ROADMAP_AFTER,
        (
         'Everything 0.1.0 contained, listed here, and what 0.2.0, 0.2.1, 0.2.2, 0.2.3, 0.2.4 and 0.2.5 add ("New '
         'in 0.2.0", "New in 0.2.1", "New in 0.2.2", "New in 0.2.3", "New in 0.2.4" and "New in 0.2.5", below).\n'
        ),
        ('## In progress\n'
         '\n'
         '- `team update` in real use (T-0107).'),
        (
         "- One source for tiers: today a run takes the tier from the command, then the bot's declaration, then "
         '`[tiers]` in `config.ini` (`teamlib/run.py::prepare_model`).\n'
         '- Raw Ed25519 signatures beside the SSH signature, so that generic DSSE tools such as cosign can check '
         'an attestation (a spike first).\n'
         '- An attestation body whose `runs[]` holds every finished run of the task, so that `independence` speaks '
         'of all of them.\n'
         "- Hardware-backed keys (`sk-ssh-ed25519@openssh.com`) for a person's countersignature.\n"
         '- Tool results kept outside the record and bound into the attestation by their digest.\n'
        ),
    ),
    'docs/guide/limits.md': (LIMITS,),
    'docs/guide/SOURCES.md': (
        SOURCES_NEW,
        ('`team doctor` in `bwrap` mode, with `network = egress`, and since 0.2.4 a set one with `network = none` '
         'too: `.agents/bin/teamlib/status.py::bwrap_doctor`. Tests: '
         '`tests/test_doctor_bwrap.py::FirstBotDoctorTest.test_egress_requires_a_proxy_file_in_the_project`, '
         '`tests/test_doctor_bwrap.py::FirstBotDoctorTest.test_offline_checks_a_set_proxy_file_in_the_project_for_the_login`.\n'),
        ('Since 0.2.4 `team doctor` names a git older than 2.31, or one with no version it can read: '
         '`.agents/bin/teamlib/status.py::git_doctor`. Test: '
         '`tests/test_doctor_git.py::DoctorGitVersionTest.test_old_git_is_one_item_naming_both_versions`; a real git '
         'older than 2.31 was not tried.\n'),
    ),
}

# Sentences that a release made untrue stand nowhere in the latest release's texts: those of 0.2.3 that 0.2.4 made
# untrue (T-8, T-17), and the roadmap's plan line of T-48, which said that nothing is pinned (T-50 pins).
GONE = {
    'docs/guide/limits.md': ('`team doctor` checks `[egress] proxy` only with `network = egress`.',
                             '`team doctor` does not check the version.'),
    'docs/guide/SOURCES.md': ('`team doctor` checks that git runs, not its version',
                              '`team doctor` in `bwrap` mode, only with `network = egress`'),
    'docs/ROADMAP.md': ('there is no key proxy yet', 'nothing is pinned or updated'),
    'CHANGELOG.md': ('nothing is pinned or updated',),
}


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

    def test_unreleased_is_there_once_and_empty_and_the_section_follows_it(self) -> None:
        self.assertEqual(self.text.count("## [Unreleased]\n"), 1)
        start = self.text.index("## [Unreleased]\n")
        self.assertEqual(self.text[start:HEADING.search(self.text).start()], "## [Unreleased]\n\n")
        self.assertLess(HEADING.search(self.text).start(), self.text.index(NEXT))

    def test_no_fragment_waits_in_changelog_d(self) -> None:
        self.assertEqual(sorted(path.name for path in (ROOT / "changelog.d").iterdir()), ["README.md"])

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
    def test_every_version_line_names_0_2_5_and_the_date_of_the_heading(self) -> None:
        when = date()
        for name, line in VERSION_LINES.items():
            with self.subTest(file=name):
                self.assertIn(line.replace("{date}", when), read(name))
        self.assertEqual(read(".agents/VERSION"), "0.2.5\n")
        self.assertIn("## Now: what 0.2.5 contains\n", read("docs/ROADMAP.md"))
        self.assertIn("\n## Version 0.2.5\n\nVersion 0.2.5, dated %s" % when, read("docs/guide/limits.md"))
        self.assertIn("\n### Version 0.2.5\n\n- Dated %s, the latest release" % when, read("docs/guide/SOURCES.md"))

    def test_every_new_or_moved_text_stands_as_pinned(self) -> None:
        when = date()
        for name, pieces in NEW_TEXT.items():
            text = read(name)
            for piece in pieces:
                piece = piece if isinstance(piece, str) else "".join(piece)
                with self.subTest(file=name, start=piece[:40]):
                    self.assertEqual(text.count(piece.replace("{date}", when)), 1)

    def test_no_text_names_an_earlier_release_the_latest_one(self) -> None:
        for name in VERSION_LINES:
            with self.subTest(file=name):
                self.assertNotRegex(read(name), r"0\.2\.[234][^.\n]{0,40}(is )?the latest release")

    def test_no_sentence_that_a_release_made_untrue_stands(self) -> None:
        for name, sentences in GONE.items():
            for sentence in sentences:
                with self.subTest(file=name, sentence=sentence[:40]):
                    self.assertNotIn(sentence, " ".join(read(name).split()))

    def test_the_key_proxy_waves_4_to_6_and_no_built_plan_wait_after_0_2_5(self) -> None:
        roadmap = read("docs/ROADMAP.md")
        self.assertNotIn("key proxy", section(roadmap, "## In progress").lower())
        self.assertNotIn("## After 0.2.4\n", roadmap)
        after = " ".join(section(roadmap, "## After 0.2.5").split())
        for words in ("Waves 4 to 6 of the key proxy", "waiting for the owner's decision",
                      "step 10, the trial on bwrap", "step 11, the key proxy in container mode",
                      "step 12, the trial on Podman and Docker"):
            with self.subTest(words=words):
                self.assertEqual(after.count(words), 1)
        for built in ("cli_version", "[runner.X] version", "update-cli"):  # built in 0.2.5: no longer a plan
            with self.subTest(built=built):
                self.assertNotIn(built, after)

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
