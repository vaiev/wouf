"""Checks of the optional extras (extras/: example bots and connectors, skills, tools), which no release archive
holds: the README table, skill frontmatter, no private or retired references, Markdown form. The module skips when
the folder is absent, and no other test reads it, so the pack suite passes without extras/. The tools' own tests
run in their own CI job (WOUF_EXTRAS_TOOLS=1), not in the pack suite."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import tomllib
except ImportError:
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env, writable_copy  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EXTRAS = ROOT / "extras"
SKILLS = sorted(p.parent for p in (EXTRAS / "skills").glob("*/SKILL.md"))
# Each tool's own test folder, run in a child process so its module names and environment stay apart.
TOOL_TESTS = ("extras/tools/hub", "extras/tools/control-mcp/tests", "extras/tools/companion")
TOOLS = ("companion", "control-mcp", "hub", "local-runner")
BOTS = ("ops", "research", "tester", "writer")
CONNECTORS = ("context7", "github", "memory", "playwright")
# The entries that call a service outside the team's own machines when they are used.
OUTSIDE = {"connectors/context7.md", "connectors/github.md"}

# Documentation and loopback ranges only (RFC 5737, loopback).
ALLOWED_NETS = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "127.0.0.0/8")]
IPV4 = re.compile(r"(?<![\d.])(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})(?![\d.])")
# Retired repositories, the SideComputer and lead-kit setups, private host names.
FORBIDDEN = re.compile(
    r"vaiev/(?:skills|mcp|guardrails)|lead-kit|side ?computer|"
    r"(?<![\w.-])(?!(?:host\.docker\.internal|host\.containers\.internal)(?![\w-]|\.[\w-]))"
    r"[\w-]+(?:\.[\w-]+)*\.(?:internal|lan|corp|home\.arpa)\b",
    re.IGNORECASE,
)


def extras_files():
    for path in EXTRAS.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts:
            yield path


def frontmatter(text: str) -> dict:
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        return {}
    fields, key = {}, None
    for line in match.group(1).splitlines():
        if re.match(r"^\w[\w-]*:", line):
            key, _, value = line.partition(":")
            fields[key] = value.strip().lstrip(">-").strip()
        elif key:
            fields[key] = (fields[key] + " " + line.strip()).strip()
    return fields


def setUpModule() -> None:
    if not EXTRAS.is_dir():
        raise unittest.SkipTest("no extras/ folder here: a release archive or a pack alone holds none")
    isolate_wouf_env()


def table_rows(readme: str) -> dict:
    """{link target: the row's cells} of every table row of the README that links an entry."""
    rows = {}
    for line in readme.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        link = re.match(r"\[[^\]]+\]\(([^)]+)\)$", cells[0]) if line.startswith("|") else None
        if link:
            rows[link.group(1)] = cells
    return rows


class ExtrasLayoutTest(unittest.TestCase):
    def setUp(self) -> None:
        self.readme = (EXTRAS / "README.md").read_text(encoding="utf-8")
        self.rows = table_rows(self.readme)

    def test_the_extras_hold_bots_connectors_skills_and_tools(self) -> None:
        self.assertEqual(sorted(p.stem for p in (EXTRAS / "bots").glob("*.md")), list(BOTS))
        self.assertEqual(sorted(p.stem for p in (EXTRAS / "connectors").glob("*.md") if p.name != "README.md"),
                         list(CONNECTORS))
        self.assertEqual(len(SKILLS), 6)
        self.assertEqual(sorted(p.name for p in (EXTRAS / "tools").iterdir() if p.is_dir()), list(TOOLS))
        for tool in TOOLS:
            self.assertTrue((EXTRAS / "tools" / tool / "README.md").is_file(), tool)
        self.assertEqual(sorted(p.name for p in EXTRAS.iterdir()), ["README.md", "bots", "connectors", "skills", "tools"])

    def test_the_old_places_are_gone(self) -> None:
        for old in ("catalog", ".agents/bots", ".agents/connectors"):
            self.assertFalse((ROOT / old).exists(), old)

    def test_every_skill_has_name_and_description(self) -> None:
        for skill in SKILLS:
            fields = frontmatter((skill / "SKILL.md").read_text(encoding="utf-8"))
            self.assertEqual(fields.get("name"), skill.name, f"{skill.name}: frontmatter name")
            self.assertTrue(fields.get("description"), f"{skill.name}: frontmatter description")

    def test_the_readme_table_names_every_entry_once(self) -> None:
        entries = [f"bots/{name}.md" for name in BOTS] + [f"connectors/{name}.md" for name in CONNECTORS] \
            + [f"skills/{skill.name}/SKILL.md" for skill in SKILLS] + [f"tools/{name}/README.md" for name in TOOLS]
        self.assertEqual(sorted(self.rows), sorted(entries))
        for target in entries:
            with self.subTest(entry=target):
                self.assertTrue((EXTRAS / target).is_file())
                self.assertEqual(self.readme.count(f"]({target})"), 1)

    def test_every_row_says_from_which_release_it_works_and_whether_it_calls_out(self) -> None:
        head = "| Entry | What it is | Works with WOUF from | Calls an outside service |"
        self.assertEqual(self.readme.count(head), 4)  # one table per kind
        for target, cells in self.rows.items():
            with self.subTest(entry=target):
                self.assertEqual(len(cells), 4)
                self.assertTrue(cells[1])
                self.assertEqual(cells[2], "0.2.6")
                self.assertEqual(cells[3].split(":")[0], "yes" if target in OUTSIDE else "no")

    def test_an_entry_that_calls_out_names_the_service(self) -> None:
        for target, host in (("connectors/context7.md", "mcp.context7.com"),
                             ("connectors/github.md", "api.githubcopilot.com")):
            with self.subTest(entry=target):
                self.assertIn(host, self.rows[target][3])
                self.assertIn(host, (EXTRAS / target).read_text(encoding="utf-8"))

    def test_the_example_connectors_pin_what_they_install(self) -> None:
        for name in CONNECTORS:
            text = (EXTRAS / "connectors" / f"{name}.md").read_text(encoding="utf-8")
            with self.subTest(connector=name):
                self.assertNotIn("@latest", text)
                for package in re.findall(r'"(@[\w.-]+/[\w.-]+[^"]*)"', text):
                    self.assertRegex(package, r"@[0-9]+\.[0-9]+\.[0-9]+$", package)
        playwright = (EXTRAS / "connectors" / "playwright.md").read_text(encoding="utf-8")
        self.assertRegex(playwright, r"(?m)^install: npx -y playwright@[0-9][\w.-]* install --with-deps chromium$")

    def test_every_example_connector_is_complete(self) -> None:
        for name in CONNECTORS:
            text = (EXTRAS / "connectors" / f"{name}.md").read_text(encoding="utf-8")
            fields = frontmatter(text)
            with self.subTest(connector=name):
                self.assertEqual(fields.get("name"), name)
                for key in ("secrets", "install", "access"):
                    self.assertIn(key, fields)
                block = re.search(r"```json\n(.*?)\n```", text, re.S)
                self.assertIsNotNone(block)
                server = json.loads(block.group(1))
                self.assertIn(server["transport"], ("stdio", "http"))
                self.assertIn("command" if server["transport"] == "stdio" else "url", server)

    def test_every_example_bot_names_only_example_connectors(self) -> None:
        for name in BOTS:
            fields = frontmatter((EXTRAS / "bots" / f"{name}.md").read_text(encoding="utf-8"))
            with self.subTest(bot=name):
                self.assertEqual(fields.get("id"), name)
                self.assertEqual(fields.get("status"), "available")
                self.assertTrue((ROOT / ".agents" / "roles" / f"{fields.get('role')}.md").is_file())
                for connector in re.split(r"[,\s]+", fields.get("connectors", "")):
                    self.assertIn(connector, (*CONNECTORS, "none"))

    def test_the_pack_does_not_load_the_extras(self) -> None:
        for path in (ROOT / ".agents").rglob("*"):
            if path.is_file() and path.suffix in (".md", ".py", ".ini", ""):
                try:
                    text = path.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue
                self.assertNotIn("catalog/", text, f"{path.relative_to(ROOT)} refers to the old catalog")
                if path.suffix == ".py":  # a helper may name the folder in a hint; it never opens it
                    self.assertIsNone(re.search(r"""["']extras["']|extras/[a-z]""", text), str(path.relative_to(ROOT)))

    def test_no_other_test_reads_the_extras(self) -> None:
        # The pack suite passes with extras/ deleted: only this module opens the folder, test_state_cmd.py, which
        # skips its showcase (the companion renders a moved-in epic) when the folder is absent, and test_pack.py,
        # whose link check passes over links into the absent folder. CI runs the suite's readers without it.
        for path in sorted((ROOT / "tests").glob("*.py")):
            if path.name not in (Path(__file__).name, "test_state_cmd.py", "test_pack.py"):
                with self.subTest(test=path.name):
                    self.assertIsNone(re.search(r"""/\s*["']extras["'/]|["'/]extras/""",
                                                path.read_text(encoding="utf-8")))

    def test_no_release_archive_holds_the_extras(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import release_pack
        finally:
            sys.path.pop(0)
        for path in (*release_pack.PATHS, *release_pack.OPTIONAL):
            self.assertNotEqual(path.split("/")[0], "extras")
            self.assertFalse((ROOT / path / "bots").exists() or (ROOT / path / "connectors").exists(), path)


class ExtrasLeakTest(unittest.TestCase):
    def test_only_documented_container_hostnames_are_allowed(self) -> None:
        for host in ("host.docker.internal", "host.containers.internal"):
            with self.subTest(host=host):
                self.assertIsNone(FORBIDDEN.search(host))
        for host in ("foo.internal", "foo.lan", "foo.corp", "foo.home.arpa",
                     "other.host.docker.internal", "host.docker.internal.evil.internal"):
            with self.subTest(host=host):
                self.assertIsNotNone(FORBIDDEN.search(host))

    def test_no_private_hosts_addresses_or_retired_repos(self) -> None:
        for path in extras_files():
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            name = path.relative_to(ROOT)
            found = FORBIDDEN.search(text)
            self.assertIsNone(found, f"{name}: {found and found.group(0)}")
            for match in IPV4.findall(text):
                try:
                    ip = ipaddress.ip_address(match)
                except ValueError:
                    continue
                self.assertTrue(any(ip in net for net in ALLOWED_NETS), f"{name}: address {match}")


@unittest.skipUnless(os.environ.get("WOUF_EXTRAS_TOOLS") == "1",
                     "the tools' own tests run in the extras CI job (WOUF_EXTRAS_TOOLS=1), not in the pack suite")
class ExtrasToolTests(unittest.TestCase):
    def test_tool_tests_pass(self) -> None:
        for folder in TOOL_TESTS:
            with self.subTest(tool=folder):
                result = subprocess.run(
                    [sys.executable, "-m", "unittest", "discover", "-s", folder],
                    cwd=ROOT, capture_output=True, text=True, timeout=300,
                )
                self.assertEqual(result.returncode, 0, result.stderr[-2000:])
                self.assertIn("Ran ", result.stderr)


LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")
HEADING = re.compile(r"^#{1,6}\s")
FENCE = re.compile(r"^\s*(?:```|~~~)")
UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")


def markdown_block_problems(text: str) -> list[str]:
    """Blank lines around headings, lists, fences and tables, and table cell counts (the markdownlint rules MD022, MD031, MD032, MD056, MD058 that CI runs)."""
    lines = text.split("\n")
    start = 0
    if lines and lines[0] == "---":
        start = lines.index("---", 1) + 1
    problems, fence, table_cells = [], None, None
    for i in range(start, len(lines)):
        line = lines[i]
        prev = lines[i - 1] if i > start else ""
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        where = f"line {i + 1}"
        if fence:
            if FENCE.match(line) and line.strip().startswith(fence):
                fence = None
                if nxt.strip():
                    problems.append(f"{where}: code fence not followed by a blank line")
            continue
        if FENCE.match(line):
            fence = line.strip()[:3]
            if prev.strip():
                problems.append(f"{where}: code fence not preceded by a blank line")
        elif HEADING.match(line):
            if prev.strip():
                problems.append(f"{where}: heading not preceded by a blank line")
            if nxt.strip():
                problems.append(f"{where}: heading not followed by a blank line")
        elif LIST_ITEM.match(line):
            if prev.strip() and not (LIST_ITEM.match(prev) or prev.startswith(" ")):
                problems.append(f"{where}: list not preceded by a blank line")
        elif line.startswith("|"):
            if prev.strip() and not prev.startswith("|"):
                problems.append(f"{where}: table not preceded by a blank line")
            if nxt.strip() and not nxt.startswith("|"):
                problems.append(f"{where}: table not followed by a blank line")
            pipes = len(UNESCAPED_PIPE.findall(line))
            if not prev.startswith("|"):
                table_cells = pipes
            elif pipes != table_cells:
                problems.append(f"{where}: {pipes} unescaped pipes, header has {table_cells}")
        elif line.strip() and not line.startswith(" ") and LIST_ITEM.match(prev):
            problems.append(f"{where}: list not followed by a blank line")
    return problems


class ExtrasMarkdownTest(unittest.TestCase):
    def test_blocks_are_separated_and_tables_are_well_formed(self) -> None:
        for path in sorted(EXTRAS.rglob("*.md")):
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertEqual(markdown_block_problems(path.read_text(encoding="utf-8")), [])

    def test_the_checker_flags_what_markdownlint_flags(self) -> None:
        self.assertEqual(markdown_block_problems("text\n## A\n\nmore\n"), ["line 2: heading not preceded by a blank line"])
        self.assertTrue(markdown_block_problems("text\n- item\n"))
        self.assertTrue(markdown_block_problems("| a | b |\n|---|---|\n| x | y | z |\n").__len__())
        self.assertEqual(markdown_block_problems("| a | b |\n|---|---|\n| `x\\|y` | z |\n"), [])


# The launcher in the control-mcp README must work from the project root, where the agent CLI starts the server.
CONTROL_README = EXTRAS / "tools" / "control-mcp" / "README.md"


class ExtrasLauncherTest(unittest.TestCase):
    def test_the_documented_paths_resolve_from_the_project_root(self) -> None:
        text = CONTROL_README.read_text(encoding="utf-8")
        for command in (
            "cp -r extras/tools/control-mcp control-mcp",
            "python3 -m venv control-mcp/.venv",
            "cp control-mcp/control.example.toml control-mcp/control.toml",
        ):
            self.assertIn(command, text)
        block = re.search(r"```json\n(.*?)\n```", text, re.DOTALL)
        self.assertIsNotNone(block, "the README shows the launcher as JSON")
        server = json.loads(block.group(1))["mcpServers"]["control"]
        with tempfile.TemporaryDirectory() as project:
            root = Path(project)
            writable_copy(EXTRAS / "tools" / "control-mcp", root / "control-mcp",
                          ignore=shutil.ignore_patterns("__pycache__", "tests"))
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", "control-mcp/.venv"],
                           cwd=root, check=True, capture_output=True)
            shutil.copy(root / "control-mcp" / "control.example.toml", root / "control-mcp" / "control.toml")
            self.assertTrue((root / server["command"]).is_file(), server["command"])
            self.assertTrue((root / server["args"][0]).is_file(), server["args"][0])
            config = root / server["env"]["CONTROL_CONFIG"]
            self.assertTrue(config.is_file(), config)
            if tomllib is None:
                self.skipTest("needs tomllib (Python 3.11+) or tomli")
            check ="import os, sys; sys.path.insert(0, 'control-mcp'); import control_core as cc; cc.load(os.environ['CONTROL_CONFIG'])"
            loaded = subprocess.run([sys.executable, "-I", "-c", check], cwd=root, capture_output=True, text=True,
                                    env={"CONTROL_CONFIG": server["env"]["CONTROL_CONFIG"], "PATH": os.environ.get("PATH", "")})
            self.assertEqual(loaded.returncode, 0, loaded.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
