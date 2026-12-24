"""[egress] keys = proxy, step 2 of docs/plans/KEY-PROXY.md (T-23): the switch, the key routes of the model CLIs, the
refusals, [budget] requests_per_run, [egress] key_proxy, and the split of a run's keys between the bot and the key
proxy. No proxy starts in this step: a fake mode start (teamlib.keyroute.START, the test seam) records the proxy list
it is handed. With the switch off, the bot's stdin and the :3128 list are what main builds. Every value is a dummy.

Runs with the switch on go through prepare() and execute() of teamlib.run in a subprocess that loads bin/team and its
modules (each plugs in), with bwrap's trial sandbox and the bot's attach replaced: no bubblewrap is needed."""

from __future__ import annotations

import configparser
import contextlib
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from test_egress_run import EgressCase  # noqa: E402
from test_team_cli import Project  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents" / "bin"))
from teamlib import core, engine  # noqa: E402

# Dummy-looking stand-ins for stored values: no key shape, unique enough to grep for.
REAL_ANTHROPIC = "dummy-real-anthropic-value-7731"
REAL_OPENAI = "dummy-real-openai-value-4419"
TOKEN = "dummy-oauth-token-value-2286"
CONNECTOR = "dummy-connector-value-5150"
TAIL = "; no run with its key in the bot while [egress] keys = proxy"

CLAUDE_ROUTE = {"prefix": "/anthropic", "host": "api.anthropic.com", "header": "x-api-key", "key": "ANTHROPIC_API_KEY",
                "dummy": "ANTHROPIC_API_KEY", "base_url": "ANTHROPIC_BASE_URL", "paths": ["/v1/messages"]}
CODEX_ROUTE = {"prefix": "/openai", "host": "api.openai.com", "header": "authorization", "key": "OPENAI_API_KEY",
               "dummy": "CODEX_API_KEY", "base_url": "", "paths": ["/v1/responses"]}

RUNNERS = ("\n[runner.claude]\ncommand = claude -p {prompt}\nauth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n"
           "\n[runner.codex]\ncommand = codex exec {prompt}\nauth = OPENAI_API_KEY\n")

# Loads bin/team as a module, then prepares and executes a run as team run and the supervisor do; bwrap's trial
# sandbox answers yes and the bot's attach only records its stdin. With "seam", a fake key proxy start is plugged in.
DRIVER = r'''
import json, sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
team_file, out, seam, mode, tamper, *args = sys.argv[1:]
loader = SourceFileLoader("team_cli", team_file)
team = module_from_spec(spec_from_loader("team_cli", loader))
loader.exec_module(team)
team.registry()  # every module of teamlib/ loaded, as before a command: bwrap, flow and the others plug in
core, run, bwrap = (sys.modules["teamlib." + name] for name in ("core", "run", "bwrap"))
bwrap.bwrap_usable = lambda: True
handed, seen, started = [], [], []
keyroute = sys.modules["teamlib.keyroute"]
if seam == "seam":
    def start(spec, proxy):
        handed.append({"mode": spec["mode"], **proxy})
        return "127.0.0.1:8080"
    keyroute.START["bwrap"] = start
if seam == "drop":  # no key proxy start for bwrap at all
    keyroute.START.pop("bwrap", None)
# Before the run: bwrap's names to change ("bwrap": {name: value}); with "launch", the attach builds bwrap's launch
# (its argv, its end check, its proxy starts) and each proxy start only records its program, in order; "calls"
# makes functions of bwrap's answer a fixed value, "down" makes the proxies' end (proxy_down) fail.
early = json.loads(tamper)
for name, value in early.get("bwrap", {}).items():
    setattr(bwrap, name, value)
if "decided" in early:  # the lead's recorded Egress: decisions of the task, as flow.egress_decided reads them
    sys.modules["teamlib.flow"].egress_decided = lambda task, _hosts=early["decided"]: list(_hosts)
for name, value in early.get("calls", {}).items():  # a function of bwrap's that only answers value
    setattr(bwrap, name, lambda *args, _value=value, **kwargs: _value)
argvs = {}  # with "launch": each proxy sandbox's argv, by its program, as its start would have run it
if early.get("launch"):
    def up(spec, program=bwrap.PROGRAM, stdin=""):
        started.append(program)
        argvs[program] = bwrap.proxy_argv(spec, program)
    bwrap.proxy_up = up
if early.get("down"):  # the proxies' end fails, its error saying this text
    def down(*args, **kwargs):
        if early.get("full"):  # from here on what bwrap says goes to a stderr on /dev/full: each write fails
            import os
            full = os.open("/dev/full", os.O_WRONLY)
            bwrap.say = lambda text="", err=False: os.write(full, (text + "\n").encode())
        raise RuntimeError(early["down"])
    bwrap.proxy_down = down
def attach(spec, stdin_text, masks):
    if early.get("launch"):
        result["launch"] = bwrap.launch(spec)
    seen.append(stdin_text)
    return 0, False, ""
run.attach = attach
core.register_stored()
result = {"proxy": handed, "stdin": seen, "started": started, "argvs": argvs}
try:
    spec, secrets = run.prepare(core.config(), run.parse_run(args))
    result["spec"] = spec
    # The tamper seam: after every input check, before execute; "{nonce}" is the run's nonce.
    change = json.loads(tamper)
    spec["nonce"] = change.get("nonce", spec["nonce"])
    fill = lambda text: text.replace("{nonce}", spec["nonce"])
    secrets.update({name: fill(value) for name, value in change.get("secrets", {}).items()})
    spec["argv"] += [fill(word) for word in change.get("argv", [])]
    for where, text in change.get("files", {}).items():
        import pathlib
        target = pathlib.Path(spec["stage"]) / where
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(fill(text))
    for where, bits in change.get("chmod", {}).items():  # e.g. a folder or file the walk cannot read
        import os
        os.chmod(os.path.join(spec["stage"], where), bits)
    if mode == "supervise":  # as team run and _supervise: the spec from the masked run.json, the rest by the pipe
        import io
        run.collect = lambda *a, **k: None
        sys.stdin = io.StringIO(sys.modules["teamlib.keyroute"].pipe(spec, secrets))
        result["code"] = run.supervise(spec["member"], spec["task"])
    else:
        result["code"] = list(run.execute(spec, secrets))
except SystemExit as stop:
    result["exit"] = stop.code
with open(out, "w") as handle:
    json.dump(result, handle)
'''


def setUpModule() -> None:
    isolate_wouf_env()


def keyroute():
    """teamlib.keyroute, imported when a test needs it: on main it does not exist, and only those tests fail."""
    return importlib.import_module("teamlib.keyroute")


def stdin_lines(text: str) -> list[tuple[str, str]]:
    """The NAME=value lines of a bot's stdin, up to the empty line that ends them."""
    return [tuple(line.split("=", 1)) for line in text.split("\n\n", 1)[0].split("\n") if line]


def ini_of(text: str) -> configparser.ConfigParser:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read_string(text)
    return ini


def refused(call, *args) -> str:
    """The message of a refusal (exit code 2), from stderr."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err), unittest.TestCase().assertRaises(SystemExit) as stop:
        call(*args)
    assert stop.exception.code == 2, stop.exception.code
    return err.getvalue()


class SwitchAndRoutesTest(unittest.TestCase):
    """The switch, the built-in routes, a config route and its checks: config only, no run."""

    def test_keys_is_off_unless_set_to_proxy_and_another_value_is_refused(self) -> None:
        kr = keyroute()
        for text in ("", "[egress]\n", "[egress]\nkeys =\n", "[egress]\nkeys = bot\n"):
            with self.subTest(config=text):
                self.assertEqual(kr.keys_mode(ini_of(text)), "bot")
                self.assertFalse(kr.keys_on(ini_of(text)))
        self.assertEqual(kr.keys_mode(ini_of("[egress]\nkeys = proxy\n")), "proxy")
        self.assertTrue(kr.keys_on(ini_of("[egress]\nkeys = proxy\n")))
        for bad in ("Proxy", "on", "yes", "true", "proxy bot", "none", "proxy,bot"):
            with self.subTest(bad=bad):
                message = refused(kr.keys_mode, ini_of(f"[egress]\nkeys = {bad}\n"))
                self.assertIn(f"[egress] keys = {bad}", message)
                self.assertIn("proxy", message)

    def test_claude_gets_the_anthropic_route_and_base_url_variable(self) -> None:
        kr = keyroute()
        self.assertEqual(kr.KEY_ROUTES["claude"], CLAUDE_ROUTE)
        self.assertEqual(kr.key_route(ini_of(RUNNERS), "claude"), CLAUDE_ROUTE)
        # The CLI decides, not the runner's name: a wrapper around claude gets the same route.
        wrapped = RUNNERS + "\n[runner.mine]\ncommand = env FOO=1 claude -p {prompt}\nauth = ANTHROPIC_API_KEY\n"
        self.assertEqual(kr.key_route(ini_of(wrapped), "mine"), CLAUDE_ROUTE)

    def test_codex_gets_the_openai_route(self) -> None:
        kr = keyroute()
        self.assertEqual(kr.KEY_ROUTES["codex"], CODEX_ROUTE)
        self.assertEqual(kr.key_route(ini_of(RUNNERS), "codex"), CODEX_ROUTE)
        self.assertIsNone(kr.key_route(ini_of(RUNNERS + "\n[runner.alpha]\ncommand = alpha-cli\nauth = A\n"), "alpha"))

    def test_the_codex_dummy_is_codex_api_key_not_openai_api_key(self) -> None:
        route = keyroute().key_route(ini_of(RUNNERS), "codex")
        self.assertEqual((route["key"], route["dummy"]), ("OPENAI_API_KEY", "CODEX_API_KEY"))
        self.assertEqual(route["base_url"], "", "Codex ignores OPENAI_BASE_URL: no base URL variable")

    def test_a_config_route_replaces_the_built_in_one(self) -> None:
        kr = keyroute()
        line = ("key_route = prefix=/gateway host=api.gateway.example.net header=authorization key=ANTHROPIC_API_KEY "
                "dummy=ANTHROPIC_AUTH_TOKEN base_url=ANTHROPIC_BASE_URL paths=/v1/messages,/v1/messages/count_tokens\n")
        ini = ini_of(RUNNERS.replace("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n",
                                     "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n" + line))
        self.assertEqual(kr.key_route(ini, "claude"),
                         {"prefix": "/gateway", "host": "api.gateway.example.net", "header": "authorization",
                          "key": "ANTHROPIC_API_KEY", "dummy": "ANTHROPIC_AUTH_TOKEN", "base_url": "ANTHROPIC_BASE_URL",
                          "paths": ["/v1/messages", "/v1/messages/count_tokens"]})
        # A route for a CLI without a built-in one; base_url may be left out.
        own = RUNNERS + ("\n[runner.alpha]\ncommand = alpha-cli\nauth = ALPHA_KEY\nkey_route = prefix=/alpha "
                         "host=api.alpha.example.com header=x-alpha-key key=ALPHA_KEY dummy=ALPHA_KEY paths=/v2/chat\n")
        self.assertEqual(kr.key_route(ini_of(own), "alpha")["base_url"], "")
        self.assertEqual(kr.key_route(ini_of(own), "codex"), CODEX_ROUTE, "another runner keeps its built-in route")
        base = "prefix=/a host=api.alpha.example.com header=x-alpha-key key=ALPHA_KEY dummy=ALPHA_KEY paths=/v1/x"
        for bad in (base.replace("prefix=/a ", ""), base + " colour=red", base + " prefix=/b", "prefix /a",
                    base.replace("prefix=/a", "prefix=a"), base.replace("prefix=/a", "prefix=/a/b"),
                    base.replace("header=x-alpha-key", "header=Host"),
                    base.replace("header=x-alpha-key", "header=host"),
                    base.replace("header=x-alpha-key", "header=proxy-authorization"),
                    base.replace("dummy=ALPHA_KEY", "dummy=alpha_key"),
                    base.replace("dummy=ALPHA_KEY", "dummy=WOUF_MASK"),
                    base + " base_url=http://x", base.replace("paths=/v1/x", "paths=v1/x"),
                    base.replace("paths=/v1/x", "paths=/v1/../admin"), base.replace("paths=/v1/x", "paths="),
                    base.replace("paths=/v1/x", "paths=/v1/x?y=1")):
            with self.subTest(route=bad):
                text = RUNNERS + f"\n[runner.alpha]\ncommand = alpha-cli\nauth = ALPHA_KEY\nkey_route = {bad}\n"
                message = refused(kr.key_route, ini_of(text), "alpha")
                self.assertIn("key proxy: alpha [runner.alpha] key_route", message)

    def test_a_route_key_must_be_one_of_the_runners_auth_names(self) -> None:
        kr = keyroute()
        other = ("key_route = prefix=/anthropic host=api.anthropic.com header=x-api-key key=OTHER_KEY "
                 "dummy=ANTHROPIC_API_KEY base_url=ANTHROPIC_BASE_URL paths=/v1/messages\n")
        ini = ini_of(RUNNERS.replace("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n",
                                     "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n" + other))
        message = refused(kr.key_route, ini, "claude")
        self.assertIn("OTHER_KEY", message)
        self.assertIn("[runner.claude] auth", message)
        self.assertTrue(message.rstrip().endswith(TAIL), message)
        # The built-in route too: a claude whose auth no longer names ANTHROPIC_API_KEY.
        only_token = ini_of(RUNNERS.replace("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY",
                                            "auth = CLAUDE_CODE_OAUTH_TOKEN"))
        message = refused(kr.key_route, only_token, "claude")
        self.assertIn("ANTHROPIC_API_KEY", message)
        self.assertIn("[runner.claude] auth", message)

    def test_a_route_host_must_pass_egress_hosts(self) -> None:
        kr = keyroute()
        for host in ("203.0.113.7", "[::1]", "::1", "https://api.anthropic.com", "api.anthropic.com:443",
                     "*.anthropic.com", ".anthropic.com", "api.anthropic.com/v1", "localhost", "model",
                     "metadata.google.internal", "printer.local", "router.home.arpa",
                     "api.anthropic.com,api.openai.com"):
            with self.subTest(host=host):
                route = (f"key_route = prefix=/anthropic host={host} header=x-api-key key=ANTHROPIC_API_KEY "
                         "dummy=ANTHROPIC_API_KEY base_url=ANTHROPIC_BASE_URL paths=/v1/messages\n")
                ini = ini_of(RUNNERS.replace("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n",
                                             "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n" + route))
                message = refused(kr.key_route, ini, "claude")
                self.assertIn("[runner.claude] key_route", message)
        # A trailing dot and upper case are the egress_hosts form of the same name.
        route = ("key_route = prefix=/anthropic host=API.Anthropic.com. header=x-api-key key=ANTHROPIC_API_KEY "
                 "dummy=ANTHROPIC_API_KEY base_url=ANTHROPIC_BASE_URL paths=/v1/messages\n")
        ini = ini_of(RUNNERS.replace("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n",
                                     "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n" + route))
        self.assertEqual(kr.key_route(ini, "claude")["host"], "api.anthropic.com")


class KeyProxyFileTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        (self.root / "tools").mkdir(parents=True)
        (self.root / "tools" / "key_proxy.py").write_text("# key proxy stand-in\n")
        elsewhere = self.root.parent / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "key_proxy.py").write_text("# key proxy stand-in\n")
        (self.root / "tools" / "linked.py").symlink_to(elsewhere / "key_proxy.py")
        (self.root / "linked").symlink_to(elsewhere)
        self.outside = str(elsewhere / "key_proxy.py")
        saved = core.PROJECT
        core.PROJECT = self.root
        self.addCleanup(setattr, core, "PROJECT", saved)

    def test_key_proxy_file_follows_the_egress_proxy_rule(self) -> None:
        here = self.root / "tools" / "key_proxy.py"
        for name in ("tools/key_proxy.py", "./tools//key_proxy.py", str(here)):
            with self.subTest(name=name):
                self.assertEqual(core.key_proxy_file(ini_of(f"[egress]\nkey_proxy = {name}\n")), here)
        for name in ("", "tools/linked.py", "linked/key_proxy.py", "tools/../tools/key_proxy.py",
                     "../elsewhere/key_proxy.py",
                     self.outside, "tools", "tools/missing.py", "tools/" + "a" * 300):
            with self.subTest(name=name):
                self.assertIsNone(core.key_proxy_file(ini_of(f"[egress]\nkey_proxy = {name}\n")))
        # The same answer as [egress] proxy for every name, and each key read on its own.
        for name in ("tools/key_proxy.py", "tools/linked.py", "linked/key_proxy.py", self.outside, "tools"):
            with self.subTest(same=name):
                ini = ini_of(f"[egress]\nkey_proxy = {name}\nproxy = {name}\n")
                self.assertEqual(core.key_proxy_file(ini), core.egress_proxy_file(ini))
        self.assertIsNone(core.key_proxy_file(ini_of("[egress]\nproxy = tools/key_proxy.py\n")))


class RequestCapTest(unittest.TestCase):
    def test_requests_per_run_in_budget_caps(self) -> None:
        on = "[egress]\nkeys = proxy\n"
        self.assertEqual(engine.budget_caps(ini_of(on + "[budget]\nrequests_per_run = 250\nper_run = 0\n")),
                         {"requests_per_run": 250, "per_run": 0})
        self.assertEqual(engine.budget_caps(ini_of(on + "[budget]\nrequests_per_run =\n")), {})
        # Any number of leading zeros; up to 15 significant digits, as the token caps (int() of a long text raises).
        for good, cap in (("007", 7), ("999999999999999", 999999999999999), ("0" * 5000 + "1", 1), ("1", 1)):
            with self.subTest(good=good):
                self.assertEqual(engine.budget_caps(ini_of(f"{on}[budget]\nrequests_per_run = {good}\n")),
                                 {"requests_per_run": cap}, "any positive integer, leading zeros too")
        for bad in ("0", "000", "-1", "1.5", "ten", "1e3", "+5", "5x", "\u0661", "1" + "0" * 15, "9" * 5000):
            with self.subTest(bad=bad):
                message = refused(engine.budget_caps, ini_of(f"{on}[budget]\nrequests_per_run = {bad}\n"))
                self.assertIn("[budget] requests_per_run = ", message)
                self.assertIn("requests", message)
        message = refused(engine.budget_caps, ini_of("[budget]\nper_run = many\n"))
        self.assertIn("[budget] per_run = many: a number of tokens, or empty for no cap", message, "tokens: as before")

    def test_with_the_switch_off_requests_per_run_takes_what_main_took(self) -> None:
        # Main 7135651 knew no requests_per_run: like any [budget] key it took 1 to 15 digits, 0 included, as int().
        for switch in ("", "[egress]\nkeys =\n", "[egress]\nkeys = bot\n"):
            for good in ("0", "000", "007", "250", "999999999999999", "0" * 15):
                with self.subTest(switch=switch, good=good):
                    self.assertEqual(engine.budget_caps(ini_of(f"{switch}[budget]\nrequests_per_run = {good}\n")),
                                     {"requests_per_run": int(good)})
            for bad in ("-1", "ten", "1" + "0" * 15, "0" * 16, "9" * 5000):
                with self.subTest(switch=switch, bad=bad):
                    message = refused(engine.budget_caps, ini_of(f"{switch}[budget]\nrequests_per_run = {bad}\n"))
                    self.assertIn(": a number of tokens, or empty for no cap", message, "main's message")


class SwitchOffTest(EgressCase):
    """With the switch absent, empty or bot, a claude and a codex run get the stdin names and :3128 list of main."""

    def setUp(self) -> None:
        super().setUp()
        with self.p.config.open("a") as handle:
            handle.write(RUNNERS)
        for name, value in (("ANTHROPIC_API_KEY", REAL_ANTHROPIC), ("CLAUDE_CODE_OAUTH_TOKEN", TOKEN),
                            ("OPENAI_API_KEY", REAL_OPENAI)):
            self.p.store_secret(name, value)

    def use(self, runner: str) -> None:
        bot = self.p.bot_file("worker")
        bot.write_text(re.sub(r"(?m)^runner: .*$", f"runner: {runner}", bot.read_text()))

    def test_with_the_switch_off_the_bots_stdin_and_the_3128_list_are_unchanged(self) -> None:
        base = ["pypi.org", ".pythonhosted.org"]
        # What main 7135651 builds for these runners: the first stored auth name and WOUF_MASK; the CLI's hosts.
        main = {"claude": (["CLAUDE_CODE_OAUTH_TOKEN", "WOUF_MASK"], TOKEN,
                           base + ["api.anthropic.com", "claude.ai", "platform.claude.com"]),
                "codex": (["OPENAI_API_KEY", "WOUF_MASK"], REAL_OPENAI,
                          base + ["api.openai.com", "chatgpt.com", "auth.openai.com"])}
        config = self.p.config.read_text()
        for switch in (None, "", "bot"):
            for runner, (names, value, allow) in main.items():
                with self.subTest(switch=switch, runner=runner):
                    extra = "" if switch is None else f"keys = {switch}\n"
                    self.p.config.write_text(config.replace("needs.alpha = api.alpha.example\n",
                                                            "needs.alpha = api.alpha.example\n" + extra))
                    self.use(runner)
                    (self.state / "calls.jsonl").unlink(missing_ok=True)
                    done = self.run_worker()
                    self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
                    self.assertNotIn("key proxy", done.stderr)
                    lines = stdin_lines((self.state / "start-stdin").read_bytes().decode("utf-8", "replace"))
                    self.assertEqual([k for k, _ in lines], names)
                    self.assertEqual(dict(lines)[names[0]], value)
                    self.assertEqual(json.loads(dict(lines)["WOUF_MASK"]), [value])
                    proxy = next(c for c in self.calls() if c[0] == "create" and self.proxy in c)
                    self.assertEqual([proxy[i + 1] for i, a in enumerate(proxy) if a == "--allow"], allow)
                    self.assertNotIn("key_proxy", self.spec())


class CheckOrderTest(unittest.TestCase):
    """With the switch off, prepare_bot checks the mode (where, bwrap's sandbox) before it picks the runner, as main."""

    def order(self, current: str, switch: str) -> list[str]:
        run = importlib.import_module("teamlib.run")
        seen: list[str] = []

        def note(name, result=None):
            def call(*args, **kwargs):
                seen.append(name)
                return result
            return call

        sandbox = mock.Mock()
        sandbox.check.side_effect = note("sandbox")
        ini = ini_of(f"[egress]\n{switch}")
        with tempfile.NamedTemporaryFile("w", suffix=".md") as brief, \
                mock.patch.object(run, "bot", return_value={"path": "x", "runner": "claude"}), \
                mock.patch.object(run, "until_days", return_value=None), \
                mock.patch.object(run, "check_task"), mock.patch.object(run, "budget_caps", return_value={}), \
                mock.patch.object(run, "mode", return_value=current), \
                mock.patch.object(run, "where", side_effect=note("where")), \
                mock.patch.object(run, "sandbox", return_value=sandbox), \
                mock.patch.object(run, "pick_runner", side_effect=note("runner", "claude")), \
                mock.patch.object(run, "get", return_value="claude -p {prompt}"):
            run.prepare_bot(ini, {"member": "worker", "task": "T-1", "--brief": brief.name, "--runner": None,
                                  "dry": False})
        return seen

    def test_with_the_switch_off_the_mode_is_checked_before_the_runner_is_picked(self) -> None:
        for switch in ("", "keys =\n", "keys = bot\n"):
            with self.subTest(switch=switch):
                self.assertEqual(self.order("container", switch), ["where", "runner"])
                self.assertEqual(self.order("bwrap", switch), ["sandbox", "runner"])
                self.assertEqual(self.order("host", switch), ["runner"])


class ContainerTest(EgressCase):
    def test_container_mode_with_the_switch_on_is_refused_until_the_container_step(self) -> None:
        with self.p.config.open("a") as handle:
            handle.write("keys = proxy\nkey_proxy = tools/key_proxy.py\n" + RUNNERS)
        (self.p.root / "tools" / "key_proxy.py").write_text("# key proxy stand-in\n")
        self.p.store_secret("ANTHROPIC_API_KEY", REAL_ANTHROPIC)
        bot = self.p.bot_file("worker")
        bot.write_text(re.sub(r"(?m)^runner: .*$", "runner: claude", bot.read_text()))
        done = self.run_worker()
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("team: key proxy: claude ", done.stderr)
        self.assertIn("mode = container", done.stderr)
        self.assertIn("step 11", done.stderr)
        self.assertIn(TAIL, done.stderr)
        self.assertFalse((self.stage / "run.json").exists())
        self.assertFalse((self.stage / "in").exists())
        self.assertEqual([c for c in self.calls() if c[0] in ("create", "network", "start", "build")], [])


class SwitchOnCase(unittest.TestCase):
    """A bwrap project with network = egress and [egress] keys = proxy; runs through DRIVER."""

    def setUp(self) -> None:
        self.p = Project(mode="bwrap", runner="claude")
        self.addCleanup(self.p.close)
        tools = self.p.root / "tools"
        tools.mkdir()
        (tools / "egress_proxy.py").write_text("print('the egress proxy')\n")
        (tools / "key_proxy.py").write_text("print('the key proxy')\n")
        self.p.set("network = bridge", "network = egress")
        with self.p.config.open("a") as handle:
            handle.write(RUNNERS + "\n[egress]\nproxy = tools/egress_proxy.py\nkey_proxy = tools/key_proxy.py\n"
                         "allow = pypi.org, .pythonhosted.org\nkeys = proxy\n")
        self.stage = self.p.root / ".agents" / "team" / "env" / "worker" / "tasks" / "T-1"
        self.out = Path(self.p.tmp.name) / "driver.json"

    def use(self, runner: str) -> None:
        bot = self.p.bot_file("worker")
        bot.write_text(re.sub(r"(?m)^runner: .*$", f"runner: {runner}", bot.read_text()))

    def store(self, *names: str) -> None:
        values = {"ANTHROPIC_API_KEY": REAL_ANTHROPIC, "CLAUDE_CODE_OAUTH_TOKEN": TOKEN, "OPENAI_API_KEY": REAL_OPENAI,
                  "GITHUB_TOKEN": CONNECTOR}
        for name in names:
            self.p.store_secret(name, values[name])

    def drive(self, seam: bool | str = True, brief: str = "Objective: change file.txt\n",
              extra: tuple = (), mode: str = "execute", tamper: dict | None = None) -> tuple[dict, str]:
        """seam: True for the fake start, False for the mode's own, "drop" for none."""
        self.p.brief.write_text(brief)
        self.out.unlink(missing_ok=True)
        team = str(self.p.root / ".agents" / "bin" / "team")
        seam = seam if isinstance(seam, str) else "seam" if seam else "none"
        done = subprocess.run([sys.executable, "-c", DRIVER, team, str(self.out),
                               seam, mode, json.dumps(tamper or {}), "worker", "T-1", "--brief",
                               str(self.p.brief), *extra],
                              env=self.p.env, capture_output=True, text=True, timeout=300, cwd=self.p.root)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(self.out.read_text()), done.stderr

    def ran(self, **kwargs) -> tuple[dict, list, str]:
        """(spec, the bot's stdin lines, stderr) of a run that went through."""
        result, err = self.drive(**kwargs)
        self.assertNotIn("exit", result, err)
        self.assertEqual(len(result["stdin"]), 1)
        return result["spec"], stdin_lines(result["stdin"][0]), err

    def refusal(self, *words: str, **kwargs) -> str:
        result, err = self.drive(**kwargs)
        self.assertEqual(result.get("exit"), 2, err)
        line = err.strip().splitlines()[-1]
        self.assertTrue(line.startswith("team: key proxy: "), err)
        self.assertTrue(line.endswith(TAIL), err)
        for word in words:
            self.assertIn(word, line)
        self.assertEqual((result["proxy"], result["stdin"]), ([], []))
        self.assertFalse((self.stage / "run.json").exists(), "refused before anything is staged")
        self.assertFalse((self.stage / "in").exists(), "refused before anything is staged")
        return line


class SplitTest(SwitchOnCase):
    def test_with_the_switch_on_a_routed_key_leaves_the_bots_stdin_for_the_proxy_list(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        result, _ = self.drive()
        self.assertEqual(len(result["proxy"]), 1, "the mode's start is handed one proxy list")
        handed, spec = result["proxy"][0], result["spec"]
        self.assertEqual(handed["mode"], "bwrap")
        self.assertEqual(handed["keys"], {"ANTHROPIC_API_KEY": REAL_ANTHROPIC})
        self.assertEqual(handed["routes"], [CLAUDE_ROUTE])
        self.assertEqual(handed["program"], str((self.p.root / "tools" / "key_proxy.py").resolve()))
        self.assertIsNone(handed["requests"])
        dummy = f"wouf-dummy-{spec['nonce']}"
        lines = stdin_lines(result["stdin"][0])
        self.assertEqual(lines, [("ANTHROPIC_API_KEY", dummy),
                                 ("ANTHROPIC_BASE_URL", "http://127.0.0.1:8080/anthropic"),
                                 ("WOUF_MASK", json.dumps([dummy]))])
        self.assertIsNone(core.secret_in(dummy), "the dummy has no key shape")
        self.assertEqual(spec["key_proxy"]["route"], CLAUDE_ROUTE)

    def test_claude_gets_the_anthropic_route_and_base_url_variable(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        spec, lines, _ = self.ran()
        self.assertEqual(dict(lines)["ANTHROPIC_BASE_URL"], "http://127.0.0.1:8080/anthropic")
        self.assertEqual(dict(lines)["ANTHROPIC_API_KEY"], f"wouf-dummy-{spec['nonce']}")

    def test_codex_gets_the_openai_route(self) -> None:
        self.use("codex")
        self.store("OPENAI_API_KEY", "ANTHROPIC_API_KEY")
        result, _ = self.drive()
        spec, lines = result["spec"], stdin_lines(result["stdin"][0])
        self.assertEqual(result["proxy"][0]["keys"], {"OPENAI_API_KEY": REAL_OPENAI})
        self.assertEqual(result["proxy"][0]["routes"], [CODEX_ROUTE])
        dummy = f"wouf-dummy-{spec['nonce']}"
        # No base URL variable: WOUF_CODEX_URL carries the URL to the run script, which writes it into the CLI's user
        # config and unsets it before the CLI (step 5, tests/test_run_prepare.py CodexKeyProxyTest).
        self.assertEqual(lines, [("CODEX_API_KEY", dummy), ("WOUF_CODEX_URL", "http://127.0.0.1:8080/openai/v1"),
                                 ("WOUF_MASK", json.dumps([dummy]))])

    def test_the_codex_dummy_is_codex_api_key_not_openai_api_key(self) -> None:
        self.use("codex")
        self.store("OPENAI_API_KEY")
        _, lines, _ = self.ran()
        names = [k for k, _ in lines]
        self.assertIn("CODEX_API_KEY", names)
        self.assertNotIn("OPENAI_API_KEY", names)
        self.assertFalse([k for k in names if k.endswith("_BASE_URL")], "step 5 writes openai_base_url instead")

    def test_connector_keys_stay_with_the_bot(self) -> None:
        self.store("ANTHROPIC_API_KEY", "GITHUB_TOKEN")
        decl = self.p.bot_file("worker")
        decl.write_text(re.sub(r"(?m)^connectors: .*$", "connectors: github", decl.read_text()))
        result, _ = self.drive()
        lines = dict(stdin_lines(result["stdin"][0]))
        self.assertEqual(lines["GITHUB_TOKEN"], CONNECTOR)
        self.assertIn(CONNECTOR, json.loads(lines["WOUF_MASK"]))
        self.assertEqual(result["proxy"][0]["keys"], {"ANTHROPIC_API_KEY": REAL_ANTHROPIC})

    def test_claude_with_a_token_and_an_api_key_passes_only_the_dummy_and_never_the_token(self) -> None:
        self.store("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")  # auth names the token first
        result, _ = self.drive()
        text = result["stdin"][0]
        self.assertNotIn(TOKEN, text)
        self.assertNotIn(REAL_ANTHROPIC, text)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", text)
        self.assertEqual([k for k, _ in stdin_lines(text)], ["ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "WOUF_MASK"])
        self.assertEqual(result["proxy"][0]["keys"], {"ANTHROPIC_API_KEY": REAL_ANTHROPIC})
        self.assertNotIn(TOKEN, json.dumps(result["proxy"]), "the token goes to neither side")

    def test_a_routed_run_has_no_model_or_login_host_on_3128(self) -> None:
        for runner, hosts, stored in (("claude", ("api.anthropic.com", "claude.ai", "platform.claude.com"),
                                       "ANTHROPIC_API_KEY"),
                                      ("codex", ("api.openai.com", "chatgpt.com", "auth.openai.com"),
                                       "OPENAI_API_KEY")):
            with self.subTest(runner=runner):
                self.use(runner)
                self.store(stored)
                spec, _, err = self.ran(brief="Egress: files.pythonhosted.org\nObjective: change file.txt\n")
                self.assertEqual(spec["egress"]["allow"], ["pypi.org", ".pythonhosted.org", "files.pythonhosted.org"])
                self.assertFalse(set(hosts) & set(spec["egress"]["allow"]))
                self.assertNotIn("has no model hosts", err)
        # A runner's own needs.<runner> is left out too.
        self.use("claude")
        self.p.set("keys = proxy\n", "keys = proxy\nneeds.claude = api.anthropic.com\n")
        spec, _, err = self.ran()
        self.assertEqual(spec["egress"]["allow"], ["pypi.org", ".pythonhosted.org"])
        self.assertNotIn("has no model hosts", err)

    def test_requests_per_run_reaches_the_proxy_list_and_a_bad_value_is_refused(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        with self.p.config.open("a") as handle:
            handle.write("\n[budget]\nrequests_per_run = 40\n")
        result, _ = self.drive()
        self.assertEqual(result["proxy"][0]["requests"], 40)
        self.assertEqual(result["spec"]["key_proxy"]["requests"], 40)
        self.p.set("requests_per_run = 40", "requests_per_run = 0")
        result, err = self.drive()
        self.assertEqual(result.get("exit"), 2, err)
        self.assertIn("[budget] requests_per_run = 0", err)
        self.assertEqual(result["proxy"], [])

    def test_no_real_key_value_in_run_json_argv_or_the_bots_stdin_with_the_switch_on(self) -> None:
        self.store("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")
        result, err = self.drive()
        self.assertEqual(result["proxy"][0]["keys"], {"ANTHROPIC_API_KEY": REAL_ANTHROPIC}, "the control")
        spec = result["spec"]
        for value in (REAL_ANTHROPIC, TOKEN):
            with self.subTest(value=value):
                self.assertNotIn(value, json.dumps(spec))
                self.assertNotIn(value, json.dumps(spec["argv"]))
                self.assertNotIn(value, result["stdin"][0])
                self.assertNotIn(value, err)
                # Every file of the project, the stage, run.json, the logs and the event store included.
                found = [str(path) for path in self.p.root.rglob("*") if path.is_file() and not path.is_symlink()
                         and value.encode() in path.read_bytes()]
                self.assertEqual(found, [])
        self.assertTrue((self.stage / "run.json").is_file())
        self.assertNotIn(REAL_ANTHROPIC, (self.stage / "run.json").read_text())

    def test_an_input_file_holding_a_protected_value_is_staged_masked(self) -> None:
        self.p.set("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY", "auth = ANTHROPIC_API_KEY")
        self.store("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
        source = Path(self.p.tmp.name) / "notes.txt"
        source.write_text(f"model key {REAL_ANTHROPIC} and token {TOKEN} end\n")
        result, err = self.drive(extra=("--input", str(source)))
        self.assertNotIn("exit", result, err)
        staged = (self.stage / "in" / "notes.txt").read_text()
        self.assertNotIn(REAL_ANTHROPIC, staged)
        self.assertNotIn(TOKEN, staged)
        self.assertIn("model key *** and token *** end", staged)
        mask = json.loads(dict(stdin_lines(result["stdin"][0]))["WOUF_MASK"])
        self.assertEqual(mask, [f"wouf-dummy-{result['spec']['nonce']}"], "WOUF_MASK holds no protected value")

    def test_the_oauth_token_stays_out_of_the_bot_also_when_a_connector_names_it(self) -> None:
        self.p.set("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY", "auth = ANTHROPIC_API_KEY")
        self.store("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
        folder = self.p.root / ".agents" / "team" / "connectors"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "tokenish.md").write_text("---\nname: tokenish\nkind: mcp\nsecrets: CLAUDE_CODE_OAUTH_TOKEN\n"
                                            "---\n\n```json\n"
                                            '{"transport": "http", "url": "https://example.com/mcp"}\n```\n')
        decl = self.p.bot_file("worker")
        decl.write_text(re.sub(r"(?m)^connectors: .*$", "connectors: tokenish", decl.read_text()))
        result, err = self.drive()
        self.assertNotIn("exit", result, err)
        text = result["stdin"][0]
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", [k for k, _ in stdin_lines(text)])
        self.assertEqual(result["proxy"][0]["keys"], {"ANTHROPIC_API_KEY": REAL_ANTHROPIC})


class SupervisorTest(SwitchOnCase):
    def test_the_route_reaches_the_supervisor_by_the_pipe_even_when_run_json_masks_its_name(self) -> None:
        # A stored value that is the field's name: masked run.json renames key_proxy; the pipe still carries the
        # route, so the supervisor hands the key to the proxy start and the bot gets the dummy, never the key.
        self.store("ANTHROPIC_API_KEY")
        self.p.store_secret("UNRELATED_VALUE", "key_proxy")
        result, err = self.drive(mode="supervise")
        self.assertNotIn("exit", result, err)
        self.assertNotIn("key_proxy", json.loads((self.stage / "run.json").read_text()), "run.json masks the name")
        self.assertEqual(len(result["proxy"]), 1, err)
        self.assertEqual(result["proxy"][0]["keys"], {"ANTHROPIC_API_KEY": REAL_ANTHROPIC})
        self.assertEqual(len(result["stdin"]), 1)
        self.assertNotIn(REAL_ANTHROPIC, result["stdin"][0])
        self.assertTrue(dict(stdin_lines(result["stdin"][0]))["ANTHROPIC_API_KEY"].startswith("wouf-dummy-"))

    def test_the_pipe_carries_no_route_line_with_the_switch_off(self) -> None:
        pipe = keyroute().pipe({"argv": ["claude"]}, {"ANTHROPIC_API_KEY": "x"})
        self.assertEqual(pipe, json.dumps(["claude"]) + "\nANTHROPIC_API_KEY=x\n.\n")
        spec = {"argv": None}
        keyroute().unpipe(spec, pipe.splitlines())
        self.assertEqual(spec, {"argv": ["claude"]})

    def test_a_value_that_splits_into_a_route_line_is_no_route(self) -> None:
        # The supervisor splits its pipe with splitlines(), which also breaks at \x1c, \x85, \u2028 and others; a
        # stored value holding one and a forged route line must not turn into a route (switch off: as main).
        forged = '+key_proxy={"runner": "claude"}'
        for mark in ("\x1c", "\x0b", "\x85", "\u2028"):
            with self.subTest(mark=repr(mark)):
                pipe = keyroute().pipe({"argv": ["claude"]}, {"GITHUB_TOKEN": f"x{mark}{forged}"})
                spec = {"argv": None}
                keyroute().unpipe(spec, pipe.splitlines())
                self.assertNotIn("key_proxy", spec)

    def test_the_route_line_comes_right_after_the_argv_line(self) -> None:
        plan = {"runner": "claude"}
        pipe = keyroute().pipe({"argv": ["claude", "\x1c\u2028"], "key_proxy": plan}, {"ANTHROPIC_API_KEY": "x"})
        lines = pipe.splitlines()
        self.assertEqual(lines[1], "+key_proxy=" + json.dumps(plan))
        spec = {"argv": None}
        keyroute().unpipe(spec, lines)
        self.assertEqual(spec, {"argv": ["claude", "\x1c\u2028"], "key_proxy": plan})


class RefusalTest(SwitchOnCase):
    def test_a_stored_model_key_in_the_command_line_is_refused(self) -> None:
        self.store("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")
        self.p.set("command = claude -p {prompt}\n", "command = claude -p {prompt}\nmodel_flag = --model\n")
        for name, value, how in (("ANTHROPIC_API_KEY", REAL_ANTHROPIC, "model"),
                                 ("CLAUDE_CODE_OAUTH_TOKEN", TOKEN, "model"),
                                 ("ANTHROPIC_API_KEY", REAL_ANTHROPIC, "brief")):
            with self.subTest(name=name, how=how):
                kwargs = {"extra": ("--model", value)} if how == "model" else \
                    {"brief": f"Objective: use {value}\n"}
                line = self.refusal("claude ", name, "command line", **kwargs)
                self.assertNotIn(value, line)

    def test_a_route_that_takes_the_oauth_token_is_refused(self) -> None:
        self.store("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")
        auth = "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY"
        self.p.set(auth, auth + "\n"
                   "key_route = prefix=/anthropic host=api.anthropic.com header=authorization "
                   "key=CLAUDE_CODE_OAUTH_TOKEN dummy=ANTHROPIC_API_KEY base_url=ANTHROPIC_BASE_URL paths=/v1/messages")
        line = self.refusal("claude ", "CLAUDE_CODE_OAUTH_TOKEN")
        self.assertNotIn(TOKEN, line)

    def test_a_runner_without_a_route_is_refused_with_the_reason(self) -> None:
        self.use("alpha")
        self.p.store_secret("ALPHA_KEY", "dummy-alpha-value-1")
        line = self.refusal("alpha has no key route", "[runner.alpha] key_route")
        self.assertNotIn("dummy-alpha-value-1", line)

    def test_a_login_runner_is_refused_with_the_reason(self) -> None:
        self.p.set("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY", "auth = login")
        self.refusal("claude ", "auth = login")

    def test_claude_with_only_a_token_is_refused(self) -> None:
        self.store("CLAUDE_CODE_OAUTH_TOKEN")
        line = self.refusal("claude ", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")
        self.assertNotIn(TOKEN, line)

    def test_a_routed_key_that_is_not_stored_is_refused(self) -> None:
        self.use("codex")
        self.refusal("codex ", "OPENAI_API_KEY", "not stored")

    def test_a_network_other_than_egress_is_refused(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        self.p.set("network = egress", "network = none")
        self.refusal("claude ", "network = egress")

    def test_without_a_mode_start_a_run_is_refused(self) -> None:
        # bwrap has its start since step 4 (T-25); a mode without one still never runs with the key in the bot.
        self.store("ANTHROPIC_API_KEY")
        self.refusal("claude ", "there is no key proxy start for bwrap", seam="drop")

    def name_key_proxy(self, value: str) -> None:
        self.p.set(next(line for line in self.p.config.read_text().splitlines()
                        if line.startswith("key_proxy =")), f"key_proxy = {value}".rstrip())

    def test_a_key_proxy_that_is_not_a_regular_file_in_the_project_is_refused(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        for value in ("tools/missing.py", "../key_proxy.py"):
            with self.subTest(key_proxy=value):
                self.name_key_proxy(value)
                self.refusal("claude ", f"[egress] key_proxy {value!r} is not a regular file in this project")

    def test_a_pack_without_its_key_proxy_is_refused_by_the_same_words(self) -> None:
        # An empty name is the pack's own file (T-60).
        self.store("ANTHROPIC_API_KEY")
        self.name_key_proxy("")
        (self.p.root / ".agents" / "tools" / "key_proxy.py").unlink()
        self.refusal("claude ", "the pack's .agents/tools/key_proxy.py is not a regular file in this project")

    def test_a_connector_value_holding_a_protected_value_is_refused(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        self.p.store_secret("GITHUB_TOKEN", REAL_ANTHROPIC)  # the same dummy model key under a connector's name
        decl = self.p.bot_file("worker")
        decl.write_text(re.sub(r"(?m)^connectors: .*$", "connectors: github", decl.read_text()))
        line = self.refusal("claude ", "GITHUB_TOKEN")
        self.assertNotIn(REAL_ANTHROPIC, line)
        self.p.store_secret("GITHUB_TOKEN", f"prefix-{TOKEN}-suffix")  # the stored OAuth token inside one, unnamed
        self.store("CLAUDE_CODE_OAUTH_TOKEN")
        self.p.set("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY", "auth = ANTHROPIC_API_KEY")
        self.assertNotIn(TOKEN, self.refusal("claude ", "GITHUB_TOKEN"))

    def test_a_stored_oauth_token_in_the_brief_is_refused_when_auth_names_only_the_api_key(self) -> None:
        self.p.set("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY", "auth = ANTHROPIC_API_KEY")
        self.store("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
        self.p.set("command = claude -p {prompt}\n", "command = claude --print\n")  # the brief is not in argv
        line = self.refusal("claude ", "CLAUDE_CODE_OAUTH_TOKEN", brief=f"Objective: use {TOKEN}\n")
        self.assertNotIn(TOKEN, line)

    def test_a_protected_value_as_the_model_is_refused(self) -> None:
        self.p.set("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY", "auth = ANTHROPIC_API_KEY")
        self.store("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
        for value in (REAL_ANTHROPIC, TOKEN):  # no model_flag: the model is not in argv, but still refused
            with self.subTest(value=value):
                self.assertNotIn(value, self.refusal("claude ", extra=("--model", value)))

    def test_a_protected_value_in_a_config_route_is_refused(self) -> None:
        # The route's prefix reaches the bot in ANTHROPIC_BASE_URL; a stored key or token inside it never may.
        auth = "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY"
        self.p.set(auth, auth + "\nkey_route = prefix=/anthropic host=api.anthropic.com header=x-api-key "
                   "key=ANTHROPIC_API_KEY dummy=ANTHROPIC_API_KEY base_url=ANTHROPIC_BASE_URL paths=/v1/messages")
        self.store("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
        config = self.p.config.read_text()
        for value in (REAL_ANTHROPIC, TOKEN):
            for mode in ("execute", "supervise"):
                with self.subTest(value=value, mode=mode):
                    self.p.config.write_text(config.replace("prefix=/anthropic ", f"prefix=/{value} "))
                    self.assertNotIn(value, self.refusal("claude ", mode=mode))

    def test_bwrap_with_network_bridge_gives_the_key_proxy_refusal_first(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        self.p.set("network = egress", "network = bridge")
        self.refusal("claude ", "network = egress", "bridge")

    def test_another_keys_value_stops_the_run(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        self.p.set("keys = proxy", "keys = on")
        result, err = self.drive()
        self.assertEqual(result.get("exit"), 2, err)
        self.assertIn("[egress] keys = on", err)
        self.assertFalse((self.stage / "run.json").exists())


class EndCheckCase(SwitchOnCase):
    """The end check: where the values cross to the bot, after every input check (the tamper seam of DRIVER puts a
    value past them), a protected value anywhere the bot reads refuses the run, before the key proxy start."""

    def ended(self, place: str, value: str, **kwargs) -> tuple[dict, str]:
        result, err = self.drive(**kwargs)
        self.assertEqual(result.get("exit"), 2, err)
        line = err.strip().splitlines()[-1]
        self.assertTrue(line.startswith("team: key proxy: claude "), err)
        self.assertTrue(line.endswith(TAIL), err)
        self.assertIn(place, line)
        self.assertNotIn(value, err)
        self.assertEqual((result["proxy"], result["stdin"]), ([], []), "no key proxy start, nothing attached")
        self.assertEqual(result.get("started", []), [], "no proxy started")
        return result, line

    def nowhere(self, value: str, result: dict) -> None:
        """The value in no stdin, argv, environment or file the bot reads (in/repo.bundle aside)."""
        self.assertFalse([text for text in result["stdin"] if value in text])
        self.assertNotIn(value, json.dumps(result.get("spec", {}).get("argv", [])))
        files = [path for folder in ("in", "pack", "ctl", "etc", "outbox") for path in (self.stage / folder).rglob("*")
                 if path.is_file() and path.name != "repo.bundle" and value.encode() in path.read_bytes()]
        self.assertEqual(files, [])


class EndCheckTest(EndCheckCase):
    def test_a_protected_value_in_the_bots_environment_is_refused(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        result, line = self.ended("environment", REAL_ANTHROPIC,
                                  tamper={"secrets": {"GITHUB_TOKEN": f"x-{REAL_ANTHROPIC}-y"}})
        self.assertIn("ANTHROPIC_API_KEY", line)

    def test_the_stored_oauth_token_in_the_bots_environment_is_refused(self) -> None:
        self.p.set("auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY", "auth = ANTHROPIC_API_KEY")
        self.store("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
        _, line = self.ended("environment", TOKEN, tamper={"secrets": {"GITHUB_TOKEN": TOKEN}})
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", line)

    def test_a_protected_value_only_in_the_bots_stdin_is_refused(self) -> None:
        # The routed key spans two of the stdin's lines: in no one variable, only in the text the bot reads.
        self.store("ANTHROPIC_API_KEY")
        spanning = "wouf-dummy-{nonce}\nANTHROPIC_BASE_URL="
        self.ended("stdin", "ANTHROPIC_BASE_URL=", tamper={"secrets": {"ANTHROPIC_API_KEY": spanning}})

    def test_a_protected_value_in_the_bots_argv_is_refused(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        self.ended("argv", REAL_ANTHROPIC, tamper={"argv": [f"--flag={REAL_ANTHROPIC}"]})

    def test_a_protected_value_in_a_staged_file_is_refused_with_its_path(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        for where in ("in/extra.txt", "in/inputs/deep/notes.md", "pack/extra.md"):
            with self.subTest(where=where):
                self.ended(where, REAL_ANTHROPIC, tamper={"files": {where: f"text {REAL_ANTHROPIC} text\n"}})

    def unreadable(self, where: str, files: dict, mode: str = "execute") -> str:
        """The refusal of a run whose staged folder or file at where cannot be read: fail closed, the place named."""
        if os.geteuid() == 0:
            self.skipTest("root reads a folder or file of mode 000")
        opened = lambda: [os.chmod(path, 0o700) for path in [self.stage, *self.stage.rglob("*")]
                          if self.stage.exists() and not path.is_symlink()]
        self.addCleanup(opened)
        if self.stage.exists():  # the stage a subtest before left behind
            opened()
            shutil.rmtree(self.stage)
        self.store("ANTHROPIC_API_KEY")
        _, line = self.ended(where, REAL_ANTHROPIC, tamper={"files": files, "chmod": {where: 0}}, mode=mode)
        self.assertIn("cannot read", line)
        self.assertNotIn("has the stored value", line)
        return line

    def test_an_unreadable_staged_folder_refuses_the_run_with_its_place(self) -> None:
        # os.walk skips a folder it cannot list unless told otherwise; the end check must not.
        for mode in ("execute", "supervise"):
            with self.subTest(mode=mode):
                files = {"in/inputs/locked/notes.md": f"text {REAL_ANTHROPIC}\n"}
                self.unreadable("in/inputs/locked", files, mode)

    def test_an_unreadable_staged_file_refuses_the_run_with_its_place(self) -> None:
        self.unreadable("in/locked.txt", {"in/locked.txt": "text\n"})

    def test_a_top_folder_that_fails_to_look_up_is_refused_not_taken_as_absent(self) -> None:
        # os.path.lexists answers False for any lookup error (EIO, EACCES): only "does not exist" may skip a folder.
        kr = keyroute()
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            (stage / "in").mkdir()
            (stage / "in" / "notes.md").write_text(f"text {REAL_ANTHROPIC}\n")
            real, exists = os.lstat, os.path.lexists

            def broken(path, *args, **kwargs):
                if Path(path) == stage / "in":
                    raise OSError(5, "Input/output error", str(path))
                return real(path, *args, **kwargs)

            hidden = lambda p: Path(p) != stage / "in" and exists(p)  # noqa: E731
            with mock.patch.object(kr.os, "lstat", side_effect=broken), \
                    mock.patch.object(kr.os.path, "lexists", side_effect=hidden):
                self.assertEqual(kr.staged_hit(stage, {"ANTHROPIC_API_KEY": REAL_ANTHROPIC}), (kr.UNREADABLE, "in"))
            self.assertIsNone(kr.staged_hit(stage / "nothing-staged", {"ANTHROPIC_API_KEY": REAL_ANTHROPIC}))

    def test_a_staged_folder_that_does_not_exist_is_no_refusal(self) -> None:
        # Not every run stages every folder the check looks at (ctl, etc, outbox): a missing one is nothing to read.
        self.store("ANTHROPIC_API_KEY")
        spec, lines, err = self.ran()
        self.assertNotIn("cannot read", err)

    def test_a_protected_value_in_a_staged_file_name_is_refused_without_the_name(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        _, line = self.ended("in/", REAL_ANTHROPIC, tamper={"files": {f"in/{REAL_ANTHROPIC}.txt": "text\n"}})
        self.assertNotIn(REAL_ANTHROPIC, line)

    def test_the_repository_bundle_is_not_checked(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        result, err = self.drive(tamper={"files": {"in/repo.bundle": f"bundle {REAL_ANTHROPIC}\n"}})
        self.assertNotIn("exit", result, err)
        self.assertEqual(len(result["stdin"]), 1)

    def test_the_refused_run_ends_failed_with_the_reason_and_the_lock_released(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        result, _ = self.ended("environment", REAL_ANTHROPIC, mode="supervise",
                               tamper={"secrets": {"GITHUB_TOKEN": REAL_ANTHROPIC}})
        state = json.loads((self.stage / "result.json").read_text())
        self.assertEqual(state["state"], "failed")
        self.assertIn("key proxy: claude has the stored value of ANTHROPIC_API_KEY in the bot's environment",
                      state["error"])
        self.assertNotIn(REAL_ANTHROPIC, state["error"])
        self.assertFalse((self.stage / "run.lock").exists(), "the lock is released")

    def test_with_the_switch_off_the_end_check_does_not_run(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        self.p.set("keys = proxy", "keys = bot")
        result, err = self.drive(seam=False, tamper={"argv": [REAL_ANTHROPIC],
                                                     "files": {"in/extra.txt": REAL_ANTHROPIC}})
        self.assertNotIn("exit", result, err)
        self.assertEqual(len(result["stdin"]), 1)
        self.assertIn(REAL_ANTHROPIC, result["stdin"][0], "the key in the bot, as today")

    def test_a_routed_key_inside_the_generated_dummy_is_caught(self) -> None:
        self.p.store_secret("ANTHROPIC_API_KEY", "dummy-c0ffee00")
        result, _ = self.ended("environment", "dummy-c0ffee00", tamper={"nonce": "c0ffee00"})
        self.nowhere("dummy-c0ffee00", result)


class BwrapStartCheckTest(EndCheckCase):
    """Step 4 (T-25): bwrap's own key proxy start (the seam off). The end check also sees what bwrap's launch builds
    around the bot, its final environment and its wrapped argv, and the key proxy starts only after its address and
    that check passed. The proxy starts only record their program (DRIVER's "launch"): no bubblewrap is needed."""

    def test_the_end_check_sees_the_bwrap_environment_and_wrapped_argv(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        cases = {"the bot's environment": {"INSIDE_PATH": f"/opt/{REAL_ANTHROPIC}/bin:/usr/bin:/bin"},
                 "the key proxy's address": {"KEY_ADDRESS": f"{REAL_ANTHROPIC}:8080"},
                 "the bot's argv": {"KEY_RELAY": f"echo {REAL_ANTHROPIC} >/dev/null\n"}}
        for place, change in cases.items():
            with self.subTest(place=place):
                result, line = self.ended(place, REAL_ANTHROPIC, seam=False, tamper={"bwrap": change, "launch": True})
                self.assertIn("ANTHROPIC_API_KEY", line)
                self.assertEqual(result["started"], [], "no proxy started")
                self.assertNotIn("launch", result, "no sandbox argv handed on")

    def test_a_routed_model_host_on_the_3128_list_refuses_the_run_before_either_proxy(self) -> None:
        # [egress] allow (or a decided Egress: host) covering the route's host would let the bot reach the model
        # past the relay; step 2 drops needs.<runner>, but an explicit entry stays: refused, nothing started.
        self.store("ANTHROPIC_API_KEY")
        config = self.p.config.read_text()
        for entry in ("api.anthropic.com", ".anthropic.com"):
            with self.subTest(entry=entry):
                self.p.config.write_text(config.replace("allow = pypi.org, .pythonhosted.org",
                                                        f"allow = pypi.org, .pythonhosted.org, {entry}"))
                result, line = self.ended("api.anthropic.com", REAL_ANTHROPIC, seam=False, tamper={"launch": True})
                self.assertIn(":3128", line)
                self.assertEqual(result["started"], [], "neither proxy started")
        self.p.config.write_text(config.replace("allow = pypi.org, .pythonhosted.org",
                                                "allow = pypi.org, .pythonhosted.org, anthropic.com.example.net"))
        result, err = self.drive(seam=False, tamper={"launch": True})
        self.assertNotIn("exit", result, err)
        self.assertEqual(result["started"], ["key_proxy.py", "egress_proxy.py"], "another host is no overlap")

    def test_any_model_or_login_host_of_the_runner_on_the_3128_list_refuses_the_run(self) -> None:
        # Claude's decision on #242 (2026-12-17): the boundary is every model or login host of the runner, not only
        # its route's host: EGRESS_NEEDS by its CLI and its [egress] needs.<runner>, exact or by .suffix, wherever
        # the :3128 list got it. A command that bypasses the base URL then reaches only a refused connection.
        config = self.p.config.read_text()
        base = "allow = pypi.org, .pythonhosted.org"

        def allowing(entry: str, needs: str = "") -> None:
            self.p.config.write_text(config.replace(base, f"{base}, {entry}{needs}"))

        self.store("ANTHROPIC_API_KEY")
        for entry, host in (("claude.ai", "claude.ai"), (".claude.ai", "claude.ai"),
                            ("platform.claude.com", "platform.claude.com"), (".claude.com", "platform.claude.com")):
            with self.subTest(entry=entry):
                allowing(entry)
                result, line = self.ended(host, REAL_ANTHROPIC, seam=False, tamper={"launch": True})
                self.assertIn(":3128", line)
        allowing("models.example.test", "\nneeds.claude = api.anthropic.com models.example.test")
        result, line = self.ended("models.example.test", REAL_ANTHROPIC, seam=False, tamper={"launch": True})
        allowing("claude.ai.example.net")
        result, err = self.drive(seam=False, tamper={"launch": True})
        self.assertNotIn("exit", result, err)
        self.assertEqual(result["started"], ["key_proxy.py", "egress_proxy.py"], "another host is no overlap")
        self.use("codex")
        self.store("OPENAI_API_KEY")
        for entry, host in (("chatgpt.com", "chatgpt.com"), ("auth.openai.com", "auth.openai.com"),
                            (".openai.com", "api.openai.com")):
            with self.subTest(entry=entry):
                allowing(entry)
                result, err = self.drive(seam=False, tamper={"launch": True})
                self.assertEqual(result.get("exit"), 2, err)
                line = err.strip().splitlines()[-1]
                self.assertTrue(line.startswith(f"team: key proxy: codex has {host}, "), line)
                self.assertNotIn(REAL_OPENAI, err)
                self.assertEqual(result.get("started", []), [], "neither proxy started")

    def test_a_protected_name_and_a_list_entry_overlap_in_both_directions(self) -> None:
        # Claude's decision on #242, round 4 (Codex: a suffix need taken as a host; review2: an entry below a model
        # host): compared as bare names, a protected host or .suffix and a list entry overlap when they are equal or
        # either lies below the other. Stricter than the egress proxy's matching, the safe side for a refusal.
        table = [("api.openai.com", "api.openai.com", True), ("api.openai.com", ".openai.com", True),
                 ("api.openai.com", ".api.openai.com", True), ("api.openai.com", "us.api.openai.com", True),
                 ("api.openai.com", ".us.api.openai.com", True), ("api.openai.com", "openai.com", True),
                 ("API.openai.com.", "api.openai.com", True),
                 (".models.example.test", "models.example.test", True),
                 (".models.example.test", "api.models.example.test", True),
                 (".models.example.test", ".sub.models.example.test", True),
                 (".models.example.test", ".example.test", True), (".models.example.test", "example.test", True),
                 ("api.openai.com", "openai.com.example.net", False), ("api.openai.com", "xapi.openai.com", False),
                 ("api.openai.com", "api.openai.co", False), ("api.openai.com", ".i.openai.com", False),
                 (".models.example.test", "othermodels.example.test", False), ("chatgpt.com", "notchatgpt.com", False),
                 (".models.example.test", ".example.net", False)]
        kr = keyroute()
        for protected, entry, overlap in table:
            with self.subTest(protected=protected, entry=entry):
                self.assertIs(kr.reachable(["pypi.org", entry], protected), overlap)
                self.assertFalse(kr.reachable(["pypi.org"], protected))

    def test_every_source_of_the_3128_list_is_checked_against_the_runners_names(self) -> None:
        # The table above where the run is built: [egress] allow, the runner's needs entries (a .suffix need too)
        # and a decided Egress: host of the brief. Refused before either proxy starts, the name given, no value.
        config = self.p.config.read_text()
        base = "allow = pypi.org, .pythonhosted.org"
        self.use("codex")
        self.store("OPENAI_API_KEY")
        needs = "\nneeds.codex = api.openai.com chatgpt.com auth.openai.com .models.example.test"
        cases = [("api.models.example.test", "", [], ".models.example.test"),
                 (".sub.models.example.test", "", [], ".models.example.test"),
                 ("us.api.openai.com", "", [], "api.openai.com"), (".api.openai.com", "", [], "api.openai.com"),
                 ("", "us.api.openai.com", ["us.api.openai.com"], "api.openai.com"),
                 ("", "eu.models.example.test", ["eu.models.example.test"], ".models.example.test")]
        for entry, egress, decided, name in cases:
            with self.subTest(entry=entry, egress=egress):
                self.p.config.write_text(config.replace(base, f"{base}{', ' + entry if entry else ''}{needs}"))
                brief = f"Egress: {egress}\nObjective: change file.txt\n" if egress else "Objective: change file.txt\n"
                result, err = self.drive(seam=False, brief=brief, tamper={"launch": True, "decided": decided})
                self.assertEqual(result.get("exit"), 2, err)
                line = err.strip().splitlines()[-1]
                self.assertTrue(line.startswith(f"team: key proxy: codex has {name}, "), line)
                self.assertNotIn(REAL_OPENAI, err)
                self.assertEqual(result.get("started", []), [], "neither proxy started")
        self.p.config.write_text(config.replace(base, f"{base}, openai.com.example.net{needs}"))
        result, err = self.drive(seam=False, brief="Egress: models.example.net\nObjective: change file.txt\n",
                                 tamper={"launch": True, "decided": ["models.example.net"]})
        self.assertNotIn("exit", result, err)
        self.assertEqual(result["started"], ["key_proxy.py", "egress_proxy.py"], "no overlap: both proxies")

    def test_the_key_proxy_starts_only_after_its_address_is_checked(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        result, err = self.drive(seam=False, tamper={"launch": True})
        self.assertNotIn("exit", result, err)
        self.assertEqual(result["started"], ["key_proxy.py", "egress_proxy.py"], "the key proxy first, then :3128")
        argv = result["launch"][0]
        variables = {argv[i + 1]: argv[i + 2] for i in range(len(argv) - 2) if argv[i] == "--setenv"}
        self.assertEqual(variables["ANTHROPIC_BASE_URL"], "http://127.0.0.1:8080/anthropic")
        self.assertIn(("ANTHROPIC_BASE_URL", "http://127.0.0.1:8080/anthropic"), stdin_lines(result["stdin"][0]))
        self.assertIn("--relay /run/wouf/key.sock --bind 127.0.0.1 --port 8080", argv[argv.index("-c") + 1])
        self.assertTrue((self.stage / "ctl" / "key_proxy.py").is_file(), "its program beside the egress proxy's")
        self.assertNotIn(REAL_ANTHROPIC, json.dumps(result["launch"]))
        result, _ = self.ended("the key proxy's address", REAL_ANTHROPIC, seam=False,
                               tamper={"bwrap": {"KEY_ADDRESS": f"127.0.0.1:{REAL_ANTHROPIC}"}, "launch": True})
        self.assertEqual(result["started"], [], "a refused address: no key proxy started")


class KeyProxyFollowUpTest(EndCheckCase):
    """Follow-ups to step 4 (T-27): the end check where systemd-run doubles each $, a key cut by the end of a proxy
    log, a wrapped command without its script, and an error ending the proxies in the supervisor's failure path."""

    def test_a_protected_value_with_a_dollar_is_found_where_systemd_run_doubles_it(self) -> None:
        # Without --expand-environment, limit_argv writes each $ as $$: the value is no longer verbatim in that argv.
        value = "dummy-dollar-$value-3907"
        self.p.store_secret("ANTHROPIC_API_KEY", value)
        calls = {"scope_usable": True, "scope_no_expand_supported": False}
        tamper = {"bwrap": {"KEY_RELAY": f"echo '{value}' >/dev/null\n"}, "calls": calls, "launch": True}
        result, line = self.ended("the bot's argv", value, seam=False, tamper=tamper)
        self.assertIn("ANTHROPIC_API_KEY", line)
        self.assertNotIn(value.replace("$", "$$"), json.dumps(result))
        self.assertEqual(result["started"], [], "no proxy started")

    def test_a_key_across_the_cut_of_a_proxy_log_leaves_no_fragment_in_the_error(self) -> None:
        bwrap = importlib.import_module("teamlib.bwrap")
        key = "dummy-straddle-value-8841"
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "key-proxy.log"
            raw.write_text("key-proxy: starting\n" + "." * 100 + key + "." * 290 + "\n")  # 10 of it in the last 300
            with mock.patch.object(bwrap, "KEY_PROXY", [{"keys": {"ANTHROPIC_API_KEY": key}}]), \
                    mock.patch.object(bwrap, "proxy_down"):
                message = refused(bwrap.proxy_failed, {}, raw, "key proxy")
        self.assertIn("the key proxy did not start", message)
        fragments = [key[i:i + 4] for i in range(len(key) - 3)]
        self.assertEqual([part for part in fragments if part in message], [], "no 4 characters of the key")

    def test_a_wrapped_command_without_its_script_refuses_the_run(self) -> None:
        bwrap = importlib.import_module("teamlib.bwrap")
        spec = {"key_proxy": {"runner": "claude"}, "runner": "claude"}
        line = refused(bwrap.wrapped, spec, ["bwrap", "--setenv", "PATH", "/usr/bin", "--", "true"], {})
        self.assertIn("team: key proxy: claude ", line)
        self.assertIn("-- sh -c", line)
        self.assertTrue(line.strip().endswith(TAIL), line)

    def test_an_error_ending_the_proxies_is_said_masked_and_the_failed_run_still_cleaned_up(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        tamper = {"secrets": {"GITHUB_TOKEN": REAL_ANTHROPIC}, "down": f"the proxies did not end near {REAL_ANTHROPIC}"}
        result, err = self.drive(mode="supervise", tamper=tamper)
        self.assertEqual(result.get("exit"), 2, err)
        self.assertIn("the proxies did not end near", err)
        self.assertNotIn(REAL_ANTHROPIC, err)
        state = json.loads((self.stage / "result.json").read_text())
        self.assertEqual(state["state"], "failed", "result.json says failed")
        self.assertIn("key proxy: claude has the stored value of ANTHROPIC_API_KEY", state["error"])
        self.assertNotIn(REAL_ANTHROPIC, json.dumps(state))
        self.assertFalse((self.stage / "run.lock").exists(), "the lock is released")
        lead = [json.loads(line) for path in self.p.root.rglob("lead.jsonl") for line in path.read_text().splitlines()]
        self.assertTrue([entry for entry in lead if "the run stopped early" in json.dumps(entry)], lead)


    def test_a_report_of_the_proxies_end_that_cannot_be_written_still_lets_the_clean_up_run(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        tamper = {"secrets": {"GITHUB_TOKEN": REAL_ANTHROPIC}, "down": "the proxies did not end", "full": True}
        result, err = self.drive(mode="supervise", tamper=tamper)
        self.assertEqual(result.get("exit"), 2, err)
        state = json.loads((self.stage / "result.json").read_text())
        self.assertEqual(state["state"], "failed", "result.json says failed, not running")
        self.assertIn("key proxy: claude has the stored value of ANTHROPIC_API_KEY", state["error"])
        self.assertFalse((self.stage / "run.lock").exists(), "the lock is released")
        lead = [json.loads(line) for path in self.p.root.rglob("lead.jsonl") for line in path.read_text().splitlines()]
        self.assertTrue([entry for entry in lead if "the run stopped early" in json.dumps(entry)], lead)

class CodexRoundFiveTest(EndCheckCase):
    """The four cases of Codex round T-23r5: each refused, the value nowhere the bot reads."""

    def test_a_routed_key_holding_a_splitlines_mark_is_refused_before_staging(self) -> None:
        for mark in (" ", "\n", "\r", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", " "):
            with self.subTest(mark=repr(mark)):
                self.p.store_secret("ANTHROPIC_API_KEY", f"dummy-line{mark}mark-3301")
                line = self.refusal("claude ", "ANTHROPIC_API_KEY", "line break")
                self.assertNotIn("dummy-line", line)

    def test_a_connector_value_holding_a_splitlines_mark_is_refused_before_staging(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        self.p.store_secret("GITHUB_TOKEN", "dummy-connector value")
        decl = self.p.bot_file("worker")
        decl.write_text(re.sub(r"(?m)^connectors: .*$", "connectors: github", decl.read_text()))
        self.assertNotIn("dummy-connector", self.refusal("claude ", "GITHUB_TOKEN", "line break"))

    def test_a_routed_key_equal_to_a_connector_secrets_name_is_refused(self) -> None:
        self.p.store_secret("ANTHROPIC_API_KEY", "GITHUB_TOKEN")
        self.store("GITHUB_TOKEN")
        decl = self.p.bot_file("worker")
        decl.write_text(re.sub(r"(?m)^connectors: .*$", "connectors: github", decl.read_text()))
        result, _ = self.ended("environment", "GITHUB_TOKEN", mode="supervise")
        self.nowhere("GITHUB_TOKEN", result)

    def test_a_routed_key_inside_the_key_proxy_file_name_is_refused(self) -> None:
        self.store("ANTHROPIC_API_KEY")
        (self.p.root / "tools" / f"{REAL_ANTHROPIC}.py").write_text("print('the key proxy')\n")
        self.p.set("key_proxy = tools/key_proxy.py", f"key_proxy = tools/{REAL_ANTHROPIC}.py")
        line = self.refusal("claude ", "ANTHROPIC_API_KEY", "[egress] key_proxy")
        self.assertNotIn(REAL_ANTHROPIC, line)

    def test_a_route_whose_dummy_is_a_connector_secrets_name_is_refused_before_staging(self) -> None:
        auth = "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY"
        self.p.set(auth, auth + "\nkey_route = prefix=/anthropic host=api.anthropic.com header=x-api-key "
                   "key=ANTHROPIC_API_KEY dummy=GITHUB_TOKEN base_url=ANTHROPIC_BASE_URL paths=/v1/messages")
        self.store("ANTHROPIC_API_KEY", "GITHUB_TOKEN")
        decl = self.p.bot_file("worker")
        decl.write_text(re.sub(r"(?m)^connectors: .*$", "connectors: github", decl.read_text()))
        self.refusal("claude ", "dummy", "GITHUB_TOKEN", "connector")


class ReviewFollowUpTest(EndCheckCase):
    """Items 3d to 3f of the external review of 2026-12-17 (T-40)."""

    def test_a_link_or_a_fifo_where_lstat_saw_a_regular_file_is_unreadable_without_a_hang(self) -> None:
        # held looks with lstat, held_bytes opens by name: by then a link or a FIFO may stand there.
        kr = keyroute()
        with tempfile.TemporaryDirectory() as tmp:
            target, link, fifo = Path(tmp) / "target.txt", Path(tmp) / "link.txt", Path(tmp) / "fifo.txt"
            target.write_text("text\n")
            link.symlink_to(target)
            os.mkfifo(fifo)
            regular, real = os.stat(target), os.lstat
            looked = lambda p, *a, **k: regular if Path(p) in (link, fifo) else real(p, *a, **k)  # noqa: E731
            for path in (link, fifo):
                with self.subTest(path=path.name):
                    answer: list = []
                    reader = threading.Thread(target=lambda: answer.append(
                        kr.held(path, path.name, {"ANTHROPIC_API_KEY": REAL_ANTHROPIC})), daemon=True)
                    with mock.patch.object(kr.os, "lstat", side_effect=looked):
                        reader.start()
                        reader.join(10)
                    hung = reader.is_alive()
                    if hung:  # a reader stuck in open(): a writer lets it go
                        os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
                    self.assertFalse(hung, "held hangs on a FIFO")
                    self.assertEqual(answer, [kr.UNREADABLE])

    def test_a_withheld_auth_value_other_than_the_routed_key_is_caught_by_the_end_check(self) -> None:
        spare = "dummy-spare-model-value-6062"
        auth = "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY"
        self.p.set(auth, auth + " SPARE_MODEL_KEY")
        self.store("ANTHROPIC_API_KEY")
        self.p.store_secret("SPARE_MODEL_KEY", spare)
        for place, tamper in (("environment", {"secrets": {"GITHUB_TOKEN": f"x-{spare}-y"}}),
                              ("argv", {"argv": [f"--flag={spare}"]}),
                              ("in/extra.txt", {"files": {"in/extra.txt": f"text {spare} text\n"}})):
            with self.subTest(place=place):
                _, line = self.ended(place, spare, tamper=tamper)
                self.assertIn("has the stored value of SPARE_MODEL_KEY in ", line)

    def gateway(self, base: str) -> str:
        """A config route for claude whose base_url is base; the line, to take out again."""
        line = ("\nkey_route = prefix=/gateway host=api.anthropic.com header=x-api-key key=ANTHROPIC_API_KEY "
                f"dummy=ANTHROPIC_AUTH_TOKEN base_url={base} paths=/v1/messages")
        auth = "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY"
        self.p.set(auth, auth + line)
        return line

    def test_a_route_whose_base_url_takes_its_dummy_its_key_or_a_connectors_secret_is_refused(self) -> None:
        self.store("ANTHROPIC_API_KEY", "GITHUB_TOKEN")
        decl = self.p.bot_file("worker")
        decl.write_text(re.sub(r"(?m)^connectors: .*$", "connectors: github", decl.read_text()))
        for base, field in (("ANTHROPIC_AUTH_TOKEN", "its dummy"), ("ANTHROPIC_API_KEY", "its key"),
                            ("GITHUB_TOKEN", "a connector's secret")):
            with self.subTest(base=base):
                line = self.gateway(base)
                try:
                    self.refusal("claude ", f"base_url {base} ", field)
                finally:
                    self.p.set(line, "")

    def test_a_route_whose_base_url_takes_no_other_name_is_unchanged(self) -> None:
        self.store("ANTHROPIC_API_KEY", "GITHUB_TOKEN")
        decl = self.p.bot_file("worker")
        decl.write_text(re.sub(r"(?m)^connectors: .*$", "connectors: github", decl.read_text()))
        self.gateway("GATEWAY_BASE_URL")
        spec, lines, _ = self.ran()
        env = dict(lines)
        self.assertEqual([name for name, _ in lines],
                         ["GITHUB_TOKEN", "ANTHROPIC_AUTH_TOKEN", "GATEWAY_BASE_URL", "WOUF_MASK"])
        self.assertEqual(env["GITHUB_TOKEN"], CONNECTOR)
        self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], f"wouf-dummy-{spec['nonce']}")
        self.assertEqual(env["GATEWAY_BASE_URL"], "http://127.0.0.1:8080/gateway")


if __name__ == "__main__":
    unittest.main()
