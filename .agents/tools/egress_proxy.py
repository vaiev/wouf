#!/usr/bin/env python3
"""An egress allowlist proxy for bot containers: HTTP CONNECT to port 443 and plain GET/HEAD to port 80, only for
host names on an allowlist, and only to public addresses; a tunnel's first bytes must be a TLS ClientHello whose
server name is the CONNECT name. One narrow exception: --private HOST:PORT names a
literal loopback or private address (or the container host alias) and one port that pass as they are, for a model
server on the host. Standard library only, Python 3.9+.

Usage: egress_proxy.py [--bind ADDR] [--port 3128] [--unix PATH] [--allow-file FILE]... [--allow HOST]...
                       [--private HOST:PORT]... [--log FILE]
       egress_proxy.py --relay PATH [--bind ADDR] [--port 3128]
See README.md for the allowlist format, the private pairs and the log line."""

from __future__ import annotations

import argparse
import ipaddress
import re
import os
import selectors
import signal
import socket
import sys
import threading
import time
from typing import Callable, Iterable, Optional

LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
HOSTNAME = re.compile(rf"(?=.{{1,253}}$){LABEL}(?:\.{LABEL})*", re.ASCII)
LOGGABLE = re.compile(r"[a-z0-9.:\[\]-]{1,255}", re.ASCII)
TOKEN = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", re.ASCII)
HEAD_END = re.compile(rb"\r?\n\r?\n")
# 100.64/10 (CGNAT, RFC 6598) and 64:ff9b::/96 (NAT64, RFC 6052), built from integers on purpose.
CGNAT = ipaddress.IPv4Network((0x64400000, 10))
NAT64 = ipaddress.IPv6Network(("64:ff9b::", 96))
NAT64_LOCAL = ipaddress.IPv6Network(("64:ff9b:1::", 48))
# What a --private pair may name: loopback, RFC 1918 and IPv6 unique-local, built from integers on purpose; and the
# container host aliases Docker and Podman give the host. Nothing else (no link-local, CGNAT, public or other name).
PRIVATE_NETS = (ipaddress.IPv4Network((0x7F000000, 8)), ipaddress.IPv6Network(("::1", 128)),
                ipaddress.IPv4Network((0x0A000000, 8)), ipaddress.IPv4Network((0xAC100000, 12)),
                ipaddress.IPv4Network((0xC0A80000, 16)), ipaddress.IPv6Network(("fc00::", 7)))
HOST_ALIASES = ("host.docker.internal", "host.containers.internal")
PORT = re.compile(r"[1-9][0-9]{0,4}", re.ASCII)
HOP_BY_HOP = {"connection", "keep-alive", "proxy-connection", "proxy-authorization", "proxy-authenticate", "te",
              "trailer", "transfer-encoding", "upgrade", "host", "content-length"}
PHRASES = {200: "OK", 400: "Bad Request", 403: "Forbidden", 405: "Method Not Allowed", 408: "Request Timeout",
           414: "URI Too Long", 431: "Request Header Fields Too Large", 502: "Bad Gateway",
           503: "Service Unavailable", 505: "HTTP Version Not Supported"}


def normalize(host: str) -> str:
    host = host.lower()
    return host[:-1] if host.endswith(".") else host


def is_ip_literal(host: str) -> bool:
    """True for anything a resolver could read as an address: IPv6, dotted, integer, octal or hex forms."""
    if host.startswith("[") or ":" in host:
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    last = normalize(host).rsplit(".", 1)[-1]
    if last[:1].isdigit():
        return True
    try:
        socket.inet_aton(host)
        return True
    except (OSError, ValueError):
        return False


def is_hostname(host: str) -> bool:
    return bool(HOSTNAME.fullmatch(normalize(host))) and not is_ip_literal(host)


def _refusal(ip) -> Optional[str]:
    if ip.version == 6:
        if ip.ipv4_mapped:
            return _refusal(ip.ipv4_mapped)
        if ip in NAT64:
            return _refusal(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
        if ip.sixtofour or ip.teredo or ip in NAT64_LOCAL:
            return "address-tunnel"
        if ip.is_site_local:
            return "address-private"
    if ip.is_multicast:
        return "address-multicast"
    if ip.is_loopback:
        return "address-loopback"
    if ip.is_link_local:
        return "address-link-local"
    if ip.version == 4 and ip in CGNAT:
        return "address-cgnat"
    if ip.is_unspecified or ip.is_reserved:
        return "address-reserved"
    if ip.is_private or not ip.is_global:
        return "address-private"
    return None


def address_refusal(address: str) -> Optional[str]:
    """None for a public unicast address, else the reason it is refused. Mapped and embedded IPv4 is unwrapped."""
    if "%" in address:
        return "address-scoped"
    try:
        return _refusal(ipaddress.ip_address(address))
    except ValueError:
        return "address-invalid"


class Allowlist:
    """Host names matched exactly (`pypi.org`) or by suffix (`.pypi.org` matches `files.pypi.org`, not `pypi.org`)."""

    def __init__(self, entries: Iterable[str]):
        seen = []
        for raw in entries:
            entry = normalize(raw.strip())
            name = entry[1:] if entry.startswith(".") else entry
            if not is_hostname(name):
                raise ValueError(f"allowlist: not a host name or .suffix: {raw.strip()!r}")
            if entry not in seen:
                seen.append(entry)
        self.entries = tuple(seen)

    @classmethod
    def load(cls, files: Iterable[str] = (), entries: Iterable[str] = ()) -> "Allowlist":
        found = []
        for path in files:
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    line = line.split("#", 1)[0].strip()
                    if line:
                        found.append(line)
        return cls(found + list(entries))

    def allows(self, host: str) -> bool:
        if not is_hostname(host):
            return False
        host = normalize(host)
        return any(host.endswith(e) if e.startswith(".") else host == e for e in self.entries)


def private_address(ip) -> bool:
    """True for a loopback, RFC 1918, ::1 or unique-local address, as it is: nothing is unwrapped, so a mapped
    (::ffff:a.b.c.d), compatible (::a.b.c.d), NAT64 or 6to4 form of a private IPv4 address is not private here."""
    return any(ip in net for net in PRIVATE_NETS)


def parse_private(raw: str) -> tuple:
    """(host, port) of one --private entry: a literal loopback or private address ([v6] in brackets) or a host
    alias, and one decimal port 1-65535. Anything else (a name, wildcard, range, network, URL) raises ValueError."""
    host, sep, port = raw.strip().lower().rpartition(":")
    if host.endswith(".") and host[:-1] in HOST_ALIASES:  # a trailing dot only on a name, never on a literal
        host = host[:-1]
    if not sep or not PORT.fullmatch(port) or int(port) > 65535:
        raise ValueError(f"private: {raw.strip()!r} is not host:port with one port 1-65535")
    if host.startswith("[") and host.endswith("]"):
        inner = host[1:-1]
        try:
            ip = ipaddress.IPv6Address(inner)
        except ValueError:
            ip = None
        if ip is None or not private_address(ip):
            raise ValueError(f"private: {raw.strip()!r} is not a loopback or unique-local IPv6 address in brackets")
        return f"[{ip.compressed}]", port
    if host in HOST_ALIASES:
        return host, port
    try:
        ip = ipaddress.IPv4Address(host)
    except ValueError:
        raise ValueError(f"private: {raw.strip()!r} is not a literal loopback or private address or one of "
                         f"{', '.join(HOST_ALIASES)} (no name, wildcard, range or network)") from None
    if not private_address(ip):
        raise ValueError(f"private: {raw.strip()!r} is not a loopback or private (10/8, 172.16/12, 192.168/16) "
                         "address")
    return str(ip), port


class Private:
    """The host:port pairs that pass as they are. A request matches only with that host, written the same way
    (an alias by name, an address as a literal), and exactly that port."""

    def __init__(self, entries: Iterable[str] = ()):
        self.pairs = tuple(dict.fromkeys(parse_private(raw) for raw in entries))

    def allows(self, host: str, port: str) -> bool:
        host = normalize(host)
        if host.startswith("[") and host.endswith("]"):
            try:
                host = f"[{ipaddress.IPv6Address(host[1:-1]).compressed}]"
            except ValueError:
                return False
        return (host, port) in self.pairs


MAX_INTERIM = 4  # interim (1xx) answers of a parent read before its final one
PARENT_STATUS = re.compile(rb"HTTP/1\.[01] ([0-9]{3})(?: [^\r\n]*)?\r?")


def parse_parent(raw: str) -> tuple:
    """(host, port) of the one upstream proxy: a host name, an IPv4 address or a bracketed IPv6 address, and one
    port. No URL, no userinfo, no list: the value is the human's, and anything else is refused, never repaired."""
    host, sep, port = raw.rpartition(":")
    if not sep or not re.fullmatch(r"[0-9]{1,5}", port) or not 0 < int(port) < 65536:
        raise ValueError("one HOST:PORT")
    bracketed = host.startswith("[") and host.endswith("]")
    try:
        literal = ipaddress.ip_address(host[1:-1] if bracketed else host)
    except ValueError:
        literal = None
    if literal is not None and bracketed == (literal.version == 6):
        return (f"[{literal.compressed}]" if bracketed else str(literal)), int(port)
    if literal is None and not bracketed and is_hostname(host) and not is_ip_literal(host):
        return normalize(host), int(port)
    raise ValueError("one HOST:PORT")


class Refuse(Exception):
    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status, self.reason = status, reason


# The server name of a tunnel: the ClientHello's layout is RFC 8446 section 4.1.2, server_name RFC 6066 section 3,
# encrypted_client_hello (code point 0xfe0d) RFC 9849, "TLS Encrypted Client Hello". The bytes are the bot's and
# hostile: every length is checked against the bytes at hand, nothing is allocated from one, and an odd message is
# a refusal (a reason), never an exception.
MAX_HELLO = 16384  # bytes of records the proxy reads for one ClientHello, headers included
SERVER_NAME = 0  # RFC 6066 section 3
ENCRYPTED_CLIENT_HELLO = 0xFE0D  # RFC 9849 "TLS Encrypted Client Hello", section 5: encrypted_client_hello (65037)


def _after(data: bytes, pos: int, size: int) -> int:
    """The end of the vector at `pos` whose length takes `size` bytes; -1 when it runs past `data`."""
    if pos < 0 or pos + size > len(data):
        return -1
    end = pos + size + int.from_bytes(data[pos:pos + size], "big")
    return end if end <= len(data) else -1


def _vector(data: bytes, pos: int, size: int, low: int, high: int, step: int = 1) -> int:
    """_after for a vector whose length must lie in low..high and be a multiple of `step`; -1 when it does not."""
    end = _after(data, pos, size)
    length = end - pos - size
    return end if end >= 0 and low <= length <= high and length % step == 0 else -1


def _extensions(block: bytes) -> Optional[dict]:
    """{type: data} of an extensions block; None when a length runs past it or a type comes twice."""
    found, pos = {}, 0
    while pos < len(block):
        end = _after(block, pos + 2, 2)
        kind = int.from_bytes(block[pos:pos + 2], "big")
        if end < 0 or kind in found:
            return None
        found[kind], pos = block[pos + 4:end], end
    return found


def _name_refusal(data: bytes, host: str) -> Optional[str]:
    """server_name's ServerNameList must hold exactly one host_name (type 0), equal to the CONNECT host."""
    if _after(data, 0, 2) != len(data):
        return "hello"
    names, pos = [], 2
    while pos < len(data):
        end = _after(data, pos + 1, 2)
        if end < 0:
            return "hello"
        names.append((data[pos], data[pos + 3:end]))
        pos = end
    if not names:
        return "sni-missing"
    if len(names) != 1 or names[0][0] != 0:
        return "sni-mismatch"
    try:
        name = names[0][1].decode("ascii")
    except UnicodeDecodeError:
        return "sni-mismatch"
    return None if normalize(name) == normalize(host) else "sni-mismatch"


def hello_verdict(body: bytes, host: str, ech: bool = False) -> str:
    """`ok` when a ClientHello's body (after its 4-byte handshake header) names `host` and no other, `ok-ech` when it
    does and carries an encrypted_client_hello extension that `ech` lets through ([egress] ech, a human's exception:
    the proxy cannot tell what the encrypted part holds, it checks the visible name only); else the reason: `ech`,
    `sni-missing`, `sni-mismatch`, or `hello` for a body whose lengths do not add up."""
    pos = _vector(body, 34, 1, 0, 32)  # legacy_version (2) and random (32), then legacy_session_id<0..32>
    pos = _vector(body, pos, 2, 2, 65534, 2)  # cipher_suites<2..2^16-2>, two bytes a suite
    pos = _vector(body, pos, 1, 1, 255)  # legacy_compression_methods<1..2^8-1>
    if pos == len(body):
        return "sni-missing"  # no extensions block at all
    if pos < 0 or _after(body, pos, 2) != len(body):
        return "hello"
    found = _extensions(body[pos + 2:])
    if found is None:
        return "hello"
    carried = ENCRYPTED_CLIENT_HELLO in found
    if carried and not ech:
        return "ech"  # the name the server acts on may be inside the encrypted part
    if SERVER_NAME not in found:
        return "sni-missing"
    return _name_refusal(found[SERVER_NAME], host) or ("ok-ech" if carried else "ok")


def hello_refusal(body: bytes, host: str, ech: bool = False) -> Optional[str]:
    """hello_verdict as a refusal: None for `ok` and `ok-ech`, else the reason."""
    verdict = hello_verdict(body, host, ech)
    return None if verdict in ("ok", "ok-ech") else verdict


def _wanted(message: bytes) -> int:
    """How much of the first handshake message to read: its 4-byte header (msg_type, 3-byte length), then all of
    it; -1 once the header shows no ClientHello (msg_type 1) or one past MAX_HELLO."""
    if len(message) < 4:
        return 4
    size = 4 + int.from_bytes(message[1:4], "big")
    return size if message[0] == 1 and size <= MAX_HELLO else -1


def _record_refusal(header: bytes, first: bool, used: int) -> Optional[str]:
    """A record header before the ClientHello is whole: a handshake record (22) of version 3.x, 1 to 2^14 bytes
    long, inside MAX_HELLO. A first record of another kind is no TLS (`not-tls`), any other fault `hello`."""
    if header[0] != 22 or header[1] != 3:
        return "not-tls" if first else "hello"
    length = int.from_bytes(header[3:5], "big")
    if not 0 < length <= 16384 or used + 5 + length > MAX_HELLO:
        return "hello"
    return None


def listen_tcp(host: str, port: int) -> socket.socket:
    host = "" if host == "*" else host
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.listen(128)
    sock.settimeout(0.5)
    return sock


def listen_unix(path: str) -> socket.socket:
    """A Unix socket at a new path, mode 0600 from the start; an existing path (a stale socket too) is refused."""
    if os.path.lexists(path):
        raise FileExistsError(f"{path} exists")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)
    try:
        sock.bind(path)
    except OSError:
        sock.close()
        raise
    finally:
        os.umask(old)
    os.chmod(path, 0o600)
    sock.listen(128)
    sock.settimeout(0.5)
    return sock


def default_connect(family: int, sockaddr: tuple, timeout: float) -> socket.socket:
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        sock.connect(sockaddr)
    except OSError:
        sock.close()
        raise
    return sock


class Proxy:
    def __init__(self, allowlist: Allowlist, log_path: Optional[str] = None, resolve: Callable = socket.getaddrinfo,
                 connect: Callable = default_connect, idle_timeout: float = 60.0, connect_timeout: float = 10.0,
                 max_conns: int = 64, max_line: int = 8192, max_header: int = 32768, max_headers: int = 100,
                 private: Optional[Private] = None, parent: Optional[tuple] = None, ech: Iterable[str] = ()):
        self.allowlist, self.resolve, self.connect, self.parent = allowlist, resolve, connect, parent
        self.ech = frozenset(normalize(host) for host in ech)  # --ech: exact names, never a suffix
        self.private = private or Private()
        self.idle_timeout, self.connect_timeout = idle_timeout, connect_timeout
        self.max_conns, self.max_line, self.max_header, self.max_headers = max_conns, max_line, max_header, max_headers
        self.log_file = open(log_path, "a", encoding="utf-8") if log_path else sys.stderr
        self.active, self.port, self.sock, self.unix_path = 0, 0, None, None
        self._lock, self._log_lock = threading.Lock(), threading.Lock()
        self._busy = threading.BoundedSemaphore(max(1, max_conns))
        self._closed = False

    # Server

    def bind(self, host: str, port: int) -> None:
        self.sock = listen_tcp(host, port)
        self.port = self.sock.getsockname()[1]

    def bind_unix(self, path: str) -> None:
        self.sock = listen_unix(path)
        self.unix_path = path

    def serve_forever(self) -> None:
        while not self._closed:
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._closed:
                    return
                time.sleep(0.1)  # out of file descriptors or a transient error: keep serving
                continue
            with self._lock:
                admitted = self.active < self.max_conns
                if admitted:
                    self.active += 1
            target = self._handle if admitted else self._refuse_busy
            if admitted or self._busy.acquire(blocking=False):
                threading.Thread(target=target, args=(conn,), daemon=True).start()
            else:
                conn.close()

    def close(self) -> None:
        self._closed = True
        if self.sock:
            self.sock.close()
        if self.unix_path:
            try:
                os.unlink(self.unix_path)
            except OSError:
                pass
            self.unix_path = None

    # One connection

    def _refuse_busy(self, conn: socket.socket) -> None:
        try:
            self._log({"host": "-", "port": "-", "result": "refused", "reason": "busy", "out": 0, "in": 0})
            self._reply(conn, 503)
        finally:
            conn.close()
            self._busy.release()

    def _handle(self, conn: socket.socket) -> None:
        rec = {"host": "-", "port": "-", "result": "refused", "reason": "error", "out": 0, "in": 0}
        upstream, status = [], 0
        try:
            conn.settimeout(self.idle_timeout)
            method, target, headers, rest = self._read_request(conn)
            if method == "CONNECT":
                self._open_tunnel(conn, target, rest, rec, upstream)
            else:
                self._forward_http(conn, method, target, headers, rest, rec, upstream)
        except Refuse as refused:
            rec["reason"], status = refused.reason, refused.status
        except OSError:
            pass  # a reset or timeout ends the tunnel; the record keeps its reason
        finally:
            for sock in upstream:
                sock.close()
            self._log(rec)  # before the answer, so the line is written when the client reads it
            if status:
                self._reply(conn, status)
            conn.close()
            with self._lock:
                self.active -= 1

    def _read_request(self, conn: socket.socket):
        buf, deadline = b"", time.monotonic() + self.idle_timeout
        while True:
            end = HEAD_END.search(buf)
            if end:
                break
            if b"\n" not in buf and len(buf) > self.max_line:
                raise Refuse(414, "line-too-long")
            if len(buf) > self.max_line + self.max_header:
                raise Refuse(431, "header-too-large")
            left = deadline - time.monotonic()
            if left <= 0:
                raise Refuse(408, "timeout")
            conn.settimeout(min(self.idle_timeout, left))
            try:
                data = conn.recv(4096)
            except socket.timeout:
                raise Refuse(408, "timeout") from None
            if not data:
                raise Refuse(0, "closed" if not buf else "incomplete")
            buf += data
        conn.settimeout(self.idle_timeout)
        head, rest = buf[:end.start()], buf[end.end():]
        lines = [line.rstrip(b"\r") for line in head.split(b"\n")]
        if len(lines[0]) > self.max_line:
            raise Refuse(414, "line-too-long")
        if len(lines) - 1 > self.max_headers or sum(len(x) + 2 for x in lines[1:]) > self.max_header or \
                any(len(x) > self.max_line for x in lines[1:]):
            raise Refuse(431, "header-too-large")
        try:
            text = [line.decode("ascii") for line in lines]
        except UnicodeDecodeError:
            raise Refuse(400, "bad-request") from None
        parts = text[0].split(" ")
        if len(parts) != 3 or not TOKEN.fullmatch(parts[0]) or not parts[1] or \
                any(ord(c) < 0x21 or ord(c) == 0x7F for c in parts[1]):
            raise Refuse(400, "bad-request")
        if parts[2] not in ("HTTP/1.0", "HTTP/1.1"):
            raise Refuse(505 if parts[2].startswith("HTTP/") else 400, "bad-version")
        headers = []
        for line in text[1:]:
            name, sep, value = line.partition(":")
            if not sep or not TOKEN.fullmatch(name):
                raise Refuse(400, "bad-header")
            headers.append((name, value.strip()))
        return parts[0], parts[1], headers, rest

    def _check_host(self, host: str, port: str, want: str, rec: dict) -> bool:
        """The host rules; True when host:port is a listed private pair, which skips them (and nothing else)."""
        rec["host"] = normalize(host) if LOGGABLE.fullmatch(normalize(host)) else "-"
        rec["port"] = port if port.isdigit() and len(port) <= 5 else "-"
        if self.private.allows(host, port):
            return True
        if is_ip_literal(host):
            raise Refuse(403, "ip-literal")
        if port != want:
            raise Refuse(403, "port")
        if not is_hostname(host):
            raise Refuse(400, "bad-host")
        if not self.allowlist.allows(host):
            raise Refuse(403, "not-allowed")
        return False

    def _dial(self, host: str, port: int, private: bool = False) -> socket.socket:
        """Resolve once, refuse if any answer is not public, and connect to exactly the checked addresses. For a
        private pair: a literal is connected as it is, an alias must resolve to private addresses only."""
        host = normalize(host)
        if private and host.startswith("["):
            infos = [(socket.AF_INET6, 0, 0, "", (ipaddress.IPv6Address(host[1:-1]).compressed, port, 0, 0))]
        elif private and host not in HOST_ALIASES:
            infos = [(socket.AF_INET, 0, 0, "", (host, port))]
        else:
            try:
                infos = self.resolve(host, port, 0, socket.SOCK_STREAM)
            except (OSError, UnicodeError):
                raise Refuse(502, "resolve") from None
        if not infos:
            raise Refuse(502, "resolve")
        for info in infos:
            if private:
                try:
                    ok = private_address(ipaddress.ip_address(str(info[4][0]).split("%", 1)[0]))
                except ValueError:
                    ok = False
                if not ok:
                    raise Refuse(403, "private-alias-not-private")
                continue
            reason = address_refusal(str(info[4][0]))
            if reason:
                raise Refuse(403, reason)
        for family, _, _, _, sockaddr in infos:
            try:
                upstream = self.connect(family, sockaddr, self.connect_timeout)
                upstream.settimeout(self.idle_timeout)
                return upstream
            except OSError:
                continue
        raise Refuse(502, "upstream")

    def _dial_parent(self, opened: list) -> socket.socket:
        """A connection to the upstream proxy the human named (its address may be an inside one: it is theirs).
        There is no other way out for a public host: every failure here ends the request."""
        host, port = self.parent
        try:
            if host.startswith("["):
                infos = [(socket.AF_INET6, 0, 0, "", (host[1:-1], port, 0, 0))]
            elif is_ip_literal(host):
                infos = [(socket.AF_INET, 0, 0, "", (host, port))]
            else:
                infos = self.resolve(host, port, 0, socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            raise Refuse(502, "parent") from None
        for family, _, _, _, sockaddr in infos:
            try:
                upstream = self.connect(family, sockaddr, self.connect_timeout)
            except OSError:
                continue
            opened.append(upstream)
            return upstream
        raise Refuse(502, "parent")

    def _parent_head(self, upstream: socket.socket, buf: bytes, timeout: float) -> tuple:
        """(status, head lines, bytes after the head) of the parent's next answer, which is untrusted: read with the
        request's caps inside `timeout`; cut, late, oversized or no HTTP status line ends the request, and so does
        a 407 (the parent wants a sign-in this proxy cannot give)."""
        deadline = time.monotonic() + timeout
        try:
            while not HEAD_END.search(buf):
                left = deadline - time.monotonic()
                if left <= 0 or len(buf) > self.max_line + self.max_header:
                    raise Refuse(502, "parent")
                upstream.settimeout(left)
                data = upstream.recv(4096)
                if not data:
                    raise Refuse(502, "parent")
                buf += data
            upstream.settimeout(self.idle_timeout)
        except OSError:
            raise Refuse(502, "parent") from None
        end = HEAD_END.search(buf)
        # every line keeps its CR where the head has one, the last line too
        lines = (buf[:end.start()] + (b"\r" if end.group().startswith(b"\r") else b"")).split(b"\n")
        status = PARENT_STATUS.fullmatch(lines[0])
        if not status or any(len(x) > self.max_line for x in lines) or len(lines) - 1 > self.max_headers:
            raise Refuse(502, "parent")
        if status.group(1) == b"407":
            raise Refuse(502, "parent-auth")
        return status.group(1), lines, buf[end.end():]

    def _parent_tunnel(self, host: str, opened: list) -> tuple:
        """Ask the parent for a tunnel to host:443. Only the status of its answer is used: no header is passed on
        and no redirect followed; a few interim (1xx) answers are read and dropped. Returns the connection and the
        bytes the parent sent after its head."""
        upstream, target = self._dial_parent(opened), f"{normalize(host)}:443"
        try:
            upstream.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode("ascii"))
        except OSError:
            raise Refuse(502, "parent") from None
        status, _, rest = self._parent_final(upstream, self.connect_timeout)
        if not status.startswith(b"2"):
            raise Refuse(502, "parent-refused")
        return upstream, rest

    def _parent_final(self, upstream: socket.socket, timeout: float) -> tuple:
        """The parent's final answer inside `timeout`: up to MAX_INTERIM interim (1xx) answers before it are read
        with the same caps and dropped; more of them end the request."""
        deadline, rest = time.monotonic() + timeout, b""
        for _ in range(MAX_INTERIM + 1):
            status, lines, rest = self._parent_head(upstream, rest, deadline - time.monotonic())
            if not status.startswith(b"1"):
                return status, lines, rest
        raise Refuse(502, "parent")

    def _parent_answer(self, conn: socket.socket, upstream: socket.socket, request: bytes, rec: dict) -> None:
        """A port-80 request through the parent: its answer's head is read as in a tunnel (interim answers are
        dropped; a 407 or an unreadable head ends the request, nothing of it reaches the bot), then passed on
        without the headers that are the parent's own (Proxy-*, Via). Any other status can be the destination's,
        so the bot sees it."""
        try:
            upstream.sendall(request)
        except OSError:
            raise Refuse(502, "parent") from None
        _, lines, rest = self._parent_final(upstream, self.idle_timeout)
        eol = b"\r\n" if lines[0].endswith(b"\r") else b"\n"
        lines = [x[:-1] if x.endswith(b"\r") else x for x in lines]
        names = [x.split(b":", 1)[0].strip().lower() for x in lines[1:]]
        kept = [x for x, name in zip(lines[1:], names) if name != b"via" and not name.startswith(b"proxy-")]
        head = eol.join([lines[0], *kept]) + eol + eol + rest
        rec.update(result="allowed", reason="ok")
        rec["out"] += len(request)
        conn.sendall(head)
        rec["in"] += len(head)

    def _open_tunnel(self, conn: socket.socket, target: str, rest: bytes, rec: dict, opened: list) -> None:
        host, sep, port = target.rpartition(":")
        if not sep:
            host, port = target, ""
        private = self._check_host(host, port, "443", rec)
        if self.parent and not private:
            upstream, early = self._parent_tunnel(host, opened)
        else:
            upstream, early = self._dial(host, int(port) if private else 443, private), b""
            opened.append(upstream)
        if private:  # the team's own server: it may speak plain HTTP, so its first bytes are not read
            rec.update(result="allowed", reason="private")
        conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n" + early)
        rec["in"] += len(early)
        if not private:
            rest, verdict = self._client_hello(conn, host, rest)  # nothing of the bot goes on before the check
            rec.update(result="allowed", reason=verdict)
        if rest:
            upstream.sendall(rest)
            rec["out"] += len(rest)
        self._relay(conn, upstream, rec, both=True)

    def _client_hello(self, conn: socket.socket, host: str, buf: bytes) -> tuple[bytes, str]:
        """The bot's first bytes in a public tunnel: its records up to one whole ClientHello, at most MAX_HELLO
        bytes inside the idle timeout, read never past the record that completes it (what came with the CONNECT is
        kept whole). Returns every byte read and `ok` or `ok-ech` (hello_verdict) when the hello's server name is
        `host`; else Refuse, no answer (the 200 is sent), and the tunnel is closed."""
        deadline, pos, message = time.monotonic() + self.idle_timeout, 0, b""
        buf = self._fill(conn, buf, 1, deadline)
        if buf[0] != 22:
            raise Refuse(0, "not-tls")  # the first byte already shows it: no handshake record follows
        while len(message) < _wanted(message):
            if pos + 5 > MAX_HELLO:
                raise Refuse(0, "hello")  # the next record header alone would pass the cap: it is not read
            buf = self._fill(conn, buf, pos + 5, deadline)
            reason = _record_refusal(buf[pos:pos + 5], pos == 0, pos)
            if reason:
                raise Refuse(0, reason)
            end = pos + 5 + int.from_bytes(buf[pos + 3:pos + 5], "big")
            buf = self._fill(conn, buf, end, deadline)
            message, pos = message + buf[pos + 5:end], end
        if _wanted(message) < 0:
            raise Refuse(0, "hello")  # no ClientHello, or one past the cap: refused before it is read whole
        verdict = hello_verdict(message[4:_wanted(message)], host, normalize(host) in self.ech)
        if verdict not in ("ok", "ok-ech"):
            raise Refuse(0, verdict)
        return buf, verdict

    def _fill(self, conn: socket.socket, buf: bytes, size: int, deadline: float) -> bytes:
        """`buf` grown to at least `size` bytes, receiving no more than it lacks; a close, reset or the deadline
        before that is a hello cut short."""
        try:
            while len(buf) < size:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise Refuse(0, "hello")
                conn.settimeout(left)
                data = conn.recv(size - len(buf))
                if not data:
                    raise Refuse(0, "hello")
                buf += data
            conn.settimeout(self.idle_timeout)
        except OSError:
            raise Refuse(0, "hello") from None
        return buf

    def _http_upstream(self, host: str, port: str, private: bool, opened: list) -> tuple:
        """(the connection a plain request goes to, what its request line starts with): the host itself and the
        origin form, or with a parent that proxy and the absolute form, which it resolves and dials."""
        if self.parent and not private:
            upstream = self._dial_parent(opened)
            upstream.settimeout(self.idle_timeout)
            return upstream, "http://" + normalize(host)
        upstream = self._dial(host, int(port) if private else 80, private)
        opened.append(upstream)
        return upstream, ""

    def _forward_http(self, conn, method: str, target: str, headers: list, early: bytes, rec: dict,
                      opened: list) -> None:
        if not target.lower().startswith("http://"):
            raise Refuse(400, "bad-target")
        rest = target[7:]
        cut = min([i for i in (rest.find(c) for c in "/?#") if i >= 0] or [len(rest)])
        authority, path = rest[:cut], rest[cut:].split("#", 1)[0] or "/"
        path = "/" + path if path.startswith("?") else path
        if "@" in authority:
            raise Refuse(400, "userinfo")
        host, sep, port = authority.rpartition(":")
        if not sep or authority.endswith("]"):
            host, port = authority, "80"
        # A private pair takes every method and a body: it is the lead's own endpoint, and a model API is POST.
        private = self.private.allows(host, port)
        if method not in ("GET", "HEAD") and not private:
            rec["host"] = normalize(host) if LOGGABLE.fullmatch(normalize(host)) else "-"
            raise Refuse(405, "method")
        self._check_host(host, port, "80", rec)
        # A control byte in a value (a bare CR survives the line split) would end the header upstream; tab is allowed.
        if any(ord(c) < 0x20 and c != "\t" or ord(c) == 0x7F for _, value in headers for c in value):
            raise Refuse(400, "bad-header")
        names = {name.lower() for name, _ in headers}
        length = [v for n, v in headers if n.lower() == "content-length"]
        if not private and ("transfer-encoding" in names or any(v != "0" for v in length)):
            raise Refuse(400, "body")
        listed = {t.strip().lower() for n, v in headers if n.lower() == "connection" for t in v.split(",")}
        drop = HOP_BY_HOP - ({"content-length", "transfer-encoding"} if private else set()) | listed
        kept = [f"{n}: {v}\r\n" for n, v in headers if n.lower() not in drop]
        upstream, origin = self._http_upstream(host, port, private, opened)
        request = (f"{method} {origin}{path} HTTP/1.1\r\nHost: {normalize(authority if private else host)}\r\n" +
                   "".join(kept) + "Connection: close\r\n\r\n").encode("ascii")
        if self.parent and not private:
            self._parent_answer(conn, upstream, request, rec)
            return self._relay(conn, upstream, rec, both=False)
        rec.update(result="allowed", reason="private" if private else "ok")
        upstream.sendall(request)
        rec["out"] += len(request)
        if private and early:
            upstream.sendall(early)
            rec["out"] += len(early)
        # To a public host no later client byte reaches upstream (no pipelined smuggling); a private pair gets the
        # rest of the body, both ways, until one side closes (Connection: close ends it after one answer).
        self._relay(conn, upstream, rec, both=private)

    def _relay(self, conn: socket.socket, upstream: socket.socket, rec: dict, both: bool) -> None:
        selector = selectors.DefaultSelector()
        selector.register(upstream, selectors.EVENT_READ, (conn, "in"))
        if both:
            selector.register(conn, selectors.EVENT_READ, (upstream, "out"))
        try:
            while True:
                events = selector.select(self.idle_timeout)
                if not events:
                    return  # idle
                for key, _ in events:
                    other, direction = key.data
                    data = key.fileobj.recv(65536)
                    if not data:
                        return
                    other.sendall(data)
                    rec[direction] += len(data)
        finally:
            selector.close()

    def _reply(self, conn: socket.socket, status: int) -> None:
        """Send the status, then drop what the client already sent, so it reads the answer instead of a reset."""
        try:
            conn.settimeout(1.0)
            conn.sendall(f"HTTP/1.1 {status} {PHRASES[status]}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                         .encode("ascii"))
            conn.shutdown(socket.SHUT_WR)
            conn.setblocking(False)
            for _ in range(16):
                if not conn.recv(65536):
                    break
        except OSError:
            pass

    def _log(self, rec: dict) -> None:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        line = (f"{stamp} host={rec['host']} port={rec['port']} result={rec['result']} reason={rec['reason']} "
                f"bytes_out={rec['out']} bytes_in={rec['in']}\n")
        with self._log_lock:
            try:
                self.log_file.write(line)
                self.log_file.flush()
            except (OSError, ValueError):
                pass


class Relay:
    """Pipes each TCP connection's bytes both ways to a Unix socket: no parsing, no log, the same limits."""

    def __init__(self, target: str, idle_timeout: float = 60.0, connect_timeout: float = 10.0, max_conns: int = 64):
        self.target, self.idle_timeout, self.connect_timeout, self.max_conns = target, idle_timeout, connect_timeout, \
            max_conns
        self.active, self.port, self.sock = 0, 0, None
        self._lock = threading.Lock()
        self._closed = False

    def bind(self, host: str, port: int) -> None:
        self.sock = listen_tcp(host, port)
        self.port = self.sock.getsockname()[1]

    def serve_forever(self) -> None:
        while not self._closed:
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._closed:
                    return
                time.sleep(0.1)
                continue
            with self._lock:
                admitted = self.active < self.max_conns
                if admitted:
                    self.active += 1
            if admitted:
                threading.Thread(target=self._handle, args=(conn,), daemon=True).start()
            else:
                conn.close()

    def close(self) -> None:
        self._closed = True
        if self.sock:
            self.sock.close()

    def _handle(self, conn: socket.socket) -> None:
        target = None
        try:
            target = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            target.settimeout(self.connect_timeout)
            target.connect(self.target)
            self._pipe(conn, target)
        except OSError:
            pass
        finally:
            if target:
                target.close()
            conn.close()
            with self._lock:
                self.active -= 1

    def _pipe(self, conn: socket.socket, target: socket.socket) -> None:
        """Both directions until both ends are done or nothing moves for the idle timeout; an EOF is passed on."""
        conn.settimeout(self.idle_timeout)
        target.settimeout(self.idle_timeout)
        selector = selectors.DefaultSelector()
        selector.register(conn, selectors.EVENT_READ, target)
        selector.register(target, selectors.EVENT_READ, conn)
        open_ends = 2
        try:
            while open_ends:
                events = selector.select(self.idle_timeout)
                if not events:
                    return
                for key, _ in events:
                    data = key.fileobj.recv(65536)
                    if data:
                        key.data.sendall(data)
                        continue
                    selector.unregister(key.fileobj)
                    open_ends -= 1
                    try:
                        key.data.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
        finally:
            selector.close()


def serve(server, banner: str) -> int:
    signal.signal(signal.SIGTERM, lambda *_: server.close())
    print(f"egress-proxy: {banner}", file=sys.stderr, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.close()
    return 0


def run_relay(args) -> int:
    relay = Relay(args.relay, idle_timeout=args.idle_timeout, connect_timeout=args.connect_timeout,
                  max_conns=args.max_conns)
    relay.bind(args.bind, args.port)
    return serve(relay, f"relaying {args.bind}:{relay.port} to unix:{args.relay}")


def parent_of(raw: Optional[str]) -> Optional[tuple]:
    """--parent as (host, port), None without one; an unreadable value ends the start, before anything listens."""
    try:
        return parse_parent(raw) if raw is not None else None
    except ValueError as error:
        print(f"egress-proxy: --parent: {error}, nothing else (no URL, no user, no list)", file=sys.stderr)
        raise SystemExit(2) from None


def ech_of(raw: list) -> list:
    """--ech as host names (lower case, no trailing dot); a value that is not one host name ends the start, before
    anything listens: no .suffix, no address, no port, no pattern, no URL, no list."""
    for host in raw:
        if host.startswith(".") or not is_hostname(host):
            print(f"egress-proxy: --ech: {host!r} is not one host name (no .suffix, address, port, pattern or URL)",
                  file=sys.stderr)
            raise SystemExit(2)
    return list(dict.fromkeys(normalize(host) for host in raw))


def run_proxy(args) -> int:
    try:
        allowlist = Allowlist.load(args.allow_file, args.allow)
    except (OSError, ValueError) as error:
        print(f"egress-proxy: allowlist: {error}", file=sys.stderr)
        return 2
    try:
        private = Private(args.private)
    except ValueError as error:
        print(f"egress-proxy: {error}", file=sys.stderr)
        return 2
    parent, ech = parent_of(args.parent), ech_of(args.ech)
    proxy = Proxy(allowlist, parent=parent, ech=ech, log_path=args.log, idle_timeout=args.idle_timeout, connect_timeout=args.connect_timeout,
                  max_conns=args.max_conns, max_line=args.max_line, max_header=args.max_header, private=private)
    if args.unix:
        try:
            proxy.bind_unix(args.unix)
        except OSError as error:
            print(f"egress-proxy: --unix: {error}, refusing to use it", file=sys.stderr)
            return 2
        where = f"unix:{args.unix}"
    else:
        proxy.bind(args.bind, args.port)
        where = f"{args.bind}:{proxy.port}"
    pairs = f", {len(private.pairs)} private pairs" if private.pairs else ""
    pairs += f", parent {parent[0]}:{parent[1]}" if parent else ""
    pairs += f", ech {' '.join(ech)}" if ech else ""
    return serve(proxy, f"listening on {where}, {len(allowlist.entries)} allowlist entries{pairs}")


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(prog="egress-proxy", description=__doc__.split("\n\n")[0])
    parser.add_argument("--bind", default="127.0.0.1", help="address to listen on, '*' for all IPv4 (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=3128)
    parser.add_argument("--unix", metavar="PATH", help="listen on a new Unix socket at PATH (mode 0600) instead of TCP")
    parser.add_argument("--relay", metavar="PATH",
                        help="relay mode: pipe each TCP connection on --bind/--port to the Unix socket at PATH")
    parser.add_argument("--allow-file", action="append", default=[], help="allowlist file, may repeat")
    parser.add_argument("--allow", action="append", default=[], help="allowlist entry, may repeat")
    parser.add_argument("--private", action="append", default=[], metavar="HOST:PORT",
                        help="a private or loopback address (or the container host alias) and one port that pass "
                             "as they are, may repeat; nothing else private passes")
    parser.add_argument("--parent", metavar="HOST:PORT",
                        help="the one upstream HTTP proxy every allowed public request leaves through (no direct "
                             "dial then, and no fallback); a private pair is still dialled directly")
    parser.add_argument("--ech", action="append", default=[], metavar="HOST",
                        help="a host name whose ClientHello may carry an encrypted_client_hello extension when its "
                             "visible server name is the CONNECT name (a human's exception, [egress] ech); it opens "
                             "no host, may repeat")
    parser.add_argument("--log", help="log file, appended (default standard error)")
    parser.add_argument("--idle-timeout", type=float, default=60.0)
    parser.add_argument("--connect-timeout", type=float, default=10.0)
    parser.add_argument("--max-conns", type=int, default=64)
    parser.add_argument("--max-line", type=int, default=8192)
    parser.add_argument("--max-header", type=int, default=32768)
    args = parser.parse_args(argv)
    if args.unix and args.relay:
        parser.error("--unix and --relay exclude each other")
    return run_relay(args) if args.relay else run_proxy(args)


if __name__ == "__main__":
    sys.exit(main())
