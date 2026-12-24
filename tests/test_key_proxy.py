"""Tests of the key proxy. Every socket stays on loopback or a Unix socket: names resolve through a fake resolver,
the proxy's connect is pointed at a local upstream, and the TLS upstreams use a CA and certificates made here with
the openssl CLI. The keys are obvious dummies; no test reaches the network or holds a real key."""

from __future__ import annotations

import base64
import contextlib
import ctypes
import gzip
import io
import json
import os
import queue
import re
import resource
import secrets
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1] / ".agents" / "tools"  # the proxies ship in the pack; their tests do not
sys.path.insert(0, str(HERE))

import egress_proxy as ep  # noqa: E402
import key_proxy as kp  # noqa: E402


def v4(*parts: int) -> str:
    """A dotted IPv4 address, built so the catalog's address leak check does not read test vectors as leaks."""
    return ".".join(str(p) for p in parts)


LOOPBACK = v4(127, 0, 0, 1)
PUBLIC_V4 = v4(93, 184, 216, 34)
PUBLIC_V6 = "2400:cb00::1"
HOST = "api.model.test"
KEYS = {"ANTHROPIC_API_KEY": "real-anthropic-test-value-0001", "OPENAI_API_KEY": "real-openai-test-value-0002"}
DUMMY = "wouf-dummy-run-0001"
ROUTES = (f"/anthropic={HOST},x-api-key,ANTHROPIC_API_KEY,/v1/messages,/v1/models",
          f"/openai={HOST},authorization,OPENAI_API_KEY,/v1/responses")
KEY_LINES = "".join(f"{name}={value}\n" for name, value in KEYS.items()).encode("ascii") + b"\n"
OPENSSL = shutil.which("openssl")
NO_OPENSSL = "no openssl CLI on PATH: this TLS test needs a CA and certificates made in the test"
NO_PROC = "needs /proc/<pid> (Linux) to read the process's limits, command line and environment"
NO_PRCTL = "needs Linux prctl(2) to read the dumpable flag"

# One shared table: both files' address checks must give the same answer for each, and refuse all but "public".
ADDRESSES = {
    "public v4": PUBLIC_V4,
    "public v6": PUBLIC_V6,
    "private 10/8": v4(10, 0, 0, 1),
    "private 172.16/12": v4(172, 16, 5, 4),
    "private 192.168/16": v4(192, 168, 1, 1),
    "loopback": LOOPBACK,
    "loopback other": v4(127, 1, 2, 3),
    "link-local": v4(169, 254, 1, 1),
    "metadata": v4(169, 254, 169, 254),
    "cgnat": v4(100, 64, 0, 1),
    "cgnat metadata": v4(100, 100, 100, 200),
    "multicast": v4(224, 0, 0, 1),
    "broadcast": v4(255, 255, 255, 255),
    "unspecified": v4(0, 0, 0, 0),
    "this network": v4(0, 1, 2, 3),
    "v6 loopback": "::1",
    "v6 unspecified": "::",
    "v6 link-local": "fe80::1",
    "v6 scoped": "fe80::1%eth0",
    "v6 unique-local": "fd00::1",
    "v6 metadata": "fd00:ec2::254",
    "v6 multicast": "ff02::1",
    "v6 site-local": "fec0::1",
    "mapped loopback": "::ffff:" + LOOPBACK,
    "mapped metadata": "::ffff:a9fe:a9fe",
    "compat loopback": "::7f00:1",
    "nat64 private": "64:ff9b::a00:1",
    "nat64 metadata": "64:ff9b::a9fe:a9fe",
    "6to4 private": "2002:a00:1::1",
    "teredo": "2001:0:4136:e378:8000:63bf:3fff:fdd2",
    "documentation": "2001:db8::1",
    "not an address": "api.model.test",
}
LITERALS = ("2130706433", "0x7f.1", "017700000001", "1.2.3", "[::1]", "::1", PUBLIC_V4, HOST, "a.b-c.test")
PAIRS = (f"{LOOPBACK}:11434", "[::1]:8443", "host.docker.internal:11434", "HOST.DOCKER.INTERNAL.:1",
         "localhost:11434", "*:11434", f"{LOOPBACK}:11434-11440", f"{PUBLIC_V4}:443", "[::ffff:7f00:1]:443",
         f"{v4(169, 254, 169, 254)}:80", f"{LOOPBACK}:0", f"{LOOPBACK}:65536", f"http://{LOOPBACK}:1")


class FakeResolver:
    """Answers names from a table and counts lookups; an unknown name fails as NXDOMAIN would."""

    def __init__(self, table: dict):
        self.table, self.calls = table, []

    def __call__(self, host, port, *args, **kwargs):
        self.calls.append(host)
        answers = self.table.get(host)
        if answers is None:
            raise socket.gaierror(socket.EAI_NONAME, "not known")
        return [(socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "",
                 (a, port, 0, 0) if ":" in a else (a, port)) for a in answers]


class Sink:
    """The proxy's log stream, kept in memory."""

    def __init__(self):
        self.parts, self.lock = [], threading.Lock()

    def write(self, text: str) -> None:
        with self.lock:
            self.parts.append(text)

    def flush(self) -> None:
        pass

    def text(self) -> str:
        with self.lock:
            return "".join(self.parts)

    def lines(self) -> list:
        return self.text().splitlines()


# Certificates, made once for the module with the openssl CLI.

WORK: dict = {}


def openssl(*args: str) -> None:
    subprocess.run([OPENSSL, *args], cwd=WORK["dir"], check=True, capture_output=True, timeout=60)


def make_ca(name: str) -> None:
    openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", f"{name}.key", "-out", f"{name}.pem", "-days", "2", "-subj", f"/CN=key proxy test CA {name}",
            "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-addext", "subjectKeyIdentifier=hash")


def make_leaf(ca: str, name: str, dns: str) -> None:
    ext = Path(WORK["dir"]) / f"{name}.ext"
    ext.write_text(f"subjectAltName=DNS:{dns},IP:{LOOPBACK}\nbasicConstraints=critical,CA:FALSE\n"
                   "keyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n"
                   "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n", encoding="ascii")
    openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
            "-keyout", f"{name}.key", "-out", f"{name}.csr", "-subj", f"/CN={dns}")
    openssl("x509", "-req", "-in", f"{name}.csr", "-CA", f"{ca}.pem", "-CAkey", f"{ca}.key",
            "-set_serial", str(secrets.randbits(62) + 1), "-days", "2", "-extfile", ext.name, "-out", f"{name}.pem")


def certs() -> str:
    """The folder of two CAs (a.pem, b.pem) and leaves leaf-a (CA a), leaf-b (CA b), other-a (CA a, another name)."""
    if not OPENSSL:
        raise unittest.SkipTest(NO_OPENSSL)
    if "done" not in WORK:
        WORK["dir"] = tempfile.mkdtemp(prefix="key-proxy-tls-")
        for ca in ("a", "b"):
            make_ca(ca)
            make_leaf(ca, f"leaf-{ca}", HOST)
        make_leaf("a", "other-a", "other.model.test")
        WORK["done"] = True
    return WORK["dir"]


def tearDownModule():
    if "dir" in WORK:
        shutil.rmtree(WORK["dir"], ignore_errors=True)


# Upstreams


def read_request(sock) -> tuple:
    buf = b""
    while b"\r\n\r\n" not in buf:
        data = sock.recv(4096)
        if not data:
            return buf, b""
        buf += data
    head, _, body = buf.partition(b"\r\n\r\n")
    match = re.search(rb"(?im)^content-length:\s*(\d+)", head)
    want = int(match.group(1)) if match else 0
    while len(body) < want:
        data = sock.recv(4096)
        if not data:
            break
        body += data
    return head, body


def answer_ok(upstream, conn) -> None:
    body = b'{"ok":true}'
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                 b"Connection: keep-alive\r\nKeep-Alive: timeout=5\r\n\r\n%s" % (len(body), body))


# A ping event as model APIs send between events: the bytes after an event that push it past the proxy's fixed
# tail, which it holds back until the next read or the end.
PING = b'event: ping\ndata: {"type": "ping"}\n\n'


def answer_stream(upstream, conn) -> None:
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\nevent: one\n\n" + PING)
    upstream.release.wait(10)
    conn.sendall(b"event: two\n\n")


def answer_nothing(upstream, conn) -> None:
    pass


def sent_key(upstream) -> bytes:
    """The key the proxy put in the last request, as an upstream that echoes it would read it."""
    return re.search(rb"(?im)^(?:x-api-key|authorization): (?:Bearer )?(\S+)\r$", upstream.requests[-1][0]).group(1)


def answer_redirect(upstream, conn) -> None:
    key = sent_key(upstream)
    conn.sendall(b"HTTP/1.1 302 Found %s\r\nLocation: https://other.model.test/?k=%s\r\nRefresh: 0; url=/%s\r\n"
                 b"Content-Length: %d\r\n\r\n%s" % (key, key, key, len(key), key))


def answer_echo_error(upstream, conn) -> None:
    key = sent_key(upstream)
    body = b'{"error":"invalid key %s","hint":"%s"}' % (key, key[::-1])
    conn.sendall(b"HTTP/1.1 401 bad key %s\r\nX-Echo: %s\r\nContent-Type: application/json\r\n"
                 b"Content-Length: %d\r\n\r\n%s" % (key, key, len(body), body))


def answer_echo_split(upstream, conn) -> None:
    """A streamed answer that echoes the key cut across two writes, the second only after `release`."""
    key = sent_key(upstream)
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\nevent: one\n\n%sdata: %s"
                 % (PING, key[:7]))
    upstream.release.wait(10)
    conn.sendall(b"%s\n\n" % key[7:])


def answer_gzip(upstream, conn) -> None:
    body = gzip.compress(b'{"error":"invalid key %s"}' % sent_key(upstream))
    conn.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Encoding: gzip\r\nContent-Length: %d\r\n\r\n%s"
                 % (len(body), body))


def json_error(status: bytes, body: bytes, extra: bytes = b"") -> bytes:
    return (b"HTTP/1.1 %s\r\nContent-Type: application/json\r\n%sContent-Length: %d\r\n\r\n%s"
            % (status, extra, len(body), body))


def u_escaped(text: bytes) -> bytes:
    """Every character of text as a JSON \\uXXXX escape."""
    return b"".join(b"\\u%04x" % c for c in text)


def answer_escaped_key(upstream, conn) -> None:
    """A 400 that echoes the key JSON-escaped: once as json.dumps writes it (\\" and \\\\), once all in \\u escapes."""
    key = sent_key(upstream).decode("ascii")
    body = b'{"type":"error","error":{"type":"invalid_request_error","message":"bad key %s","hint":"%s"}}' % (
        json.dumps(key)[1:-1].encode("ascii"), u_escaped(key.encode("ascii")))
    conn.sendall(json_error(b"400 Bad Request", body))


def answer_key_as_name(upstream, conn) -> None:
    key = sent_key(upstream)
    body = b'{"error":{"%s":"unknown","%s-name":{"x":1}}}' % (key, u_escaped(key[:4]) + key[4:])
    conn.sendall(json_error(b"400 Bad Request", body))


def answer_plain_500(upstream, conn) -> None:
    body = b"<html><body>internal error for key %s</body></html>\n" % sent_key(upstream)
    conn.sendall(b"HTTP/1.1 500 Internal Server Error\r\nContent-Type: text/html\r\nContent-Length: %d\r\n\r\n%s"
                 % (len(body), body))


def answer_huge_error(upstream, conn) -> None:
    body = b'{"error":{"message":"%s","key":"%s"}}' % (b"x" * (70 * 1024), sent_key(upstream))
    conn.sendall(json_error(b"503 Service Unavailable", body,
                            b"Retry-After: 7\r\nX-Should-Retry: true\r\nX-Upstream-Detail: dropped\r\n"))


def answer_bad_utf8_error(upstream, conn) -> None:
    conn.sendall(json_error(b"400 Bad Request", b'{"error":"bad \xff\xfe %s"}' % sent_key(upstream)))


RATE_LIMITED = {"type": "error", "error": {"type": "rate_limit_error",
                                           "message": "Number of request tokens has exceeded your rate limit."}}


def answer_rate_limited(upstream, conn) -> None:
    conn.sendall(json_error(b"429 Too Many Requests", json.dumps(RATE_LIMITED).encode("ascii"),
                            b"Retry-After: 30\r\n"))


def answer_ends_in_a_key_prefix(upstream, conn) -> None:
    body = b"data: done\n\n" + sent_key(upstream)[:3]
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nContent-Length: %d\r\n\r\n%s"
                 % (len(body), body))


def chunked(*parts: bytes, ext: bytes = b"") -> list:
    """Each part as one chunk (size line with an optional extension), then the last chunk and a trailer."""
    return [b"%x%s\r\n%s\r\n" % (len(part), ext, part) for part in parts] + [b"0\r\nX-Trailer: t\r\n\r\n"]


def send_slowly(conn, pieces) -> None:
    """Each piece in its own write, apart in time, so the proxy reads them apart."""
    for piece in pieces:
        conn.sendall(piece)
        time.sleep(0.05)


CHUNKED_HEAD = b"HTTP/1.1 401 Unauthorized\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n"


def answer_key_in_two_chunks(upstream, conn) -> None:
    key = sent_key(upstream)
    send_slowly(conn, [CHUNKED_HEAD, *chunked(b'{"error":"invalid key ' + key[:7], key[7:] + b'"}')])


def answer_key_across_a_size_line(upstream, conn) -> None:
    """The key cut by a chunk-size line, which itself comes in two writes, with a chunk extension."""
    key = sent_key(upstream)
    first, second, last = chunked(b'{"error":"' + key[:5], key[5:] + b'"}', ext=b";x=y")
    size_line_end = second.index(b"\r\n") + 2
    send_slowly(conn, [CHUNKED_HEAD + first + second[:1], second[1:size_line_end], second[size_line_end:], last])


def answer_escape_in_two_chunks(upstream, conn) -> None:
    """A \\u escaped key in a chunked 401, with the chunk boundary inside one escape."""
    body = b'{"error":"bad key %s"}' % u_escaped(sent_key(upstream))
    cut = body.index(b"\\u") + 4
    send_slowly(conn, [CHUNKED_HEAD, *chunked(body[:cut], body[cut:])])


def answer_bad_coding(upstream, conn) -> None:
    conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: gzip, chunked\r\n\r\n" + b"".join(chunked(b"x")))


def answer_bad_chunk(upstream, conn) -> None:
    send_slowly(conn, [b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n", b"3\r\none\r\nzz\r\nmore\r\n"])


EARLY_HINTS = b"HTTP/1.1 103 Early Hints\r\nLink: </style.css>; rel=preload\r\n\r\n"


def answer_hints_then_redirect(upstream, conn) -> None:
    key = sent_key(upstream)
    send_slowly(conn, [EARLY_HINTS, b"HTTP/1.1 302 Found\r\nLocation: https://other.model.test/?k=%s\r\n"
                                    b"Content-Length: %d\r\n\r\n%s" % (key, len(key), key)])


def answer_hints_then_gzip(upstream, conn) -> None:
    body = gzip.compress(b'{"error":"invalid key %s"}' % sent_key(upstream))
    conn.sendall(EARLY_HINTS + b"HTTP/1.1 400 Bad Request\r\nContent-Encoding: gzip\r\nContent-Length: %d\r\n\r\n%s"
                 % (len(body), body))


def answer_continue_then_ok(upstream, conn) -> None:
    conn.sendall(b"HTTP/1.1 100 Continue\r\n\r\n" + EARLY_HINTS)
    answer_ok(upstream, conn)


def answer_switching(upstream, conn) -> None:
    conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n")


class Upstream:
    """A loopback server: TLS with a test certificate (or plain bytes, no TLS, when leaf is None). It records each
    request head and body and the SNI name, then answers with `answer`."""

    def __init__(self, leaf: str | None = None, answer=answer_ok):
        self.answer, self.requests, self.sni, self.connections = answer, [], [], 0
        self.release, self.context = threading.Event(), None
        if leaf:
            self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.context.load_cert_chain(f"{leaf}.pem", f"{leaf}.key")
            self.context.sni_callback = lambda sock, name, ctx: self.sni.append(name)
        self.sock = socket.socket()
        self.sock.bind((LOOPBACK, 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        conn.settimeout(10)
        try:
            if self.context is None:
                conn.sendall(b"this is no TLS server\r\n\r\n")
                return
            conn = self.context.wrap_socket(conn, server_side=True)
            self.requests.append(read_request(conn))
            self.answer(self, conn)
        except OSError:
            pass
        finally:
            conn.close()

    def close(self):
        self.release.set()
        self.sock.close()


# Client side


def request(method: str, target: str, headers=(), body: bytes = b"") -> bytes:
    names = {name.lower() for name, _ in headers}
    lines = [f"{method} {target} HTTP/1.1"] + ([] if "host" in names else ["Host: 127.0.0.1:8080"])
    lines += [f"{name}: {value}" for name, value in headers]
    if body or method == "POST":
        lines.append(f"Content-Length: {len(body)}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + body


def status_of(reply: bytes) -> int:
    parts = reply.split(b" ", 2)
    return int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0


def header_list(head: bytes) -> list:
    lines = head.decode("latin-1").split("\r\n")[1:]
    return [(name.strip().lower(), value.strip()) for name, _, value in (line.partition(":") for line in lines)]


def read_all(sock) -> bytes:
    buf = b""
    try:
        while True:
            data = sock.recv(65536)
            if not data:
                return buf
            buf += data
    except OSError:
        return buf


def core_limit(pid: int) -> tuple:
    for line in Path(f"/proc/{pid}/limits").read_text(encoding="ascii").splitlines():
        if line.startswith("Max core file size"):
            return tuple(line.split()[4:6])
    return ()


def wait_until(check, wait: float = 10.0) -> bool:
    deadline = time.time() + wait
    while time.time() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return False


class Spawned:
    """key_proxy.py run from its text with `python3 -I -c`, as team runs it, with its stderr read line by line."""

    def __init__(self, args: list, env: dict | None = None, preexec=None, isolated: bool = True):
        source = (HERE / "key_proxy.py").read_text(encoding="utf-8")
        self.cwd = tempfile.mkdtemp(prefix="key-proxy-run-")
        launch = ["-I", "-c", source] if isolated else [str(HERE / "key_proxy.py")]
        self.proc = subprocess.Popen(
            [sys.executable, *launch, *args], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, cwd=self.cwd, env=env or {"PATH": os.environ.get("PATH", "")},
            preexec_fn=preexec)
        self.pid, self.lines, self.seen = self.proc.pid, queue.Queue(), []
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for raw in self.proc.stderr:
            line = raw.decode("utf-8", "replace")
            self.seen.append(line)
            self.lines.put(line)
        self.lines.put(None)

    def send(self, data: bytes) -> None:
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def wait_line(self, needle: str, wait: float = 10.0) -> str:
        deadline = time.time() + wait
        while time.time() < deadline:
            try:
                line = self.lines.get(timeout=max(0.01, deadline - time.time()))
            except queue.Empty:
                break
            if line is None:
                break
            if needle in line:
                return line
        return ""

    def end(self, wait: float = 10.0) -> int:
        """Close standard input (its EOF ends the proxy) and return the exit code."""
        with contextlib.suppress(OSError):
            self.proc.stdin.close()
        try:
            return self.proc.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            return -1

    def stderr(self) -> str:
        wait_until(lambda: self.proc.poll() is not None, 5)
        time.sleep(0.05)
        return "".join(self.seen)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        for stream in (self.proc.stdin, self.proc.stderr):
            with contextlib.suppress(OSError):
                stream.close()
        shutil.rmtree(self.cwd, ignore_errors=True)


class KeyProxyTest(unittest.TestCase):
    def setUp(self):
        self.sink, self.dialed = Sink(), []

    # Helpers

    def upstream(self, leaf: str | None = "leaf-a", answer=answer_ok) -> Upstream:
        up = Upstream(os.path.join(certs(), leaf) if leaf else None, answer)
        self.addCleanup(up.close)
        return up

    def start(self, routes=ROUTES, table=None, upstream: Upstream | None = None, ca: str | None = None,
              private=(), max_requests=None, resolve=None, connect=None, keys=None) -> kp.KeyProxy:
        self.resolver = FakeResolver({HOST: [PUBLIC_V4]} if table is None else table)

        def fake_connect(family, sockaddr, timeout):
            # Record the checked address the proxy asks for; a loopback pair is reached as it is, any other
            # address is sent to the local upstream instead.
            self.dialed.append(tuple(sockaddr[:2]))
            if upstream is None:
                raise ConnectionRefusedError("no upstream in this test")
            target = sockaddr[:2] if sockaddr[0] == LOOPBACK else (LOOPBACK, upstream.port)
            return socket.create_connection(target, timeout=timeout)

        context = kp.tls_context(os.path.join(certs(), f"{ca}.pem") if ca else None)
        keys = dict(KEYS if keys is None else keys)
        proxy = kp.KeyProxy([kp.parse_route(r) for r in routes], keys, context, private=kp.Private(private),
                            max_requests=max_requests, log=self.sink, resolve=resolve or self.resolver,
                            connect=connect or fake_connect, idle_timeout=5.0, connect_timeout=5.0,
                            upstream_timeout=10.0, max_conns=8)
        proxy.bind(LOOPBACK, 0)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        self.addCleanup(proxy.close)
        self.proxy = proxy
        return proxy

    def client(self) -> socket.socket:
        sock = socket.create_connection((LOOPBACK, self.proxy.port), timeout=10)
        self.addCleanup(sock.close)
        return sock

    def exchange(self, raw: bytes) -> bytes:
        sock = self.client()
        sock.sendall(raw)
        return read_all(sock)

    def spawn(self, args: list, env: dict | None = None, preexec=None, isolated: bool = True) -> Spawned:
        proc = Spawned(args, env, preexec, isolated)
        self.addCleanup(proc.close)
        return proc

    def assert_no_key(self, text) -> None:
        text = text.decode("latin-1") if isinstance(text, bytes) else text
        for value in KEYS.values():
            self.assertNotIn(value, text)
        self.assertNotIn("Traceback", text)

    def log_line(self, needle: str) -> str:
        wait_until(lambda: any(needle in line for line in self.sink.lines()), 5)
        return next((line for line in self.sink.lines() if needle in line), "")

    # Routing and the key

    def test_route_replaces_the_dummy_x_api_key_with_the_real_one(self):
        up = self.upstream()
        self.start(upstream=up, ca="a")
        headers = [("Host", "evil.example"), ("x-api-key", DUMMY), ("Authorization", f"Bearer {DUMMY}"),
                   ("Proxy-Authorization", "Basic d291Zg=="), ("Connection", "keep-alive, X-Drop"), ("X-Drop", "1"),
                   ("Keep-Alive", "timeout=5"), ("anthropic-version", "2023-06-01")]
        reply = self.exchange(request("POST", "/anthropic/v1/messages?beta=true", headers, b'{"model":"m"}'))
        self.assertEqual(status_of(reply), 200, reply)
        self.assertTrue(reply.endswith(b'{"ok":true}'))
        self.assertIn(b"Connection: close", reply)
        self.assertEqual(len(up.requests), 1)
        head, body = up.requests[0]
        self.assertTrue(head.startswith(b"POST /v1/messages?beta=true HTTP/1.1\r\n"), head)
        self.assertEqual(body, b'{"model":"m"}')
        got = header_list(head)
        self.assertEqual([v for n, v in got if n == "x-api-key"], [KEYS["ANTHROPIC_API_KEY"]])
        self.assertEqual([v for n, v in got if n == "host"], [HOST])
        self.assertEqual([v for n, v in got if n == "connection"], ["close"])
        self.assertIn(("anthropic-version", "2023-06-01"), got)
        for name in ("authorization", "proxy-authorization", "x-drop", "keep-alive"):
            self.assertNotIn(name, [n for n, _ in got])
        self.assertNotIn(DUMMY.encode(), head)
        self.assertEqual(up.sni, [HOST])
        self.assertEqual(self.dialed, [(PUBLIC_V4, 443)])
        self.assertEqual(self.resolver.calls, [HOST])
        self.assert_no_key(reply)
        line = self.log_line("status=200")
        self.assertRegex(line, r"route=/anthropic path=/v1/messages method=POST status=200 reason=ok "
                               r"bytes_out=13 bytes_in=\d+ ms=\d+$")
        self.assertNotIn("beta", self.sink.text())
        self.assert_no_key(self.sink.text())

    def test_route_replaces_a_bearer_token(self):
        up = self.upstream()
        self.start(upstream=up, ca="a")
        headers = [("Authorization", f"Bearer {DUMMY}"), ("X-Api-Key", DUMMY), ("Content-Type", "application/json")]
        reply = self.exchange(request("POST", "/openai/v1/responses", headers, b"{}"))
        self.assertEqual(status_of(reply), 200, reply)
        got = header_list(up.requests[0][0])
        self.assertEqual([v for n, v in got if n == "authorization"], [f"Bearer {KEYS['OPENAI_API_KEY']}"])
        self.assertNotIn("x-api-key", [n for n, _ in got])
        self.assertIn(("content-type", "application/json"), got)
        self.assertNotIn(DUMMY.encode(), up.requests[0][0])
        self.assert_no_key(reply)
        self.assert_no_key(self.sink.text())

    def test_a_second_request_on_the_connection_is_not_forwarded(self):
        up = self.upstream()
        self.start(upstream=up, ca="a")
        first = request("GET", "/anthropic/v1/models", [("x-api-key", DUMMY)])
        second = request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}")
        reply = self.exchange(first + second)
        self.assertEqual(status_of(reply), 200)
        self.assertEqual(reply.count(b"HTTP/1.1 "), 1)
        self.assertEqual(len(up.requests), 1)
        self.assertTrue(up.requests[0][0].startswith(b"GET /v1/models HTTP/1.1"))

    def test_an_unknown_prefix_is_refused_404_and_logged(self):
        self.start()
        for target in ("/nope/v1/messages", "/anthropicx/v1/messages", "/v1/messages", "/", "/openai2/v1/responses",
                       "/anthropi", "/Anthropic/v1/messages"):
            with self.subTest(target=target):
                reply = self.exchange(request("POST", target, [("x-api-key", DUMMY)], b"{}"))
                self.assertEqual(status_of(reply), 404)
                self.assert_no_key(reply)
        lines = [line for line in self.sink.lines() if "status=404" in line]
        self.assertEqual(len(lines), 7)
        for line in lines:
            self.assertRegex(line, r" route=- path=- method=POST status=404 reason=no-route bytes_out=0 bytes_in=0 ")
        self.assertNotIn("nope", self.sink.text())
        self.assertEqual(self.resolver.calls, [])
        self.assertEqual(self.dialed, [])

    def test_a_path_outside_the_routes_allow_set_is_refused_403(self):
        self.start()
        for target in ("/anthropic/v1/files", "/anthropic/v1/messagesx", "/anthropic/v1", "/anthropic",
                       "/openai/v1/responses2", "/openai/v1/files"):
            with self.subTest(target=target):
                self.assertEqual(status_of(self.exchange(request("GET", target))), 403)
        self.assertIn("route=/anthropic path=- method=GET status=403 reason=path", self.sink.text())
        self.assertEqual(self.resolver.calls, [])

    def test_path_tricks_and_other_request_targets_are_refused(self):
        self.start()
        for target in (f"http://{HOST}/anthropic/v1/messages", f"https://{HOST}/v1/messages", "*",
                       "//anthropic/v1/messages", "/anthropic/../openai/v1/responses",
                       "/anthropic/v1/messages/../../openai", "/anthropic/v1/./messages", "/anthropic%2fv1/messages",
                       "/anthropic/v1%2Fmessages", "/anthropic/v1/%2e%2e/models", "/anthropic\\v1\\messages",
                       "/anthropic//v1/messages", "/anthropic/v1/messages#x"):
            with self.subTest(target=target):
                reply = self.exchange(request("GET", target, [("x-api-key", DUMMY)]))
                self.assertEqual(status_of(reply), 400, target)
        self.assertEqual(self.resolver.calls, [])
        self.assertEqual(self.dialed, [])

    def test_put_delete_and_connect_on_the_key_port_are_refused_405(self):
        self.start()
        cases = [("PUT", "/anthropic/v1/messages"), ("DELETE", "/anthropic/v1/messages"), ("CONNECT", f"{HOST}:443"),
                 ("PATCH", "/anthropic/v1/messages"), ("HEAD", "/anthropic/v1/models"), ("OPTIONS", "*"),
                 ("TRACE", "/anthropic/v1/models"), ("BREW", "/anthropic/v1/models")]
        for method, target in cases:
            with self.subTest(method=method):
                reply = self.exchange(request(method, target, [("x-api-key", DUMMY)]))
                self.assertEqual(status_of(reply), 405)
        for method in ("PUT", "DELETE", "CONNECT"):
            self.assertIn(f"route=- path=- method={method} status=405 reason=method", self.sink.text())
        self.assertIn("method=- status=405", self.sink.text())
        self.assertEqual(self.resolver.calls, [])
        self.assertEqual(self.dialed, [])

    # Keys, logs and the process

    def test_keys_come_from_stdin_only_and_eof_ends_the_proxy(self):
        name, value = "ANTHROPIC_API_KEY", KEYS["ANTHROPIC_API_KEY"]
        args = ["--key-port", "0", "--route", ROUTES[0]]
        env = {"PATH": os.environ.get("PATH", ""), name: value}
        only_env = self.spawn(args, env=env)  # the key in the environment and another on stdin: refused
        only_env.send(b"OTHER_KEY=other-test-value\n\n")
        self.assertEqual(only_env.end(), 2)
        self.assertIn(f"no value for {name}", only_env.stderr())
        self.assertNotIn("listening", only_env.stderr())
        cut = self.spawn(args)  # standard input ends before the empty line
        cut.send(f"{name}={value}\n".encode())
        self.assertEqual(cut.end(), 2)
        self.assertIn("ended before the empty line", cut.stderr())
        bad = self.spawn(args)  # a line that is not NAME=value is refused without quoting it
        bad.send(f"just {value}\n\n".encode())
        self.assertEqual(bad.end(), 2)
        self.assertIn("line 1 is not NAME=value", bad.stderr())
        for proc in (only_env, cut, bad):
            self.assert_no_key(proc.stderr())
        good = self.spawn(args)
        good.send(KEY_LINES)
        self.assertRegex(good.wait_line("listening"), r"^key-proxy: listening on 127\.0\.0\.1:\d+, 1 routes\n$")
        time.sleep(0.3)
        self.assertIsNone(good.proc.poll(), "the proxy must stay up while its standard input is open")
        if os.path.exists(f"/proc/{good.pid}/environ"):
            for where in ("cmdline", "environ"):
                with contextlib.suppress(PermissionError):  # environ: the proxy is not dumpable, none may read it
                    self.assertNotIn(value.encode(), Path(f"/proc/{good.pid}/{where}").read_bytes())
        start = time.monotonic()
        self.assertEqual(good.end(), 0)
        self.assertLess(time.monotonic() - start, 5)
        self.assert_no_key(good.stderr())

    def test_a_key_from_stdin_reaches_the_upstream_through_the_test_seam(self):
        tls = certs()
        up = self.upstream()
        route = f"/m={LOOPBACK}:{up.port},x-api-key,ANTHROPIC_API_KEY,/v1"
        proc = self.spawn(["--key-port", "0", "--route", route, "--private", f"{LOOPBACK}:{up.port}",
                           "--ca-file", os.path.join(tls, "a.pem")])
        proc.send(KEY_LINES)
        line = proc.wait_line("listening")
        self.assertIn("1 private pairs, 1 added CA", line)
        port = int(re.search(r":(\d+),", line).group(1))
        with socket.create_connection((LOOPBACK, port), timeout=10) as sock:
            sock.sendall(request("POST", "/m/v1/messages", [("x-api-key", DUMMY)], b"{}"))
            self.assertEqual(status_of(read_all(sock)), 200)
        got = header_list(up.requests[0][0])
        self.assertIn(("x-api-key", KEYS["ANTHROPIC_API_KEY"]), got)
        self.assertIn(("host", f"{LOOPBACK}:{up.port}"), got)
        self.assertEqual(proc.end(), 0)
        self.assertIn("route=/m path=/v1 method=POST status=200 reason=ok", proc.stderr())
        self.assert_no_key(proc.stderr())

    def test_no_key_value_in_the_log_or_in_an_error_reply(self):
        plain = self.upstream(leaf=None)  # answers bytes that are no TLS: the handshake fails

        def boom_resolve(host, *args, **kwargs):
            raise RuntimeError(f"resolver failed with {KEYS['ANTHROPIC_API_KEY']} in its message")

        def boom_connect(family, sockaddr, timeout):
            raise ValueError(f"connect failed quoting x-api-key: {KEYS['ANTHROPIC_API_KEY']}")

        good = request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}")
        cases = [
            ("no answer from the resolver", dict(table={}), good, 502),
            ("connect refused", dict(), good, 502),
            ("no TLS upstream", dict(upstream=plain), good, 502),
            ("bad header value", dict(), request("GET", "/anthropic/v1/models", [("x-api-key", "a\x01b")]), 400),
            ("bad header name", dict(), b"GET /anthropic/v1/models HTTP/1.1\r\nbad name: x\r\n\r\n", 400),
            ("bad length", dict(), b"POST /anthropic/v1/messages HTTP/1.1\r\nContent-Length: 1x\r\n\r\n", 400),
            ("traceback in the resolver", dict(resolve=boom_resolve), good, 502),
            ("traceback in connect", dict(connect=boom_connect), good, 502),
        ]
        if OPENSSL:
            cases.append(("upstream closes without an answer",
                          dict(upstream=self.upstream(answer=answer_nothing), ca="a"), good, 502))
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            for name, options, raw, want in cases:
                with self.subTest(case=name):
                    self.start(**options)
                    reply = self.exchange(raw)
                    self.assertEqual(status_of(reply), want, reply)
                    self.assert_no_key(reply)
                    self.assertTrue(reply.endswith(b"\r\n\r\n"), "an error reply has no body")
        self.assertIn("reason=internal", self.sink.text())
        self.assertIn("reason=tls", self.sink.text())
        self.assert_no_key(self.sink.text())
        self.assertEqual(stderr.getvalue(), "")
        self.assert_no_key(self.spawned_failures(plain))

    def spawned_failures(self, plain: Upstream) -> str:
        """The stderr of a spawned proxy after an upstream that is no TLS server and a bad request."""
        route = f"/m={LOOPBACK}:{plain.port},authorization,OPENAI_API_KEY"
        proc = self.spawn(["--key-port", "0", "--route", route, "--private", f"{LOOPBACK}:{plain.port}"])
        proc.send(KEY_LINES)
        port = int(re.search(r":(\d+),", proc.wait_line("listening")).group(1))
        for raw in (request("POST", "/m/v1", [("Authorization", f"Bearer {DUMMY}")], b"{}"),
                    b"GET /m/v1 HTTP/1.1\r\nX: \x7f\r\n\r\n", b"\x16\x03\x01garbage\r\n\r\n"):
            with socket.create_connection((LOOPBACK, port), timeout=10) as sock:
                sock.sendall(raw)
                self.assert_no_key(read_all(sock))
        self.assertEqual(proc.end(), 0)
        text = proc.stderr()
        self.assertIn("reason=tls", text)
        return text

    def test_a_streamed_response_reaches_the_client_before_it_ends(self):
        up = self.upstream(answer=answer_stream)
        self.start(upstream=up, ca="a")
        sock = self.client()
        sock.sendall(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        got = b""
        while b"event: one" not in got:
            data = sock.recv(4096)
            self.assertTrue(data, "the first event must arrive while the upstream still holds the second")
            got += data
        self.assertFalse(up.release.is_set())
        self.assertNotIn(b"event: two", got)
        up.release.set()
        got += read_all(sock)
        self.assertTrue(got.endswith(b"event: one\n\n" + PING + b"event: two\n\n"))

    # What the upstream answers

    def assert_no_echo(self, text) -> None:
        """No key and no piece of one cut across two reads."""
        self.assert_no_key(text)
        text = text.decode("latin-1") if isinstance(text, bytes) else text
        for value in KEYS.values():
            self.assertNotIn(value[:7], text)

    def test_a_redirect_from_upstream_is_not_passed_on(self):
        up = self.upstream(answer=answer_redirect)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 502, reply)
        self.assertEqual(len(up.requests), 1)
        self.assert_no_echo(reply)
        self.assertNotIn(b"other.model.test", reply)
        self.assertNotIn(b"Location", reply)
        self.assertTrue(reply.endswith(b"\r\n\r\n"), "a refused redirect has no body")
        self.assertIn("status=502 reason=redirect", self.sink.text())

    def test_an_upstream_error_that_echoes_the_key_is_passed_on_without_it(self):
        up = self.upstream(answer=answer_echo_error)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 401, reply)
        self.assert_no_echo(reply)
        head, _, body = reply.partition(b"\r\n\r\n")
        self.assertTrue(head.startswith(b"HTTP/1.1 401 Unauthorized\r\n"), head)
        self.assertIn(b'{"error":"invalid key ', body)
        self.assertTrue(body.endswith(b'"}'), body)
        self.assertEqual(self.framed(reply), body)
        self.assertIn("status=401 reason=ok", self.sink.text())
        self.assert_no_key(self.sink.text())

    def test_a_streamed_echo_of_the_key_cut_across_reads_is_masked(self):
        up = self.upstream(answer=answer_echo_split)
        self.start(upstream=up, ca="a")
        sock = self.client()
        sock.sendall(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        got = b""
        while b"event: one\n\n" not in got:
            data = sock.recv(4096)
            self.assertTrue(data, "the first event must arrive while the upstream still holds the rest")
            got += data
        self.assertFalse(up.release.is_set())
        up.release.set()
        got += read_all(sock)
        self.assertTrue(got.endswith(b"\n\n"), got)
        self.assert_no_echo(got)

    def test_an_encoded_upstream_answer_is_refused_and_identity_is_asked(self):
        up = self.upstream(answer=answer_gzip)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages",
                                      [("x-api-key", DUMMY), ("Accept-Encoding", "gzip, br")], b"{}"))
        self.assertEqual(status_of(reply), 502, reply)
        self.assertEqual([v for n, v in header_list(up.requests[0][0]) if n == "accept-encoding"], ["identity"])
        self.assertIn("status=502 reason=encoding", self.sink.text())

    def unframed(self, reply: bytes) -> bytes:
        """The body of an answer the proxy passed on: no Content-Length or Transfer-Encoding, ended by the close."""
        head, _, body = reply.partition(b"\r\n\r\n")
        self.assertEqual([v for n, v in header_list(head) if n in ("content-length", "transfer-encoding")], [], head)
        self.assertIn(("connection", "close"), header_list(head))
        return body

    def framed(self, reply: bytes) -> bytes:
        """The body of a non-2xx answer: buffered, with its own Content-Length and no Transfer-Encoding."""
        head, _, body = reply.partition(b"\r\n\r\n")
        fields = header_list(head)
        self.assertEqual([v for n, v in fields if n in ("content-length", "transfer-encoding")], [str(len(body))], head)
        self.assertIn(("connection", "close"), fields)
        return body

    def test_a_key_split_across_two_chunks_is_masked_in_the_decoded_body(self):
        up = self.upstream(answer=answer_key_in_two_chunks)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 401, reply)
        body = self.framed(reply)
        key = KEYS["ANTHROPIC_API_KEY"]
        self.assertEqual(body, b'{"error":"invalid key ' + b"*" * len(key) + b'"}')
        self.assert_no_echo(reply)
        self.assertIn("status=401 reason=ok", self.sink.text())

    def test_a_key_split_across_a_chunk_size_line_is_masked(self):
        up = self.upstream(answer=answer_key_across_a_size_line)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 401, reply)
        key = KEYS["ANTHROPIC_API_KEY"]
        self.assertEqual(self.framed(reply), b'{"error":"' + b"*" * len(key) + b'"}')
        self.assertNotIn(b"X-Trailer", reply)
        self.assert_no_echo(reply)

    def test_a_transfer_coding_other_than_chunked_is_refused_502(self):
        up = self.upstream(answer=answer_bad_coding)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 502, reply)
        self.assertIn("status=502 reason=transfer-coding", self.sink.text())

    def test_a_bad_chunk_size_line_ends_the_answer_there(self):
        up = self.upstream(answer=answer_bad_chunk)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 200, reply)
        self.assertEqual(self.unframed(reply), b"one")
        self.assertEqual(reply.count(b"HTTP/1.1 "), 1)
        self.assertIn("status=200 reason=bad-chunked", self.log_line("reason=bad-chunked"))

    def test_a_103_then_a_302_is_refused_as_a_redirect(self):
        up = self.upstream(answer=answer_hints_then_redirect)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 502, reply)
        self.assertEqual(reply.count(b"HTTP/1.1 "), 1, reply)
        self.assertNotIn(b"other.model.test", reply)
        self.assertNotIn(b"Early Hints", reply)
        self.assert_no_echo(reply)
        self.assertIn("status=502 reason=redirect", self.sink.text())

    def test_a_103_then_a_gzip_answer_is_refused_as_encoded(self):
        up = self.upstream(answer=answer_hints_then_gzip)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 502, reply)
        self.assertEqual(reply.count(b"HTTP/1.1 "), 1, reply)
        self.assertIn("status=502 reason=encoding", self.sink.text())

    def test_100_and_103_heads_are_dropped_and_the_final_one_passed_on(self):
        up = self.upstream(answer=answer_continue_then_ok)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 200, reply)
        self.assertEqual(reply.count(b"HTTP/1.1 "), 1, reply)
        self.assertEqual(self.unframed(reply), b'{"ok":true}')

    def test_a_101_switching_protocols_is_refused_502(self):
        up = self.upstream(answer=answer_switching)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("GET", "/openai/v1/responses", [("Authorization", f"Bearer {DUMMY}"),
                                                                       ("Connection", "Upgrade"),
                                                                       ("Upgrade", "websocket")]))
        self.assertEqual(status_of(reply), 502, reply)
        self.assertNotIn(b"websocket", reply.lower())
        self.assertEqual([v for n, v in header_list(up.requests[0][0]) if n in ("upgrade", "connection")],
                         ["close"])
        self.assertIn("status=502 reason=upgrade", self.sink.text())

    def test_the_proxys_own_refusals_say_not_to_retry_and_502_does_not(self):
        self.start(max_requests=1)
        cases = [(404, request("GET", "/nope")), (405, request("PUT", "/anthropic/v1/messages")),
                 (403, request("GET", "/anthropic/v1/files")), (400, request("GET", "/anthropic/../x")),
                 (502, request("POST", "/anthropic/v1/messages", body=b"{}")),
                 (429, request("POST", "/anthropic/v1/messages", body=b"{}"))]
        for status, raw in cases:
            with self.subTest(status=status):
                reply = self.exchange(raw)
                self.assertEqual(status_of(reply), status, reply)
                retry = [v for n, v in header_list(reply.partition(b"\r\n\r\n")[0]) if n == "x-should-retry"]
                self.assertEqual(retry, [] if status == 502 else ["false"])

    def test_the_mask_catches_encoded_forms_of_a_key_fed_byte_by_byte(self):
        key = "real/test+value=0003"
        mask = kp.ResponseMask([key])
        stream = (b"a " + key.encode() + b" b " + key.replace("/", "%2F").replace("+", "%2B").replace("=", "%3D")
                  .encode() + b" c " + key.replace("/", "\\/").encode() + b" end\n")
        out = b"".join(mask.feed(stream[i:i + 1]) for i in range(len(stream))) + mask.flush()
        self.assertEqual(len(out), len(stream))
        self.assertTrue(out.startswith(b"a ") and out.endswith(b" end\n"), out)
        for form in (b"real/test", b"real%2Ftest", b"real\\/test", b"0003"):
            self.assertNotIn(form, out)
        events = b"event: one\n\n" * 4
        tail = len(key.replace("/", "%2F").replace("+", "%2B").replace("=", "%3D")) - 1  # the longest form, less 1
        self.assertEqual(mask.feed(events), events[:-tail], "a fixed tail is held, newline or not")
        self.assertEqual(mask.flush(), events[-tail:])

    def released(self, mask: kp.ResponseMask, reads: list) -> list:
        return [mask.feed(read) for read in reads] + [mask.flush()]

    def test_the_mask_holds_a_fixed_tail_whatever_the_content(self):
        key = KEYS["ANTHROPIC_API_KEY"].encode("ascii")
        tail = max(len(value) for value in KEYS.values()) - 1
        lead = b"event: one\n\n" + PING
        with_prefix = [lead, b"data: " + key[:9]]
        without = [lead, b"data: " + b"x" * 9]
        got, other = self.released(kp.ResponseMask(KEYS.values()), with_prefix), \
            self.released(kp.ResponseMask(KEYS.values()), without)
        self.assertEqual([len(part) for part in got], [len(part) for part in other])
        self.assertEqual(got[:-1], other[:-1], "what is released before the end does not depend on the tail")
        self.assertEqual([len(part) for part in got[:-1]], [len(lead) - tail, len(with_prefix[1])])
        self.assertEqual(b"".join(got), b"".join(with_prefix), "the tail is released at the end as it is")
        split = [lead, b"data: " + key[:9], key[9:20], key[20:] + b"\n\n"]
        out = self.released(kp.ResponseMask(KEYS.values()), split)
        self.assertEqual(b"".join(out), lead + b"data: " + b"*" * len(key) + b"\n\n")
        fed = released = 0
        for read, part in zip(split, out):
            fed, released = fed + len(read), released + len(part)
            self.assertEqual(released, max(0, fed - tail), "after each read all but the fixed tail is released")

    def error_reply(self, answer, keys=None) -> tuple:
        up = self.upstream(answer=answer)
        self.start(upstream=up, ca="a", keys=keys)
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.addCleanup(self.framed, reply)  # checked after the test's own assertions
        return reply, reply.partition(b"\r\n\r\n")[2]

    def test_a_json_escaped_key_in_a_400_is_masked_after_decoding(self):
        key = 'real-quote"slash\\test-0005'
        reply, body = self.error_reply(answer_escaped_key, {**KEYS, "ANTHROPIC_API_KEY": key})
        self.assertEqual(status_of(reply), 400, reply)
        error = json.loads(body)["error"]
        self.assertEqual(error["message"], "bad key " + "*" * len(key))
        self.assertEqual(error["hint"], "*" * len(key))
        self.assertEqual(error["type"], "invalid_request_error")
        for form in (key, json.dumps(key)[1:-1], "real-quote", "\\u0072\\u0065\\u0061\\u006c"):
            self.assertNotIn(form.encode("ascii"), reply)
        self.assertIn("status=400 reason=ok", self.log_line("status=400"))

    def test_a_key_as_a_member_name_is_masked(self):
        reply, body = self.error_reply(answer_key_as_name)
        key = KEYS["ANTHROPIC_API_KEY"]
        self.assertEqual(json.loads(body), {"error": {"*" * len(key): "unknown", "*" * len(key) + "-name": {"x": 1}}})
        self.assertNotIn(key[4:].encode("ascii"), reply)
        self.assert_no_echo(reply)

    def test_a_non_json_500_is_masked_as_raw_bytes(self):
        reply, body = self.error_reply(answer_plain_500)
        key = KEYS["ANTHROPIC_API_KEY"]
        self.assertEqual(status_of(reply), 500, reply)
        self.assertEqual(body, b"<html><body>internal error for key " + b"*" * len(key) + b"</body></html>\n")
        self.assertIn(("content-type", "text/html"), header_list(reply.partition(b"\r\n\r\n")[0]))

    def test_an_error_body_over_64_kib_is_replaced_keeping_the_retry_headers(self):
        reply, body = self.error_reply(answer_huge_error)
        self.assertEqual(status_of(reply), 503, reply)
        fields = header_list(reply.partition(b"\r\n\r\n")[0])
        self.assertIn(("retry-after", "7"), fields)
        self.assertIn(("x-should-retry", "true"), fields)
        self.assertNotIn("x-upstream-detail", [n for n, _ in fields])
        self.assertIn(("content-type", "application/json"), fields)
        self.assertLess(len(body), 1024)
        self.assertEqual(json.loads(body)["error"]["status"], 503)
        self.assertNotIn(b"xxxx", body)
        self.assert_no_echo(reply)
        self.assertIn("status=503 reason=error-replaced", self.log_line("status=503"))

    def test_an_error_body_with_bad_utf8_in_json_is_replaced(self):
        reply, body = self.error_reply(answer_bad_utf8_error)
        self.assertEqual(status_of(reply), 400, reply)
        self.assertEqual(json.loads(body)["error"]["status"], 400)
        self.assertNotIn(b"\xff", reply)
        self.assert_no_echo(reply)

    def test_a_chunked_error_body_is_decoded_before_it_is_parsed(self):
        reply, body = self.error_reply(answer_escape_in_two_chunks)
        self.assertEqual(status_of(reply), 401, reply)
        self.assertEqual(json.loads(body), {"error": "bad key " + "*" * len(KEYS["ANTHROPIC_API_KEY"])})
        self.assertNotIn(b"X-Trailer", reply)

    def test_a_429_with_a_json_body_passes_on_with_its_message(self):
        reply, body = self.error_reply(answer_rate_limited)
        self.assertEqual(status_of(reply), 429, reply)
        self.assertEqual(json.loads(body), RATE_LIMITED)
        self.assertIn(("retry-after", "30"), header_list(reply.partition(b"\r\n\r\n")[0]))
        self.assertEqual([v for n, v in header_list(reply.partition(b"\r\n\r\n")[0]) if n == "x-should-retry"], [])
        self.assertIn("status=429 reason=ok", self.log_line("status=429"))

    def test_the_final_flush_counts_in_bytes_in(self):
        up = self.upstream(answer=answer_ends_in_a_key_prefix)
        self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 200, reply)
        self.assertTrue(reply.endswith(b"data: done\n\nrea"), reply)
        self.assertIn(f" bytes_in={len(reply)} ", self.log_line("status=200"))

    # TLS and addresses

    def test_an_upstream_with_an_untrusted_certificate_is_refused(self):
        up = self.upstream()  # its CA is not in the system store
        self.start(upstream=up, ca=None)
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 502)
        self.assertEqual(up.requests, [])
        self.assertEqual(self.dialed, [(PUBLIC_V4, 443)])
        self.assertIn("status=502 reason=tls", self.sink.text())

    def test_no_tls_key_log_even_with_sslkeylogfile_set(self):
        up = self.upstream()
        folder = tempfile.mkdtemp(prefix="key-proxy-keylog-")
        self.addCleanup(shutil.rmtree, folder, True)
        in_process, standalone = os.path.join(folder, "in-process.log"), os.path.join(folder, "standalone.log")
        with mock.patch.dict(os.environ, {"SSLKEYLOGFILE": in_process}):
            self.assertIsNone(getattr(kp.tls_context(), "keylog_filename", None))
            self.start(upstream=up, ca="a")
        reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
        self.assertEqual(status_of(reply), 200, reply)
        route = f"/m={LOOPBACK}:{up.port},x-api-key,ANTHROPIC_API_KEY"
        env = {"PATH": os.environ.get("PATH", ""), "SSLKEYLOGFILE": standalone}
        proc = self.spawn(["--key-port", "0", "--route", route, "--private", f"{LOOPBACK}:{up.port}",
                           "--ca-file", os.path.join(certs(), "a.pem")], env=env, isolated=False)
        proc.send(KEY_LINES)
        port = int(re.search(r":(\d+),", proc.wait_line("listening")).group(1))
        with socket.create_connection((LOOPBACK, port), timeout=10) as sock:
            sock.sendall(request("POST", "/m/v1/messages", [("x-api-key", DUMMY)], b"{}"))
            self.assertEqual(status_of(read_all(sock)), 200)
        self.assertEqual(proc.end(), 0)
        self.assertEqual(len(up.requests), 2)
        for path in (in_process, standalone):
            self.assertFalse(os.path.exists(path) and os.path.getsize(path), f"{path} holds TLS secrets")

    def test_ca_file_adds_one_ca_and_an_unknown_ca_is_still_refused(self):
        for leaf, want in (("leaf-a", 200), ("leaf-b", 502), ("other-a", 502)):
            with self.subTest(leaf=leaf):
                up = self.upstream(leaf)
                self.start(upstream=up, ca="a")
                reply = self.exchange(request("GET", "/anthropic/v1/models", [("x-api-key", DUMMY)]))
                self.assertEqual(status_of(reply), want)
                self.assertEqual(len(up.requests), 1 if want == 200 else 0)
        tls = Path(certs())
        both = tls / "both.pem"
        both.write_text((tls / "a.pem").read_text() + (tls / "b.pem").read_text(), encoding="ascii")
        empty = tls / "empty.pem"
        empty.write_text("", encoding="ascii")
        b_text = (tls / "b.pem").read_text()
        mixed = tls / "mixed.pem"  # OpenSSL also reads the old X509 CERTIFICATE label: two CAs from one file
        mixed.write_text((tls / "a.pem").read_text() + b_text.replace("BEGIN CERTIFICATE", "BEGIN X509 CERTIFICATE")
                         .replace("END CERTIFICATE", "END X509 CERTIFICATE"), encoding="ascii")
        old_only = tls / "old-label.pem"
        old_only.write_text((tls / "a.pem").read_text().replace(" CERTIFICATE-----", " X509 CERTIFICATE-----"),
                            encoding="ascii")
        trusted = tls / "trusted.pem"
        trusted.write_text((tls / "a.pem").read_text() + b_text.replace(" CERTIFICATE-----",
                                                                       " TRUSTED CERTIFICATE-----"), encoding="ascii")
        for path in (both, empty, tls / "missing.pem", mixed, old_only, trusted):
            with self.subTest(ca_file=path.name), self.assertRaises((ValueError, OSError)):
                kp.tls_context(str(path))
        for path in (both, mixed):
            proc = self.spawn(["--key-port", "0", "--route", ROUTES[0], "--ca-file", str(path)])
            self.assertEqual(proc.end(), 2)
            self.assertIn("exactly one", proc.stderr())

    def test_ca_file_with_a_ca_the_system_store_already_holds_is_accepted(self):
        """The count is the one PEM block's, not the store's: a CA the system's store holds adds nothing to it."""
        a_pem = os.path.join(certs(), "a.pem")
        system = ssl.SSLContext.load_default_certs

        def system_with_a(context, purpose=ssl.Purpose.SERVER_AUTH):
            system(context, purpose)
            context.load_verify_locations(cafile=a_pem)

        with mock.patch.object(ssl.SSLContext, "load_default_certs", system_with_a):
            context = kp.tls_context(a_pem)
            self.assertIn("key proxy test CA a", str(context.get_ca_certs()))
            up = self.upstream("leaf-a")
            self.start(upstream=up, ca="a")
        reply = self.exchange(request("GET", "/anthropic/v1/models", [("x-api-key", DUMMY)]))
        self.assertEqual(status_of(reply), 200)

    def test_ca_file_with_no_ca_or_two_certificates_in_one_block_is_refused(self):
        tls = Path(certs())
        der = [ssl.PEM_cert_to_DER_cert((tls / f"{name}.pem").read_text()) for name in ("a", "b")]
        body = base64.encodebytes(der[0] + der[1]).decode("ascii")
        two_in_one = tls / "two-in-one.pem"
        two_in_one.write_text(f"-----BEGIN CERTIFICATE-----\n{body}-----END CERTIFICATE-----\n", encoding="ascii")
        for path, why in ((tls / "leaf-a.pem", "no CA"), (two_in_one, "exactly one")):
            with self.subTest(ca_file=path.name):
                with self.assertRaises(ValueError) as caught:
                    kp.tls_context(str(path))
                self.assertIn(why, str(caught.exception))
                proc = self.spawn(["--key-port", "0", "--route", ROUTES[0], "--ca-file", str(path)])
                self.assertEqual(proc.end(), 2)
                self.assertIn(why, proc.stderr())

    def test_an_upstream_name_resolving_private_is_refused(self):
        refused = [ADDRESSES[name] for name in ("private 10/8", "loopback", "metadata", "link-local", "cgnat",
                                                "v6 unique-local", "mapped loopback", "nat64 metadata")]
        for address in refused + [[PUBLIC_V4, ADDRESSES["private 192.168/16"]]]:
            with self.subTest(address=address):
                self.start(table={HOST: address if isinstance(address, list) else [address]})
                reply = self.exchange(request("POST", "/anthropic/v1/messages", [("x-api-key", DUMMY)], b"{}"))
                self.assertEqual(status_of(reply), 403)
        self.assertEqual(self.dialed, [])
        self.assertIn("status=403 reason=address-private", self.sink.text())
        self.assertIn("status=403 reason=address-link-local", self.sink.text())
        self.start(routes=[f"/pub={PUBLIC_V4},x-api-key,ANTHROPIC_API_KEY", f"/port={HOST}:8443,x-api-key,"
                           "ANTHROPIC_API_KEY"])
        self.assertEqual(status_of(self.exchange(request("GET", "/pub/v1"))), 403)
        self.assertEqual(status_of(self.exchange(request("GET", "/port/v1"))), 403)
        self.assertIn("reason=ip-literal", self.sink.text())
        self.assertIn("reason=port", self.sink.text())
        self.assertEqual(self.dialed, [])

    def test_its_address_checks_refuse_what_egress_proxy_refuses(self):
        for name, address in ADDRESSES.items():
            with self.subTest(address=name):
                self.assertEqual(kp.address_refusal(address), ep.address_refusal(address))
                if name.startswith("public"):
                    self.assertIsNone(kp.address_refusal(address))
                else:
                    self.assertIsNotNone(kp.address_refusal(address))
        for host in LITERALS:
            with self.subTest(host=host):
                self.assertEqual(kp.is_ip_literal(host), ep.is_ip_literal(host))
                self.assertEqual(kp.is_hostname(host), ep.is_hostname(host))
        for raw in PAIRS:
            with self.subTest(pair=raw):
                self.assertEqual(self.parsed(kp.parse_private, raw), self.parsed(ep.parse_private, raw))
        text = (HERE / "key_proxy.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(?m)^\s*(?:from|import)\s+egress_proxy")

    @staticmethod
    def parsed(parse, raw):
        try:
            return parse(raw)
        except ValueError:
            return "refused"

    def test_a_private_pair_allows_exactly_that_address_and_port_and_nothing_else(self):
        up, other = self.upstream(), self.upstream()
        key = "x-api-key,ANTHROPIC_API_KEY"
        routes = [f"/ok={LOOPBACK}:{up.port},{key}", f"/port={LOOPBACK}:{other.port},{key}",
                  f"/other={v4(127, 0, 0, 2)}:{up.port},{key}", f"/name=local.model.test,{key}",
                  f"/nameport=local.model.test:{up.port},{key}", f"/default={LOOPBACK},{key}",
                  f"/v6=[::1]:{up.port},{key}"]
        self.start(routes=routes, table={"local.model.test": [LOOPBACK]}, upstream=up, ca="a",
                   private=[f"{LOOPBACK}:{up.port}"])
        self.assertEqual(status_of(self.exchange(request("GET", "/ok/v1/models"))), 200)
        for prefix in ("/port", "/other", "/name", "/nameport", "/default", "/v6"):
            with self.subTest(route=prefix):
                self.assertEqual(status_of(self.exchange(request("GET", f"{prefix}/v1/models"))), 403)
        self.assertEqual(self.dialed, [(LOOPBACK, up.port)])
        self.assertEqual((up.connections, other.connections), (1, 0))
        self.assertEqual(self.resolver.calls, ["local.model.test"])
        self.assertIn("route=/name path=/ method=GET status=403 reason=address-loopback", self.sink.text())
        self.assertIn("route=/nameport path=/ method=GET status=403 reason=port", self.sink.text())

    # The cap and the listener

    def test_max_requests_answers_429_and_logs_the_cap_once(self):
        self.start(max_requests=2)
        statuses = [status_of(self.exchange(request("POST", "/anthropic/v1/messages", body=b"{}")))
                    for _ in range(5)]
        self.assertEqual(statuses, [502, 502, 429, 429, 429])
        self.assertEqual(self.sink.text().count("key-proxy: request cap 2 reached"), 1)
        self.assertEqual(len(self.dialed), 2)
        self.assertEqual(self.sink.text().count("status=429 reason=cap"), 3)
        self.assertEqual(status_of(self.exchange(request("GET", "/nope"))), 404)
        proc = self.spawn(["--key-port", "0", "--route", ROUTES[0], "--max-requests", "0"])
        self.assertEqual(proc.end(), 2)

    def test_the_key_listener_on_a_unix_socket_is_0600(self):
        folder = tempfile.mkdtemp(prefix="key-proxy-sock-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "key.sock")
        proc = self.spawn(["--key-unix", path, "--route", ROUTES[0]])
        proc.send(KEY_LINES)
        self.assertIn(f"listening on unix:{path}, 1 routes", proc.wait_line("listening"))
        mode = os.stat(path).st_mode
        self.assertTrue(stat.S_ISSOCK(mode))
        self.assertEqual(stat.S_IMODE(mode), 0o600)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(10)
            sock.connect(path)
            sock.sendall(request("GET", "/nope/v1"))
            self.assertEqual(status_of(read_all(sock)), 404)
        self.assertEqual(proc.end(), 0)
        self.assertFalse(os.path.lexists(path))
        Path(path).write_text("", encoding="ascii")
        taken = self.spawn(["--key-unix", path, "--route", ROUTES[0]])
        self.assertEqual(taken.end(), 2)
        self.assertIn("--key-unix", taken.stderr())

    @unittest.skipUnless(os.path.exists("/proc/self/limits"), NO_PROC)
    def test_the_key_listener_sets_no_core_dumps(self):
        _, hard = resource.getrlimit(resource.RLIMIT_CORE)

        def allow_cores():
            resource.setrlimit(resource.RLIMIT_CORE, (hard, hard))

        proc = self.spawn(["--key-port", "0", "--route", ROUTES[0]], preexec=allow_cores)
        # Before any key is written the limit is already 0, soft and hard.
        self.assertTrue(wait_until(lambda: core_limit(proc.pid) == ("0", "0")), core_limit(proc.pid))
        proc.send(KEY_LINES)
        self.assertTrue(proc.wait_line("listening"))
        self.assertEqual(core_limit(proc.pid), ("0", "0"))
        self.assertEqual(proc.end(), 0)

    @staticmethod
    def readable(path: str) -> bool:
        try:
            Path(path).read_bytes()
            return True
        except PermissionError:
            return False

    @unittest.skipUnless(sys.platform.startswith("linux"), NO_PRCTL)
    def test_the_key_listener_is_not_dumpable_before_it_reads_a_key(self):
        # A core_pattern pipe ignores RLIMIT_CORE: the process must also be marked not dumpable (prctl).
        probe = ("import ctypes, sys; sys.path.insert(0, sys.argv[1]); import key_proxy as kp; "
                 "error = kp.no_core_dumps(); libc = ctypes.CDLL(None); print(error, libc.prctl(3, 0, 0, 0, 0))")
        out = subprocess.run([sys.executable, "-I", "-c", probe, str(HERE)], capture_output=True, text=True,
                             timeout=30)
        self.assertEqual(out.stdout.split(), ["None", "0"], out.stderr)
        self.assertEqual(ctypes.CDLL(None).prctl(3, 0, 0, 0, 0), 1, "the test process itself stays dumpable")
        if os.getuid() == 0:
            return  # root may read any /proc/<pid>/environ anyway: the probe above is the check
        proc = self.spawn(["--key-port", "0", "--route", ROUTES[0]])
        # Not dumpable: the kernel refuses its environ even to the same user. This holds before any key is written.
        self.assertTrue(wait_until(lambda: not self.readable(f"/proc/{proc.pid}/environ")), "the proxy is dumpable")
        proc.send(KEY_LINES)
        self.assertTrue(proc.wait_line("listening"))
        self.assertEqual(proc.end(), 0)


if __name__ == "__main__":
    unittest.main()
