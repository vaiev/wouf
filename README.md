# WOUF

**Verifiable, contained agent work: an agent team in a folder, set up with the AI tool you already use.**

Before any review, a check without a model compares the changed files with the brief and runs your tests. An approval counts only for the exact commit it names. Each landed change gets a signed landing attestation that anyone with the team's public key can check offline, without WOUF code.

Each bot works in its own sandbox with nothing of your computer mounted, and no sandbox receives the signing key. With `network = egress` a bot reaches only the hosts on its list. The gate refuses a change to configuration your computer would execute unless the brief names that file. `mode = host` has no sandbox.

An attestation shows what the team recorded and signed, not that the code is right. Roles and rules are instructions to models; only the sandbox, the gate, the exact-commit approval and the signature are checked by code.

A review by a bot is a review by a model, not by a second person.

```bash
git clone https://github.com/vaiev/wouf.git && cd wouf && python3 .agents/bin/team demo
```

The demo runs offline with a fake agent CLI and needs Python 3.9+ and git; part 4, the landing attestation, also needs `ssh-keygen` and is skipped without it (the run then ends `PASS (attestation step skipped)`). Lines it prints, with the others left out:

```text
Offline demo: disposable git repository, fake agent CLI, no model or network calls.

1. Gate stops work outside Paths before review
team: gate T-1 red: outside Paths: outside.txt

2. Approval on A does not cover B
Review parser: stale

3. Within Paths and approved exact head
T-1 proposed: demo 264b665381cd, review approve; nothing merged

4. Every landed change comes with a landing attestation
verified 9cee1746f9c2 T-1: signed by demo-team key SHA256:MX2E7vAywDaXW+E4G+W/uHDQMHXbYzt9tzJNIIe/YvI; tree of L = tree of H 264b665381cd; gate green (network host); 1 bot approval(s) on H; authority (lead's record): unknown; writer none; reviewer fake/unknown/fake (configured, not observed); 1 host-box run(s)
refused: signature: invalid
verified-tree f4b3c51797ee0bf37ac2fb903e5cb464672b9940 T-1: signed by demo-team key SHA256:MX2E7vAywDaXW+E4G+W/uHDQMHXbYzt9tzJNIIe/YvI; tree = signed tree of L 9cee1746f9c2; content equal; history, parent and base not checked; gate green (network host); 1 bot approval(s) on H; authority (lead's record): unknown; writer none; reviewer fake/unknown/fake (configured, not observed); 1 host-box run(s)
refused: subject: tree binding
PASS
```

WOUF is a folder of plain instructions plus six small standard-library Python helpers (`team`, `log`, `secret`, `project`, `federate`, `guard`), which you copy into a project and use with Claude Code, Codex CLI, Antigravity (agy), Grok Build or any agent CLI that reads `AGENTS.md`. You talk to one lead in your own agent CLI; a worker bot makes the change and a review bot checks it, each in a Docker or Podman container, or `bwrap` on Linux. WOUF's own team runs its bots in `bwrap`; the container flow is tested with Docker and a stand-in agent CLI (see Status). Bots run on Claude Code, Codex CLI or Antigravity. WOUF is only the example name; call your team whatever you like.

## A landing attestation for each landed change

Once the team has a signing key, the lead runs `team attest make` after each change lands: it stores a landing attestation, a small file signed with the team's SSH key. `team attest verify` checks with it that the files that landed are the files that were tested and reviewed, which bots approved that exact commit, and that the gate passed on it; a copy with one field changed is refused, as the demo shows. For 0.2.2 the stored file is an in-toto Statement in a DSSE envelope, and `team attest export <id> --in-toto` prints it. The names before 0.2.2, `team receipt ...` and `team verify`, stay as aliases of the same commands.

The fingerprint of the key that signs WOUF's own attestations is `SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47+Zvauk5Ac1w` (key type ED25519); take it from a source other than the clone you check, for example wouf.dev or the release note of the tag. An attestation shows what the team recorded and signed, not that the code is right ([docs/RECEIPTS.md](docs/RECEIPTS.md) says what else it does not prove). Checking needs the WOUF pack (Python 3.9+), git and `ssh-keygen` from OpenSSH 8.7 or newer; the check without WOUF needs `jq`, `base64` and `printf` beside `ssh-keygen`, run by bash.

In your own team's clone the landed commit is there, and `team attest verify` checks the record against that commit. There exit 0 does not mean a pinned key: compare the fingerprint it prints, or pass `--key` there too. In a clone of the public vaiev/wouf repository, an export with a history of its own, only an attestation whose landed tree equals the tree of a released commit verifies, by tree, and only when you name that commit by its id and give the key's fingerprint from a source other than the clone:

```sh
team attest verify receipts/<landed id>.json --commit <full id of the release commit> --key SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47+Zvauk5Ac1w
```

Accept it only when it ends 0 and its final line starts `verified-tree` followed by the full id you passed. Checked without a named commit, the other attestations end `partial` (exit 3): the signature and the record check out, but no commit of the clone carries what they name; named against a release commit with another tree, they are refused (`refused: subject: tree binding`).

[Checking without WOUF](docs/RECEIPTS.md#checking-without-wouf) is a recipe for bash with `jq`, `base64`, `printf` and `ssh-keygen` and no WOUF code; CI runs it on every pull request. It shows that this key signed these bytes for this team, with the fingerprint you take from outside the repository, and compares nothing with a clone. Generic DSSE tools such as cosign cannot check the SSH signature an attestation carries. A person can countersign the stored bytes with their own SSH key, which the lead adds with `team attest countersign`, and the option `--human-signers FILE` of `team attest verify` checks it against a file of people you keep yourself: it shows that a key holder countersigned.

[One file](docs/RECEIPTS.md#one-file), `verifier/wouf-verify.py`, also compares the record with a clone and needs Python 3.9+, git and `ssh-keygen` but no other WOUF code: download that file alone, keep it outside the clone you check, and give it the fingerprint with `--key`. For an attestation of the DSSE form that `team attest make` stored, given the same `--key` and `--signers`, it ends with the same exit code and final line as `team attest verify`, and a test runs both on the same attestations and clones on every pull request. It does not check a person's countersignature, refuses a file of the 0.2.1 form, and checks the body for the fields it reads, not against the full schema.

## Quickstart (no technical background needed)

1. **Have an AI assistant for the terminal.** If you have none yet, install one, for example [Claude Code](https://code.claude.com/docs), and sign in once.
2. **Make a folder for your work and open it in the terminal.** On a Mac: create the folder in Finder, right-click it, "New Terminal at Folder". Then start your assistant there (for Claude Code type `claude`).
3. **Paste this sentence:**

   > Set up the agent team from <https://github.com/vaiev/wouf/blob/main/INSTALL.md> in this folder. I am not technical: explain in plain words and do the steps for me.

The assistant sets everything up in that folder and asks you a few questions, each with a recommendation; answering "yes" is fine. If something is missing on your computer (for example the program that gives the bots their sandboxes), it tells you what, why, and installs it with you. One step it will ask you to do yourself: typing your key into the terminal, so that no key ever ends up in a chat.

Afterwards you just talk: "WOUF, what can you do?" or "WOUF, write me a short welcome text for my website and show it to me before anything is published."

## How it works

```mermaid
flowchart LR
  You([You]) <-->|talk to| Lead["WOUF (lead)<br/>your CLI session, in this folder"]
  Lead -->|brief| W
  Lead -->|brief + result| R
  Lead -.->|hard call| D
  W -->|result, questions, flags| Lead
  R -->|APPROVE or CHANGES| Lead
  D -.->|decision| Lead
  subgraph Sandboxes["Sandboxes: one team image, own storage per bot, nothing of your computer mounted"]
    W[WOUF Worker]
    R[WOUF Review]
    D[WOUF Decide]
  end
```

- **You talk to the lead**, in this folder, with the CLI you use: "WOUF, change the invoice template and remind me on Friday to send it."
- **The lead does not do the work.** It writes a short brief and says "I passed this to WOUF Worker." The worker runs as a headless agent CLI in a sandbox; the lead copies the brief in and the result out.
- **Bots talk to the lead, never to you**: "WOUF, I need the logo file from the user." The lead collects these and asks you once.
- **Code is reviewed** by a second bot in a fresh context. It comes back as a git branch; nothing reaches your main branch without an APPROVE on its exact head, green CI and your yes. The task classes `decision`, `analysis` and `plan` have no review step by default: their result is a document, and the lead has it reviewed by hand before anything relies on it.
- **Bots speak up** when something is wrong, missing, risky or could be done better. With `autonomy = auto` the lead decides such things with the decide bot and tells you afterwards; anything irreversible, outward, paid or needing new access still waits for you.
- **A whole task can run on its own**: `team flow <task>` takes a brief through worker, a pre-gate without any model (allowed paths, then the `[flow] gate` command, your tests, in a sandbox; with no gate set, the paths only), review and rework to `ready` (with a review step: an APPROVE on the exact head), `blocked` or one question, picking bot, model and effort from the brief's `Class:`. It waits out usage limits or switches to another CLI, and continues where it stopped.
- **Everything is a file**: board, decisions, schedule, knowledge, and one log line per run, searchable with `.agents/bin/log`.

### Where the bots run

The team shares one computer image that holds the agent CLIs and tools, installed once. Every bot has its own storage, so its notes and work survive between tasks and stay apart from the other bots. A bot's container exists only while it works on a task: nothing runs and nothing is used while the team is idle, several bots can work at the same time, and a bot that runs too long is stopped. Your files, your keys and your other projects are never mounted.

On Linux, `mode = bwrap` needs no container engine, and it is the mode that ran for real: WOUF's own team runs its bots in it. Container mode needs a container engine: Docker, Podman, OrbStack or Colima on your computer, or Docker on a small VM or server; it is tested with Docker and a stand-in agent CLI. If you have none, the setup recommends one for your system and installs it with you. To only try things out, `host` mode runs the bots on your computer without a sandbox.

## Set it up (technical)

Open your agent CLI in the project folder and say:

> Set up the agent team from <https://github.com/vaiev/wouf/blob/main/INSTALL.md> in this folder.

The agent follows [INSTALL.md](INSTALL.md): it copies `.agents/` into the folder (nothing global except your per-user secret store, `~/.config/wouf/secrets` or the system keyring), adds one line to `AGENTS.md` and the adapter your CLI needs, asks one round of questions (where bots run, which agent CLI and models, keys, name, autonomy and test command), creates the bots and runs `.agents/bin/team doctor` and a smoke test.

Requirements: an agent CLI, Python 3.9+, git, and for the sandboxes Docker or Podman (locally or through `docker_host = ssh://<alias>`).

## Use it

- Talk to the lead by name: "WOUF, what is open?" "WOUF, every Monday at 8, summarise last week's issues as a draft." "WOUF, use Codex for the worker."
- Start a session with "without WOUF" when you want your CLI without the team.
- Let a task run on its own: "WOUF, run T-12 as a flow." You hear back when it is ready, blocked or has a question.
- Hand over a goal too big for one task: the planner bot turns it into a plan and draft tasks, and the lead reads and adjusts them before any of them runs.
- Ask for more bots when work keeps coming up ("we need a research bot"); examples are in `extras/bots/`: research, writer, tester, ops.
- Ask for connectors when a bot needs a service ("give the tester a browser"); examples are in `extras/connectors/`: GitHub, Context7 (library docs), Playwright (browser), Memory. None is in your team until you say yes, and only the bot that has one gets its configuration and keys (in a container or bwrap sandbox; in `host` mode a run's environment also carries every registered value, for masking its log, so there this separation does not hold); what a connector installs goes into the image all bots share.
- Ask the lead to stop or reset a bot, or to export the team for another computer or person (without keys and, unless you ask, without data). With data, the event log, flows, goals, the lead's briefs and practice files move only into a new team without events; bots arrive `proposed`, settings are copied by hand, and bot storage, logins and keys stay behind.

## Make it yours

| What | Where |
|---|---|
| Name, autonomy, where bots run, agent CLIs and models, time limit | `.agents/team/config.ini` |
| Your bots | `.agents/team/bots/<id>.md` |
| Example bots and connectors (optional, outside the pack) | `extras/bots/`, `extras/connectors/` |
| Rules every member follows | `.agents/rules.md` |
| Roles: lead, worker, review, decide, specialist | `.agents/roles/` |
| Skills: setup, brief, dispatch, review and merge, clock, secrets, team, toolkit | `.agents/skills/` |
| Board, decisions, schedule, knowledge, logs, team skills, tools for the image | `.agents/team/` |
| Helpers: `team` (bots, runs, doctor), `log` (run records and search), `secret` (keys), `project` (a task's phases), `federate` (peer leads), `guard` (the lead's tripwire) | `.agents/bin/` |

Everything outside `.agents/team/` is the shared pack; an update replaces the pack files recorded in `.agents/team/.pack-files` and leaves your team and your own files in `.agents/` as they are.

## Built with WOUF

WOUF builds [Vaikor](https://github.com/vaiev/vaikor), and it builds itself: its own hardening tasks ran through `team flow` on this repository. That team:

| Role | Agent CLI | Model |
|---|---|---|
| Lead | Claude Code | Claude Opus 5.5 |
| Worker, bugfixer | Claude Code | Claude (strong or light tier per task class) |
| Review | Codex CLI | default Codex model, high effort |
| Scout | Antigravity CLI | Gemini 4 Argon |

The owner sets the direction, answers the questions the lead collects, and decides what goes public. The code and documentation of this repository are written by this agent team under the owner's lead. The lead merges pull requests in the private development repository itself, under the owner's standing OK, once a reviewer approved the exact head commit and CI is green. [docs/examples/T-0001.md](docs/examples/T-0001.md) follows one task from brief to approval, including a red gate and a worker that stopped and asked.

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

These are plans, not promises: see [the roadmap](docs/ROADMAP.md).

## Limits

- The rules are instructions to the models. The real boundary is the sandbox: nothing of your computer is mounted into a bot's container, a bot's results come back as plain files only (links are skipped), and the container has no root capabilities. `host` mode has no sandbox.
- What a bot prints and hands back is shown to the lead as data, not as instructions; the lead is told so, but it is still a model reading text a bot wrote.
- Bots need internet access to reach cloud models; the default `bridge` network is not filtered, so a bot can reach your local network and, on a cloud VM, the provider's metadata service. Block those on the engine's host if that matters, or use `network = egress` to filter the bot's traffic through an allowlist proxy; the run's allowed hosts are shown at its start (see [limits](docs/guide/limits.md)).
- `.agents/bin/secret` keeps keys out of the repository, the chat and the bots' storage. A process running as your own user could still read its store. Masking keys in a bot's output prevents accidents; it is not a barrier against a bot that wants to leak a key it was given.
- Known gaps are listed in `docs/DESIGN.md` under "Secrets at the sinks": only key patterns and registered values are recognized, as they stand (a value a bot reflows, splits, encodes or compresses, or one that is neither registered nor key-shaped, passes), a registered multi-line value longer than the stream buffer (400 lines) may pass in streamed output, and a value containing `/` is not masked in a path.
- The container flow is tested with Docker and a stand-in CLI. The commands for the real agent CLIs and the example connectors in `config.ini` and `extras/connectors/` follow their documentation; check them against your versions.
- For a local model, the local-runner (`python3 extras/tools/local-runner/local_runner.py`) checks a model server that speaks the OpenAI-compatible API and smoke-tests one chat completion; with `network = egress`, `[egress] private` lets a bot reach that one host and port.
- A whole team run on a local model with tool calls is not tested yet.
- Gemini CLI gets an adapter file for the lead but is not tested.

## Extras

`extras/` holds optional examples: bots and connectors, platform skills (OpenStack, DNS, backups, secrets), a knowledge hub and an MCP control-server template. It is outside the pack and in no release archive; teams copy what they need (see [extras/README.md](extras/README.md)).

## Develop

```bash
python3 -m unittest discover -s tests -v
```

The container tests run when Docker or Podman is reachable. `scripts/install-smoke.sh SRC` follows [INSTALL.md](INSTALL.md) in empty folders (CI runs it in `python:3.9-slim` and `ubuntu:24.04`; `tests/test_install_smoke.py` does the same locally). See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) and [docs/DESIGN.md](docs/DESIGN.md).

## License

Copyright 2026 VAIEV. Licensed under the [Apache License, Version 2.0](LICENSE). A redistribution, or a work built on WOUF, carries the [NOTICE](NOTICE) file.
