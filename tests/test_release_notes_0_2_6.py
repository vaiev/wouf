"""The release notes of 0.2.6 (T-68), frozen with 0.2.7 (T-82) as tests/test_release_notes_0_2_5.py was with 0.2.6:
the changelog section of 0.2.6, from its heading to `## [0.2.5]`, has the digest it had when 0.2.6 was released, and
the roadmap's section "New in 0.2.6" stands as pinned, every item of it citing a `file::symbol` that is defined. The
pins of the texts that name the latest release, or what comes after it, moved to tests/test_release_notes_0_2_7.py."""

from __future__ import annotations

import hashlib
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_readme_claims import DASHES  # noqa: E402
from test_release_notes import read, section, symbols  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OLD = "## [0.2.6] - 2026-12-24\n"
NEXT = "## [0.2.5] - 2026-12-21\n"
# sha256 of CHANGELOG.md from its line `## [0.2.6] - 2026-12-24` up to the line `## [0.2.5] - 2026-12-21`, as at
# 4e0d032, the base of 0.2.7.
OLD_SHA256 = "1099cfda9be5bf42a93956ad5232fe5de78954a33536310bee6a97d5f033d8b8"

# The roadmap's section "New in 0.2.6", as it stands in its file.
ROADMAP_NEW = (
    '## New in 0.2.6\n'
    '\n'
    'Not in 0.2.5; `CHANGELOG.md` lists them under "[0.2.6] - 2026-12-24", with the known limits. There is one '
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


class ChangelogTest(unittest.TestCase):
    def test_the_section_of_0_2_6_is_frozen(self) -> None:
        text = read("CHANGELOG.md")
        self.assertEqual(text.count(OLD), 1)
        old = text[text.index(OLD):text.index(NEXT)]
        self.assertEqual(hashlib.sha256(old.encode("utf-8")).hexdigest(), OLD_SHA256)


class OtherTextTest(unittest.TestCase):
    def test_the_new_roadmap_section_stands_as_pinned(self) -> None:
        self.assertEqual(read("docs/ROADMAP.md").count("".join(ROADMAP_NEW)), 1)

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
