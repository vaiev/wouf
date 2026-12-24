# Install

Three commands put WOUF into a folder and set the team up. None of them needs an AI.

## What you need

- Linux or macOS. On Windows, use WSL 2.
- `python3` 3.9 or newer, `git` and `ssh-keygen`.
- A terminal.
- On Linux, for bots in `bwrap` with Claude Code or Codex CLI: `npm`, installed for the whole computer (Debian and Ubuntu: `sudo apt install npm`). The team installs that CLI for its bots with it, and a sandbox does not see an `npm` in your home, as nvm puts it there.

An agent CLI comes later: the team's lead is a session of the one you use. The install itself runs without it.

## The three commands

Download `install.sh` of the newest release, read it, then run it.

```bash
curl -fLO https://github.com/vaiev/wouf/releases/latest/download/install.sh
sh install.sh my-project
cd my-project && .agents/bin/team setup
```

1. The first line downloads the installer. For another release, put `download/vX.Y.Z` in place of `latest/download`. It is a short shell script. Read it before you run it (`less install.sh`), and never pipe a download into a shell.
2. The second line downloads the release, checks it and puts the pack into the folder `my-project`. Before it installs, it shows the fingerprint of the key that signed the release and asks. Compare the fingerprint with the one below, then answer `y`.
3. The third line asks where the bots run, which agent CLI they use, the lead's name, how much it decides alone and your test command. Each question has a default. It never takes a key, and it ends with `team doctor`, which says what is still missing, and with your next steps.

Two steps are left, and the setup prints both. Store the key it names, if your agent CLI needs one. Then start that CLI in `my-project` and say: "WOUF, finish the setup." The lead creates the bots and gives the worker a first small task, so that you see the team answer.

## The release key

The release key's fingerprint is `SHA256:D4rsGRkJ4LAgFnqzZpnxeKGSHNF/3SxVOfJQZjWH1z0` (key type ED25519); 0.2.6 is the first signed release.

Compare the fingerprint in two places that do not depend on each other, for example wouf.dev and the text of the release tag on GitHub. Two hosts are better than one, and neither is proof.

## What the check proves

- It proves that the release key signed exactly these digests and that the files you downloaded have them. A file changed on the way, on a mirror or at the host fails the check.
- It does not prove that the code is safe. It says who published the bytes.
- It does not prove that this is the newest release. An older signed release still passes the check.
- A first install has no earlier key to go by. It trusts the fingerprint you compared.

## Check by hand

`install.sh` is the short form of five steps you can do yourself. Make a new, empty folder, go into it and download the three release files:

```bash
curl -fLO https://github.com/vaiev/wouf/releases/download/vX.Y.Z/wouf-X.Y.Z.tar.gz
curl -fLO https://github.com/vaiev/wouf/releases/download/vX.Y.Z/SHA256SUMS
curl -fLO https://github.com/vaiev/wouf/releases/download/vX.Y.Z/SHA256SUMS.sig
```

Write the release key's line into a file named `release_signers`. The line stands in `install.sh` of that release, between the quotes after `SIGNERS=`, and in `.agents/release_signers` at the release tag. Its first word is the key's name; use it after `-I`. Then check the signature and the digest, unpack, and install:

```bash
ssh-keygen -Y verify -f release_signers -I NAME -n wouf-release -s SHA256SUMS.sig < SHA256SUMS
grep '  wouf-X.Y.Z.tar.gz$' SHA256SUMS | sha256sum -c -
tar -xzf wouf-X.Y.Z.tar.gz
mkdir my-project
wouf-X.Y.Z/.agents/bin/team init my-project
```

The first command must say `Good "wouf-release" signature for NAME with ED25519 key SHA256:...`. That line alone proves little: it only says that the key in your file signed the sums. Compare the fingerprint it prints with the one under "The release key" above, and stop if they differ. The second command must say `wouf-X.Y.Z.tar.gz: OK`. On macOS, use `shasum -a 256` in place of `sha256sum`. Stop if either check fails. `team init` copies the pack into the folder you made, overwrites nothing and needs no network. Then run `.agents/bin/team setup` there, as above.

## Where the bots run

On Linux, `bwrap` is the mode WOUF's own team runs. Container mode is tested with Docker and a stand-in agent CLI. `host` mode has no sandbox and is for trying things out.

`team setup` asks which one you want and recommends one for your computer. [Safety](https://wouf.dev/docs-safety.md) explains what each mode keeps apart.

## With your agent CLI

If you would rather let your agent CLI do it, open it in the folder and say:

> Set up the agent team from <https://github.com/vaiev/wouf/blob/main/INSTALL.md> in this folder. I am not technical: explain in plain words and do the steps for me.

The agent runs the same commands from `INSTALL.md` and asks the setup's questions in the chat. One step stays yours: you type your key into your own terminal, so that no key ends up in a chat.

## Next

- [The first ten minutes](https://wouf.dev/docs-first-ten-minutes.md): a guided first try.
- [Getting started](https://wouf.dev/docs-getting-started.md): adapters, runners and tiers.
- [Limits](https://wouf.dev/docs-limits.md): what WOUF does not do.
