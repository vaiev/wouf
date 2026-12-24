"""A key route to a model gateway on the team's own network (T-71): `[runner.X] key_route host=` takes one host:port
pair that `[egress] private` names too, and nothing else private. For such a route team passes the pair to the key
proxy alone (`--private`), never to the egress proxy, so the bot reaches the gateway through the key proxy only and
holds no token for it; `[egress] key_ca` adds one CA for the gateway's certificate (`--ca-file`). The key proxy dials
a literal pair as it is, a host alias only where it resolves to private addresses, over TLS checked against the
route's host, and never through `[egress] parent`.

Every address is built from integers (tests/test_pack.py scans every file for literals); every value is a dummy."""

from __future__ import annotations

import configparser
import contextlib
import io
import json
import os
import re
import socket
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
import test_key_proxy as kpt  # noqa: E402  (a module: its test classes are not collected here)
from test_key_routes import CLAUDE_ROUTE, REAL_ANTHROPIC, TAIL, EndCheckCase, ini_of, refused  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents" / "bin"))
sys.path.insert(0, str(ROOT / ".agents" / "tools"))
from teamlib import flow, keyroute  # noqa: E402
import key_proxy as kp  # noqa: E402


def v4(*parts: int) -> str:
    return ".".join(map(str, parts))


GATEWAY = f"{v4(10, 20, 30, 40)}:8443"  # the team's model gateway
OTHER = f"{v4(192, 168, 7, 9)}:11434"  # another private pair of [egress] private, the egress proxy's
LOOP = kpt.LOOPBACK
ALIAS = "host.docker.internal"


def setUpModule() -> None:
    isolate_wouf_env()


def route_line(host: str, prefix: str = "/gateway") -> str:
    return (f"key_route = prefix={prefix} host={host} header=x-api-key key=ANTHROPIC_API_KEY dummy=ANTHROPIC_API_KEY "
            "base_url=ANTHROPIC_BASE_URL paths=/v1/messages\n")


def config(host: str, private: str = "") -> configparser.ConfigParser:
    return ini_of("[runner.claude]\ncommand = claude -p {prompt}\nauth = ANTHROPIC_API_KEY\n" + route_line(host)
                  + (f"\n[egress]\nprivate = {private}\n" if private else ""))


class RouteRuleTest(unittest.TestCase):
    """keyroute.route_host through key_route: config only, no run."""

    def test_a_route_takes_one_pair_that_egress_private_names_too(self) -> None:
        cases = [(GATEWAY, f"{OTHER} {GATEWAY}", GATEWAY), ("[FD00::5]:8443", "[fd00::5]:8443", "[fd00::5]:8443"),
                 (f"{ALIAS}:8443", f"{ALIAS}:8443", f"{ALIAS}:8443"),
                 (f"HOST.Docker.Internal.:8443", f"{ALIAS}:8443", f"{ALIAS}:8443"),
                 (f"{v4(172, 16, 0, 9)}:443", f"{v4(172, 16, 0, 9)}:443", f"{v4(172, 16, 0, 9)}:443")]
        for host, private, canonical in cases:
            with self.subTest(host=host):
                route = keyroute.key_route(config(host, private), "claude")
                self.assertEqual(route, {**CLAUDE_ROUTE, "prefix": "/gateway", "host": canonical})

    def test_a_pair_not_in_egress_private_is_refused_with_the_line_to_add(self) -> None:
        for private, line in (("", f"private = {GATEWAY}"), (OTHER, f"private = {OTHER} {GATEWAY}")):
            with self.subTest(private=private):
                message = refused(keyroute.key_route, config(GATEWAY, private), "claude")
                self.assertIn("[runner.claude] key_route", message)
                self.assertIn("[egress] private", message)
                self.assertIn(line, message)
                self.assertTrue(message.rstrip().endswith(TAIL), message)
        # The same pair on another port is another pair.
        message = refused(keyroute.key_route, config(f"{v4(10, 20, 30, 40)}:9443", GATEWAY), "claude")
        self.assertIn(f"private = {GATEWAY} {v4(10, 20, 30, 40)}:9443", message)

    def test_any_other_private_name_or_address_is_refused_with_the_reason_and_the_line_to_add(self) -> None:
        for host in (v4(10, 20, 30, 40), "[fd00::5]", "localhost", "localhost:8443", "gateway.corp",
                     "gateway.corp:8443", "models.internal:443", ALIAS, f"{v4(169, 254, 169, 254)}:80",
                     f"{v4(100, 64, 0, 1)}:8443", "[::ffff:a14:1e28]:8443", "[fe80::1]:8443"):
            with self.subTest(host=host):
                message = refused(keyroute.key_route, config(host, GATEWAY), "claude")
                self.assertIn("[runner.claude] key_route", message)
                self.assertIn("private", message)
                self.assertIn("host=ADDRESS:PORT", message)
                self.assertIn("private = ADDRESS:PORT", message)
                self.assertTrue(message.rstrip().endswith(TAIL), message)

    def test_every_other_rule_of_the_route_host_stands(self) -> None:
        for host in (f"{GATEWAY},{OTHER}", f"https://{GATEWAY}", f"{GATEWAY}/v1", "*.example.com",
                     ".example.com", "api.example.com:443", f"{kpt.PUBLIC_V4}:443", kpt.PUBLIC_V4,
                     f"{v4(10, 20, 30, 40)}:0", f"{v4(10, 20, 30, 40)}:65536", f"{v4(10, 20, 30, 40)}:08443",
                     "api.example.com,api.example.net"):
            with self.subTest(host=host):
                message = refused(keyroute.key_route, config(host, f"{GATEWAY} {OTHER}"), "claude")
                self.assertIn("[runner.claude] key_route", message)
        self.assertEqual(keyroute.key_route(config("API.Example.com.", GATEWAY), "claude")["host"], "api.example.com")

    def test_the_pair_rule_is_the_rule_of_egress_private(self) -> None:
        table = (GATEWAY, OTHER, "[::1]:1", "[FD00::5]:8443", f"{ALIAS}:1", "HOST.CONTAINERS.INTERNAL.:65535",
                 f"{LOOP}:11434", f"{LOOP}:0", f"{LOOP}:65536", f"{LOOP}:011", "localhost:1", "*:1",
                 f"{kpt.PUBLIC_V4}:443", "[::ffff:7f00:1]:443", f"{v4(169, 254, 169, 254)}:80", f"http://{LOOP}:1",
                 f"{LOOP}:1-2", "[fd00::5]", f"{ALIAS}", f"{v4(172, 32, 0, 1)}:1", "fd00::5:1", f"[{LOOP}]:1")
        for raw in table:
            with self.subTest(pair=raw):
                try:
                    with contextlib.redirect_stderr(io.StringIO()):
                        expected = flow.egress_pair(raw, "test")
                except SystemExit:
                    expected = None
                self.assertEqual(keyroute.private_pair(raw), expected)

    def test_a_scoped_or_masked_pair_is_no_private_pair(self) -> None:
        # A zone index (%eth0) names an interface, not one address, and *** is the mask: the record would count
        # such a route as private where it cannot say which host it was. Refused as a route, never read as a pair.
        for raw in ("[::1%***]:443", "[::1%eth0]:443", "[fd00::5%1]:8443", "[FD00::5%25eth0]:8443",
                    f"{ALIAS}:***", "[::***]:443", f"{v4(10, 20, 30, 40)}:8443***"):
            with self.subTest(pair=raw):
                self.assertIsNone(keyroute.private_pair(raw))
                message = refused(keyroute.key_route, config(raw, f"{GATEWAY} [::1]:443"), "claude")
                self.assertIn("[runner.claude] key_route", message)
                self.assertTrue(message.rstrip().endswith(TAIL), message)

    def test_a_built_in_route_is_public_and_a_runner_without_a_route_line_keeps_it(self) -> None:
        ini = ini_of("[runner.claude]\ncommand = claude -p {prompt}\nauth = ANTHROPIC_API_KEY\n"
                     f"\n[egress]\nprivate = {GATEWAY}\n")
        self.assertEqual(keyroute.key_route(ini, "claude"), CLAUDE_ROUTE)


class PrivateRouteCase(EndCheckCase):
    """A claude runner routed to GATEWAY, written in [egress] private beside OTHER; the proxy starts only record
    their program and their sandbox's argv (DRIVER's "launch"): no bubblewrap is needed."""

    def setUp(self) -> None:
        super().setUp()
        self.p.config.write_text(self.p.config.read_text().replace(
            "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n",
            "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n" + route_line(GATEWAY), 1))
        self.egress(f"private = {OTHER} {GATEWAY}\n")
        self.store("ANTHROPIC_API_KEY")

    def egress(self, lines: str) -> None:
        with self.p.config.open("a") as handle:  # [egress] is the config's last section
            handle.write(lines)

    def launched(self, **more) -> tuple[dict, dict]:
        """(the run's result, the argv of each proxy sandbox by its program) of a run that went through."""
        result, err = self.drive(seam=False, tamper={"launch": True, **more})
        self.assertNotIn("exit", result, err)
        self.assertEqual(result["started"], ["key_proxy.py", "egress_proxy.py"])
        return result, result["argvs"]

    @staticmethod
    def after(argv: list, option: str) -> list:
        """The values of each `option VALUE` in a proxy's own arguments (after its program)."""
        args = argv[argv.index("-c") + 3:]
        return [args[i + 1] for i in range(len(args) - 1) if args[i] == option]


class StartArgumentsTest(PrivateRouteCase):
    def test_team_passes_the_pair_to_the_key_proxy_alone(self) -> None:
        result, argvs = self.launched()
        key, egress = argvs["key_proxy.py"], argvs["egress_proxy.py"]
        self.assertEqual(self.after(key, "--private"), [GATEWAY])
        self.assertEqual(self.after(key, "--route"), [f"/gateway={GATEWAY},x-api-key,ANTHROPIC_API_KEY,/v1/messages"])
        self.assertEqual(self.after(egress, "--private"), [OTHER], "the egress proxy keeps the other pair only")
        self.assertNotIn(GATEWAY, " ".join(egress))
        spec = json.loads((self.stage / "run.json").read_text())
        self.assertEqual(spec["egress"]["private"], [OTHER])
        self.assertEqual(spec["bwrap_egress"]["private"], [OTHER])
        self.assertEqual(spec["key_proxy"]["route"]["host"], GATEWAY)
        self.assertNotIn(REAL_ANTHROPIC, json.dumps(argvs))
        lines = dict(line.split("=", 1) for line in result["stdin"][0].split("\n\n", 1)[0].split("\n") if line)
        self.assertEqual(lines["ANTHROPIC_BASE_URL"], "http://127.0.0.1:8080/gateway", "the bot reaches the key proxy")
        self.assertTrue(lines["ANTHROPIC_API_KEY"].startswith("wouf-dummy-"), "and holds the dummy only")

    def test_the_run_start_says_the_pair_is_reached_through_the_key_proxy_alone(self) -> None:
        result, err = self.drive(seam=False, tamper={"launch": True})
        self.assertNotIn("exit", result, err)
        line = next(line for line in err.splitlines() if "private host:port of this run" in line)
        through, _, rest = line.partition("; the proxy lets exactly these through")
        self.assertTrue(through.endswith(f": {OTHER}"), line)
        self.assertIn(f"{GATEWAY} is reached through the key proxy alone (this run's key route)", rest)

    def test_a_route_pair_that_is_the_only_private_pair_is_said_as_the_key_proxys_alone(self) -> None:
        # T-81: "none; the proxy lets exactly these through" read as if the gateway were closed.
        line = keyroute.private_said(config(GATEWAY, GATEWAY), "claude", [GATEWAY], True)
        self.assertEqual(line, f"team: egress: private host:port of this run (claude): the egress proxy lets no "
                               f"private address through ([egress] private); {GATEWAY} is reached through the key "
                               f"proxy alone (this run's key route)")
        self.assertNotIn("none", line)
        self.assertNotIn("exactly these", line)

    def test_a_public_route_passes_no_pair_to_the_key_proxy(self) -> None:
        self.p.config.write_text(self.p.config.read_text().replace(route_line(GATEWAY), ""))
        _, argvs = self.launched()
        self.assertEqual(self.after(argvs["key_proxy.py"], "--private"), [])
        self.assertEqual(self.after(argvs["egress_proxy.py"], "--private"), [OTHER, GATEWAY])

    def test_with_a_parent_the_key_proxy_gets_both_and_dials_the_pair_directly(self) -> None:
        self.egress("parent = proxy.example.com:3128\n")
        _, argvs = self.launched()
        key = argvs["key_proxy.py"]
        self.assertEqual(self.after(key, "--parent"), ["proxy.example.com:3128"])
        self.assertEqual(self.after(key, "--private"), [GATEWAY])


class AliasClosedTest(PrivateRouteCase):
    """A route to a host alias pair: the alias is the runner's model host, so the :3128 list may not reach it by
    its bare name, exact or by a .suffix (keyroute.model_host_closed); its port never hides it."""

    def test_the_runners_hosts_name_the_alias_without_its_port(self) -> None:
        ini = config(f"{ALIAS}:8443", f"{ALIAS}:8443")
        hosts = keyroute.runner_hosts(ini, "claude", keyroute.key_route(ini, "claude"))
        self.assertIn(ALIAS, hosts)
        self.assertFalse([h for h in hosts if ":" in h], hosts)
        self.assertEqual(keyroute.runner_hosts(config(GATEWAY, GATEWAY), "claude",
                                               keyroute.key_route(config(GATEWAY, GATEWAY), "claude"))[0],
                         v4(10, 20, 30, 40))

    def test_an_alias_route_on_the_3128_list_refuses_the_run_before_either_proxy(self) -> None:
        pair = f"{ALIAS}:443"
        text = self.p.config.read_text().replace(route_line(GATEWAY), route_line(pair))
        text = text.replace(f"private = {OTHER} {GATEWAY}\n", f"private = {OTHER} {pair}\n")
        for entry in (ALIAS, f".{ALIAS}", ".docker.internal", "docker.internal"):
            with self.subTest(entry=entry):
                self.p.config.write_text(text.replace("allow = pypi.org, .pythonhosted.org",
                                                      f"allow = pypi.org, .pythonhosted.org, {entry}"))
                result, err = self.drive(seam=False, tamper={"launch": True})
                self.assertEqual(result.get("exit"), 2, err)
                line = err.strip().splitlines()[-1]
                self.assertIn(ALIAS, line)
                self.assertIn(":3128", line)
                self.assertEqual(result.get("started", []), [], "neither proxy started")
        self.p.config.write_text(text)
        result, err = self.drive(seam=False, tamper={"launch": True})
        self.assertNotIn("exit", result, err)


class KeyCaTest(PrivateRouteCase):
    PEM = "-----BEGIN CERTIFICATE-----\nMIIBdummy\n-----END CERTIFICATE-----\n"

    def test_key_ca_reaches_the_key_proxy_as_its_one_added_ca(self) -> None:
        (self.p.root / "tools" / "gateway-ca.pem").write_text(self.PEM)
        self.egress("key_ca = tools/gateway-ca.pem\n")
        result, argvs = self.launched()
        key = argvs["key_proxy.py"]
        self.assertEqual(self.after(key, "--ca-file"), ["/run/wouf/key-ca.pem"])
        staged = os.path.join(result["spec"]["stage"], "ctl", "key-ca.pem")
        self.assertEqual(Path(staged).read_text(), self.PEM, "read once, into ctl/")
        at = key.index(staged)
        self.assertEqual(key[at - 1:at + 2], ["--ro-bind", staged, "/run/wouf/key-ca.pem"], "read-only in its sandbox")
        self.assertEqual(self.after(argvs["egress_proxy.py"], "--ca-file"), [])

    def test_without_key_ca_the_key_proxy_has_the_systems_cas_only(self) -> None:
        _, argvs = self.launched()
        self.assertEqual(self.after(argvs["key_proxy.py"], "--ca-file"), [])
        self.assertFalse((self.stage / "ctl" / "key-ca.pem").exists())

    def test_a_key_ca_that_is_no_regular_file_below_the_project_is_refused_before_staging(self) -> None:
        outside = Path(self.p.tmp.name) / "outside-ca.pem"
        outside.write_text(self.PEM)
        (self.p.root / "tools" / "linked-ca.pem").symlink_to(outside)
        (self.p.root / "tools" / "folder-ca.pem").mkdir()
        config = self.p.config.read_text()
        for name in ("tools/linked-ca.pem", "tools/../tools/linked-ca.pem", str(outside), "../outside-ca.pem",
                     "tools/missing.pem", "tools/folder-ca.pem"):
            with self.subTest(name=name):
                self.p.config.write_text(config + f"key_ca = {name}\n")
                line = self.refusal("[egress] key_ca")
                self.assertIn("no link or .. is followed", line)

    def test_a_key_ca_where_a_bot_writes_is_refused_before_staging(self) -> None:
        """A bot's box, its stage (inbox, outbox, out) and the logs its receipts are merged into: a file there is a
        regular file below the project, but a bot could have written it, so it never becomes the gateway's CA."""
        config = self.p.config.read_text()
        team = self.p.root / ".agents" / "team"
        for name in (".agents/team/env/review/box/home/gateway.pem", ".agents/team/env/worker/box/work/ca.pem",
                     ".agents/team/env/worker/tasks/T-9/outbox/out/ca.pem",
                     ".agents/team/env/worker/tasks/T-9/out/ca.pem", ".agents/team/logs/ca.pem",
                     str(team / "env" / "review" / "box" / "home" / "gateway.pem")):
            with self.subTest(name=name):
                path = self.p.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(self.PEM)
                self.p.config.write_text(config + f"key_ca = {name}\n")
                line = self.refusal("[egress] key_ca")
                self.assertIn("a bot can write", line)
                self.assertIn("the logs its records go to", line)  # the wording of attest_cli's WordingTest
                self.assertNotIn("receipt", line)

    def test_a_key_ca_for_a_public_route_is_not_used(self) -> None:
        (self.p.root / "tools" / "gateway-ca.pem").write_text(self.PEM)
        self.egress("key_ca = tools/gateway-ca.pem\n")
        self.p.config.write_text(self.p.config.read_text().replace(route_line(GATEWAY), ""))
        _, argvs = self.launched()
        self.assertEqual(self.after(argvs["key_proxy.py"], "--ca-file"), [])


@unittest.skipUnless(kpt.OPENSSL, kpt.NO_OPENSSL)
class PrivatePairDialTest(unittest.TestCase):
    """The key proxy's rule for a private pair, as team now starts it: a literal is dialled as it is, a host alias
    must resolve to private addresses only, the TLS certificate is checked against the route's host, and a parent
    never carries the pair."""

    @classmethod
    def setUpClass(cls) -> None:
        kpt.certs()
        if not (Path(kpt.WORK["dir"]) / "alias-a.pem").exists():
            kpt.make_leaf("a", "alias-a", ALIAS)  # a leaf for the alias (and 127.0.0.1)

    def start(self, route: str, private: str, leaf: str | None = "leaf-a", ca: str | None = "a", table=None,
              parent=None):
        self.up = kpt.Upstream(os.path.join(kpt.WORK["dir"], leaf) if leaf else None)  # None: no TLS at all
        self.addCleanup(self.up.close)
        self.sink, self.dialed = kpt.Sink(), []
        self.resolver = kpt.FakeResolver(table or {})

        def connect(family, sockaddr, timeout):
            self.dialed.append(tuple(sockaddr[:2]))
            return socket.create_connection((LOOP, self.up.port), timeout=timeout)

        context = kp.tls_context(os.path.join(kpt.WORK["dir"], f"{ca}.pem") if ca else None)
        self.proxy = kp.KeyProxy([kp.parse_route(route)], dict(kpt.KEYS), context, private=kp.Private([private]),
                                 log=self.sink, resolve=self.resolver, connect=connect, idle_timeout=5.0,
                                 connect_timeout=2.0, upstream_timeout=10.0, max_conns=8, parent=parent)
        self.proxy.bind(LOOP, 0)
        threading.Thread(target=self.proxy.serve_forever, daemon=True).start()
        self.addCleanup(self.proxy.close)

    def post(self, target: str = "/gateway/v1/messages") -> int:
        with socket.create_connection((LOOP, self.proxy.port), timeout=10) as sock:
            sock.sendall(kpt.request("POST", target, [("x-api-key", kpt.DUMMY)], b"{}"))
            return kpt.status_of(kpt.read_all(sock))

    def logged(self, reason: str) -> None:
        kpt.wait_until(lambda: f"reason={reason}" in self.sink.text(), 3)
        self.assertRegex(self.sink.text(), rf"route=/gateway path=/v1/messages method=POST status=\d+ reason={reason}")

    def test_a_literal_pair_is_dialled_as_it_is_with_the_gateways_token_in_place_of_the_dummy(self) -> None:
        self.start(f"/gateway={LOOP}:8443,x-api-key,ANTHROPIC_API_KEY,/v1/messages", f"{LOOP}:8443")
        self.assertEqual(self.post(), 200)
        self.assertEqual(self.dialed, [(LOOP, 8443)])
        self.assertEqual(self.resolver.calls, [], "a literal is not looked up")
        self.assertEqual(kpt.sent_key(self.up), kpt.KEYS["ANTHROPIC_API_KEY"].encode())

    def test_the_certificate_is_checked_against_the_routes_host(self) -> None:
        # other-a names other.model.test and 127.0.0.1: an alias route to it fails, a literal one passes.
        self.start(f"/gateway={ALIAS}:8443,x-api-key,ANTHROPIC_API_KEY,/v1/messages", f"{ALIAS}:8443",
                   leaf="other-a", table={ALIAS: [LOOP]})
        self.assertEqual(self.post(), 502)
        self.logged("tls")
        self.assertEqual(self.up.requests, [], "no request before the certificate passed")

    def test_a_certificate_of_a_ca_the_proxy_was_not_given_is_refused(self) -> None:
        self.start(f"/gateway={LOOP}:8443,x-api-key,ANTHROPIC_API_KEY,/v1/messages", f"{LOOP}:8443", leaf="leaf-b")
        self.assertEqual(self.post(), 502)
        self.logged("tls")
        self.assertEqual(self.up.requests, [])

    def test_an_alias_is_dialled_only_where_it_resolves_to_private_addresses(self) -> None:
        route = f"/gateway={ALIAS}:8443,x-api-key,ANTHROPIC_API_KEY,/v1/messages"
        self.start(route, f"{ALIAS}:8443", leaf="alias-a", table={ALIAS: [LOOP]})
        self.assertEqual(self.post(), 200)
        self.assertEqual((self.dialed, self.up.sni), ([(LOOP, 8443)], [ALIAS]))
        for answers in ([kpt.PUBLIC_V4], [LOOP, kpt.PUBLIC_V4]):
            with self.subTest(answers=answers):
                self.start(route, f"{ALIAS}:8443", leaf="alias-a", table={ALIAS: answers})
                self.assertEqual(self.post(), 403)
                self.logged("private-alias-not-private")
                self.assertEqual((self.dialed, self.up.connections), ([], 0), "a route never becomes an exit")

    def test_a_gateway_without_tls_is_refused(self) -> None:
        self.start(f"/gateway={LOOP}:8443,x-api-key,ANTHROPIC_API_KEY,/v1/messages", f"{LOOP}:8443", leaf=None)
        self.assertEqual(self.post(), 502)
        self.logged("tls")
        self.assertEqual(self.dialed, [(LOOP, 8443)])
        self.assertEqual(self.up.requests, [], "no request, so no token, without TLS")

    def test_a_parent_never_carries_the_pair(self) -> None:
        self.start(f"/gateway={LOOP}:8443,x-api-key,ANTHROPIC_API_KEY,/v1/messages", f"{LOOP}:8443",
                   parent=("proxy.example.com", 3128))
        self.assertEqual(self.post(), 200)
        self.assertEqual(self.dialed, [(LOOP, 8443)], "the pair, directly; never the parent")
        self.assertEqual(self.resolver.calls, [])

    def test_the_options_say_team_passes_them(self) -> None:
        text = kp.parse_args.__code__.co_consts
        self.assertFalse([c for c in text if isinstance(c, str) and "test seam" in c])
        self.assertNotIn("test seam", kp.Private.__doc__)
        self.assertNotRegex(kp.tls_context.__doc__, r"test seam")


if __name__ == "__main__":
    unittest.main()
