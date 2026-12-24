"""The ECH exception (T-70, the owner's decision of 2026-12-24): a human may name hosts in `[egress] ech` whose
ClientHello may carry an `encrypted_client_hello` extension, as long as its visible server name is the CONNECT name.
The proxy cannot tell a real ECH from a GREASE one (RFC 9849 sections 6.2 and 10.10.4), so the default stays a
refusal; for such a host the check shows only the visible name. Every socket stays on loopback."""

from __future__ import annotations

import configparser
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_egress_parent as parent_tests  # noqa: E402
import test_egress_run as run_tests  # noqa: E402
import test_egress_sni as sni  # noqa: E402
import test_flow_evidence as fe  # noqa: E402
from test_egress_proxy import HELLO, client_hello, ep  # noqa: E402
from test_egress_parent import HERE, PROXY, bwrap, engine, usage  # noqa: E402

NAME = "allowed.example"
WITH_ECH = sni.by_hand(sni.server_name(NAME.encode()), sni.ech())


def setUpModule() -> None:
    fe.setUpModule()


class EvidenceTest(unittest.TestCase):
    """ok-ech counts exactly as ok: a host missing from the record is the worst outcome."""

    setUp, summary, digest = fe.EgressSummaryTest.setUp, fe.EgressSummaryTest.summary, fe.EgressSummaryTest.digest

    def test_an_allowed_ok_ech_line_puts_its_host_into_hosts(self) -> None:
        found = self.summary([fe.proxy("api.example.com", "443", "allowed", "ok-ech"),
                              fe.proxy("pypi.org", "443", "allowed", "ok")])
        self.assertEqual(found["hosts"], ["api.example.com:443", "pypi.org:443"])
        self.assertEqual(found["log"], self.digest())
        self.assertEqual(found["refused"], 0)

    def test_an_unnamed_or_masked_ok_ech_line_makes_the_log_unknown(self) -> None:
        for host, port in (("***", "443"), ("***.wild.example", "443"), ("api.example.com", "-"), ("-", "-")):
            with self.subTest(host=host, port=port):
                found = self.summary([fe.proxy("pypi.org", "443", "allowed", "ok"),
                                      fe.proxy(host, port, "allowed", "ok-ech")])
                self.assertEqual((found["hosts"], found["log"]), (["pypi.org:443"], "unknown"))

    def test_a_refused_ech_line_is_counted_never_kept(self) -> None:
        found = self.summary([fe.proxy("api.example.com", "443", "refused", "ech")])
        self.assertEqual((found["hosts"], found["refused"], found["log"]), ([], 1, self.digest()))


class EchTunnelCase(sni.TunnelCase):
    """allowed.example is listed and in --ech; files.example is listed and not; pypi.org is in --ech and on the list
    as itself and as .pypi.org; unlisted.example is in --ech and on no list."""

    limits = dict(ech=frozenset({NAME, "pypi.org", "unlisted.example"}))

    def relayed(self, sock, hello: bytes, reason: str, host: str = NAME) -> None:
        self.assertEqual(self.echoed(sock, len(hello)), hello)
        sock.close()
        line = self.log_lines()[-1]
        self.assertRegex(line, rf"host={host} port=443 result=allowed reason={reason} "
                               rf"bytes_out={len(hello)} bytes_in={len(hello)}$")


class EchTunnelTest(EchTunnelCase):
    def test_ech_to_a_listed_ech_host_with_its_name_visible_is_relayed_and_logged_ok_ech(self) -> None:
        self.relayed(self.tunnel(WITH_ECH), WITH_ECH, "ok-ech")
        self.assertEqual(self.upstream.received, WITH_ECH)

    def test_the_same_host_without_the_extension_is_logged_ok(self) -> None:
        self.relayed(self.tunnel(HELLO), HELLO, "ok")

    def test_ech_split_over_records_and_a_byte_at_a_time(self) -> None:
        hello = sni.records(sni.message_of(WITH_ECH), (1, 3, 50))
        sock = self.tunnel(*(hello[i:i + 1] for i in range(len(hello))))
        self.relayed(sock, hello, "ok-ech")

    def test_ech_with_a_missing_or_other_visible_name_is_refused_as_without_it(self) -> None:
        for hello, reason in ((sni.by_hand(sni.ech()), "sni-missing"),
                              (sni.by_hand(sni.server_name(b"other.example"), sni.ech()), "sni-mismatch"),
                              (sni.by_hand(sni.ech(), sni.server_name(b"files.example")), "sni-mismatch")):
            with self.subTest(reason=reason):
                self.log_path.write_text("")
                self.refused(self.tunnel(hello), reason)

    def test_every_other_check_stays(self) -> None:
        for hello, reason in ((b"GET / HTTP/1.1\r\n\r\n", "not-tls"),
                              (sni.by_hand(sni.server_name(NAME.encode()), sni.ech(), sni.extension(0, b"")), "hello")):
            with self.subTest(reason=reason):
                self.log_path.write_text("")
                self.refused(self.tunnel(hello), reason)


class EchRefusedTest(EchTunnelCase):
    def test_ech_to_a_listed_host_not_in_ech_is_refused_ech(self) -> None:
        sock = self.tunnel(sni.by_hand(sni.server_name(b"files.example"), sni.ech()), target="files.example:443")
        sock.settimeout(5)
        self.assertEqual(sock.recv(64), b"")
        self.assertRegex(self.log_lines()[-1], r"host=files\.example port=443 result=refused reason=ech ")
        self.assertEqual(self.upstream.received, b"")

    def test_an_ech_host_on_a_suffix_entry_is_matched_by_its_exact_name_never_the_suffix(self) -> None:
        # pypi.org is in --ech; files.pypi.org passes the list by .pypi.org, and is not in --ech.
        sock = self.tunnel(sni.by_hand(sni.server_name(b"files.pypi.org"), sni.ech()), target="files.pypi.org:443")
        sock.settimeout(5)
        self.assertEqual(sock.recv(64), b"")
        self.assertRegex(self.log_lines()[-1], r"host=files\.pypi\.org port=443 result=refused reason=ech ")

    def test_an_ech_host_on_no_list_is_refused_not_allowed(self) -> None:
        self.assertEqual(self.connect_status("unlisted.example:443"), 403)
        self.assertRegex(self.log_lines()[-1], r"host=unlisted\.example port=443 result=refused reason=not-allowed ")
        self.assertEqual(self.connected, [])


class NoEchTest(sni.TunnelCase):
    def test_without_ech_hosts_the_extension_is_refused_as_before(self) -> None:
        self.refused(self.tunnel(WITH_ECH), "ech")


class EchParentTest(parent_tests.ParentCase):
    """With --parent the same check, before a byte of the bot enters the parent's tunnel."""

    def setUp(self) -> None:
        super().setUp()
        self.proxy.ech = frozenset({NAME})

    def line(self, count: int) -> str:
        """Line `count` of the log, once it is written (a line is written when its connection ends)."""
        deadline = time.time() + 5
        while time.time() < deadline:
            lines = self.log_path.read_text(encoding="utf-8").splitlines() if self.log_path.exists() else []
            if len(lines) >= count:
                return lines[count - 1]
            time.sleep(0.02)
        self.fail(f"no line {count} in the log")

    def test_ech_enters_the_tunnel_only_with_the_name_visible(self) -> None:
        for count, (hello, reason) in enumerate(((sni.by_hand(sni.ech()), "sni-missing"),
                                                 (sni.by_hand(sni.server_name(b"other.example"), sni.ech()),
                                                  "sni-mismatch")), 1):
            with self.subTest(reason=reason):
                sock, _ = self.connect_to()
                sock.sendall(hello)
                sock.settimeout(5)
                try:
                    self.assertEqual(sock.recv(64), b"")
                except ConnectionResetError:
                    pass
                self.assertRegex(self.line(count), rf"result=refused reason={reason} bytes_out=0 bytes_in=0$")
        self.assertEqual(self.parent.after, b"")
        sock, _ = self.connect_to()
        sock.sendall(WITH_ECH)
        sock.settimeout(5)
        got = b""
        while len(got) < len(WITH_ECH):
            data = sock.recv(4096)
            if not data:
                break
            got += data
        self.assertEqual((got, self.parent.after), (WITH_ECH, WITH_ECH))
        sock.close()
        self.assertRegex(self.line(3), r"host=allowed\.example port=443 result=allowed reason=ok-ech ")


class EchParseTest(unittest.TestCase):
    def test_the_check_with_and_without_the_exception(self) -> None:
        body = sni.message_of(WITH_ECH)[4:]
        self.assertEqual(ep.hello_verdict(body, NAME), "ech")
        self.assertEqual(ep.hello_verdict(body, NAME, ech=True), "ok-ech")
        self.assertEqual(ep.hello_verdict(sni.message_of(HELLO)[4:], NAME, ech=True), "ok")
        self.assertEqual(ep.hello_verdict(sni.message_of(client_hello(None))[4:], NAME, ech=True), "sni-missing")
        self.assertIsNone(ep.hello_refusal(body, NAME, ech=True))
        self.assertEqual(ep.hello_refusal(body, NAME), "ech")


class EchCommandLineTest(unittest.TestCase):
    def start(self, *ech: str) -> subprocess.CompletedProcess:
        args = [arg for host in ech for arg in ("--ech", host)]
        return subprocess.run([sys.executable, str(HERE / "egress_proxy.py"), "--port", "0", "--allow", NAME, *args],
                              env={"PATH": os.environ.get("PATH", "")}, capture_output=True, text=True, timeout=5)

    def test_a_value_that_is_not_one_host_name_ends_the_start(self) -> None:
        for bad in (".example.com", "192.0.2.1", "a.example:443", "*.example.com", "https://a.example", "",
                    "a.example,b.example", "a.example b.example", "[::1]"):
            with self.subTest(bad=bad):
                proc = self.start(NAME, bad)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("egress-proxy: --ech:", proc.stderr)
                self.assertNotIn("listening", proc.stderr)

    def test_host_names_start_it(self) -> None:
        with tempfile.TemporaryDirectory() as work:
            proc = subprocess.Popen([sys.executable, str(HERE / "egress_proxy.py"), "--port", "0", "--allow", NAME,
                                     "--ech", "Allowed.Example.", "--ech", "b.example"],
                                    cwd=work, stderr=subprocess.PIPE, text=True)
            try:
                self.assertRegex(proc.stderr.readline(), r"listening on .*, ech allowed\.example b\.example$")
            finally:
                proc.terminate()
                proc.wait(timeout=5)
                proc.stderr.close()


class ConfigTest(unittest.TestCase):
    """[egress] ech in team/config.ini: exact host names, comma or space separated, lower case, a trailing dot
    removed; anything else stops the command with a message that names [egress] ech."""

    def ini(self, value: str) -> configparser.ConfigParser:
        ini = configparser.ConfigParser(interpolation=None)
        ini.read_string(f"[egress]\nech = {value}\n")
        return ini

    def test_host_names_comma_or_space_separated(self) -> None:
        self.assertEqual(usage.egress_ech(self.ini("OAuth2.GoogleAPIs.com., b.example  c.example,d.example")),
                         ["oauth2.googleapis.com", "b.example", "c.example", "d.example"])
        self.assertEqual(usage.egress_ech(self.ini("a.example a.example.")), ["a.example"])

    def test_empty_gives_nothing(self) -> None:
        self.assertEqual(usage.egress_ech(self.ini("")), [])
        self.assertEqual(usage.egress_ech(configparser.ConfigParser()), [])
        self.assertEqual(usage.egress_via(configparser.ConfigParser()), {})

    def test_every_other_form_stops_the_command(self) -> None:
        for bad in (".googleapis.com", "192.0.2.1", "2130706433", "[::1]", "fd00::1", "a.example:443",
                    "*.example.com", "https://a.example", "a.example/", "a_b.example", "a..example", "-a.example",
                    "a.example, .b.example"):
            with self.subTest(bad=bad):
                said = io.StringIO()
                with self.assertRaises(SystemExit), contextlib.redirect_stderr(said):
                    usage.egress_ech(self.ini(bad))
                self.assertIn("[egress] ech in team/config.ini", said.getvalue())

    def test_via_carries_it_beside_the_parent_and_says_so(self) -> None:
        ini = self.ini("a.example")
        ini.set("egress", "parent", "proxy.example:3128")
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(usage.egress_via(ini), {"parent": "proxy.example:3128", "ech": ["a.example"]})
        self.assertIn("[egress] ech", said.getvalue())
        self.assertEqual(usage.proxy_options({"parent": "proxy.example:3128", "ech": ["a.example", "b.example"]}),
                         ["--parent", "proxy.example:3128", "--ech", "a.example", "--ech", "b.example"])
        self.assertEqual(usage.proxy_options({"allow": ["a.example"]}), [])


class BwrapCarriageTest(unittest.TestCase):
    """bwrap mode: --ech reaches the egress proxy's sandbox (run, login, prefix build), never the key proxy's."""

    setUp, staged = parent_tests.BwrapHandOffTest.setUp, parent_tests.BwrapHandOffTest.staged

    def test_the_egress_proxy_gets_it_the_key_proxy_does_not_and_run_json_records_it(self) -> None:
        staged, egress_args, key_args = self.staged({"allow": ["pypi.org"], "private": [], "source": str(PROXY),
                                                     "parent": "proxy.example:3128", "ech": ["pypi.org"]})
        self.assertEqual(staged["egress"]["ech"], ["pypi.org"])
        self.assertEqual(egress_args[-4:], ["--parent", "proxy.example:3128", "--ech", "pypi.org"])
        self.assertNotIn("--ech", key_args)
        staged, egress_args, key_args = self.staged({"allow": ["pypi.org"], "private": [], "source": str(PROXY)})
        self.assertNotIn("ech", staged["egress"])
        self.assertNotIn("--ech", egress_args + key_args)

    def test_a_login_and_a_prefix_build_get_it_too(self) -> None:
        self.ini.read_string("[egress]\nech = a.example\nneeds.fake = a.example\n")
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            (Path(tmp) / "ctl").mkdir()
            login = bwrap.login_proxy(self.ini, "worker", "fake", Path(tmp))
            build = bwrap.build_proxy(self.ini, [], Path(tmp))
        for spec in (login, build):
            argv = bwrap.proxy_args({"stage": "/x", "bwrap_egress": spec}, bwrap.PROGRAM)
            self.assertEqual(argv[-2:], ["--ech", "a.example"])

    def test_an_unreadable_value_stops_a_login_before_anything_starts(self) -> None:
        self.ini.read_string("[egress]\nech = .example.com\nneeds.fake = a.example\n")
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            (Path(tmp) / "ctl").mkdir()
            with self.assertRaises(SystemExit):
                bwrap.login_proxy(self.ini, "worker", "fake", Path(tmp))


class ContainerCarriageTest(run_tests.EgressCase):
    """Container mode, with the stand-in engine of the egress run tests: the value reaches the proxy's command line
    and run.json, never the bot; a brief cannot add to it; an unreadable value stops run and doctor."""

    def proxy_option(self, name: str) -> list:
        proxy = next(c for c in self.calls() if c[0] == "create" and self.proxy in c)
        return [proxy[i + 1] for i, a in enumerate(proxy) if a == name]

    def set_ech(self, value: str) -> None:
        with self.p.config.open("a") as handle:
            handle.write(f"ech = {value}\n")

    def test_empty_by_default(self) -> None:
        done = self.run_worker()
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertEqual(self.proxy_option("--ech"), [])
        self.assertNotIn("ech", self.spec()["egress"])

    def test_the_value_reaches_the_proxy_and_run_json_and_a_brief_cannot_add_to_it(self) -> None:
        self.set_ech("API.alpha.example.")
        done = self.run_worker(brief="Objective: change file.txt\nEgress: pypi.org\n")
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertEqual(self.proxy_option("--ech"), ["api.alpha.example"])
        self.assertEqual(self.spec()["egress"]["ech"], ["api.alpha.example"])
        bot = next(c for c in self.calls() if c[0] == "create" and "-i" in c)
        self.assertNotIn("--ech", bot)

    def test_an_unreadable_value_stops_the_run_and_doctor_before_the_engine(self) -> None:
        self.set_ech("https://a.example")
        done, doctor = self.run_worker(), self.p.team("doctor")
        for got in (done, doctor):
            self.assertEqual(got.returncode, 2, got.stderr + got.stdout)
            self.assertIn("[egress] ech in team/config.ini:", got.stderr)
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.stage / "run.json").exists())


if __name__ == "__main__":
    unittest.main()
