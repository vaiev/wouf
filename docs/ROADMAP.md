# Roadmap

This page says what version 0.2.7 contains, what is being built now, and what may come after. Version 0.2.7 is the latest release, dated 2026-12-25 (`.agents/VERSION`, `CHANGELOG.md`); it follows 0.2.6, dated 2026-12-24, 0.2.5, dated 2026-12-21, 0.2.4, dated 2026-12-19, 0.2.3, dated 2026-12-12, 0.2.2, dated 2026-12-10, 0.2.1, dated 2026-11-15, 0.2.0, dated 2026-11-12, and 0.1.0, dated 2026-11-06.

Each item names where it lives in the code as `file::symbol`. `teamlib/run.py::mask_stream` means the function `mask_stream` in `.agents/bin/teamlib/run.py`; `bin/` means `.agents/bin/`. The rules, roles and skills are instructions to the models: the code does not enforce them.

## Now: what 0.2.7 contains

Everything 0.1.0 contained, listed here, and what 0.2.0, 0.2.1, 0.2.2, 0.2.3, 0.2.4, 0.2.5, 0.2.6 and 0.2.7 add ("New in 0.2.0", "New in 0.2.1", "New in 0.2.2", "New in 0.2.3", "New in 0.2.4", "New in 0.2.5", "New in 0.2.6" and "New in 0.2.7", below).

### The team

- A team in a folder: lead, worker, review, decide, and for flows scout, bugfixer and planner (`.agents/team/bots/`). Fresh setup, update and remove follow one tested path in `INSTALL.md` (`scripts/install-smoke.sh`).
- One team image, own storage per bot, a container only while a bot works; nothing of the host mounted; remote engines on VMs and servers through an SSH alias (`teamlib/engine.py::bot_command`, `teamlib/engine.py::where`). `team bot reset` and `remove` stop, and remove nothing, when a bot's storage cannot be archived (`teamlib/engine.py::archive`).
- Example bots and connectors, outside the pack until a team copies one (`extras/bots/`, `extras/connectors/`); `team doctor` for setup problems (`teamlib/status.py::cmd_doctor`).
- Any agent CLI; keys passed per run, never stored with the bots; subscription logins per bot with `auth = login` (`teamlib/engine.py::uses_login`); tier, model and effort per run (`teamlib/run.py::prepare_model`); a `pass` secret backend (`bin/secret::read_pass`).
- Masking of registered values and key patterns in output, results, logs and run records, including long private-key bodies in streamed output (`teamlib/core.py::mask_secrets`, `teamlib/run.py::mask_stream`). The known gaps are listed in `README.md` under "Limits".
- Flows: `team flow` from a brief to `ready`, `blocked`, `limited` or a question: task classes, a pre-gate without a model, review on the exact head, bugfixer for `[bug]` findings (`teamlib/flow.py::do_flow`, `teamlib/flow.py::review_verdict`). `bin/team` is a launcher of command modules (`bin/team::registry`).
- A review delivered by hand, outside a flow, can be proposed for merge too, but only with an approval of the exact head of the branch (`teamlib/state.py::do_merge`).
- Logs with status, timeline and search (`bin/log`). Export and import of a team (`teamlib/porting.py::cmd_export`, `teamlib/porting.py::cmd_import`): import applies only data; settings, `provision.sh` and connectors are quarantined in `team/import/`; with `--with-data` a snapshot of the event log, flows, goals, the lead's briefs and the practice files comes along, which import applies only to a team without events. A guard hook for the lead's own session (`bin/guard::check_hook`); `--repo` on another repository and at any commit (`teamlib/run.py::split_repo`).
- An optional egress allowlist for bot containers: a proxy limits outbound hosts and model API paths, and each run gets only its own CLI's model hosts (`teamlib/engine.py::egress_prepare`). Keys still reach the bot unless `[egress] keys = proxy` is set ("New in 0.2.4", below).
- `mode = bwrap` on Linux without a container engine: a bubblewrap sandbox per run (`teamlib/bwrap.py::box_argv`), a team prefix for the image (`teamlib/bwrap.py::ensure_prefix`), the gate in the sandbox (`teamlib/bwrap.py::gate_run`). CPU, memory and process limits come from a systemd user scope where one works (`teamlib/bwrap.py::limit_argv`, `teamlib/bwrap.py::scope_usable`); without it a run warns and goes on without them. `team doctor` refuses a bwrap setup that cannot run a bot (`teamlib/status.py::bwrap_doctor`). It is weaker than a container (`docs/DESIGN.md` §2).
- `team update`: a preflight that lists the changes, an upgrade path from the installed version to the target, a backup before every apply, rollback, and `team --version` (`teamlib/update.py::do_update`, `teamlib/update.py::upgrade_path`, `teamlib/update.py::make_backup`, `teamlib/update.py::restore_backup`). The rules for release entries are in `.agents/upgrade/README.md`.
- `team update --bots` in container mode: a preview of a team image rebuild when its recipe changed; with `--yes` it builds under a temporary tag, puts the image in use only after a successful build while no bot task runs, and checks each active bot's login read-only; storages, logins and keys stay (`teamlib/update.py::refresh_bots`, `teamlib/update.py::refresh_image`) (T-0108).
- The redesigned wouf.dev website (`site/`).
- `team demo`: an offline demonstration with a fake agent of the gate and the exact-head approval (`teamlib/demo.py::do_demo`); since 0.2.0 it ends with a landing attestation (below).
- The test suite runs in parallel processes (`scripts/test-parallel.py::main`).

### A: speed core

- A boot in one call (`team context`, `teamlib/status.py::cmd_context`) and a lean pack: skills point at the commands, `team skill NAME` prints one skill's "Sequence of work" (`teamlib/help.py::do_skill`), `team brief new` a brief skeleton (`teamlib/help.py::do_brief`).
- Unchanged run-record indexes stay warm (`bin/log::index`); one SSH round trip per container pipeline (`teamlib/engine.py::shell`); a warm gate cache, which `team gate --fresh-cache` empties (`teamlib/gate.py::fresh_cache`).

### B: state engine

- State in an append-only event log (`bin/log::event_append`), a SQLite cache and Markdown projections: `team task`, `team question`, `team decision`, `team schedule`, `team merge propose` (`teamlib/state.py::do_task`, `do_question`, `do_decision`, `do_schedule`, `do_merge`). Hand edits of the board are found and offered for import (`team state`, `teamlib/state.py::do_state`).
- Knowledge: `team ask` with quoted, cited hits (SQLite FTS5), lessons proposed by bots and accepted by the lead (`teamlib/ask.py::do_ask`, `teamlib/ask.py::do_lesson`), optional project sources; a context graph per bot task (`teamlib/graph.py::graph`).

### C: project operating system

- `team stats` with token numbers and the lead's share (`teamlib/stats.py::cmd_stats`); the tiers `strong`, `mid` and `light` (`teamlib/engine.py::tier_model`); usage limits, waited out or handed to a fallback runner (`teamlib/run.py::limit_hit`, `teamlib/flow.py::flow_next`); one capped `LOGIN.md` per bot task (`teamlib/login.py::build`).
- Parallel stages in a flow; `team batch` runs one plan wave on several workers, with one plan schema for planner and batch, the repository and base kept, a stopped wave resumed, and an overlap of paths refused before anything starts (`teamlib/batch.py::run_batch`, `teamlib/batch.py::first_overlap`); `team meta` for repeated step chains (`teamlib/meta.py::cmd_meta`).
- Goals through four phases with `team goal` (`teamlib/goal.py::do_goal`): INIT with a classifier without a model (`teamlib/classify.py::classify`), CONCEPT as a class `plan` task that can be resumed (`teamlib/goal.py::goal_concept`), REALIZE through `team batch` (`teamlib/goal.py::goal_realize`), VERIFY with verdicts and merge proposals, which reports a head or a package count that does not match (`teamlib/goal.py::goal_verify`).
- Session hooks at zero cost (`team context --claude`, `team session end`, `teamlib/session.py::cmd_session`), staged runs (`--staged`, `team apply`, `teamlib/staged.py::do_apply`), token caps per run and per day (`teamlib/engine.py::budget_caps`), and an end date for a bot (`teamlib/core.py::until_days`).
- Only the team skills marked active, or on trial for this task, go into a sandbox (`teamlib/run.py::staged_team_skills`).

### D: companion and showcase

- The companion cockpit, an optional extras tool (`extras/tools/companion/companion.py`), on `team snapshot --json` and `team events` (`teamlib/snapshot.py::do_snapshot`, `teamlib/snapshot.py::do_events`), with owner actions behind a launch token. `bin/project` turns a plain goal into a brief and task waves (`bin/project::cmd_brief`, `bin/project::cmd_deps`).
- A worked example of one real task, from brief to approval (`docs/examples/T-0001.md`).

### E: A2A bridge

- Signed envelopes between two leads (`bin/federate::cmd_pack`), a git mailbox transport (`bin/federate send`, `pull`: `bin/federate::cmd_send`, `bin/federate::cmd_pull`) and the inbox (`bin/federate receive`, `bin/federate::cmd_receive`). A received task, question or decision becomes an event in the team's own state, under the same task-id rules as `team task` (`bin/federate::apply`, `bin/federate::check_task`). See `docs/FEDERATION.md`.

## New in 0.2.0

Not in 0.1.0; `CHANGELOG.md` lists them under "[0.2.0] - 2026-11-12".

- Change receipts, called landing attestations since 0.2.2 (`docs/RECEIPTS.md`): R1 the format and signature (`teamlib/receipt.py::check_receipt`, `teamlib/receipt.py::sign`); R2 and R2.1 the evidence each flow step and `gate.json` keep (`teamlib/evidence.py::never_ran`, `teamlib/evidence.py::egress_summary`); R3 `team receipt make` and `team receipt resign`, with the file in `team/receipts/` and a git note in `refs/notes/wouf-receipts` (`teamlib/attest.py::build`, `teamlib/attest.py::store`, `teamlib/attest.py::resign`); R4 `team verify`, offline (`teamlib/verify.py::do_verify`); R5 `team receipt export --in-toto` (`teamlib/intoto.py::cmd_export`). The lead makes a receipt after a landing (`skills/review-merge.md`); nothing makes one by itself.
- `team demo` ends with a receipt made, signed with a throwaway key, verified offline and a tampered copy refused (`teamlib/demo.py::receipt_step`).
- Task classes from the config: every `[class.<name>]` with a `tier` is a class, and `steps` and `rounds` set its flow and its review rounds (`teamlib/core.py::known_classes`, `teamlib/flow.py::class_table`, `teamlib/flow.py::flow_next`).
- `[egress] private`: a narrow `host:port` exception for a model server on your own computer (`teamlib/engine.py::egress_prepare`, `.agents/tools/egress_proxy.py::parse_private`).
- `team flow TASK --close --reason TEXT`: an end event for a flow that landed another way (`teamlib/flowend.py::close`).
- New task and goal ids keep the team's zero padding (`teamlib/core.py::next_task_id`).

## New in 0.2.1

Not in 0.2.0; `CHANGELOG.md` lists them under "[0.2.1] - 2026-11-15". There is no upgrade step and no new config key (`.agents/upgrade/0.2.1.md`).

- The lead's guard refuses more crafted lines: a `cd` with a redirection or through a missing folder adds its folder, a `cd` whose folder holds `..` and passes a symlink (or runs in a session folder reached through one) and any `cd` after a `cd` that passed a symlink refuse the line, a lead_env value that names a path the line writes refuses it too, a `cp` or `mv` into a folder the line made is checked as the path bash writes, and a `mkdir` with `..` refuses the line (`bin/guardlib_lead.py::cd_way`, `bin/guardlib_lead.py::cd_walk`, `bin/guardlib_lead.py::named`, `bin/guardlib_lead.py::env_value`).
- The series gate counts passes, runs every importable `tests/test_upgrade_*.py` of the diff and takes `001/002` (`teamlib/gate_series.py::series_of`, `teamlib/gate_series.py::upgrade_tests`, `teamlib/gate_series.py::complete`).

## New in 0.2.2

Not in 0.2.1; `CHANGELOG.md` lists them under "[0.2.2] - 2026-12-10", with every behaviour change and known limit. There is no upgrade step; a signers line needs `namespaces="wouf-receipt-v1,wouf-receipt-v2"` before a 0.2.2 attestation verifies (`.agents/upgrade/0.2.2.md`).

- Landing attestations: the signed record of a landed change has a new name, and its commands are `team attest make|resign|export|need|verify|countersign`, with the old names as aliases on the same handler (`teamlib/attest.py::do_receipt`, `teamlib/verify.py::do_verify`).
- The gate refuses a change to host-executed configuration unless a Class security brief names the file exactly: agent, editor, hook and CI files, `.agents/`, every link and submodule pointer a branch touches, every file the `[flow] gate` command names, and `[gate] config_paths` (`teamlib/gate_paths.py::check`, `teamlib/gate_paths.py::command_files`, `teamlib/gate_paths.py::is_changed_config`, `teamlib/core.py::CONFIG_ROOTS`); the classifier proposes Class security for those paths (`teamlib/classify.py::CONFIG_GLOBS`).
- The gate fails closed: no green without a gate run on the flow's head in its declared sandbox, nothing on the host when the sandbox does not start, and a blocked flow on a config deny or an engine fault (`teamlib/gate.py::engine_problem`, `teamlib/gate.py::sandbox_ready`, `teamlib/gate.py::gate_stop`).
- Each run records its sandbox kind, and `team merge yes` records the lead's claim of merge authority as `merge.authorized` (`teamlib/evidence.py::box_of`, `teamlib/evidence.py::run_record`, `teamlib/state.py::merge_yes`).
- The signing key stays with the lead: refused inside the project, the team folder or the guard's write roots, never staged into a run, no SSH agent for a host bot, signing with an environment of its own (`teamlib/signer.py::under`, `teamlib/signer.py::staging_check`, `teamlib/signer.py::sign_env`); the lead's guard refuses commands that touch the key, a string tripwire (`bin/guard::signing_keys`).
- The body `wouf.receipt.v2` with base tree, the gate's sandbox, limits and configuration paths, each run's box and whether it could commit, the lead's recorded authority and an independence summary (`teamlib/receipt.py::check_v2`, `teamlib/receipt.py::independence_of`).
- DSSE: `team attest make` stores the v2 body as an in-toto Statement in a DSSE envelope with the team's SSH signature over the PAE under `wouf-receipt-v2`; files of 0.2.1 keep their form (`teamlib/intoto.py::statement`, `teamlib/intoto.py::pae`, `teamlib/intoto.py::parse_envelope`, `teamlib/intoto.py::sign`, `teamlib/attest.py::store`).
- Tree binding: where the landed commit is absent, `team attest verify` ends `verified-tree` only for a commit named by id and a key pinned with `--key` (`teamlib/verify.py::tree_binding`, `teamlib/verify.py::requested_commit`).
- A person's countersignature, stored with `team attest countersign` and checked with `team attest verify --human-signers` against the verifier's own signers file (`teamlib/attest.py::countersign`, `teamlib/intoto.py::human_key`, `teamlib/verify.py::countersignature`); signers lines count only in one plain Ed25519 form, in verify and in federation (`teamlib/receipt.py::trusted_lines`, `bin/federate::trusted_lines`).
- A recipe in `docs/RECEIPTS.md` checks an attestation with `jq`, `base64`, `printf` and `ssh-keygen` alone; its test runs it as written, also in the CI job `interop` (`tests/test_dsse_outside.py::recipe`).
- `team demo` verifies the attestation by tree in a copy with fresh history and refuses it there after one changed byte (`teamlib/demo.py::fresh_tree`, `teamlib/demo.py::by_tree`).
- The README's scope and the site's new text are pinned byte for byte, and each README sentence there is approved wording or names the test that backs it (`tests/test_readme_claims.py::BLOCKS`, `tests/test_site.py::DEMO_FIGURE`).

## New in 0.2.3

Not in 0.2.2; `CHANGELOG.md` lists them under "[0.2.3] - 2026-12-12", with the known limits. There is no upgrade step; an existing team meets three things: an `[egress] proxy` outside the project or reached through a link or `..` is refused, `team bot login` in `bwrap` mode has network only through `[egress] proxy`, and git 2.31 is the minimum (`.agents/upgrade/0.2.3.md`).

- The gate's built-in list of host-executed configuration also names plugin, hook, profile, MCP and rules paths of more agent harnesses, among them OpenCode, Kiro, Qwen Code and GitHub Copilot, and the rule files `AGENT.md` and `AGENTS.local.md` (`teamlib/core.py::CONFIG_ROOTS`, `teamlib/gate_paths.py::under_root`).
- A worker or bugfixer step whose commits did not reach the flow's branch ends the flow blocked instead of counting as ready on the old head; the import is never forced and names its cause (`teamlib/run.py::import_result`, `teamlib/flow.py::flow_step`).
- A worker or bugfixer step whose run reports any result error ends the flow blocked with that error (`teamlib/flow.py::flow_step`, `teamlib/run.py::collect`).
- No import of a bot's bundle takes its tags: the task branch after a run, `team apply` and the bot's other branches (`teamlib/run.py::import_result`, `teamlib/staged.py::apply`, `teamlib/engine.py::keep_others`).
- Git 2.31 is the minimum: the import of a bot's task branch after a run uses `git fetch --atomic` (`teamlib/run.py::import_result`).
- `team bot login` in `bwrap` mode can reach the network through the egress proxy, whatever `network` is: the login box has only the proxy's socket, and the proxy is given the runner's own hosts, never `[egress] allow`; the catalog's `egress_proxy.py` lets only those through. If the proxy does not start, the login stops; without `[egress] proxy` it has no network and says so (`teamlib/bwrap.py::login_proxy`, `teamlib/bwrap.py::proxy_argv`, `teamlib/bwrap.py::login`).
- `[egress] proxy` is read by one rule for a run with `network = egress` and, in `bwrap` mode, the prefix build, a login (whatever `network` is) and `team doctor`, which checks it only with `network = egress`: a regular file in this project, with no `..` and no link at any step below the project's folder (`teamlib/core.py::egress_proxy_file`, `teamlib/flow.py::prepare_egress`, `teamlib/bwrap.py::build_proxy`, `teamlib/status.py::bwrap_doctor`).

## New in 0.2.4

Not in 0.2.3; `CHANGELOG.md` lists them under "[0.2.4] - 2026-12-19", with the known limits. There is one upgrade step, done by hand: a team that registered the guard hook before 0.2.4 changes its command to `python3 -I .agents/bin/guard hook` in its CLI's settings, which `team update` does not edit. The key proxy is off until a team sets `[egress] keys = proxy` (`.agents/upgrade/0.2.4.md`).

- The key proxy for egress runs in `bwrap` mode, behind the switch `[egress] keys = proxy`, off by default: steps 1 to 9 of `docs/plans/KEY-PROXY.md` (the setup in `INSTALL.md`, the design in `docs/DESIGN.md`, sections 2 and 6). A run's model key stays in the key proxy process and the bot gets a dummy key and, where its route names one, a base URL; a runner without a key route, with `auth = login` or in `mode = container` is refused before anything starts, and `team doctor` names it; a run on a box last used with the key in the bot is refused before anything is staged, and the refusal names `team bot reset`, but `team doctor` does not check the box; run.json records where the key was (`teamlib/keyroute.py::key_plan`, `teamlib/keyroute.py::where_served`, `teamlib/bwrap.py::box_kept`, `teamlib/bwrap.py::key_start`, `teamlib/keyroute.py::end_check`, `teamlib/status.py::key_doctor`, `teamlib/keyroute.py::key_spec`).
- With the switch on, the end check opens a staged file without following a link or waiting on a FIFO and looks for the stored value of every name kept from the bot, and a `key_route` whose `base_url` is its dummy, its key or a connector's secret is refused (`teamlib/keyroute.py::held_bytes`, `teamlib/keyroute.py::withheld`, `teamlib/keyroute.py::stored_checks`).
- A Codex run with an API key and the switch off gets its stored `OPENAI_API_KEY` as `CODEX_API_KEY` too, the name `codex exec` reads, unless the run already passes a stored `CODEX_API_KEY` (`teamlib/keyroute.py::codex_steps`).
- `team bot login` and a login check in `bwrap` mode hold the member's lock from their box check until their sandbox ends, so `team bot reset` waits for them (`teamlib/bwrap.py::in_box`, `teamlib/bwrap.py::box_lock`).
- The guard: the environment-dump check matches the whole line as plain text, a reading tool is refused only on secret material, and with `lead_mode` off every `.agents/bin/guard*` is refused as a write target (`bin/guard::env_dump`, `bin/guard::read_reason`, `bin/guard::guard_file`).
- The guard and the helpers `team`, `log`, `secret`, `federate` and `project` re-execute themselves with `-I` when started as a script without it (`team` not under a caller that already loaded this pack's `teamlib`), and `team` loads `teamlib` by its path; `team update` runs the new pack's doctor bootstrap with `python3 -I` (`bin/guard::_isolate`, `bin/team::_isolate`, `bin/team::pack_module`, `teamlib/update.py::DOCTOR`).
- `[egress] proxy` is checked step by step with `lstat`, a name the file system refuses is a refusal, and where `os.open` takes `dir_fd` it is read through the very path that was checked, from the project's folder down without following a link (`teamlib/core.py::egress_proxy_path`, `teamlib/core.py::egress_proxy_text`, `teamlib/core.py::egress_proxy_entry`).
- The login's proxy log is written, and the member logs merged in container and `bwrap` mode are read and written, without following a link at any step from the team folder down, where `os.open` and `os.mkdir` take `dir_fd` (`teamlib/core.py::open_below`, `teamlib/core.py::put_below`, `teamlib/core.py::merge_below`).
- `log` opens its own files without following a link at the file itself, and its two SQLite caches without following one already there when a command starts; it rebuilds its search cache under a lock, and `log state wait` refreshes the state cache only when a file changed (`bin/log::own_open`, `bin/log::own_connect`, `bin/log::folder_lock`, `bin/log::state_wait`).
- `team doctor` names a git older than 2.31 or one with no version it can read, and in `bwrap` mode checks a set `[egress] proxy` also with `network = none` (`teamlib/status.py::git_doctor`, `teamlib/status.py::bwrap_doctor`).
- `team flow <T> --answer` grants the extra fix round also after two reviews at once, and an `--answer` that grants nothing exits 1 with the reason (`teamlib/flowend.py::answer_grant`).
- Of a bot's other.bundle, only its branches and its detached HEAD that point to a commit are kept, as branches; a tag, any other ref and a branch to no commit are named, not kept (`teamlib/others.py::keep_others`, `teamlib/others.py::fetch_commit`).
- `team task title T TITLE` gives a task a new title through the records (`teamlib/taskclass.py::do_title`).
- `team flow <T> --sync` takes main into a flow's branch by a merge and moves its base, which `team attest make` takes only from the lead's `flow.sync` event (`teamlib/flowend.py::sync`, `teamlib/flowend.py::record_sync`, `teamlib/attest.py::flow_base`).
- The gate's list of host-executed configuration also names the project files of Amp, ratchet, Grok Build, Factory Droid, Kilo Code and Warp, and Antigravity's older `.agent/` (`teamlib/core.py::CONFIG_ROOTS`).
- Two `federate pack` runs to one peer take one lock, so they no longer send the same seq; `team import` of a migration file loads `bin/log` without `load_module`, which Python 3.15 removed (`bin/federate::pack_lock`, `teamlib/porting.py::cmd_import`).

## New in 0.2.5

Not in 0.2.4; `CHANGELOG.md` lists them under "[0.2.5] - 2026-12-21", with the known limits. There is no upgrade step. One config key is new and optional, `[runner.<runner>] version`: a team's own `config.ini` is kept, so it pins nothing until the team sets the key (`.agents/upgrade/0.2.5.md`).

- The version each run's runner CLI reports, as `cli_version` in the run's `run.json`, and in `team result`: in container and bwrap mode the run script asks the boxed CLI once with `--version`, in the box, before the agent CLI starts; a host run, a run skipped over its budget and one that never started record `unknown` (`teamlib/usage.py::cli_version_step`, `teamlib/usage.py::cli_version_kept`, `teamlib/usage.py::cli_version_line`, `teamlib/run.py::stage_run`, `teamlib/run.py::collect`).
- One version per runner CLI, `[runner.X] version`: the shipped config pins Claude Code and Codex (their install lines take `{version}`), a boxed run stops before the agent CLI starts when the CLI reports another version, unknown included, and `team doctor` compares the pin where the bots run; a host run is not checked (`teamlib/core.py::runner_pin`, `teamlib/core.py::install_line`, `teamlib/core.py::pin_matches`, `teamlib/usage.py::cli_version_step`, `teamlib/status.py::pin_doctor`, `teamlib/status.py::observed_version`).
- A runner command that starts Claude Code with `--bare` never gets the OAuth token, which bare mode does not read: without another stored key of its `auth` the run stops before anything is staged, and `team doctor` names it (`teamlib/keyroute.py::bare_claude`, `teamlib/keyroute.py::bare_secrets`, `teamlib/keyroute.py::bare_check`, `teamlib/keyroute.py::key_choice`).
- `team update-cli` is the checked update step of the runner CLIs: for each pinned runner whose install line takes an npm package at `{version}`, the release npm offers, the releases since the pin and the lines of their changelog to read, then the steps that take it; it changes nothing (`teamlib/upkeep.py::do_update_cli`, `teamlib/upkeep.py::runner_report`, `teamlib/upkeep.py::marked`).
- `team status` and `team context` list the claims gone quiet: every task in state working with no state change, run or flow step for 24 hours or more, with how to free one by hand; nothing frees itself (`teamlib/status.py::quiet_claims`, `teamlib/status.py::last_change`).
- The lead's dispatch skill has three more steps: shared usage, blind reviews and claims gone quiet. They are instructions to the lead; the brief `team flow` writes for a later review round is the first round's but for the head and the round (`skills/dispatch.md`, `teamlib/flow.py::flow_brief`).
- The verifier in one file, `verifier/wouf-verify.py`, for people without WOUF: Python 3.9 or newer, git and `ssh-keygen`, no other WOUF code. For an attestation of the DSSE form that `team attest make` stored, given the same `--key` and `--signers`, it ends with the same exit code and final line as `team attest verify`, and `tests/test_wouf_verify.py` compares the two; where it differs on purpose is listed in `docs/RECEIPTS.md` under "One file" (`verifier/wouf-verify.py::main`, `teamlib/verify.py::do_verify`).

## New in 0.2.6

Not in 0.2.5; `CHANGELOG.md` lists them under "[0.2.6] - 2026-12-24", with the known limits. There is one upgrade step, which a team does by hand: `.agents/bin/team connector restore` after the update (`.agents/upgrade/0.2.6.md`). In this section `tools/` means `.agents/tools/`, and `scripts/` is the repository's own folder, outside the pack.

- The files of a release, built from a commit and checked against a signers file: `wouf-X.Y.Z.tar.gz`, `wouf-verify.py`, `install.sh` and `SHA256SUMS`, which the owner signs with a key of their own in the namespace `wouf-release`; the script never signs. The pack carries `.agents/release_signers` (`scripts/release_pack.py::build_files`, `scripts/release_pack.py::check`, `scripts/release_pack.py::signed_by`).
- `team init` puts the pack into a folder with only Python: no agent CLI, no git, no network. It keeps every file that is already there, refuses a folder that has a team and removes what it wrote when it stops half way (`teamlib/init.py::do_init`, `teamlib/init.py::plan_for`, `teamlib/init.py::undo`).
- `team setup` asks the setup's five questions in the terminal, writes only those lines of `team/config.ini`, never takes a key and ends with `team doctor` (`teamlib/setup.py::do_setup`, `teamlib/setup.py::detect`, `teamlib/setup.py::defaults`).
- `team update` takes signed release files: it unpacks nothing until a key in the installed `.agents/release_signers` signed `SHA256SUMS` and the archive has the listed digests; a git source needs `--unsigned` (`teamlib/update.py::checked_release`, `teamlib/update.py::signed_by`, `teamlib/update.py::source_mode`).
- `install.sh` installs the one release written into it, after it checked the signature and the archive's digest; it shows the signer's fingerprint and asks, or takes `--yes`; the build writes the version and the key lines into the released copy (`scripts/release_pack.py::released_installer`).
- The egress proxy and the key proxy ship in the pack, and an empty `[egress] proxy` or `[egress] key_proxy` means the pack's file; `team doctor` says which file is used (`teamlib/core.py::PACK_PROXIES`, `teamlib/core.py::egress_proxy_name`, `teamlib/status.py::proxy_line`, `teamlib/bwrap.py::login_proxy`, `teamlib/bwrap.py::build_proxy`).
- `[egress] parent = host:port`, one upstream HTTP proxy for the egress proxy and the key proxy, with no direct dial when it fails (`teamlib/usage.py::egress_parent`, `teamlib/usage.py::egress_via`, `tools/egress_proxy.py::parse_parent`, `tools/key_proxy.py::parse_parent`).
- The example bots and connectors and the optional skills and tools live in `extras/`, outside the pack and every release archive; a connector is read in `team/connectors/<name>.md` alone, and `team connector restore` copies the ones a team bot names from the pack's old folder or an update backup (`teamlib/connectors.py::do_connector`, `teamlib/connectors.py::from_backups`, `teamlib/engine.py::connector`).
- `team attest verify --egress-policy FILE` and the verifier in one file check a record's bot runs against the list of destinations of whoever verifies; a run whose model key was at the key proxy names its route's host (`teamlib/verify.py::egress_policy`, `teamlib/verify.py::policy_of`, `verifier/wouf-verify.py::egress_policy`, `teamlib/evidence.py::egress_summary`).
- The public history gets one commit per landed change, each with the tree its attestation signed, after a leak scan of every tree in the range; the script never pushes, tags or signs (`scripts/export_public.py::leak_scan`, `scripts/export_public.py::write_commits`, `scripts/export_public.py::verify`).
- Two guide pages: Install, with three commands, the check by hand and what it proves, and a page for the public sector and regulated teams (`scripts/build_site_docs.py::PAGES`).

## New in 0.2.7

Not in 0.2.6; `CHANGELOG.md` lists them under "[0.2.7] - 2026-12-25", with the known limits. There is no upgrade step; three things are done by hand, each only where it applies (`.agents/upgrade/0.2.7.md`). In this section `tools/` means `.agents/tools/`, and `scripts/` is the repository's own folder, outside the pack.

- The egress proxy reads the ClientHello of each public `CONNECT name:443` tunnel before any byte goes on and closes the tunnel when its server name is another, missing or hidden by Encrypted Client Hello, or when it is no TLS; it compares the visible name only (`tools/egress_proxy.py::hello_verdict`, `tools/egress_proxy.py::hello_refusal`).
- `[egress] ech`, empty by default, names hosts whose ClientHello may carry Encrypted Client Hello when its visible server name is the `CONNECT` name (`teamlib/usage.py::egress_ech`, `tools/egress_proxy.py::ech_of`).
- A key route can end at a model gateway on the team's own network: with `[egress] keys = proxy`, `key_route host=ADDRESS:PORT` takes one pair that `[egress] private` names too, which goes to the key proxy alone, `[egress] key_ca` adds one CA for the gateway's certificate, and the record counts the route as one private connection. The switch is required: with the default `keys = bot` the route is not used, the model key stays in the bot and the egress proxy keeps the pair (`teamlib/keyroute.py::routed`, `teamlib/keyroute.py::route_pair`, `teamlib/keyroute.py::key_ca`, `teamlib/bwrap.py::egress_pairs`, `teamlib/evidence.py::private_pair`).
- `team doctor` names where each key route ends, and the run-start line of `[egress] private` names the pair of the run's private key route apart from the pairs the egress proxy lets through (`teamlib/status.py::route_end`, `teamlib/keyroute.py::private_said`).
- The key proxy counts the certificates of `[egress] key_ca` in the file's one PEM block, so a CA that the system's store already holds is accepted (`tools/key_proxy.py::one_ca`).
- A guide page, "Models behind your own door", with config blocks that `tests/test_guide_models.py` loads through WOUF's own checks; none was run against a real endpoint (`scripts/build_site_docs.py::PAGES`).
- `team` alone prints a start page with the few commands a person needs first, `team help` lists every one, and a mistyped command names the near ones (`teamlib/help.py::START_PAGE`, `teamlib/help.py::show`, `teamlib/help.py::no_command`).
- `team setup` adds the line `@AGENTS.md` to a `CLAUDE.md` that does not import it, or makes the file, where Claude Code is used; at a terminal it ends with the next steps in order, and both forms of the setup say where a `CLAUDE_CODE_OAUTH_TOKEN` comes from (`teamlib/setup.py::meet_claude`, `teamlib/init.py::claude_line`, `teamlib/setup.py::next_steps`, `teamlib/setup.py::KEY_FROM`).
- A runner's command may name the pack as `{pack}` and its log helper as `{log}`; the shipped `host_command` of `[runner.claude]` uses them to let a Claude Code bot in host mode read the pack and run `log add` (`teamlib/run.py::prepare_argv`).
- `team doctor` names a missing `npm` as one item, says that host mode refuses every run under `network = egress`, makes another CLI version than the pin a note in host mode, and in container mode before the team image is built says that `team image` comes first (`teamlib/status.py::missing_cli`, `teamlib/status.py::host_doctor`, `teamlib/status.py::version_item`, `teamlib/status.py::unasked_note`).
- After a run with commits, the line about binary files no longer names WOUF's own bundle once its commits are on the branch and nothing in it was masked (`teamlib/run.py::reported_binaries`, `teamlib/run.py::bundle_masked`).
- `scripts/release_pack.py check` on Windows ends with one `refused:` line that says where it runs (`scripts/release_pack.py::check`).

## In progress

- `team update` in real use (T-0107). The command, the upgrade path and the backups are in 0.1.0 (above). The release entries are 0.1.0 (`.agents/upgrade/0.1.0.md`), 0.2.0 (`.agents/upgrade/0.2.0.md`, from 0.1.0, no steps), 0.2.1 (`.agents/upgrade/0.2.1.md`, from 0.2.0, no steps), 0.2.2 (`.agents/upgrade/0.2.2.md`, from 0.2.1, no steps), 0.2.3 (`.agents/upgrade/0.2.3.md`, from 0.2.2, no steps), 0.2.4 (`.agents/upgrade/0.2.4.md`, from 0.2.3, one step that a team does by hand; no script), 0.2.5 (`.agents/upgrade/0.2.5.md`, from 0.2.4, no steps), 0.2.6 (`.agents/upgrade/0.2.6.md`, from 0.2.5, one step that a team does by hand; no script) and 0.2.7 (`.agents/upgrade/0.2.7.md`, from 0.2.6, no step; three things a team does by hand where they apply), so no upgrade step from one release to the next has run yet.

## After 0.2.7

Plans, not promises. Nothing here has a date.

- For the next version, as the owner decided on 2026-12-24: `team setup` and one guide page lead a newcomer to a first landing attestation of their own that verifies. Today `team setup` offers no team key, the shipped `config.ini` has no `[federation]` section, which `team attest make` needs for the team's name and key, and `team attest verify` needs a signers file written by hand (`teamlib/setup.py::do_setup`, `teamlib/attest.py::key_of`, `teamlib/verify.py::setup`).
- Waves 4 to 6 of the key proxy in `docs/plans/KEY-PROXY.md`, waiting for the owner's decision: step 10, the trial
  on bwrap, which comes next; step 11, the key proxy in container mode; step 12, the trial on Podman and Docker.
  Whether the key proxy becomes the default under `egress` is decided after step 12.
- Verified runner commands for each agent CLI version, and a local-model runner that works out of the box. Today the extras have a helper that checks a local OpenAI-compatible server and prints a runner section (`extras/tools/local-runner/`).
- A sandbox without a container engine on macOS (Seatbelt), as `mode = bwrap` is on Linux.
- Connector wiring for Codex CLI (its MCP settings live in its own config file).
- Moving the remaining useful parts of earlier skills and guardrails projects here, then archiving them.
- One source for tiers: today a run takes the tier from the command, then the bot's declaration, then `[tiers]` in `config.ini` (`teamlib/run.py::prepare_model`).
- Raw Ed25519 signatures beside the SSH signature, so that generic DSSE tools such as cosign can check an attestation (a spike first); later, not part of the next version.
- An attestation body whose `runs[]` holds every finished run of the task, so that `independence` speaks of all of them.
- Hardware-backed keys (`sk-ssh-ed25519@openssh.com`) for a person's countersignature; later, not part of the next version.
- Tool results kept outside the record and bound into the attestation by their digest; later, not part of the next version.
