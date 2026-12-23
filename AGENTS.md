# AGENTS.md

Instructions for AI agents (Claude Code, Codex, Grok Build, Antigravity) working on this repository. The pack these agents give to other teams lives in `.agents/`; this file is about changing the repository itself.

## Language

Code, comments, docs, commit messages and PRs: English.

## Workflow

- TDD: add or update a failing test first, then the change. Run the full suite before every commit.
- Test command: `python3 scripts/test-parallel.py`
- Small, focused commits with conventional prefixes (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).
- Work on a branch and open a PR. Never push to `main` directly. PRs merge only after Review Bot approves.
- A change worth a changelog line adds `changelog.d/T-N.SECTION.md` (see `changelog.d/README.md`) and leaves `CHANGELOG.md` and `site/changelog.html` to the release.

## Guardrails

- Never commit secrets, private keys, tokens, `.env` files, IP addresses or host names of private machines.
- The pack stays generic: no organisation-specific values, no pinned model versions (tiers `strong`, `mid` and `light`, see `.agents/skills/dispatch.md`; only records of a real team, `docs/examples/` and the README's "Built with WOUF", name models). Keep it small: merge before you add.
- `START.md` is loaded every session: keep it under 700 words.
- Every skill keeps the six sections of `.agents/skills/_template.md`, in order, and is named in `.agents/roles/lead.md`.
- Do not change repository visibility, publish releases, or post outside the PR without owner approval.
- No force pushes or history rewrites on shared branches.

## Layout

- `INSTALL.md`: the setup the user's agent CLI follows
- `install.sh`: the installer a stranger runs without an agent; the repository's copy carries placeholders, `scripts/release_pack.py build` writes the release's version and key lines into the released copy; tested in `tests/test_install_sh.py`
- `.agents/`: the pack (`START.md`, `rules.md`, `roles/`, `skills/`)
- `extras/`: optional examples outside the pack and outside every release archive (`bots/`, `connectors/`, `skills/`, `tools/`); `tests/test_extras.py` checks them and skips without the folder, the tools' own tests run in the CI job `extras`
- `.agents/bin/team`, `.agents/bin/log`, `.agents/bin/secret`, `.agents/bin/federate`, `.agents/bin/project`, `.agents/bin/guard`: helpers (standard-library Python, Python 3.9+; tested in `tests/test_team_cli.py`, `tests/test_log.py`, `tests/test_secret.py`, `tests/test_federate.py`, `tests/test_project_phases.py`, `tests/test_guard.py`; container tests need Docker or Podman)
- `.agents/tools/`: programs the helpers run beside a bot (`egress_proxy.py`, `key_proxy.py`; standard library, tested in `tests/test_egress_proxy.py` and `tests/test_key_proxy.py`; no test ships in the pack); their manual is `docs/EGRESS-PROXY.md`
- `.agents/team/`: the team layer users copy as defaults (config, core bots, empty board); keep it free of example data
- `verifier/wouf-verify.py`: the verifier in one file for people without WOUF (standard library, git, `ssh-keygen`); `tests/test_wouf_verify.py` compares it with `team attest verify`
- `scripts/release_pack.py`: builds the files of a release from a commit and checks a folder of them against a release signers file (`.agents/release_signers`); it never signs, the owner does (`docs/RELEASING.md`); tested in `tests/test_release_pack.py`
- `.agents/bin/teamlib/init.py`: `team init`, the install's first two steps without an agent CLI or git; tested in `tests/test_team_init.py` and run 3 of `scripts/install-smoke.sh`
- `docs/`: roadmap and design notes for the repository
- `tests/`: test suite
- `scripts/pre-gate.sh`: this repository's fast check of an agent branch before review (helpers parse, suite passes); `team flow` runs it only where `[flow] gate` names it (the shipped `.agents/team/config.ini` leaves `gate` empty: Paths only)
