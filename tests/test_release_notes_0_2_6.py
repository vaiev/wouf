"""The release notes of 0.2.6 (T-68), in the form of tests/test_release_notes_0_2_5.py, which keeps the 0.2.5 pins: the
body of the changelog section is pinned byte for byte, Unreleased is there once and empty and the 0.2.6 section follows
it, every task of the release has its entry, no banned word and no long dash, every version line and every other text
that names the latest release names 0.2.6 and the date of the heading, no text names an earlier release the latest
one, and every item of the roadmap's section "New in 0.2.6" cites a `file::symbol` that is defined. The known limits
name what a signed download does not prove. The heading may say `2026-12-DD` or a real date, so that the date is set
without a change to this test."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_readme_claims import BANNED, DASHES, NEVER  # noqa: E402
from test_release_notes import read, section, symbols  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HEADING = re.compile(r"^## \[0\.2\.6\] - (2026-12-DD|\d{4}-\d{2}-\d{2})\n", re.M)
NEXT = "## [0.2.5] - 2026-12-21\n"
TASKS = ('T-58', 'T-59', 'T-60', 'T-61', 'T-62', 'T-63', 'T-64', 'T-65', 'T-66', 'T-67', 'T-69', 'T-73')
NOTES = 'T-68'  # the release notes themselves: a known limit may name it beside the tasks above

# The body of the section `## [0.2.6] - DATE`, after its heading line and up to `## [0.2.5]`, line by line. A long
# line is a string split at blanks; "{date}" stands for the date of the heading.
BODY = (
    '',
    ('The eighth release; it follows 0.2.5 and has one upgrade step, which a team does by hand '
     '(`.agents/upgrade/0.2.6.md`): after `team update`, a team whose bots name a connector runs '
     '`.agents/bin/team connector restore`, because the pack ships no example bots and connectors any more '
     "(T-67). `.agents/team/config.ini` and a team's own bots are kept as they are, and the upgrade never "
     'touches bot storages or logins. One config key is new and optional, `[egress] parent`, documented in '
     'the comments of the shipped `config.ini`, which does not set it (T-69). Two things change without a '
     "config edit: an empty `[egress] proxy` now means the pack's own file, so a `team bot login` and the "
     'prefix build in `bwrap` mode have the network the proxy gives them, where they had none (T-60); and '
     '`team update` takes signed release files, so a git source needs `--unsigned` (T-63). The updater of '
     '0.2.5 does this update and checks no signature: the step from 0.2.5 to 0.2.6 is the last unsigned '
     'one, and the upgrade note shows the check by hand for it.'),
    '',
    '### Added',
    '',
    ("- `team attest verify --egress-policy FILE` and the one-file verifier check a record's bot runs "
     'against the list of destinations of whoever verifies, kept outside the clone (`host NAME:PORT` lines, '
     '`private allowed`): every run in a sandbox, no open network, a complete proxy log, every public host '
     'on the list, a gate without network; else `FAIL egress-policy` (exit 1). The final line of a verified '
     'record then ends `; bot runs within your policy file`. `docs/RECEIPTS.md`, "Your own list of '
     'destinations", says what the check cannot show: the lead\'s own session, what a destination does with '
     'what it gets, the account a run used (T-58)'),
    ('- `scripts/release_pack.py build --commit C --out DIR` makes the files of a release from a commit, '
     'the same bytes each time on one zlib: `wouf-X.Y.Z.tar.gz` (the pack below `wouf-X.Y.Z/`), '
     '`wouf-verify.py` and `SHA256SUMS`, which also lists `wouf-X.Y.Z.tar`, the archive unpacked, so anyone '
     'with the tagged commit can make that line with `git archive` alone. It stops where a git attribute or '
     'filter would change or drop a pack file. It never signs and reads no key: the owner signs '
     '`SHA256SUMS` with a key of their own in the namespace `wouf-release` (`docs/RELEASING.md`). (T-59)'),
    ("- `scripts/release_pack.py check DIR --signers FILE` ends with `verified-release X.Y.Z` and the key's "
     'fingerprint only when `SHA256SUMS.sig` is by a key of the release signers file, every listed file in '
     'the folder has its digest, the archive unpacks to its `.tar` line and the folder holds nothing '
     'unlisted; anything else ends `refused: <reason>`. The pack gains `.agents/release_signers`; the owner '
     'adds the key line before a release, and `build` refuses a commit without one. Limits: the signature '
     'says who published the bytes, not that the code is safe; a first install has only a fingerprint a '
     'person compared; a stolen key signs anything. (T-59)'),
    ('- `team init [DIR] [--adapter claude|gemini]...` puts the pack into a folder as steps 1 and 2 of '
     'INSTALL.md do, with only Python: no agent CLI, no git, no network. Run it from an unpacked release '
     '(`python3 wouf-X.Y.Z/.agents/bin/team init`); it writes `.agents/` and `.agents/team/.pack-files`, '
     'the same files and list as the manual steps, adds the line to `AGENTS.md` and the named adapter '
     'files, keeps every file that is already there and says so, refuses a folder that has a team (`team '
     'update` is for that) and a link on the way, and removes what it wrote when it stops half way. Next '
     'step: `team setup`. (T-61)'),
    ("- `team setup` asks the setup's five questions in the terminal (where bots run, agent CLI, name, "
     'autonomy, test gate), each with the default that works here in brackets, and writes only those lines '
     'of `team/config.ini`; it never takes a key (it prints the `secret set` or `team bot login` line), '
     'refuses runner `auto` for container and bwrap, ends with `team doctor` and exits with its status; '
     '`--yes` and one flag per question run it without a terminal, and the setup skill uses it (T-62).'),
    ('- `team update` takes signed release files: the newest release, `--to X.Y.Z` or `--from DIR` (a '
     'folder, offline). It unpacks nothing until a key in the installed `.agents/release_signers` signed '
     '`SHA256SUMS` (namespace `wouf-release`) and the archive has the listed digests, refuses an archive '
     'member that is not a plain file or folder below `wouf-X.Y.Z/` and ends with `refused: <reason>`; a '
     'new signers file comes only with a signed release, named in a `release signers change:` line. A git '
     "source stays possible with `--unsigned`, and the plan's first line says no signature was checked "
     '(T-63).'),
    ('- `install.sh`: download it, read it, then `sh install.sh [DIR]` installs the one release written '
     'into it. Before anything is unpacked it checks the signature over `SHA256SUMS` (namespace '
     "`wouf-release`, by the key written into the released copy) and the archive's SHA-256, and stops at "
     "the first mismatch with `refused: <reason>` and DIR as it was; it shows the signer's fingerprint and "
     "where to compare it, asks (or takes `--yes`), then runs that release's `team init DIR`. `--from "
     'FOLDER` works offline. `scripts/release_pack.py build` writes the version and the key lines into the '
     'released copy and lists it in `SHA256SUMS` (T-64).'),
    ('- `scripts/export_public.py` writes the public history with one commit per landed change, each with '
     'the tree its attestation signed, after a leak scan of every tree in the range; it checks every '
     'attestation by tree before it moves the branch, and it never pushes, tags or signs (T-66).'),
    ('- `[egress] parent = host:port` names one upstream HTTP proxy for a network where nothing connects to '
     'the internet directly: the egress proxy and the key proxy (`--parent`) reach every public host '
     'through it, a private pair stays direct, and a parent that is down, refuses a tunnel or asks for a '
     'sign-in ends the request as refused (`parent`, `parent-refused`, `parent-auth`) with no direct dial '
     "instead, and a port-80 answer is passed on without the parent's own headers; `team doctor` connects "
     'to it once, `team run` and `run.json` (`egress.parent`) name it, and the form of `egress.log` and the '
     'signed body do not change. Not done: proxy authentication and a CA for TLS inspection (T-69).'),
    ('- A guide page for the public sector and regulated teams, `docs/guide/public-sector.md` and '
     '`docs-public-sector.html` on the site, with the Swiss federal administration as its example: which '
     'question WOUF answers and which it leaves to the office, one door and two records, checking with a '
     'policy file of your own, what the record does not show, and who stands behind WOUF (T-73)'),
    '',
    '### Changed',
    '',
    ('- The egress proxy and the key proxy ship in the pack as `.agents/tools/egress_proxy.py` and '
     '`.agents/tools/key_proxy.py`, so a team in `bwrap` mode needs no second clone and gets proxy fixes '
     "with `team update`. An empty `[egress] proxy` or `[egress] key_proxy` now means the pack's file, read "
     'by the same rule as a named one (a regular file in the project, no link, no `..`); a name in the '
     "config still wins, and a refused name is never replaced by the pack's file. `team doctor` says which "
     "file is used: `egress proxy: the pack's`, or the team's copy and whether it differs from the pack's. "
     'A copy never updates itself. What to do for a team that copied the proxy before: nothing, it runs as '
     "before; to switch to the pack's file, empty the two config values. (T-60)"),
    ('- With an empty `[egress] proxy`, a `team bot login` and the prefix build in `bwrap` mode now have '
     "the network the proxy gives them (the runner's own hosts for a login; `[egress] allow` and the "
     "install hosts for the build), where before they had none; `team doctor` checks the proxy's file with "
     '`network = none` too, for the login. The tests of the two programs moved to '
     '`tests/test_egress_proxy.py` and `tests/test_key_proxy.py`; the manual of the two programs is '
     '`docs/EGRESS-PROXY.md`. (T-60)'),
    ('- One page, `docs/guide/install.md` (wouf.dev: Install), says how to install WOUF with three commands '
     'and no AI, shows the check by hand and what it proves, and holds the sentence for an agent CLI; the '
     'README has one "Install" section, and the guide\'s other pages link to the page instead of repeating '
     'steps (T-65).'),
    ('- The example bots and connectors and the catalog of optional skills and tools moved into one folder '
     'outside the pack, `extras/` (`bots/`, `connectors/`, `skills/`, `tools/`); `.agents/bots/`, '
     '`.agents/connectors/` and `catalog/` are gone, no release archive holds the examples, and '
     '`extras/README.md` says for every entry from which release it works and whether it calls an outside '
     'service (T-67).'),
    ("- A connector is read in `team/connectors/<name>.md` alone. The update from 0.2.5 retires the pack's "
     'copies and its backup holds them; `team connector restore` copies every connector a team bot names '
     "from the pack's old folder or the newest backup into `team/connectors/` (a preview without `--yes`, "
     'never over a file the team has), and `team doctor` names each connector an active bot lacks with that '
     'command, so the update of a team whose active bot names one ends with an item to fix (T-67).'),
    ('- `team bot add ID --from DIR` copies `DIR/bots/ID.md` into the team as proposed; without `--from` it '
     'names the folder to give, changes nothing and exits 1 (T-67).'),
    ('- The shipped research bot names no connector any more (it named context7, which sends every query to '
     'an outside service); the example playwright and memory connectors pin the versions of their npm '
     'packages, and the manual of the egress proxy and the key proxy is `docs/EGRESS-PROXY.md` (T-67).'),
    '',
    '### Fixed',
    '',
    ("- A run whose model key was at the key proxy (`[egress] keys = proxy`) names its route's host in "
     '`runs[].egress.hosts`. The key proxy dials the model host beside the egress proxy, so the egress log '
     'never named it: such a run had an empty host list and its attestation could carry `flags.sovereign`. '
     "Where `run.json` does not name the route's host, the log is no digest (`unknown`, or `null` without a "
     'log file), so no flag rests on it. The format of the attestation is unchanged (T-58)'),
    ('- A `team bot stop` that reaches a container before the agent CLI has started is no longer lost. '
     'Since 0.2.5 the run script asks the CLI for its version first and had no answer to a stop during that '
     "step (up to 12 seconds): the CLI started all the same, and the engine's kill 20 seconds later took "
     'the partial results with it. The script now takes the stop once that step has ended, does not start '
     "the CLI and hands back what is there. No test of the development repository's own runner showed it: "
     "its container tests run on GitHub's runners only, where they had failed since 0.2.5 (T-78)"),
    '',
    '### Known limits',
    '',
    ('What 0.2.6 does not show or does not hold, each checked on this release against the code, a test or '
     'the document it names.'),
    '',
    'Signed release files:',
    '',
    ('- The check of a release shows that a key of the signers file signed these digests and that the files '
     'have them. It says who published the bytes, not that the code is safe (`docs/RELEASING.md`, "What a '
     'check proves, and what not") (T-59).'),
    ('- A first install has no earlier key to go by. `install.sh` checks against the key lines written into '
     "the script itself, and whoever can change the script can change them; it prints the signer's "
     'fingerprint and where to compare it, then asks. The install trusts the fingerprint a person compared, '
     'and `--yes` skips the question (T-64, T-65).'),
    ('- A host or a mirror can keep a newer release back: a signature does not show that a release is the '
     'newest, and an older signed release still passes `install.sh` and the check by hand. `team update` '
     'refuses a release older than the installed one unless it is named with `--to` and `--force` (T-63, '
     'T-64).'),
    ('- A stolen release key signs anything, a new signers file included. There is no revocation: a team '
     'drops a key by installing a release whose `.agents/release_signers` leaves it out, or by editing that '
     'file by hand, which lasts until it installs a release that still lists the key (T-59, T-63).'),
    ('- The gzip bytes of `wouf-X.Y.Z.tar.gz` can differ between zlib versions, so an archive built again '
     'may not match its line; the `.tar` line of `SHA256SUMS` does not depend on zlib (T-59).'),
    ('- `team update` of 0.2.5 clones a git repository and checks no signature, so the step from 0.2.5 to '
     '0.2.6 is the last unsigned one. `.agents/upgrade/0.2.6.md` shows the check by hand for it; that way '
     'was tried by hand on 2026-12-24, with the pack of 0.2.5 and a release signed with a throwaway key, '
     'not by a test (T-63, T-68).'),
    ('- No test signs with the release key, which the owner makes and keeps: the tests sign with throwaway '
     'keys. `scripts/release_pack.py` never signs, and `build` refuses a commit whose '
     '`.agents/release_signers` holds no key (T-59, T-64).'),
    ("- With `--unsigned`, `team update` checks no signature; the plan's first line says so, and the "
     'installed signers file is kept (T-63).'),
    '',
    'Where the bots run:',
    '',
    ('- `host` mode has no sandbox: a bot runs on your computer as your user, network included. For a team '
     'that has no mode yet, `team setup` proposes `host` where it finds neither a running container engine '
     'nor `bwrap`, and `team setup --yes` takes that default without a question (T-62, T-65).'),
    ('- `[egress] parent` has no proxy authentication, no PAC file, no SOCKS and no CA for a parent that '
     'inspects TLS. With a parent the proxy does not resolve public names, so refusing a listed name that '
     "resolves to a private address is the parent's to do. In container mode `team doctor` connects to the "
     "parent from the host, not from the proxy's container, and the container run was tested with a "
     'stand-in engine, not a real one (T-69).'),
    ("- `--egress-policy` reads the signed record alone. It does not show the lead's own session, what a "
     'destination does with what it gets, or the account a run used (`docs/RECEIPTS.md`, "Your own list of '
     'destinations") (T-58).'),
    '',
    'The public history and the extras:',
    '',
    ('- `scripts/export_public.py` proves trees, not authorship: each public commit has the tree of its '
     'development commit plus the folder `receipts/`, and the owner who published it as its author, and the '
     'development history, its pull requests and its reviews stay private. A change that landed without an '
     'attestation has a public commit and nothing to check it against (T-66).'),
    ("- The leak scan of the export reads for the pack's key patterns, private addresses and the lines of "
     '`--deny`: a name on no list passes, and one `--allow` line lets every value of that rule in that file '
     'through. The script never pushes, tags or signs, so that a release was published this way is the '
     "owner's step, which nothing in the pack checks (T-66)."),
    ('- At least the changes of T-59, T-61 to T-67 and T-69 landed as pull requests outside `team flow`, '
     'each approved by two reviewers with fresh context, and have no landing attestation: that they were '
     "reviewed is the maintainer's statement, which no signed record shows (T-68)."),
    ('- `extras/` is outside the pack: no release archive holds it and `team update` does not bring it. '
     '`team connector restore` brings back the copy of 0.2.5, which pins no version of its npm packages; '
     'the pinned playwright and memory connectors are in `extras/connectors/` (T-67).'),
    ("- The guide page for the public sector calls the record a starting point for an office's own "
     'assessment; it makes no statement that a use of WOUF meets a rule (T-73).'),
    '',
)

# Where each file says that 0.2.6 is the latest release, with the date of the heading.
VERSION_LINES = {
    "SECURITY.md": "Version 0.2.6, dated {date}, is the latest release (`.agents/VERSION`, `CHANGELOG.md`).",
    "docs/ROADMAP.md": "Version 0.2.6 is the latest release, dated {date} (`.agents/VERSION`, `CHANGELOG.md`); it "
                       "follows 0.2.5, dated 2026-12-21, 0.2.4, dated 2026-12-19,",
    "docs/guide/overview.md": "Version 0.2.6, dated {date}, is the latest release.",
    "docs/guide/limits.md": "Version 0.2.6, dated {date}, is the latest release; 0.2.5, dated 2026-12-21,",
    "docs/guide/SOURCES.md": "- Version 0.2.6, dated {date}, is the latest release, guide describes `main`: "
                             "`CHANGELOG.md::[0.2.6] - {date}`",
}

# The texts that name the latest release or what comes after it, moved here from tests/test_release_notes_0_2_5.py
# with the wording of 0.2.6, and the roadmap's new section, as they stand in their files; "{date}" stands for the
# date of the heading.
ROADMAP_NEW = (
    '## New in 0.2.6\n'
    '\n'
    'Not in 0.2.5; `CHANGELOG.md` lists them under "[0.2.6] - {date}", with the known limits. There is one '
    'upgrade step, which a team does by hand: `.agents/bin/team connector restore` after the update '
    '(`.agents/upgrade/0.2.6.md`). In this section `tools/` means `.agents/tools/`, and `scripts/` is the '
    "repository's own folder, outside the pack.\n"
    '\n'
    '- The files of a release, built from a commit and checked against a signers file: '
    '`wouf-X.Y.Z.tar.gz`, `wouf-verify.py`, `install.sh` and `SHA256SUMS`, which the owner signs with a '
    'key of their own in the namespace `wouf-release`; the script never signs. The pack carries '
    '`.agents/release_signers` (`scripts/release_pack.py::build_files`, `scripts/release_pack.py::check`, '
    '`scripts/release_pack.py::signed_by`).\n'
    '- `team init` puts the pack into a folder with only Python: no agent CLI, no git, no network. It '
    'keeps every file that is already there, refuses a folder that has a team and removes what it wrote '
    'when it stops half way (`teamlib/init.py::do_init`, `teamlib/init.py::plan_for`, '
    '`teamlib/init.py::undo`).\n'
    "- `team setup` asks the setup's five questions in the terminal, writes only those lines of "
    '`team/config.ini`, never takes a key and ends with `team doctor` (`teamlib/setup.py::do_setup`, '
    '`teamlib/setup.py::detect`, `teamlib/setup.py::defaults`).\n'
    '- `team update` takes signed release files: it unpacks nothing until a key in the installed '
    '`.agents/release_signers` signed `SHA256SUMS` and the archive has the listed digests; a git source '
    'needs `--unsigned` (`teamlib/update.py::checked_release`, `teamlib/update.py::signed_by`, '
    '`teamlib/update.py::source_mode`).\n'
    '- `install.sh` installs the one release written into it, after it checked the signature and the '
    "archive's digest; it shows the signer's fingerprint and asks, or takes `--yes`; the build writes the "
    'version and the key lines into the released copy (`scripts/release_pack.py::released_installer`).\n'
    '- The egress proxy and the key proxy ship in the pack, and an empty `[egress] proxy` or `[egress] '
    "key_proxy` means the pack's file; `team doctor` says which file is used "
    '(`teamlib/core.py::PACK_PROXIES`, `teamlib/core.py::egress_proxy_name`, '
    '`teamlib/status.py::proxy_line`, `teamlib/bwrap.py::login_proxy`, `teamlib/bwrap.py::build_proxy`).\n'
    '- `[egress] parent = host:port`, one upstream HTTP proxy for the egress proxy and the key proxy, with '
    'no direct dial when it fails (`teamlib/usage.py::egress_parent`, `teamlib/usage.py::egress_via`, '
    '`tools/egress_proxy.py::parse_parent`, `tools/key_proxy.py::parse_parent`).\n'
    '- The example bots and connectors and the optional skills and tools live in `extras/`, outside the '
    'pack and every release archive; a connector is read in `team/connectors/<name>.md` alone, and `team '
    "connector restore` copies the ones a team bot names from the pack's old folder or an update backup "
    '(`teamlib/connectors.py::do_connector`, `teamlib/connectors.py::from_backups`, '
    '`teamlib/engine.py::connector`).\n'
    "- `team attest verify --egress-policy FILE` and the verifier in one file check a record's bot runs "
    'against the list of destinations of whoever verifies; a run whose model key was at the key proxy '
    "names its route's host (`teamlib/verify.py::egress_policy`, `teamlib/verify.py::policy_of`, "
    '`verifier/wouf-verify.py::egress_policy`, `teamlib/evidence.py::egress_summary`).\n'
    '- The public history gets one commit per landed change, each with the tree its attestation signed, '
    'after a leak scan of every tree in the range; the script never pushes, tags or signs '
    '(`scripts/export_public.py::leak_scan`, `scripts/export_public.py::write_commits`, '
    '`scripts/export_public.py::verify`).\n'
    '- Two guide pages: Install, with three commands, the check by hand and what it proves, and a page for '
    'the public sector and regulated teams (`scripts/build_site_docs.py::PAGES`).\n'
    '\n'
)

ROADMAP_AFTER = (
    '## After 0.2.6\n'
    '\n'
    'Plans, not promises. Nothing here has a date.\n'
    '\n'
    "- Waves 4 to 6 of the key proxy in `docs/plans/KEY-PROXY.md`, waiting for the owner's decision: step "
    '10, the trial\n'
    '  on bwrap, which comes next; step 11, the key proxy in container mode; step 12, the trial on Podman '
    'and Docker.\n'
    '  Whether the key proxy becomes the default under `egress` is decided after step 12.\n'
)

LIMITS = (
    '## Version 0.2.6\n'
    '\n'
    'Version 0.2.6, dated {date}, is the latest release; 0.2.5, dated 2026-12-21, 0.2.4, dated 2026-12-19, '
    '0.2.3, dated 2026-12-12, 0.2.2, dated 2026-12-10, 0.2.1, dated 2026-11-15, 0.2.0, dated 2026-11-12, '
    'and 0.1.0, dated 2026-11-06, came before it. This guide describes `main`; the changelog says what '
    'each contains, and lists the known limits of 0.2.2, 0.2.3, 0.2.4, 0.2.5 and 0.2.6.\n'
    '\n'
    '0.2.6 has one upgrade step, done by hand: after `team update`, a team whose bots name a connector '
    'runs `.agents/bin/team connector restore`, because the pack ships no example bots and connectors any '
    'more and a connector is read in `team/connectors/<name>.md` alone. From 0.2.6 on, `team update` takes '
    'release files only after a key in the installed `.agents/release_signers` signed `SHA256SUMS`, and a '
    'git source needs `--unsigned`. The updater of 0.2.5 checks no signature, so the step from 0.2.5 to '
    '0.2.6 is the last unsigned one, and `.agents/upgrade/0.2.6.md` shows the check by hand for it. A '
    'signature says who published the bytes, not that the code is safe: a first install trusts the '
    'fingerprint a person compared, a host can keep a newer release back, and a stolen release key signs '
    'anything until a team installs a release whose signers file leaves it out. An empty `[egress] proxy` '
    "now means the pack's own file, so in `bwrap` mode a `team bot login` and the prefix build have the "
    'network the proxy gives them, where they had none. One config key is new and optional, `[egress] '
    'parent`, one upstream HTTP proxy for a network where nothing connects to the internet directly; '
    '`.agents/team/config.ini` is kept as it is.\n'
    '\n'
    '0.2.5 has no upgrade step. One config key is new and optional, `[runner.<runner>] version`, the one '
    "version of a runner's CLI that the team runs: the shipped `config.ini` sets it for Claude Code and "
    "Codex, and a team's own `config.ini` is kept as it is, so it pins nothing until the team sets the "
    'key. With a pin, a run in `bwrap` or container mode asks the CLI for its version in the box, before '
    'the agent CLI starts, and stops when it reports another one; a host run is not checked, and the pin '
    'is a check of what the CLI prints, not of its bytes. `team update-cli` shows the release npm offers '
    'and the changelog lines to read before a team takes it, and changes nothing. A runner command that '
    'starts Claude Code with `--bare` no longer gets `CLAUDE_CODE_OAUTH_TOKEN`, which bare mode does not '
    'read. `team status` and `team context` list the claims gone quiet, tasks in state working with no '
    'state change, run or flow step for 24 hours or more; nothing frees itself.\n'
    '\n'
    '0.2.4 has one upgrade step, done by hand: a team that registered the guard hook before 0.2.4 changes '
    "its command to `python3 -I .agents/bin/guard hook` in its CLI's settings, since a guard started "
    'without `-I` runs code from `PYTHONPATH`, such as a `sitecustomize`, before its first line; `team '
    "update` does not edit a CLI's settings. The key proxy is in, behind `[egress] keys = proxy`, off by "
    'default and only in `bwrap` mode with `network = egress`; with the switch off no key proxy runs and '
    'the model key reaches the bot as before. `.agents/team/config.ini` is kept as it is; its new keys, '
    '`[egress] keys`, `[egress] key_proxy`, `[budget] requests_per_run` and `[runner.<runner>] key_route`, '
    'are documented in its comments and set to nothing. Since 0.2.4, `team doctor` names a git older than '
    '2.31 or one whose version it cannot read, and in `bwrap` mode checks a set `[egress] proxy` also with '
    '`network = none`.\n'
    '\n'
    '0.2.3 needs no config edit, except where an existing team meets one of three things. `[egress] proxy` '
    'must name a regular file in the project, with no `..` and no link on the way: a name outside the '
    'project, through a link or with `..` is refused, so a run with `network = egress` stops before it '
    'starts, and the prefix build and a login get no network. `team bot login` in `bwrap` mode has network '
    "only through that proxy, which is given the runner's own hosts; the catalog's `egress_proxy.py` lets "
    'only those through, and without it the login has none and says so. Git 2.31 or newer is needed, for '
    '`git fetch --atomic`.\n'
    '\n'
)

SOURCES_NEW = (
    '### Version 0.2.6\n'
    '\n'
    '- Dated {date}, the latest release, guide describes `main`: see Overview, Status; '
    '`CHANGELOG.md::[0.2.6] - {date}`. Test not found.\n'
    '- One upgrade step, done by hand, `team connector restore`; a connector is read in '
    '`team/connectors/<name>.md` alone; config.ini kept: `.agents/upgrade/0.2.6.md::0.2.6`, '
    '`.agents/bin/teamlib/connectors.py::do_connector`. Tests: '
    '`tests/test_upgrade_0_2_6.py::UpgradeTo026Test.test_the_update_retires_the_pack_connectors_and_doctor_names_the_way_back`, '
    '`tests/test_upgrade_0_2_6.py::UpgradeTo026Test.test_restore_previews_then_copies_from_the_backup_and_doctor_is_content`, '
    '`tests/test_upgrade_0_2_6.py::NoteTest.test_the_note_is_a_release_entry_with_one_manual_step`.\n'
    '- `team update` takes release files only after a key of the installed signers file signed '
    '`SHA256SUMS`; a git source needs `--unsigned`: `.agents/bin/teamlib/update.py::checked_release`, '
    '`.agents/bin/teamlib/update.py::source_mode`. Tests: '
    '`tests/test_team_update_release.py::ReleaseTest.test_a_signed_release_folder_is_planned_and_applied`, '
    '`tests/test_team_update_release.py::ReleaseTest.test_what_the_owner_did_not_sign_is_refused_before_anything_is_unpacked`, '
    '`tests/test_team_update_release.py::ReleaseTest.test_a_git_source_needs_unsigned_and_says_so_first`, '
    '`tests/test_upgrade_0_2_6.py::UpgradeTo026Test.test_a_team_at_0_2_5_takes_a_signed_release_folder_and_not_one_another_key_signed`; '
    'they sign with throwaway keys.\n'
    '- The updater of 0.2.5 checks no signature, the last unsigned step, the check by hand in the note: '
    '`.agents/upgrade/0.2.6.md::0.2.6`. Test: '
    '`tests/test_upgrade_0_2_6.py::NoteTest.test_the_note_shows_the_check_by_hand_for_the_last_unsigned_step`. '
    'The updater of 0.2.5 on a checked, unpacked release: test not found; tried by hand on 2026-12-24.\n'
    '- A signature says who published the bytes; a first install trusts the compared fingerprint; a host '
    'can keep a release back; a stolen key signs anything: `docs/RELEASING.md::What a check proves, and '
    'what not`, `docs/guide/install.md::What the check proves`. Tests: '
    '`tests/test_install_docs.py::PageTextTest.test_it_says_what_the_check_proves_and_what_not`, '
    '`tests/test_team_update_release.py::ReleaseTest.test_an_older_release_is_a_downgrade_and_needs_force`, '
    '`tests/test_team_update_release.py::ReleaseTest.test_a_release_that_changes_the_signers_says_so_in_its_own_line`. '
    'A release kept back and a stolen key: test not found; they are what no check shows.\n'
    "- An empty `[egress] proxy` means the pack's file; a login and the prefix build in `bwrap` mode take "
    'it: `.agents/bin/teamlib/core.py::egress_proxy_name`, `.agents/bin/teamlib/bwrap.py::login_proxy`, '
    '`.agents/bin/teamlib/bwrap.py::build_proxy`. Tests: '
    '`tests/test_egress_pack.py::FallbackTest.test_an_empty_name_is_the_packs_file`, '
    '`tests/test_egress_pack.py::ReadersTest.test_a_login_and_a_build_stage_the_packs_program`.\n'
    '- `[egress] parent`, new and optional, not set by the shipped config: '
    '`.agents/bin/teamlib/usage.py::egress_parent`, `.agents/team/config.ini::[egress]`. Tests: '
    '`tests/test_egress_parent.py::TunnelTest.test_an_allowed_connect_goes_through_the_parent_and_the_name_is_never_resolved`, '
    '`tests/test_egress_parent.py::AuthTest.test_a_407_ends_the_request_and_nothing_is_dialled_directly`, '
    '`tests/test_upgrade_0_2_6.py::ShippedConfigTest.test_the_parent_is_documented_in_comments_and_not_set`.\n'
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
    '- `team update-cli` shows the release npm offers and the changelog lines to read, and changes '
    'nothing: `.agents/bin/teamlib/upkeep.py::runner_report`. Tests: '
    '`tests/test_runner_pin.py::UpdateCli.test_newer_releases_their_keyword_lines_and_the_steps`, '
    '`tests/test_runner_pin.py::UpdateCli.test_up_to_date_no_pin_no_npm_and_unread_sources`; they read '
    'stand-in documents, not npm.\n'
    '- Claude Code with `--bare` gets no `CLAUDE_CODE_OAUTH_TOKEN`: '
    '`.agents/bin/teamlib/keyroute.py::bare_check`, `.agents/bin/teamlib/keyroute.py::bare_secrets`. '
    'Tests: `tests/test_runner_pin.py::Bare.test_the_token_is_never_chosen_for_bare_claude`, '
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
    'egress`; config.ini and bot storages kept by the update; its four keys documented in comments and '
    'none set: `.agents/bin/teamlib/keyroute.py::where_served`, `.agents/team/config.ini::[egress]`. '
    'Tests: '
    '`tests/test_upgrade_0_2_4.py::UpgradeTo024Test.test_the_path_from_0_2_3_to_0_2_4_keeps_the_config_bytes`, '
    '`tests/test_upgrade_0_2_4.py::UpgradeTo024Test.test_nothing_changes_until_the_team_sets_the_switch`, '
    '`tests/test_upgrade_0_2_4.py::ShippedConfigTest.test_no_key_of_the_key_proxy_is_set`.\n'
    '- No config edit except the three things, no config key new, config.ini and bot storages kept by the '
    'update: `.agents/upgrade/0.2.3.md::0.2.3`. Tests: '
    '`tests/test_upgrade_0_2_3.py::UpgradeTo023Test.test_the_real_path_from_0_2_2_to_0_2_3`, '
    '`tests/test_upgrade_0_2_3.py::NoteTest.test_the_note_names_each_of_the_three_points`.\n'
    '- `[egress] proxy` a regular file in the project, no `..` and no link on the way, a name outside the '
    'project refused: `.agents/bin/teamlib/core.py::egress_proxy_file`. Tests: '
    '`tests/test_bwrap_egress.py::ProxyFileTest.test_a_regular_file_in_the_project_is_the_proxy_and_unset_is_none`, '
    '`tests/test_bwrap_egress.py::ProxyFileTest.test_nothing_outside_the_project_is_the_proxy`, '
    '`tests/test_bwrap_egress.py::ProxyFileTest.test_no_link_is_followed_on_the_way`. A run with `network '
    '= egress` stops before it starts: `.agents/bin/teamlib/flow.py::prepare_egress`. Test: '
    '`tests/test_egress_run.py::RefusalTest.test_a_proxy_named_as_a_link_is_refused_before_anything_starts`. '
    'The prefix build gets no network: `.agents/bin/teamlib/bwrap.py::build_proxy`. Test: '
    '`tests/test_bwrap_egress.py::ProxyFileTest.test_the_prefix_build_gets_no_network_through_a_linked_proxy`. '
    '`team doctor` in `bwrap` mode, with `network = egress`, and since 0.2.4 a set one with `network = '
    'none` too: `.agents/bin/teamlib/status.py::bwrap_doctor`. Tests: '
    '`tests/test_doctor_bwrap.py::FirstBotDoctorTest.test_egress_requires_a_proxy_file_in_the_project`, '
    '`tests/test_doctor_bwrap.py::FirstBotDoctorTest.test_offline_checks_a_set_proxy_file_in_the_project_for_the_login`.\n'
    "- `team bot login` in `bwrap` mode has network only through that proxy, which is given the runner's "
    "own hosts and, as the pack's `egress_proxy.py`, lets only those through, and none without it, which "
    'it says: `.agents/bin/teamlib/bwrap.py::login_proxy`, `.agents/bin/teamlib/bwrap.py::proxy_argv`, '
    '`.agents/bin/teamlib/bwrap.py::login`, `.agents/bin/teamlib/engine.py::egress_needs`, '
    '`.agents/tools/egress_proxy.py::Allowlist`. Tests: '
    '`tests/test_bwrap_egress.py::BwrapLoginEgressTest.test_the_login_reaches_the_runners_hosts_through_the_proxy_and_nothing_else`, '
    '`tests/test_bwrap_egress.py::BwrapLoginEgressTest.test_a_proxy_named_as_a_link_gives_the_login_no_network`, '
    '`tests/test_bwrap_egress.py::BwrapLoginEgressTest.test_without_the_proxy_the_login_has_no_network_and_says_so`; '
    'skipped without bubblewrap (the `skipUnless` on `tests/test_bwrap_egress.py::BwrapLoginEgressTest`). '
    'A real device login against live hosts: test not found.\n'
    '- Git 2.31 or newer, for `git fetch --atomic`: `INSTALL.md::3. Check the requirements`, '
    '`.agents/bin/teamlib/run.py::import_result`. Test: '
    '`tests/test_pack.py::OpenSourceFilesTest.test_install_names_git_2_31_for_fetch_atomic` (the text of '
    '`INSTALL.md`). Since 0.2.4 `team doctor` names a git older than 2.31, or one with no version it can '
    'read: `.agents/bin/teamlib/status.py::git_doctor`. Test: '
    '`tests/test_doctor_git.py::DoctorGitVersionTest.test_old_git_is_one_item_naming_both_versions`; a '
    'real git older than 2.31 was not tried.\n'
    '- Landing attestations, the DSSE form, files of 0.2.1 kept: `docs/RECEIPTS.md::DSSE form`, '
    '`.agents/bin/teamlib/intoto.py::read`, `.agents/bin/teamlib/attest.py::store`. Tests: '
    '`tests/test_receipt_store.py::MakeTest.test_make_stores_file_event_and_note_with_the_same_bytes`, '
    '`tests/test_receipt_store.py::MakeTest.test_make_over_a_stored_v1_file_changes_nothing_and_never_wraps_it`, '
    '`tests/test_dsse_sign.py::TeamKeyTest.test_a_v1_file_is_checked_under_the_v1_namespace_alone`. The '
    'limits of what an attestation shows: `docs/RECEIPTS.md::Offline verification and limits`, '
    '`docs/DESIGN.md::Known gaps (0.2.2)`. Test not found (limitation).\n'
    '- Tree binding, `verified-tree` only with `--commit` and `--key`, `partial` without, another tree '
    'refused, the pin where the landed commit is in the clone: '
    '`.agents/bin/teamlib/verify.py::tree_binding`, `.agents/bin/teamlib/verify.py::requested_commit`. '
    'Tests: `tests/test_verify_tree.py::CaseB.test_a_named_commit_with_the_signed_tree`, '
    '`tests/test_verify_tree.py::CaseB.test_head_with_the_signed_tree_is_compared_but_no_commit_was_named`, '
    '`tests/test_verify_tree.py::CaseB.test_a_named_commit_with_another_tree_is_refused`, '
    '`tests/test_verify_tree.py::Pin.test_the_key_option_pins`, '
    '`tests/test_verify_tree.py::Pin.test_the_default_signers_file_does_not_pin`, '
    '`tests/test_verify_tree.py::Pin.test_the_key_option_is_checked_where_the_landed_commit_is_here_too`. '
    'A tree match shows equal content, not the history: another commit with the signed tree ends '
    '`verified-tree` too, `tests/test_verify_tree.py::CaseB.test_a_named_commit_with_the_signed_tree`.\n'
)

NEW_TEXT = {
    'SECURITY.md': (
        ("- The known gaps of landing attestations and of the gate's config-path rule that `docs/DESIGN.md` "
         'lists under "Known gaps (0.2.2)", those of runner versions and `--bare` that it lists under "Known '
         'gaps (0.2.5)", and the known limits of 0.2.6, of 0.2.5, of 0.2.4, of 0.2.3 and of 0.2.2 in '
         '`CHANGELOG.md`, those of a signed release among them (`docs/RELEASING.md`, "What a check proves, and '
         'what not").\n'),
    ),
    'docs/ROADMAP.md': (
        ROADMAP_NEW,
        ROADMAP_AFTER,
        ('Everything 0.1.0 contained, listed here, and what 0.2.0, 0.2.1, 0.2.2, 0.2.3, 0.2.4, 0.2.5 and 0.2.6 '
         'add ("New in 0.2.0", "New in 0.2.1", "New in 0.2.2", "New in 0.2.3", "New in 0.2.4", "New in 0.2.5" '
         'and "New in 0.2.6", below).\n'),
        ('0.2.5 (`.agents/upgrade/0.2.5.md`, from 0.2.4, no steps) and 0.2.6 (`.agents/upgrade/0.2.6.md`, from '
         '0.2.5, one step that a team does by hand; no script), so no upgrade step from one release to the next '
         'has run yet.\n'),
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
        raise AssertionError("CHANGELOG.md needs exactly one heading `## [0.2.6] - 2026-12-DD` or with a real date")
    return found[0]


class ChangelogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = read("CHANGELOG.md")
        self.date = date()

    def body(self) -> str:
        start = HEADING.search(self.text).end()
        return self.text[start:self.text.index(NEXT)]

    def limits(self) -> str:
        return self.body()[self.body().index("### Known limits\n"):]

    def test_the_section_body_is_pinned_byte_for_byte(self) -> None:
        self.assertEqual(self.body(), "\n".join(BODY).replace("{date}", self.date) + "\n")

    def test_unreleased_is_there_once_and_empty_and_the_section_follows_it(self) -> None:
        self.assertEqual(self.text.count("## [Unreleased]\n"), 1)
        start = self.text.index("## [Unreleased]\n")
        self.assertEqual(self.text[start:HEADING.search(self.text).start()], "## [Unreleased]\n\n")
        self.assertLess(HEADING.search(self.text).start(), self.text.index(NEXT))

    def test_every_task_of_the_release_has_its_entry(self) -> None:
        changes = self.body()[:self.body().index("### Known limits\n")]
        entries = [line for line in changes.splitlines() if line.startswith("- ")]
        for task in TASKS:
            with self.subTest(task=task):
                self.assertTrue(any(re.search(r"\((T-\w+, )*%s[,)]" % re.escape(task), line) for line in entries))

    def test_the_sections_are_those_of_the_collected_entries(self) -> None:
        headings = [line for line in self.body().splitlines() if line.startswith("### ")]
        self.assertEqual(headings, ["### Added", "### Changed", "### Fixed", "### Known limits"])

    def test_each_known_limit_ends_with_its_task_ids(self) -> None:
        bullets = [line for line in self.limits().splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(bullets), 12)
        for line in bullets:
            with self.subTest(line=line[:60]):
                found = re.search(r"\(((?:T-\d+, )*T-\d+)\)\.$", line)
                self.assertIsNotNone(found)
                for task in found.group(1).split(", "):
                    self.assertIn(task, TASKS + (NOTES,))

    def test_the_known_limits_say_what_a_signed_download_does_not_prove(self) -> None:
        limits = " ".join(self.limits().split())
        for words in (
                "not that the code is safe",
                "A first install has no earlier key to go by",
                "The install trusts the fingerprint a person compared",
                "A host or a mirror can keep a newer release back",
                "A stolen release key signs anything, a new signers file included",
                "The gzip bytes of `wouf-X.Y.Z.tar.gz` can differ between zlib versions",
                "the `.tar` line of `SHA256SUMS` does not depend on zlib",
                "`team update` of 0.2.5 clones a git repository and checks no signature",
                "the step from 0.2.5 to 0.2.6 is the last unsigned one",
                "`.agents/upgrade/0.2.6.md` shows the check by hand for it",
                "`scripts/export_public.py` proves trees, not authorship",
                "`host` mode has no sandbox"):
            with self.subTest(words=words):
                self.assertEqual(limits.count(words), 1)

    def test_no_word_claims_more_than_a_check_shows(self) -> None:
        body = self.body().lower()
        for word in BANNED + NEVER + ("compliant", "secure", "verified install"):
            with self.subTest(word=word):
                self.assertNotIn(word, body)

    def test_no_long_dash_in_the_changelog(self) -> None:
        for dash in DASHES:
            self.assertNotIn(dash, self.text)


class OtherTextTest(unittest.TestCase):
    def test_every_version_line_names_0_2_6_and_the_date_of_the_heading(self) -> None:
        when = date()
        for name, line in VERSION_LINES.items():
            with self.subTest(file=name):
                self.assertIn(line.replace("{date}", when), read(name))
        self.assertEqual(read(".agents/VERSION"), "0.2.6\n")
        self.assertIn("## Now: what 0.2.6 contains\n", read("docs/ROADMAP.md"))
        self.assertIn("\n## Version 0.2.6\n\nVersion 0.2.6, dated %s" % when, read("docs/guide/limits.md"))
        self.assertIn("\n### Version 0.2.6\n\n- Dated %s, the latest release" % when, read("docs/guide/SOURCES.md"))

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
                self.assertNotRegex(read(name), r"0\.2\.[2345][^.\n]{0,40}(is )?the latest release")

    def test_no_sentence_that_a_release_made_untrue_stands(self) -> None:
        for name, sentences in GONE.items():
            for sentence in sentences:
                with self.subTest(file=name, sentence=sentence[:40]):
                    self.assertNotIn(sentence, " ".join(read(name).split()))

    def test_the_key_proxy_waves_4_to_6_and_no_built_plan_wait_after_0_2_6(self) -> None:
        roadmap = read("docs/ROADMAP.md")
        self.assertNotIn("key proxy", section(roadmap, "## In progress").lower())
        self.assertNotIn("## After 0.2.5\n", roadmap)
        after = " ".join(section(roadmap, "## After 0.2.6").split())
        for words in ("Waves 4 to 6 of the key proxy", "waiting for the owner's decision",
                      "step 10, the trial on bwrap", "step 11, the key proxy in container mode",
                      "step 12, the trial on Podman and Docker"):
            with self.subTest(words=words):
                self.assertEqual(after.count(words), 1)
        for built in ("install.sh", "release_signers", "team init", "team setup", "[egress] parent",
                      "export_public"):  # built in 0.2.6: no longer a plan
            with self.subTest(built=built):
                self.assertNotIn(built, after)

    def test_the_new_roadmap_section_has_no_long_dash_and_names_defined_symbols(self) -> None:
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.6")
        for dash in DASHES:
            self.assertNotIn(dash, new)
        cited = re.findall(r"`([\w./-]+)::(\w+)`", new)
        self.assertGreaterEqual(len(cited), 11)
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
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.6")
        items = [line for line in new.splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(items), 11)
        for item in items:
            self.assertRegex(item, r"`[\w./-]+::\w+`", item[:60])


if __name__ == "__main__":
    unittest.main()
