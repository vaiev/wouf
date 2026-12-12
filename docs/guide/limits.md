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
- Keys still reach the bot as with `bridge`; there is no key proxy yet. The CLI's model API and login hosts must be open.
- The default host lists for each CLI are unverified until you try them: run the CLI once, read the refused hosts in `egress.log`, and set the lists to what it really needs.
- The proxy refuses private and loopback addresses. The one exception is `[egress] private = host:port`: exactly the listed loopback or private pairs (a literal address or the container host alias, one port each) pass, for a model server on your own computer; every other private address stays refused, the default is empty, and `team run` says the pairs at start. A whole private network is never reachable.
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

## Version 0.2.3

Version 0.2.3, dated 2026-12-12, is the latest release; 0.2.2, dated 2026-12-10, 0.2.1, dated 2026-11-15, 0.2.0, dated 2026-11-12, and 0.1.0, dated 2026-11-06, came before it. This guide describes `main`; the changelog says what each contains, and lists the known limits of 0.2.2 and 0.2.3.

0.2.3 needs no config edit, except where an existing team meets one of three things. `[egress] proxy` must name a regular file in the project, with no `..` and no link on the way: a name outside the project, through a link or with `..` is refused, so a run with `network = egress` stops before it starts, and the prefix build and a login get no network. `team bot login` in `bwrap` mode has network only through that proxy, which is given the runner's own hosts; the catalog's `egress_proxy.py` lets only those through, and without it the login has none and says so. `team doctor` checks `[egress] proxy` only with `network = egress`. Git 2.31 or newer is needed, for `git fetch --atomic`; `team doctor` does not check the version.

### Landing attestations

A landing attestation is the signed record of one landed change. Since 0.2.2 it is an in-toto Statement in a DSSE envelope with the team's SSH signature, and files of the 0.2.1 form keep their form and keep verifying. It verifies the team's signed record and its binding to a commit or a tree, not correctness, honest review, or membership on a repository's main branch. Trust the signer and compare its fingerprint with a second copy, for example the release note of the tag; there is no witness or transparency log, and attestations can be withheld. Token, gate and egress evidence depends on the team and sandbox, and private hosts can relay. Signature time uses the signer's clock; CLI vendor is inferred from its name.

Where the landed commit is not in the clone, as in a public clone whose history was rebuilt, `team attest verify` compares trees. It ends `verified-tree`, exit 0, only for a commit named by id with `--commit <full id>` and the signer's key pinned with `--key SHA256:...`; without either it still compares HEAD and ends `partial`, exit 3, and a named commit with another tree is refused (`refused: subject: tree binding`, exit 1). So in the public clone only a landing whose tree equals a released tree verifies. A tree match shows equal content, not the history: not that this commit landed, is on main or is current. Where the landed commit is in your own clone, exit 0 without `--key` means that a key of the signers file verified: compare the printed fingerprint, or pass `--key`.
