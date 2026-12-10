"""The release notes of 0.2.2 (REL022 T-S, DECISIONS.md 31): the body of the changelog section is pinned byte for byte,
and so is every other new text of the package, so that no sentence changes without this file changing with it.
What the text claims is the reviewer's judgement, as for the README (DECISIONS.md 29); what code can check is checked
here: Unreleased is empty, nothing from 0.2.1 down changed, every package has its entry, the old name stands only
beside the new one, "two-person" only in the changelog and negated, no long dash, every `file::symbol` of the
roadmap's new section is defined, and every version line names the release and the date of the changelog heading.
The heading may say `2026-12-DD` or a real date, so that the date is set without a change to this test."""

from __future__ import annotations

import ast
import hashlib
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_readme_claims import BANNED, DASHES, NEVER  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CHANGELOG = ROOT / "CHANGELOG.md"
ROADMAP = ROOT / "docs" / "ROADMAP.md"
HEADING = re.compile(r"^## \[0\.2\.2\] - (2026-12-DD|\d{4}-\d{2}-\d{2})\n", re.M)
OLD = "## [0.2.1] - 2026-11-15\n"
# sha256 of CHANGELOG.md from its line `## [0.2.1] - 2026-11-15` to the end, as at 244aa29, the base of the series.
OLD_SHA256 = "30afcc5c6a724a7ffe996a34fc6601269f07b5ffcbfd97779d2f38f074e3b5d6"
PACKAGES = "ABCDEFGHIJKLMNOPQRS"
# The files this package writes, with the part of each that is its own (None: the whole file).
WRITTEN = {"CHANGELOG.md": "above 0.2.1", "SECURITY.md": None, "docs/RECEIPTS.md": "## Checking without WOUF",
           "docs/guide/first-ten-minutes.md": None, "docs/FEDERATION.md": None, "docs/ROADMAP.md": None,
           "docs/DESIGN.md": None, "docs/guide/overview.md": None, "docs/guide/limits.md": None,
           "docs/guide/SOURCES.md": None, "site/docs.html": None, "site/changelog.html": "above 0.2.1"}

# The body of the section `## [0.2.2] - DATE`, after its heading line and up to `## [0.2.1]`, line by line. A long
# line is a string split at blanks; "{date}" stands for the date of the heading.
BODY = (
    '',
    ('The fourth release; it follows 0.2.1 and has no upgrade step (`.agents/upgrade/0.2.2.md`). '
     '`.agents/team/config.ini` is kept as it is, and the upgrade never touches bot storages, logins '
     'or keys; attestations stored by 0.2.1 keep their bytes and keep verifying without a re-sign. '
     'The signed record of a landed change is now called a landing attestation (up to 0.2.1 a "change '
     'receipt") and its commands are `team attest ...`; the old names stay as aliases. The main '
     'changes need no config edit: the gate refuses a change to host-executed configuration unless a '
     'Class security brief names the file, the gate and the flow fail closed, `team attest make` '
     'stores a DSSE envelope with the body `wouf.receipt.v2`, and `team attest verify` reads signers '
     'lines by one strict rule, accepts an attestation by its signed tree and prints other lines (see '
     'Changed). One edit is needed before a 0.2.2 attestation verifies with an existing signers file: '
     'the team\'s line needs `namespaces="wouf-receipt-v1,wouf-receipt-v2"`. The one key new here is '
     'optional and does nothing until you set it: `[gate] config_paths`.'),
    '',
    '### Added',
    '',
    ('- `team attest make|resign|export|need|verify` is the documented name of `team receipt ...` and '
     '`team verify`; the old names stay as aliases on the same handler, and printed text says '
     '"attestation" (REL022 T-A).'),
    ('- Each bot run records the kind of its sandbox (`box`), and `team merge yes` records who held '
     'merge authority for a proposed head as a `merge.authorized` event (REL022 T-C).'),
    ('- The DSSE core: the in-toto Statement of an attestation body, the pre-authentication encoding '
     '(PAE) and a strict envelope parser (REL022 T-G).'),
    ("- The attestation body `wouf.receipt.v2`: base tree, the gate's sandbox, limits and changed "
     "configuration paths, each run's box and whether it could commit, the lead's recorded merge "
     'authority and an independence summary; v1 stays frozen (REL022 T-K).'),
    ("- `team attest make` stores a `wouf.receipt.v2` body in a DSSE envelope signed with the team's "
     'SSH key under the namespace `wouf-receipt-v2`, and `team attest verify` checks it; attestations '
     'stored by 0.2.1 keep their form and keep verifying (REL022 T-L).'),
    ('- `team attest verify` checks a squash landing on the landed commit alone and, where the landed '
     'commit is absent, accepts an attestation by its signed tree: `verified-tree`, exit 0 only for a '
     'commit named by id (`--commit <full id>` or an id target) together with `--key SHA256:...` '
     "naming the signer's key; a match on HEAD alone is `partial`, exit 3. It names commits by object "
     'id only, reads a hex target as an id and never as a file, and never fetches a missing object '
     '(REL022 T-J).'),
    ("- `team attest countersign` (alias `team receipt countersign`) lets the holder of a person's "
     'Ed25519 key add a second signature, made outside WOUF under the namespace '
     '`wouf-receipt-v2-human`, to a stored DSSE attestation; `--payload` prints the bytes to sign. '
     'The new event kind is `receipt.countersigned` (REL022 T-M).'),
    ("- `team attest verify --human-signers FILE [--human-revoked FILE]` checks a person's "
     "countersignature against the signers file of whoever verifies and prints each key's fingerprint "
     'and name; without the option one note line says that a countersignature is present (REL022 T-N).'),
    ('- `docs/RECEIPTS.md`, "Checking without WOUF": a recipe with `jq`, `base64`, `printf` and '
     '`ssh-keygen` alone, no WOUF code, that checks a 0.2.2 attestation for a key fingerprint and a '
     "team name you give, and a person's countersignature against your own signers file. "
     '`tests/test_dsse_outside.py` runs it as written, and the CI job `interop` runs that test on '
     'every pull request, where a skip fails the job (REL022 T-O).'),
    ('- `team demo` shows the signed attestation verifying by tree in a copy with fresh history '
     '(`--commit` and `--key`) and refused there after one changed byte (REL022 T-P).'),
    ('- `[gate] config_paths`: more host-executed configuration of your project, as globs, added to '
     'the built-in list; no value takes a path away (REL022 T-B).'),
    ('- `docs/DESIGN.md`, "Known gaps (0.2.2)", and `docs/ROADMAP.md`, "New in 0.2.2", say what this '
     'release holds and what it does not (REL022 T-S).'),
    '',
    '### Changed',
    '',
    'The gate and the flow:',
    '',
    ('- `team gate` refuses a change to host-executed configuration before anything runs, unless the '
     'brief is Class security and its Paths names that file exactly (no wildcard): agent, editor, '
     'hook and CI files, `.agents/`, the file `[flow] gate` runs and `[gate] config_paths`; the '
     'built-in list is in the comment of `[gate] config_paths` in `.agents/team/config.ini`. '
     '`gate.json` records `config_paths` and `config_denied` (REL022 T-B).'),
    ('- In a flow, the gate allows such a file only when the Class the flow started with is '
     'security too, the class that sets its scout and reviews: a `brief.md` edited to `Class: '
     'security` after the start, or an `--answer` that adds a Class line, does not open the gate '
     'on `--retry`. The refusal says to name the paths in a Class: security brief of a new flow '
     '(REL022 series review).'),
    ('- A branch that adds, changes, retargets or deletes a symbolic link (mode 120000) or a '
     "submodule pointer (160000) needs Class security and the link's exact name in Paths: such a link "
     'is itself host-executed configuration under any name. Names are compared as case-insensitive '
     'and normalising file systems fold them (case, Unicode, trailing dots, NTFS streams), and under '
     'every name a link of the project gives them; the team folder counts when it lies in the project '
     '(REL022 T-E).'),
    ('- Every file the `[flow] gate` command names is a protected config path, script or data, '
     'including nested shell words, `cd`, `pushd` and `-C` folders and dotted module names: `gate = '
     'pytest tests/test_x.py` makes that file need Class security and its exact name in Paths. Name '
     'in the gate command only what must not change without two reviews (REL022 T-E).'),
    ('- `team classify` always counts the config roots as security paths; the default `[classify] '
     'security_globs` no longer lists them itself (REL022 T-E).'),
    ('- Fail closed on purpose: a link that sits above itself and is needed twice in one chain, more '
     'than 1024 alias names for one path, a link depth over 40 (a chain of exactly 40 links already '
     'counts as over), more than 256 path components or more than 20000 link places make the path, or '
     'every changed path, a config path. A name that folds onto a link name is read both as link and '
     'as plain folder. A link already in the repository that points to its top or to a folder above '
     'itself makes every change below it a config path (REL022 T-E).'),
    ("- The gate fails closed: a gate that did not run on the flow's head in its declared sandbox is "
     'red, and a sandbox that does not start runs nothing on the host. A config deny, a gate that did '
     'not run, a sandbox that did not start and an engine fault end the flow `blocked` at once, '
     "without a worker rework. `team run` without an engine binary still ends with the launcher's "
     'error line (REL022 T-F).'),
    ('- In container mode `[flow] gate_network` accepts only `none` or `bridge`; anything else is '
     'exit 2. A host-mode gate prints one line on stderr that it runs without a sandbox. A container '
     'gate makes one more engine call, `version`, as its probe (REL022 T-F).'),
    ("- A flow's gate step also keeps the sandbox, the limits, the gate's nonce and the count and "
     'sha256 of the changed configuration paths (REL022 T-K).'),
    '',
    'The signing key:',
    '',
    ("- The signing key is refused inside the project, the team folder or the guard's write roots, "
     '`team run` never stages it, a host bot no longer inherits the SSH agent (`SSH_AUTH_SOCK`, '
     "`SSH_AGENT_PID` and `SSH_ASKPASS` stay with the lead), and signing runs the first `ssh-keygen` on "
     '`PATH` outside the project, the team folder and the write roots, with an environment of its own '
     '(REL022 T-H).'),
    ('- Signing no longer uses your SSH agent or an askpass program: a key with a passphrase that '
     '0.2.1 signed with through the agent fails to sign where `ssh-keygen` has no terminal to ask '
     "on, as in an agent's session, and a prompt not answered within 120 seconds ends the signing. "
     'Use a signing key without a passphrase that only you can read (REL022 T-H).'),
    ('- Once `[federation] signing_key` is set, `team doctor` has one item on the key and fails '
     "(exit 1) when the key lies inside the project, the team folder or the guard's write roots, "
     'is missing or no regular file, has no `.pub` next to it, is not Ed25519, or has any group or '
     'other permission bit. A second computer or a CI job without the key file therefore fails '
     'doctor, and `team update --yes`, which ends with `team doctor`, exits 1 there after applying '
     'the pack (REL022 T-H).'),
    ("- Once `[federation] signing_key` is set, the lead's guard refuses every command line that "
     'names the key file, and every line that holds `ssh-add` or `ssh-keygen ... -Y sign`, also as a '
     'mention (a grep pattern, a commit message); `ls -l`, `stat` and `chmod` on the key are refused '
     "too, so the lead does not check the key's mode itself (REL022 T-I)."),
    '',
    'Making and storing an attestation:',
    '',
    ('- `team attest make` stores a DSSE envelope with a v2 body (was `{receipt, sig}` with a v1 '
     'body). Over a stored v1 file it builds the v1 body, compares and prints `unchanged`; it never '
     'wraps or re-signs a v1 file in the new form. `resign` keeps the stored form (REL022 T-L).'),
    ('- `team attest make --dry-run` prints the v2 body, also beside a stored v1 file, where `make` '
     'itself builds v1 (REL022 T-L).'),
    ('- A signers line needs `namespaces="wouf-receipt-v1,wouf-receipt-v2"`; `team attest make` (its '
     'temporary check file) and `team demo` write it. A line with `wouf-receipt-v1` alone verifies '
     'every 0.2.1 file and no 0.2.2 file (REL022 T-L).'),
    ('- `team attest export SHA --in-toto` prints a DSSE file as it is stored (no new Statement '
     'around it) and checks no signature; for a v1 file the 0.2.1 bytes are unchanged (REL022 T-L).'),
    ('- verify, export, make and resign read a stored file of up to 128 KiB through one reader. For a '
     'malformed v1 file some refusal texts of make, resign and export now come from that reader (for '
     'example `the stored attestation is over 128 KiB` above that size, `over 64 KiB` between the two '
     "caps); verify's lines (`FAIL form: invalid attestation`) are unchanged (REL022 T-L)."),
    ('- In `make`, a stored file and note that differ are refused before a build refusal is reported '
     '(REL022 T-L).'),
    ('- v1 and v2 builds (`team attest make` too) refuse a flow gate step beside a `gate.json` on the '
     "same head that differs in nonce (another or none: a `team gate` run again by hand on the flow's "
     'reviewed head), sandbox, limits or configuration paths (REL022 T-K).'),
    ('- The title of a standing merge authority is `merge authority` alone, or followed by a space or '
     'a colon; `merge authorityX` is refused. `authority` kind `yes` with `by: "unknown"` is refused, '
     'and the builder records kind `unknown` for such an event (REL022 T-K).'),
    ('- Texts of the v1 forms that no test pinned: `(v1 has no price table)` is now `(there is no '
     'price table)`, and a body naming v2 is refused by the v1 forms as `predicate ...` (REL022 T-K).'),
    ("- `team attest resign` on a countersigned file drops every entry but the team's new one and "
     'says so in its output line; a countersignature does not survive a resign (REL022 T-M).'),
    ('- `make` and `resign` accept stored bytes that a `receipt.countersigned` event records as '
     'recorded (`make`: `unchanged`, no event). `bin/log` accepts `receipt.countersigned` with '
     'exactly task, landed, reviewed and sha256, and the alias line of `team help` says six attest '
     'commands (REL022 T-M).'),
    '',
    'Verifying an attestation:',
    '',
    ('- The final line of `team attest verify` says `N bot approval(s) on H` (was `N approval(s) on '
     "H`); a v1 record ends `authority unknown`, and a new attestation's line is the v2 line (`...; "
     "authority (lead's record): ...; writer ...; reviewer ... (configured, not observed); K host-box "
     'run(s)`) (REL022 T-K, T-L).'),
    ('- With the landed commit absent, `team attest verify` accepts an attestation by its signed '
     'tree: exit 0 (`verified-tree`) needs `--key SHA256:...` from a source other than the clone and '
     'a commit named by id (`--commit <full id>` or an id target); without either the result is '
     '`partial`, exit 3, and a match on HEAD alone says `no commit named: pass the id you expect with '
     '--commit <full id>` in its final line. A file, `pr:N`, tag or branch name with the landed '
     'commit absent ends `partial`, exit 3, also when HEAD has the signed tree. In the final line of '
     'a tree match the second word is the full 40-character id (REL022 T-J).'),
    ('- With the landed commit absent, `--commit C` (or a commit target carrying the note) where C '
     'has the signed tree was `refused: subject: commit binding`, exit 1, and is now `partial`, exit '
     '3, or `verified-tree`, exit 0; `pr:N --commit C` with another tree is `refused: subject: tree '
     'binding`, exit 1 (was `partial`, 3), and with an id that is no commit `commit binding`, exit 1 '
     '(was 3). A `--commit` beside `pr:N` must name the landed commit only where that commit is in '
     'the clone; where it is absent, the `--commit` is the candidate (REL022 T-J).'),
    ('- A squash whose reviewed commit is absent is checked on the landed commit and ends `verified`, '
     'exit 0 (was `partial`, 3), and a wrong file count there is refused (exit 1, was 3). `--key` '
     'with another key is refused in every case (exit 1); a given but empty or malformed `--key` is '
     'exit 2. A commit target with a `--commit` naming another commit is refused when the landed '
     'commit is absent (REL022 T-J).'),
    ('- Where the landed commit is present too, for names that are not an ordinary commit id: a '
     'target of 4 to 40 hex characters (7 to 40 before) that names no commit ends `refused: subject: '
     'commit binding`, exit 1 (was `unreadable target`, exit 2, or the file of that name was read; '
     '`./name` reaches such a file); a `--commit` beside a commit or `pr:N` target must name the same '
     "commit (was passed over, exit 0); `--commit ''` is exit 2 (was taken as not given); a repeated "
     '`--commit` is `refused: setup: invalid commit`, exit 2, in every case (was: the last one '
     'counted); a target or `--commit` of 4 to 6 hex characters is an id (a target was a file name '
     'before, `--commit` was exit 2); a branch or tag named like a short id no longer changes which '
     'commit is named; the id of an annotated tag is no commit (was peeled); a short id that two '
     'commits share is exit 2 as `--commit` and `refused: subject: commit binding`, exit 1, as the '
     'target (was 2). Apart from these names, where the landed commit is in the clone the exit codes '
     'without `--key` stay those of 0.2.1 (REL022 T-J).'),
    ('- `team attest verify` never asks a remote: a treeless partial clone that verified with exit 0 '
     "by a silent fetch now ends refused (`refused: reviewed`). Its git calls also drop the caller's "
     '`GIT_COMMON_DIR`, `GIT_CONFIG_PARAMETERS`, `GIT_NAMESPACE` and `GIT_CEILING_DIRECTORIES` '
     '(REL022 T-J).'),
    ('- Signers lines are read by one positive rule in `team attest verify`, `team attest '
     'countersign` and federation: a principals word, at most one options word of `namespaces`, '
     '`valid-after` and `valid-before`, the word `ssh-ed25519`, a whole Ed25519 key, and an optional '
     'comment (`docs/RECEIPTS.md`, "Which lines count"). No longer counted, although 0.2.1 took the '
     'first two: a line with quoted principals, a line with a blank inside an option value '
     '(`namespaces="a, b"`), a line with any other option, a line with a single quote or a backslash '
     'anywhere, also in its comment, a line with a control character other than a tab, and a key word '
     'that is not a whole Ed25519 key. A skipped line gives no message. A file with Windows line ends '
     'counts as before. The federation reader no longer counts `CERT-AUTHORITY` lines in any '
     'spelling. Write one line per key: `<team> namespaces="wouf-receipt-v1,wouf-receipt-v2" '
     'ssh-ed25519 AAAA... comment` (REL022 T-N).'),
    ("- On a DSSE file whose signature fails only because the team's line lacks the v2 namespace, "
     'verify prints one line `note signature: a key the signers file lists for <team> signed this, '
     'but its line does not allow the namespace wouf-receipt-v2: add it to the namespaces of that '
     'line, as in namespaces="wouf-receipt-v1,wouf-receipt-v2"` before `FAIL signature`, exit 1 '
     'unchanged. It is given when exactly one entry is a good v2 signature by a key the file lists '
     "for the team at the body's time, no revocation file is in use, and the line already allows "
     '`wouf-receipt-v1` by that name in its `namespaces` option. It is not given for a line with a '
     'negated principal (`!name`). On an OpenSSH older than 8.7 (not tested here) the note may be '
     'missing, or given without a check of the key\'s validity time. A line with a pattern (`"*-v1"`), '
     'with two `namespaces` options or whose options are not one word gets no note, and a line '
     'restricted on purpose to another namespace (`wouf-a2a`, `wouf-receipt-v2-human`) never gets one '
     '(REL022 T-L, T-N).'),
    ('- With `--human-signers FILE [--human-revoked FILE]`, exit 0 needs at least one '
     "countersignature by a key FILE lists, and every entry but the team's must be one; the final "
     'line then ends `; countersigned by <n> key(s) of your signers file`. Without the option, a '
     'countersigned file gets one more line, `note: countersignature present, no human signers '
     'given`, after `ok signature`: exit code and final line are unchanged, but a script that counts '
     'output lines sees one more (REL022 T-N).'),
    ('- A `--revoked` path that is a link loop is refused (0.2.1 passed it over). A `--revoked` name '
     "the system cannot look up (300 characters and more, or a path over the system's limit) ends "
     '`FAIL signature` and `refused: signature: invalid`, exit 1 (was `team: unexpected OSError` on '
     'stderr, exit 1). A `--human-revoked` that names no file that can be read is a setup error, exit '
     '2, `refused: setup: --human-revoked names no file that can be read`; `--revoked` keeps its '
     "0.2.1 behaviour, and an empty `--revoked ''` is still passed over (REL022 T-L, T-N)."),
    ('- `--h` is no longer a unique short form of `--help` for `team attest verify`, since '
     '`--human-signers` begins the same way (REL022 T-N).'),
    '',
    'The demo, the docs and the site:',
    '',
    ('- `team demo` part 4 prints four result lines (`verified`, `refused: signature: invalid`, '
     '`verified-tree`, `refused: subject: tree binding`); a skipped part 4 ends the run with `PASS '
     '(attestation step skipped)` instead of `PASS`, so a script that checks the last line for `PASS` '
     'alone needs updating. `team demo --json` step 4 gains `verify.fresh` and `verify.other_tree`, '
     'and a tampered copy must now exit exactly 1 (REL022 T-P).'),
    ('- The docs, the guide and the review-merge and setup skills call the signed record of a landed '
     'change a "landing attestation" and name the `team attest ...` commands; `docs/RECEIPTS.md` '
     'keeps its path and lists once which stored names keep "receipt" (REL022 T-D).'),
    ('- The README leads with "verifiable, contained agent work", says what is checked, what is '
     'contained and what is not shown, and every sentence in it up to the attestation section is '
     'owner-approved wording or names the test that backs it (REL022 T-Q).'),
    ('- wouf.dev leads with "verifiable, contained agent work", shows the demo\'s signed and refused '
     "result lines, names its strengths and limits in the README's words, and every page title reads "
     '`WOUF: <page name>`. The guide\'s heading for the review step is now "Fresh review" (anchor '
     '`#method-fresh-review`; the old anchor stays as an alias) (REL022 T-R).'),
    '',
    '### Known limits',
    '',
    ('What 0.2.2 does not show or does not hold, found while it was built. A review by a bot is a '
     'review by a model, not a two-person review, and nothing in this release makes it one.'),
    '',
    'The gate:',
    '',
    ('- A Paths entry with a space, a comma, a non-ASCII character or the word `none` does not grant '
     'a config path. Gate-command words with wildcards are not expanded. Files a tool finds itself '
     '(`make -C`, a pytest conftest) and scripts the gate script calls are not found: list them in '
     '`[gate] config_paths`. A `$VAR/` prefix is dropped, not resolved. Windows short names, hard '
     'links and the content of a submodule are not seen; a base-tree link that leads out of the '
     'repository is not followed; `classify.py` globs stay case-sensitive (REL022 T-E).'),
    ('- Gate command forms not found: an absolute path into the repository, `PYTHONPATH=src python -m '
     'pkg.mod`, a folder word such as `pytest tests/`, `sh d/../x.sh` with `d` a base link. A NUL in '
     'a link blob and a backslash in a link target are read as text. A base tree that already holds '
     'one name twice shows the deletion of its file entry as a plain deletion although the link '
     'stays; such a base can only come from the owner or a Class security brief (REL022 T-E).'),
    ('- Podman passes the engine probe without a daemon, so a later start failure is an ordinary red '
     "(exit 125) with a worker rework. A sandbox fault inside the series' upgrade tests ends with the "
     "launcher's error line and no `gate.json`. With an empty `[flow] gate` and upgrade tests, "
     '`gate.json` says sandbox `none` although they ran boxed. The denied config paths reach the lead '
     'capped at 20 names, without a length cap per name (REL022 T-F).'),
    '',
    'The record and its signature:',
    '',
    ("- `merge.authorized` is the lead's claim, written by `team merge yes`; `bin/log` accepts it "
     "from any actor, so it is never proof (REL022 T-C). Every v2 value is the lead's record: "
     "`authority` is a claim the lead typed, and the decision's text is not read again when the body "
     'is built (REL022 T-K).'),
    ('- `independence` (and `boxed`, and the host-box count of the final line) speak only of the runs '
     "the body lists: outside a flow the newest run of a run id, inside a flow the flow's steps, not "
     'a run by hand under an id a step names. A commit made outside any run is in no run, and a '
     'committing run that failed still counts as a writer. `commits` says a run could commit, not '
     "that it did: it is the flow step's word alone where the run's `run.json` is gone, has no "
     "`branch` key, is a later attempt's, or the step names another bot than the one that ran. A "
     "scout or research run with `commits` true is neither writer nor compared. A writer's `box` is "
     "the flow step's word; only a review step's box is confirmed by its own `run.json`. A flow whose "
     'worker and bugfixer steps are all from before 0.2.2 gives five `unknown` and `writer none`, and '
     'a flow spanning the upgrade can show `may have written <tool>` for an old step (REL022 T-K).'),
    ('- `gate.config_sha256` covers the names as `gate.json` lists them: a name masked there is '
     'hashed as masked. v2 uses SHA-1 commit ids only (REL022 T-K).'),
    ('- Generic DSSE tools such as cosign cannot check the SSH signature; `ssh-keygen -Y verify` over '
     'the PAE can (the recipe in `docs/RECEIPTS.md`) (REL022 T-L).'),
    ('- One byte form covers envelope and payload, not the armor inside `sig`: the same signature '
     'wrapped at another column is another file with another sha256, and it verifies (REL022 T-L).'),
    ("- An entry that does not verify as the team's is carried and not judged: `make` over a note "
     "alone that holds the team's entry plus foreign entries writes those bytes to the store and "
     'records their sha256 as `receipt.signed`. `keyid` is carried the same way, and `export '
     '--in-toto` prints it with the file; no command chooses a key by it or reads its value for a '
     'decision, and it is part of the bytes that file comparisons cover (REL022 T-L).'),
    ('- `change.base_tree` is signed and not compared by verify. verify accepts both stored forms and '
     "does not demand the newer one: the final line tells them apart (`authority (lead's record)` "
     'against `authority unknown`), so a reader who must have v2 checks the line (REL022 T-L).'),
    ('- `export` output passes the secret mask: a file `make` stored prints byte for byte, a '
     'hand-edited file with key-shaped text prints masked; `ok secrets: none found` speaks of the '
     'predicate (REL022 T-L).'),
    '',
    'Verifying:',
    '',
    ('- Where the landed commit is in the clone, exit 0 without `--key` means a key from the signers '
     "file verified, by default the team folder's and else the clone's `receipts/allowed_signers`, as "
     'in 0.2.1: whoever writes their own record into a clone gets `verified` there. Compare the '
     'printed fingerprint or pass `--key`. `--key` pins the key, not its validity window or '
     'revocation; one `--key` per call (REL022 T-J).'),
    ('- A tree match proves equal content only, not the landing, main or the history; the content of '
     '`receipts/` is not covered; objects are read as the clone serves them (no `git fsck`); `git '
     "notes show` may still run programs the clone's config names (REL022 T-J)."),
    ('- In a public clone whose history was rebuilt, only a landing whose tree equals a released tree '
     'verifies, by tree; the others end `partial` without a named commit, or `refused: subject: tree '
     'binding` against another tree (REL022 T-J).'),
    ("- A countersignature is checked at the body's time (`signed_at` or `resigned_at`), as the "
     "team's signature is, because no countersign time is recorded: a key expired today but valid "
     "then is accepted, a key valid only after the body's time is refused, and a backdated "
     'attestation countersigned with an old key verifies unless that key is in `--human-revoked` '
     '(REL022 T-M, T-N).'),
    ('- A key holder signed these bytes; that the holder is a person, read the change or decided '
     'anything is not shown. Absence proves nothing, and the note line without the option names no '
     'key: any key at all makes it appear (REL022 T-N).'),
    ('- Only a plain `ssh-ed25519` key countersigns: no hardware-backed `sk-ssh-ed25519@openssh.com` '
     "key and no certificate, although a person's key is the likeliest key to live on a token (REL022 "
     'T-M, T-N).'),
    ('- "The team\'s own key" is the key that verified as the team on this attestation: another key '
     "the verifier's file lists as a person's counts as a person's, also a rotated-out team key "
     '(REL022 T-M, T-N).'),
    ('- The refusal of a signers file inside the project, the team folder, the repository folder or '
     "the guard's write roots is a tripwire against a mistake, never a condition for exit 0: a hard "
     'link, a file elsewhere that a steered lead wrote, or a clone verified from a folder above it '
     'passes. verify reads no team config, so it does not look at `[guard] write_roots`; '
     "`--human-revoked` has no tripwire. `countersign --signers '~/people'` is checked against "
     '`$HOME/people` but read from a folder literally named `~` where one is in the working directory '
     '(REL022 T-M, T-N).'),
    ("- `--revoked` and `--human-revoked` are separate lists; neither is read for the other's keys. A "
     'missing `--revoked` file is still passed over, a missing `--human-revoked` is a setup error, '
     'and a `--human-revoked` that disappears between the setup check and the signature check is '
     'passed over (REL022 T-N).'),
    ('- With `--human-signers`, a file that carries a foreign entry (junk, another namespace) fails '
     'as a whole, although without the option such an entry is carried and not judged. Only plain '
     'names are tried (letters, digits, `. _ @ + -`, at most 100 characters), so a pattern line such '
     'as `*@example.org` never matches; FILE is at most 64 KiB and 64 names. `names_of` splits the '
     'file at `\\n` while the signature check reads it as text, so a BOM or a lone CR can hide a name, '
     'which fails closed (exit 1) without a hint (REL022 T-N).'),
    ('- The counted signers lines are written again through the secret mask, so an option value that '
     'looks like a token becomes `***`, which ssh-keygen reads as a pattern; key and principal do not '
     'change. The namespace note reads a line by plain whitespace splitting: a quoted principals '
     'field that holds a blank gets no note (REL022 T-N).'),
    ("- The person's recipe in `docs/RECEIPTS.md` uses GNU `base64 -d` and `wc -c`, reads task, "
     'landed commit and tree, and compares only the landed commit and the tree with `git rev-parse`; '
     'the rest of the body is in `statement.json`, and nothing checks that the person read it (REL022 '
     'T-N).'),
    '',
    'Countersign and store:',
    '',
    ('- The store step proves that a key the given signers file lists signed these bytes under the '
     "person's namespace; whether a person holds that key is decided by whoever verifies later with "
     'their own signers file. No revocation file is read at the store step. NAME is stored nowhere, '
     'and `keyid` of the new entry is empty (REL022 T-M).'),
    ('- The armor is stored as given (with or without its final newline, any wrapping ssh-keygen '
     'accepts), so one signature has several byte forms; the duplicate rule works by verified key, '
     'not by bytes (REL022 T-M).'),
    ('- Failures after the first write: if the note cannot be written, the old file bytes are put '
     'back; an `OSError` or an interrupt there leaves file new and note old, and `make`, '
     '`countersign` and `resign` refuse until the note is repaired by hand (`resign` has the same '
     'order of writes since 0.2.1). If the event cannot be appended after file and note were '
     'replaced, the next countersign refuses and a later `make` records the countersigned bytes as '
     '`receipt.signed`, so the event kind is no evidence of how an entry arrived (REL022 T-M).'),
    ('- After a countersign or a resign, older recorded bytes put back into file and note make `make` '
     'print `unchanged`, while `countersign` and `resign` refuse them as an edited file (0.2.1 '
     'behaviour). `--payload` checks no team signature and needs no key: after a key rotation it '
     'prints, and only `--sig` refuses with "not signed by the current key". `--repo` naming another '
     "clone leaves the flow repository's note behind the file, as `resign` does (REL022 T-M)."),
    '',
    'The outside check:',
    '',
    ('- The recipe proves that the key with the given fingerprint signed the PAE under '
     '`wouf-receipt-v2` and that the Statement names the given team; it compares nothing with a clone '
     "(tree, parent, files, gate and reviews are `team attest verify`'s). One verifying team entry "
     'suffices, while `team attest verify` wants exactly one (REL022 T-O).'),
    ("- There is no revocation input for the person's key (drop the key from your own file instead), "
     "and the person's file is read by ssh-keygen as it is, without WOUF's line rule (REL022 T-O)."),
    ('- `payloadType` is not read (the PAE fixes the in-toto type), and a payload string with a NUL '
     'or a final newline still verifies as the same bytes (bash command substitution drops them); a '
     'verifier that reads `payloadType` refuses another type, and a strict base64 decoder refuses '
     'such a payload string. The claim about the signed bytes holds (REL022 T-O).'),
    ('- It needs GNU `base64 -d`, jq 1.5 or newer and OpenSSH 8.7 or newer, reads only `ssh-ed25519` '
     'keys, was tested on OpenSSH 9.6 alone, and writes six fixed file names into the current folder '
     '(REL022 T-O).'),
    '',
    "The lead's guard:",
    '',
    ('- The key rule matches strings. Not seen: `cd ~/.ssh && cat <key>`, `~/.ssh//<key>`, '
     '`~/.ssh/./<key>`, globs, whole-folder commands (`tar c ~/.ssh`), a shell read through a '
     "symlink, `ssh-agent`, `git commit -S`. A file tool's path is resolved, so a symlink is seen "
     'there (REL022 T-I).'),
    ('- A Read, Grep or Glob on the `.pub` outside the project is refused by the older rule "write '
     'outside the project", while `cat` reads the `.pub`. A Grep on the key\'s folder is refused only '
     'by that older rule, so a key inside the project or `write_roots` can be read that way (REL022 '
     'T-I).'),
    ('- A `signing_key` naming a folder, `~`, `/`, or a one-word file directly under home (`~/team`, '
     '`~/key`) makes the rule refuse broadly, every line that holds that word: keep the key at '
     '`~/.ssh/<name>` (REL022 T-I).'),
    '',
    'The README and the site:',
    '',
    ('- `tests/test_readme_claims.py` checks that each README sentence holds a key phrase and that '
     "the cited test exists, not that the test backs the sentence; that stays the reviewer's "
     'judgement. CRLF line endings in the README are not caught. Four README sentences have weak '
     'backing: the number of helpers (the test checks names only), "OpenSSH 8.7" (backed by an error '
     'text only), "CI runs it on every pull request" (the trigger is not asserted) and "generic DSSE '
     'tools such as cosign" (the test shows an SSH signature, not cosign failing) (REL022 T-Q).'),
    ("- The site's demo figure is backed through the README sample (`test_demo.SAMPLES`), not by an "
     'entry of its own (REL022 T-R).'),
    ('- The signing tests ran with OpenSSH 9.6 only, and Python 3.9 was covered by CI alone (REL022 '
     'T-L). `flow.py` stands at 1249 of the 1250 lines its test allows, so the next change to it has '
     'to make room first (REL022 T-F).'),
    '',
)

# Every other new text of the package, as it stands in its file; "{date}" stands for the date of the heading.
NEW_TEXT = {
    'docs/RECEIPTS.md': (
        ('; there is no\n'
         "  revocation input for the person's key, so drop a key you no longer trust from your own file.\n"),
        ('- The recipe does not read `payloadType` (the PAE it builds always names the in-toto type), and '
         'a `payload`\n'
         '  string with a NUL or a final newline verifies as the same bytes without them, since bash '
         'command substitution\n'
         '  drops both; a verifier that reads `payloadType` refuses another type, and a strict base64 '
         'decoder\n'
         '  refuses such a payload string, while the bytes checked are still the bytes signed.\n'),
    ),
    'docs/guide/first-ten-minutes.md': (
        ('The landed commit is not there, so `team attest verify` compares trees. Without `--commit` and '
         '`--key` it still compares HEAD and ends `partial`, exit 3; with both it can end '
         '`verified-tree`, exit 0: '),
    ),
    'docs/FEDERATION.md': (
        ('Since 0.2.2 the line rule also skips a line that holds a single\n'
         'quote, a backslash or a control character other than a tab, and every line not in the one plain '
         'form that `docs/RECEIPTS.md`\n'
         'describes under "Which lines count".\n'),
    ),
    'docs/ROADMAP.md': (
        ('## New in 0.2.2\n'
         '\n'
         'Not in 0.2.1; `CHANGELOG.md` lists them under "[0.2.2] - {date}", with every behaviour change '
         'and known limit. There is no upgrade step; a signers line needs '
         '`namespaces="wouf-receipt-v1,wouf-receipt-v2"` before a 0.2.2 attestation verifies '
         '(`.agents/upgrade/0.2.2.md`).\n'
         '\n'
         '- Landing attestations: the signed record of a landed change has a new name, and its commands '
         'are `team attest make|resign|export|need|verify|countersign`, with the old names as aliases on '
         'the same handler (`teamlib/attest.py::do_receipt`, `teamlib/verify.py::do_verify`).\n'
         '- The gate refuses a change to host-executed configuration unless a Class security brief names '
         'the file exactly: agent, editor, hook and CI files, `.agents/`, every link and submodule '
         'pointer a branch touches, every file the `[flow] gate` command names, and `[gate] config_paths` '
         '(`teamlib/gate_paths.py::check`, `teamlib/gate_paths.py::command_files`, '
         '`teamlib/gate_paths.py::is_changed_config`, `teamlib/core.py::CONFIG_ROOTS`); the classifier '
         'proposes Class security for those paths (`teamlib/classify.py::CONFIG_GLOBS`).\n'
         "- The gate fails closed: no green without a gate run on the flow's head in its declared "
         'sandbox, nothing on the host when the sandbox does not start, and a blocked flow on a config '
         'deny or an engine fault (`teamlib/gate.py::engine_problem`, `teamlib/gate.py::sandbox_ready`, '
         '`teamlib/gate.py::gate_stop`).\n'
         "- Each run records its sandbox kind, and `team merge yes` records the lead's claim of merge "
         'authority as `merge.authorized` (`teamlib/evidence.py::box_of`, '
         '`teamlib/evidence.py::run_record`, `teamlib/state.py::merge_yes`).\n'
         '- The signing key stays with the lead: refused inside the project, the team folder or the '
         "guard's write roots, never staged into a run, no SSH agent for a host bot, signing with an "
         'environment of its own (`teamlib/signer.py::under`, `teamlib/signer.py::staging_check`, '
         "`teamlib/signer.py::sign_env`); the lead's guard refuses commands that touch the key, a string "
         'tripwire (`bin/guard::signing_keys`).\n'
         "- The body `wouf.receipt.v2` with base tree, the gate's sandbox, limits and configuration "
         "paths, each run's box and whether it could commit, the lead's recorded authority and an "
         'independence summary (`teamlib/receipt.py::check_v2`, `teamlib/receipt.py::independence_of`).\n'
         '- DSSE: `team attest make` stores the v2 body as an in-toto Statement in a DSSE envelope with '
         "the team's SSH signature over the PAE under `wouf-receipt-v2`; files of 0.2.1 keep their form "
         '(`teamlib/intoto.py::statement`, `teamlib/intoto.py::pae`, `teamlib/intoto.py::parse_envelope`, '
         '`teamlib/intoto.py::sign`, `teamlib/attest.py::store`).\n'
         '- Tree binding: where the landed commit is absent, `team attest verify` ends `verified-tree` '
         'only for a commit named by id and a key pinned with `--key` (`teamlib/verify.py::tree_binding`, '
         '`teamlib/verify.py::requested_commit`).\n'
         "- A person's countersignature, stored with `team attest countersign` and checked with `team "
         "attest verify --human-signers` against the verifier's own signers file "
         '(`teamlib/attest.py::countersign`, `teamlib/intoto.py::human_key`, '
         '`teamlib/verify.py::countersignature`); signers lines count only in one plain Ed25519 form, in '
         'verify and in federation (`teamlib/receipt.py::trusted_lines`, `bin/federate::trusted_lines`).\n'
         '- A recipe in `docs/RECEIPTS.md` checks an attestation with `jq`, `base64`, `printf` and '
         '`ssh-keygen` alone; its test runs it as written, also in the CI job `interop` '
         '(`tests/test_dsse_outside.py::recipe`).\n'
         '- `team demo` verifies the attestation by tree in a copy with fresh history and refuses it '
         'there after one changed byte (`teamlib/demo.py::fresh_tree`, `teamlib/demo.py::by_tree`).\n'
         "- The README's scope and the site's new text are pinned byte for byte, and each README sentence "
         'there is approved wording or names the test that backs it '
         '(`tests/test_readme_claims.py::BLOCKS`, `tests/test_site.py::DEMO_FIGURE`).\n'
         '\n'),
        ("- The plugin and profile folders of the common agent harnesses on the gate's built-in list of "
         'host-executed configuration.\n'
         '- Raw Ed25519 signatures beside the SSH signature, so that generic DSSE tools such as cosign '
         'can check an attestation (a spike first).\n'
         '- An attestation body whose `runs[]` holds every finished run of the task, so that '
         '`independence` speaks of all of them.\n'
         "- Hardware-backed keys (`sk-ssh-ed25519@openssh.com`) for a person's countersignature.\n"
         '- Tool results kept outside the record and bound into the attestation by their digest.\n'),
        '- Change receipts, called landing attestations since 0.2.2 (`docs/RECEIPTS.md`): R1',
        '(`teamlib/demo.py::do_demo`); since 0.2.0 it ends with a landing attestation (below).',
        'and 0.2.2 (`.agents/upgrade/0.2.2.md`, from 0.2.1, no steps), so no upgrade step',
        '## After 0.2.2\n',
    ),
    'docs/DESIGN.md': (
        ('- **The attestation store** (`team/receipts/<landed>.json`, in git) holds one signed landing '
         'attestation per landed commit (`docs/RECEIPTS.md`). `team attest make` signs with `[federation] '
         'signing_key` (only its `.pub` is read; ssh-keygen opens the private key) and, since 0.2.2, '
         "stores the body `wouf.receipt.v2` in the DSSE form: an in-toto Statement as the envelope's "
         "payload, and one entry, the team's SSH signature over the DSSE pre-authentication encoding "
         '(PAE) under the namespace `wouf-receipt-v2`. A file of the 0.2.1 form (`receipt` and `sig`, '
         'body `wouf.receipt.v1`) keeps its form and is never wrapped. `make` checks the signature and '
         'writes the file, the `receipt.signed` event (task, landed, reviewed and the sha256 of the file) '
         'and the note `refs/notes/wouf-receipts` on the landed commit, all with the same bytes. The same '
         'attestation again changes nothing; another attestation or another note on that commit is '
         'refused. `team attest countersign SHA` adds one entry to a stored envelope, the '
         "countersignature entry: a person's signature over the same PAE under `wouf-receipt-v2-human`, "
         "made outside WOUF and checked against the person's own signers file; it replaces file and note "
         'with the new bytes and writes `receipt.countersigned`. `team attest resign SHA` is the one '
         'replacement of the body: signed_at kept, resigned_at set, every other byte of the body equal, '
         'the current key, the stored form kept; it drops every countersignature entry, which covered the '
         'old bytes, and says so, replaces the file and the note (`git notes add -f`) and writes '
         "`receipt.resigned`. Pushing the notes ref is the lead's land step.\n"),
        ('Gates pass no keys and use at most four engine calls: a `version` probe, which ends the gate '
         'red with nothing run when the engine does not answer, image inspection, an optional image '
         'build, and one streamed bundle/container run'),
        ('### Known gaps (0.2.2)\n'
         '\n'
         'These hold for the release as a whole; `CHANGELOG.md` lists each limit of 0.2.2 in detail.\n'
         '\n'
         '- The signer is trusted. A landing attestation shows what the team recorded and signed with its '
         'key, not that the code is right; there is no witness and no transparency log, so an attestation '
         "can be withheld, and the key's fingerprint must come from outside the clone under test.\n"
         "- Authority is the lead's record: `merge.authorized` and the attestation's `authority` are what "
         'the lead typed, and `bin/log` accepts that event from any actor.\n'
         "- Runner, vendor and model are configured names: names from the lead's config, not something a "
         'check observed.\n'
         '- The config-path rule is a name list for bot branches. The gate refuses a change to a '
         'host-executed configuration path unless a Class security brief names it, but scripts that the '
         'gate script or host configuration calls, and pull-request CI on a self-hosted runner, lie '
         'outside it; name such scripts in `[gate] config_paths`.\n'
         '- A tree match proves equal content only, not the landing, main or the history.\n'
         '- Generic DSSE tools such as cosign cannot check the SSH signature; `ssh-keygen -Y verify` over '
         'the PAE can, as the recipe in `docs/RECEIPTS.md` does.\n'
         "- The lead's guard is a tripwire on the lead's own tool calls, also for the signing key, not a "
         'sandbox.\n'
         '\n'),
    ),
    'SECURITY.md': (
        ("- The known gaps of landing attestations and of the gate's config-path rule that "
         '`docs/DESIGN.md` lists under "Known gaps (0.2.2)", and the known limits of 0.2.2 in '
         '`CHANGELOG.md`.\n'),
    ),
    'docs/guide/limits.md': (
        ('## Version 0.2.2\n'
         '\n'
         'Version 0.2.2, dated {date}, is the latest release; 0.2.1, dated 2026-11-15, 0.2.0, dated '
         '2026-11-12, and 0.1.0, dated 2026-11-06, came before it. This guide describes `main`; the '
         'changelog says what each contains, and lists every known limit of 0.2.2.\n'
         '\n'
         '### Landing attestations\n'
         '\n'
         'A landing attestation is the signed record of one landed change. Since 0.2.2 it is an in-toto '
         "Statement in a DSSE envelope with the team's SSH signature, and files of the 0.2.1 form keep "
         "their form and keep verifying. It verifies the team's signed record and its binding to a commit "
         "or a tree, not correctness, honest review, or membership on a repository's main branch. Trust "
         'the signer and compare its fingerprint with a second copy, for example the release note of the '
         'tag; there is no witness or transparency log, and attestations can be withheld. Token, gate and '
         'egress evidence depends on the team and sandbox, and private hosts can relay. Signature time '
         "uses the signer's clock; CLI vendor is inferred from its name.\n"
         '\n'
         'Where the landed commit is not in the clone, as in a public clone whose history was rebuilt, '
         '`team attest verify` compares trees. It ends `verified-tree`, exit 0, only for a commit named '
         "by id with `--commit <full id>` and the signer's key pinned with `--key SHA256:...`; without "
         'either it still compares HEAD and ends `partial`, exit 3, and a named commit with another tree '
         'is refused (`refused: subject: tree binding`, exit 1). So in the public clone only a landing '
         'whose tree equals a released tree verifies. A tree match shows equal content, not the history: '
         'not that this commit landed, is on main or is current. Where the landed commit is in your own '
         'clone, exit 0 without `--key` means that a key of the signers file verified: compare the '
         'printed fingerprint, or pass `--key`.\n'),
    ),
    'docs/guide/SOURCES.md': (
        ('### Version 0.2.2\n'
         '\n'
         '- Dated {date}, the latest release, guide describes `main`: see Overview, Status; '
         '`CHANGELOG.md::[0.2.2] - {date}`. Test not found.\n'
         '- Landing attestations, the DSSE form, files of 0.2.1 kept: `docs/RECEIPTS.md::DSSE form`, '
         '`.agents/bin/teamlib/intoto.py::read`, `.agents/bin/teamlib/attest.py::store`. Tests: '
         '`tests/test_receipt_store.py::MakeTest.test_make_stores_file_event_and_note_with_the_same_bytes`, '
         '`tests/test_receipt_store.py::MakeTest.test_make_over_a_stored_v1_file_changes_nothing_and_never_wraps_it`, '
         '`tests/test_dsse_sign.py::TeamKeyTest.test_a_v1_file_is_checked_under_the_v1_namespace_alone`. '
         'The limits of what an attestation shows: `docs/RECEIPTS.md::Offline verification and limits`, '
         '`docs/DESIGN.md::Known gaps (0.2.2)`. Test not found (limitation).\n'
         '- Tree binding, `verified-tree` only with `--commit` and `--key`, `partial` without, another '
         'tree refused, the pin where the landed commit is in the clone: '
         '`.agents/bin/teamlib/verify.py::tree_binding`, '
         '`.agents/bin/teamlib/verify.py::requested_commit`. Tests: '
         '`tests/test_verify_tree.py::CaseB.test_a_named_commit_with_the_signed_tree`, '
         '`tests/test_verify_tree.py::CaseB.test_head_with_the_signed_tree_is_compared_but_no_commit_was_named`, '
         '`tests/test_verify_tree.py::CaseB.test_a_named_commit_with_another_tree_is_refused`, '
         '`tests/test_verify_tree.py::Pin.test_the_key_option_pins`, '
         '`tests/test_verify_tree.py::Pin.test_the_default_signers_file_does_not_pin`, '
         '`tests/test_verify_tree.py::Pin.test_the_key_option_is_checked_where_the_landed_commit_is_here_too`. '
         'A tree match shows equal content, not the history: another commit with the signed tree ends '
         '`verified-tree` too, '
         '`tests/test_verify_tree.py::CaseB.test_a_named_commit_with_the_signed_tree`.\n'
         '\n'),
    ),
}

# Where each file says that 0.2.2 is the latest release, with the date of the heading.
VERSION_LINES = {
    "SECURITY.md": "Version 0.2.2, dated {date}, is the latest release (`.agents/VERSION`, `CHANGELOG.md`).",
    "docs/ROADMAP.md": "Version 0.2.2 is the latest release, dated {date} (`.agents/VERSION`, `CHANGELOG.md`); it "
                       "follows 0.2.1, dated 2026-11-15,",
    "docs/guide/overview.md": "Version 0.2.2, dated {date}, is the latest release.",
    "docs/guide/limits.md": "Version 0.2.2, dated {date}, is the latest release; 0.2.1, dated 2026-11-15,",
    "docs/guide/SOURCES.md": "- Version 0.2.2, dated {date}, is the latest release, guide describes `main`: "
                             "`CHANGELOG.md::[0.2.2] - {date}`",
}


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def date() -> str:
    found = HEADING.findall(read("CHANGELOG.md"))
    if len(found) != 1:
        raise AssertionError("CHANGELOG.md needs exactly one heading `## [0.2.2] - 2026-12-DD` or with a real date")
    return found[0]


def section(text: str, heading: str) -> str:
    """From the heading line to the next heading of the same or a higher level, heading included."""
    level = len(heading) - len(heading.lstrip("#"))
    start = text.index(heading + "\n")
    rest = re.search(r"^#{1,%d} " % level, text[start + len(heading) + 1:], re.M)
    return text[start:start + len(heading) + 1 + rest.start()] if rest else text[start:]


def own_part(name: str) -> str:
    text = read(name)
    part = WRITTEN[name]
    if part == "above 0.2.1":
        marker = OLD if name.endswith(".md") else 'id="021-2026-11-15"'
        return text[:text.index(marker)]
    return section(text, part) if part else text


def symbols(path: Path) -> set:
    """The names a Python file defines at its top: functions, classes and assigned names."""
    names = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                names.update(n.id for n in ast.walk(target) if isinstance(n, ast.Name))
    return names


class ChangelogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = read("CHANGELOG.md")
        self.date = date()

    def body(self) -> str:
        start = HEADING.search(self.text).end()
        return self.text[start:self.text.index(OLD)]

    def test_the_section_body_is_pinned_byte_for_byte(self) -> None:
        self.assertEqual(self.body(), "\n".join(BODY).replace("{date}", self.date) + "\n")

    def test_unreleased_is_empty_and_the_section_follows_it(self) -> None:
        self.assertIn("## [Unreleased]\n\n" + HEADING.search(self.text).group(0), self.text)

    def test_nothing_from_0_2_1_down_changed(self) -> None:
        old = self.text[self.text.index(OLD):]
        self.assertEqual(hashlib.sha256(old.encode("utf-8")).hexdigest(), OLD_SHA256)

    def test_every_package_of_the_series_has_its_entry(self) -> None:
        body = self.body()
        for package in PACKAGES:
            self.assertRegex(body, r"\(REL022 (T-[A-S], )*T-%s[,)]" % package, package)

    def test_no_banned_word_and_two_person_only_negated(self) -> None:
        body = self.body().lower()
        for word in BANNED + NEVER:
            if word != "two-person":
                self.assertNotIn(word, body)
        self.assertEqual(body.count("two-person"), body.count("not a two-person"))
        self.assertGreaterEqual(body.count("two-person"), 1)

    def test_no_long_dash_in_the_changelog(self) -> None:
        for dash in DASHES:
            self.assertNotIn(dash, self.text)


class OtherTextTest(unittest.TestCase):
    def test_every_new_text_stands_as_pinned(self) -> None:
        when = date()
        for name, pieces in NEW_TEXT.items():
            text = read(name)
            for piece in pieces:
                with self.subTest(file=name, start=piece[:40]):
                    self.assertEqual(text.count(piece.replace("{date}", when)), 1)

    def test_every_version_line_names_0_2_2_and_the_date_of_the_heading(self) -> None:
        when = date()
        for name, line in VERSION_LINES.items():
            with self.subTest(file=name):
                self.assertIn(line.replace("{date}", when), read(name))
        self.assertIn("## Now: what 0.2.2 contains\n", read("docs/ROADMAP.md"))
        self.assertIn("\n## Version 0.2.2\n\nVersion 0.2.2, dated %s" % when, read("docs/guide/limits.md"))

    def test_the_old_name_stands_only_beside_the_new_one(self) -> None:
        for name in WRITTEN:
            for line in own_part(name).splitlines():
                if "change receipt" in line.lower():
                    with self.subTest(file=name, line=line[:60]):
                        self.assertIn("landing attestation", line.lower())

    def test_two_person_stands_only_in_the_changelog(self) -> None:
        for name in WRITTEN:
            if name != "CHANGELOG.md" and name != "site/changelog.html":
                with self.subTest(file=name):
                    self.assertNotIn("two-person", own_part(name).lower())

    def test_the_new_roadmap_section_has_no_long_dash_and_names_defined_symbols(self) -> None:
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.2")
        for dash in DASHES:
            self.assertNotIn(dash, new)
        cited = re.findall(r"`([\w./-]+)::(\w+)`", new)
        self.assertGreaterEqual(len(cited), 25)
        for name, symbol in cited:
            path = ROOT / ".agents" / "bin" / name if name.startswith(("teamlib/", "bin/")) else ROOT / name
            if name.startswith("bin/"):
                path = ROOT / ".agents" / name
            with self.subTest(cited=f"{name}::{symbol}"):
                self.assertTrue(path.is_file(), path)
                self.assertIn(symbol, symbols(path))

    def test_each_item_of_the_new_roadmap_section_cites_a_symbol(self) -> None:
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.2")
        items = [line for line in new.splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(items), 10)
        for item in items:
            self.assertRegex(item, r"`[\w./-]+::\w+`", item[:60])


if __name__ == "__main__":
    unittest.main()
