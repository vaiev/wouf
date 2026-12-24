# Egress proxy

A small forward proxy for bot containers: a bot reaches only the host names on an allowlist, and only at public
addresses. It is stage 1 of the egress design (`docs/specs/EGRESS-AND-KEY-PROXY.md`): the allowlist on `:3128`.
The key proxy (`:8080`) is not part of it: it is a separate file, `key_proxy.py`, and `team` runs it in `bwrap` mode
when a team sets `[egress] keys = proxy`, which is off by default (see "Key proxy").

One narrow exception, `--private HOST:PORT`, lets a bot reach a model server on the host: exactly that address and
port, nothing else private (see "Private pairs").

Two files, each standard library only, Python 3.9+, both in the pack: `.agents/tools/egress_proxy.py`, the allowlist
proxy, which opens no TLS (the bot's TLS goes end to end), and `.agents/tools/key_proxy.py`, the key proxy. A team
uses them as they ship while `[egress] proxy` and `[egress] key_proxy` are empty, and `team update` keeps them
current. A path in either names a copy of the team's own: a copy never updates itself, and `team doctor` says which
file is used and whether a copy differs from the pack's. Either way the file is read by one rule: a regular file in
the project, no link and no `..`. This page is their manual; the programs are not in this folder.

## Run

```sh
python3 .agents/tools/egress_proxy.py --bind '*' --port 3128 --allow-file allow.txt --log /run/egress/egress.log
```

The bot then gets `HTTPS_PROXY=http://<proxy>:3128` and `HTTP_PROXY=http://<proxy>:3128`. `--bind` defaults to
`127.0.0.1`; `'*'` listens on every IPv4 interface, which in a proxy container is what the bot's network reaches.
On start it prints `egress-proxy: listening on <bind>:<port>, <n> allowlist entries` to standard error, with
`, <m> private pairs` added when `--private` is used.

| Option | Default | What it does |
| --- | --- | --- |
| `--allow-file FILE` | none | allowlist file, may repeat |
| `--allow HOST` | none | one allowlist entry, may repeat; added to the files |
| `--private HOST:PORT` | none | one private pair that passes as it is, may repeat; see "Private pairs" |
| `--parent HOST:PORT` | none | the one upstream HTTP proxy every allowed public request leaves through; see "An upstream proxy" |
| `--ech HOST` | none | one host name whose ClientHello may carry `encrypted_client_hello`, may repeat; it opens no host; see "The server name of a tunnel" |
| `--log FILE` | standard error | the request log, appended |
| `--bind ADDR`, `--port N` | `127.0.0.1`, `3128` | where it listens |
| `--max-conns N` | 64 | connections at once; more get `503` |
| `--idle-timeout S` | 60 | seconds without a byte before a connection is closed; also the limit for the whole request head |
| `--connect-timeout S` | 10 | seconds to connect upstream |
| `--max-line N` | 8192 | bytes in the request line and in each header line |
| `--max-header N` | 32768 | bytes in all header lines (and at most 100 headers) |

It writes nothing but its log file: it can run with a read-only root and `--log` on a mounted run folder.

`--unix PATH` listens on a Unix socket at `PATH` instead of TCP (`--bind` and `--port` are then unused). The socket
is created with mode `0600`; a path that already exists, a stale socket included, stops the start with exit code 2.
The allowlist, the refusals and the log are the same as on TCP. The socket file is removed when the proxy stops.

`--relay PATH` runs a relay instead of a proxy: it listens on `--bind`/`--port` and pipes each connection's bytes
both ways to the Unix socket at `PATH`, so a sandbox without a network, with that socket bind-mounted in, reaches the
proxy on a loopback port. It parses nothing and logs nothing; `--max-conns` (more are closed at once),
`--idle-timeout` and `--connect-timeout` apply, and the proxy behind it does every check.

## Allowlist file

One entry per line; `#` starts a comment; blank lines are skipped; case and a trailing dot do not matter.

```text
# exact host
pypi.org
# every name under a domain, not the domain itself
.pythonhosted.org
```

- `pypi.org` matches `pypi.org` only: not `files.pypi.org`, not `evil-pypi.org`.
- `.pypi.org` matches `files.pypi.org` and `a.b.pypi.org`, not `pypi.org` itself; list both if both are needed.
- An entry that is not a host name or `.suffix` (an address, a port, a `*` pattern, a URL) stops the start with
  exit code 2, so a typo never widens the list.
- The list is read once at start, from the files and options only, never from a request. An empty list refuses
  everything.

## Private pairs

The allowlist never reaches a private address: a listed name that resolves to one is refused. `--private HOST:PORT`
is the one exception, for a model server on the host (llama.cpp, Ollama) that the bot must reach through the proxy.
It names exactly one address and one port; it can repeat.

- `HOST` is a literal loopback or private address (`127.0.0.1`, `10/8`, `172.16/12`, `192.168/16`, or `[::1]`
  and `[fc00::/7]` in brackets), or the container host alias `host.docker.internal` (`host.containers.internal`
  on Podman). Any other name, a wildcard (`*` or the all-zero address), a range (`11434-11440`), a network (`/8`), a public,
  link-local, CGNAT or multicast address, or a URL stops the start with exit code 2. So does an IPv4 address
  embedded in IPv6 (`[::ffff:a.b.c.d]`, `[::a.b.c.d]`, NAT64 `64:ff9b::`, 6to4 `2002:`): an IPv6 literal must be
  `[::1]` or unique-local itself, nothing is unwrapped, and such a spelling matches no pair at request time.
- `PORT` is one decimal number 1-65535.

A request matches a pair only with that host, spelled the same way (an alias by its name, an address as a literal),
and exactly that port: `127.0.0.1:11435` is refused when `127.0.0.1:11434` is listed, and so is every other private
address. A literal is connected as it is, never resolved. An alias is resolved once, and every answer must be a
loopback or private address, else the request is refused (`403 private-alias-not-private`): the alias cannot be
pointed at a public host through DNS. To a pair, `CONNECT` on that port and plain HTTP with every method and a body
pass (a model API is `POST`); the request goes upstream with `Connection: close`, so one request per connection. The
log line of such a connection says `result=allowed reason=private`.

The pairs widen nothing else: the allowlist, the public-address rule, the port rule and the method rule for every
other host stay as they are. The bot's own loopback (`NO_PROXY=localhost,127.0.0.1,::1` in `team run`) never goes
through the proxy; a pair is for the host's address, not the bot's.

## An upstream proxy

In a network where nothing connects to the internet directly, `--parent HOST:PORT` names the one HTTP proxy the
way out leads through (`[egress] parent` in `team/config.ini`; empty by default). The value is one host name or
address (`[v6]` in brackets) and one port; a URL, a user or a list ends the start with exit code 2. The start
line then ends in `, parent HOST:PORT`.

- For an allowed `CONNECT host:443` the proxy connects to the parent, sends `CONNECT host:443` and waits for a
  2xx answer, then relays. Bytes the parent sent after its head reach the client; its headers do not.
- An allowed port-80 request goes to the parent in absolute form (`GET http://host/path`).
- Every host rule (allowlist, port, no address literal, no userinfo) runs before the parent is dialled.
- The proxy does not resolve public names then: the parent does. So the refusal of a listed name that resolves
  to a private address is the parent's to make.
- A private pair is dialled directly, never through the parent.
- It fails closed. A parent that cannot be reached, cuts or never finishes its head, or sends one past the size
  caps: `502 parent`. To a `CONNECT`, an answer that is no 2xx (a redirect too): `502 parent-refused`; up to four
  interim (1xx) answers before it are read and dropped, to a port-80 request too. A `407`, to either: `502 parent-auth`.
  Nothing is dialled directly instead.
- A port-80 answer through the parent is read the same way and passed on without the parent's own headers
  (`Proxy-*`, `Via`). Any status but `407` can be the destination's, so the bot sees it.
- The parent comes from the argument only. `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY` and `NO_PROXY` change nothing.
- The key proxy takes the same option: its TLS connection to the route's host runs inside the tunnel and the
  certificate is checked against that host. A parent that sends a byte after its head is refused there (`parent`).

Not done: proxy authentication (Basic, NTLM, Negotiate), PAC files and automatic discovery, SOCKS, and a CA for a
parent that inspects TLS. Until then a local helper on loopback that signs in, named as the parent, is the way.
In container mode the proxy runs in a container of its own, where loopback is that container: name an address the
container reaches there. `team doctor` connects to the parent from the host, so in container mode its `ok` says
that the host reaches the parent, not that the proxy's container does.

## What passes and what is refused

A request passes only if every check holds, in this order. Each refusal is answered with the status shown and logged
with the reason.

| Request | Refused when | Status, log reason |
| --- | --- | --- |
| `CONNECT host:port`, any method `http://host:port/…` | never, when `host:port` is a `--private` pair as written above; an alias pair whose name resolves to a public address | passes with `reason=private`; `403 private-alias-not-private` |
| `CONNECT host:443` | the host is an IP literal in any form (dotted, IPv6, integer, octal, hex) | `403 ip-literal` |
| | the port is not exactly `443` | `403 port` |
| | the host is not on the allowlist | `403 not-allowed` |
| | any address the name resolves to is not public: private, loopback, link-local (the `169.254` metadata address), CGNAT (`100.64/10`), multicast, broadcast, unspecified, reserved, documentation, IPv6 unique-local and site-local, IPv4-mapped, NAT64, 6to4 and Teredo forms of these | `403 address-…` |
| | the name does not resolve, or no address answers | `502 resolve`, `502 upstream` |
| the bytes after the `200` of a public `CONNECT host:443` | no TLS handshake record (`not-tls`); a ClientHello without `server_name` (`sni-missing`), with another name (`sni-mismatch`), with `encrypted_client_hello` for a host not named by `--ech` (`ech`), over 16 KiB, cut short or malformed (`hello`) | the tunnel is closed, logged `result=refused` with that reason |
| `GET` / `HEAD http://host/…` | the same host rules, with port `80` instead of `443` | as above |
| | the request has a body, user info in the URL, or is not an absolute `http://` URL | `400` |
| any other method | always (`POST`, `PUT`, `DELETE`, `OPTIONS`, …) | `405 method` |
| any request | a request line or header over the limits, more than 100 headers | `414`, `431` |
| | malformed header name or value | `400 bad-header` |
| | no full request head within the idle timeout | `408 timeout` |
| | garbage, a bad version, a non-ASCII request | `400`, `505` |
| | the proxy already holds `--max-conns` connections | `503 busy` |

The name is resolved once, all its answers are checked, and the proxy connects to exactly the checked address, so a
second lookup cannot rebind the name to an inner address. Plain HTTP is sent upstream as one request with
`Connection: close`, without `Proxy-*` and hop-by-hop headers and with `Host` set from the URL; bytes the client
sends after it are not forwarded.

## The server name of a tunnel

After the `200` of an allowed public `CONNECT host:443` the proxy reads the bot's TLS records up to one whole
ClientHello (at most 16 KiB, inside the idle timeout) before any byte goes on to the destination or the parent. Its
`server_name` must hold exactly one host name equal to the `CONNECT` host (ASCII, lower case, a trailing dot
removed); then the bytes read go on and the relay runs, logged `reason=ok`. Anything else closes the tunnel with a
reason of its own (the table above). A hello split over several records, or sent a byte at a time, reads the same.
The proxy reads only the first ClientHello, so a second one sent after a HelloRetryRequest passes unread.
A `--private` pair is not checked: it may carry plain HTTP to the team's own model server. With `--parent` the check
runs the same, before a byte enters the parent's tunnel.

An `encrypted_client_hello` extension (RFC 9849, code point `0xfe0d`) is refused (`ech`): the name the server acts
on may be inside its encrypted part. An observer cannot tell a real one from a GREASE one (RFC 9849, sections 6.2
and 10.10.4), so the proxy does not try. `--ech HOST` (`[egress] ech` in `team/config.ini`, empty by default) is a
human's exception for one host: its ClientHello may carry the extension when its visible `server_name` is the
`CONNECT` host, logged `reason=ok-ech`; a missing or other name is still refused (`sni-missing`, `sni-mismatch`) and
every other check stays. The name is matched exactly, never through a `.suffix` entry, and it opens no host: a host
that is not on the allowlist is refused `not-allowed`. For such a host the check shows the visible name only; the
name the server acts on may be the encrypted one. That is a gap a human opens per host. An exact host name only:
a `.suffix`, an address, a port, a pattern or a URL ends the start before anything listens.
In the 2026-12-24 check, a full agy run needed ECH exceptions for `oauth2.googleapis.com`,
`daily-cloudcode-pa.googleapis.com` and `www.googleapis.com`.

The proxy does not end TLS, so the request inside stays unseen: a front end that serves several tenants under one
certificate can be asked there for another one by its `Host` header. The office's gateway or the key proxy closes
that, not this check.

## Log

One line per connection, written when it ends:

```text
2026-11-02T10:15:04Z host=pypi.org port=443 result=allowed reason=ok bytes_out=2210 bytes_in=81234
2026-11-02T10:15:05Z host=evil-pypi.org port=443 result=refused reason=not-allowed bytes_out=0 bytes_in=0
```

Time is UTC; `bytes_out` is from the bot, `bytes_in` to it. No path, query, header or body is logged; a host that
is not a plain host name is logged as `-`, so a request cannot write its own log line.

## Tests

```sh
python3 -m unittest tests.test_egress_proxy tests.test_key_proxy
```

The tests are `tests/test_egress_proxy.py` and `tests/test_key_proxy.py` in the repository; no test ships in the
pack. They use loopback only: names resolve through a fake resolver, and the proxy's connect goes to a local server
while the test records which checked address it was asked for.

## What it does not do

- It does not stop a leak through an allowed host (a gist on an allowed code host); keep the lists short.
- Over `CONNECT` it sees only the host, the port and the ClientHello's visible server name, not the method, path or
  `Host` header inside TLS; there is no TLS inspection.
- It does not make the networks or the container (`team run`), and it holds no keys.

## Key proxy

`key_proxy.py` is step 1 of `docs/plans/KEY-PROXY.md`: a bot holds only a dummy key, its model calls go to this
proxy, and the proxy forwards each one over TLS with the real key in place of the dummy. It is a file of its own,
self-contained (it imports nothing of `egress_proxy.py` and carries its own copy of the address checks, run with
`python3 -I -c` from its text), standard library only, Python 3.9+. `team` uses it in `bwrap` mode with
`[egress] keys = proxy` (off by default): the file `[egress] key_proxy` names (empty: the pack's own) runs in a
sandbox of its own with the run's routed real key on its standard input, and the bot gets a dummy key and a base
URL (`docs/DESIGN.md`, sections 2 and 6). Container mode is a later step of the plan.

```sh
printf 'ANTHROPIC_API_KEY=%s\n\n' "$KEY" | python3 .agents/tools/key_proxy.py --key-port 8080 \
  --route /anthropic=api.anthropic.com,x-api-key,ANTHROPIC_API_KEY,/v1/messages --max-requests 500
```

The bot then gets a base URL such as `http://127.0.0.1:8080/anthropic` and a dummy key. In this example the end of
`printf` closes standard input at once and so ends the proxy; a supervisor keeps the pipe open.

| Option | What it does |
| --- | --- |
| `--key-port N`, `--bind ADDR` | listen on TCP port `N` at `ADDR` (default `127.0.0.1`) |
| `--key-unix PATH` | listen on a new Unix socket at `PATH` instead, mode `0600`; an existing path stops the start |
| `--route PREFIX=HOST,HEADER,KEYNAME[,PATH]...` | one route, may repeat; see below |
| `--max-requests N` | after `N` routed requests every further one gets `429` |
| `--private HOST:PORT` | test seam only: a private address and port a route may name, as `egress_proxy.py --private` |
| `--parent HOST:PORT` | the one upstream HTTP proxy the route's host is reached through; see "An upstream proxy" |
| `--ca-file PATH` | test seam only: one more CA (the file holds exactly one certificate) beside the system's |

**Keys come on standard input only**, as `NAME=value` lines up to an empty line, never from the command line or the
environment. A route whose `KEYNAME` has no line, a line that is not `NAME=value` (printable ASCII, no space) or an
input that ends before the empty line stops the start with exit code 2; the message names the line number or the key
name, never a value. Standard input stays open after the keys: its end stops the proxy (exit code 0), as the
lifeline does for the egress proxy. Before it reads a key the proxy sets `RLIMIT_CORE` to 0 and, on Linux, clears
its dumpable flag (`prctl`), since a `core_pattern` pipe ignores the limit; so no core dump holds a key, and other
processes of the same user cannot read its memory or environment. On start it prints
`key-proxy: listening on <bind>:<port>, <n> routes` (or `unix:<path>`) to standard error, with the request cap, the
private pairs and an added CA named when they are set.

A route: `PREFIX` is a path such as `/anthropic`; `HOST` a host name with an optional `:port` (443 by default);
`HEADER` the header the key goes in (`x-api-key` as it is, `authorization` as `Authorization: Bearer <key>`);
`KEYNAME` the key's name on standard input; each `PATH` after it an allowed path prefix once `PREFIX` is cut (for
example `/v1/messages` allows `/v1/messages` and `/v1/messages/count_tokens`, not `/v1/messagesx`). A route without
`PATH` allows every path under its prefix.

A request is forwarded only when every check holds:

| Request | Refused when | Status, log reason |
| --- | --- | --- |
| any | the method is not `GET` or `POST` (`PUT`, `DELETE`, `CONNECT`, ...) | `405 method` |
| | not a plain path: an absolute URL, `*`, a fragment, `.` or `..`, `%`, `\` or `//` | `400 bad-target`, `bad-path` |
| | no route's prefix matches exactly (`/anthropicx` does not match `/anthropic`) | `404 no-route` |
| | the rest of the path is under none of the route's allowed paths | `403 path` |
| | a malformed request or header, a chunked body, a bad `Content-Length` | `400`, `411`, `413`, `414`, `431`, `505` |
| | the request cap is reached | `429 cap` |
| | the route's host is an address (not a `--private` pair), or its port is not 443 | `403 ip-literal`, `403 port` |
| | any address the name resolves to is not public, as on `:3128` | `403 address-...` |
| | no answer for the name, no address connects, or the certificate check fails | `502 resolve`, `upstream`, `tls` |
| answer | the upstream answers a redirect (`3xx`) | `502 redirect` |
| | the upstream answers with a `Content-Encoding` (the key mask could not read it) | `502 encoding` |
| | a `Transfer-Encoding` other than `chunked` alone | `502 transfer-coding` |
| | `101 Switching Protocols` (no `Upgrade` here; a WebSocket client falls back to HTTPS) | `502 upgrade` |

The proxy resolves the name once, checks every answer and connects to exactly the checked address, with TLS,
certificate checks and SNI; the TLS context never writes a key log, even with `SSLKEYLOGFILE` set. Upstream it sends
one request with `Connection: close`: the client's headers without hop-by-hop and `Proxy-*` headers, its `Host`, its
`Authorization` and its `x-api-key`, then the route's host and the real key, and `Accept-Encoding: identity`. Only
`Content-Length` bytes of body go on, so a second request on the same connection never does. `100` and `103` heads
are read and dropped; the checks above run on the final head. Its status line gets the standard phrase, not the
upstream's, and it goes on with `Connection: close`.

**Trust boundary.** The upstream is the route's public API host, reached over TLS with a verified certificate, and it
already holds the key: it is trusted for its own answers. The key mask below is defence in depth against an upstream
that echoes the key back (in an error, a header or a stream), not a guard against a hostile upstream. An encoding of
the key that only a misbehaving upstream would produce (base64, a key cut across two JSON strings, a key spread over
a non-JSON body in `\u` escapes) is a documented limit, not a hole the proxy must close.

The mask turns any key, as it is, percent-encoded or with JSON's escaped `/`, into as many `*`, in the head and the
body, so lengths stay right:

- **A `2xx` answer streams** as it comes, not buffered, so a streamed answer reaches the bot event by event. It has
  no `Content-Length` or `Transfer-Encoding` and ends when the proxy closes the connection: a chunked body is decoded
  in the proxy (extensions and trailers dropped), a `Content-Length` body is cut at its length, and a bad chunk line
  ends the body there, logged `bad-chunked`. After each read the proxy holds back a fixed tail, exactly the longest
  form of a key less one byte, whatever those bytes are, and releases it at the end; so a key cut across chunks or
  reads is still masked, and when bytes reach the bot says nothing about what they hold. The cost is that the last
  bytes of each read (about one key's length) wait for the next read or the end. A tail that is only the beginning
  of a key is released as it is.
- **Any other answer (`4xx`, `5xx`) is buffered whole**, up to 64 KiB of decoded body (a chunked body is decoded
  first). A body that parses as JSON (strict UTF-8) is decoded, the key is masked in every string, member names
  included, and it is written again, compact and ASCII-only; so every JSON escape of a key (`\"`, `\\`, `\/`,
  `\uXXXX`) is caught, and the vendor's error (rate limit, overload, context length) reaches the bot unchanged in
  meaning, since the CLIs act on it. A body that is not JSON is masked as raw bytes. A body over 64 KiB, a body that
  does not decode (bad framing, cut, timed out, or JSON by its type or first byte with bad UTF-8 or bad syntax) is
  replaced by the proxy's own JSON, `{"type":"error","error":{"type":"upstream_error","status":<status>,...}}`, with
  the upstream's status and of its head only `retry-after` and `x-should-retry`; logged `error-replaced`. Either way
  the answer has a `Content-Length` for the body as sent, and `Connection: close`.

Other encodings of a key (base64, hex) are not caught; an encoded body (`gzip` and the like) is refused, as above.
An error reply of the proxy itself is a status with no body, and an internal error is answered `502 internal` without
a traceback. Every answer the proxy makes itself carries `x-should-retry: false`, so a client such as Claude Code
stops instead of retrying and the cap holds; `502` and `503` do not.

One log line per request, on standard error:

```text
2026-12-14T10:15:04Z route=/anthropic path=/v1/messages method=POST status=200 reason=ok bytes_out=22 bytes_in=812 ms=51
```

`path` is the allowed path prefix that matched, `bytes_out` the body sent, `bytes_in` what the bot got (head and body,
the tail released at the end included). No query, header, body or key is logged. When the cap is first reached it
logs `key-proxy: request cap N reached` once.

`--private` and `--ca-file` exist for the tests (a local TLS upstream with a CA made in the test); `team` never
passes them, since a local model server takes no real key. The tests are `tests/test_key_proxy.py`, run with the
command under "Tests"; without the `openssl` command the TLS tests are skipped with that reason.

## What a subscription-login CLI still needs

A CLI logged in with a subscription keeps its token in the bot's home, so the token stays in the container; the
proxy limits where it can go, not who holds it. For such a CLI to work behind the proxy:

- **Proxy support:** the CLI must honour `HTTPS_PROXY` for every call, and `NO_PROXY` must not name outside hosts.
  A CLI that ignores the variable fails closed on the internal network of the design, which has no other route.
- **Its hosts on the list:** the model API host and the login or token-refresh host of that CLI, for example
  `api.anthropic.com` for Claude Code. The exact hosts per CLI are unchecked here: start the CLI once with an empty
  list and read the refused host names in the log, then add only what a run needs.
- **Refused extras:** update checks, telemetry and error reporting hosts may be refused; the CLI should run without
  them, which is the same trial.
- **Keys:** the token stays in the bot. With `[egress] keys = proxy` such a CLI is refused rather than run with its
  token in the bot, since the key proxy holds API keys only: a runner with `auth = login` and a Claude Code with only
  `CLAUDE_CODE_OAUTH_TOKEN` stored are refused, and `team doctor` names them. Whether a subscription login can work
  behind the key proxy is a separate spike of `docs/plans/KEY-PROXY.md`, with no promise.
