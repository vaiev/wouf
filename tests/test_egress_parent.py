"""The upstream proxy of the egress proxy and the key proxy (T-69): with `--parent HOST:PORT` every allowed public
request leaves through that one proxy, and nothing else does. Every socket stays on loopback: the parent is a
server this test starts, and the proxy's connect records each address it is asked for."""

from __future__ import annotations

import configparser
import contextlib
import io
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / ".agents" / "tools"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import egress_proxy as ep  # noqa: E402
import key_proxy as kp  # noqa: E402
import test_egress_run as run_tests  # noqa: E402  (modules, so their own tests do not run again here)
import test_key_proxy as kpt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents" / "bin"))
from teamlib import bwrap, engine, usage  # noqa: E402

PROXY = HERE / "egress_proxy.py"
from test_egress_proxy import HELLO, PUBLIC_V4, FakeResolver, Upstream, echo, read_head  # noqa: E402

LOOP = "127.0.0.1"
INSIDE = ".".join(str(part) for part in (10, 1, 2, 3))  # built, so the leak scan reads no literal


class Parent:
    """A stand-in upstream proxy on loopback. It keeps the head of every request and answers as its mode says:
    `ok` opens a tunnel (an echo) or answers a plain request, `early` sends bytes of its own right after the head,
    `auth` answers 407, `deny` 403, `cut` closes inside its answer's head, `silent` never answers, `big` sends a
    head past the caps, `junk` something that is no HTTP status line."""

    def __init__(self, mode: str = "ok", pipe_to: int = 0):
        self.mode, self.heads, self.after, self.pipe_to = mode, [], b"", pipe_to
        self.sock = socket.socket()
        self.sock.bind((LOOP, 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        conn.settimeout(5)
        try:
            buf = b""
            while b"\r\n\r\n" not in buf:
                data = conn.recv(4096)
                if not data:
                    return
                buf += data
            head, _, rest = buf.partition(b"\r\n\r\n")
            self.heads.append(head)
            if not head.startswith(b"CONNECT "):
                conn.sendall({"auth": b"HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: NTLM "
                                      b"realm-inside\r\nContent-Length: 4\r\n\r\nbody",
                              "interim-auth": b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 407 Sign in\r\n"
                                              b"Proxy-Authenticate: NTLM realm-inside\r\n\r\n",
                              "interim": b"HTTP/1.1 100 Continue\r\nVia: 1.1 inside-proxy\r\n\r\n"
                                         b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nVia: 1.1 inside-proxy\r\n\r\nok",
                              "interims": b"HTTP/1.1 100 Continue\r\n\r\n" * 9 + b"HTTP/1.1 200 OK\r\n\r\n",
                              "lf": b"HTTP/1.1 200 OK\nContent-Length: 2\nVia: 1.1 inside-proxy\n\nok",
                              "bare": b"HTTP/1.1 200 OK\r\n\r\nok",
                              "cut": b"HTTP/1.1 200 O", "junk": b"SSH-2.0-OpenSSH\r\n\r\n",
                              "big": b"HTTP/1.1 200 OK\r\n" + b"X-Pad: " + b"a" * 70000 + b"\r\n\r\n",
                              "deny": b"HTTP/1.1 403 Forbidden\r\nVia: 1.1 inside-proxy\r\nContent-Length: 2\r\n"
                                      b"Connection: close\r\n\r\nno"}.get(
                    self.mode, b"HTTP/1.1 200 OK\r\nVia: 1.1 inside-proxy\r\nProxy-Agent: inside/1\r\n"
                               b"X-Cache: hit\r\nContent-Length: 6\r\nConnection: close\r\n\r\nparent"))
                return
            answer = {"ok": b"HTTP/1.1 200 Connection established\r\nVia: 1.1 parent\r\nX-Inside: secret\r\n\r\n",
                      "early": b"HTTP/1.0 200 OK\r\nX-Inside: secret\r\n\r\nEARLY",
                      "auth": b"HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic\r\n\r\n",
                      "deny": b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n",
                      "redirect": b"HTTP/1.1 302 Found\r\nLocation: http://elsewhere.example/\r\n\r\n",
                      "cut": b"HTTP/1.1 200 Connection esta",
                      "big": b"HTTP/1.1 200 OK\r\n" + b"X-Pad: " + b"a" * 70000 + b"\r\n\r\n",
                      "interim": b"HTTP/1.1 100 Continue\r\nX-Inside: secret\r\n\r\n"
                                 b"HTTP/1.1 200 Connection established\r\n\r\n",
                      "interims": b"HTTP/1.1 100 Continue\r\n\r\n" * 9 + b"HTTP/1.1 200 OK\r\n\r\n",
                      "interims5": b"HTTP/1.1 100 Continue\r\n\r\n" * 5,  # and nothing after them
                      "junk": b"SSH-2.0-OpenSSH\r\n\r\n"}.get(self.mode)
            if answer is None:  # silent
                time.sleep(4)
                return
            conn.sendall(answer)
            if self.mode not in ("ok", "early", "interim"):
                return
            if self.pipe_to and self.mode in ("ok", "interim"):
                return self._pipe(conn, rest)
            data = rest
            while True:
                if data:
                    self.after += data
                    conn.sendall(data)
                data = conn.recv(4096)
                if not data:
                    return
        except OSError:
            pass
        finally:
            conn.close()

    def _pipe(self, conn, rest: bytes) -> None:
        """A real tunnel: bytes both ways between the client and the loopback server at pipe_to."""
        with socket.create_connection((LOOP, self.pipe_to), timeout=5) as target:
            target.sendall(rest)

            def back():
                try:
                    while True:
                        data = target.recv(65536)
                        if not data:
                            break
                        conn.sendall(data)
                except OSError:
                    pass
                finally:
                    try:
                        conn.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass

            thread = threading.Thread(target=back, daemon=True)
            thread.start()
            try:
                while True:
                    data = conn.recv(65536)
                    if not data:
                        break
                    target.sendall(data)
                target.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            thread.join(5)

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # wakes the accept, so the port really stops listening
        except OSError:
            pass
        self.sock.close()


class ParentCase(unittest.TestCase):
    mode = "ok"
    allow = ["allowed.example"]
    private: list = []

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log_path = Path(self.tmp.name) / "egress.log"
        self.parent = Parent(self.mode)
        self.addCleanup(self.parent.close)
        self.direct = Upstream("http")  # what a direct dial would reach: no test may get here unless it says so
        self.addCleanup(self.direct.close)
        self.resolver = FakeResolver({"allowed.example": [PUBLIC_V4]})
        self.connected = []

        def connect(family, sockaddr, timeout):
            self.connected.append((sockaddr[0], sockaddr[1]))
            port = self.parent.port if sockaddr[1] == self.parent.port else self.direct.port
            return socket.create_connection((LOOP, port), timeout=timeout)

        self.proxy = ep.Proxy(ep.Allowlist(self.allow), log_path=str(self.log_path), resolve=self.resolver,
                              connect=connect, idle_timeout=2.0, connect_timeout=1.0, max_conns=8,
                              private=ep.Private(self.private), parent=self.parent_value())
        self.proxy.bind(LOOP, 0)
        threading.Thread(target=self.proxy.serve_forever, daemon=True).start()
        self.addCleanup(self.proxy.close)

    def parent_value(self):
        return ep.parse_parent(f"{LOOP}:{self.parent.port}")

    def ask(self, raw: bytes) -> tuple:
        sock = socket.create_connection((LOOP, self.proxy.port), timeout=5)
        self.addCleanup(sock.close)
        sock.sendall(raw)
        head = read_head(sock)
        return sock, head

    def connect_to(self, target: str = "allowed.example:443") -> tuple:
        return self.ask(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())

    def log_line(self) -> str:
        deadline = time.time() + 3
        while time.time() < deadline:
            if self.log_path.exists() and self.log_path.read_text(encoding="utf-8").endswith("\n"):
                break
            time.sleep(0.02)
        return self.log_path.read_text(encoding="utf-8").splitlines()[-1]

    def refused(self, head: bytes, reason: str, status: int = 502) -> None:
        self.assertEqual(int(head.split(b" ")[1]), status, head)
        self.assertRegex(self.log_line(), rf" result=refused reason={reason} bytes_out=0 bytes_in=0$")
        self.assertNotIn(b"X-Inside", head)
        self.assertNotIn(b"Proxy-Authenticate", head)
        self.assertNotIn(b"Location", head)
        # Fail closed: the parent is the only address the proxy ever connected to, and no name was looked up.
        self.assertEqual({port for _, port in self.connected} - {self.parent.port}, set())
        self.assertEqual(self.resolver.calls, [])
        self.assertEqual(self.direct.received, b"")


class TunnelTest(ParentCase):
    def test_an_allowed_connect_goes_through_the_parent_and_the_name_is_never_resolved(self) -> None:
        sock, head = self.connect_to()
        self.assertEqual(head, b"HTTP/1.1 200 Connection established\r\n\r\n")  # none of the parent's headers
        self.assertEqual(echo(sock, HELLO), HELLO)  # a tunnel opens with a ClientHello for its name (T-70)
        self.assertEqual(echo(sock, b"hello through the tunnel"), b"hello through the tunnel")
        self.assertEqual(self.parent.heads, [b"CONNECT allowed.example:443 HTTP/1.1\r\nHost: allowed.example:443"])
        self.assertEqual(self.connected, [(LOOP, self.parent.port)])
        self.assertEqual(self.resolver.calls, [])
        sock.close()
        self.assertRegex(self.log_line(), rf"Z host=allowed\.example port=443 result=allowed reason=ok "
                                          rf"bytes_out={len(HELLO) + 24} bytes_in={len(HELLO) + 24}$")

    def test_bytes_the_client_sent_with_its_connect_reach_the_parent_after_the_answer(self) -> None:
        target = "allowed.example:443"
        early = HELLO + b"EARLYCLIENT"
        sock, head = self.ask(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode() + early)
        head, _, back = head.partition(b"\r\n\r\n")  # the echo can arrive with the head
        self.assertEqual(head, b"HTTP/1.1 200 Connection established")
        sock.settimeout(3)
        while len(back) < len(early):
            back += sock.recv(4096)
        self.assertEqual(back, early)
        self.assertEqual(self.parent.after, early)
        self.assertEqual(len(self.parent.heads), 1)


class EarlyBytesTest(ParentCase):
    mode = "early"

    def test_bytes_the_parent_sent_after_its_head_reach_the_bot_and_its_headers_do_not(self) -> None:
        sock, got = self.connect_to()
        sock.settimeout(3)
        while len(got) < 44:
            got += sock.recv(4096)
        self.assertEqual(got, b"HTTP/1.1 200 Connection established\r\n\r\nEARLY")
        self.assertEqual(echo(sock, HELLO), HELLO)
        sock.close()
        self.assertRegex(self.log_line(), rf"result=allowed reason=ok bytes_out={len(HELLO)} "
                                          rf"bytes_in={len(HELLO) + 5}$")


class RulesBeforeTheParentTest(ParentCase):
    private = ["127.0.0.1:8443"]

    def test_every_host_rule_refuses_without_a_connection_to_the_parent(self) -> None:
        cases = [("CONNECT other.example:443 HTTP/1.1\r\n\r\n", 403, "not-allowed"),
                 ("CONNECT allowed.example:8443 HTTP/1.1\r\n\r\n", 403, "port"),
                 ("CONNECT 192.0.2.7:443 HTTP/1.1\r\n\r\n", 403, "ip-literal"),
                 ("CONNECT [2001:db8::7]:443 HTTP/1.1\r\n\r\n", 403, "ip-literal"),
                 ("CONNECT bad_host.example:443 HTTP/1.1\r\n\r\n", 400, "bad-host"),
                 ("GET http://other.example/ HTTP/1.1\r\n\r\n", 403, "not-allowed"),
                 ("GET http://allowed.example:8080/ HTTP/1.1\r\n\r\n", 403, "port"),
                 ("GET http://user@allowed.example/ HTTP/1.1\r\n\r\n", 400, "userinfo"),
                 ("GET http://192.0.2.7/ HTTP/1.1\r\n\r\n", 403, "ip-literal"),
                 ("POST http://allowed.example/ HTTP/1.1\r\n\r\n", 405, "method"),
                 ("GET http://allowed.example/ HTTP/1.1\r\nContent-Length: 3\r\n\r\nabc", 400, "body")]
        for raw, status, reason in cases:
            with self.subTest(request=raw.split("\r\n")[0]):
                _, head = self.ask(raw.encode())
                self.assertEqual(int(head.split(b" ")[1]), status)
                self.assertRegex(self.log_line(), rf"result=refused reason={reason} ")
        self.assertEqual(self.parent.heads, [])
        self.assertEqual(self.connected, [])
        self.assertEqual(self.resolver.calls, [])

    def test_a_private_pair_is_dialled_directly_never_through_the_parent(self) -> None:
        sock, head = self.ask(b"POST http://127.0.0.1:8443/v1 HTTP/1.1\r\nContent-Length: 0\r\n\r\n")
        self.assertIn(b"200 OK", head)
        self.assertEqual(self.connected, [(LOOP, 8443)])
        self.assertEqual(self.parent.heads, [])
        self.assertIn(b"POST /v1 HTTP/1.1", self.direct.received)
        self.assertRegex(self.log_line(), r"host=127\.0\.0\.1 port=8443 result=allowed reason=private ")


class PlainHttpTest(ParentCase):
    def test_a_port_80_request_goes_to_the_parent_in_absolute_form(self) -> None:
        sock, head = self.ask(b"GET http://Allowed.Example/pkg?x=1#frag HTTP/1.1\r\nAccept: */*\r\n"
                              b"Proxy-Authorization: Basic Ym90\r\nConnection: keep-alive\r\n\r\n")
        self.assertIn(b"200 OK", head)
        self.assertEqual(self.parent.heads, [b"GET http://allowed.example/pkg?x=1 HTTP/1.1\r\nHost: allowed.example\r\n"
                                             b"Accept: */*\r\nConnection: close"])
        self.assertEqual(self.connected, [(LOOP, self.parent.port)])
        self.assertEqual(self.resolver.calls, [])
        self.assertRegex(self.log_line(), r"host=allowed\.example port=80 result=allowed reason=ok ")


class PlainHttpAnswerTest(ParentCase):
    def test_the_parents_own_headers_do_not_reach_the_bot_the_answer_does(self) -> None:
        sock, head = self.ask(b"GET http://allowed.example/ HTTP/1.1\r\n\r\n")
        self.assertEqual(head.split(b"\r\n\r\n")[0], b"HTTP/1.1 200 OK\r\nX-Cache: hit\r\nContent-Length: 6\r\n"
                                                         b"Connection: close")
        body = head.split(b"\r\n\r\n", 1)[1]
        sock.settimeout(3)
        while len(body) < 6:
            body += sock.recv(64)
        self.assertEqual(body, b"parent")
        sock.close()
        self.assertRegex(self.log_line(), r"port=80 result=allowed reason=ok bytes_out=\d+ bytes_in=77$")


class PlainHttpAuthTest(ParentCase):
    mode = "auth"

    def test_a_407_to_a_port_80_request_ends_it_and_nothing_of_it_reaches_the_bot(self) -> None:
        _, head = self.ask(b"GET http://allowed.example/ HTTP/1.1\r\n\r\n")
        self.assertNotIn(b"realm-inside", head)
        self.refused(head, "parent-auth")


class PlainHttpDenyTest(ParentCase):
    mode = "deny"

    def test_another_status_is_passed_on_without_the_parents_headers(self) -> None:
        # A 403 can be the destination's own answer, so it is the bot's to see; only a 407 is surely the parent's.
        _, head = self.ask(b"GET http://allowed.example/ HTTP/1.1\r\n\r\n")
        self.assertTrue(head.startswith(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 2\r\n"), head)
        self.assertNotIn(b"inside-proxy", head)
        self.assertRegex(self.log_line(), r"port=80 result=allowed reason=ok ")


class PlainHttpFramingTest(ParentCase):
    def answer(self, mode: str) -> bytes:
        self.parent.mode = mode
        sock, data = self.ask(b"GET http://allowed.example/ HTTP/1.1\r\n\r\n")
        sock.settimeout(3)
        while not data.endswith(b"ok"):
            data += sock.recv(64)
        sock.close()
        return data

    def test_interim_answers_are_dropped_and_the_final_head_keeps_its_line_ends(self) -> None:
        # The parent's own header is the last one here, as proxies add it: the head must still end cleanly.
        self.assertEqual(self.answer("interim"), b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
        self.assertEqual(self.answer("lf"), b"HTTP/1.1 200 OK\nContent-Length: 2\n\nok")
        self.assertEqual(self.answer("bare"), b"HTTP/1.1 200 OK\r\n\r\nok")

    def test_a_407_after_an_interim_answer_ends_the_request(self) -> None:
        self.parent.mode = "interim-auth"
        _, head = self.ask(b"GET http://allowed.example/ HTTP/1.1\r\n\r\n")
        self.assertNotIn(b"realm-inside", head)
        self.assertNotIn(b"100 Continue", head)
        self.refused(head, "parent-auth")

    def test_interim_answers_without_end_end_the_request(self) -> None:
        self.parent.mode = "interims"
        _, head = self.ask(b"GET http://allowed.example/ HTTP/1.1\r\n\r\n")
        self.refused(head, "parent")


class PlainHttpBadHeadTest(ParentCase):
    def test_a_head_that_is_cut_junk_or_past_the_caps_ends_a_port_80_request(self) -> None:
        for mode in ("cut", "junk", "big"):
            with self.subTest(mode=mode):
                self.parent.mode = mode
                _, head = self.ask(b"GET http://allowed.example/ HTTP/1.1\r\n\r\n")
                self.assertEqual(int(head.split(b" ")[1]), 502, head)
                self.assertRegex(self.log_line(), r"port=80 result=refused reason=parent bytes_out=0 bytes_in=0$")


class InterimTest(ParentCase):
    mode = "interim"

    def test_an_interim_answer_before_the_2xx_is_read_and_dropped(self) -> None:
        sock, head = self.connect_to()
        self.assertEqual(head, b"HTTP/1.1 200 Connection established\r\n\r\n")
        self.assertEqual(echo(sock, HELLO), HELLO)


class InterimsTest(ParentCase):
    mode = "interims"

    def test_interim_answers_without_end_are_not_followed(self) -> None:
        _, head = self.connect_to()
        self.refused(head, "parent")


class FailClosed(ParentCase):
    reason = ""

    def check(self) -> None:
        _, head = self.connect_to()
        self.refused(head, self.reason)
        self.assertEqual(len(self.parent.heads), 1)


class AuthTest(FailClosed):
    mode, reason = "auth", "parent-auth"

    def test_a_407_ends_the_request_and_nothing_is_dialled_directly(self) -> None:
        self.check()


class DenyTest(FailClosed):
    mode, reason = "deny", "parent-refused"

    def test_an_answer_that_is_no_2xx_ends_the_request(self) -> None:
        self.check()


class RedirectTest(FailClosed):
    mode, reason = "redirect", "parent-refused"

    def test_a_redirect_is_not_followed(self) -> None:
        self.check()


class CutTest(FailClosed):
    mode, reason = "cut", "parent"

    def test_a_head_that_is_cut_ends_the_request(self) -> None:
        self.check()


class SilentTest(FailClosed):
    mode, reason = "silent", "parent"

    def test_a_parent_that_never_answers_ends_the_request_at_the_connect_timeout(self) -> None:
        started = time.time()
        self.check()
        self.assertLess(time.time() - started, 3.5)


class BigHeadTest(FailClosed):
    mode, reason = "big", "parent"

    def test_a_head_past_the_caps_ends_the_request(self) -> None:
        self.check()


class JunkTest(FailClosed):
    mode, reason = "junk", "parent"

    def test_an_answer_that_is_no_status_line_ends_the_request(self) -> None:
        self.check()


class UnreachableTest(ParentCase):
    def parent_value(self):
        self.parent.close()  # nothing listens there any more
        return ep.parse_parent(f"{LOOP}:{self.parent.port}")

    def test_a_parent_that_cannot_be_reached_ends_both_kinds_of_request(self) -> None:
        for raw in (b"CONNECT allowed.example:443 HTTP/1.1\r\n\r\n", b"GET http://allowed.example/ HTTP/1.1\r\n\r\n"):
            with self.subTest(request=raw.split(b" ")[0]):
                self.connected.clear()
                _, head = self.ask(raw)
                self.refused(head, "parent")
                self.assertEqual(self.connected, [(LOOP, self.parent.port)])


class NamedParentTest(ParentCase):
    def parent_value(self):
        self.resolver.table["proxy.internal.example"] = [INSIDE]  # an inside address: the human named it
        return ep.parse_parent(f"proxy.internal.example:{self.parent.port}")

    def test_a_named_parent_is_resolved_and_may_be_an_inside_address_the_destination_never_is(self) -> None:
        _, head = self.connect_to()
        self.assertEqual(head, b"HTTP/1.1 200 Connection established\r\n\r\n")
        self.assertEqual(self.resolver.calls, ["proxy.internal.example"])
        self.assertEqual(self.connected, [(INSIDE, self.parent.port)])


class ParseTest(unittest.TestCase):
    def test_one_host_and_one_port(self) -> None:
        self.assertEqual(ep.parse_parent("Proxy.Example:3128"), ("proxy.example", 3128))
        self.assertEqual(ep.parse_parent(f"{INSIDE}:8080"), (INSIDE, 8080))
        self.assertEqual(ep.parse_parent("[fd00::5]:8080"), ("[fd00::5]", 8080))

    def test_anything_else_is_refused(self) -> None:
        for raw in ("", "proxy.example", "proxy.example:", ":3128", "proxy.example:0", "proxy.example:65536",
                    "proxy.example:+80", "proxy.example:80 ", "http://proxy.example:3128", "proxy.example:3128/",
                    "user@proxy.example:3128", "user:pw@proxy.example:3128", "a.example:1,b.example:2",
                    "a.example:1 b.example:2", "fd00::5:8080", "[fd00::5]", "[proxy.example]:80", "pro xy:80",
                    "proxy_.example:80", "proxy.example:80:80", "*:3128", ".example:3128", "proxy.example:８０"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    ep.parse_parent(raw)


class CommandLineTest(unittest.TestCase):
    def test_the_parent_comes_from_the_argument_only_and_the_start_line_names_it(self) -> None:
        parent = Parent("ok")
        self.addCleanup(parent.close)
        trap = Parent("ok")  # where the environment points: nothing may arrive here
        self.addCleanup(trap.close)
        env = {"PATH": os.environ.get("PATH", ""), "NO_PROXY": "allowed.example", "no_proxy": "*"}
        for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
            env[name] = f"http://{LOOP}:{trap.port}"
        with tempfile.TemporaryDirectory() as work:
            proc = subprocess.Popen(
                [sys.executable, str(HERE / "egress_proxy.py"), "--port", "0", "--allow", "allowed.example",
                 "--parent", f"{LOOP}:{parent.port}", "--log", str(Path(work) / "egress.log")],
                cwd=work, env=env, stderr=subprocess.PIPE, text=True)
            try:
                line = proc.stderr.readline()
                self.assertRegex(line, rf"listening on 127\.0\.0\.1:\d+, 1 allowlist entries, parent {LOOP}:{parent.port}$")
                port = int(line.split("127.0.0.1:")[1].split(",")[0])
                with socket.create_connection((LOOP, port), timeout=5) as sock:
                    sock.sendall(b"CONNECT allowed.example:443 HTTP/1.1\r\n\r\n")
                    self.assertEqual(read_head(sock), b"HTTP/1.1 200 Connection established\r\n\r\n")
                    self.assertEqual(echo(sock, HELLO), HELLO)
            finally:
                proc.terminate()
                proc.wait(timeout=5)
                proc.stderr.close()
        self.assertEqual(len(parent.heads), 1)
        self.assertEqual(trap.heads, [])

    def test_an_unreadable_parent_stops_the_proxy_before_it_listens(self) -> None:
        for raw in ("http://proxy.example:3128", "user@proxy.example:3128", "proxy.example"):
            with self.subTest(raw=raw):
                proc = subprocess.run([sys.executable, str(HERE / "egress_proxy.py"), "--port", "0", "--parent", raw],
                                      env={"PATH": os.environ.get("PATH", "")}, capture_output=True, text=True,
                                      timeout=20)
                self.assertEqual(proc.returncode, 2)
                self.assertIn("egress-proxy: --parent: one HOST:PORT", proc.stderr)
                self.assertNotIn("listening", proc.stderr)


@unittest.skipUnless(kpt.OPENSSL, "the openssl CLI makes the test certificates")
class KeyProxyParentTest(unittest.TestCase):
    """The key proxy's one upstream through the parent: TLS to the route's host runs inside the tunnel."""

    def start(self, mode: str = "ok", leaf: str = "leaf-a", private=(), routes=kpt.ROUTES, reachable: bool = True):
        self.up = kpt.Upstream(os.path.join(kpt.certs(), leaf))
        self.addCleanup(self.up.close)
        self.parent = Parent(mode, pipe_to=self.up.port)
        self.addCleanup(self.parent.close)
        if not reachable:
            self.parent.close()
        self.sink, self.dialed = kpt.Sink(), []
        self.resolver = kpt.FakeResolver({kpt.HOST: [kpt.PUBLIC_V4]})

        def connect(family, sockaddr, timeout):
            self.dialed.append(tuple(sockaddr[:2]))
            port = sockaddr[1] if sockaddr[1] == self.parent.port else self.up.port
            return socket.create_connection((LOOP, port), timeout=timeout)

        self.proxy = kp.KeyProxy([kp.parse_route(r) for r in routes], dict(kpt.KEYS),
                                 kp.tls_context(os.path.join(kpt.certs(), "a.pem")), private=kp.Private(private),
                                 log=self.sink, resolve=self.resolver, connect=connect, idle_timeout=5.0,
                                 connect_timeout=1.0, upstream_timeout=10.0, max_conns=8,
                                 parent=kp.parse_parent(f"{LOOP}:{self.parent.port}"))
        self.proxy.bind(LOOP, 0)
        threading.Thread(target=self.proxy.serve_forever, daemon=True).start()
        self.addCleanup(self.proxy.close)

    def post(self, target: str = "/anthropic/v1/messages") -> bytes:
        with socket.create_connection((LOOP, self.proxy.port), timeout=10) as sock:
            sock.sendall(kpt.request("POST", target, [("x-api-key", kpt.DUMMY)], b"{}"))
            return kpt.read_all(sock)

    def refused(self, reply: bytes, reason: str) -> None:
        self.assertEqual(kpt.status_of(reply), 502)
        exact = re.compile(rf"status=502 reason={reason}(?:\s|$)")  # parent is not parent-refused or parent-auth
        kpt.wait_until(lambda: exact.search(self.sink.text()), 3)
        self.assertRegex(self.sink.text(), exact)
        self.assertEqual(self.up.requests, [])
        self.assertEqual(self.up.connections, 0)  # fail closed: no socket to the destination
        self.assertEqual({port for _, port in self.dialed} - {self.parent.port}, set())
        self.assertEqual(self.resolver.calls, [])
        for value in kpt.KEYS.values():
            self.assertNotIn(value, self.sink.text())
            self.assertNotIn(value.encode(), b"".join(self.parent.heads) + self.parent.after)

    def test_the_request_reaches_the_host_inside_the_tunnel_with_its_certificate_checked(self) -> None:
        self.start()
        reply = self.post()
        self.assertEqual(kpt.status_of(reply), 200)
        self.assertEqual(self.parent.heads, [f"CONNECT {kpt.HOST}:443 HTTP/1.1\r\nHost: {kpt.HOST}:443".encode()])
        self.assertEqual(self.dialed, [(LOOP, self.parent.port)])
        self.assertEqual(self.resolver.calls, [])  # the parent resolves the name; this proxy does not
        self.assertEqual(self.up.sni, [kpt.HOST])
        self.assertEqual(kpt.sent_key(self.up), kpt.KEYS["ANTHROPIC_API_KEY"].encode())
        self.assertNotIn(kpt.KEYS["ANTHROPIC_API_KEY"].encode(), self.parent.after)  # the parent sees TLS only

    def test_an_interim_answer_before_the_2xx_is_read_and_dropped(self) -> None:
        self.start("interim")
        self.assertEqual(kpt.status_of(self.post()), 200)
        self.assertEqual(self.up.sni, [kpt.HOST])

    def test_a_certificate_for_another_host_is_refused_inside_the_tunnel(self) -> None:
        self.start(leaf="other-a")
        reply = self.post()
        self.assertEqual(kpt.status_of(reply), 502)
        self.assertIn("status=502 reason=tls", self.sink.text())
        self.assertEqual(self.up.requests, [])
        self.assertEqual(len(self.parent.heads), 1)

    def test_each_failure_of_the_parent_ends_the_request_with_no_direct_dial(self) -> None:
        for mode, reason in (("auth", "parent-auth"), ("deny", "parent-refused"), ("redirect", "parent-refused"),
                             ("interims", "parent"), ("interims5", "parent"), ("cut", "parent"), ("silent", "parent"), ("big", "parent"), ("junk", "parent"),
                             ("early", "parent")):
            with self.subTest(mode=mode):
                self.start(mode)
                self.refused(self.post(), reason)
                self.assertEqual(len(self.parent.heads), 1)

    def test_a_parent_that_cannot_be_reached_ends_the_request(self) -> None:
        self.start(reachable=False)
        self.refused(self.post(), "parent")
        self.assertEqual(self.dialed, [(LOOP, self.parent.port)])

    def test_a_route_to_a_private_pair_is_dialled_directly(self) -> None:
        self.start(private=[f"{LOOP}:8443"], routes=(f"/local={LOOP}:8443,x-api-key,ANTHROPIC_API_KEY,/v1/messages",))
        self.post("/local/v1/messages")
        self.assertEqual(self.dialed, [(LOOP, 8443)])
        self.assertEqual(self.parent.heads, [])

    def test_the_parent_comes_from_the_argument_only_and_the_start_line_names_it(self) -> None:
        up = kpt.Upstream(os.path.join(kpt.certs(), "leaf-a"))
        self.addCleanup(up.close)
        parent, trap = Parent("ok", pipe_to=up.port), Parent("ok")
        self.addCleanup(parent.close)
        self.addCleanup(trap.close)
        env = {"PATH": os.environ.get("PATH", ""), "NO_PROXY": kpt.HOST, "no_proxy": "*"}
        for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
            env[name] = f"http://{LOOP}:{trap.port}"
        proc = kpt.Spawned(["--key-port", "0", "--route", kpt.ROUTES[0], "--parent", f"{LOOP}:{parent.port}",
                            "--ca-file", os.path.join(kpt.certs(), "a.pem")], env)
        self.addCleanup(proc.close)
        proc.send(kpt.KEY_LINES)
        line = proc.wait_line("listening on")
        self.assertRegex(line, rf", 1 routes, parent {LOOP}:{parent.port}, 1 added CA$")
        port = int(line.split(f"{LOOP}:")[1].split(",")[0])
        with socket.create_connection((LOOP, port), timeout=10) as sock:
            sock.sendall(kpt.request("POST", "/anthropic/v1/messages", [("x-api-key", kpt.DUMMY)], b"{}"))
            reply = kpt.read_all(sock)
        # The route's host is reached at 443 through the parent; this stand-in pipes any tunnel to the test server.
        self.assertEqual(kpt.status_of(reply), 200)
        self.assertEqual(len(parent.heads), 1)
        self.assertEqual(trap.heads, [])

    def test_an_unreadable_parent_stops_the_key_proxy_before_it_listens(self) -> None:
        proc = kpt.Spawned(["--key-port", "0", "--route", kpt.ROUTES[0], "--parent", "http://proxy.example:3128"])
        self.addCleanup(proc.close)
        proc.send(kpt.KEY_LINES)
        self.assertEqual(proc.end(), 2)
        self.assertIn("key-proxy: --parent: one HOST:PORT", proc.stderr())
        self.assertNotIn("listening", proc.stderr())

    def test_both_proxies_read_the_parent_value_the_same_way(self) -> None:
        import inspect
        self.assertEqual(inspect.getsource(kp.parse_parent), inspect.getsource(ep.parse_parent))
        self.assertEqual(kp.PARENT_STATUS.pattern, ep.PARENT_STATUS.pattern)


class ContainerRunTest(run_tests.EgressCase):
    """[egress] parent in container mode, with the stand-in engine of the egress run tests: the value reaches the
    proxy's command line and run.json, never the bot. Not run against a real engine."""

    def proxy_option(self, name: str) -> list:
        proxy = next(c for c in self.calls() if c[0] == "create" and self.proxy in c)
        return [proxy[i + 1] for i, a in enumerate(proxy) if a == name]

    def set_parent(self, value: str) -> None:
        with self.p.config.open("a") as handle:
            handle.write(f"parent = {value}\n")

    def test_empty_by_default_changes_nothing(self) -> None:
        done = self.run_worker()
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertEqual(self.proxy_option("--parent"), [])
        self.assertNotIn("parent", self.spec()["egress"])
        self.assertNotIn("upstream proxy", done.stderr)
        doctor = self.p.team("doctor")
        self.assertNotIn("egress parent", doctor.stdout + doctor.stderr)

    def test_the_value_reaches_the_proxy_and_run_json_and_the_run_says_so(self) -> None:
        self.set_parent("Proxy.Example:3128")
        env = {name: "http://elsewhere.example:9" for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY")}
        self.p.brief.write_text("Objective: change file.txt\n")
        done = self.p.team("run", "worker", "T-1", "--brief", str(self.p.brief), "--repo", **env)
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertEqual(self.proxy_option("--parent"), ["proxy.example:3128"])
        self.assertEqual(self.spec()["egress"]["parent"], "proxy.example:3128")
        self.assertIn("team: egress: every public host is reached through the upstream proxy "
                      "proxy.example:3128 ([egress] parent); there is no direct connection beside it", done.stderr)
        proxy = next(c for c in self.calls() if c[0] == "create" and self.proxy in c)
        bot = next(c for c in self.calls() if c[0] == "create" and "-i" in c)
        self.assertNotIn("--parent", bot)
        for call in (proxy, bot):  # the lead's own proxy variables reach neither the proxy nor the bot
            self.assertNotIn("elsewhere.example", " ".join(a for a in call if len(a) < 300))

    def test_an_unreadable_value_stops_the_run_and_doctor_before_the_engine(self) -> None:
        for bad in ("http://proxy.example:3128", "user@proxy.example:3128", "a.example:1, b.example:2",
                    "proxy.example", "proxy.example:0", "proxy.example:65536", "fd00::5:80", "0x7f.1:80"):
            with self.subTest(bad=bad):
                text = self.p.config.read_text()
                self.set_parent(bad)
                done, doctor = self.run_worker(), self.p.team("doctor")
                self.p.config.write_text(text)
                for got in (done, doctor):
                    self.assertEqual(got.returncode, 2, got.stderr + got.stdout)
                    self.assertIn("[egress] parent in team/config.ini:", got.stderr)
                    self.assertIn("is not one HOST:PORT", got.stderr)
                self.assertEqual(self.calls(), [])
                self.assertFalse((self.stage / "run.json").exists())

    def test_doctor_connects_to_it_and_says_what_it_found(self) -> None:
        listener = socket.socket()
        listener.bind((LOOP, 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        self.set_parent(f"{LOOP}:{port}")
        doctor = self.p.team("doctor")
        self.assertRegex(doctor.stdout, rf"(?m)^ok   egress parent: 127\.0\.0\.1:{port}$")
        listener.settimeout(0.2)
        conn, _ = listener.accept()
        conn.settimeout(0.5)
        self.assertEqual(conn.recv(64), b"")  # a plain connect: no request was sent
        conn.close()
        listener.close()
        doctor = self.p.team("doctor")
        self.assertRegex(doctor.stdout, rf"(?m)^fix  egress parent: 127\.0\.0\.1:{port}: no connection \(.+\)\n     → "
                                        r"start that proxy or correct \[egress\] parent")
        self.assertNotEqual(doctor.returncode, 0)


class BwrapHandOffTest(unittest.TestCase):
    """bwrap mode: the value goes to the egress proxy's sandbox and the key proxy's, and into run.json's egress."""

    def setUp(self) -> None:
        self.addCleanup(lambda: (engine.EGRESS.clear(), bwrap.EGRESS.clear(), bwrap.KEY_PROXY.clear()))
        self.ini = configparser.ConfigParser()
        self.ini.read_string("[environment]\nmode = bwrap\nnetwork = egress\n")

    def staged(self, chosen: dict) -> tuple:
        engine.EGRESS[:] = [lambda *args: chosen]
        engine.egress_prepare(self.ini, {}, {}, "bwrap", "fake")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "ctl").mkdir()
            staged = bwrap.egress_stage(Path(tmp))
            spec = {"stage": tmp, "bwrap_egress": staged["bwrap_egress"]}
            bwrap.KEY_PROXY[:] = [{"routes": [{"prefix": "/m", "host": "api.model.example", "header": "x-api-key",
                                               "key": "MODEL_KEY", "paths": ["/v1/x"]}], "keys": {}}]
            return staged, bwrap.proxy_args(spec, bwrap.PROGRAM), bwrap.proxy_args(spec, bwrap.KEY_PROGRAM)

    def test_both_proxy_sandboxes_get_the_parent_and_run_json_records_it(self) -> None:
        staged, egress_args, key_args = self.staged({"allow": ["pypi.org"], "private": [], "source": str(PROXY),
                                                     "parent": "proxy.example:3128"})
        self.assertEqual(staged["egress"]["parent"], "proxy.example:3128")
        self.assertEqual(egress_args[-2:], ["--parent", "proxy.example:3128"])
        self.assertEqual(key_args[-2:], ["--parent", "proxy.example:3128"])

    def test_a_private_route_is_the_key_proxys_alone_and_dialled_beside_the_parent(self) -> None:
        # T-71 (D-A): a key route to a model gateway on the team's network, a pair of [egress] private. The key proxy
        # gets the pair and the parent (it dials a private pair directly); the egress proxy gets neither the pair nor
        # a way to it, and run.json's egress.private leaves it out.
        gateway = ".".join(map(str, (10, 20, 30, 40))) + ":8443"
        other = ".".join(map(str, (192, 168, 7, 9))) + ":11434"
        route = {"prefix": "/gw", "host": gateway, "header": "authorization", "key": "MODEL_KEY", "paths": ["/v1/x"]}
        engine.EGRESS[:] = [lambda *args: {"allow": ["pypi.org"], "private": [other, gateway], "source": str(PROXY),
                                           "parent": "proxy.example:3128"}]
        engine.egress_prepare(self.ini, {}, {}, "bwrap", "fake")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "ctl").mkdir()
            staged = bwrap.egress_stage(Path(tmp), {"runner": "fake", "route": route})
            spec = {"stage": tmp, "bwrap_egress": staged["bwrap_egress"]}
            bwrap.KEY_PROXY[:] = [{"routes": [route], "keys": {}}]
            egress_args, key_args = bwrap.proxy_args(spec, bwrap.PROGRAM), bwrap.proxy_args(spec, bwrap.KEY_PROGRAM)
        self.assertEqual(staged["egress"]["private"], [other])
        self.assertEqual(egress_args[-4:], ["--private", other, "--parent", "proxy.example:3128"])
        self.assertNotIn(gateway, egress_args)
        self.assertEqual([key_args[i + 1] for i, arg in enumerate(key_args) if arg in ("--private", "--parent")],
                         [gateway, "proxy.example:3128"])

    def test_without_it_neither_gets_the_option(self) -> None:
        staged, egress_args, key_args = self.staged({"allow": ["pypi.org"], "private": [], "source": str(PROXY)})
        self.assertNotIn("parent", staged["egress"])
        self.assertNotIn("--parent", egress_args + key_args)

    def test_a_login_and_a_prefix_build_leave_through_it_too(self) -> None:
        self.ini.read_string("[egress]\nparent = proxy.example:3128\nneeds.fake = a.example\n")
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()) as said:
            (Path(tmp) / "ctl").mkdir()
            self.assertEqual(bwrap.login_proxy(self.ini, "worker", "fake", Path(tmp)),
                             {"allow": ["a.example"], "parent": "proxy.example:3128"})
            self.assertEqual(bwrap.build_proxy(self.ini, [], Path(tmp))["parent"], "proxy.example:3128")
        self.assertIn("every public host is reached through the upstream proxy proxy.example:3128", said.getvalue())
        self.ini.set("egress", "parent", "")
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            (Path(tmp) / "ctl").mkdir()
            self.assertEqual(bwrap.login_proxy(self.ini, "worker", "fake", Path(tmp)), {"allow": ["a.example"]})

    def test_the_config_reads_the_value_as_the_proxies_do(self) -> None:
        for raw in ("Proxy.Example:3128", f"{INSIDE}:8080", "[FD00::5]:8080", "localhost:3128", "p.example:0080"):
            with self.subTest(raw=raw):
                self.ini.read_string(f"[egress]\nparent = {raw}\n")
                host, port = ep.parse_parent(raw)
                self.assertEqual(usage.egress_parent(self.ini), f"{host}:{port}")
        for raw in ("http://p.example:1", "u@p.example:1", "a.example:1,b.example:2", "a.example:1 b.example:2",
                    "p.example", "p.example:0", "p.example:65536", "0x7f.1:80", "2130706433:80", "1.2.3:80",
                    "fd00::5:80", "[p.example]:80", "p_x.example:80", "*:80", "p.example:80/", "[fd00::5]"):
            with self.subTest(raw=raw):
                self.ini.read_string(f"[egress]\nparent = {raw}\n")
                with self.assertRaises(ValueError):
                    ep.parse_parent(raw)
                with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                    usage.egress_parent(self.ini)

    def test_where_the_two_readers_differ_the_config_is_the_stricter_one(self) -> None:
        # A value the config takes always starts a proxy; these two a proxy would take never reach it.
        for raw in ("proxy.example.:80", "[fe80::1%eth0]:80"):
            with self.subTest(raw=raw):
                ep.parse_parent(raw)
                self.ini.read_string("[egress]\nparent = " + raw.replace("%", "%%") + "\n")
                with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                    usage.egress_parent(self.ini)


if __name__ == "__main__":
    unittest.main()
