"""scripts/changelog.py: the changelog.d fragment check and the collect step of the release (T-42).

Every collect runs on a copy in a temporary folder (--root), never on this repository's own CHANGELOG.md.
"""
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import writable_copy  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/changelog.py"
MDLINT = ROOT / "scripts/mdlint.py"
README = "# changelog.d\n\nOne fragment per task and section.\n"
FINDING = re.compile(r"^(changelog\.d/[^:]+|changelog\.d|CHANGELOG\.md):(\d+): \S.*$")

BASE = """# Changelog

Intro.

## [Unreleased]

### Added

- Old added (T-1).

### Fixed

- Old fixed (T-2).

## [0.1.0] - 2026-01-01

### Added

- Released (T-0).

### Known limits

- A limit (T-0).
"""


def run(*args, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, text=True, capture_output=True)


def load():
    """scripts/changelog.py as a module, for the tests that act between two of its steps."""
    spec = importlib.util.spec_from_file_location("changelog_under_test", str(SCRIPT))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Tree:
    """A repository copy for one test: CHANGELOG.md and changelog.d/ with its README.md."""

    def __init__(self, case, changelog=BASE, fragments=None):
        temp = tempfile.TemporaryDirectory()
        case.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dir = self.root / "changelog.d"
        self.dir.mkdir()
        (self.dir / "README.md").write_text(README, encoding="utf-8")
        if changelog is not None:
            (self.root / "CHANGELOG.md").write_bytes(changelog.encode("utf-8"))
        for name, text in (fragments or {}).items():
            self.put(name, text)
        self.commit()

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", HOME=str(self.root))
        return subprocess.run(["git", "-C", str(self.root), *args], env=env, text=True, capture_output=True)

    def commit(self):
        """Round 3 (Claude, 2026-12-18): collect runs on a clean checkout, so each tree is a committed repository."""
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-q", "-m", "tree",
                 "--allow-empty")

    def put(self, name, text):
        data = text if isinstance(text, bytes) else text.encode("utf-8")
        (self.dir / name).write_bytes(data)

    def run(self, *args):
        return run(*args, "--root", str(self.root))

    def snapshot(self):
        files = {p.name: p.read_bytes() for p in sorted(self.dir.iterdir()) if p.is_file()}
        log = self.root / "CHANGELOG.md"
        return files, log.read_bytes() if log.exists() else None

    def changelog(self):
        return (self.root / "CHANGELOG.md").read_text(encoding="utf-8")

    def names(self):
        return sorted(p.name for p in self.dir.iterdir())


class CheckTest(unittest.TestCase):
    def findings(self, result):
        lines = result.stdout.splitlines()
        for line in lines:
            self.assertRegex(line, FINDING)
        return lines

    def refused(self, name, text, line, reason):
        tree = Tree(self, fragments={name: text})
        result = tree.run("--check")
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        found = self.findings(result)
        self.assertTrue(found, "no finding for %s" % name)
        self.assertIn("changelog.d/%s:%d: " % (name.replace("\n", "\\n"), line), found[0])
        self.assertRegex(" ".join(found).lower(), reason)

    def test_the_real_changelog_d_passes(self):
        result = run("--check", cwd=tempfile.gettempdir())
        self.assertEqual((0, ""), (result.returncode, result.stdout), result.stderr)
        names = sorted(p.name for p in (ROOT / "changelog.d").iterdir())
        self.assertIn("README.md", names)
        for name in names:
            if name != "README.md":
                self.assertRegex(name, r"^T-[0-9]+[a-z]*\.(added|changed|fixed|removed)\.md$")

    def test_only_readme_passes(self):
        result = Tree(self).run("--check")
        self.assertEqual((0, ""), (result.returncode, result.stdout), result.stderr)

    def test_good_fragments_in_all_four_sections(self):
        tree = Tree(self, fragments={
            "T-41.added.md": "- A new command (T-41).\n- A second line, `code` and a [link](docs/x.md) (T-41).\n",
            "T-3b.changed.md": "- Changed, see `changelog.d/T-3b.changed.md` (T-3b).\n",
            "T-8.fixed.md": "- Fixed, as **T-8** said (T-8)\n",
            "T-7.fixed.md": "- Fixed in UTF-8 é (T-7).\n",
            "T-100.removed.md": "- Removed (T-100).\n",
        })
        result = tree.run("--check")
        self.assertEqual((0, ""), (result.returncode, result.stdout), result.stderr)
        mdlint = subprocess.run([sys.executable, str(MDLINT)] + [str(p) for p in tree.dir.iterdir()],
                                cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(0, mdlint.returncode, mdlint.stdout)

    def test_wrong_file_names(self):
        for name in ("T42.added.md", "t-42.added.md", "T-42.added.txt", "T-42.added", "T-42B.added.md",
                     "T-4-2.added.md", "T-.added.md", "notes.md", ".hidden.md", "T-42.added.md.orig",
                     "readme.md", "T-42.added.md\n", "T-7.added.md\n", "T-042.added.md", "T-0.added.md",
                     "T-07b.fixed.md"):
            with self.subTest(name=name):
                self.refused(name, "- Line (T-42).\n", 0, r"name")

    def test_unknown_section(self):
        for name in ("T-42.misc.md", "T-42.Added.md", "T-42.security.md", "T-42.md", "T-42.misc.md\n"):
            with self.subTest(name=name):
                self.refused(name, "- Line (T-42).\n", 0, r"section|name")

    def test_bad_contents(self):
        cases = [
            ("a line that is no bullet", "- One (T-42).\nText (T-42).\n", 2, r"bullet"),
            ("a continuation line", "- One (T-42)\n  more text.\n", 2, r"bullet"),
            ("a star bullet", "* One (T-42).\n", 1, r"bullet"),
            ("an empty bullet", "- \n", 1, r"bullet"),
            ("a blank line", "- One (T-42).\n\n- Two (T-42).\n", 2, r"blank"),
            ("a leading blank line", "\n- One (T-42).\n", 1, r"blank"),
            ("a heading", "### Added\n\n- One (T-42).\n", 1, r"heading"),
            ("a heading after", "- One (T-42).\n# Title\n", 2, r"heading"),
            ("no id", "- One.\n", 1, r"t-42"),
            ("an id without brackets", "- One T-42.\n", 1, r"t-42"),
            ("another id", "- One (T-41).\n", 1, r"t-41"),
            ("another id too", "- One (T-42), see T-41.\n", 1, r"t-41"),
            ("two ids in one bracket", "- One (T-41, T-42).\n", 1, r"t-41"),
            ("a suffix id", "- One (T-42b).\n", 1, r"t-42b"),
            # Round 3 (Claude, 2026-12-18): every T-<digits><letters> token is the file's own id, whatever
            # surrounds it, and the bullet ends in (T-N); a leading zero is refused.
            ("an id in emphasis", "- See _T-8_ (T-42).\n", 1, r"t-8"),
            ("an id in strong emphasis", "- See **T-8** (T-42).\n", 1, r"t-8"),
            ("an id in code", "- See `T-8` (T-42).\n", 1, r"t-8"),
            ("an id in a link", "- See [T-8](x.md) (T-42).\n", 1, r"t-8"),
            ("an id in a link target", "- See [it](changelog.d/T-8.fixed.md) (T-42).\n", 1, r"t-8"),
            ("an id inside a word", "- See xT-8y (T-42).\n", 1, r"t-8"),
            ("an id with a leading zero", "- One (T-042).\n", 1, r"t-042"),
            ("the id not at the end", "- (T-42) One more.\n", 1, r"t-42"),
            ("an empty file", "", 1, r"empty"),
            ("no newline at the end", "- One (T-42).", 1, r"newline"),
            ("two newlines at the end", "- One (T-42).\n\n", 2, r"newline|blank"),
            ("three newlines at the end", "- One (T-42).\n- Two (T-42).\n\n\n", 3, r"newline|blank"),
            ("only a newline", "\n", 1, r"empty|blank|newline"),
            ("trailing spaces", "- One (T-42).  \n", 1, r"space|whitespace"),
            ("a tab", "- One\t(T-42).\n", 1, r"tab"),
            ("a carriage return", "- One (T-42).\r\n", 1, r"carriage|crlf|line end"),
            ("not UTF-8", b"- Caf\xe9 (T-42).\n", 1, r"utf-8"),
        ]
        for label, text, line, reason in cases:
            with self.subTest(label):
                self.refused("T-42.fixed.md", text, line, reason)

    def test_each_bad_line_is_named(self):
        tree = Tree(self, fragments={"T-5.added.md": "- Good (T-5).\nbad\n- Other (T-6).\n",
                                     "T-6.fixed.md": "- Good (T-6).\n", "bad-name.md": "x\n"})
        result = tree.run("--check")
        self.assertEqual(1, result.returncode)
        found = self.findings(result)
        self.assertTrue(any(f.startswith("changelog.d/T-5.added.md:2: ") for f in found), found)
        self.assertTrue(any(f.startswith("changelog.d/T-5.added.md:3: ") for f in found), found)
        self.assertTrue(any(f.startswith("changelog.d/bad-name.md:0: ") for f in found), found)
        self.assertFalse(any("T-6.fixed.md" in f for f in found), found)

    def test_links_folders_and_a_missing_folder_are_refused(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        target = Path(outside.name) / "T-9.added.md"
        target.write_text("- Elsewhere (T-9).\n", encoding="utf-8")
        tree = Tree(self)
        os.symlink(str(target), str(tree.dir / "T-9.added.md"))
        self.refused_tree(tree, "changelog.d/T-9.added.md:0: ", r"link")
        tree = Tree(self)
        (tree.dir / "README.md").unlink()
        os.symlink(str(target), str(tree.dir / "README.md"))
        self.refused_tree(tree, "changelog.d/README.md:0: ", r"link")
        tree = Tree(self)
        (tree.dir / "T-9.added.md").mkdir()
        self.refused_tree(tree, "changelog.d/T-9.added.md:0: ", r"regular file|folder|directory")
        tree = Tree(self)
        os.mkfifo(str(tree.dir / "T-9.fixed.md"))
        self.refused_tree(tree, "changelog.d/T-9.fixed.md:0: ", r"regular file")
        tree = Tree(self)
        os.rename(str(tree.dir), str(tree.root / "real.d"))
        os.symlink("real.d", str(tree.dir))
        self.refused_tree(tree, "changelog.d:0: ", r"link")
        tree = Tree(self)
        (tree.dir / "README.md").unlink()
        tree.dir.rmdir()
        self.refused_tree(tree, "changelog.d:0: ", r"missing|no such|not found")
        tree = Tree(self)
        (tree.dir / "README.md").unlink()
        self.refused_tree(tree, "changelog.d/README.md:0: ", r"missing")

    def refused_tree(self, tree, prefix, reason):
        result = tree.run("--check")
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        found = self.findings(result)
        self.assertTrue(any(f.startswith(prefix) for f in found), found)
        self.assertRegex(" ".join(found).lower(), reason)

    def test_usage_errors_exit_2(self):
        tree = Tree(self)
        for args in ([], ["--check", "--collect"], ["--bogus"], ["--check", "extra"],
                     ["--check", "--root", str(tree.root / "nowhere")]):
            with self.subTest(args=args):
                self.assertEqual(2, run(*args).returncode)


class CollectTest(unittest.TestCase):
    def collect(self, tree):
        result = tree.run("--collect")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.lint(tree)
        return tree.changelog()

    def lint(self, tree):
        result = subprocess.run([sys.executable, str(MDLINT), str(tree.root / "CHANGELOG.md")], cwd=ROOT,
                                text=True, capture_output=True)
        self.assertEqual(0, result.returncode, result.stdout)

    def test_bullets_in_order_after_the_old_ones(self):
        tree = Tree(self, fragments={
            "T-10.added.md": "- Ten (T-10).\n",
            "T-9.added.md": "- Nine a (T-9).\n- Nine b (T-9).\n",
            "T-3b.added.md": "- Three b (T-3b).\n",
            "T-3.added.md": "- Three (T-3).\n",
            "T-2.fixed.md": "- Two fixed (T-2).\n",
        })
        expected = BASE.replace("- Old added (T-1).\n", "- Old added (T-1).\n- Three (T-3).\n- Three b (T-3b).\n"
                                "- Nine a (T-9).\n- Nine b (T-9).\n- Ten (T-10).\n", 1)
        expected = expected.replace("- Old fixed (T-2).\n", "- Old fixed (T-2).\n- Two fixed (T-2).\n", 1)
        self.assertEqual(expected, self.collect(tree))
        self.assertEqual(["README.md"], tree.names())
        self.assertEqual(README, (tree.dir / "README.md").read_text(encoding="utf-8"))

    def test_missing_headings_are_created_at_their_place(self):
        tree = Tree(self, fragments={"T-5.changed.md": "- Changed (T-5).\n", "T-6.removed.md": "- Removed (T-6).\n"})
        expected = BASE.replace("### Fixed\n", "### Changed\n\n- Changed (T-5).\n\n### Fixed\n", 1)
        removed = "- Old fixed (T-2).\n\n### Removed\n\n- Removed (T-6).\n"
        expected = expected.replace("- Old fixed (T-2).\n", removed, 1)
        self.assertEqual(expected, self.collect(tree))

    def test_added_before_the_first_existing_heading(self):
        log = "# Changelog\n\n## [Unreleased]\n\n### Fixed\n\n- F (T-1).\n\n## [0.1.0]\n\n### Added\n\n- Old (T-0).\n"
        tree = Tree(self, log, {"T-2.added.md": "- A (T-2).\n"})
        expected = log.replace("### Fixed\n", "### Added\n\n- A (T-2).\n\n### Fixed\n", 1)
        self.assertEqual(expected, self.collect(tree))

    def test_a_new_heading_goes_before_another_subsection(self):
        log = ("# Changelog\n\n## [Unreleased]\n\nWhat is next.\n\n### Known limits\n\n- L (T-1).\n\n"
               "## [0.1.0]\n\n### Fixed\n\n- Old (T-0).\n")
        tree = Tree(self, log, {"T-2.fixed.md": "- F (T-2).\n", "T-3.added.md": "- A (T-3).\n"})
        expected = log.replace("### Known limits\n", "### Added\n\n- A (T-3).\n\n### Fixed\n\n- F (T-2).\n\n"
                               "### Known limits\n", 1)
        self.assertEqual(expected, self.collect(tree))
        log = "# Changelog\n\n## [Unreleased]\n\n### Added\n\n- A (T-1).\n\n### Known limits\n\n- L (T-1).\n"
        tree = Tree(self, log, {"T-2.removed.md": "- R (T-2).\n"})
        self.assertEqual(log.replace("### Known limits\n", "### Removed\n\n- R (T-2).\n\n### Known limits\n", 1),
                         self.collect(tree))

    def test_an_empty_unreleased_section(self):
        for log, expected in [
            ("# Changelog\n\n## [Unreleased]\n\n## [0.1.0]\n\n- Old.\n",
             "# Changelog\n\n## [Unreleased]\n\n### Fixed\n\n- F (T-2).\n\n## [0.1.0]\n\n- Old.\n"),
            ("# Changelog\n\n## [Unreleased]\n## [0.1.0]\n\n- Old.\n",
             "# Changelog\n\n## [Unreleased]\n\n### Fixed\n\n- F (T-2).\n\n## [0.1.0]\n\n- Old.\n"),
            ("# Changelog\n\n## [Unreleased]\n", "# Changelog\n\n## [Unreleased]\n\n### Fixed\n\n- F (T-2).\n"),
            ("# Changelog\n\n## [Unreleased]\n\n### Fixed\n",
             "# Changelog\n\n## [Unreleased]\n\n### Fixed\n\n- F (T-2).\n"),
            ("# Changelog\n\n## [Unreleased]\n\n### Fixed\n\n## [0.1.0]\n",
             "# Changelog\n\n## [Unreleased]\n\n### Fixed\n\n- F (T-2).\n\n## [0.1.0]\n"),
        ]:
            with self.subTest(log=log):
                tree = Tree(self, log, {"T-2.fixed.md": "- F (T-2).\n"})
                self.assertEqual(expected, self.collect(tree))

    def test_the_real_changelog_on_a_copy(self):
        tree = Tree(self, changelog=None, fragments={
            "T-50.added.md": "- New (T-50).\n", "T-51.changed.md": "- Changed (T-51).\n",
            "T-52.fixed.md": "- Fixed (T-52).\n", "T-53.removed.md": "- Removed (T-53).\n"})
        writable_copy(ROOT / "CHANGELOG.md", tree.root / "CHANGELOG.md")
        tree.commit()
        before = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        after = self.collect(tree)
        self.assertEqual(before, (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        head, unreleased, rest = re.split(r"(?m)^(## \[Unreleased\]\n[\s\S]*?)(?=^## )", before, maxsplit=1)
        self.assertTrue(after.startswith(head) and after.endswith(rest))
        new = after[len(head):len(after) - len(rest)]
        self.assertEqual(["### Added", "### Changed", "### Fixed", "### Removed"], re.findall(r"(?m)^### .*$", new))
        for line in ("- New (T-50).", "- Changed (T-51).", "- Fixed (T-52).", "- Removed (T-53)."):
            self.assertEqual(1, new.count(line + "\n"))
        dropped = [line for line in unreleased.splitlines() if line not in new.splitlines()]
        self.assertEqual([], dropped)
        self.assertEqual(["README.md"], tree.names())

    def test_headings_in_code_blocks_are_no_headings(self):
        log = ("# Changelog\n\nThe format:\n\n```markdown\n## [0.0.1]\n\n### Fixed\n```\n\n## [Unreleased]\n\n"
               "Example:\n\n~~~text\n## [0.0.0]\n### Fixed\n~~~\n\n### Added\n\n- A (T-1).\n\n## [0.1.0]\n\n- Old.\n")
        tree = Tree(self, log, {"T-2.fixed.md": "- F (T-2).\n"})
        expected = log.replace("- A (T-1).\n", "- A (T-1).\n\n### Fixed\n\n- F (T-2).\n", 1)
        self.assertEqual(expected, self.collect(tree))
        self.assertEqual(["README.md"], tree.names())

    def in_process(self, tree):
        """Run --collect in this process (so a test can act between its steps): (exit code, stdout)."""
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = self.module.main(["--collect", "--root", str(tree.root)])
        return code, out.getvalue()

    def setUp(self):
        self.module = load()

    def test_a_fragment_written_again_after_the_publish_is_kept(self):
        tree = Tree(self, BASE, {"T-5.added.md": "- Five (T-5).\n", "T-6.fixed.md": "- Six (T-6).\n"})
        real = os.replace

        def replace(src, dst, **kwargs):
            real(src, dst, **kwargs)
            if dst == "CHANGELOG.md":
                new = tree.root / "new.tmp"
                new.write_text("- Five again (T-5).\n", encoding="utf-8")
                real(str(new), str(tree.dir / "T-5.added.md"))

        with mock.patch.object(self.module.os, "replace", replace):
            code, out = self.in_process(tree)
        self.assertEqual((0, ""), (code, out))
        self.assertIn("- Old added (T-1).\n- Five (T-5).\n", tree.changelog())
        self.assertNotIn("Five again", tree.changelog())
        self.assertEqual(["README.md", "T-5.added.md"], tree.names())
        self.assertEqual("- Five again (T-5).\n", (tree.dir / "T-5.added.md").read_text(encoding="utf-8"))

    def test_a_fragment_replaced_before_the_claim_is_refused(self):
        tree = Tree(self, BASE, {"T-5.added.md": "- Five (T-5).\n", "T-6.fixed.md": "- Six (T-6).\n"})
        real = self.module.merged

        def merged(*args):
            new = tree.root / "new.tmp"
            new.write_text("- Five again (T-5).\n", encoding="utf-8")
            os.replace(str(new), str(tree.dir / "T-5.added.md"))
            return real(*args)

        before = tree.snapshot()
        with mock.patch.object(self.module, "merged", merged):
            code, out = self.in_process(tree)
        self.assertEqual(1, code, out)
        self.assertIn("T-5.added.md", out)
        expected = (before[0], before[1])
        expected[0]["T-5.added.md"] = "- Five again (T-5).\n".encode("utf-8")
        self.assertEqual(expected, tree.snapshot())
        self.assertEqual(["README.md", "T-5.added.md", "T-6.fixed.md"], tree.names())

    def test_a_failed_publish_gives_the_fragments_back(self):
        tree = Tree(self, BASE, {"T-5.added.md": "- Five (T-5).\n", "T-6.fixed.md": "- Six (T-6).\n"})
        real = os.replace

        def replace(src, dst, **kwargs):
            if dst == "CHANGELOG.md":
                raise OSError(28, "No space left on device")
            return real(src, dst, **kwargs)

        before = tree.snapshot()
        with mock.patch.object(self.module.os, "replace", replace):
            code, out = self.in_process(tree)
        self.assertEqual(1, code, out)
        self.assertEqual(before, tree.snapshot())
        self.assertEqual(["README.md", "T-5.added.md", "T-6.fixed.md"], tree.names())
        self.assertEqual([".git", "CHANGELOG.md", "changelog.d"], sorted(os.listdir(str(tree.root))))

    def test_no_fragments_changes_nothing(self):
        for log in (BASE, "# Changelog\n\n## [Unreleased]\n", "odd\r\n## [Unreleased]\r\n\r\n\r\n", "no end"):
            with self.subTest(log=log):
                tree = Tree(self, log)
                path = tree.root / "CHANGELOG.md"
                os.utime(str(path), (1, 1))
                before = tree.snapshot()
                result = tree.run("--collect")
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                self.assertEqual(before, tree.snapshot())
                self.assertEqual(1, int(path.stat().st_mtime))

    def test_refusals_write_nothing(self):
        good = {"T-1.added.md": "- A (T-1).\n", "T-2.fixed.md": "- F (T-2).\n"}
        cases = [
            ("a bad fragment", BASE, dict(good, **{"T-3.fixed.md": "- F (T-4).\n"})),
            ("a bad name", BASE, dict(good, **{"T-3.misc.md": "- F (T-3).\n"})),
            ("no Unreleased", BASE.replace("## [Unreleased]", "## [Next]"), good),
            ("Unreleased in a line", BASE.replace("## [Unreleased]", "Text ## [Unreleased]"), good),
            ("Unreleased only in a code block", BASE.replace("## [Unreleased]", "```markdown\n## [Unreleased]\n```"),
             good),
            ("Unreleased only in a tilde block", BASE.replace("## [Unreleased]", "~~~\n## [Unreleased]\n~~~"), good),
            ("Unreleased in an unclosed block", BASE.replace("## [Unreleased]", "````\n## [Unreleased]"), good),
            ("a name ending in a newline", BASE, dict(good, **{"T-3.added.md\n": "- A (T-3).\n"})),
            # Round 3 (Claude, 2026-12-18): the line ## [Unreleased] exactly once, as a whole line.
            ("Unreleased twice, one in a code block",
             BASE.replace("## [Unreleased]", "```markdown\n## [Unreleased]\n```\n\n## [Unreleased]"), good),
            ("Unreleased twice, one in an HTML comment",
             BASE.replace("## [Unreleased]", "<!--\n## [Unreleased]\n-->\n\n## [Unreleased]"), good),
            ("Unreleased only in an HTML comment", BASE.replace("## [Unreleased]", "<!--\n## [Unreleased]\n-->"), good),
            ("Unreleased with a trailing space", BASE.replace("## [Unreleased]", "## [Unreleased] "), good),
            ("Unreleased twice", BASE.replace("## [Unreleased]", "## [Unreleased]\n\n## [Unreleased]"), good),
        ]
        for label, log, fragments in cases:
            with self.subTest(label):
                tree = Tree(self, log, fragments)
                before = tree.snapshot()
                result = tree.run("--collect")
                self.assertEqual(1, result.returncode, result.stdout + result.stderr)
                self.assertEqual(before, tree.snapshot())
                self.assertEqual(sorted(["README.md"] + list(fragments)), tree.names())

    def test_a_checkout_that_is_not_clean_is_refused_and_nothing_is_written(self):
        # Round 3 (Claude, 2026-12-18): collect refuses when git status shows CHANGELOG.md or changelog.d/ changed
        # or untracked, and outside a git checkout. A writer during collect is the stated limit.
        good = {"T-1.added.md": "- A (T-1).\n", "T-2.fixed.md": "- F (T-2).\n"}
        changes = {
            "CHANGELOG.md changed": lambda tree: (tree.root / "CHANGELOG.md").write_text(BASE + "\n- x\n"),
            "an untracked fragment": lambda tree: tree.put("T-3.added.md", "- C (T-3).\n"),
            "a changed fragment": lambda tree: tree.put("T-1.added.md", "- A2 (T-1).\n"),
            "a deleted fragment": lambda tree: (tree.dir / "T-2.fixed.md").unlink(),
            "an untracked other file": lambda tree: (tree.dir / "notes.txt").write_text("x\n"),
            "a changed README": lambda tree: tree.put("README.md", README + "More.\n"),
            "no git checkout": lambda tree: shutil.rmtree(str(tree.root / ".git")),
        }
        for label, change in changes.items():
            with self.subTest(label):
                tree = Tree(self, BASE, good)
                change(tree)
                if label == "an untracked other file":
                    (tree.dir / "notes.txt").unlink()
                    (tree.dir / "T-9.added.md").write_text("- N (T-9).\n")
                    tree.git("add", "-A")
                    tree.git("-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "x")
                    (tree.root / "other.txt").write_text("x\n")  # outside both: does not count
                    self.assertEqual(0, tree.run("--collect").returncode)
                    continue
                before = tree.snapshot()
                result = tree.run("--collect")
                self.assertEqual(1, result.returncode, result.stdout + result.stderr)
                self.assertRegex(result.stdout + result.stderr, r"clean|git")
                self.assertEqual(before, tree.snapshot())

    def test_the_only_fragment_deleted_but_not_committed_is_refused(self):
        # Codex T-42.r3, Claude's decision (2026-12-18): collect checks the clean checkout first, before it looks for
        # fragments, so a fragment deleted but not committed refuses instead of ending with 0 on "no fragments".
        tree = Tree(self, BASE, {"T-1.added.md": "- A (T-1).\n"})
        (tree.dir / "T-1.added.md").unlink()
        before = tree.snapshot()
        result = tree.run("--collect")
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertIn("clean", result.stdout + result.stderr)
        self.assertEqual(before, tree.snapshot())

    def test_links_are_refused_and_nothing_is_written(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        target = Path(outside.name) / "CHANGELOG.md"
        target.write_text(BASE, encoding="utf-8")
        tree = Tree(self, None, {"T-1.added.md": "- A (T-1).\n"})
        os.symlink(str(target), str(tree.root / "CHANGELOG.md"))
        result = tree.run("--collect")
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertEqual(BASE, target.read_text(encoding="utf-8"))
        self.assertTrue((tree.root / "CHANGELOG.md").is_symlink())
        self.assertEqual(["README.md", "T-1.added.md"], tree.names())
        fragment = Path(outside.name) / "T-2.fixed.md"
        fragment.write_text("- F (T-2).\n", encoding="utf-8")
        tree = Tree(self, BASE, {"T-1.added.md": "- A (T-1).\n"})
        os.symlink(str(fragment), str(tree.dir / "T-2.fixed.md"))
        before = tree.snapshot()
        result = tree.run("--collect")
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertEqual(before, tree.snapshot())
        self.assertTrue(fragment.exists() and (tree.dir / "T-2.fixed.md").is_symlink())
        self.assertEqual(sorted(os.listdir(outside.name)), ["CHANGELOG.md", "T-2.fixed.md"])


if __name__ == "__main__":
    unittest.main()
