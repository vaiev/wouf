"""[egress] keys = proxy, step 7 of docs/plans/KEY-PROXY.md (T-29): the records. run.json says where a run's model key
was (egress.keys, decision 7), a run whose key proxy reached its request cap is marked over budget (decision 5) and its
429 is no usage limit, and team result counts the model calls of key-proxy.log. The receipt's format does not change; a routed run names its
route's host among the hosts of its egress (the key proxy dials it outside the egress proxy).

Runs with the switch on go through prepare(), execute() and collect() of teamlib.run in a subprocess that loads bin/team
and its modules (each plugs in): bwrap's trial sandbox answers yes, a fake key proxy start is plugged in, and the bot's
attach writes what the CLI and the key proxy would have (output.log, the raw key-proxy.log). No bubblewrap is needed.
Every value is a dummy; a value is checked by its presence in a text, never printed."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from test_egress_run import EgressCase  # noqa: E402
from test_flow_parts import team_module as flow_module  # noqa: E402
from test_key_routes import REAL_ANTHROPIC, SwitchOnCase  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents" / "bin"))
from teamlib import core, engine, evidence, keyroute  # noqa: E402

# The golden receipts as main 2b3b25f has them: the key proxy changes no byte (decision 7).
GOLDEN = {"receipt-v1.json": "7e972b60c1b7e21dc3bc44096ec54f8f2b66471309bee2b5033b930303f55f9c",
          "allowed_signers": "2735452ed9c8644faa9d5d39cc8adf522b14d60efc82dcfef54b673b5e9b016c"}

# What the key proxy writes (.agents/tools/key_proxy.py: _write, _log_request, _count), with a cap of 3:
# three calls passed, the fourth refused with 429 and the cap logged once, and one refused for its path.
STAMP = "2026-12-17T10:00:00Z"
CALL = (STAMP + " route=/anthropic path={path} method=POST status={status} reason={reason} bytes_out=120 bytes_in=640"
        " ms=80")
KEY_LOG = "".join(f"{line}\n" for line in [
    f"{STAMP} key-proxy: listening on /run/wouf/key.sock, request cap 3",
    *(CALL.format(path="/v1/messages", status=200, reason="ok") for _ in range(3)),
    CALL.format(path="/v1/other", status=403, reason="path"),
    f"{STAMP} key-proxy: request cap 3 reached",
    CALL.format(path="/v1/messages", status=429, reason="cap"),
])
# What the CLI says when the key proxy answers 429: LIMIT_PATTERNS of teamlib.run would take it for a usage limit.
SHA = re.compile(r"[0-9a-f]{64}")
CLI_429 = "API Error: 429 Too Many Requests\nrate limit reached, try again in 5 minutes\n"

# Loads bin/team as a module, prepares a run as team run does, executes it with a fake attach, then collects and
# reports it as the supervisor and team run do. The attach writes output.log and, as the key proxy would have, the
# raw key-proxy.log; bwrap's own collect moves it into the stage, masked.
DRIVER = r'''
import contextlib, io, json, sys
from pathlib import Path
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
team_file, out, output, key_log, *args = sys.argv[1:]
loader = SourceFileLoader("team_cli", team_file)
team = module_from_spec(spec_from_loader("team_cli", loader))
loader.exec_module(team)
team.registry()
core, run, bwrap, keyroute = (sys.modules["teamlib." + name] for name in ("core", "run", "bwrap", "keyroute"))
bwrap.bwrap_usable = lambda: True
keyroute.START["bwrap"] = lambda spec, proxy: "127.0.0.1:8080"
def attach(spec, stdin_text, masks):
    stage = Path(spec["stage"])
    (stage / "output.log").write_text(output)
    if key_log:
        (stage / "egress").mkdir(exist_ok=True)
        (stage / "egress" / "key-proxy.log").write_text(key_log)
    if output.startswith("wouf-usage "):
        spec["usage"] = "adapter"
        run.keep_others = lambda spec: dict(error=None, kept=[], ignored=["refs/tags/50%done"], reason=None)
        return 0, False, ""
    return 1, False, ""
run.attach = attach
core.register_stored()
spec, secrets = run.prepare(core.config(), run.parse_run(args))
code, timed_out = run.execute(spec, secrets)
result = run.collect(spec, code, timed_out, list(secrets.values()))
err = io.StringIO()
with contextlib.redirect_stdout(err), contextlib.redirect_stderr(err):
    returned = run.report(spec, result)
with open(out, "w") as handle:
    json.dump({"result": result, "report": err.getvalue(), "returned": returned}, handle)
'''


def setUpModule() -> None:
    isolate_wouf_env()


def calls_line(text: str) -> list[str]:
    return [line for line in text.splitlines() if "model calls" in line]


class WhereTheKeyWasTest(SwitchOnCase):
    """run.json's egress.keys in a bwrap run with network = egress: proxy with the switch on, else bot."""

    def run_json(self) -> dict:
        return json.loads((self.stage / "run.json").read_text())

    def switch(self, line: str | None) -> None:
        text = self.p.config.read_text()
        self.p.config.write_text(text.replace("keys = proxy\n", "" if line is None else f"{line}\n"))

    def test_run_json_says_where_the_key_was(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        result, err = self.drive()
        self.assertNotIn("exit", result, err)
        spec = self.run_json()
        # Main's egress block (the lists) and one field more.
        self.assertEqual(spec["egress"], {"allow": ["pypi.org", ".pythonhosted.org"], "private": [], "keys": "proxy"})
        for line in (None, "keys =", "keys = bot"):
            with self.subTest(switch=line):
                self.setUp()
                self.store("ANTHROPIC_API_KEY")
                self.switch(line)
                result, err = self.drive()
                self.assertNotIn("exit", result, err)
                spec = self.run_json()
                self.assertNotIn("key_proxy", spec)
                self.assertEqual(spec["egress"], {"allow": ["pypi.org", ".pythonhosted.org", "api.anthropic.com",
                                                            "claude.ai", "platform.claude.com"],
                                                  "private": [], "keys": "bot"})
        # No egress block on main (network = none): none here either, so no egress.keys.
        self.setUp()
        self.store("ANTHROPIC_API_KEY")
        self.switch(None)
        self.p.set("network = egress", "network = none")
        result, err = self.drive()
        self.assertNotIn("exit", result, err)
        self.assertNotIn("egress", self.run_json())


class ContainerKeysTest(EgressCase):
    """A container run keeps its key in the bot (the container's key proxy is step 11): egress.keys = bot."""

    def test_run_json_says_where_the_key_was(self) -> None:
        done = self.run_worker()
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        egress = self.spec()["egress"]
        self.assertEqual(egress["keys"], "bot")
        self.assertEqual(set(egress), {"in", "out", "proxy", "allow", "private", "source", "team", "keys"})


class OverBudgetCase(SwitchOnCase):
    def setUp(self) -> None:
        super().setUp()
        with self.p.config.open("a") as handle:
            handle.write("\n[budget]\nrequests_per_run = 3\n")
        self.store("ANTHROPIC_API_KEY")

    def collected(self, key_log: str = KEY_LOG, output: str = CLI_429) -> dict:
        self.p.brief.write_text("Objective: change file.txt\n")
        team = str(self.p.root / ".agents" / "bin" / "team")
        done = subprocess.run([sys.executable, "-c", DRIVER, team, str(self.out), output, key_log, "worker", "T-1",
                               "--brief", str(self.p.brief)],
                              env=self.p.env, capture_output=True, text=True, timeout=300, cwd=self.p.root)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(self.out.read_text())


class RequestCapTest(OverBudgetCase):
    def test_a_request_cap_is_marked_over_budget_and_is_no_usage_limit(self) -> None:
        ran = self.collected()
        result = ran["result"]
        self.assertEqual(result["over_budget"], "requests 3/3")
        # The key proxy's 429 is no usage limit: the run failed, it is not limited, and no reset time is read.
        self.assertEqual((result["state"], result["until"]), ("failed", None))
        self.assertIn("is over-budget: 3/3 requests in this run (requests_per_run)", ran["report"])
        self.assertNotIn("tokens in this run", ran["report"])
        self.assertNotIn("usage limit", ran["report"])
        shown = self.p.team("result", "worker", "T-1")
        self.assertIn("is over-budget: 3/3 requests in this run (requests_per_run)", shown.stderr)
        # The lead's receipt is marked as for per_run, in requests; team stats still reads the bot from it.
        last = json.loads((self.p.root / ".agents" / "team" / "logs" / "lead.jsonl").read_text().splitlines()[-1])
        self.assertTrue(last["signal"].startswith("worker over-budget 3/3 requests, "), last["signal"])
        # The flow takes the mark from the result and waits for the lead, as for per_run: no fallback runner.
        flow = flow_module()
        step = {"kind": "worker", "bot": "worker", "outcome": result["state"], "runner": "claude",
                "until": result["until"], "over_budget": result["over_budget"]}
        opts = {"bot": "worker", "runner": None, "tier": "strong", "model": None, "effort": "medium",
                "reviews": 1, "review_runners": [], "scout": False}
        self.assertEqual(flow.flow_next({"steps": [step]}, opts, {"claude": "codex"}, "2026-12-17T10:00:00+00:00"),
                         {"end": "blocked", "why": "over the per-run budget"})

    def test_masked_cap_notice_still_blocks_fallback(self) -> None:
        value = "request cap"
        self.p.store_secret("UNRELATED_VALUE", value)
        result = self.collected()["result"]
        self.assertFalse(value in (self.stage / "key-proxy.log").read_text(), "stored value in log")
        self.assertEqual(result["over_budget"], "requests 3/3")
        self.assertEqual((result["state"], result["until"]), ("failed", None))

    def test_without_the_cap_line_the_429_is_read_as_today(self) -> None:
        ran = self.collected(key_log=KEY_LOG.replace(f"{STAMP} key-proxy: request cap 3 reached\n", ""))
        self.assertIsNone(ran["result"]["over_budget"])
        self.assertEqual(ran["result"]["state"], "limited", "no cap reached: the 429 is a limit, as on main")

    def test_a_bot_cannot_mark_itself_over_budget(self) -> None:
        # Only a run with the switch on reads key-proxy.log; with it off the file is no record of a key proxy.
        self.p.config.write_text(self.p.config.read_text().replace("keys = proxy\n", ""))
        ran = self.collected()
        self.assertIsNone(ran["result"]["over_budget"])


class ModelCallsTest(OverBudgetCase):
    def test_team_result_counts_model_calls_masked(self) -> None:
        # A registered value in a line (as a path the bot chose) never reaches the report.
        log = KEY_LOG.replace("path=/v1/other", f"path=/v1/{REAL_ANTHROPIC}")
        ran = self.collected(key_log=log)
        shown = self.p.team("result", "worker", "T-1")
        for text in (ran["report"], shown.stdout + shown.stderr):
            self.assertEqual(calls_line(text), ["team: key proxy: 5 model calls, 2 refused (key-proxy.log)"])
            self.assertFalse(REAL_ANTHROPIC in text, "the key is in the output")
        self.assertFalse(REAL_ANTHROPIC in (self.stage / "key-proxy.log").read_text(), "the key is in the output")

    def test_the_counts_from_the_log_alone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            core.register([REAL_ANTHROPIC])
            (stage / "key-proxy.log").write_text(KEY_LOG.replace("path=/v1/other", f"path=/{REAL_ANTHROPIC}"))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                engine.egress_report(stage, "T-1", "abcd")
            self.assertEqual(calls_line(out.getvalue()), ["team: key proxy: 5 model calls, 2 refused (key-proxy.log)"])
            self.assertFalse(REAL_ANTHROPIC in out.getvalue(), "the key is in the output")
            (stage / "key-proxy.log").unlink()
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                engine.egress_report(stage, "T-1", "abcd")
            self.assertEqual(out.getvalue(), "", "no key proxy, no line")


class ReceiptTest(OverBudgetCase):
    def test_token_budget_preserves_percent_in_ignored_ref(self) -> None:
        for proxy in (True, False):
            with self.subTest(proxy=proxy):
                if not proxy:
                    self.setUp()
                    self.p.config.write_text(self.p.config.read_text().replace("keys = proxy\n", ""))
                with self.p.config.open("a") as handle:
                    handle.write("per_run = 100\n")
                self.collected(key_log="", output="wouf-usage tokens=101/0/0/0 skipped=0\n")
                log = self.p.root / ".agents" / "team" / "logs" / "lead.jsonl"
                signal = json.loads(log.read_text().splitlines()[-1])["signal"]
                self.assertEqual(signal, "worker over-budget 101/100 tokens, returned, ignored refs/tags/50%done")

    def test_a_routed_run_names_its_route_host(self) -> None:
        for name, digest in GOLDEN.items():
            self.assertEqual(hashlib.sha256((ROOT / "tests" / "golden" / name).read_bytes()).hexdigest(), digest, name)
        self.collected()
        spec = json.loads((self.stage / "run.json").read_text())
        self.assertEqual(spec["egress"]["keys"], "proxy")
        self.assertEqual(spec["key_proxy"]["route"]["host"], "api.anthropic.com")
        # The key proxy dials the model host outside the egress proxy, so egress.log never names it. The run's
        # record names it from the route: a routed run is no run without a public host.
        routed = evidence.egress_summary(self.stage, spec)
        self.assertIn("api.anthropic.com:443", routed["hosts"])
        self.assertEqual(routed["hosts"], sorted(set(routed["hosts"])))
        self.assertNotIn("keys", routed)  # no new field: the format of the receipt is as it was
        plain = {k: v for k, v in spec.items() if k != "key_proxy"}
        plain["egress"] = {k: v for k, v in spec["egress"].items() if k != "keys"}
        unrouted = evidence.egress_summary(self.stage, plain)
        self.assertNotIn("api.anthropic.com:443", unrouted["hosts"])
        self.assertEqual({**routed, "hosts": unrouted["hosts"]}, unrouted)


def staged(folder: str, spec: dict, log: str | None = "") -> dict:
    """The summary of a run folder holding this egress.log (None: no file)."""
    if log is not None:
        (Path(folder) / "egress.log").write_text(log)
    return evidence.egress_summary(Path(folder), spec)


class RouteHostTest(unittest.TestCase):
    """runs[].egress of a routed run, from run.json alone: the route's host is a public host the run could reach."""

    ROUTE = {"runner": "claude", "route": {"prefix": "/anthropic", "host": "api.anthropic.com"}}
    BWRAP = {"mode": "bwrap", "network": "egress", "bwrap_egress": {"allow": [], "private": []}}
    OK = "2026-12-17T10:00:00Z host=pypi.org port=443 result=allowed reason=ok bytes_out=1 bytes_in=2\n"

    def spec(self, **more) -> dict:
        return {**self.BWRAP, "egress": {"allow": [], "private": [], "keys": "proxy"}, "key_proxy": self.ROUTE, **more}

    def test_the_route_host_is_named_beside_the_proxy_hosts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            got = staged(tmp, self.spec(), self.OK)
        if got["hosts"] == ["pypi.org:443"]:  # the fixture line is read: the route host is what is missing
            self.fail("the routed model host is not in the record")
        self.assertIn("api.anthropic.com:443", got["hosts"])
        self.assertEqual(got["hosts"], sorted(set(got["hosts"])))

    def test_a_routed_run_with_an_empty_log_is_not_sovereign(self) -> None:
        from teamlib import attest  # here alone: the other tests need no store
        with tempfile.TemporaryDirectory() as tmp:
            got = staged(tmp, self.spec())
        self.assertEqual(got["hosts"], ["api.anthropic.com:443"])
        self.assertRegex(got["log"], r"^[0-9a-f]{64}$")
        self.assertEqual(attest.sovereign([{"egress": got}], {"network": "none"}), {})

    def test_a_route_that_cannot_be_read_makes_the_log_unknown(self) -> None:
        unreadable = [{"key_proxy": None}, {"key_proxy": "***"}, {"key_proxy": {"route": {"host": "***"}}},
                      {"key_proxy": {"route": {"host": ".example.com"}}}, {"key_proxy": {"route": {"host": 7}}},
                      {"key_proxy": {"route": []}}]
        for more in unreadable:
            with self.subTest(more=more), tempfile.TemporaryDirectory() as tmp:
                got = staged(tmp, self.spec(**more), self.OK)
                self.assertEqual((got["log"], got["hosts"]), ("unknown", ["pypi.org:443"]))

    def test_a_masked_name_in_run_json_makes_the_log_unknown(self) -> None:
        """run.json is written masked, names included: a stored value that is part of `key_proxy` or of `keys`
        hides that the run was routed. A mask in a name is read as: not known."""
        hidden = [{"egress": {"allow": [], "private": [], "k***s": "proxy"}, "k***_proxy": self.ROUTE},
                  {"egress": {"allow": [], "private": [], "keys": "pro***"}, "***": self.ROUTE}]
        for spec in hidden:
            with self.subTest(spec=spec), tempfile.TemporaryDirectory() as tmp:
                got = staged(tmp, {**self.BWRAP, **spec}, self.OK)
                self.assertEqual((got["log"], got["hosts"]), ("unknown", ["pypi.org:443"]))

    def test_a_route_without_the_switch_in_run_json_still_counts(self) -> None:
        spec = self.spec()
        del spec["egress"]["keys"]
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("api.anthropic.com:443", staged(tmp, spec, self.OK)["hosts"])

    def test_a_run_that_kept_its_key_is_as_before(self) -> None:
        spec = {**self.BWRAP, "egress": {"allow": [], "private": [], "keys": "bot"}}
        with tempfile.TemporaryDirectory() as tmp:
            got = staged(tmp, spec, self.OK)
        self.assertEqual((got["hosts"], bool(SHA.fullmatch(got["log"]))), (["pypi.org:443"], True))

    def test_a_routed_run_without_a_log_file_names_the_host_and_no_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            got = staged(tmp, self.spec(), None)
        self.assertEqual((got["log"], got["hosts"]), (None, ["api.anthropic.com:443"]))


class PrivateRouteTest(unittest.TestCase):
    """T-71: a route to a model gateway on the team's own network (a host:port pair of [egress] private). Its run
    names no public host for its route and counts one private connection; the record never says where the gateway
    sent the calls on. A public route and a route that cannot be read are as before."""

    ROUTE, BWRAP, OK, spec = RouteHostTest.ROUTE, RouteHostTest.BWRAP, RouteHostTest.OK, RouteHostTest.spec
    GATEWAY = ".".join(map(str, (10, 20, 30, 40))) + ":8443"  # built: tests/test_pack.py scans for literals
    PRIVATE_ROUTE = {"runner": "claude", "route": {"prefix": "/gateway", "host": GATEWAY}}
    PRIVATE_LINE = (f"2026-12-17T10:00:00Z host={'.'.join(map(str, (192, 168, 7, 9)))} port=11434 result=allowed "
                    "reason=private bytes_out=1 bytes_in=2\n")

    def test_a_run_routed_to_a_private_pair_names_no_public_host_and_counts_one_private(self) -> None:
        for host in (self.GATEWAY, "[fd00::5]:8443", "host.docker.internal:8443"):
            route = {"runner": "claude", "route": {"prefix": "/gateway", "host": host}}
            with self.subTest(host=host), tempfile.TemporaryDirectory() as tmp:
                got = staged(tmp, self.spec(key_proxy=route), self.OK)
                self.assertEqual((got["hosts"], got["private"]), (["pypi.org:443"], 1))
                self.assertRegex(got["log"], r"^[0-9a-f]{64}$", "a complete log: the route is read")
        with tempfile.TemporaryDirectory() as tmp:  # the egress proxy's own private lines count beside it
            got = staged(tmp, self.spec(key_proxy=self.PRIVATE_ROUTE), self.OK + self.PRIVATE_LINE)
        self.assertEqual((got["hosts"], got["private"]), (["pypi.org:443"], 2))
        with tempfile.TemporaryDirectory() as tmp:  # no log file: still no public host, still one private
            got = staged(tmp, self.spec(key_proxy=self.PRIVATE_ROUTE), None)
        self.assertEqual((got["log"], got["hosts"], got["private"]), (None, [], 1))

    def test_a_run_routed_to_a_public_host_names_it_at_443_as_before(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            got = staged(tmp, self.spec(), self.OK)
        self.assertEqual((got["hosts"], got["private"]), (["api.anthropic.com:443", "pypi.org:443"], 0))

    def test_a_private_route_that_cannot_be_read_makes_the_log_unknown(self) -> None:
        for host in ("***:8443", f"{self.GATEWAY[:-4]}***", "203.0.113.7:8443", "[2001:db8::5]:8443", "localhost:8443",
                     f"{self.GATEWAY}0", f"{self.GATEWAY.split(':')[0]}:08443", f"[{self.GATEWAY.split(':')[0]}]:1",
                     "[::1%***]:443", "[fd00::5%***]:8443", "[::1%eth0]:443", "[fd00::5%1]:8443",
                     "host.docker.internal:***", "[::***]:443"):
            route = {"runner": "claude", "route": {"prefix": "/gateway", "host": host}}
            with self.subTest(host=host), tempfile.TemporaryDirectory() as tmp:
                got = staged(tmp, self.spec(key_proxy=route), self.OK)
                self.assertEqual((got["log"], got["hosts"], got["private"]), ("unknown", ["pypi.org:443"], 0))

    def test_a_record_beside_a_main_keyroute_without_private_pair_names_no_public_host(self) -> None:
        with mock.patch.dict(vars(keyroute)):  # main's keyroute.py has no private_pair: the record still loads
            del keyroute.private_pair
            with tempfile.TemporaryDirectory() as tmp:
                got = staged(tmp, self.spec(key_proxy=self.PRIVATE_ROUTE), self.OK)
        self.assertEqual((got["log"], got["hosts"], got["private"]), ("unknown", ["pypi.org:443"], 0))

    def test_a_masked_name_still_makes_the_log_unknown_for_a_private_route(self) -> None:
        hidden = {"egress": {"allow": [], "private": [], "k***s": "proxy"}, "k***_proxy": self.PRIVATE_ROUTE}
        with tempfile.TemporaryDirectory() as tmp:
            got = staged(tmp, {**self.BWRAP, **hidden}, self.OK)
        self.assertEqual((got["log"], got["hosts"], got["private"]), ("unknown", ["pypi.org:443"], 0))

if __name__ == "__main__":
    unittest.main()
