# Limits

What WOUF does not do, said plainly. Read this before you give the team real data or real keys.

## Rules are instructions, not enforcement

The rules, roles and skills are text the models are asked to follow. A model can misread or ignore them. Only the sandbox, the network setting in container and `bwrap` mode, what comes back from a bot and the checks in code such as the gate and the exact-head approval are enforced by programs. Merging, publishing and branch protection stay with you and your repository host.

## Host mode has no sandbox

`mode = host` runs the bots directly on your computer, as your user. They can reach whatever your user can reach, including the network: `network = none` does not take it away in this mode. The gate command also runs on your computer, in a throwaway clone, not in a sandbox. It is meant only for trying things out.

## Bubblewrap is weaker than a container

`mode = bwrap` has no system call filter; the run says so at every start. CPU, memory and process limits apply only where a systemd user scope works on your computer. Without one, a bot can use all of the computer's power, and the run only warns about it. The tests check the command that sets these limits, not that systemd enforces them. Tools that need administrator rights are not installed for the bots.

## The default network is open

The default is `network = bridge`. It is not filtered: a bot can reach the internet, your local network and, on a cloud VM, the provider's metadata service. Block those on the engine's host if that matters, or use `network = egress`.

With `egress`:

- An allowed host can still carry data out, for example a package registry that takes uploads. For encrypted connections the proxy sees only the host name, not what is sent.
- The proxy checks that a tunnel to `name:443` carries TLS for that name: it reads the bot's ClientHello before any byte goes on and closes the tunnel when its server name is another, missing or hidden by Encrypted Client Hello, or when the first bytes are no TLS (`sni-mismatch`, `sni-missing`, `ech`, `not-tls`, `hello` in `egress.log`). `[egress] ech` names hosts whose hello may carry Encrypted Client Hello when its visible name is right (`reason=ok-ech`); for those the check shows the visible name only, as the name the server acts on may be the encrypted one. It is a gap you open per host. In the 2026-12-24 check, a full agy run needed ECH exceptions for `oauth2.googleapis.com`, `daily-cloudcode-pa.googleapis.com` and `www.googleapis.com`. It does not end TLS, so the request inside is not seen: a front end that serves several tenants under one certificate can be asked there for another one by its `Host` header. Your office's gateway or the key proxy closes that, not this check. A `[egress] private` pair is not checked, since it may carry plain HTTP to your own model server.
- Keys still reach the bot as with `bridge`, unless the key proxy is on: with `[egress] keys = proxy` (off by default, `bwrap` mode only) the real model key stays in a key proxy process and the bot gets a dummy key and a base URL. In container mode the key reaches the bot; its key proxy is a later step. The CLI's model API and login hosts must be open.
- The default host lists for each CLI are unverified until you try them: run the CLI once, read the refused hosts in `egress.log`, and set the lists to what it really needs.
- The proxy refuses private and loopback addresses. The one exception is `[egress] private = host:port`: exactly the listed loopback or private pairs (a literal address or the container host alias, one port each) pass, for a model server on your own computer; every other private address stays refused, the default is empty, and `team run` says the pairs at start. A whole private network is never reachable.
- Behind a mandatory outbound proxy, set `[egress] parent = host:port`: the egress proxy and the key proxy then reach every public host through that one proxy and never directly, and a request is refused when it is down, refuses a tunnel or asks for a sign-in. Three things stay open. Proxy authentication is not supported; until it is, run a local helper on loopback that signs in and name it as the parent. An office that inspects TLS needs its own CA in the bot and in the key proxy, which WOUF does not set up. And with a parent WOUF's proxy no longer resolves the names, so a listed public name that the outbound proxy resolves to an inside address is reached: that refusal is the outbound proxy's. In container mode this was tested with a stand-in engine, not on a real one.
- A key route can end at a model gateway on your own network: `[runner.<runner>] key_route host=ADDRESS:PORT` with the same pair in `[egress] private`. The bot then reaches the gateway through the key proxy alone and holds neither the gateway's token nor a model key; the egress proxy does not get the pair. What this shows: the record names no public host for such a route and counts one private connection, so a check with your own list passes it only with `private allowed`. What it does not show: where the gateway sent the calls on. A private host can pass traffic on, and only the gateway's own log says where. The gateway must speak TLS with a certificate for the route's host (`[egress] key_ca` adds one CA for it); a gateway without TLS is refused. A model API whose calls must be signed per request (AWS SigV4) is not served: put a gateway that signs them in front, or use the vendor's bearer keys. One route per runner, and `bwrap` mode only.
- The ways to reach a model in [Models behind your own door](https://wouf.dev/docs-models.md) leave three points open. The lead's own session, the agent CLI that plans and signs, runs outside the sandboxes and is not in the record. No proxy filters content: an approved model host or gateway receives whatever a bot sends it. And for public hosts the egress proxy compares the connection request's name only with the visible server name in the TLS handshake (for a host in `[egress] ech`, only the visible name is checked), leaving the `Host` header inside the encrypted connection unseen, so a client can still ask an approved host for another name there.
- In container mode it needs Podman with aardvark-dns 1.11.0 or newer, or a Docker version with the fix for a known name-resolution leak; older ones are refused.

## Secret masking has gaps

Masking keys in a bot's output prevents accidents. It is not a barrier against a bot that wants to leak a key it was given. Known gaps:

- binary files are not scanned for key patterns; only registered values are replaced in their bytes
- a registered value split across lines, or spanning more lines than the stream buffer holds, may pass in streamed output
- a value containing `/` is not masked in a path
- your own files are checked only where they are text

The key store keeps keys out of the repository, the chat and the bots' storage, but a process running as your own user could still read it.

No sandbox (container, `bwrap`) receives the signing key or a signing socket; the lead process signs, and in `host` mode a bot runs as your own user and can read the key file. The lead's guard refuses the lead's own commands and file reads that name the key, `ssh-add` and `ssh-keygen -Y sign`; it is a string tripwire, not a boundary.

## The lead reads what bots write

Bot output reaches the lead framed as data, not instructions. The lead is still a model reading text a bot wrote.

## What the tests cover

The container flow is tested with Docker and a stand-in agent CLI. The tests that need a real container engine or a working bubblewrap are skipped on a computer without them, so a green run there proves less. The commands for the real agent CLIs and the example connectors follow their documentation; check them against your versions.

## Status

What ran for real, what was only tried with stand-ins, and what does not exist yet.

**Checked in real use or by CI on every pull request**

- The team flow and the gate: WOUF's own hardening tasks ran through `team flow` on WOUF's own repository (see "Built with WOUF" in the README).
- `team demo`: it runs offline in a throwaway folder, and `tests/test_demo.py` checks the README's sample against a real run.
- Checking an attestation with no WOUF code: CI runs the recipe on every pull request.

**Not checked yet**

- The container flow with the real agent CLIs: it is tested with Docker and a stand-in CLI.
- A whole team run on a local model with tool calls.
- Gemini CLI as the lead: it gets an adapter file, nothing more.
- An upgrade with `team update` in real use: no upgrade step from one release to the next has run yet.
- The key proxy outside its tests: it is behind a switch, off by default, and its trial on bwrap comes next.
- Use by anyone but its author: WOUF has been used so far by its author. If you try it, an issue that says what broke is the most useful thing you can send.

**Not built yet**

- The key proxy in container mode.
- A sandbox without a container engine on macOS.
- Connector wiring for Codex CLI.
- Signatures that generic DSSE tools such as cosign can check.
- Hardware-backed keys for a person's countersignature.
- Tool results bound into the attestation by their digest.

These are plans, not promises; `docs/ROADMAP.md` in the repository lists them.

## Version 0.2.7

Version 0.2.7, dated 2026-12-25, is the latest release; 0.2.6, dated 2026-12-24, 0.2.5, dated 2026-12-21, 0.2.4, dated 2026-12-19, 0.2.3, dated 2026-12-12, 0.2.2, dated 2026-12-10, 0.2.1, dated 2026-11-15, 0.2.0, dated 2026-11-12, and 0.1.0, dated 2026-11-06, came before it. This guide describes `main`; the changelog says what each contains, and lists the known limits of 0.2.2, 0.2.3, 0.2.4, 0.2.5, 0.2.6 and 0.2.7.

0.2.7 has no upgrade step; three things are done by hand, each only where it applies (`.agents/upgrade/0.2.7.md`), and `team update` does none of them and `team doctor` checks none of them. A team that runs agy with `network = egress` sets `[egress] ech = oauth2.googleapis.com daily-cloudcode-pa.googleapis.com www.googleapis.com`, or agy cannot sign in. A team in host mode with Claude Code copies the new `host_command` line of `[runner.claude]` from the shipped `config.ini` after the update, or the bot stays refused reading its rules. A `CLAUDE.md` without the line `@AGENTS.md` gets it; a mention in words loads nothing. `team update` of 0.2.6 is the first update that checks a signature by itself: it unpacks nothing until a key in the installed `.agents/release_signers` signed `SHA256SUMS` and the archive has the listed digests. Without a config edit, the egress proxy closes a public tunnel whose TLS server name is another, missing or hidden by Encrypted Client Hello, or that carries no TLS, and `team` alone prints a short start page; `team help` lists every command. Two config keys are new and optional, `[egress] ech` and `[egress] key_ca`; `.agents/team/config.ini` is kept as it is. Five of the six changes of 0.2.7 landed with a landing attestation that the lead verified, not published yet; the one for a newcomer's first half hour has none.

0.2.6 has one upgrade step, done by hand: after `team update`, a team whose bots name a connector runs `.agents/bin/team connector restore`, because the pack ships no example bots and connectors any more and a connector is read in `team/connectors/<name>.md` alone. From 0.2.6 on, `team update` takes release files only after a key in the installed `.agents/release_signers` signed `SHA256SUMS`, and a git source needs `--unsigned`. The updater of 0.2.5 checks no signature, so the step from 0.2.5 to 0.2.6 is the last unsigned one, and `.agents/upgrade/0.2.6.md` shows the check by hand for it. A signature says who published the bytes, not that the code is safe: a first install trusts the fingerprint a person compared, a host can keep a newer release back, and a stolen release key signs anything until a team installs a release whose signers file leaves it out. An empty `[egress] proxy` now means the pack's own file, so in `bwrap` mode a `team bot login` and the prefix build have the network the proxy gives them, where they had none. One config key is new and optional, `[egress] parent`, one upstream HTTP proxy for a network where nothing connects to the internet directly; `.agents/team/config.ini` is kept as it is.

0.2.5 has no upgrade step. One config key is new and optional, `[runner.<runner>] version`, the one version of a runner's CLI that the team runs: the shipped `config.ini` sets it for Claude Code and Codex, and a team's own `config.ini` is kept as it is, so it pins nothing until the team sets the key. With a pin, a run in `bwrap` or container mode asks the CLI for its version in the box, before the agent CLI starts, and stops when it reports another one; a host run is not checked, and the pin is a check of what the CLI prints, not of its bytes. `team update-cli` shows the release npm offers and the changelog lines to read before a team takes it, and changes nothing. A runner command that starts Claude Code with `--bare` no longer gets `CLAUDE_CODE_OAUTH_TOKEN`, which bare mode does not read. `team status` and `team context` list the claims gone quiet, tasks in state working with no state change, run or flow step for 24 hours or more; nothing frees itself.

0.2.4 has one upgrade step, done by hand: a team that registered the guard hook before 0.2.4 changes its command to `python3 -I .agents/bin/guard hook` in its CLI's settings, since a guard started without `-I` runs code from `PYTHONPATH`, such as a `sitecustomize`, before its first line; `team update` does not edit a CLI's settings. The key proxy is in, behind `[egress] keys = proxy`, off by default and only in `bwrap` mode with `network = egress`; with the switch off no key proxy runs and the model key reaches the bot as before. `.agents/team/config.ini` is kept as it is; its new keys, `[egress] keys`, `[egress] key_proxy`, `[budget] requests_per_run` and `[runner.<runner>] key_route`, are documented in its comments and set to nothing. Since 0.2.4, `team doctor` names a git older than 2.31 or one whose version it cannot read, and in `bwrap` mode checks a set `[egress] proxy` also with `network = none`.

0.2.3 needs no config edit, except where an existing team meets one of three things. `[egress] proxy` must name a regular file in the project, with no `..` and no link on the way: a name outside the project, through a link or with `..` is refused, so a run with `network = egress` stops before it starts, and the prefix build and a login get no network. `team bot login` in `bwrap` mode has network only through that proxy, which is given the runner's own hosts; the catalog's `egress_proxy.py` lets only those through, and without it the login has none and says so. Git 2.31 or newer is needed, for `git fetch --atomic`.

### Landing attestations

A landing attestation is the signed record of one landed change. Since 0.2.2 it is an in-toto Statement in a DSSE envelope with the team's SSH signature, and files of the 0.2.1 form keep their form and keep verifying. It verifies the team's signed record and its binding to a commit or a tree, not correctness, honest review, or membership on a repository's main branch. Trust the signer and compare its fingerprint with a second copy, for example the release note of the tag; there is no witness or transparency log, and attestations can be withheld. Token, gate and egress evidence depends on the team and sandbox, and private hosts can relay. Signature time uses the signer's clock; CLI vendor is inferred from its name.

Where the landed commit is not in the clone, as in a public clone whose history was rebuilt, `team attest verify` compares trees. It ends `verified-tree`, exit 0, only for a commit named by id with `--commit <full id>` and the signer's key pinned with `--key SHA256:...`; without either it still compares HEAD and ends `partial`, exit 3, and a named commit with another tree is refused (`refused: subject: tree binding`, exit 1). So in the public clone only a landing whose tree equals a released tree verifies. A tree match shows equal content, not the history: not that this commit landed, is on main or is current. Where the landed commit is in your own clone, exit 0 without `--key` means that a key of the signers file verified: compare the printed fingerprint, or pass `--key`.
