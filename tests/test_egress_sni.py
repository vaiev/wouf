"""The server name of a tunnel (T-70): after an allowed public `CONNECT name:443` the egress proxy reads the bot's
ClientHello before any byte of it goes on, and refuses a tunnel whose server name is another, missing or hidden.
Real hellos come from the standard library's ssl module (tests/test_egress_proxy.py::client_hello); the ones no
client makes on request are built here by hand, field by field. Every socket stays on loopback."""

from __future__ import annotations

import random
import socket
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_egress_proxy import HELLO, ProxyCase, client_hello, ep, read_head, v4  # noqa: E402
from test_egress_parent import LOOP, ParentCase  # noqa: E402

REASONS = {"not-tls", "sni-missing", "sni-mismatch", "ech", "hello"}


# A ClientHello by hand (RFC 8446 section 4.1.2, RFC 6066 section 3), for the shapes no real client sends on request.

def u16(value: int) -> bytes:
    return value.to_bytes(2, "big")


def extension(kind: int, data: bytes) -> bytes:
    """Extension: extension_type (2 bytes), extension_data<0..2^16-1> (2-byte length, then the data)."""
    return u16(kind) + u16(len(data)) + data


def server_name(*names: bytes, kind: int = 0) -> bytes:
    """server_name (type 0): ServerNameList, a 2-byte length, then per entry name_type (1 byte, host_name = 0) and
    HostName<1..2^16-1> (2-byte length, then the name)."""
    entries = b"".join(bytes([kind]) + u16(len(name)) + name for name in names)
    return extension(0, u16(len(entries)) + entries)


def ech(outer: bool = True) -> bytes:
    """encrypted_client_hello, code point 0xfe0d (RFC 9849, "TLS Encrypted Client Hello", section 5)."""
    if not outer:
        return extension(0xFE0D, b"\x01")  # ECHClientHelloType inner (1): no further field
    data = (b"\x00"              # ECHClientHelloType outer (0)
            + u16(0x0001)        # HpkeSymmetricCipherSuite.kdf_id: HKDF-SHA256
            + u16(0x0001)        # HpkeSymmetricCipherSuite.aead_id: AES-128-GCM
            + b"\x2a"            # config_id: the ECHConfig the client chose, one byte
            + u16(32) + b"\x11" * 32    # enc<0..2^16-1>: the HPKE encapsulated key, an X25519 share of 32 bytes
            + u16(64) + b"\x22" * 64)   # payload<1..2^16-1>: the encrypted inner ClientHello (filler here)
    return extension(0xFE0D, data)


def hello_body(extensions: bytes | None) -> bytes:
    """ClientHello: legacy_version, random, legacy_session_id, cipher_suites, legacy_compression_methods, then the
    extensions block, which a hello may leave out (None)."""
    body = (b"\x03\x03"                # legacy_version: 0x0303, as TLS 1.3 sends it
            + b"\x5a" * 32             # random: 32 bytes
            + b"\x20" + b"\x33" * 32   # legacy_session_id<0..32>: 1-byte length, 32 bytes
            + u16(4) + b"\x13\x01\x13\x02"  # cipher_suites<2..2^16-2>: 2-byte length, two suites
            + b"\x01\x00")             # legacy_compression_methods<1..2^8-1>: 1-byte length, null (0)
    return body if extensions is None else body + u16(len(extensions)) + extensions


def handshake(body: bytes, kind: int = 1) -> bytes:
    """Handshake: msg_type (1 byte, client_hello = 1), length (3 bytes), the message."""
    return bytes([kind]) + len(body).to_bytes(3, "big") + body


def records(message: bytes, sizes: tuple = (), kind: int = 0x16) -> bytes:
    """TLSPlaintext records carrying `message`: content_type (1 byte, handshake = 22), legacy_record_version (2
    bytes), length (2 bytes), the fragment. `sizes` cuts the message into fragments of those lengths, the rest last."""
    out, pos = b"", 0
    for size in (*sizes, len(message)):
        fragment, pos = message[pos:pos + size], pos + size
        if fragment:
            out += bytes([kind]) + b"\x03\x01" + u16(len(fragment)) + fragment
    return out


def by_hand(*extensions: bytes) -> bytes:
    return records(handshake(hello_body(b"".join(extensions))))


def message_of(hello: bytes) -> bytes:
    """The handshake message inside records (the fragments joined)."""
    out, pos = b"", 0
    while pos < len(hello):
        length = int.from_bytes(hello[pos + 3:pos + 5], "big")
        out, pos = out + hello[pos + 5:pos + 5 + length], pos + 5 + length
    return out


class BuilderTest(unittest.TestCase):
    """The hand-made hello reads as the real one does, so the refusals below test the check, not the builder."""

    def test_a_hand_made_hello_with_the_name_passes_the_check(self) -> None:
        body = message_of(by_hand(server_name(b"allowed.example")))[4:]
        self.assertIsNone(ep.hello_refusal(body, "allowed.example"))

    def test_the_real_hello_is_one_handshake_record(self) -> None:
        self.assertEqual(HELLO[:3], b"\x16\x03\x01")
        self.assertEqual(message_of(HELLO)[0], 1)


class HelloParseTest(unittest.TestCase):
    """ep.hello_refusal reads a ClientHello's body (after the 4-byte handshake header) and names the reason."""

    def refusal(self, hello: bytes, host: str = "allowed.example"):
        return ep.hello_refusal(message_of(hello)[4:], host)

    def test_the_real_hellos(self) -> None:
        self.assertIsNone(self.refusal(HELLO))
        self.assertIsNone(self.refusal(client_hello("Allowed.Example."), "allowed.example."))
        self.assertEqual(self.refusal(client_hello("other.example")), "sni-mismatch")
        self.assertEqual(self.refusal(client_hello(None)), "sni-missing")

    def test_the_name_is_compared_in_lower_case_without_a_trailing_dot(self) -> None:
        for name in (b"ALLOWED.example", b"allowed.example.", b"Allowed.Example."):
            with self.subTest(name=name):
                self.assertIsNone(self.refusal(by_hand(server_name(name))))
        for name in (b"allowed.example..", b"allowed.exampl", b"xallowed.example", b"allowed.example\x00",
                     b"files.allowed.example", "allowed.éxample".encode()):
            with self.subTest(name=name):
                self.assertEqual(self.refusal(by_hand(server_name(name))), "sni-mismatch")

    def test_exactly_one_host_name(self) -> None:
        self.assertEqual(self.refusal(by_hand(server_name(b"allowed.example", b"other.example"))), "sni-mismatch")
        self.assertEqual(self.refusal(by_hand(server_name(b"allowed.example", b"allowed.example"))), "sni-mismatch")
        self.assertEqual(self.refusal(by_hand(server_name(b"allowed.example", kind=1))), "sni-mismatch")
        self.assertEqual(self.refusal(by_hand(server_name())), "sni-missing")

    def test_no_extensions_or_no_server_name_is_missing(self) -> None:
        self.assertEqual(self.refusal(records(handshake(hello_body(None)))), "sni-missing")
        self.assertEqual(self.refusal(by_hand()), "sni-missing")
        self.assertEqual(self.refusal(by_hand(extension(10, u16(2) + u16(29)))), "sni-missing")

    def test_an_encrypted_client_hello_is_refused_whatever_the_outer_name(self) -> None:
        self.assertEqual(self.refusal(by_hand(server_name(b"allowed.example"), ech())), "ech")
        self.assertEqual(self.refusal(by_hand(ech(), server_name(b"allowed.example"))), "ech")
        self.assertEqual(self.refusal(by_hand(ech(outer=False))), "ech")

    def test_a_second_extension_of_one_type_is_refused(self) -> None:
        # Which of two server_name extensions a server reads is its own choice: the proxy accepts neither.
        twice = by_hand(server_name(b"allowed.example"), server_name(b"other.example"))
        self.assertEqual(self.refusal(twice), "hello")
        self.assertEqual(self.refusal(by_hand(server_name(b"allowed.example"), extension(10, b""),
                                              extension(10, b""))), "hello")

    def test_lengths_that_do_not_add_up_are_refused(self) -> None:
        good = message_of(by_hand(server_name(b"allowed.example")))[4:]
        self.assertEqual(ep.hello_refusal(good + b"\x00", "allowed.example"), "hello")  # a byte after the block
        sni_list = u16(len(b"allowed.example") + 3) + b"\x00" + u16(15) + b"allowed.example"
        for data in (sni_list + b"\x00",                 # a byte after the list
                     u16(200) + sni_list[2:],            # the list says more than there is
                     sni_list[:-1],                      # the name is cut
                     u16(1) + b"\x00",                   # an entry without its length
                     b"\x00"):                           # not even the list's length
            with self.subTest(data=data):
                self.assertEqual(self.refusal(by_hand(extension(0, data))), "hello")

    def test_vectors_outside_their_bounds_are_refused(self) -> None:
        # RFC 8446 section 4.1.2: legacy_session_id<0..32>, cipher_suites<2..2^16-2> (two bytes a suite),
        # legacy_compression_methods<1..2^8-1>. The lengths may add up and still break these bounds.
        name = server_name(b"allowed.example")
        exts = u16(len(name)) + name
        version_random = b"\x03\x03" + b"\x5a" * 32
        suites, methods = u16(4) + b"\x13\x01\x13\x02", b"\x01\x00"
        for label, body in (("session id of 33", version_random + b"\x21" + b"\x33" * 33 + suites + methods),
                            ("no cipher suite", version_random + b"\x00" + u16(0) + methods),
                            ("half a suite", version_random + b"\x00" + u16(3) + b"\x13\x01\x13" + methods),
                            ("no compression method", version_random + b"\x00" + suites + b"\x00")):
            with self.subTest(label):
                self.assertEqual(ep.hello_refusal(body + exts, "allowed.example"), "hello")
        self.assertIsNone(ep.hello_refusal(version_random + b"\x00" + u16(2) + b"\x13\x01" + methods + exts,
                                           "allowed.example"), "the smallest vectors in bounds pass")

    def test_every_cut_of_a_real_hello_is_a_refusal_never_an_error(self) -> None:
        body = message_of(HELLO)[4:]
        for end in range(len(body)):
            reason = ep.hello_refusal(body[:end], "allowed.example")
            self.assertIn(reason, REASONS, end)

    def test_hostile_bytes_end_in_a_reason_never_in_a_traceback(self) -> None:
        rand = random.Random(70)
        seeds = [message_of(HELLO)[4:], message_of(by_hand(server_name(b"allowed.example"), ech()))[4:]]
        for _ in range(3000):
            body = bytearray(rand.choice(seeds))
            for _ in range(rand.randint(1, 4)):
                body[rand.randrange(len(body))] = rand.choice((0, 1, 0xFF, rand.randrange(256)))
            reason = ep.hello_refusal(bytes(body), "allowed.example")
            self.assertTrue(reason is None or reason in REASONS, reason)
        for size in range(64):
            self.assertIn(ep.hello_refusal(bytes(rand.randrange(256) for _ in range(size)), "a.example"), REASONS)


class TunnelCase(ProxyCase):
    def tunnel(self, *parts: bytes, target: str = "allowed.example:443", pause: float = 0.0) -> socket.socket:
        """A CONNECT, the 200, then `parts` sent one by one (with a pause between them, if given)."""
        sock, head = self.request(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
        self.assertEqual(head, b"HTTP/1.1 200 Connection established\r\n\r\n")
        for part in parts:
            sock.sendall(part)
            time.sleep(pause)
        return sock

    def echoed(self, sock: socket.socket, size: int) -> bytes:
        got = b""
        while len(got) < size:
            data = sock.recv(size - len(got))
            if not data:
                break
            got += data
        return got

    def passes(self, sock: socket.socket, hello: bytes) -> None:
        self.assertEqual(self.echoed(sock, len(hello)), hello)
        sock.sendall(b"ping")
        self.assertEqual(self.echoed(sock, 4), b"ping")
        sock.close()
        self.assertRegex(self.log_lines()[-1], rf"host=allowed\.example port=443 result=allowed reason=ok "
                                               rf"bytes_out={len(hello) + 4} bytes_in={len(hello) + 4}$")

    def refused(self, sock: socket.socket, reason: str) -> None:
        sock.settimeout(5)
        try:
            self.assertEqual(sock.recv(4096), b"", "nothing comes back: the tunnel is closed")
        except ConnectionResetError:
            pass
        lines = self.log_lines()
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], rf"^\S+ host=allowed\.example port=443 result=refused reason={reason} "
                                   r"bytes_out=0 bytes_in=0$")
        self.assertEqual(self.upstream.received, b"", "no byte of the bot reached the destination")


class TunnelTest(TunnelCase):
    def test_a_hello_for_the_name_goes_on_whole_and_the_relay_runs(self) -> None:
        self.passes(self.tunnel(HELLO), HELLO)
        self.assertEqual(self.upstream.received, HELLO + b"ping")

    def test_a_hello_sent_with_the_connect_is_checked_the_same(self) -> None:
        sock = self.client()
        sock.sendall(b"CONNECT allowed.example:443 HTTP/1.1\r\n\r\n" + HELLO)
        head = read_head(sock)
        self.assertTrue(head.startswith(b"HTTP/1.1 200"))
        rest = head.split(b"\r\n\r\n", 1)[1]
        self.assertEqual(rest + self.echoed(sock, len(HELLO) - len(rest)), HELLO)
        bad = self.client()
        bad.sendall(b"CONNECT allowed.example:443 HTTP/1.1\r\n\r\n" + client_hello("other.example"))
        self.assertTrue(read_head(bad).startswith(b"HTTP/1.1 200"))
        self.assertEqual(self.echoed(bad, 1), b"")

    def test_a_hello_split_over_several_records(self) -> None:
        message = message_of(HELLO)
        hello = records(message, (1, 3, 100, 7))  # the 4-byte header itself is cut
        self.assertGreater(hello.count(b"\x16\x03\x01"), 4)
        self.passes(self.tunnel(hello), hello)

    def test_a_hello_that_arrives_a_byte_at_a_time(self) -> None:
        hello = records(message_of(HELLO), (200, 300))
        sock = self.tunnel()
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for index in range(len(hello)):
            sock.sendall(hello[index:index + 1])
            if index % 50 == 0:
                time.sleep(0.005)
        self.passes(sock, hello)

    def test_the_bytes_after_the_hello_wait_for_the_check_and_then_go_on(self) -> None:
        sock = self.tunnel(HELLO + b"after")
        self.passes(sock, HELLO + b"after")

    def test_a_name_in_other_case_or_with_a_trailing_dot_passes(self) -> None:
        hello = client_hello("Allowed.Example.")
        self.passes(self.tunnel(hello), hello)


class RefusedTunnelTest(TunnelCase):
    def test_another_name(self) -> None:
        self.refused(self.tunnel(client_hello("other.example")), "sni-mismatch")

    def test_a_listed_name_that_is_not_the_connect_name(self) -> None:
        self.refused(self.tunnel(client_hello("files.example")), "sni-mismatch")

    def test_no_name(self) -> None:
        self.refused(self.tunnel(client_hello(None)), "sni-missing")

    def test_an_encrypted_client_hello(self) -> None:
        self.refused(self.tunnel(by_hand(server_name(b"allowed.example"), ech())), "ech")

    def test_no_tls(self) -> None:
        self.refused(self.tunnel(b"GET / HTTP/1.1\r\nHost: other.example\r\n\r\n"), "not-tls")

    def test_a_first_byte_of_no_tls_is_refused_at_once(self) -> None:
        # Fewer bytes than a record header, and the bot waits: the first byte is enough, no idle timeout runs out.
        started = time.time()
        self.refused(self.tunnel(b"hi"), "not-tls")
        self.assertLess(time.time() - started, 1.5)

    def test_a_record_of_another_type_or_version(self) -> None:
        self.refused(self.tunnel(records(message_of(HELLO), kind=0x17)), "not-tls")

    def test_no_client_hello(self) -> None:
        self.refused(self.tunnel(records(handshake(hello_body(b""), kind=2))), "hello")

    def test_a_later_record_of_another_type(self) -> None:
        message = message_of(HELLO)
        self.refused(self.tunnel(records(message[:100]) + records(message[100:], kind=0x17)), "hello")

    def test_a_hello_cut_short(self) -> None:
        sock = self.tunnel(HELLO[:300])
        sock.shutdown(socket.SHUT_WR)
        self.refused(sock, "hello")

    def test_a_hello_whose_lengths_do_not_add_up(self) -> None:
        self.refused(self.tunnel(by_hand(extension(0, b"\x00"))), "hello")


class HelloCapTest(TunnelCase):
    limits = dict(idle_timeout=0.5, max_conns=8)

    def test_a_hello_over_16_kib_is_refused_before_it_is_read_whole(self) -> None:
        big = handshake(hello_body(server_name(b"allowed.example") + extension(21, bytes(17000))))
        self.refused(self.tunnel(records(big, (16000,))[:5 + 16000]), "hello")

    def test_records_past_16_kib_are_refused_even_when_the_message_is_small(self) -> None:
        message = handshake(hello_body(server_name(b"allowed.example") + extension(21, bytes(3000))))
        tiny = records(message, (1,) * len(message))  # one byte a record: six times the bytes, past 16 KiB
        self.assertLess(len(message), ep.MAX_HELLO)
        self.assertGreater(len(tiny), ep.MAX_HELLO)
        self.refused(self.tunnel(tiny), "hello")

    def test_no_byte_past_16_kib_is_read(self) -> None:
        # Records of exactly MAX_HELLO bytes that leave the hello unfinished: the next record header would pass the
        # cap, so it is refused before one byte of that header is read.
        message = handshake(b"\x03\x03" + bytes(ep.MAX_HELLO - 6))  # 4 + 16380 bytes: within the cap
        sent = records(message, (8000, ep.MAX_HELLO - 10 - 8000))
        self.assertEqual(len(sent[:ep.MAX_HELLO]), ep.MAX_HELLO)
        bot, proxy_side = socket.socketpair()
        self.addCleanup(bot.close)
        self.addCleanup(proxy_side.close)
        bot.sendall(sent[:ep.MAX_HELLO + 5])
        with self.assertRaises(ep.Refuse) as caught:
            self.proxy._client_hello(proxy_side, "allowed.example", b"")
        self.assertEqual(caught.exception.reason, "hello")
        proxy_side.setblocking(False)
        self.assertEqual(proxy_side.recv(64), sent[ep.MAX_HELLO:ep.MAX_HELLO + 5], "the header past the cap is unread")

    def test_a_record_of_length_zero_is_refused(self) -> None:
        self.refused(self.tunnel(b"\x16\x03\x01\x00\x00" + HELLO), "hello")

    def test_silence_ends_at_the_idle_timeout(self) -> None:
        started = time.time()
        self.refused(self.tunnel(HELLO[:40]), "hello")
        self.assertLess(time.time() - started, 3)

    def test_a_slow_hello_ends_at_the_idle_timeout_from_the_200(self) -> None:
        started, sock = time.time(), self.tunnel()
        try:
            for index in range(40):
                sock.sendall(HELLO[index:index + 1])
                time.sleep(0.05)
        except OSError:
            pass
        self.refused(sock, "hello")
        self.assertLess(time.time() - started, 3)


class PrivatePairTest(TunnelCase):
    """A private pair is not checked: it may carry plain HTTP to the team's own model server."""

    def private_pairs(self) -> list:
        self.port = self.upstream.port
        return [f"{v4(127, 0, 0, 1)}:{self.port}"]

    def test_plain_http_passes_to_a_private_pair(self) -> None:
        sock = self.tunnel(b"POST /v1/chat HTTP/1.1\r\n\r\n", target=f"{v4(127, 0, 0, 1)}:{self.port}")
        self.assertEqual(self.echoed(sock, 26), b"POST /v1/chat HTTP/1.1\r\n\r\n")
        sock.close()
        self.assertIn("result=allowed reason=private", self.log_lines()[0])


class ParentTunnelTest(ParentCase):
    """With --parent the check runs the same, before a byte of the bot enters the parent's tunnel."""

    def tunnel(self, hello: bytes) -> socket.socket:
        sock, head = self.connect_to()
        self.assertEqual(head, b"HTTP/1.1 200 Connection established\r\n\r\n")
        sock.sendall(hello)
        return sock

    def test_a_hello_for_the_name_enters_the_tunnel(self) -> None:
        sock = self.tunnel(HELLO)
        got = b""
        while len(got) < len(HELLO):
            got += sock.recv(4096)
        self.assertEqual(got, HELLO)
        self.assertEqual(self.parent.after, HELLO)

    def test_a_refused_hello_never_enters_the_tunnel(self) -> None:
        for hello, reason in ((client_hello("other.example"), "sni-mismatch"), (client_hello(None), "sni-missing"),
                              (b"SSH-2.0-OpenSSH_9.6\r\n", "not-tls")):
            with self.subTest(reason=reason):
                sock = self.tunnel(hello)
                try:
                    self.assertEqual(sock.recv(4096), b"")
                except ConnectionResetError:
                    pass  # the proxy closed with bytes of the bot unread
                self.assertRegex(self.log_line(), rf"host=allowed\.example port=443 result=refused reason={reason} "
                                                  r"bytes_out=0 bytes_in=0$")
        self.assertEqual(self.parent.after, b"")
        self.assertEqual(len(self.parent.heads), 3, "the parent's tunnel was asked for, and got no byte")
        self.assertEqual(LOOP, self.connected[0][0])


if __name__ == "__main__":
    unittest.main()
