"""The release notes of 0.2.3 (T-6), in the form of tests/test_release_notes.py, which keeps the 0.2.2 pins: the body of
the changelog section is pinned byte for byte, nothing from `## [0.2.3]` down changed, every pull request of the series
(T-2, T-3, T-4, T-4b, T-5) has its entry, no banned word and no long dash, the roadmap's section "New in 0.2.3" stands
as pinned, and every item of it cites a `file::symbol` that is defined. The pins of the texts that name the latest
release moved to tests/test_release_notes_0_2_4.py with 0.2.4 (T-44). The heading may say `2026-12-DD` or a real date."""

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
HEADING = re.compile(r"^## \[0\.2\.3\] - (2026-12-DD|\d{4}-\d{2}-\d{2})\n", re.M)
NEXT = "## [0.2.2] - 2026-12-10\n"
OLD = "## [0.2.3] - 2026-12-12\n"
# sha256 of CHANGELOG.md from its line `## [0.2.3] - 2026-12-12` to the end, as at 790b76e, the base of 0.2.4 (T-44).
OLD_SHA256 = "c664a619cd0d7cb4d26e7c439913d64aa0889f556fad0185cab6d0eea3823b34"
PULLS = ("T-2", "T-3", "T-4", "T-4b", "T-5")

# The body of the section `## [0.2.3] - DATE`, after its heading line and up to `## [0.2.2]`, line by line. A long
# line is a string split at blanks; "{date}" stands for the date of the heading.
BODY = (
    '',
    ('The fifth release; it follows 0.2.2 and has no upgrade step (`.agents/upgrade/0.2.3.md`). '
     '`.agents/team/config.ini` is kept as it is, and the upgrade never touches bot storages or logins. No '
     'config key is new, and no config edit is needed except for three things an existing team meets: an '
     '`[egress] proxy` that names a file outside the project, or reaches it through a link or `..`, is now '
     'refused (T-4b); `team bot login` in `bwrap` mode has network only through `[egress] proxy`, and without '
     'it the login has none and says so (T-4); and git 2.31 or newer is the minimum, for `git fetch --atomic` '
     '(T-5).'),
    '',
    '### Changed',
    '',
    ("- The minimum git version is 2.31, named in INSTALL.md step 3: the import of a bot's task branch after "
     'a run uses `git fetch --atomic`, which keeps a refused import from leaving any ref (T-5).'),
    ("- The gate's built-in list of host-executed configuration (`CONFIG_ROOTS`) also denies plugin, hook, "
     'profile, MCP and rules paths of OpenCode, Windsurf / Devin Desktop, Continue, Aider, Roo Code, Cline, '
     'Kiro, Zed, Amazon Q Developer, JetBrains Junie, Goose, Qwen Code and GitHub Copilot, and the rule files '
     '`AGENT.md` and `AGENTS.local.md`; a change to one of them needs a Class security brief that names the '
     'file (T-2).'),
    '',
    '### Fixed',
    '',
    ("- A worker or bugfixer step whose commits did not reach the flow's branch (for example because the bot "
     'rewrote its history) now ends the flow blocked with the reason, which `team flow <T> --status` shows, '
     "instead of counting as ready on the old head that the gate and the reviews then judged. The run's error "
     "names the cause, `not a fast-forward of <branch>` or git's own message, where it was empty before; the "
     'branch is still never forced and the bundle is kept (T-3).'),
    ('- A worker or bugfixer step whose run ended done but reports any result error now ends the flow blocked '
     'with that error, which `team flow <T> --status` shows, instead of counting as ready on the old head: '
     'also when its results could not be collected from the container or the commits of its other branches '
     "did not reach their refs, not only when its commits did not reach the flow's branch (T-5)."),
    ("- An import of a bot's commits (`team run`, `team flow`, `team apply`, and the bot's other branches) no "
     'longer takes the tags in its bundle, also when the import succeeds: these imports bring no tag of a bot '
     'into this repository, where it could be taken for a release or a reviewed commit (T-5).'),
    ('- `team bot login` in `bwrap` mode can reach the network through the egress proxy where `[egress] proxy` is '
     "set, whatever `network` is: the login box still has no network of its own, only the proxy's socket, and the "
     "proxy, which runs with this computer's network, is given the runner's own hosts (`[egress] needs.<runner>`, "
     "else the built-in list of its CLI), never `[egress] allow`. The catalog's `egress_proxy.py` lets only those "
     'hosts through; another script named in `[egress] proxy` decides for itself. If the proxy does not start, the '
     "login stops with that error. The proxy's log is kept as `env/<id>/logs/login-egress.log`. Before, the box "
     'had no network, so a device login such as `codex login --device-auth` could not sign in. Without `[egress] '
     'proxy` the login still has no network and says so (T-4).'),
    ('- `[egress] proxy` is read by one rule for a run with `network = egress` and, in `bwrap` mode, the prefix '
     'build, a login (whatever `network` is) and `team doctor`, which checks it only with `network = egress`: a '
     'regular file in this project, as the setup copies it, named relative to the project (an absolute name only '
     "where it is written below the project), with no `..` and no link at any step below the project's folder. "
     'Before, a run, the prefix build and doctor resolved a link first, so the check for a link never fired, and a '
     'file outside the project was taken although the setup asks for a copy in it (T-4b).'),
    '',
    '### Known limits',
    '',
    ('What 0.2.3 does not show or does not hold, from the texts of its pull requests, each checked again on '
     'this release.'),
    '',
    "The gate's list:",
    '',
    ('- Left out on purpose: paths read only from the home directory, ignore files (`.rooignore`, '
     '`.clineignore`), `.env`, marketplace manifests, and name families that need a glob (`.roorules-<mode>`, '
     '`.clinerules-<mode>`, `*.continuerc.json`); a project adds the ones in its repository with `[gate] '
     'config_paths` (T-2).'),
    ('- Matching is case folded and at any depth, so `AGENT.md` also covers, for example, `docs/agent.md`, as '
     '`AGENTS.md` already did (T-2).'),
    '',
    'The login and the egress proxy:',
    '',
    '- A real `codex login --device-auth` against live hosts was not tried (T-4).',
    ("- The proxy's log is written to `env/<id>/logs/login-egress.log` by a plain write that follows a link "
     'there, as `merge_log` does for the run logs; a bot in `bwrap` mode cannot write that folder (T-4).'),
    ('- A name in `[egress] proxy` longer than the file system allows ends the command with an `OSError` '
     'instead of a refusal (seen with Python 3.13) (T-4b).'),
    ('- `team doctor` checks `[egress] proxy` only with `network = egress`: with `network = none` a refused name '
     'shows only where the prefix build or a login says that it has no network (T-4, T-4b).'),
    ('- The check first asks whether the full name is a regular file with a lookup that follows links '
     '(`is_file`), and only then tests each step for a link: an existing link at the file or at a folder on its '
     'way is followed for that lookup of metadata, then the name is refused, so the linked script is not taken '
     '(T-4b).'),
    ('- The file is checked and then read by its name, not in one step: a link put in its place, or in the '
     'place of a folder on its way, between the check and the read is followed (T-4b).'),
    '',
    'Imports and git:',
    '',
    ('- `team doctor` does not check the git version. A git older than 2.31 was not tried: `git fetch` there '
     "does not know `--atomic`, so the import of a run's task branch is expected to fail, the run to report "
     "the error and a flow to end blocked (fail closed); `team apply` and the import of a bot's other "
     'branches do not use `--atomic` (T-5).'),
    ("- The `--no-tags` of the import of a bot's other branches (`engine.keep_others`) has no test of its own "
     '(T-5).'),
    ('- `team flow <T> --answer` grants no extra review round when parallel reviews end with the approving '
     'review recorded last; this stays open in 0.2.3 (T-3, T-5).'),
    '',
)

# The roadmap's section "New in 0.2.3", as it stands in its file; "{date}" stands for the date of the heading. The
# texts that name the latest release or what comes after it moved to tests/test_release_notes_0_2_4.py (T-44).
NEW_TEXT = {
    'docs/ROADMAP.md': (
        ('## New in 0.2.3\n'
         '\n'
         'Not in 0.2.2; `CHANGELOG.md` lists them under "[0.2.3] - {date}", with the known limits. There is no '
         'upgrade step; an existing team meets three things: an `[egress] proxy` outside the project or reached '
         'through a link or `..` is refused, `team bot login` in `bwrap` mode has network only through `[egress] '
         'proxy`, and git 2.31 is the minimum (`.agents/upgrade/0.2.3.md`).\n'
         '\n'
         "- The gate's built-in list of host-executed configuration also names plugin, hook, profile, MCP and "
         'rules paths of more agent harnesses, among them OpenCode, Kiro, Qwen Code and GitHub Copilot, and the '
         'rule files `AGENT.md` and `AGENTS.local.md` (`teamlib/core.py::CONFIG_ROOTS`, '
         '`teamlib/gate_paths.py::under_root`).\n'
         "- A worker or bugfixer step whose commits did not reach the flow's branch ends the flow blocked instead "
         'of counting as ready on the old head; the import is never forced and names its cause '
         '(`teamlib/run.py::import_result`, `teamlib/flow.py::flow_step`).\n'
         '- A worker or bugfixer step whose run reports any result error ends the flow blocked with that error '
         '(`teamlib/flow.py::flow_step`, `teamlib/run.py::collect`).\n'
         "- No import of a bot's bundle takes its tags: the task branch after a run, `team apply` and the bot's "
         'other branches (`teamlib/run.py::import_result`, `teamlib/staged.py::apply`, '
         '`teamlib/engine.py::keep_others`).\n'
         "- Git 2.31 is the minimum: the import of a bot's task branch after a run uses `git fetch --atomic` "
         '(`teamlib/run.py::import_result`).\n'
         '- `team bot login` in `bwrap` mode can reach the network through the egress proxy, whatever `network` '
         "is: the login box has only the proxy's socket, and the proxy is given the runner's own hosts, never "
         "`[egress] allow`; the catalog's `egress_proxy.py` lets only those through. If the proxy does not start, "
         'the login stops; without `[egress] proxy` it has no network and says so '
         '(`teamlib/bwrap.py::login_proxy`, `teamlib/bwrap.py::proxy_argv`, `teamlib/bwrap.py::login`).\n'
         '- `[egress] proxy` is read by one rule for a run with `network = egress` and, in `bwrap` mode, the '
         'prefix build, a login (whatever `network` is) and `team doctor`, which checks it only with `network = '
         "egress`: a regular file in this project, with no `..` and no link at any step below the project's folder "
         '(`teamlib/core.py::egress_proxy_file`, `teamlib/flow.py::prepare_egress`, '
         '`teamlib/bwrap.py::build_proxy`, `teamlib/status.py::bwrap_doctor`).\n'
         '\n'),
    ),
}


def date() -> str:
    found = HEADING.findall(read("CHANGELOG.md"))
    if len(found) != 1:
        raise AssertionError("CHANGELOG.md needs exactly one heading `## [0.2.3] - 2026-12-DD` or with a real date")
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

    def test_nothing_from_0_2_3_down_changed(self) -> None:
        old = self.text[self.text.index(OLD):]
        self.assertEqual(hashlib.sha256(old.encode("utf-8")).hexdigest(), OLD_SHA256)
        self.assertLess(HEADING.search(self.text).start(), self.text.index(NEXT))

    def test_every_pull_request_of_the_series_has_its_entry(self) -> None:
        changes = self.body()[:self.body().index("### Known limits\n")]
        entries = [line for line in changes.splitlines() if line.startswith("- ")]
        for pull in PULLS:
            with self.subTest(pull=pull):
                self.assertTrue(any(re.search(r"\((T-\w+, )*%s[,)]" % re.escape(pull), line) for line in entries))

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
        when = date()
        for name, pieces in NEW_TEXT.items():
            text = read(name)
            for piece in pieces:
                with self.subTest(file=name, start=piece[:40]):
                    self.assertEqual(text.count(piece.replace("{date}", when)), 1)

    def test_the_new_roadmap_section_has_no_long_dash_and_names_defined_symbols(self) -> None:
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.3")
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
        new = section(read("docs/ROADMAP.md"), "## New in 0.2.3")
        items = [line for line in new.splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(items), 5)
        for item in items:
            self.assertRegex(item, r"`[\w./-]+::\w+`", item[:60])


if __name__ == "__main__":
    unittest.main()
