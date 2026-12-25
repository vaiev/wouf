"""The release notes of 0.2.7 (T-82), in the form of tests/test_release_notes_0_2_6.py before it was frozen: the body
of the changelog section is pinned byte for byte, Unreleased is there once and empty and the 0.2.7 section follows
it, every task of the release has its entry, the known corrections of the collected bullets stand, no banned word and
no long dash, every version line and every other text that names the latest release names 0.2.7 and the date of the
heading, no text names an earlier release the latest one, and every item of the roadmap's section "New in 0.2.7"
cites a `file::symbol` that is defined. The known limits name what the egress proxy's check and a private key route
do not show and which changes landed with an attestation; "After 0.2.7" starts with the owner's plan for the next
version, and what it says of today holds in the code. No text says that WOUF is the only tool of its kind. The
heading may say `2026-12-DD` or a real date, so that the date is set without a change to this test."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_readme_claims import BANNED, DASHES, NEVER  # noqa: E402
from test_release_notes import read, section, symbols  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HEADING = re.compile(r"^## \[0\.2\.7\] - (2026-12-DD|\d{4}-\d{2}-\d{2})\n", re.M)
NEXT = "## [0.2.6] - 2026-12-24\n"
TASKS = ('T-70', 'T-71', 'T-72', 'T-79', 'T-80', 'T-81')
NOTES = 'T-82'  # the release notes themselves: a known limit may name it beside the tasks above

# The body of the section `## [0.2.7] - DATE`, after its heading line and up to `## [0.2.6]`, line by line. A long
# line is a string split at blanks; "{date}" stands for the date of the heading.
BODY = (
    '',
    ('The ninth release; it follows 0.2.6, and `team update` of 0.2.6 checks its signature by itself, the '
     'first update that does (unless it runs with `--unsigned`): it unpacks nothing until a key in the '
     'installed `.agents/release_signers` signed `SHA256SUMS` (namespace `wouf-release`) and the archive '
     "has the listed digests. `.agents/team/config.ini` and a team's own bots are kept as they are, and "
     'the upgrade never touches bot storages or logins, so three steps are done by hand, each only where '
     'it applies (`.agents/upgrade/0.2.7.md`): a team that runs agy with `network = egress` sets `[egress] '
     'ech` to the three hosts the note names, without which agy cannot sign in (T-70); a team in host mode '
     'with Claude Code copies the new `host_command` line of `[runner.claude]` from the shipped '
     '`config.ini` (T-79); and a `CLAUDE.md` without the line `@AGENTS.md` gets it (T-79). Two config keys '
     'are new and optional, `[egress] ech` and `[egress] key_ca`, and `[runner.<runner>] key_route` takes '
     'a `host=ADDRESS:PORT` that `[egress] private` names too; the comments of the shipped `config.ini` '
     'document them, and it sets none of them (T-70, T-71). Two things change without a config edit: the '
     'egress proxy closes a public tunnel whose TLS server name is not the name the bot asked for, is '
     'missing or is hidden by Encrypted Client Hello, or that carries no TLS at all (T-70); and `team` '
     'alone prints a short start page, so a script that read the list of commands from it calls `team '
     'help` (T-79).'),
    '',
    '### Added',
    '',
    ('- The egress proxy reads the ClientHello of each public `CONNECT name:443` tunnel before any byte '
     'goes on and closes the tunnel when its server name is another, missing or hidden by Encrypted Client '
     'Hello, or when it is no TLS (`sni-mismatch`, `sni-missing`, `ech`, `not-tls`, `hello`, logged '
     '`result=refused`); a private pair is not checked, and the request inside TLS is still not seen '
     '(T-70).'),
    ('- `[egress] ech = HOST ...` in `team/config.ini` (empty by default) names hosts whose ClientHello '
     'may carry an `encrypted_client_hello` extension when its visible server name is the `CONNECT` name, '
     'logged `reason=ok-ech` and counted as `ok` in the record; for those hosts the check shows the '
     'visible name only. A team that runs agy with `network = egress` has to set `[egress] ech = '
     'oauth2.googleapis.com daily-cloudcode-pa.googleapis.com www.googleapis.com` when it updates, or agy '
     'cannot sign in: in the 2026-12-24 check, a full agy run needed ECH exceptions for these three hosts '
     '(T-70).'),
    ('- A key route can end at a model gateway on your own network: with `[egress] keys = proxy`, '
     '`[runner.<runner>] key_route host=ADDRESS:PORT` takes one host:port pair that `[egress] private` '
     "names too, `team` passes it to the key proxy alone (never to the egress proxy), `[egress] key_ca` adds "
     "one CA for the gateway's certificate, the record counts the run's route as one private connection, and "
     '`team doctor` names where each route ends. The switch is required: without it (`keys` empty or `bot`, '
     "the default) the route is not used, the bot holds its model key, and the gateway's pair stays on the "
     "egress proxy's list of `[egress] private`, so the bot can reach the gateway past the key proxy (T-71)."),
    ('- A guide page, "Models behind your own door" (`docs/guide/models.md`), with config blocks for a '
     "model reached through the organisation's gateway (Claude Code and Codex CLI through the key proxy), "
     'Claude Code on Amazon Bedrock, Codex CLI with a model provider of its own, an open model on the '
     "team's own server through `[egress] private` and an office network with `[egress] parent`; each "
     "block is loaded through WOUF's own checks by `tests/test_guide_models.py`, none was run against a "
     'real endpoint, and every vendor statement lists its page and the date it was read (T-72).'),
    '',
    '### Changed',
    '',
    ('- `README.md` says what WOUF is and how to install it before it explains the landing attestation, '
     'and the install line downloads the newest release (`releases/latest/download/install.sh`), with no '
     'version to fill in (T-79).'),
    ('- `team` alone prints a page with the few commands a person needs first, where it printed every '
     'command before: a script that reads the list from bare `team` must call `team help`, which still '
     'lists every one. A mistyped command names the near ones (T-79).'),
    ('- `team setup` at a terminal ends with the next steps in order: the key, where none is stored, then '
     "`WOUF, finish the setup.` to the lead (with the team's own name in place of WOUF); `team init` ends "
     'with a line that can be pasted as it is; the setup skill goes on from there and is told to ask '
     'nothing twice (T-79).'),
    '',
    '### Fixed',
    '',
    ('- After the three-command install, Claude Code did not meet the team in a project with a `CLAUDE.md` '
     'of its own; `team setup` now adds the line `@AGENTS.md` to a `CLAUDE.md` that does not import it, or '
     'makes the file, where Claude Code is used, and leaves a linked file alone. A team that is set up '
     'already and has a `CLAUDE.md` without that line adds it by hand (T-79).'),
    ("- In host mode a Claude Code bot was refused reading the team's rules and its role and writing its "
     'log line, because a headless run cannot answer a permission question; the shipped `host_command` '
     "lets it read this folder's `.agents`, `team/` included, and run `log add`, and a runner's command "
     "may name them as `{pack}` and `{log}`. A team's own `config.ini` is kept as it is: copy the new "
     '`host_command` line of `[runner.claude]` into it (T-79).'),
    ('- With `mode = bwrap` and no `npm` on the computer, `team doctor` names `npm` as what is missing, '
     'and one missing agent CLI is one item, not two (T-79).'),
    ('- `team doctor` says that host mode refuses every run while `[environment] network = egress` is set, '
     'which a team that moved from `bwrap` to `host` met only at its first run (T-79).'),
    ('- `team doctor` in host mode says in a note, not as an item to fix, that an agent CLI reports '
     'another version than the pin, since a host run does not check it (T-79).'),
    ("- `[egress] key_ca` with one CA that the system's store already holds is accepted: the key proxy "
     'counted the CA in its store, where such a CA adds nothing, and refused the file as not holding '
     "exactly one certificate. It now counts the certificates in the file's one PEM block; a file with two "
     'different certificates, a second PEM block of any label or a certificate that is no CA is still '
     'refused (T-80).'),
    ('- `team doctor` in container mode before the team image is built says that the image is not built '
     'yet and that `team image` comes first, instead of saying it could not ask the CLI where its bots '
     'run; where another item to fix stands in the way, the pin adds no line (T-81).'),
    ('- The run-start line of `[egress] private` no longer says "none; the proxy lets exactly these '
     'through" when the pair of the run\'s key route is the only private pair: it says that the egress '
     'proxy lets no private address through and that the pair is reached through the key proxy alone '
     '(T-81).'),
    ('- `team setup --yes` says where a `CLAUDE_CODE_OAUTH_TOKEN` comes from (`claude setup-token`), as '
     'the setup at a terminal does (T-81).'),
    ('- After a run with commits, the line about binary files scanned as bytes no longer names '
     '`out/result.bundle`, the bundle WOUF makes, once its commits are on the branch and nothing in it was '
     'masked; a bundle with a masked key is still named (T-81).'),
    ('- `scripts/release_pack.py check` on Windows ends with one `refused:` line that says to run it on '
     'Linux, macOS or WSL, instead of a traceback (T-81).'),
    ('- The public-sector guide page says what the egress proxy checks now: the name of the connection '
     'request against the visible server name of the ClientHello; the `Host` header inside TLS stays '
     'unseen (T-81).'),
    '',
)


# The section "Known limits", which follows "Fixed" in the body above, line by line.
KNOWN = (
    '### Known limits',
    '',
    ('What 0.2.7 does not show or does not hold, each checked on this release against the code, a test or the '
     'document it names.'),
    '',
    'The egress proxy and a model behind your own door:',
    '',
    ('- The egress proxy compares the `CONNECT` name with the visible server name of the ClientHello, nothing '
     'more. It does not end TLS, so it never sees the `Host` header inside the encrypted connection, and a '
     'front end that serves several names under one certificate can be asked there for another one (T-70).'),
    ('- For a host in `[egress] ech` the check shows the visible name only: the name the server acts on may be '
     'in the encrypted part, so a hidden name can pass. Each host named there is a gap a team opens by hand, '
     'and agy with `network = egress` needs three of them (T-70).'),
    ("- A pair of `[egress] private` is not checked at all, since it may carry plain HTTP to the team's own "
     'model server (T-70).'),
    ("- A key route to a model gateway on your own network makes the key proxy the bot's only door to the "
     'gateway only with `[egress] keys = proxy`, an API key and the route: then the egress proxy does not get '
     "the gateway's pair, and the bot holds neither the gateway's token nor a model key. With the default "
     "`keys = bot` the route is not used: the model key is in the bot and the egress proxy keeps the gateway's "
     'pair, so the bot can reach the gateway past the key proxy. With the switch on, a run that signs in with '
     '`auth = login` or has no route is refused. That is what the route enforces, not a record that the bot reached the gateway: the '
     'record names no public host for the route and counts one private connection for the route that '
     '`run.json` names, with or without a call, a log or a connection seen. It does not show where the gateway '
     "sent the calls on: a private host can pass traffic on, and the gateway's own log is the second record, "
     'which WOUF does not read (T-71).'),
    ('- A key route, to a public host or to a gateway, runs only in `bwrap` mode with `network = egress`: '
     'container mode is refused until step 11 of `docs/plans/KEY-PROXY.md`, and host mode has no sandbox. '
     'There is one route per runner, a gateway must speak TLS, and a model API whose calls must be signed per '
     'request (AWS SigV4) is not served (T-71).'),
    ('- `[egress] key_ca` adds exactly one CA, in a file of one PEM block; a file with a second block or a '
     'certificate that is no CA is refused (T-80).'),
    ('- The config blocks of the guide page "Models behind your own door" were checked by WOUF\'s own rules, '
     'loaded by `tests/test_guide_models.py`; none was run against a real endpoint, and each vendor statement '
     "is what the vendor's page said on the date it names (T-72)."),
    '- No proxy filters content: an approved model host or gateway receives whatever a bot sends it (T-72).',
    ("- The lead's own session, the agent CLI that plans and signs, runs outside every sandbox, and no record "
     'says what it sent or where: neither proxy sees it, and `--egress-policy` reads the bot runs alone '
     '(T-72).'),
    '',
    'The update and the first half hour:',
    '',
    ('- `team update` of 0.2.6 checks the signature of 0.2.7 against the installed `.agents/release_signers`. '
     'The test of this update signs a local release folder with a throwaway key, not with the release key, and '
     'no update from 0.2.6 to 0.2.7 had run in real use when these notes were written (T-82).'),
    ('- `team update` does none of the three steps by hand and `team doctor` checks none of them: a team that '
     'skips one finds out only when something fails (agy cannot sign in, a Claude Code bot in host mode is '
     'refused reading its rules) or not at all (a Claude Code session that never meets the team) (T-70, T-79).'),
    ('- The setup skill is told to ask nothing twice; that is an instruction to the model, which no code '
     'enforces (T-79).'),
    ("- `releases/latest/download/` is GitHub's address for the newest release: which release it gives is "
     "GitHub's to say, the owner checks it at each release, and no test reads it (T-79)."),
    ('- `scripts/release_pack.py check` does not run on Windows: it refuses there and says to run it on Linux, '
     'macOS or WSL (T-81).'),
    '',
    'How the changes landed:',
    '',
    ('- T-70 (PR #294, 72f0b67), T-71 (#295, 50713c7), T-72 (#297, 615c3c5), T-80 (#298, c789f5f) and T-81 '
     '(#299, 4e0d032) landed through `team flow` with a landing attestation. The lead checked each with `team '
     "attest verify` against the team's key on 2026-12-24, and each printed `verified`, exit 0: signed by the "
     "team's key, the tree of the landed commit equal to the tree of the reviewed head, the gate green and two "
     'bot approvals on that head. What an attestation binds is the landed commit with its gate and its '
     "reviews, not that the code is right. These attestations are in the team's own store and in git notes of "
     "the lead's checkout; they are not pushed or published, so no one outside the team can fetch or check "
     'them yet (T-70, T-71, T-72, T-80, T-81).'),
    ('- T-79 (PR #296, 7233294) was built outside `team flow` and has no landing attestation: no signed record '
     'shows how it was reviewed (T-79).'),
    '',
)


# Where each file says that 0.2.7 is the latest release, with the date of the heading.
VERSION_LINES = {
    "SECURITY.md": "Version 0.2.7, dated {date}, is the latest release (`.agents/VERSION`, `CHANGELOG.md`).",
    "docs/ROADMAP.md": "Version 0.2.7 is the latest release, dated {date} (`.agents/VERSION`, `CHANGELOG.md`); it "
                       "follows 0.2.6, dated 2026-12-24, 0.2.5, dated 2026-12-21,",
    "docs/guide/overview.md": "Version 0.2.7, dated {date}, is the latest release.",
    "docs/guide/limits.md": "Version 0.2.7, dated {date}, is the latest release; 0.2.6, dated 2026-12-24,",
    "docs/guide/SOURCES.md": "- Version 0.2.7, dated {date}, is the latest release, guide describes `main`: "
                             "`CHANGELOG.md::[0.2.7] - {date}`",
}

# The texts that name the latest release or what comes after it, moved here from tests/test_release_notes_0_2_6.py
# with the wording of 0.2.7, and the roadmap's new section, as they stand in their files; "{date}" stands for the
# date of the heading.
ROADMAP_NEW = (
    ('## New in 0.2.7\n'
     '\n'
     'Not in 0.2.6; `CHANGELOG.md` lists them under "[0.2.7] - {date}", with the known limits. There is no '
     'upgrade step; three things are done by hand, each only where it applies (`.agents/upgrade/0.2.7.md`). In '
     "this section `tools/` means `.agents/tools/`, and `scripts/` is the repository's own folder, outside the "
     'pack.\n'
     '\n'
     '- The egress proxy reads the ClientHello of each public `CONNECT name:443` tunnel before any byte goes '
     'on and closes the tunnel when its server name is another, missing or hidden by Encrypted Client Hello, '
     'or when it is no TLS; it compares the visible name only (`tools/egress_proxy.py::hello_verdict`, '
     '`tools/egress_proxy.py::hello_refusal`).\n'
     '- `[egress] ech`, empty by default, names hosts whose ClientHello may carry Encrypted Client Hello when '
     'its visible server name is the `CONNECT` name (`teamlib/usage.py::egress_ech`, '
     '`tools/egress_proxy.py::ech_of`).\n'
     "- A key route can end at a model gateway on the team's own network: with `[egress] keys = proxy`, "
     "`key_route host=ADDRESS:PORT` takes one pair that `[egress] private` names too, which goes to the key "
     "proxy alone, `[egress] key_ca` adds one CA for the gateway's certificate, and the record counts the route "
     'as one private connection. The switch is required: with the default `keys = bot` the route is not used, '
     'the model key stays in the bot and the egress proxy keeps the pair (`teamlib/keyroute.py::routed`, '
     '`teamlib/keyroute.py::route_pair`, `teamlib/keyroute.py::key_ca`, `teamlib/bwrap.py::egress_pairs`, '
     '`teamlib/evidence.py::private_pair`).\n'
     '- `team doctor` names where each key route ends, and the run-start line of `[egress] private` names the '
     "pair of the run's private key route apart from the pairs the egress proxy lets through "
     '(`teamlib/status.py::route_end`, `teamlib/keyroute.py::private_said`).\n'
     "- The key proxy counts the certificates of `[egress] key_ca` in the file's one PEM block, so a CA that "
     "the system's store already holds is accepted (`tools/key_proxy.py::one_ca`).\n"
     '- A guide page, "Models behind your own door", with config blocks that `tests/test_guide_models.py` '
     "loads through WOUF's own checks; none was run against a real endpoint "
     '(`scripts/build_site_docs.py::PAGES`).\n'
     '- `team` alone prints a start page with the few commands a person needs first, `team help` lists every '
     'one, and a mistyped command names the near ones (`teamlib/help.py::START_PAGE`, `teamlib/help.py::show`, '
     '`teamlib/help.py::no_command`).\n'
     '- `team setup` adds the line `@AGENTS.md` to a `CLAUDE.md` that does not import it, or makes the file, '
     'where Claude Code is used; at a terminal it ends with the next steps in order, and both forms of the '
     'setup say where a `CLAUDE_CODE_OAUTH_TOKEN` comes from (`teamlib/setup.py::meet_claude`, '
     '`teamlib/init.py::claude_line`, `teamlib/setup.py::next_steps`, `teamlib/setup.py::KEY_FROM`).\n'
     "- A runner's command may name the pack as `{pack}` and its log helper as `{log}`; the shipped "
     '`host_command` of `[runner.claude]` uses them to let a Claude Code bot in host mode read the pack and '
     'run `log add` (`teamlib/run.py::prepare_argv`).\n'
     '- `team doctor` names a missing `npm` as one item, says that host mode refuses every run under `network '
     '= egress`, makes another CLI version than the pin a note in host mode, and in container mode before the '
     'team image is built says that `team image` comes first (`teamlib/status.py::missing_cli`, '
     '`teamlib/status.py::host_doctor`, `teamlib/status.py::version_item`, '
     '`teamlib/status.py::unasked_note`).\n'
     "- After a run with commits, the line about binary files no longer names WOUF's own bundle once its "
     'commits are on the branch and nothing in it was masked (`teamlib/run.py::reported_binaries`, '
     '`teamlib/run.py::bundle_masked`).\n'
     '- `scripts/release_pack.py check` on Windows ends with one `refused:` line that says where it runs '
     '(`scripts/release_pack.py::check`).\n'
     '\n')
)

ROADMAP_AFTER = (
    ('## After 0.2.7\n'
     '\n'
     'Plans, not promises. Nothing here has a date.\n'
     '\n'
     '- For the next version, as the owner decided on 2026-12-24: `team setup` and one guide page lead a '
     'newcomer to a first landing attestation of their own that verifies. Today `team setup` offers no team '
     'key, the shipped `config.ini` has no `[federation]` section, which `team attest make` needs for the '
     "team's name and key, and `team attest verify` needs a signers file written by hand "
     '(`teamlib/setup.py::do_setup`, `teamlib/attest.py::key_of`, `teamlib/verify.py::setup`).\n'
     "- Waves 4 to 6 of the key proxy in `docs/plans/KEY-PROXY.md`, waiting for the owner's decision: step 10, "
     'the trial\n'
     '  on bwrap, which comes next; step 11, the key proxy in container mode; step 12, the trial on Podman and '
     'Docker.\n'
     '  Whether the key proxy becomes the default under `egress` is decided after step 12.\n')
)

# The three plans that stay after 0.2.7 and are marked as later, not part of the next version.
ROADMAP_LATER = (
    ('- Raw Ed25519 signatures beside the SSH signature, so that generic DSSE tools such as cosign can check '
     'an attestation (a spike first); later, not part of the next version.\n'),
    ("- Hardware-backed keys (`sk-ssh-ed25519@openssh.com`) for a person's countersignature; later, not part "
     'of the next version.\n'),
    ('- Tool results kept outside the record and bound into the attestation by their digest; later, not part '
     'of the next version.\n'),
)

LIMITS = (
    ('## Version 0.2.7\n'
     '\n'
     'Version 0.2.7, dated {date}, is the latest release; 0.2.6, dated 2026-12-24, 0.2.5, dated 2026-12-21, '
     '0.2.4, dated 2026-12-19, 0.2.3, dated 2026-12-12, 0.2.2, dated 2026-12-10, 0.2.1, dated 2026-11-15, '
     '0.2.0, dated 2026-11-12, and 0.1.0, dated 2026-11-06, came before it. This guide describes `main`; the '
     'changelog says what each contains, and lists the known limits of 0.2.2, 0.2.3, 0.2.4, 0.2.5, 0.2.6 and '
     '0.2.7.\n'
     '\n'
     '0.2.7 has no upgrade step; three things are done by hand, each only where it applies '
     '(`.agents/upgrade/0.2.7.md`), and `team update` does none of them and `team doctor` checks none of them. '
     'A team that runs agy with `network = egress` sets `[egress] ech = oauth2.googleapis.com '
     'daily-cloudcode-pa.googleapis.com www.googleapis.com`, or agy cannot sign in. A team in host mode with '
     'Claude Code copies the new `host_command` line of `[runner.claude]` from the shipped `config.ini` after '
     'the update, or the bot stays refused reading its rules. A `CLAUDE.md` without the line `@AGENTS.md` gets '
     'it; a mention in words loads nothing. `team update` of 0.2.6 is the first update that checks a signature '
     'by itself: it unpacks nothing until a key in the installed `.agents/release_signers` signed `SHA256SUMS` '
     'and the archive has the listed digests. Without a config edit, the egress proxy closes a public tunnel '
     'whose TLS server name is another, missing or hidden by Encrypted Client Hello, or that carries no TLS, '
     'and `team` alone prints a short start page; `team help` lists every command. Two config keys are new and '
     'optional, `[egress] ech` and `[egress] key_ca`; `.agents/team/config.ini` is kept as it is. Five of the '
     'six changes of 0.2.7 landed with a landing attestation that the lead verified, not published yet; the '
     "one for a newcomer's first half hour has none.\n"
     '\n')
)

SOURCES_NEW = (
    ('### Version 0.2.7\n'
     '\n'
     '- Dated {date}, the latest release, guide describes `main`: see Overview, Status; `CHANGELOG.md::[0.2.7] '
     '- {date}`. Test not found.\n'
     '- No upgrade step, three things done by hand where they apply; config.ini and bots kept by the update: '
     '`.agents/upgrade/0.2.7.md::0.2.7`. Tests: '
     '`tests/test_upgrade_0_2_7.py::UpgradeTo027Test.test_a_team_at_0_2_6_takes_a_signed_release_folder_and_keeps_its_own_files`, '
     '`tests/test_upgrade_0_2_7.py::NoteTest.test_the_note_is_a_release_entry_without_a_step`, '
     '`tests/test_upgrade_0_2_7.py::NoteTest.test_the_note_names_the_three_steps_by_hand_and_what_goes_on_without_them`. '
     'That `team doctor` checks none of them: test not found (read in '
     '`.agents/bin/teamlib/status.py::cmd_doctor`).\n'
     '- `[egress] ech` with the three hosts for agy under `network = egress`, named in the comments of the '
     'shipped config and not set there: `.agents/team/config.ini::[egress]`, '
     '`.agents/bin/teamlib/usage.py::egress_ech`. Test: '
     '`tests/test_upgrade_0_2_7.py::ByHandTest.test_the_shipped_config_names_the_three_ech_hosts_and_sets_none`. '
     'That agy cannot sign in without them: the check of 2026-12-24, by hand.\n'
     '- The new `host_command` of `[runner.claude]`, taken after the update, `{pack}` and `{log}` filled in by '
     'the pack of 0.2.7: `.agents/bin/teamlib/run.py::prepare_argv`. Tests: '
     '`tests/test_upgrade_0_2_7.py::UpgradeTo027Test.test_the_new_host_command_copied_after_the_update_names_the_pack`, '
     '`tests/test_upgrade_0_2_7.py::ByHandTest.test_the_shipped_host_command_is_the_old_one_with_the_two_rules`.\n'
     '- Only an import, `@AGENTS.md`, leads to the team; a mention in words or in backticks does not: '
     '`.agents/bin/teamlib/init.py::leads`, `.agents/bin/teamlib/init.py::IMPORT`. Test: '
     '`tests/test_upgrade_0_2_7.py::ByHandTest.test_only_an_import_of_agents_md_counts_not_a_mention`. What '
     'Claude Code loads is its own behaviour: test not found.\n'
     "- The signers file takes the release's bytes where `.agents/team/.pack-files` names it, a local line or "
     'comment included, and is kept as it is where that list does not name it: '
     '`.agents/bin/teamlib/update.py::plan_update`, `.agents/bin/teamlib/update.py::checked_release`. Tests: '
     '`tests/test_upgrade_0_2_7.py::UpgradeTo027Test.test_a_signers_file_the_pack_manages_takes_the_release_bytes_and_one_it_does_not_is_kept`, '
     '`tests/test_upgrade_0_2_7.py::UpgradeTo027Test.test_a_signers_file_the_pack_does_not_manage_is_kept_byte_for_byte`.\n'
     '- The updater of 0.2.6 checks the signature by itself, against the installed signers file, which 0.2.7 '
     'ships unchanged: `.agents/bin/teamlib/update.py::checked_release`. Tests: '
     '`tests/test_upgrade_0_2_7.py::UpgradeTo027Test.test_a_team_at_0_2_6_takes_a_signed_release_folder_and_keeps_its_own_files`, '
     '`tests/test_upgrade_0_2_7.py::NoteTest.test_the_note_says_what_the_signature_check_checks`, '
     '`tests/test_upgrade_0_2_7.py::ByHandTest.test_the_release_signers_file_is_the_one_of_0_2_6`; they sign '
     'with throwaway keys.\n'
     '- The egress proxy closes a public tunnel whose server name is another, missing or hidden, or that '
     'carries no TLS: `.agents/tools/egress_proxy.py::hello_verdict`. Tests: '
     '`tests/test_egress_sni.py::RefusedTunnelTest.test_another_name`, '
     '`tests/test_egress_sni.py::RefusedTunnelTest.test_no_name`, '
     '`tests/test_egress_sni.py::RefusedTunnelTest.test_an_encrypted_client_hello`, '
     '`tests/test_egress_sni.py::RefusedTunnelTest.test_no_tls`.\n'
     '- `team` alone prints a short start page, `team help` every command: '
     '`.agents/bin/teamlib/help.py::show`. Test: '
     '`tests/test_teamlib.py::RegistryTest.test_team_alone_is_a_short_page_that_names_only_commands_there_are`.\n'
     '- `[egress] key_ca`, new and optional, not set by the shipped config: '
     '`.agents/bin/teamlib/keyroute.py::key_ca`, `.agents/team/config.ini::[egress]`. Test: '
     '`tests/test_key_route_private.py::KeyCaTest.test_key_ca_reaches_the_key_proxy_as_its_one_added_ca`.\n'
     '- Five of the six changes landed with a landing attestation that the lead verified, not pushed or '
     "published; the change of T-79 has none: the lead's check of 2026-12-24 with `team attest verify`, listed "
     'under Known limits in `CHANGELOG.md::[0.2.7] - {date}`. Test not found (the attestations are in the '
     "team's own store).\n")
)

NEW_TEXT = {
    'SECURITY.md': (
        ("- The known gaps of landing attestations and of the gate's config-path rule that `docs/DESIGN.md` lists "
         'under "Known gaps (0.2.2)", those of runner versions and `--bare` that it lists under "Known gaps '
         '(0.2.5)", and the known limits of 0.2.7, of 0.2.6, of 0.2.5, of 0.2.4, of 0.2.3 and of 0.2.2 in '
         '`CHANGELOG.md`, those of a signed release among them (`docs/RELEASING.md`, "What a check proves, and '
         'what not").\n'),
    ),
    'docs/ROADMAP.md': (
        ROADMAP_NEW,
        ROADMAP_AFTER,
        *ROADMAP_LATER,
        ('This page says what version 0.2.7 contains, what is being built now, and what may come after. Version '
         '0.2.7 is the latest release, dated {date} (`.agents/VERSION`, `CHANGELOG.md`); it follows 0.2.6, dated '
         '2026-12-24, 0.2.5, dated 2026-12-21, 0.2.4, dated 2026-12-19, 0.2.3, dated 2026-12-12, 0.2.2, dated '
         '2026-12-10, 0.2.1, dated 2026-11-15, 0.2.0, dated 2026-11-12, and 0.1.0, dated 2026-11-06.\n'),
        ('## Now: what 0.2.7 contains\n'
         '\n'
         'Everything 0.1.0 contained, listed here, and what 0.2.0, 0.2.1, 0.2.2, 0.2.3, 0.2.4, 0.2.5, 0.2.6 and '
         '0.2.7 add ("New in 0.2.0", "New in 0.2.1", "New in 0.2.2", "New in 0.2.3", "New in 0.2.4", "New in '
         '0.2.5", "New in 0.2.6" and "New in 0.2.7", below).\n'),
        ('0.2.6 (`.agents/upgrade/0.2.6.md`, from 0.2.5, one step that a team does by hand; no script) and 0.2.7 '
         '(`.agents/upgrade/0.2.7.md`, from 0.2.6, no step; three things a team does by hand where they apply), so '
         'no upgrade step from one release to the next has run yet.\n'),
    ),
    'docs/guide/limits.md': (LIMITS,),
    'docs/guide/SOURCES.md': (
        SOURCES_NEW,
        ('- Version 0.2.7, dated {date}, is the latest release, guide describes `main`: `CHANGELOG.md::[0.2.7] - '
         '{date}`, `.agents/VERSION`. Publishing a release needs owner approval: `AGENTS.md::Guardrails`. Test not '
         'found.\n'),
        ('- The three lists are those of `README.md::Status`, word for word; the lines under "Not checked yet" and '
         '"Not built yet" repeat `README.md::Limits`, `docs/ROADMAP.md::In progress`, `docs/ROADMAP.md::New in '
         '0.2.4` and `docs/ROADMAP.md::After 0.2.7`.'),
    ),
}

# The words of the known limits that the brief names, each once.
LIMIT_WORDS = (
    "compares the `CONNECT` name with the visible server name of the ClientHello, nothing more",
    "it never sees the `Host` header inside the encrypted connection",
    "For a host in `[egress] ech` the check shows the visible name only",
    "so a hidden name can pass",
    "makes the key proxy the bot's only door to the gateway",
    "not a record that the bot reached the gateway",
    "with or without a call, a log or a connection seen",
    "It does not show where the gateway sent the calls on",
    "the gateway's own log is the second record",
    "runs only in `bwrap` mode with `network = egress`",
    "were checked by WOUF's own rules",
    "none was run against a real endpoint",
    "The lead's own session, the agent CLI that plans and signs, runs outside every sandbox, and no record says",
    "is an instruction to the model, which no code enforces",
    "T-70 (PR #294, 72f0b67), T-71 (#295, 50713c7), T-72 (#297, 615c3c5), T-80 (#298, c789f5f) and T-81 (#299, "
    "4e0d032) landed through `team flow` with a landing attestation",
    "they are not pushed or published, so no one outside the team can fetch or check them yet",
    "T-79 (PR #296, 7233294) was built outside `team flow` and has no landing attestation",
    "What an attestation binds is the landed commit with its gate and its reviews",
)

# Words that would say or suggest that WOUF alone has a sandbox and a signed log; other tools have both.
ALONE = re.compile(r"\b(the only (tool|one|agent|framework|system|project|product)|only tool|no other tool|unlike other|"
                   r"unique|first tool|nobody else)\b", re.I)


# Sentences that a release made untrue stand nowhere in the latest release's texts, moved here from
# tests/test_release_notes_0_2_6.py as they were: those of 0.2.3 that 0.2.4 made untrue (T-8, T-17), and the roadmap's
# plan line of T-48, which said that nothing is pinned (T-50 pins); and the headings of 0.2.6 that 0.2.7 renamed.
GONE = {
    'docs/guide/limits.md': ('`team doctor` checks `[egress] proxy` only with `network = egress`.',
                             '`team doctor` does not check the version.', '## Version 0.2.6'),
    'docs/guide/SOURCES.md': ('`team doctor` checks that git runs, not its version',
                              '`team doctor` in `bwrap` mode, only with `network = egress`', '### Version 0.2.6',
                              '`docs/ROADMAP.md::After 0.2.6`'),
    'docs/ROADMAP.md': ('there is no key proxy yet', 'nothing is pinned or updated', '## After 0.2.6',
                        '## Now: what 0.2.6 contains'),
    'CHANGELOG.md': ('nothing is pinned or updated',),
}


def date() -> str:
    found = HEADING.findall(read("CHANGELOG.md"))
    if len(found) != 1:
        raise AssertionError("CHANGELOG.md needs exactly one heading `## [0.2.7] - 2026-12-DD` or with a real date")
    return found[0]


class PrivateRouteRecordTest(unittest.TestCase):
    """The review of T-82: the record counts a private key route from run.json, not from a contact it saw, so the
    known limit says what the route enforces apart from what the record shows."""

    def test_the_record_counts_a_configured_private_route_without_a_log(self) -> None:
        import tempfile
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '.agents' / 'bin'))
        from teamlib import evidence
        spec = {'mode': 'bwrap', 'network': 'egress', 'bwrap_egress': {'allow': [], 'private': []},
                'egress': {'allow': [], 'private': [], 'keys': 'proxy'},
                'key_proxy': {'runner': 'claude',  # a host alias: tests/test_pack.py scans for address literals
                              'route': {'prefix': '/gateway', 'host': 'host.docker.internal:8443'}}}
        with tempfile.TemporaryDirectory() as tmp:  # no egress.log, no call: the route alone
            got = evidence.egress_summary(Path(tmp), spec)
        self.assertEqual((got['log'], got['hosts'], got['private']), (None, [], 1))
        body = read('CHANGELOG.md')
        self.assertNotIn('the bot reached it', body)
        self.assertIn('not a record that the bot reached the gateway', ' '.join(body.split()))


class KeySwitchTest(unittest.TestCase):
    """The review of T-82, round 3: a private key route is the key proxy's alone only with [egress] keys = proxy; with
    the default key mode the route is not used and the gateway's pair stays with the egress proxy. Every text that
    states the guarantee names the switch."""

    PAIR = 'host.docker.internal:8443'  # a host alias: tests/test_pack.py scans for address literals

    def ini(self, keys: str):
        import configparser
        ini = configparser.ConfigParser(interpolation=None)
        ini.read_string('[runner.claude]\ncommand = claude -p {prompt}\nauth = ANTHROPIC_API_KEY\n'
                        f'key_route = prefix=/gateway host={self.PAIR} header=x-api-key key=ANTHROPIC_API_KEY '
                        'dummy=ANTHROPIC_API_KEY base_url=ANTHROPIC_BASE_URL paths=/v1/messages\n'
                        f'[egress]\nprivate = {self.PAIR}\n' + (f'keys = {keys}\n' if keys else ''))
        return ini

    def test_the_route_is_the_key_proxys_alone_only_with_the_switch(self) -> None:
        sys.path.insert(0, str(ROOT / '.agents' / 'bin'))
        from teamlib import bwrap, keyroute
        for keys in ('', 'bot'):
            with self.subTest(keys=keys):
                self.assertFalse(keyroute.routed(self.ini(keys), 'claude'))
                self.assertIsNone(keyroute.key_plan(self.ini(keys), 'bwrap', 'claude', {}, [], {}, []))
                self.assertEqual(bwrap.egress_pairs([self.PAIR], None), [self.PAIR])  # the plan above: None
        on = self.ini('proxy')
        self.assertTrue(keyroute.routed(on, 'claude'))
        self.assertEqual(bwrap.egress_pairs([self.PAIR], {'route': keyroute.key_route(on, 'claude')}), [])

    def test_every_statement_of_the_guarantee_names_the_switch(self) -> None:
        body = ' '.join(read('CHANGELOG.md').split())
        roadmap = ' '.join(section(read('docs/ROADMAP.md'), '## New in 0.2.7').split())
        for text, start in ((body, '- A key route can end at a model gateway on your own network:'),
                            (body, '- A key route to a model gateway on your own network makes the key proxy'),
                            (roadmap, "- A key route can end at a model gateway on the team's own network:")):
            with self.subTest(start=start):
                item = text[text.index(start):].split(' - ', 1)[0]
                self.assertIn('`[egress] keys = proxy`', item)
                self.assertIn('the route is not used', item)


class ChangelogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = read("CHANGELOG.md")
        self.date = date()

    def body(self) -> str:
        start = HEADING.search(self.text).end()
        return self.text[start:self.text.index(NEXT)]

    def changes(self) -> str:
        return self.body()[:self.body().index("### Known limits\n")]

    def limits(self) -> str:
        return self.body()[self.body().index("### Known limits\n"):]

    def test_the_section_body_is_pinned_byte_for_byte(self) -> None:
        self.assertEqual(self.body(), "\n".join(BODY + KNOWN).replace("{date}", self.date) + "\n")

    def test_unreleased_is_there_once_and_empty_and_the_section_follows_it(self) -> None:
        self.assertEqual(self.text.count("## [Unreleased]\n"), 1)
        start = self.text.index("## [Unreleased]\n")
        self.assertEqual(self.text[start:HEADING.search(self.text).start()], "## [Unreleased]\n\n")
        self.assertLess(HEADING.search(self.text).start(), self.text.index(NEXT))

    def test_every_task_of_the_release_has_its_entry(self) -> None:
        entries = [line for line in self.changes().splitlines() if line.startswith("- ")]
        for task in TASKS:
            with self.subTest(task=task):
                self.assertTrue(any(re.search(r"\((T-\w+, )*%s[,)]" % re.escape(task), line) for line in entries))

    def test_the_sections_are_those_of_the_collected_entries(self) -> None:
        headings = [line for line in self.body().splitlines() if line.startswith("### ")]
        self.assertEqual(headings, ["### Added", "### Changed", "### Fixed", "### Known limits"])

    def test_the_known_corrections_of_the_collected_bullets_stand(self) -> None:
        body = " ".join(self.body().split())
        self.assertNotIn("asks nothing twice", body)  # an instruction to the model, which no code enforces
        for words in ("the setup skill goes on from there and is told to ask nothing twice",
                      "a script that reads the list from bare `team` must call `team help`"):
            with self.subTest(words=words):
                self.assertEqual(body.count(words), 1)

    def test_each_known_limit_ends_with_its_task_ids(self) -> None:
        bullets = [line for line in self.limits().splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(bullets), 14)
        for line in bullets:
            with self.subTest(line=line[:60]):
                found = re.search(r"\(((?:T-\d+, )*T-\d+)\)\.$", line)
                self.assertIsNotNone(found)
                for task in found.group(1).split(", "):
                    self.assertIn(task, TASKS + (NOTES,))

    def test_the_known_limits_name_what_the_brief_names(self) -> None:
        limits = " ".join(self.limits().split())
        for words in LIMIT_WORDS:
            with self.subTest(words=words[:50]):
                self.assertEqual(limits.count(words), 1)

    def test_no_attestation_is_claimed_for_t_79(self) -> None:
        for line in self.limits().splitlines():
            if "T-79" in line and "attestation" in line:
                with self.subTest(line=line[:60]):
                    self.assertIn("T-79 (PR #296, 7233294) was built outside `team flow` and has no landing "
                                  "attestation", line)

    def test_no_word_claims_more_than_a_check_shows(self) -> None:
        body = self.body().lower()
        for word in BANNED + NEVER + ("compliant", "secure", "verified install"):
            with self.subTest(word=word):
                self.assertNotIn(word, body)

    def test_no_long_dash_in_the_changelog(self) -> None:
        for dash in DASHES:
            self.assertNotIn(dash, self.text)


class OtherTextTest(unittest.TestCase):
    def test_every_version_line_names_0_2_7_and_the_date_of_the_heading(self) -> None:
        when = date()
        for name, line in VERSION_LINES.items():
            with self.subTest(file=name):
                self.assertEqual(read(name).count(line.replace("{date}", when)), 1)
        self.assertEqual(read(".agents/VERSION"), "0.2.7\n")
        self.assertIn("## Now: what 0.2.7 contains\n", read("docs/ROADMAP.md"))
        self.assertIn("\n## Version 0.2.7\n\nVersion 0.2.7, dated %s" % when, read("docs/guide/limits.md"))
        self.assertIn("\n### Version 0.2.7\n\n- Dated %s, the latest release" % when, read("docs/guide/SOURCES.md"))

    def test_every_new_or_moved_text_stands_as_pinned(self) -> None:
        when = date()
        for name, pieces in NEW_TEXT.items():
            text = read(name)
            for piece in pieces:
                with self.subTest(file=name, start=piece[:40]):
                    self.assertEqual(text.count(piece.replace("{date}", when)), 1)

    def test_no_text_names_an_earlier_release_the_latest_one(self) -> None:
        for name in VERSION_LINES:
            with self.subTest(file=name):
                self.assertNotRegex(read(name), r"0\.2\.[0-6][^.\n]{0,40}(is )?the latest release")

    def test_no_sentence_that_a_release_made_untrue_stands(self) -> None:
        for name, sentences in GONE.items():
            for sentence in sentences:
                with self.subTest(file=name, sentence=sentence[:40]):
                    self.assertNotIn(sentence, " ".join(read(name).split()))

    def test_no_text_of_the_release_says_that_wouf_alone_has_a_sandbox_and_a_signed_log(self) -> None:
        roadmap = read("docs/ROADMAP.md")
        texts = {"CHANGELOG.md": read("CHANGELOG.md")[HEADING.search(read("CHANGELOG.md")).start():
                                                      read("CHANGELOG.md").index(NEXT)],
                 "docs/ROADMAP.md": section(roadmap, "## New in 0.2.7") + section(roadmap, "## After 0.2.7"),
                 "docs/guide/limits.md": section(read("docs/guide/limits.md"), "## Version 0.2.7"),
                 ".agents/upgrade/0.2.7.md": read(".agents/upgrade/0.2.7.md")}
        for name, text in texts.items():
            with self.subTest(file=name):
                self.assertIsNone(ALONE.search(" ".join(text.split())))

    def test_after_0_2_7_starts_with_the_owners_plan_and_keeps_the_later_ones(self) -> None:
        roadmap = read("docs/ROADMAP.md")
        self.assertEqual(roadmap.count("\n## After 0.2.7\n"), 1)
        self.assertLess(roadmap.index("\n## In progress\n"), roadmap.index("\n## After 0.2.7\n"))
        after = section(roadmap, "## After 0.2.7")
        items = [line for line in after.splitlines() if line.startswith("- ")]
        self.assertTrue(items[0].startswith("- For the next version, as the owner decided on 2026-12-24: "
                                            "`team setup` and one guide page lead a newcomer"))
        self.assertNotRegex(after, r"20\d\d-\d\d-\d\d(?!: `team setup`)")  # the decision's day, no plan date
        for words in ("cosign", "Hardware-backed keys", "by their digest"):
            with self.subTest(words=words):
                line = [item for item in items if words in item]
                self.assertEqual(len(line), 1)
                self.assertTrue(line[0].endswith("; later, not part of the next version."))
        for built in ("[egress] ech", "key_ca", "start page", "@AGENTS.md", "ClientHello"):  # built in 0.2.7
            with self.subTest(built=built):
                self.assertNotIn(built, after)

    def test_what_the_owners_plan_says_of_today_holds_in_the_code(self) -> None:
        pack = ROOT / ".agents"
        setup = (pack / "bin/teamlib/setup.py").read_text(encoding="utf-8")
        self.assertNotIn("federation", setup)  # team setup offers no team key
        self.assertNotIn("signing_key", setup)
        self.assertNotRegex((pack / "team/config.ini").read_text(encoding="utf-8"), r"(?m)^\s*\[federation\]")
        verify = (pack / "bin/teamlib/verify.py").read_text(encoding="utf-8")
        self.assertIn("team_dir() / 'receipts' / 'allowed_signers'", verify)
        self.assertIn("refused: setup: git, ssh-keygen and a signers file are required", verify)
        writers = [path for path in (pack / "bin").rglob("*.py")
                   if "'receipts' / 'allowed_signers'" in path.read_text(encoding="utf-8")]
        self.assertEqual([path.name for path in writers], ["verify.py"])  # it reads the file; nothing writes it

    def test_the_new_roadmap_section_has_no_long_dash_and_names_defined_symbols(self) -> None:
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.7")
        after = section(read("docs/ROADMAP.md"), "## After 0.2.7")
        for dash in DASHES:
            self.assertNotIn(dash, new + after)
        cited = re.findall(r"`([\w./-]+)::(\w+)`", new + after)
        self.assertGreaterEqual(len(cited), 15)
        for name, symbol in cited:
            if name.startswith(("verifier/", "scripts/")):  # the repository's own, no part of the pack
                path = ROOT / name
            else:  # `teamlib/` is `.agents/bin/teamlib/`; `bin/` and `tools/` are folders of `.agents/`
                path = ROOT / ".agents" / "bin" / name if name.startswith("teamlib/") else ROOT / ".agents" / name
            with self.subTest(cited=f"{name}::{symbol}"):
                self.assertTrue(name.startswith(("teamlib/", "bin/", "tools/", "verifier/", "scripts/")), name)
                self.assertTrue(path.is_file(), path)
                self.assertIn(symbol, symbols(path))

    def test_each_item_of_the_new_roadmap_section_cites_a_symbol(self) -> None:
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.7")
        items = [line for line in new.splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(items), 12)
        for item in items:
            self.assertRegex(item, r"`[\w./-]+::\w+`", item[:60])


if __name__ == "__main__":
    unittest.main()
