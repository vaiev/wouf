#!/usr/bin/env python3
"""A key proxy for bot runs: the bot holds a dummy key and sends its model calls here; each call under a route's
path prefix goes on over TLS to that route's host with the real key in place of the dummy. Keys come on standard
input only, as NAME=value lines up to an empty line, and the end of standard input ends the proxy. Self-contained
(it is run from its text with `python3 -I -c`), standard library only, Python 3.9+.

Usage: key_proxy.py (--key-port N [--bind ADDR] | --key-unix PATH) --route PREFIX=HOST,HEADER,KEYNAME[,PATH]...
                    [--max-requests N] [--private HOST:PORT]... [--ca-file PATH]
See README.md for the routes, the refusals and the log line."""

from __future__ import annotations

import argparse
import ctypes
import ipaddress
import json
import os
import re
import resource
import signal
import socket
import ssl
import sys
import threading
import time
import urllib.parse
from http import HTTPStatus
from typing import Callable, Iterable, NamedTuple, Optional

# The address checks are a copy of egress_proxy.py's (this file imports nothing of it); a test pins that both
# refuse the same addresses.
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
HOSTNAME = re.compile(rf"(?=.{{1,253}}$){LABEL}(?:\.{LABEL})*", re.ASCII)
TOKEN = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", re.ASCII)
HEAD_END = re.compile(rb"\r?\n\r?\n")
# 100.64/10 (CGNAT, RFC 6598) and 64:ff9b::/96 (NAT64, RFC 6052), built from integers on purpose.
CGNAT = ipaddress.IPv4Network((0x64400000, 10))
NAT64 = ipaddress.IPv6Network(("64:ff9b::", 96))
NAT64_LOCAL = ipaddress.IPv6Network(("64:ff9b:1::", 48))
# What a --private pair may name: loopback, RFC 1918 and IPv6 unique-local, built from integers on purpose; and the
# container host aliases Docker and Podman give the host.
PRIVATE_NETS = (ipaddress.IPv4Network((0x7F000000, 8)), ipaddress.IPv6Network(("::1", 128)),
                ipaddress.IPv4Network((0x0A000000, 8)), ipaddress.IPv4Network((0xAC100000, 12)),
                ipaddress.IPv4Network((0xC0A80000, 16)), ipaddress.IPv6Network(("fc00::", 7)))
HOST_ALIASES = ("host.docker.internal", "host.containers.internal")
PORT = re.compile(r"[1-9][0-9]{0,4}", re.ASCII)

KEY_NAME = re.compile(r"[A-Z_][A-Z0-9_]{0,127}", re.ASCII)
KEY_VALUE = re.compile(r"[\x21-\x7e]{1,4096}", re.ASCII)
SEGMENT = r"[A-Za-z0-9._~!$&'()*+,;=:@-]+"
PATH = re.compile(rf"/|(?:/{SEGMENT})+/?", re.ASCII)
PREFIX = re.compile(r"(?:/[A-Za-z0-9_-][A-Za-z0-9._-]{0,63}){1,8}", re.ASCII)
STATUS_LINE = re.compile(rb"HTTP/1\.[01] ([1-5][0-9][0-9])(?: [^\r\n]*)?")
METHODS = ("GET", "POST")
LOGGED_METHODS = ("GET", "POST", "HEAD", "PUT", "DELETE", "PATCH", "OPTIONS", "CONNECT", "TRACE")
HOP_BY_HOP = {"connection", "keep-alive", "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade",
              "host", "content-length", "expect"}
AUTH_HEADERS = {"authorization", "x-api-key"}
RESPONSE_DROP = {b"connection", b"keep-alive", b"proxy-connection", b"upgrade", b"content-length",
                 b"transfer-encoding", b"trailer"}
CHUNK_SIZE = re.compile(rb"([0-9A-Fa-f]{1,15})[ \t]*(?:;[^\r\n]*)?")
INFORMATIONAL = (100, 103)  # heads read and dropped before the final one; 101 and any other 1xx are refused
RETRYABLE = (502, 503, 504)  # every other answer the proxy makes itself says x-should-retry: false
ERROR_BODY_MAX = 65536  # a non-2xx body is buffered up to this many bytes; a longer one is replaced
RETRY_HEADERS = (b"retry-after", b"x-should-retry")  # what a replaced error body keeps of the upstream's head
JSON_START = re.compile(rb"[ \t\r\n]*[\[{]")
PR_SET_DUMPABLE = 4
PHRASES = {400: "Bad Request", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
           408: "Request Timeout", 411: "Length Required", 413: "Content Too Large", 414: "URI Too Long",
           429: "Too Many Requests", 431: "Request Header Fields Too Large", 502: "Bad Gateway",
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


def _unwrap(ip):
    """The IPv4 address inside a mapped (::ffff:a.b.c.d) or NAT64 (64:ff9b::/96) IPv6 address, else ip."""
    if ip.version == 6 and ip.ipv4_mapped:
        return ip.ipv4_mapped
    if ip.version == 6 and ip in NAT64:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip


def _v6_refusal(ip) -> Optional[str]:
    if ip.version != 6:
        return None
    if ip.sixtofour or ip.teredo or ip in NAT64_LOCAL:
        return "address-tunnel"
    return "address-private" if ip.is_site_local else None


def _refusal(ip) -> Optional[str]:
    ip = _unwrap(ip)
    reason = _v6_refusal(ip)
    if reason:
        return reason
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


def private_address(ip) -> bool:
    """True for a loopback, RFC 1918, ::1 or unique-local address, as it is: nothing is unwrapped."""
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
    """The host:port pairs a route may name although they are private: team passes the one pair of a route to a
    model gateway on the team's own network ([egress] private names it too). A literal is dialled as it is, a host
    alias only where it resolves to private addresses; TLS is checked against the route's host either way."""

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


# Routes


class Route(NamedTuple):
    prefix: str
    host: str
    port: int
    header: str
    key: str
    allowed: tuple

    @property
    def authority(self) -> str:
        return self.host if self.port == 443 else f"{self.host}:{self.port}"


def is_literal(host: str) -> bool:
    """A bracketed IPv6 or a dotted IPv4 literal: the only addresses a route may name (they pass a private pair
    only; any other address is refused at request time)."""
    try:
        if host.startswith("[") and host.endswith("]"):
            return bool(ipaddress.IPv6Address(host[1:-1]))
        return bool(ipaddress.IPv4Address(host))
    except ValueError:
        return False


def split_authority(raw: str) -> tuple:
    """(host, port) of a route's HOST field: a host name or literal, an optional :port, 443 by default."""
    text, port = raw.strip().lower(), "443"
    host = text
    if text.startswith("["):
        end = text.find("]") + 1
        host, rest = text[:end], text[end:]
        if rest:
            port = rest[1:] if rest.startswith(":") else ""
    elif ":" in text:
        host, _, port = text.rpartition(":")
    if not PORT.fullmatch(port) or int(port) > 65535 or not (is_hostname(host) or is_literal(host)):
        raise ValueError(f"route: host {raw.strip()!r} is not a host name or address with an optional :port")
    return normalize(host), int(port)


def clean_path(raw: str) -> bool:
    return bool(PATH.fullmatch(raw)) and not any(segment in (".", "..") for segment in raw.split("/"))


def allowed_path(raw: str) -> str:
    path = raw if raw == "/" else raw.rstrip("/")
    if not path.startswith("/") or not clean_path(path):
        raise ValueError(f"route: allowed path {raw!r} is not a plain /path")
    return path


def parse_route(raw: str) -> Route:
    """One --route PREFIX=HOST,HEADER,KEYNAME[,PATH]...: the PATHs are the allowed path prefixes after the route's
    prefix is cut; none means every path under the prefix."""
    prefix, sep, rest = raw.strip().partition("=")
    fields = [field.strip() for field in rest.split(",")]
    if not sep or len(fields) < 3:
        raise ValueError(f"route: {raw.strip()!r} is not PREFIX=HOST,HEADER,KEYNAME[,PATH]...")
    if not PREFIX.fullmatch(prefix):
        raise ValueError(f"route: prefix {prefix!r} is not /name[/name]... of letters, digits, . _ -")
    host, port = split_authority(fields[0])
    header = fields[1].lower()
    if not TOKEN.fullmatch(header) or header in HOP_BY_HOP or header.startswith("proxy-"):
        raise ValueError(f"route: {fields[1]!r} is not a header the key can go in")
    if not KEY_NAME.fullmatch(fields[2]):
        raise ValueError(f"route: {fields[2]!r} is not a key name (A-Z, 0-9, _)")
    allowed = tuple(dict.fromkeys(allowed_path(path) for path in fields[3:])) or ("/",)
    return Route(prefix, host, port, header, fields[2], allowed)


def tls_context(ca_file: Optional[str] = None) -> ssl.SSLContext:
    """The system's CAs with certificate and host name checks; --ca-file adds exactly one CA ([egress] key_ca, for
    a private route's gateway). Built by hand, not with create_default_context, which would write TLS secrets to a
    set SSLKEYLOGFILE."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # CERT_REQUIRED and check_hostname
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    if hasattr(context, "keylog_filename"):
        context.keylog_filename = None
    if ca_file:
        context.load_verify_locations(cadata=one_ca(ca_file))
    return context


def one_ca(ca_file: str) -> bytes:
    """The DER bytes of the one CA certificate in ca_file, counted in its one PEM block and not in the context's
    store (where a CA the system already holds adds nothing). Every PEM block counts, whatever its label: OpenSSL
    also loads X509 CERTIFICATE and TRUSTED CERTIFICATE."""
    with open(ca_file, encoding="ascii") as handle:
        text = handle.read()
    begin, end = "-----BEGIN CERTIFICATE-----", "-----END CERTIFICATE-----"
    start, stop = text.find(begin), text.find(end)
    if text.count("-----BEGIN ") != 1 or text.count(begin) != 1 or text.count(end) != 1 or stop < start:
        raise ValueError(f"--ca-file: {ca_file} must hold exactly one PEM certificate")
    der = ssl.PEM_cert_to_DER_cert(text[start:stop + len(end)])
    alone = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # an empty store: the block's own certificates only
    alone.load_verify_locations(cadata=der)
    stats = alone.cert_store_stats()
    if stats["x509"] != 1:
        raise ValueError(f"--ca-file: {ca_file} must hold exactly one PEM certificate")
    if stats["x509_ca"] != 1:
        raise ValueError(f"--ca-file: {ca_file} holds a certificate that is no CA")
    return der


def read_keys(stream, limit: int = 64) -> dict:
    """NAME=value lines up to an empty line. An error names the line number or the name, never a value."""
    keys = {}
    for number in range(1, limit + 2):
        line = stream.readline(8192)
        if not line.endswith(b"\n"):
            raise ValueError("keys: standard input ended before the empty line" if len(line) < 8192 else
                             f"keys: line {number} is too long")
        line = line[:-2] if line.endswith(b"\r\n") else line[:-1]
        if not line:
            return keys
        name, sep, value = line.partition(b"=")
        if not sep or not KEY_NAME.fullmatch(name.decode("latin-1")) or \
                not KEY_VALUE.fullmatch(value.decode("latin-1")):
            raise ValueError(f"keys: line {number} is not NAME=value (printable ASCII, no space)")
        if name.decode("ascii") in keys:
            raise ValueError(f"keys: {name.decode('ascii')} is given twice")
        keys[name.decode("ascii")] = value.decode("ascii")
    raise ValueError(f"keys: more than {limit} keys")


class ResponseMask:
    """Masks each key in what an upstream answers, as it is, percent-encoded and with JSON's escaped slash, with as
    many `*` so lengths stay right. A stream keeps a fixed tail, the longest form less one byte, for the next read
    whatever it holds, so when bytes are released says nothing about the key; the tail is released at the end."""

    def __init__(self, values: Iterable[str]):
        forms = set()
        for value in values:
            for form in (value, value.replace("/", "\\/"), urllib.parse.quote(value, safe=""),
                         urllib.parse.quote_plus(value, safe="")):
                forms |= {form, re.sub(r"%[0-9A-F]{2}", lambda hit: hit.group().lower(), form)}
        self.texts = sorted(forms, key=len, reverse=True)
        self.forms = [form.encode("ascii") for form in self.texts]
        self.tail = max((len(form) for form in self.forms), default=1) - 1
        self.pending = b""

    def mask(self, data: bytes) -> bytes:
        for form in self.forms:
            data = data.replace(form, b"*" * len(form))
        return data

    def mask_text(self, text: str) -> str:
        for form in self.texts:
            text = text.replace(form, "*" * len(form))
        return text

    def feed(self, data: bytes) -> bytes:
        buf = self.mask(self.pending + data)
        cut = max(0, len(buf) - self.tail)
        self.pending = buf[cut:]
        return buf[:cut]

    def flush(self) -> bytes:
        rest, self.pending = self.pending, b""
        return rest


def _masked(mask: ResponseMask, value):
    """A decoded JSON value with the keys masked in every string, member names too."""
    if isinstance(value, str):
        return mask.mask_text(value)
    if isinstance(value, list):
        return [_masked(mask, item) for item in value]
    if isinstance(value, dict):
        return {mask.mask_text(name): _masked(mask, item) for name, item in value.items()}
    return value


def masked_error_body(mask: ResponseMask, body: bytes, json_type: bool) -> Optional[bytes]:
    """A whole non-2xx body with the keys masked: JSON is decoded, masked in every string and written again (so
    every JSON escape of a key is caught), anything else is masked as raw bytes. None for a body that looks like
    JSON (by its type or its first byte) but does not decode: bad UTF-8, bad JSON, too deep."""
    if not body.strip():
        return body
    try:
        value = json.loads(body.decode("utf-8"))
        text = json.dumps(_masked(mask, value), ensure_ascii=True, separators=(",", ":"))
    except RecursionError:
        return None
    except ValueError:  # UnicodeDecodeError and JSONDecodeError
        return None if json_type or JSON_START.match(body) else mask.mask(body)
    return mask.mask(text.encode("ascii"))  # the raw forms too: a key with `\` or `"` written again by dumps


def replaced_error_body(code: int) -> bytes:
    """The proxy's own body for an error answer whose body is not passed on."""
    return json.dumps({"type": "error", "error": {
        "type": "upstream_error", "status": code,
        "message": "key-proxy: the upstream's error body was over 64 KiB or could not be decoded, so it was "
                   "replaced"}}, separators=(",", ":")).encode("ascii")


class Framing:
    """The body of an upstream answer, unframed: a chunked body decoded (extensions and trailers dropped), a
    Content-Length body cut at its length, or everything up to the close. Bad framing ends the body where it
    is: what came before is given, `error` is set and nothing after it is given."""

    def __init__(self, chunked: bool, length: Optional[int], max_line: int = 8192, max_trailers: int = 100):
        self.chunked, self.left, self.max_line, self.trailers = chunked, length, max_line, max_trailers
        self.state, self.buf, self.error = "size", b"", False

    @property
    def done(self) -> bool:
        return self.error or self.state == "done" or (not self.chunked and self.left == 0)

    def feed(self, data: bytes) -> bytes:
        if self.done:
            return b""
        if not self.chunked:
            data = data if self.left is None else data[:self.left]
            self.left = None if self.left is None else self.left - len(data)
            return data
        self.buf += data
        out = []
        while not self.done and self.buf:
            if self.state == "data":
                out.append(self.buf[:self.left])
                self.buf, self.left = self.buf[self.left:], self.left - len(out[-1])
                self.state = "crlf" if self.left == 0 else "data"
            elif not self._line():
                break
        return b"".join(out)

    def _line(self) -> bool:
        """Take one line of framing if a whole one is there; False if it is not yet."""
        end = self.buf.find(b"\n")
        if end < 0:
            self.error = len(self.buf) > self.max_line
            return False
        line, self.buf = self.buf[:end].rstrip(b"\r"), self.buf[end + 1:]
        self.error = len(line) > self.max_line
        if self.state == "crlf":
            self.state, self.error = "size", self.error or line != b""
        elif self.state == "size":
            self._size(line)
        else:  # a trailer line, dropped; the empty line ends the body
            self.trailers -= 1
            self.state, self.error = "done" if not line else "trailer", self.error or self.trailers < 0
        return True

    def _size(self, line: bytes) -> None:
        size = CHUNK_SIZE.fullmatch(line)
        if not size:
            self.error = True
            return
        self.left = int(size.group(1), 16)
        self.state = "data" if self.left else "trailer"


# The proxy


class Refuse(Exception):
    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status, self.reason = status, reason


def listen_tcp(host: str, port: int) -> socket.socket:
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


def request_line(line: str) -> tuple:
    parts = line.split(" ")
    if len(parts) != 3 or not TOKEN.fullmatch(parts[0]) or not parts[1] or \
            any(ord(c) < 0x21 or ord(c) == 0x7F for c in parts[1]):
        raise Refuse(400, "bad-request")
    if parts[2] not in ("HTTP/1.0", "HTTP/1.1"):
        raise Refuse(505 if parts[2].startswith("HTTP/") else 400, "bad-version")
    return parts[0], parts[1]


def header_fields(lines: list) -> list:
    """(name, value) pairs; a malformed name or a control byte in a value (a bare CR survives the line split and
    would end the header upstream; tab is allowed) is refused."""
    headers = []
    for line in lines:
        name, sep, value = line.partition(":")
        if not sep or not TOKEN.fullmatch(name) or any(ord(c) < 0x20 and c != "\t" or ord(c) == 0x7F for c in value):
            raise Refuse(400, "bad-header")
        headers.append((name, value.strip()))
    return headers


class KeyProxy:
    def __init__(self, routes: Iterable[Route], keys: Optional[dict], context: ssl.SSLContext,
                 private: Optional[Private] = None, max_requests: Optional[int] = None, log=None,
                 resolve: Callable = socket.getaddrinfo, connect: Callable = default_connect,
                 idle_timeout: float = 60.0, connect_timeout: float = 10.0, upstream_timeout: float = 600.0,
                 max_conns: int = 64, max_line: int = 8192, max_header: int = 65536, max_headers: int = 100,
                 max_body: int = 64 << 20, parent: Optional[tuple] = None):
        self.parent = parent
        self.routes = tuple(sorted(routes, key=lambda route: len(route.prefix), reverse=True))
        if len({route.prefix for route in self.routes}) != len(self.routes):
            raise ValueError("route: a prefix is given twice")
        self.context, self.private, self.max_requests = context, private or Private(), max_requests
        self.resolve, self.connect, self.log_file = resolve, connect, log or sys.stderr
        self.idle_timeout, self.connect_timeout, self.upstream_timeout = idle_timeout, connect_timeout, \
            upstream_timeout
        self.max_conns, self.max_line, self.max_header, self.max_headers, self.max_body = max_conns, max_line, \
            max_header, max_headers, max_body
        self.active, self.requests, self.port, self.sock, self.unix_path = 0, 0, 0, None, None
        self._keys, self._cap_logged, self._closed = {}, False, False
        self._lock, self._log_lock = threading.Lock(), threading.Lock()
        self._busy = threading.BoundedSemaphore(max(1, max_conns))
        if keys is not None:
            self.load_keys(keys)

    def load_keys(self, keys: dict) -> None:
        """Keep the value of each route's key name, nothing else; a route without its key is an error."""
        missing = sorted({route.key for route in self.routes if route.key not in keys})
        if missing:
            raise ValueError(f"keys: no value for {', '.join(missing)} on standard input")
        self._keys = {route.key: keys[route.key] for route in self.routes}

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

    # One connection, one request

    def _refuse_busy(self, conn: socket.socket) -> None:
        try:
            self._log_request({"route": "-", "path": "-", "method": "-", "status": 503, "reason": "busy", "out": 0,
                               "in": 0, "ms": 0})
            self._reply(conn, 503)
        finally:
            conn.close()
            self._busy.release()

    def _handle(self, conn: socket.socket) -> None:
        rec = {"route": "-", "path": "-", "method": "-", "status": 0, "reason": "error", "out": 0, "in": 0}
        start, opened, status = time.monotonic(), [], 0
        try:
            conn.settimeout(self.idle_timeout)
            self._serve_one(conn, rec, opened)
        except Refuse as refused:
            rec["reason"], status = refused.reason, refused.status
        except OSError:
            if not rec["status"]:  # before an answer was passed on: the upstream failed
                rec["reason"], status = "upstream", 502
        except Exception:  # noqa: BLE001 - a bug is answered and logged by its kind only, never with a traceback
            rec["reason"], status = "internal", 0 if rec["status"] else 502
        finally:
            for sock in opened:
                sock.close()
            rec["status"] = rec["status"] or status
            rec["ms"] = int((time.monotonic() - start) * 1000)
            self._log_request(rec)  # before the answer, so the line is written when the client reads it
            if status:
                self._reply(conn, status)
            conn.close()
            with self._lock:
                self.active -= 1

    def _serve_one(self, conn: socket.socket, rec: dict, opened: list) -> None:
        method, target, headers, early = self._read_request(conn)
        rec["method"] = method if method in LOGGED_METHODS else "-"
        if method not in METHODS:
            raise Refuse(405, "method")
        route, target = self._route(target, rec)
        head, length, expect = self._upstream_head(method, route, target, headers)
        self._count()
        upstream = self._open(route, opened)
        upstream.sendall(head)
        if expect and length > len(early):
            conn.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
        self._send_body(conn, upstream, early, length, rec)
        self._answer(conn, upstream, rec)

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
            except OSError:
                raise Refuse(0, "closed") from None
            if not data:
                raise Refuse(0, "closed" if not buf else "incomplete")
            buf += data
        conn.settimeout(self.idle_timeout)
        head, rest = buf[:end.start()], buf[end.end():]
        return self._parse_head(head) + (rest,)

    def _parse_head(self, head: bytes) -> tuple:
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
        return request_line(text[0]) + (header_fields(text[1:]),)

    def _route(self, target: str, rec: dict) -> tuple:
        """The route and the upstream target: an origin-form path under a route's prefix, with the prefix cut and
        the rest under one of the route's allowed paths. No absolute URL, `..`, `%`, `\\` or empty segment."""
        if not target.startswith("/") or "#" in target:
            raise Refuse(400, "bad-target")
        path, sep, query = target.partition("?")
        if not clean_path(path):
            raise Refuse(400, "bad-path")
        route = next((r for r in self.routes if path == r.prefix or path.startswith(r.prefix + "/")), None)
        if route is None:
            raise Refuse(404, "no-route")
        rec["route"] = route.prefix
        rest = path[len(route.prefix):] or "/"
        allowed = next((a for a in route.allowed if a == "/" or rest == a or rest.startswith(a + "/")), None)
        if allowed is None:
            raise Refuse(403, "path")
        rec["path"] = allowed
        return route, rest + sep + query

    def _upstream_head(self, method: str, route: Route, target: str, headers: list) -> tuple:
        """The request head for upstream: the client's headers without hop-by-hop, Proxy-*, Host and any auth
        header, then the route's host and its real key; a body only with a Content-Length."""
        lower = [(name.lower(), value) for name, value in headers]
        length = self._length(lower)
        listed = {token.strip().lower() for name, value in lower if name == "connection" for token in value.split(",")}
        drop = HOP_BY_HOP | AUTH_HEADERS | listed | {route.header, "accept-encoding"}
        kept = [f"{name}: {value}\r\n" for name, value in headers
                if name.lower() not in drop and not name.lower().startswith("proxy-")]
        key = self._keys[route.key]
        auth = f"Bearer {key}" if route.header == "authorization" else key
        lines = [f"{method} {target} HTTP/1.1\r\n", f"Host: {route.authority}\r\n", *kept,
                 f"{route.header}: {auth}\r\n", "Accept-Encoding: identity\r\n"]
        if length or method == "POST":
            lines.append(f"Content-Length: {length}\r\n")
        lines.append("Connection: close\r\n\r\n")
        expect = any(name == "expect" and value.lower() == "100-continue" for name, value in lower)
        return "".join(lines).encode("ascii"), length, expect

    def _length(self, lower: list) -> int:
        """The body's length: Content-Length only (a chunked body is refused), one value, within max_body."""
        if any(name == "transfer-encoding" for name, _ in lower):
            raise Refuse(411, "length-required")
        values = {value.strip() for name, value in lower if name == "content-length"}
        if not values:
            return 0
        value = values.pop()
        if values or not value.isdigit() or len(value) > 15:
            raise Refuse(400, "bad-length")
        if int(value) > self.max_body:
            raise Refuse(413, "body-too-large")
        return int(value)

    def _count(self) -> None:
        """The request cap: each routed request counts; past the cap it is answered 429, logged once."""
        if self.max_requests is None:
            return
        with self._lock:
            self.requests += 1
            over = self.requests > self.max_requests
            first = over and not self._cap_logged
            self._cap_logged = self._cap_logged or over
        if first:
            self._write(f"key-proxy: request cap {self.max_requests} reached")
        if over:
            raise Refuse(429, "cap")

    def _open(self, route: Route, opened: list) -> socket.socket:
        raw = self._dial(route.host, route.port)
        opened.append(raw)
        raw.settimeout(self.connect_timeout)
        try:
            upstream = self.context.wrap_socket(raw, server_hostname=route.host.strip("[]"))
        except (OSError, ValueError):
            raise Refuse(502, "tls") from None
        opened.append(upstream)
        upstream.settimeout(self.upstream_timeout)
        return upstream

    def _dial(self, host: str, port: int) -> socket.socket:
        """Resolve once, refuse if any answer is not public, and connect to exactly the checked addresses. A
        private pair: a literal is connected as it is, an alias must resolve to private addresses only."""
        private = self.private.allows(host, str(port))
        if not private and is_ip_literal(host):
            raise Refuse(403, "ip-literal")
        if not private and port != 443:
            raise Refuse(403, "port")
        if self.parent and not private:
            return self._parent_tunnel(host)
        infos = self._lookup(host, port, private)
        for info in infos:
            reason = self._private_refusal(info) if private else address_refusal(str(info[4][0]))
            if reason:
                raise Refuse(403, reason)
        for family, _, _, _, sockaddr in infos:
            try:
                return self.connect(family, sockaddr, self.connect_timeout)
            except OSError:
                continue
        raise Refuse(502, "upstream")

    def _parent_tunnel(self, host: str) -> socket.socket:
        """A tunnel to host:443 through the upstream proxy the human named; there is no direct dial beside it. The
        parent's answer is untrusted: its head is read with the request's caps inside the connect timeout, only
        the status is used, and a byte after the head ends the request (TLS starts with the client, so none is
        due). The TLS connection to the route's host, and the check of its certificate, run inside the tunnel."""
        name, port = self.parent
        try:
            if name.startswith("["):
                infos = [(socket.AF_INET6, 0, 0, "", (name[1:-1], port, 0, 0))]
            elif is_ip_literal(name):
                infos = [(socket.AF_INET, 0, 0, "", (name, port))]
            else:
                infos = self.resolve(name, port, 0, socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            raise Refuse(502, "parent") from None
        for family, _, _, _, sockaddr in infos:
            try:
                upstream = self.connect(family, sockaddr, self.connect_timeout)
            except OSError:
                continue
            try:
                self._ask_parent(upstream, f"{normalize(host)}:443")
            except (Refuse, OSError) as error:
                upstream.close()
                raise error if isinstance(error, Refuse) else Refuse(502, "parent") from None
            return upstream
        raise Refuse(502, "parent")

    def _ask_parent(self, upstream: socket.socket, target: str) -> None:
        deadline = time.monotonic() + self.connect_timeout
        upstream.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode("ascii"))
        status, rest = b"1", b""
        for _ in range(MAX_INTERIM + 1):  # a few interim (1xx) answers are read and dropped
            if status.startswith(b"1"):
                status, rest = self._parent_head(upstream, rest, deadline)
        if rest or status.startswith(b"1"):
            raise Refuse(502, "parent")
        if not status.startswith(b"2"):
            raise Refuse(502, "parent-refused")

    def _parent_head(self, upstream: socket.socket, buf: bytes, deadline: float) -> tuple:
        while not HEAD_END.search(buf):
            left = deadline - time.monotonic()
            if left <= 0 or len(buf) > self.max_line + self.max_header:
                raise Refuse(502, "parent")
            upstream.settimeout(left)
            data = upstream.recv(4096)
            if not data:
                raise Refuse(502, "parent")
            buf += data
        end = HEAD_END.search(buf)
        lines = buf[:end.start()].split(b"\n")
        status = PARENT_STATUS.fullmatch(lines[0])
        if not status or any(len(x) > self.max_line for x in lines) or len(lines) - 1 > self.max_headers:
            raise Refuse(502, "parent")
        if status.group(1) == b"407":
            raise Refuse(502, "parent-auth")
        return status.group(1), buf[end.end():]

    def _lookup(self, host: str, port: int, private: bool) -> list:
        if private and host.startswith("["):
            return [(socket.AF_INET6, 0, 0, "", (ipaddress.IPv6Address(host[1:-1]).compressed, port, 0, 0))]
        if private and host not in HOST_ALIASES:
            return [(socket.AF_INET, 0, 0, "", (host, port))]
        try:
            infos = self.resolve(host, port, 0, socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            raise Refuse(502, "resolve") from None
        if not infos:
            raise Refuse(502, "resolve")
        return list(infos)

    @staticmethod
    def _private_refusal(info) -> Optional[str]:
        try:
            ok = private_address(ipaddress.ip_address(str(info[4][0]).split("%", 1)[0]))
        except ValueError:
            ok = False
        return None if ok else "private-alias-not-private"

    def _send_body(self, conn: socket.socket, upstream, early: bytes, length: int, rec: dict) -> None:
        """Exactly Content-Length bytes of the client's body; any later byte (a second request) is not sent."""
        data = early[:length]
        if data:
            upstream.sendall(data)
        left = length - len(data)
        while left > 0:
            try:
                data = conn.recv(min(65536, left))
            except socket.timeout:
                raise Refuse(408, "timeout") from None
            if not data:
                raise Refuse(400, "incomplete")
            upstream.sendall(data)
            left -= len(data)
        rec["out"] = length

    def _answer(self, conn: socket.socket, upstream, rec: dict) -> None:
        """Pass the final answer on through the key mask, with Connection: close. A 2xx streams as it comes,
        unframed and ended by the close; any other status is buffered and masked whole. A redirect, an encoded
        body (which the mask could not read) or another transfer coding is refused."""
        code, lines, rest = self._final_head(upstream)
        framing = self._framing(code, lines)
        mask = ResponseMask(self._keys.values())
        rec["status"], rec["reason"] = code, "ok"
        if 200 <= code < 300:
            self._answer_stream(conn, upstream, rec, mask, framing, self._head(code, lines) + framing.feed(rest))
        else:
            self._answer_error(conn, upstream, rec, mask, framing, (code, lines, rest))

    def _head(self, code: int, lines: list, extra: tuple = ()) -> bytes:
        """The head for the client: the standard phrase (not the upstream's), the kept headers, Connection: close."""
        kept = [line for line in lines if self._keep_response_header(line)]
        first = f"HTTP/1.1 {code} {self._phrase(code)}".encode("ascii")
        return b"\r\n".join([first, *kept, *extra, b"Connection: close"]) + b"\r\n\r\n"

    def _answer_stream(self, conn: socket.socket, upstream, rec: dict, mask: ResponseMask, framing: Framing,
                       start: bytes) -> None:
        """The head and the decoded body as it arrives, with no Content-Length or Transfer-Encoding; the mask's
        fixed tail is released at the end and counted in the bytes in."""
        out = mask.feed(start)
        conn.sendall(out)
        rec["in"] = len(out)
        try:
            self._stream(conn, upstream, rec, mask, framing)
        finally:
            out = mask.flush()
            conn.sendall(out)
            rec["in"] += len(out)

    def _answer_error(self, conn: socket.socket, upstream, rec: dict, mask: ResponseMask, framing: Framing,
                      final: tuple) -> None:
        """A non-2xx answer with its whole decoded body masked and a Content-Length. A body over ERROR_BODY_MAX or
        one that does not decode is replaced by the proxy's own JSON, which keeps only RETRY_HEADERS of the head."""
        code, lines, rest = final
        body = self._error_body(upstream, framing, rest)
        json_type = any(name.strip().lower() == b"content-type" and b"json" in value.lower()
                        for name, _, value in (line.partition(b":") for line in lines))
        body = None if body is None else masked_error_body(mask, body, json_type)
        if body is None:
            lines = [line for line in lines if line.partition(b":")[0].strip().lower() in RETRY_HEADERS]
            lines.append(b"Content-Type: application/json")
            body, rec["reason"] = replaced_error_body(code), "error-replaced"
        out = mask.mask(self._head(code, lines, (b"Content-Length: %d" % len(body),))) + body
        conn.sendall(out)
        rec["in"] = len(out)

    @staticmethod
    def _error_body(upstream, framing: Framing, rest: bytes) -> Optional[bytes]:
        """The whole decoded body, or None when it is over ERROR_BODY_MAX, badly framed, cut or timed out."""
        parts = [framing.feed(rest)]
        size = len(parts[0])
        while not framing.done and size <= ERROR_BODY_MAX:
            try:
                data = upstream.recv(65536)
            except OSError:  # a timeout too
                return None
            if not data:
                if framing.chunked or framing.left is not None:
                    return None
                break
            parts.append(framing.feed(data))
            size += len(parts[-1])
        return None if framing.error or size > ERROR_BODY_MAX else b"".join(parts)

    def _final_head(self, upstream) -> tuple:
        """The final head's status and header lines, and what came after it. 100 and 103 heads are read and
        dropped; 101 (no Upgrade here) and any other 1xx are refused; the redirect check runs on the final head."""
        rest = b""
        for _ in range(16):
            head, rest = self._response_head(upstream, rest)
            lines = [line.rstrip(b"\r") for line in head.split(b"\n")]
            status = STATUS_LINE.fullmatch(lines[0])
            if not status:
                raise Refuse(502, "bad-response")
            code = int(status.group(1))
            if code not in INFORMATIONAL:
                break
        else:
            raise Refuse(502, "bad-response")
        if code == 101:
            raise Refuse(502, "upgrade")
        if code < 200:
            raise Refuse(502, "bad-response")
        if 300 <= code < 400:
            raise Refuse(502, "redirect")
        return code, lines[1:], rest

    def _framing(self, code: int, lines: list) -> Framing:
        """How the final head frames its body: identity content only, then chunked alone, a Content-Length, or
        the close. 204 has no body."""
        fields = [(name.strip().lower(), value.strip().lower())
                  for name, _, value in (line.partition(b":") for line in lines)]
        if any(name == b"content-encoding" and value not in (b"", b"identity") for name, value in fields):
            raise Refuse(502, "encoding")
        codings = [token.strip() for name, value in fields if name == b"transfer-encoding"
                   for token in value.split(b",") if token.strip()]
        if any(name == b"transfer-encoding" for name, _ in fields):
            if codings != [b"chunked"]:
                raise Refuse(502, "transfer-coding")
            return Framing(True, None, self.max_line)
        length = 0 if code == 204 else self._content_length(fields)
        return Framing(False, length, self.max_line)

    @staticmethod
    def _content_length(fields: list) -> Optional[int]:
        """One Content-Length value, or None for a body that ends with the close."""
        lengths = {value for name, value in fields if name == b"content-length"}
        if len(lengths) > 1 or not all(value.isdigit() and len(value) <= 15 for value in lengths):
            raise Refuse(502, "bad-response")
        return int(lengths.pop()) if lengths else None

    @staticmethod
    def _stream(conn: socket.socket, upstream, rec: dict, mask: ResponseMask, framing: Framing) -> None:
        while not framing.done:
            try:
                data = upstream.recv(65536)
            except socket.timeout:
                rec["reason"] = "timeout"
                return
            except OSError:
                return
            if not data:
                rec["reason"] = "ok" if framing.left is None and not framing.chunked else "upstream-cut"
                return
            data = mask.feed(framing.feed(data))
            conn.sendall(data)
            rec["in"] += len(data)
        if framing.error:
            rec["reason"] = "bad-chunked"

    @staticmethod
    def _phrase(code: int) -> str:
        try:
            return HTTPStatus(code).phrase
        except ValueError:
            return "Status"

    @staticmethod
    def _keep_response_header(line: bytes) -> bool:
        name, sep, _ = line.partition(b":")
        name = name.strip().lower()
        return bool(sep) and name not in RESPONSE_DROP and not name.startswith(b"proxy-")

    def _response_head(self, upstream, buf: bytes = b"") -> tuple:
        while True:
            end = HEAD_END.search(buf)
            if end:
                return buf[:end.start()], buf[end.end():]
            if len(buf) > self.max_line + self.max_header:
                raise Refuse(502, "bad-response")
            data = upstream.recv(65536)
            if not data:
                raise Refuse(502, "upstream")
            buf += data

    def _reply(self, conn: socket.socket, status: int) -> None:
        """Send the status with no body, then drop what the client already sent, so it reads the answer."""
        try:
            conn.settimeout(1.0)
            retry = "" if status in RETRYABLE else "x-should-retry: false\r\n"
            conn.sendall(f"HTTP/1.1 {status} {PHRASES[status]}\r\nContent-Length: 0\r\n{retry}Connection: close\r\n\r\n"
                         .encode("ascii"))
            conn.shutdown(socket.SHUT_WR)
            conn.setblocking(False)
            for _ in range(16):
                if not conn.recv(65536):
                    break
        except OSError:
            pass

    def _log_request(self, rec: dict) -> None:
        status = rec["status"] or "-"
        self._write(f"route={rec['route']} path={rec['path']} method={rec['method']} status={status} "
                    f"reason={rec['reason']} bytes_out={rec['out']} bytes_in={rec['in']} ms={rec['ms']}")

    def _write(self, text: str) -> None:
        # Every field comes from the routes or a fixed set; masking the values is a last guard only.
        for value in self._keys.values():
            text = text.replace(value, "[masked]")
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with self._log_lock:
            try:
                self.log_file.write(f"{stamp} {text}\n")
                self.log_file.flush()
            except (OSError, ValueError):
                pass


# The program


def quiet_hook(exc_type, *_) -> None:
    """An uncaught error is named by its kind only: a traceback could quote a header line with a key."""
    print(f"key-proxy: internal error ({getattr(exc_type, '__name__', 'unknown')})", file=sys.stderr, flush=True)


def quiet_thread_hook(args) -> None:
    quiet_hook(args.exc_type)


def fail(message: str) -> int:
    print(f"key-proxy: {message}", file=sys.stderr, flush=True)
    return 2


def stop(*_) -> None:
    raise SystemExit(0)


def positive(raw: str) -> int:
    if not raw.isdigit() or int(raw) < 1:
        raise argparse.ArgumentTypeError(f"{raw!r} is not a whole number of 1 or more")
    return int(raw)


def parse_args(argv: Optional[list]):
    parser = argparse.ArgumentParser(prog="key-proxy", description=__doc__.split("\n\n")[0])
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--key-port", type=int, metavar="N", help="listen on TCP port N at --bind")
    where.add_argument("--key-unix", metavar="PATH", help="listen on a new Unix socket at PATH (mode 0600)")
    parser.add_argument("--bind", default="127.0.0.1", metavar="ADDR", help="address for --key-port (127.0.0.1)")
    parser.add_argument("--route", action="append", required=True, metavar="PREFIX=HOST,HEADER,KEYNAME[,PATH]...",
                        help="a route, may repeat")
    parser.add_argument("--max-requests", type=positive, metavar="N", help="answer 429 after N routed requests")
    parser.add_argument("--private", action="append", default=[], metavar="HOST:PORT",
                        help="a private address and port a route may name (a model gateway on the team's "
                             "network), may repeat")
    parser.add_argument("--parent", metavar="HOST:PORT",
                        help="the one upstream HTTP proxy every route's public host is reached through (no direct "
                             "dial then, and no fallback); a private pair is still dialled directly")
    parser.add_argument("--ca-file", metavar="PATH",
                        help="one more CA for the upstream checks (one PEM certificate)")
    return parser.parse_args(argv)


def build(args) -> KeyProxy:
    try:
        parent = parse_parent(args.parent) if args.parent is not None else None
    except ValueError as error:
        raise ValueError(f"--parent: {error}, nothing else (no URL, no user, no list)") from None
    return KeyProxy([parse_route(raw) for raw in args.route], None, tls_context(args.ca_file),
                    private=Private(args.private), max_requests=args.max_requests, parent=parent)


def listen(proxy: KeyProxy, args) -> str:
    if args.key_unix:
        proxy.bind_unix(args.key_unix)
        return f"unix:{args.key_unix}"
    proxy.bind(args.bind, args.key_port)
    return f"{args.bind}:{proxy.port}"


def banner(proxy: KeyProxy, args, where: str) -> str:
    extra = [f"request cap {args.max_requests}"] if args.max_requests else []
    extra += [f"{len(proxy.private.pairs)} private pairs"] if proxy.private.pairs else []
    extra += [f"parent {proxy.parent[0]}:{proxy.parent[1]}"] if proxy.parent else []
    extra += ["1 added CA"] if args.ca_file else []
    return ", ".join([f"key-proxy: listening on {where}", f"{len(proxy.routes)} routes", *extra])


def wait_for_eof(stream) -> None:
    read = getattr(stream, "read1", stream.read)
    while True:
        try:
            if not read(65536):
                return
        except OSError:
            return


def run(proxy: KeyProxy, args, where: str, stdin) -> int:
    try:
        proxy.load_keys(read_keys(stdin))
    except ValueError as error:
        return fail(str(error))
    print(banner(proxy, args, where), file=sys.stderr, flush=True)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    wait_for_eof(stdin)
    return 0


def no_core_dumps() -> Optional[str]:
    """RLIMIT_CORE 0 and, on Linux, not dumpable: a core_pattern pipe ignores the limit, the dumpable flag it does
    not (it also keeps other processes of the user from ptrace and /proc/<pid>/mem). None, or what failed."""
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (OSError, ValueError):
        return "cannot set RLIMIT_CORE to 0"
    if not sys.platform.startswith("linux"):
        return None
    try:
        failed = ctypes.CDLL(None, use_errno=True).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0
    except (OSError, AttributeError):
        failed = True
    return "cannot clear the dumpable flag (prctl)" if failed else None


def main(argv: Optional[list] = None) -> int:
    sys.excepthook, threading.excepthook = quiet_hook, quiet_thread_hook
    error = no_core_dumps()  # before any key is read: no core dump holds one
    if error:
        return fail(f"{error}, refusing to read keys")
    args = parse_args(argv)
    try:
        proxy = build(args)
    except (OSError, ValueError) as error:
        return fail(str(error))
    try:
        where = listen(proxy, args)
    except OSError as error:
        return fail(f"{'--key-unix' if args.key_unix else '--key-port'}: {error}, refusing to use it")
    signal.signal(signal.SIGTERM, stop)
    try:
        return run(proxy, args, where, sys.stdin.buffer)
    finally:
        proxy.close()


if __name__ == "__main__":
    sys.exit(main())
