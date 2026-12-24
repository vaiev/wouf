"""The guide page "Models behind your own door" (docs/guide/models.md): every config block of the page, with stand-in
values for its placeholders, loaded through WOUF's own checks: the config reader (core.config), the run's host list
(flow.prepare_egress), the key route (keyroute.key_route, keyroute.key_plan with the run's command line) and team
doctor with a stand-in CLI. A block the code would refuse fails here, and so does a block that weakens a boundary
when it is copied without reading: a model or login host on the :3128 list of a routed run, a login where a key route
is meant, network = bridge or host mode, a key route to a private pair that [egress] private does not name, or a run
whose list holds a vendor's built-in model hosts beside the endpoint the block chose. No test calls a real endpoint:
the secret store, bwrap and the CLIs are stand-ins, and doctor's connection to the parent is a stub.

Every address is built from integers (tests/test_pack.py scans every file for literals); every value is a dummy."""

from __future__ import annotations

import configparser
import contextlib
import io
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from test_readme_claims import BANNED as WORDS, DASHES, NEVER  # noqa: E402
from test_site_examples import BANNED  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents" / "bin"))
from teamlib import bwrap, core, engine, flow, keyroute, run, status  # noqa: E402,F401 (bwrap plugs into keyroute.START)

PAGE = ROOT / "docs" / "guide" / "models.md"
SHIPPED = ROOT / ".agents" / "team" / "config.ini"
SOURCES = ROOT / "docs" / "guide" / "SOURCES.md"
TITLE = "Models behind your own door"

GATEWAY = ".".join(map(str, (10, 20, 30, 40)))
# The stand-in value of each placeholder of the page; a placeholder not listed here fails the test.
PLACEHOLDERS = {"<gateway address>": GATEWAY, "<port>": "8443", "<gateway CA file>": "gateway-ca.pem",
                "<model id>": "stand-in-model", "<region>": "xx-test-1", "<project>": "stand-in-project",
                "<api version>": "stand-in-version", "<version>": "2.1.352", "<office proxy>": "proxy.example.org",
                "<server URL>": "http" + "://host.docker.internal:8443"}
# Stand-in stored values: no key shape.
STORE = {name: f"dummy-models-{name.lower()}-4471" for name in
         ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "AWS_BEARER_TOKEN_BEDROCK", "AZURE_OPENAI_API_KEY",
          "ANTHROPIC_AUTH_TOKEN")}
# The model and login hosts a vendor's CLI gets by default: never on the list of a run that chose another endpoint.
VENDOR_HOSTS = {host for hosts in engine.EGRESS_NEEDS.values() for host in hosts.split()}


def setUpModule() -> None:
    isolate_wouf_env()


def sections() -> list:
    """(heading, text) of each second-level section of the page."""
    parts = re.split(r"(?m)^## ", PAGE.read_text(encoding="utf-8"))[1:]
    return [(part.split("\n", 1)[0], part) for part in parts]


def fences(text: str, language: str) -> list:
    return re.findall(r"(?ms)^```" + language + r"\n(.*?)^```$", text)


def blocks(language: str = "ini") -> list:
    """(section heading, block text) of every fenced block of that language on the page, in order."""
    return [(heading, block) for heading, text in sections() for block in fences(text, language)]


def fill(text: str) -> str:
    for placeholder, value in PLACEHOLDERS.items():
        text = text.replace(placeholder, value)
    left = re.findall(r"<[^>\n]*>", text)
    assert not left, f"placeholders without a stand-in value: {left}"
    return text


def runner_of_block(block: str) -> list:
    return re.findall(r"(?m)^\[runner\.([a-z0-9-]+)\]$", block)


def runner_of(block: str) -> str:
    """The one runner a block sets ([runner.X]); claude, the shipped first runner, for a block that sets none."""
    named = re.findall(r"(?m)^\[runner\.([a-z0-9-]+)\]$", block)
    assert len(named) <= 1, f"a block sets one runner: {named}"
    return named[0] if named else "claude"


class Team:
    """A throwaway project with the shipped config.ini and one block of the page on top of it, read by core.config,
    with stand-ins for the proxies' files, bwrap, systemd-run and the agent CLIs."""

    def __init__(self, case: unittest.TestCase, block: str, *extras: str) -> None:
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        team = root / ".agents" / "team"
        (root / ".agents" / "tools").mkdir(parents=True)
        team.mkdir(parents=True)
        for name in ("egress_proxy.py", "key_proxy.py"):
            (root / ".agents" / "tools" / name).write_text("# stand-in\n")
        (root / PLACEHOLDERS["<gateway CA file>"]).write_text("stand-in CA\n")
        self.block = fill(block)
        merged = configparser.ConfigParser(interpolation=None)
        merged.read(SHIPPED, encoding="utf-8")
        merged.read_string(self.block)  # one read per source: a block's sections go on top of the shipped ones
        for extra in extras:  # each its own source, read in order on top
            merged.read_string(fill(extra))
        with (team / "config.ini").open("w", encoding="utf-8") as handle:
            merged.write(handle)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        programs = {"bwrap": 'if [ "$1" = --version ]; then echo "bubblewrap 0.8.0"; exit; fi\nexit 0',
                    "systemd-run": "exit 0", "claude": "echo '2.1.352 (Claude Code)'", "codex": "echo 'codex-cli 0.179.0'"}
        for name, body in programs.items():
            (bin_dir / name).write_text("#!/bin/sh\n" + body + "\n")
            (bin_dir / name).chmod(0o755)
        env = patch.dict(os.environ, {"HOME": str(root), "WOUF_TEAM_DIR": str(team),
                                      "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", "")})
        env.start()
        case.addCleanup(env.stop)
        saved = core.PROJECT
        core.PROJECT = root
        case.addCleanup(setattr, core, "PROJECT", saved)
        self.ini = core.config()
        self.runner = runner_of(self.block)
        self.mode = core.get(self.ini, "environment", "mode")  # the block's mode, as team run passes it

    def egress(self) -> dict:
        o, decl = {"--egress": "", "--brief": None, "task": "T-1"}, {"id": "worker"}
        with contextlib.redirect_stderr(io.StringIO()):
            return flow.prepare_egress(self.ini, o, decl, self.mode, self.runner)

    def argv(self) -> list:
        section = f"runner.{self.runner}"
        command = core.get(self.ini, section, "command")
        model = core.get(self.ini, section, "strong")
        with contextlib.redirect_stderr(io.StringIO()):
            return run.prepare_argv(self.ini, section, command, "do the task", "/bot/tasks/T-1", model, "high", [])[0]

    def plan(self) -> dict | None:
        """keyroute.key_plan as team run calls it before anything is staged; a refusal stops (SystemExit)."""
        auth = core.words(core.get(self.ini, f"runner.{self.runner}", "auth"))
        found = {name: STORE[name] for name in auth if name in STORE}
        with patch.object(keyroute, "stored", lambda names: {n: STORE[n] for n in names if n in STORE}), \
                patch.object(keyroute, "register", lambda values: None), \
                contextlib.redirect_stderr(io.StringIO()):
            return keyroute.key_plan(self.ini, self.mode, self.runner, found, [], {}, self.argv())

    def doctor(self) -> tuple[int, str]:
        out = io.StringIO()
        decls = [{"id": "worker", "runner": self.runner}]
        fake_store = lambda names: {n: STORE[n] for n in names if n in STORE}  # noqa: E731

        def here(ini, current, cli, usable, built):  # the stand-in CLI asked on this computer, not in a sandbox
            done = subprocess.run([cli, "--version"], capture_output=True, text=True, check=False)
            return re.search(r"[0-9][0-9A-Za-z.+-]*", done.stdout).group(0)

        image = ({self.runner}, [])  # container mode: the team image holds the runner (no engine is asked)
        with patch.object(status, "active_bots", return_value=decls), patch.object(status, "stored", fake_store), \
                patch.object(status.socket, "create_connection", return_value=io.BytesIO()), \
                patch.object(status, "observed_version", here), patch.object(status, "image_runners", return_value=image), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = status.cmd_doctor(self.ini)
        return code, out.getvalue()


def refused(call) -> bool:
    try:
        call()
    except SystemExit:
        return True
    return False


class PageBlocksTest(unittest.TestCase):
    """Each block of the page, loaded as a team would copy it."""

    def check_block(self, heading: str, block: str, extra: str = "") -> Team:
        """Every check of one block; raises (fails) where the code refuses it or a boundary is weakened."""
        team = Team(self, block, extra)
        ini, runner = team.ini, team.runner
        self.assertEqual(core.get(ini, "environment", "network"), "egress", heading)
        self.assertIn(core.get(ini, "environment", "mode"), ("bwrap", "container"), heading)
        self.assertFalse(engine.uses_login(ini, runner), f"{heading}: a login where a key is meant")
        found = team.egress()
        allow = found["allow"]
        self.assertFalse(set(allow) & set(flow.HOST_ALIASES),
                         f"{heading}: a host alias on the ordinary list opens more than the private pair")
        if keyroute.routed(ini, runner):
            route = keyroute.key_route(ini, runner)
            plan = team.plan()
            self.assertIsNotNone(plan, heading)
            spec = {"key_proxy": plan}
            keyroute.model_host_closed(spec, allow)  # no model or login host of the runner on the :3128 list
            self.assertEqual(allow, [], f"{heading}: a routed run has nothing on its :3128 list")
            if keyroute.is_private(route):
                self.assertEqual(found["private"], [route["host"]], f"{heading}: [egress] private is the gateway's pair alone")
                self.assertNotIn(route["host"], bwrap.egress_pairs(found["private"], plan),
                                 f"{heading}: the gateway's pair goes to the key proxy alone")
        else:
            self.assertIsNone(team.plan(), heading)
            needs = core.get(ini, "egress", f"needs.{runner}")
            self.assertTrue(needs or not engine.EGRESS_NEEDS.get(Path(engine.cli_of(ini, runner) or "").name),
                            f"{heading}: without needs.{runner} the run gets the vendor's built-in hosts")
            self.assertFalse(set(allow) & VENDOR_HOSTS, f"{heading}: a vendor's built-in host is on the list")
            if engine.egress_needs(ini, runner):  # a public endpoint, its key in the bot: no private pair beside it
                self.assertEqual(found["private"], [], f"{heading}: a bot holding its key gets no private pair")
            # With the switch on, a block that keeps its key in the bot is refused, never routed elsewhere.
            on = Team(self, block, extra, "[egress]\nkeys = proxy\n")
            self.assertTrue(refused(on.plan), f"{heading}: with keys = proxy this way must be refused")
        code, out = team.doctor()
        lines = [line for line in out.splitlines() if line.startswith("fix")]
        mine = [line for line in lines if runner in line or "key proxy" in line or "egress" in line]
        self.assertEqual(mine, [], f"{heading}: team doctor names an item to fix: {mine}")
        return team

    def test_the_page_has_a_block_for_each_way(self) -> None:
        headings = [heading for heading, _ in blocks()]
        for way in ("Through your gateway", "Claude Code on Amazon Bedrock", "Codex CLI with a model provider of its own",
                    "An open model on your own server", "In an office network"):
            self.assertIn(way, headings)
        self.assertEqual(headings.count("Through your gateway"), 2, "an Anthropic-shaped and an OpenAI-shaped gateway")

    def test_every_block_passes_the_checks(self) -> None:
        """A block that sets a runner stands on its own; the office block, which sets none, goes on top of each."""
        ways = [(heading, block) for heading, block in blocks() if runner_of_block(block)]
        added = [(heading, block) for heading, block in blocks() if not runner_of_block(block)]
        for heading, block in ways:
            with self.subTest(section=heading, block=block.splitlines()[-1]):
                self.check_block(heading, block)
            for other, extra in added:
                with self.subTest(section=heading, on_top=other):
                    self.check_block(f"{heading} with {other}", block, extra)

    def test_the_gateway_blocks_are_routed_to_a_private_pair(self) -> None:
        for heading, block in blocks():
            if heading != "Through your gateway":
                continue
            with self.subTest(block=block):
                team = self.check_block(heading, block)
                self.assertTrue(keyroute.routed(team.ini, team.runner))
                route = keyroute.key_route(team.ini, team.runner)
                self.assertEqual(route["host"], f"{GATEWAY}:8443")
                self.assertTrue(team.plan().get("ca"), "the gateway's CA goes to the key proxy")

    def test_the_office_block_sets_a_parent(self) -> None:
        office = next(b for h, b in blocks() if h == "In an office network")
        gateway = next(b for h, b in blocks() if h == "Through your gateway")
        team = self.check_block("In an office network", gateway, office)
        self.assertEqual(team.egress().get("parent"), "proxy.example.org:8443")

    def test_the_bedrock_and_provider_blocks_name_only_their_endpoint(self) -> None:
        office = next(b for h, b in blocks() if h == "In an office network")
        for heading, host in (("Claude Code on Amazon Bedrock", "bedrock-runtime.xx-test-1.amazonaws.com"),
                              ("Codex CLI with a model provider of its own", "stand-in-project.openai.azure.com")):
            block = next(b for h, b in blocks() if h == heading)
            for extra in ("", office):
                with self.subTest(section=heading, office=bool(extra)):
                    found = self.check_block(heading, block, extra).egress()
                    self.assertEqual(found["allow"], [host])
                    self.assertEqual(found["private"], [], "the bot holds its key: no private pair")

    def test_the_local_block_reaches_no_public_model_host(self) -> None:
        block = next(b for h, b in blocks() if h == "An open model on your own server")
        team = self.check_block("local", block)
        found = team.egress()
        self.assertEqual(found["private"], ["host.docker.internal:8443"])
        self.assertEqual(found["allow"], [], "no ordinary host: the server is reached as the private pair alone")
        office = next(b for h, b in blocks() if h == "In an office network")
        found = self.check_block("local with office", block, office).egress()
        self.assertEqual((found["allow"], found["private"]), ([], ["host.docker.internal:8443"]))
        self.assertIn("ANTHROPIC_BASE_URL=http" + "://host.docker.internal:8443", team.argv())
        self.assertEqual(core.get(core.config(), "runner.local", "command"),
                         core.get(team.ini, "runner.local", "command"))
        shipped = configparser.ConfigParser(interpolation=None)
        shipped.read(SHIPPED)
        self.assertEqual(core.get(shipped, "runner.local", "command"), "", "the shipped config keeps it empty")

    def test_the_provider_config_names_the_endpoint_of_its_block(self) -> None:
        try:
            import tomllib
        except ImportError:  # Python before 3.11: the block is still checked by the lines below
            tomllib = None
        heading = "Codex CLI with a model provider of its own"
        (toml,) = [b for h, b in blocks("toml") if h == heading]
        text = fill(toml)
        ini_block = next(b for h, b in blocks() if h == heading)
        team = Team(self, ini_block)
        if tomllib:
            data = tomllib.loads(text)
            provider = data["model_provider"]
            self.assertNotIn(provider, ("openai", "ollama", "lmstudio", "amazon-bedrock", "amazon-bedrock-runtime", "gcp"),
                             "a reserved provider id")
            entry = data["model_providers"][provider]
            self.assertEqual(entry["wire_api"], "responses")
            base, key = entry["base_url"], entry["env_key"]
        else:
            base = re.search(r'(?m)^base_url = "([^"]+)"', text).group(1)
            key = re.search(r'(?m)^env_key = "([^"]+)"', text).group(1)
        self.assertEqual(base.split("/")[2], core.get(team.ini, "egress", "needs.codex"))
        self.assertIn(key, core.words(core.get(team.ini, "runner.codex", "auth")))


class TheCheckBitesTest(unittest.TestCase):
    """The checks of PageBlocksTest refuse a block that weakens a boundary: a later edit that adds one fails."""

    def weakened(self, heading: str, change) -> None:
        block = next(b for h, b in blocks() if h == heading)
        bad = change(block)
        self.assertNotEqual(bad, block)
        with self.assertRaises((AssertionError, SystemExit)), contextlib.redirect_stderr(io.StringIO()):
            PageBlocksTest.check_block(self, heading, bad)

    def test_a_model_host_on_the_list_of_a_routed_run(self) -> None:
        self.weakened("Through your gateway", lambda b: b + "allow = api.anthropic.com\n")

    def test_a_model_host_on_the_list_of_the_routed_codex_run(self) -> None:
        codex = [b for h, b in blocks() if h == "Through your gateway" and "[runner.codex]" in b][0]
        bad = codex + "allow = api.anthropic.com\n"
        with self.assertRaises((AssertionError, SystemExit)), contextlib.redirect_stderr(io.StringIO()):
            PageBlocksTest.check_block(self, "Through your gateway", bad)

    def test_a_second_private_pair_beside_the_gateway(self) -> None:
        for codex in (False, True):
            with self.subTest(codex=codex):
                block = [b for h, b in blocks() if h == "Through your gateway" and ("[runner.codex]" in b) == codex][0]
                bad = re.sub(r"(?m)^(private = .*)$", r"\1 <gateway address>:9443", block)
                self.assertNotEqual(bad, block)
                with self.assertRaises((AssertionError, SystemExit)), contextlib.redirect_stderr(io.StringIO()):
                    PageBlocksTest.check_block(self, "Through your gateway", bad)

    def test_a_private_pair_beside_a_cloud_endpoint(self) -> None:
        office = next(b for h, b in blocks() if h == "In an office network")
        for heading in ("Claude Code on Amazon Bedrock", "Codex CLI with a model provider of its own"):
            block = next(b for h, b in blocks() if h == heading)
            bad = block + "private = <gateway address>:9443\n"
            for extra in ("", office):
                with self.subTest(section=heading, office=bool(extra)):
                    with self.assertRaises((AssertionError, SystemExit)), contextlib.redirect_stderr(io.StringIO()):
                        PageBlocksTest.check_block(self, heading, bad, extra)

    def test_a_gateway_in_container_mode(self) -> None:
        for codex in (False, True):
            with self.subTest(codex=codex):
                block = [b for h, b in blocks() if h == "Through your gateway" and ("[runner.codex]" in b) == codex][0]
                bad = block.replace("mode = bwrap", "mode = container")
                self.assertNotEqual(bad, block)
                with self.assertRaises((AssertionError, SystemExit)), contextlib.redirect_stderr(io.StringIO()):
                    PageBlocksTest.check_block(self, "Through your gateway", bad)
                team = Team(self, bad)
                self.assertTrue(refused(team.plan), "keyroute.where_served refuses a routed run in container mode")

    def test_an_ordinary_host_beside_the_private_server(self) -> None:
        self.weakened("An open model on your own server",
                      lambda b: b.replace("needs.local = none", "needs.local = host.docker.internal"))

    def test_network_bridge(self) -> None:
        self.weakened("Claude Code on Amazon Bedrock", lambda b: b.replace("network = egress", "network = bridge"))

    def test_a_login_where_a_key_route_is_meant(self) -> None:
        self.weakened("Through your gateway", lambda b: b.replace("auth = ANTHROPIC_API_KEY", "auth = login"))

    def test_a_private_pair_missing_from_egress_private(self) -> None:
        self.weakened("Through your gateway", lambda b: re.sub(r"(?m)^private = .*\n", "", b))

    def test_the_vendor_hosts_beside_the_chosen_endpoint(self) -> None:
        self.weakened("An open model on your own server", lambda b: re.sub(r"(?m)^needs\.local = .*\n", "", b))

    def test_a_routed_codex_command_with_a_config_option(self) -> None:
        heading = "Through your gateway"
        codex = [b for h, b in blocks() if h == heading and "[runner.codex]" in b][0]
        bad = codex.replace("[runner.codex]\n", "[runner.codex]\ncommand = codex exec --profile azure {prompt}\n")
        with self.assertRaises((AssertionError, SystemExit)), contextlib.redirect_stderr(io.StringIO()):
            PageBlocksTest.check_block(self, heading, bad)


class PageTextTest(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = PAGE.read_text(encoding="utf-8")
        self.text = " ".join(self.raw.split())

    def test_the_first_paragraph_says_it_is_a_setup_and_no_guarantee(self) -> None:
        first = self.raw.split("\n\n")[1]
        self.assertIn("This is how you can set it up. It is a starting point for the organisation's own assessment, "
                      "not a compliance, legal or sovereignty guarantee.", first)

    def test_no_claim_that_must_not_appear(self) -> None:
        low = self.text.lower()
        for pattern in BANNED:
            self.assertNotRegex(low, pattern.lower())
        for word in WORDS + NEVER + DASHES + ("konform", "certified"):
            self.assertNotIn(word, low)
        self.assertNotIn("receipt", low.replace("docs/receipts.md", ""))

    def test_each_way_ends_with_whether_it_ran_against_a_real_endpoint(self) -> None:
        for heading, text in sections():
            if fences(text, "ini"):
                with self.subTest(section=heading):
                    last = text.strip().splitlines()[-1]
                    self.assertRegex(last, r"^Run against a real endpoint: (no|\d{4}-\d\d-\d\d, .+)\.$")

    def test_the_bedrock_sentences(self) -> None:
        for sentence in ("a geographic profile (prefix such as `eu.`) lets AWS pick the processing region within that "
                         "geography, a global profile any commercial region",
                         "WOUF's record names only the endpoint host and so does not say in which region a call was "
                         "processed",
                         "the account's CloudTrail does (`additionalEventData.inferenceRegion`), which is the second "
                         "record here"):
            self.assertIn(sentence.lower(), self.text.lower())

    def test_no_real_host_account_or_model_version(self) -> None:
        hosts = set(re.findall(r"\b[a-z0-9.-]+\.(?:ch|com|org|net|dev|io|internal)\b", self.text.lower()))
        # The vendors' own domains, each only after a placeholder or as a built-in host, and the container alias.
        allowed = (".amazonaws.com", "amazonaws.com", "api.anthropic.com", "openai.azure.com", "host.docker.internal",
                   "host.containers.internal", "github.com")
        self.assertEqual({h for h in hosts if not h.endswith(allowed)}, set())
        self.assertNotIn("amazonaws.com", self.raw.replace("bedrock-runtime.<region>.amazonaws.com", ""))
        self.assertNotIn("openai.azure.com", self.raw.replace("<project>.openai.azure.com", ""))
        self.assertNotRegex(self.raw, r"\b(?:Opus|Sonnet|Haiku|Gemini|GPT|Codex)[ -]?\d")
        self.assertNotRegex(self.raw, r"anthropic\.claude|:\d+:\d|\d{12}")

    def test_every_vendor_page_is_listed_with_its_date(self) -> None:
        text = SOURCES.read_text(encoding="utf-8")
        start = text.index(f"## {TITLE}\n")
        section = text[start:text.index("\n## ", start + 1)]
        parts = re.findall(r"^## (.+)$", self.raw, re.M)
        self.assertEqual(re.findall(r"^### (.+)$", section, re.M), [f"{TITLE} (introduction)", *parts])
        for url in ("https://code.claude.com/docs/en/amazon-bedrock", "https://code.claude.com/docs/en/llm-gateway-connect",
                    "https://code.claude.com/docs/en/llm-gateway-protocol", "https://code.claude.com/docs/en/network-config",
                    "https://learn.chatgpt.com/docs/config-file/config-advanced",
                    "https://learn.chatgpt.com/docs/config-file/config-reference",
                    "https://learn.chatgpt.com/docs/config-file/config-basic",
                    "https://docs.aws.amazon.com/bedrock/latest/userguide/cross-region-inference.html",
                    "https://docs.aws.amazon.com/bedrock/latest/userguide/geographic-cross-region-inference.html",
                    "https://docs.aws.amazon.com/general/latest/gr/bedrock.html",
                    "https://antigravity.google/docs/install?tab=cli"):
            with self.subTest(url=url):
                address = f"`{url.split('://', 1)[1]}`"  # the site links no other host: no scheme
                line = next((line for line in section.splitlines() if address in line), "")
                self.assertIn("2026-12-24", line, url)


class LinksTest(unittest.TestCase):
    def test_the_examples_and_limits_pages_link_the_page(self) -> None:
        examples = (ROOT / "docs/guide/examples.md").read_text(encoding="utf-8")
        authority = examples[examples.index("## An authority, such as the Swiss federal administration"):]
        self.assertIn("(models.md)", authority)
        self.assertIn("docs/RECEIPTS.md#your-own-list-of-destinations)", authority)
        self.assertIn("gateway", authority)
        limits = " ".join((ROOT / "docs/guide/limits.md").read_text(encoding="utf-8").split())
        self.assertIn("(models.md)", limits)
        for point in ("runs outside the sandboxes", "no proxy filters content", "`host` header"):
            self.assertIn(point, limits.lower())


if __name__ == "__main__":
    unittest.main()
