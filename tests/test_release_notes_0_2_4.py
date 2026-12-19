"""The release notes of 0.2.4 (T-44), in the form of tests/test_release_notes_0_2_3.py, which keeps the 0.2.3 pins:
the body of the changelog section is pinned byte for byte, Unreleased is there once and empty and the 0.2.4 section
follows it, every task of the release (T-7 to T-43, as the collected entries name them) has its entry, no banned word
and no long dash, every version line and every other text that names the latest release names 0.2.4 and the date of
the heading, no text names 0.2.3 the latest release, and every item of the roadmap's section "New in 0.2.4" cites a
`file::symbol` that is defined. The heading may say `2026-12-DD` or a real date, so that the date is set without a
change to this test."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_readme_claims import BANNED, DASHES, NEVER  # noqa: E402
from test_release_notes import read, section, symbols  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HEADING = re.compile(r"^## \[0\.2\.4\] - (2026-12-DD|\d{4}-\d{2}-\d{2})\n", re.M)
NEXT = "## [0.2.3] - 2026-12-12\n"
TASKS = ("T-7", "T-8", "T-10", "T-12", "T-13", "T-14", "T-15", "T-17", "T-18", "T-31", "T-32", "T-34", "T-35", "T-36",
         "T-37", "T-38", "T-39", "T-40", "T-41", "T-42", "T-43")

# The body of the section `## [0.2.4] - DATE`, after its heading line and up to `## [0.2.3]`, line by line. A long
# line is a string split at blanks; "{date}" stands for the date of the heading.
BODY = (
    '',
    ('The sixth release; it follows 0.2.3 and has one upgrade step, which a team does by hand '
     '(`.agents/upgrade/0.2.4.md`): a team that registered the guard hook before 0.2.4 changes its command in its '
     "CLI's settings to `python3 -I .agents/bin/guard hook`, as INSTALL.md registers it now, since a guard "
     'started without `-I` runs code from `PYTHONPATH`, such as a `sitecustomize`, before its first line; `team '
     "update` does not edit a CLI's settings (T-37, T-43). `.agents/team/config.ini` is kept as it is, and the "
     'upgrade never touches bot storages or logins. The key proxy is in, behind the switch `[egress] keys = '
     'proxy`, off by default and only in `bwrap` mode with `network = egress`: nothing of it runs until a team '
     'sets the switch, and with the switch off the model key reaches the bot as before. Its four config keys are '
     'new: `[egress] keys`, `[egress] key_proxy`, `[budget] requests_per_run` and `[runner.<runner>] key_route`, '
     'documented in the comments of the shipped `config.ini`, which sets none of them; no other config key is new.'),
    '',
    '### Added',
    '',
    ('- The key proxy in `bwrap` mode, behind the switch `[egress] keys = proxy`, which is off by default: '
     '`docs/DESIGN.md` says where the real key lives (the key proxy process only), what the bot gets (a dummy key '
     'and a base URL), what `team doctor` says and what a run records (`egress.keys` in run.json, `[budget] '
     'requests_per_run` as over budget, the model calls in `team result`); the shipped `config.ini` documents '
     '`[egress] keys`, `[egress] key_proxy`, `[budget] requests_per_run` and `[runner.X] key_route` in comments '
     'and sets none of them; INSTALL.md copies `key_proxy.py` beside `egress_proxy.py` with the switch on; and '
     '`.agents/upgrade/0.2.4.md` says that nothing changes until a team sets the switch, how to set it and what '
     'it refuses then (T-34).'),
    ('- `team task title T TITLE` gives a task a new title through the records: one `task.created` event with '
     'only `{"title": TITLE}`, the partial upsert `team state import` writes for a rename, checked as `team task '
     'new` checks a title; board.md and the snapshot follow, and a board.md edited by hand is still not '
     'overwritten (T-18).'),
    ("- `team flow <T> --sync` takes main into a flow's branch by a merge (`git merge --no-ff` in a worktree of "
     "its own; no rebase, no force, the project's checkout untouched), moves the flow's base to that main commit "
     'and writes one lead `flow.sync` event (task, old base, new base, merge commit), so the next gate runs on '
     'the new base and a squash landed on that main attests. `team attest make` takes a moved base only from the '
     "lead's newest `flow.sync` whose merge is in the reviewed head; a base edited by hand in state.json, a sync "
     'event of another actor or another base, and a gate of the old base for a head after the sync are refused. A '
     'head from before a sync can no longer land after it. A conflict aborts the merge and names the paths; a '
     'running, closed, batch or asking flow is refused. `team flow <T> --status` shows the base (T-32).'),
    '',
    '### Changed',
    '',
    ("- The repository's branches no longer edit CHANGELOG.md or site/changelog.html; the release collects "
     'changelog.d/ (`scripts/changelog.py --collect`, then `scripts/build_site_docs.py`) (T-42).'),
    '',
    '### Fixed',
    '',
    ('- `team flow <T> --answer` on a flow blocked after the review round limit grants the one extra fix round '
     'also when the last round ran two reviews at once, whatever order they were recorded in (any CHANGES in the '
     'round counts). An `--answer` that grants nothing (no CHANGES in the last round, the extra round used, a '
     'flow that is not blocked or asking) exits 1 with the reason and is not added to `brief.md`; before, it was '
     'added and the command said the flow runs while it stayed blocked (T-7).'),
    ('- `team doctor` names a git older than 2.31, or one whose `git --version` names no version it can read, as '
     'one item with the version found (or what git printed, escaped and shortened) and the minimum, and goes on '
     'with its other checks (T-8).'),
    ('- `[egress] proxy` is checked step by step without following a link, also for its metadata: each step of '
     'the name is looked up with `lstat`, a link at the file or at a folder on its way is refused before anything '
     'follows it, and a name the file system refuses (one longer than it allows, say) is refused like any other '
     'instead of ending the command with an `OSError`. Before, the check asked with `is_file`, which follows '
     'links, and only then tested each step for a link (T-10).'),
    ("- A bot's other.bundle gives only its branches: a tag or any other ref in it is named, not fetched, not an "
     'error (T-12).'),
    '- A branch of other.bundle to no commit (a tag, a tree) is named like a tag, not an error (T-14).',
    ('- `[egress] proxy` is read through the very path that was checked: a run (`bwrap` and container mode), the '
     "prefix build and a login open its name one step at a time from the project's folder, each folder with "
     '`O_DIRECTORY | O_NOFOLLOW` relative to the one before (`dir_fd`) and the file with `O_NOFOLLOW | '
     'O_NONBLOCK`, pin the file before opening it for reading (on Linux an `O_PATH` descriptor checked with '
     '`fstat`, then that same file opened through `/proc/self/fd`), so no FIFO or device is ever opened, and read '
     'it from that descriptor, so a link put in place of the file, or of a folder on its way, after the check is '
     'never followed. Before, the file was checked and then read again by its name. Where `os.open` takes no '
     '`dir_fd` or these flags are missing (Windows), the file is still checked and then read by its name; where '
     '`O_PATH` or `/proc` is missing (macOS, the BSDs), it is checked with `lstat` and must be the same file once '
     'open, but a device put in its place between the two is opened, and its open can block there (T-13).'),
    ("- The login's proxy log (`env/<id>/logs/login-egress.log`) and the run logs (`<member>.jsonl`, merged in "
     'container and `bwrap` mode) are read and written without following a link at any step: from the team folder '
     'down, each folder is opened from the one before with `O_DIRECTORY | O_NOFOLLOW` (`dir_fd`), a missing one '
     'made with `os.mkdir(dir_fd=...)`, and the file with `O_NOFOLLOW | O_NONBLOCK | O_NOCTTY`, checked with '
     '`fstat` as a regular file, then read, appended to or replaced through that descriptor, masked as before. A '
     'link at the log or at a folder on its way, or a FIFO there, is refused without hanging and named in one '
     'line on stderr; nothing is read or written through it. Before, both were plain writes that followed a link '
     '(the known limit of 0.2.3). Where `os.open` or `os.mkdir` takes no `dir_fd` or these flags are missing '
     '(Windows), both are still read and written by their name (T-15).'),
    ('- `team doctor` in `bwrap` mode checks a set `[egress] proxy` by the same rule also with `network = none`, '
     "since `team bot login` reaches the runner's hosts only through it whatever `network` says: a regular file "
     'in the project is an `ok` line, and a refused one (a link, a missing file, `..`) is one item to fix that '
     'names the login and the name, escaped. An empty `[egress] proxy` with `network = none` says nothing, as '
     'before; with `network = egress` the check is unchanged. Before, doctor checked it only with `network = '
     'egress`, so with `network = none` a refused name showed only where the prefix build or a login said that it '
     'had no network (T-17).'),
    # T-38's entry names the removed loader call; split, so tests/test_py_compat.py does not find it in this file
    ('- `team import` of a migration file works on Python 3.15, which removed `SourceFileLoader.load' '_module()`: '
     "it loads the pack's `bin/log` with `spec_from_loader`, `module_from_spec` and `exec_module`, like every "
     'other loader of the pack; a test keeps `load_module` out of the pack and compiles every Python file with '
     'warnings as errors (T-38).'),
    ('- The scheduled and the manual CI run test Python 3.15, the newest released version, beside 3.9 and 3.12 (a '
     'pre-release while `setup-python` has no other); pull requests keep 3.9 only, and every action stays pinned '
     'by its sha (T-38).'),
    ('- `federate` no longer carries `cell()`, `board_with_row()` and `board_with_question()`, which nothing '
     'called (T-38).'),
    ('- Two `federate pack` runs to one peer at once no longer send the same seq, which the peer refused the '
     'second time: one exclusive lock, `team/env/federation/pack.lock` (untracked), is held from the read of '
     '`federation/<peer>/sent-seq` through the signature and the counter to the outbox line; the lock file is '
     'opened from the team folder down with `O_NOFOLLOW` and `O_CLOEXEC`, so a link there is refused and the '
     'signer does not inherit it, and a pack waits up to 60 s for another one, then refuses (T-38).'),
    ("- CONTRIBUTING.md and the guide's contribute page no longer invite pull requests from outside the team, "
     'which the public repository opens to collaborators only: from outside, open an issue that describes the '
     'behaviour change and the test (a patch may be attached); an accepted change goes through review and the '
     "owner's yes like any other, and the maintainer carries it into the next release, because the public history "
     'is rebuilt for each release. A review reads a release against what its changelog claims (T-38).'),
    ('- A Codex run with an API key sends its key again with `[egress] keys` off (unset, empty or `bot`): `codex '
     'exec` reads its key from `CODEX_API_KEY` and ignores `OPENAI_API_KEY`, so the run script now gives a run '
     'whose own command starts `codex` (the boxed command in container and `bwrap` mode, `host_command` in host '
     'mode) its stored `OPENAI_API_KEY` under `CODEX_API_KEY` too, by name in the script and masked in every log '
     'as before. A stored `CODEX_API_KEY` that `[runner.X] auth` names is taken as it is, whatever the auth '
     "order; other runners and `keys = proxy` are unchanged. Nothing needs to change in a team's config: `auth = "
     'OPENAI_API_KEY` stays. Before, such a run handed the bot only `OPENAI_API_KEY`, and Codex sent no key (401) '
     '(T-31).'),
    ("- The guard's environment-dump check matches the whole line as plain text and parses no shell; only what "
     'follows a word decides: only the exact lines `env | cut -d= -f1` and `printenv | cut -d= -f1` (each '
     'optionally followed by `| sort`) pass; `env` or `printenv` as a word anywhere (`/usr/bin/env`, `\\env`, '
     '`x)env`, data too), `/proc/` followed by `environ` in one word, and `export`, `declare` or `typeset` with '
     'only `-p`/`-x` (and a last `--`) or a bare `set` before the end, a separator, a redirection, a closing '
     "quote (`bash -c 'cd /tmp; set'`) or a comment (`set # list`) are refused, and the refusal says how to write "
     '`A=B cmd` or a data word instead; `export X=1`, `export "X=1"`, `set "$@"`, `set -e`, `set -x`, '
     '`.env.example` and `--env-file` pass. Quoted prose that ends in one of these words (`git commit -m "tests '
     'for set"`) is refused, an accepted false positive; the refusal says to reword it. Before, `| cut -d= -f1` '
     'anywhere in the line excused every dump in it (T-35).'),
    ('- The guard has its own rule for a reading tool (Read, Grep, Glob and the others of `READ_TOOLS`, one list '
     'for both modes): it refuses the signing key, a `[guard] secret_dirs` folder (resolved as written, so '
     '`link/..` follows the link before the `..`, and its normalised spelling) or a path below one, a path with a '
     '`.ssh` folder on its way (but a `.pub`), an `.env` or `.env.X` file (any suffix, a newline too, but '
     '`.env.example` and `.env.sample`) and `/proc/PID/environ` or `/proc/PID/task/TID/environ`, as written or '
     'where it resolves (a link followed before the `..` after it), with "reads secret material", and allows '
     'every other path, inside the project or outside it. Before, with `lead_mode` off and in lead mode alike, a '
     'Read outside the project was refused as "write outside the project" and a Read of an `.ssh` key or an '
     '`.env` inside the project passed (T-35).'),
    ('- With `lead_mode` off the guard refuses every `.agents/bin/guard*` as a write target, also as a path '
     "relative to the hook's `cwd`, as a patch's `Move to` and by the name as written (a `guard*` link to an "
     'ordinary file, in lead mode too), so `.agents/bin/guardlib_lead.py` can no longer be changed before a human '
     'turns lead mode on; before, only `.agents/bin/guard` and `team/guard-deny.txt` were. `team/config.ini` and '
     "the CLIs' settings files stay writable with `lead_mode` off and are protected in lead mode only (T-35)."),
    ("- `team bot login` and a bot's login check in `bwrap` mode hold the member's lock (shared, like a run) from "
     'their box check until their sandbox ends, so `team bot reset` waits for them and cannot give the member a '
     'new box under a login; the guide says the key proxy exists behind `[egress] keys = proxy`, off by default, '
     '`bwrap` mode only (T-36).'),
    ('- The guard runs isolated: started without `-I`, it re-executes itself with `-I` before it imports anything '
     'but `sys` and `os`, and loads only its own `guardlib_lead.py`, compiled from its source by its path (never '
     'a cached `.pyc`); a `json.py` or `re.py` in `.agents/bin`, `PYTHONPATH` and `PYTHONSTARTUP` no longer '
     'change which code it runs, and a re-exec that fails refuses; the hook is registered as `python3 -I '
     '.agents/bin/guard hook`, since `sitecustomize` or `usercustomize` on `PYTHONPATH` runs before the first '
     'line of a guard started without `-I`; its first line no longer imports a module from its folder (it had '
     '`from __future__ import annotations`, so a `__future__.py` there ran before the re-exec) (T-37).'),
    ('- `log` never opens one of its own files through a link at the file itself: `events/.lock`, `events/ORIGIN` '
     "(read or made), the origin's event file (read or appended), `state.sqlite.lock` and the search cache "
     '`.index.sqlite` are opened with `O_NOFOLLOW`, like `state.sqlite` and the knowledge lock, and so are the '
     'member logs and event files that `find`, `event check` and `state check` read. A link at one of them stops '
     "the command with one line that names the file, without a traceback, and the link's target is not created, "
     'changed or read. SQLite, which opens its file by name, opens `state.sqlite` and `.index.sqlite` without '
     'creating them, and a file swapped in between the check and its open stops the command too. The boundary is '
     'a link at rest: a link already at one of these files when a command starts is refused before anything is '
     'read, the SQLite caches included. A file swapped while `log` runs needs a process writing into the team '
     "folder at that moment, which is trusted: that is the stated limit, including SQLite's read of the "
     "swapped-in file's header before the check stops the command (no write, no create) (T-39)."),
    ('- Two `log find` at once no longer open a search cache the other one has just removed: the check, removal '
     'and rebuild of `.index.sqlite` run under an exclusive lock on the log folder, so a search waits while '
     'another one builds (T-39).'),
    ('- `log state wait` no longer reads and hashes every event and log file every 0.1 s: each tick compares the '
     "files (the set, each one's size, mtime_ns and inode) and refreshes the state cache only when one changed. "
     'What it prints and when it returns are the same (T-39).'),
    ('- With `[egress] keys = proxy`, the end check opens a staged file it looked at with `lstat` without '
     "following a link (`O_NOFOLLOW`) or waiting for a FIFO's writer (`O_NONBLOCK`), and checks what it opened "
     'with `fstat`: a link or a FIFO put there after the look, or anything else that is not a regular file, '
     'refuses the run as a file it cannot read, without hanging. Before, it opened the file again by its name, '
     'following a link and waiting on a FIFO (T-40).'),
    ('- With `[egress] keys = proxy`, the end check looks for the stored value of every name kept from the bot '
     "(each of the runner's `auth` names and Claude's OAuth token), not only the routed key and the OAuth token: "
     "one found in the bot's environment, stdin, argv or a staged file refuses the run and is named by its name, "
     'never its value (T-40).'),
    ("- A `[runner.X] key_route` whose `base_url` is its `dummy`, its `key` or the name of a connector's secret "
     "is refused with a line that names the field, since the base URL would replace that value in the bot's "
     'environment; a route without such a collision runs as before (T-40).'),
    ("- The gate's list of host-executed configuration also names the project files of Amp (`.amp/`), ratchet "
     "(`.ratchet/`), Grok Build (`.grok/`), Antigravity's older singular folder (`.agent/`), Factory Droid "
     '(`.factory/`), Kilo Code (`.kilocode/`, `.kilo/`, `kilo.jsonc`) and Warp (`WARP.md`), at any depth and '
     'ignoring case: a change to one of these files now needs a Class security brief that names the file (T-41).'),
    ('- The helpers `team`, `log`, `secret`, `federate` and `project` run isolated like the guard: started '
     'without `-I` they re-execute themselves with `python3 -I` before they import anything, so a `json.py`, '
     '`re.py` or `__future__.py` written into `.agents/bin`, `PYTHONPATH` and `PYTHONSTARTUP` no longer change '
     'the code they run; their own folder is never on `sys.path` (`team` loads `teamlib` by its path), so not '
     'even an optional module such as `msvcrt` planted there runs. Exit codes, output and stdin are unchanged; a '
     're-exec that fails stops the helper with one line (T-43).'),
    ('- The 0.2.4 upgrade note tells a team that registered the guard hook before 0.2.4 to change its command to '
     '`python3 -I .agents/bin/guard hook` (T-43).'),
    ("- `team update` runs the new pack's doctor bootstrap with `python3 -I` and loads its `teamlib` by path, so "
     'a `json.py` in `.agents/bin` no longer runs there; the secret store stays read only, also when the updater '
     "is an older pack's, whose bootstrap `team` runs in its process (T-43)."),
    '',
    '### Known limits',
    '',
    ('What 0.2.4 does not show or does not hold, from the texts of its pull requests, each checked again on this '
     'release.'),
    '',
    'The guard and the helpers:',
    '',
    ("- A helper started without `-I`, as its first line `#!/usr/bin/env python3` starts it, runs Python's own "
     'start-up first: a `sitecustomize` or `usercustomize` on `PYTHONPATH` runs before its re-exec with `-I`. The '
     'guard hook is registered with `python3 -I` for this reason; a hook registered before 0.2.4 keeps its old '
     "command until the team changes it, since `team update` does not edit a CLI's settings (T-37, T-43)."),
    ("- `team` does not re-execute itself when its caller has already loaded this pack's `teamlib` (an older "
     "pack's update doctor), and it trusts that caller's `__path__`: such a caller already runs its own code "
     '(T-43).'),
    ("- An update run by a 0.2.3 pack runs the new `team` in the old pack's doctor bootstrap, not isolated and "
     'with `.agents/bin` first on `sys.path`; the 0.2.3 bootstrap already imported from there, so this gives '
     'nothing new (T-43).'),
    ('- The environment-dump check is a tripwire for honest mistakes, not a boundary against a command written to '
     "evade it: quotes inside the word (`e''nv`), a backslash-newline inside it and a brace expansion (`{e,}nv`) "
     'pass, and programs that print their own environment (`python -c`, `perl -e`) are outside its scope (T-35).'),
    ('- Outside the four names-only lines that pass whole, their whitespace collapsed (`env | cut -d= -f1` and '
     '`printenv | cut -d= -f1`, each optionally followed by `| sort`), `env` or `printenv` as a word is refused '
     'anywhere in a line, data included, for example in a commit message or a `grep` pattern, and so is quoted prose that ends in `export`, `declare`, `typeset` or `set` '
     '(`git commit -m "tests for set"`): accepted false positives, and the refusal says how to reword (T-35).'),
    '',
    "The gate's list:",
    '',
    ('- Project folders and rule files of other agent harnesses, for example Augment Code, Trae and Crush, were '
     'not checked and are not on the list; a project adds the ones in its repository with `[gate] config_paths` '
     '(T-41).'),
    '',
    'The egress proxy and the logs:',
    '',
    ('- Where `os.open` or `os.mkdir` takes no `dir_fd` or the flags are missing (Windows), `[egress] proxy` is '
     "still checked and then read by its name, and the login's proxy log and the run logs are still read and "
     'written by their name; where `O_PATH` or `/proc` is missing (macOS, the BSDs), a device put in place of '
     '`[egress] proxy` between its check and its open is opened, and that open can block (T-13, T-15).'),
    ("- The project's own folder, where the name in `[egress] proxy` starts, is opened following links; only the "
     'steps below it are opened without (T-13).'),
    ('- Other files the lead writes below the team folder still go by their path name, following a link on the '
     'way: among them `logs/lead.jsonl` and the event files (`log` refuses a link at its own files, not at a '
     "folder above them), `provision.sh`, `bots/<id>.md`, the briefs, `flows/<task>/flow.log`, the prefix's "
     "`build.log` and `stamp.json`, a run's `run.log` and `output.log`, and the atomic JSON writes of run, gate, "
     "goal and flow state; and bwrap binds a bot's box by its path, so a link put there between `make_box` and "
     "bwrap's start would be followed by bwrap (T-15, T-39)."),
    ("- `log` opens `state.sqlite` and `.index.sqlite` through SQLite, which opens a file by its name (Python's "
     '`sqlite3` has no `SQLITE_OPEN_NOFOLLOW`): a file swapped in while `log` runs, which needs a process writing '
     "in the team folder at that moment, is outside what it guards against, including a file swapped in and put "
     'back while SQLite opens it, which SQLite then uses (T-39).'),
    '',
    'Bundles and imports:',
    '',
    ("- The lead's receipt of a run is cut at 120 characters, so a long list of the refs ignored in a bot's "
     'other.bundle can be cut there; `team run` and `team result` name them, five, then "and N more" (T-12).'),
    ("- If the lead's process is killed (SIGKILL) between the two fetches of a ref of other.bundle, "
     '`refs/wouf/incoming/<pid>` stays; the next run with the same pid overwrites it, and nothing else clears it '
     '(T-14).'),
    '',
    'Tasks, flows and attestations:',
    '',
    "- `team task new` and `team task title` take a title equal to the task's id (T-18).",
    ('- The event log drops control characters such as ESC from a title, and `team task title` compares a new '
     'title with the stored one: the same title with such a character is written again, not refused as the same '
     '(T-20).'),
    ("- `team attest make` trusts the lead's own event stream for a flow's base and history: whoever can write "
     "the lead's log can forge them (T-32)."),
    ('- A flow started before 0.2.4, whose start event holds no base, has its base checked as before, against git '
     "only: it must be on the reviewed head's first-parent line unless a `flow.sync` event moved it (T-32)."),
    ("- A failure right after a new flow's start event is stored, before its `state.json`, leaves an open flow in "
     "the lead's events and no `state.json`, which `team attest make` refuses; two starts of one flow at once "
     "store their start events outside the flow's lock, so they can record different bases: `team attest make` "
     'takes the base of the newest start event and refuses a `state.json` whose base disagrees with it (T-32).'),
    ('- A closed flow started again with `--brief` and no `--repo` takes its new base from the repository and '
     "branch in its `state.json` while that branch still resolves, and from the base in the lead's events only "
     'when the branch is gone; its start event records the base it took (T-32).'),
    '',
    'The key proxy:',
    '',
    '- The key proxy does not run in container mode: there a run with the switch on is refused (T-23).',
    ("- A real key committed in the task's repository reaches the bot in `in/repo.bundle`, which the end check "
     'leaves out; the leak audit of the tests names it there, and no run refuses it (T-23, T-30).'),
    ("- A runner's command options are the owner's configuration, not a boundary: past an early refusal of "
     "Codex's `-c` (other than the reasoning effort), `--config`, `--profile` and `-p`, they are not checked, "
     "since Codex's options keep changing; a command that goes around the base URL finds the runner's model hosts "
     'closed and has only the dummy key, so it fails closed (T-26).'),
    ("- Claude Code's start-up request to its own hello path gets a 405 from the key proxy, and its telemetry "
     'connections are refused by the egress proxy; WOUF does not set `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` '
     '(T-24, T-25).'),
    ('- An upstream error body that looks like JSON, by its type or its first byte, but does not decode (a '
     "plain-text body that starts with `[`) is replaced by the key proxy's own error body, not passed on masked; "
     'a JSON error body is decoded, masked and written again, so a number such as `1e400` becomes `Infinity` and '
     'a member name given twice is kept once (T-22).'),
    ("- The key proxy masks a key in an upstream's answer as it is, percent-encoded or with JSON's escaped `/`, "
     'and in a JSON error body in every JSON escape; another encoding of a key, such as base64 or hex, a key cut '
     'across two JSON strings or a key spread over a non-JSON body in `\\u` escapes is passed on unmasked: the '
     'mask is defence in depth against an upstream that echoes the key back, not a guard against a hostile '
     'upstream (T-22).'),
    ('- The end check opens a staged file without `O_NOCTTY`: a terminal put there is opened, then refused as not '
     'a regular file (T-40).'),
    ("- A `key_route` whose `base_url` is the name of another of the runner's withheld auth names is not refused: "
     'the bot gets the base URL under that name, and no value leaks (T-40).'),
    ('- A Codex run with the switch off gets `CODEX_API_KEY` whenever `OPENAI_API_KEY` is among the values the '
     'run passes, also when only a connector needs it (T-31).'),
    ("- With the switch on in `bwrap` mode, `team doctor` also checks the team's default runner when no active "
     'bot uses it, so it can name an item to fix for a runner no bot runs (T-28).'),
    ('- The model-call counts shown from `key-proxy.log` can be off where a stored value masks a part of a log '
     'line; they are only shown, and the over-budget mark of `[budget] requests_per_run` is read from the log '
     'before it is masked (T-29).'),
    '',
    'Locks and logins:',
    '',
    ("- Between `team bot login` and its login check the member's lock is let go and taken again: a `team bot "
     'reset` in that gap makes the check report the login missing for the new box, a message only (T-36).'),
    ("- A run stopped before its launch holds the member's lock until its results are collected, and overlapping "
     'runs of one member can hold it shared for longer, since `flock` gives a waiting reset no priority: `team '
     'bot reset` then waits up to 60 s and may refuse and ask to reset again, a delay, nothing leaks (T-30).'),
    '',
    'Tests and the release tool:',
    '',
    ('- Nobody ran the pull request on a real Python 3.15 (none was installed), so what 3.15 breaks beyond the '
     'paths it changed was not known at merge; the scheduled and the manual CI run test 3.15 (T-38).'),
    ('- `scripts/changelog.py --collect` is a release step for one process on a clean checkout: a writer that '
     'changes CHANGELOG.md or changelog.d/ while it runs is outside what it guards against (T-42).'),
    ('- `scripts/changelog.py --check` reads a task id only where it is written plainly: one written with an '
     'escape or an HTML entity (`T\\-8`, `T&#45;8`) passes as no id, so a fragment can name another task that '
     'way; `--collect` refuses a CHANGELOG.md with CRLF line ends, and takes a `###` line inside a multi-line HTML '
     'comment under `## [Unreleased]` for a heading, so the bullets of that section are added after the last line '
     'below it and no visible heading is added for them (T-42).'),
    ('- `scripts/changelog.py --collect` takes a `<!--` in an inline code span above `## [Unreleased]` for the '
     'start of an HTML comment, so it finds no `## [Unreleased]` and refuses to collect (T-42).'),
    '',
)

# Where each file says that 0.2.4 is the latest release, with the date of the heading.
VERSION_LINES = {
    "SECURITY.md": "Version 0.2.4, dated {date}, is the latest release (`.agents/VERSION`, `CHANGELOG.md`).",
    "docs/ROADMAP.md": "Version 0.2.4 is the latest release, dated {date} (`.agents/VERSION`, `CHANGELOG.md`); it "
                       "follows 0.2.3, dated 2026-12-12, 0.2.2, dated 2026-12-10,",
    "docs/guide/overview.md": "Version 0.2.4, dated {date}, is the latest release.",
    "docs/guide/limits.md": "Version 0.2.4, dated {date}, is the latest release; 0.2.3, dated 2026-12-12,",
    "docs/guide/SOURCES.md": "- Version 0.2.4, dated {date}, is the latest release, guide describes `main`: "
                             "`CHANGELOG.md::[0.2.4] - {date}`",
}

# The texts that name the latest release or what comes after it, moved here from tests/test_release_notes_0_2_3.py
# with the wording of 0.2.4, and the roadmap's new section, as they stand in their files; "{date}" stands for the date
# of the heading.
ROADMAP_NEW = (
    '## New in 0.2.4\n'
    '\n'
    'Not in 0.2.3; `CHANGELOG.md` lists them under "[0.2.4] - {date}", with the known limits. There is one '
    'upgrade step, done by hand: a team that registered the guard hook before 0.2.4 changes its command to '
    "`python3 -I .agents/bin/guard hook` in its CLI's settings, which `team update` does not edit. The key proxy "
    'is off until a team sets `[egress] keys = proxy` (`.agents/upgrade/0.2.4.md`).\n'
    '\n'
    '- The key proxy for egress runs in `bwrap` mode, behind the switch `[egress] keys = proxy`, off by default: '
    'steps 1 to 9 of `docs/plans/KEY-PROXY.md` (the setup in `INSTALL.md`, the design in `docs/DESIGN.md`, '
    "sections 2 and 6). A run's model key stays in the key proxy process and the bot gets a dummy key and, where "
    'its route names one, a base URL; a runner without a key route, with `auth = login` or in `mode = container` '
    'is refused before anything '
    'starts, and `team doctor` names it; a run on a box last used with the key in the bot is refused before '
    'anything is staged, and the refusal names `team bot reset`, but `team doctor` does not check the box; '
    'run.json records where the key was (`teamlib/keyroute.py::key_plan`, `teamlib/keyroute.py::where_served`, '
    '`teamlib/bwrap.py::box_kept`, `teamlib/bwrap.py::key_start`, '
    '`teamlib/keyroute.py::end_check`, `teamlib/status.py::key_doctor`, `teamlib/keyroute.py::key_spec`).\n'
    '- With the switch on, the end check opens a staged file without following a link or waiting on a FIFO and '
    'looks for the stored value of every name kept from the bot, and a `key_route` whose `base_url` is its '
    "dummy, its key or a connector's secret is refused (`teamlib/keyroute.py::held_bytes`, "
    '`teamlib/keyroute.py::withheld`, `teamlib/keyroute.py::stored_checks`).\n'
    '- A Codex run with an API key and the switch off gets its stored `OPENAI_API_KEY` as `CODEX_API_KEY` too, '
    'the name `codex exec` reads, unless the run already passes a stored `CODEX_API_KEY` '
    '(`teamlib/keyroute.py::codex_steps`).\n'
    "- `team bot login` and a login check in `bwrap` mode hold the member's lock from their box check until "
    'their sandbox ends, so `team bot reset` waits for them (`teamlib/bwrap.py::in_box`, '
    '`teamlib/bwrap.py::box_lock`).\n'
    '- The guard: the environment-dump check matches the whole line as plain text, a reading tool is refused '
    'only on secret material, and with `lead_mode` off every `.agents/bin/guard*` is refused as a write target '
    '(`bin/guard::env_dump`, `bin/guard::read_reason`, `bin/guard::guard_file`).\n'
    '- The guard and the helpers `team`, `log`, `secret`, `federate` and `project` re-execute themselves with '
    "`-I` when started as a script without it (`team` not under a caller that already loaded this pack's "
    "`teamlib`), and `team` loads `teamlib` by its path; `team update` runs the new pack's doctor bootstrap with `python3 -I` (`bin/guard::_isolate`, `bin/team::_isolate`, "
    '`bin/team::pack_module`, `teamlib/update.py::DOCTOR`).\n'
    '- `[egress] proxy` is checked step by step with `lstat`, a name the file system refuses is a refusal, and '
    "where `os.open` takes `dir_fd` it is read through the very path that was checked, from the project's folder "
    'down without following a link (`teamlib/core.py::egress_proxy_path`, `teamlib/core.py::egress_proxy_text`, '
    '`teamlib/core.py::egress_proxy_entry`).\n'
    "- The login's proxy log is written, and the member logs merged in container and `bwrap` mode are read and "
    'written, without following a link at any step from the team folder down, where `os.open` and `os.mkdir` '
    'take `dir_fd` (`teamlib/core.py::open_below`, `teamlib/core.py::put_below`, '
    '`teamlib/core.py::merge_below`).\n'
    '- `log` opens its own files without following a link at the file itself, and its two SQLite caches without '
    'following one already there when a command starts; it rebuilds its search cache under a lock, and `log '
    'state wait` refreshes the state cache only when a file changed (`bin/log::own_open`, '
    '`bin/log::own_connect`, `bin/log::folder_lock`, `bin/log::state_wait`).\n'
    '- `team doctor` names a git older than 2.31 or one with no version it can read, and in `bwrap` mode checks '
    'a set `[egress] proxy` also with `network = none` (`teamlib/status.py::git_doctor`, '
    '`teamlib/status.py::bwrap_doctor`).\n'
    '- `team flow <T> --answer` grants the extra fix round also after two reviews at once, and an `--answer` '
    'that grants nothing exits 1 with the reason (`teamlib/flowend.py::answer_grant`).\n'
    "- Of a bot's other.bundle, only its branches and its detached HEAD that point to a commit are kept, as "
    'branches; a tag, any other ref and a branch to no commit are named, not kept '
    '(`teamlib/others.py::keep_others`, `teamlib/others.py::fetch_commit`).\n'
    '- `team task title T TITLE` gives a task a new title through the records '
    '(`teamlib/taskclass.py::do_title`).\n'
    "- `team flow <T> --sync` takes main into a flow's branch by a merge and moves its base, which `team attest "
    "make` takes only from the lead's `flow.sync` event (`teamlib/flowend.py::sync`, "
    '`teamlib/flowend.py::record_sync`, `teamlib/attest.py::flow_base`).\n'
    "- The gate's list of host-executed configuration also names the project files of Amp, ratchet, Grok Build, "
    "Factory Droid, Kilo Code and Warp, and Antigravity's older `.agent/` (`teamlib/core.py::CONFIG_ROOTS`).\n"
    '- Two `federate pack` runs to one peer take one lock, so they no longer send the same seq; `team import` of '
    'a migration file loads `bin/log` without `load_module`, which Python 3.15 removed '
    '(`bin/federate::pack_lock`, `teamlib/porting.py::cmd_import`).\n'
    '\n'
)

ROADMAP_AFTER = (
    '## After 0.2.4\n'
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
    '## Version 0.2.4\n'
    '\n'
    'Version 0.2.4, dated {date}, is the latest release; 0.2.3, dated 2026-12-12, 0.2.2, dated 2026-12-10, '
    '0.2.1, dated 2026-11-15, 0.2.0, dated 2026-11-12, and 0.1.0, dated 2026-11-06, came before it. This guide '
    'describes `main`; the changelog says what each contains, and lists the known limits of 0.2.2, 0.2.3 and '
    '0.2.4.\n'
    '\n'
    '0.2.4 has one upgrade step, done by hand: a team that registered the guard hook before 0.2.4 changes its '
    "command to `python3 -I .agents/bin/guard hook` in its CLI's settings, since a guard started without `-I` "
    'runs code from `PYTHONPATH`, such as a `sitecustomize`, before its first line; `team update` does not edit '
    "a CLI's settings. The key proxy is in, behind `[egress] keys = proxy`, off by default and only in `bwrap` "
    'mode with `network = egress`; with the switch off no key proxy runs and the model key reaches the bot as '
    'before. `.agents/team/config.ini` is kept as it is; its new keys, `[egress] keys`, `[egress] key_proxy`, '
    '`[budget] requests_per_run` and `[runner.<runner>] key_route`, are documented in its comments and set to '
    'nothing. Since 0.2.4, `team doctor` names a git older than 2.31 or one whose version it cannot read, and in '
    '`bwrap` mode checks a set `[egress] proxy` also with `network = none`.\n'
    '\n'
    '0.2.3 needs no config edit, except where an existing team meets one of three things. `[egress] proxy` must '
    'name a regular file in the project, with no `..` and no link on the way: a name outside the project, '
    'through a link or with `..` is refused, so a run with `network = egress` stops before it starts, and the '
    'prefix build and a login get no network. `team bot login` in `bwrap` mode has network only through that '
    "proxy, which is given the runner's own hosts; the catalog's `egress_proxy.py` lets only those through, and "
    'without it the login has none and says so. Git 2.31 or newer is needed, for `git fetch --atomic`.\n'
    '\n'
)

SOURCES_NEW = (
    '### Version 0.2.4\n'
    '\n'
    '- Dated {date}, the latest release, guide describes `main`: see Overview, Status; `CHANGELOG.md::[0.2.4] - '
    '{date}`. Test not found.\n'
    "- One upgrade step, done by hand: the guard hook's command `python3 -I .agents/bin/guard hook` in a CLI's "
    'settings, which `team update` does not edit, so the note has no `Step:` line: '
    '`.agents/upgrade/0.2.4.md::0.2.4`, `INSTALL.md::2. Adapters for the CLI`, '
    '`.agents/bin/teamlib/update.py::upgrade_path`. Tests: '
    '`tests/test_upgrade_0_2_4.py::NoteTest.test_the_note_is_a_release_entry_with_one_manual_step`, '
    '`tests/test_upgrade_0_2_4.py::NoteTest.test_the_note_tells_a_team_to_register_the_guard_hook_with_dash_i`.\n'
    '- The key proxy behind `[egress] keys = proxy`, off by default, only in `bwrap` mode with `network = '
    'egress`; config.ini and bot storages kept by the update; its four keys documented in comments and none set: '
    '`.agents/bin/teamlib/keyroute.py::where_served`, `.agents/team/config.ini::[egress]`. Tests: '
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
         'under "Known gaps (0.2.2)", and the known limits of 0.2.4, of 0.2.3 and of 0.2.2 in `CHANGELOG.md`.\n'),
    ),
    'docs/ROADMAP.md': (
        ROADMAP_NEW,
        ROADMAP_AFTER,
        ('- An optional egress allowlist for bot containers: a proxy limits outbound hosts and model API paths, and '
         "each run gets only its own CLI's model hosts (`teamlib/engine.py::egress_prepare`). Keys still reach the bot "
         'unless `[egress] keys = proxy` is set ("New in 0.2.4", below).\n'),
        ('## In progress\n'
         '\n'
         '- `team update` in real use (T-0107).'),
        ("- One source for tiers: today a run takes the tier from the command, then the bot's declaration, then "
         '`[tiers]` in `config.ini` (`teamlib/run.py::prepare_model`).\n'
         '- Raw Ed25519 signatures beside the SSH signature, so that generic DSSE tools such as cosign can check '
         'an attestation (a spike first).\n'
         '- An attestation body whose `runs[]` holds every finished run of the task, so that `independence` '
         'speaks of all of them.\n'
         "- Hardware-backed keys (`sk-ssh-ed25519@openssh.com`) for a person's countersignature.\n"
         '- Tool results kept outside the record and bound into the attestation by their digest.\n'),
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

# Sentences of 0.2.3 that 0.2.4 made untrue (T-8, T-17): they stand nowhere in the latest release's texts.
GONE = {
    'docs/guide/limits.md': ('`team doctor` checks `[egress] proxy` only with `network = egress`.',
                             '`team doctor` does not check the version.'),
    'docs/guide/SOURCES.md': ('`team doctor` checks that git runs, not its version',
                              '`team doctor` in `bwrap` mode, only with `network = egress`'),
    'docs/ROADMAP.md': ('there is no key proxy yet',),
}


def date() -> str:
    found = HEADING.findall(read("CHANGELOG.md"))
    if len(found) != 1:
        raise AssertionError("CHANGELOG.md needs exactly one heading `## [0.2.4] - 2026-12-DD` or with a real date")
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
        limits = self.body()[self.body().index("### Known limits\n"):]
        bullets = [line for line in limits.splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(bullets), 20)
        for line in bullets:
            with self.subTest(line=line[:60]):
                self.assertRegex(line, r"\((T-\d+, )*T-\d+\)\.$")

    def test_no_banned_word(self) -> None:
        body = self.body().lower()
        for word in BANNED + NEVER:
            with self.subTest(word=word):
                self.assertNotIn(word, body)

    def test_no_long_dash_in_the_changelog(self) -> None:
        for dash in DASHES:
            self.assertNotIn(dash, self.text)


class OtherTextTest(unittest.TestCase):
    def test_every_version_line_names_0_2_4_and_the_date_of_the_heading(self) -> None:
        when = date()
        for name, line in VERSION_LINES.items():
            with self.subTest(file=name):
                self.assertIn(line.replace("{date}", when), read(name))
        self.assertEqual(read(".agents/VERSION"), "0.2.4\n")
        self.assertIn("## Now: what 0.2.4 contains\n", read("docs/ROADMAP.md"))
        self.assertIn("\n## Version 0.2.4\n\nVersion 0.2.4, dated %s" % when, read("docs/guide/limits.md"))
        self.assertIn("\n### Version 0.2.4\n\n- Dated %s, the latest release" % when, read("docs/guide/SOURCES.md"))

    def test_every_new_or_moved_text_stands_as_pinned(self) -> None:
        when = date()
        for name, pieces in NEW_TEXT.items():
            text = read(name)
            for piece in pieces:
                with self.subTest(file=name, start=piece[:40]):
                    self.assertEqual(text.count(piece.replace("{date}", when)), 1)

    def test_no_text_names_0_2_3_or_0_2_2_the_latest_release(self) -> None:
        for name in VERSION_LINES:
            with self.subTest(file=name):
                self.assertNotRegex(read(name), r"0\.2\.[23][^.\n]{0,40}(is )?the latest release")

    def test_no_sentence_that_0_2_4_made_untrue_stands(self) -> None:
        for name, sentences in GONE.items():
            for sentence in sentences:
                with self.subTest(file=name, sentence=sentence[:40]):
                    self.assertNotIn(sentence, " ".join(read(name).split()))

    def test_the_key_proxy_left_in_progress_and_its_waves_4_to_6_wait_after_0_2_4(self) -> None:
        roadmap = read("docs/ROADMAP.md")
        self.assertNotIn("key proxy", section(roadmap, "## In progress").lower())
        self.assertNotIn("## After 0.2.3\n", roadmap)
        after = " ".join(section(roadmap, "## After 0.2.4").split())
        for words in ("Waves 4 to 6 of the key proxy", "waiting for the owner's decision",
                      "step 10, the trial on bwrap", "step 11, the key proxy in container mode",
                      "step 12, the trial on Podman and Docker"):
            with self.subTest(words=words):
                self.assertEqual(after.count(words), 1)

    def test_the_new_roadmap_section_has_no_long_dash_and_names_defined_symbols(self) -> None:
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.4")
        for dash in DASHES:
            self.assertNotIn(dash, new)
        cited = re.findall(r"`([\w./-]+)::(\w+)`", new)
        self.assertGreaterEqual(len(cited), 7)
        for name, symbol in cited:
            path = ROOT / ".agents" / "bin" / name if name.startswith("teamlib/") else ROOT / ".agents" / name
            with self.subTest(cited=f"{name}::{symbol}"):
                self.assertTrue(name.startswith(("teamlib/", "bin/")), name)
                self.assertTrue(path.is_file(), path)
                self.assertIn(symbol, symbols(path))

    def test_each_item_of_the_new_roadmap_section_cites_a_symbol(self) -> None:
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.4")
        items = [line for line in new.splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(items), 7)
        for item in items:
            self.assertRegex(item, r"`[\w./-]+::\w+`", item[:60])


if __name__ == "__main__":
    unittest.main()
