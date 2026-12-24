# Sources

Every factual claim in this guide and in the changelog, grouped by document and heading. Each entry names the repository source and the test that asserts it, as a file and a stable symbol in it, `file::symbol`, not a line number. The symbol is a function, class, method or constant in Python (`Class.method` for a test), the heading in Markdown (`README.md::Limits`), the section and key in `config.ini` (`[environment] network`; for a key documented only in a comment, the section and key the comment names, such as `[egress] allow`), a function in a shell script and a job in a workflow file. A key of `[runner.claude]` stands for the key every `[runner.<name>]` section has, as the comment above `[runner.claude]` describes; `[class.standard]` is the example in the task-class comment of `[flow]`. Every cited symbol was checked to exist, and to back its claim, in the tree of the commit that adds this file. "Test not found" means the claim is a rule or an instruction to the models: it is described, not enforced by code. "Skipped without an engine" or "skipped without bubblewrap" means the test runs only where Docker, Podman or a working bubblewrap is available, and proves nothing on a computer without them.

## How to read the evidence

- Implemented behaviour: source and test.
- Rules and roles: the rule or role file, and "test not found" unless a test pins its text; a pinned text is still an instruction, not a guarantee.
- Plans: labelled as plans, with the source that says so.

## Overview

### What WOUF is

- Verifiable, contained agent work: an agent team in a folder, set up with the AI tool you already use: `README.md::WOUF`. Tests: `tests/test_demo.py::DemoTest.test_receipt_step_makes_and_verifies_a_receipt_and_refuses_a_tampered_copy` (the demo signs and verifies a landing attestation and refuses a changed copy), `tests/test_engine_calls.py::EngineArgvTest.test_every_container_uses_only_allow_listed_flags_and_volume_name_mounts` (a bot container mounts only named volumes). Lead, worker, reviewer, decider: `README.md::WOUF`. Test not found (description).
- Plain instructions plus helper scripts; used with the agent CLI you already have: `README.md::WOUF`, `README.md::Install`; helpers are standard-library Python: `INSTALL.md::3. Check the requirements`, `AGENTS.md::Layout`. Test: `tests/test_pack.py::OpenSourceFilesTest.test_helpers_are_executable` (helpers are executable Python scripts).
- WOUF is only the example name: `README.md::WOUF`, `.agents/team/config.ini::[team] name`. Test: `tests/test_team_cli.py::RunPlanTest.test_renamed_team` (a renamed team, "Atlas Worker").

### A plain folder

- Rules, roles, skills, team layer and helpers and their places: `README.md::Make it yours`, `AGENTS.md::Layout`. Tests: `tests/test_pack.py::PackStructureTest.test_every_skill_has_the_required_sections`, `tests/test_pack.py::PackStructureTest.test_the_lead_role_names_every_skill`, `tests/test_pack.py::PackStructureTest.test_files_named_in_the_pack_exist`.
- Board, decisions, schedule and knowledge are files: `README.md::How it works`, `.agents/rules.md::7. State lives in the event log; the store is its cache, board and decisions are its readable export`. Test: `tests/test_pack.py::LeanPackTest.test_rules_section_7_is_the_owners_sentence` (rule text only).
- An update replaces the pack and keeps `.agents/team/`: `README.md::Make it yours`, `INSTALL.md::Update`. Test: `tests/test_install_smoke.py::InstallSmokeHostTest.test_d10_update_removes_retired_files_and_preserves_nested_content` (the Update block of `INSTALL.md` run on a folder: retired pack files removed and the team's `config.ini` unchanged); needs git and bash, `tests/test_install_smoke.py::InstallSmokeHostTest.setUpClass`.

### A team that works by a method

- One lead that does not do the work; brief; fresh review; decide; human yes for irreversible steps: `.agents/rules.md::1. Roles stay separate`, `.agents/rules.md::3. Reversible is free, irreversible asks`, `.agents/roles/lead.md::Role: Lead (WOUF)`. Test: `tests/test_pack.py::LeanPackTest.test_the_hard_limits_are_unchanged` pins the text of rules 3 and 8; enforcement test not found (instructions).

### Where the safety comes from

- Rules are instructions; Docker, Podman and bubblewrap stage inputs and a repository copy into a separate workspace; host mode has no sandbox and can access the host with the user's permissions: `README.md::Limits`, `.agents/bin/teamlib/engine.py::inbound`, `.agents/bin/teamlib/bwrap.py::stage`, `.agents/bin/teamlib/run.py::stage_run`, `.agents/bin/teamlib/run.py::attach`. Tests: `tests/test_engine_calls.py::EngineCallsTest.test_one_tar_brings_the_inputs_and_the_pack_and_the_bundle_travels_once`, `tests/test_bwrap_isolation.py::BoxArgvTest.test_exactly_the_mount_table_is_bound_and_nothing_else`, `tests/test_team_cli.py::RunPlanTest.test_host_mode_uses_the_safe_command`. Plain files back: `.agents/bin/teamlib/core.py::copy_regular`; tests: see Safety, Bot output is data.

### Try it without a model

- `team demo` is offline with a fake agent and shows the gate and the exact-head approval: `README.md::WOUF`, `.agents/bin/teamlib/demo.py::exercise`. Test: `tests/test_demo.py::DemoTest.test_cli_json_repeat_cleanup_and_text` (zero model calls, gate refuses outside Paths, stale approval refused, folder unchanged, under ten seconds). The "no network calls" wording is asserted as output text, not measured. Part 4, the signed attestation verified, refused as a changed copy, verified by tree in a repository with a history of its own and refused there against a tree one byte apart: `.agents/bin/teamlib/demo.py::signed_and_verified`, `.agents/bin/teamlib/demo.py::by_tree`. Tests: `tests/test_demo.py::DemoTest.test_receipt_step_makes_and_verifies_a_receipt_and_refuses_a_tampered_copy`, `tests/test_demo.py::DemoTest.test_a_tree_helper_that_gives_the_landed_tree_for_other_tree_fails_the_demo`.

### Status

- Version 0.2.6, dated 2026-12-24, is the latest release, guide describes `main`: `CHANGELOG.md::[0.2.6] - 2026-12-24`, `.agents/VERSION`. Publishing a release needs owner approval: `AGENTS.md::Guardrails`. Test not found.

## Method

### One lead

- The lead talks to the human, briefs, dispatches, relays and reports, never does the work: `.agents/roles/lead.md::Role: Lead (WOUF)`, `.agents/rules.md::1. Roles stay separate`, `README.md::How it works`. Test not found (role).
- Bots talk to the lead only; questions collected and asked once: `.agents/rules.md::1. Roles stay separate`, `README.md::How it works`. Test: `tests/test_live_state.py::RunEventsTest.test_a_bot_question_is_asked_by_the_bot_and_reaches_the_board_and_context` (a worker's question reaches the lead's context framed as data from the bot); that bots never address the human is test not found (rule).

### Roles

- Five roles in `.agents/roles/`: `README.md::Make it yours`; `.agents/roles/worker.md::Role: Worker`, `.agents/roles/review.md::Role: Review`, `.agents/roles/decide.md::Role: Decide`. Test: `tests/test_pack.py::PackStructureTest.test_files_named_in_the_pack_exist` (files named in the pack exist).
- Nobody grades their own work: `.agents/rules.md::1. Roles stay separate`, `.agents/roles/review.md::You ask WOUF (and stop)`. Test not found (rule).
- Scout, bugfixer and planner serve flows; planner drafts a plan for the lead: `.agents/skills/dispatch.md::Sequence of work`, `README.md::Use it`. Test: `tests/test_flow_parts.py::FlowNextTest.test_start_with_or_without_scout`, `tests/test_flow_parts.py::FlowNextTest.test_changes_go_to_the_worker_and_bugs_to_the_bugfixer`.
- Example bots research, writer, tester, ops: `README.md::Use it`, `extras/bots/writer.md::id: writer`. Test: `tests/test_extras.py::ExtrasLayoutTest.test_the_extras_hold_bots_connectors_skills_and_tools`.

### The brief

- Brief fields and `team brief new` with the next free id: `.agents/skills/brief.md::Sequence of work`. Test: `tests/test_help.py::BriefNewTest.test_the_skeleton_takes_the_next_free_id_from_the_store`.
- `Class:` picks bot, tier and reviews; `mechanical` light with one review, `security` strong with two: `.agents/bin/teamlib/flow.py::CLASS_DEFAULTS`, `.agents/team/config.ini::[class.standard]`. Test: `tests/test_flow_parts.py::ClassTest.test_class_defaults_keep_their_tiers`.
- Pre-gate without a model: a file outside Paths turns it red; a failing gate command turns it red; a red gate goes back once, a second blocks: `.agents/bin/teamlib/gate.py::cmd_gate`, `README.md::How it works`. Tests: `tests/test_flow_parts.py::ScopeTest.test_globs`, `tests/test_team_cli_gate.py::GateTest.test_red_when_the_command_fails`, `tests/test_flow_parts.py::FlowNextTest.test_a_red_gate_goes_back_once_on_strong`.
- The gate command gets no keys in every mode: `.agents/bin/teamlib/gate.py::gate_host` (host: a scratch clone with an environment of its own, no sandbox). It runs in a sandbox only in container mode (`.agents/bin/teamlib/gate.py::gate_execute`, `--network` from `gate_network`, default `none`) and `bwrap` mode (`.agents/bin/teamlib/gate.py::gate_execute`, `.agents/bin/teamlib/bwrap.py::gate_run`); host mode takes the `gate_host` branch in `.agents/bin/teamlib/gate.py::gate_execute`, as the docstring of `.agents/bin/teamlib/gate.py::cmd_gate` says. The comment on `.agents/team/config.ini::[flow] gate` says "in a sandbox" without naming the mode; the guide follows the code. Tests: `tests/test_team_cli_gate.py::GateTest.test_green_on_the_branch_head_without_keys` (host mode, no key reaches the gate), `tests/test_gate_cache.py::GateCacheTest.test_engine_budget_and_mount_policy` (container argv, stand-in engine), `tests/test_bwrap_gate.py::BwrapGateTest.test_no_key_host_environment_or_network` (bwrap: no key, no host environment, only loopback; skipped without bubblewrap, the `skipUnless` on `tests/test_bwrap_gate.py::BwrapGateTest`), `tests/test_bwrap_gate.py::GateSetup.test_bridge_is_refused` (bwrap refuses `gate_network = bridge`). No test asserts that the host-mode gate is unfenced; that follows from the code.

### Fresh review

- Review in a fresh context and own sandbox, against the brief not the summary: `.agents/roles/review.md::Role: Review`, `.agents/roles/review.md::You check`, `.agents/rules.md::1. Roles stay separate`. Test not found for the fresh context (role instruction); that `team flow` runs a separate review step: `tests/test_flow_parts.py::FlowNextTest.test_the_happy_path`.
- The intended rule: an approval names the exact commit it checked, and a new commit needs a new review: `.agents/roles/review.md::Return block`, `.agents/rules.md::8. Quality` (instructions; test not found for the role text).
- What `team flow` implements: the named commit must be 7 to 40 hexadecimal characters and the head's id must start with it, so a matching prefix of at least 7 characters counts as an approval of the head; another commit, a prefix of fewer than 7 characters or no commit is `stale`, no approval: `.agents/bin/teamlib/flow.py::review_verdict`. Tests: `tests/test_flow_parts.py::ReviewVerdictTest.test_approve_on_the_head` (a 12-character prefix of the head is accepted), `tests/test_flow_parts.py::ReviewVerdictTest.test_approve_on_another_commit_is_no_approve` (another commit is stale), `tests/test_flow_parts.py::ReviewVerdictTest.test_a_short_or_missing_commit_is_no_approve` (5 characters and a missing commit are stale), `tests/test_flow_parts.py::FlowParallelNextTest.test_both_must_approve_the_same_head`. The guide describes the accepted prefix rather than saying a shortened commit is refused.

### Decide

- Decide bot picks one option with risk and next step: `.agents/roles/decide.md::Role: Decide`, `.agents/roles/decide.md::How you decide`. Test not found (role).
- `autonomy` ask by default, auto decides reversible things and reports: `.agents/team/config.ini::[team] autonomy`, `.agents/rules.md::3. Reversible is free, irreversible asks`. Test: `tests/test_pack.py::LeanPackTest.test_the_hard_limits_are_unchanged` (text pinned); behaviour test not found (instruction). A decide bot's decision is not the lead's yes for an egress host: `tests/test_egress_run.py::AllowlistTest.test_a_decide_bots_decision_or_a_pending_one_is_not_the_leads_yes`.
- Always the human's yes: send, publish, deploy, purchase, delete or overwrite outside a sandbox, merge, new access, money: `.agents/rules.md::3. Reversible is free, irreversible asks`. Test: `tests/test_pack.py::LeanPackTest.test_the_hard_limits_are_unchanged` (text pinned); enforcement test not found (rule).

### Speak up

- Bots under `Flags`, the lead to the human: `.agents/rules.md::4. Speak up`. Test not found (rule).

### A whole task on its own

- `team flow` stages and endings, up to two rework rounds: `README.md::How it works`, `.agents/skills/dispatch.md::Sequence of work`. Tests: `tests/test_flow_parts.py::FlowNextTest.test_the_happy_path`, `tests/test_flow_parts.py::FlowNextTest.test_two_rounds_without_approve_block`, `tests/test_team_cli_gate.py::FlowTest.test_ready_after_one_approve`.
- Usage limit: wait, or one switch to a configured fallback: `.agents/team/config.ini::[flow] fallback.<runner>`. Tests: `tests/test_flow_parts.py::FlowNextTest.test_a_limit_switches_to_the_fallback_runner_once`, `tests/test_flow_parts.py::FlowNextTest.test_a_limit_without_fallback_waits_and_then_runs_again`.
- Four phases INIT, CONCEPT, REALIZE, VERIFY; leaving a phase needs a yes: `.agents/skills/brief.md::Sequence of work`. Tests: `tests/test_pack.py::LeanPackTest.test_brief_and_dispatch_describe_the_four_phases` (text), `tests/test_goal.py::ClassifierTest.test_twenty_fixture_goals_at_least_eighteen_match` (classifier), `tests/test_project_phases.py::ProjectTest.test_brief_from_a_plain_goal`.

## Safety

### How `.agents/` is built

- Pack, team layer, helpers, examples off by default: `README.md::Make it yours`, `AGENTS.md::Layout`. Test: `tests/test_pack.py::PackStructureTest.test_files_named_in_the_pack_exist`.
- A connector reaches only the bot that lists it: `README.md::Use it`. Test: `tests/test_team_cli.py::RunPlanTest.test_connectors_are_wired_only_for_bots_that_list_them`; real container check `tests/test_team_cli_export.py::ContainerRunTest.test_4_connectors_reach_only_the_bot_that_lists_them`, skipped without an engine.
- Setup changes only your folder, apart from your own secret store and software you agree to install: `INSTALL.md::Install: set up the agent team in this folder`. Tests: `tests/test_install_smoke.py::InstallSmokeHostTest.test_d06_secret_store_and_approved_install_exceptions_disclosed` (the two exceptions are named in `INSTALL.md` and the setup skill; text only), `tests/test_install_smoke.py::InstallSmokeContainerTest.test_install_in_fresh_containers` (install in fresh containers, skipped without an engine). No test checks the human's home folder after setup; test not found for that.

### Sandbox modes

- `mode` values and `undeclared` start: `.agents/team/config.ini::[environment] mode`. Test: `tests/test_bwrap_run.py::BwrapPlanTest.test_the_plan_is_a_boxed_one` (bwrap plan), `tests/test_team_cli.py::RunPlanTest.test_host_mode_uses_the_safe_command` (host plan).
- Docker, Podman and bubblewrap stage inputs and a repository copy into a separate workspace; host mode runs without a sandbox under the user's permissions: `.agents/bin/teamlib/engine.py::inbound`, `.agents/bin/teamlib/bwrap.py::stage`, `.agents/bin/teamlib/run.py::stage_run`, `.agents/bin/teamlib/run.py::attach`. Tests: `tests/test_engine_calls.py::EngineCallsTest.test_one_tar_brings_the_inputs_and_the_pack_and_the_bundle_travels_once`, `tests/test_bwrap_isolation.py::BoxArgvTest.test_exactly_the_mount_table_is_bound_and_nothing_else`, `tests/test_team_cli.py::RunPlanTest.test_host_mode_uses_the_safe_command`.
- Container: own storage as the only volume, original project and home folders not mounted as such, CPU and memory limits: `.agents/bin/teamlib/engine.py::box_command`, `.agents/team/config.ini::[environment] mode`. Tests: `tests/test_engine_calls.py::EngineCallsTest.test_one_tar_brings_the_inputs_and_the_pack_and_the_bundle_travels_once` (one tar brings the inputs in), `tests/test_team_cli_export.py::ContainerRunTest.test_1_run_in_the_sandbox`, `tests/test_team_cli_export.py::ContainerRunTest.test_2_nothing_runs_while_idle_and_storage_persists` (no container while idle, storage persists), both skipped without an engine.
- Container hardening: `--cap-drop ALL`, `no-new-privileges`, `--pids-limit 1024`: `.agents/bin/teamlib/core.py::HARDEN`. Test: `tests/test_team_cli_export.py::ContainerRunTest.test_8_the_container_has_no_capabilities_and_no_way_to_gain_them`, skipped without an engine.
- Time limit stops a bot: `.agents/team/config.ini::[environment] timeout_minutes`. Test: `tests/test_team_cli_export.py::ContainerRunTest.test_6_the_time_limit_keeps_what_was_done`, skipped without an engine.
- Docker or Podman, locally or through an SSH alias: `.agents/team/config.ini::[environment] engine`, `.agents/team/config.ini::[environment] docker_host`. Test: `tests/test_engine_calls.py::EngineCallsTest.test_a_warm_container_run_takes_at_most_three_round_trips`.
- Bubblewrap: own namespaces, no capabilities, cleared environment: `.agents/bin/teamlib/bwrap.py::FLAGS`. Test: `tests/test_bwrap_isolation.py::BoxArgvTest.test_the_sandbox_always_unshares_everything_and_never_shares_the_network` (the unshare, cleared-environment and session flags in the argv, no `--share-net`), runs everywhere; no capabilities in a real sandbox: `tests/test_bwrap_isolation.py::BwrapIsolationTest.test_the_bot_has_no_capabilities_and_cannot_gain_any`, skipped without bubblewrap.
- Bubblewrap mounts: the run's own paths (storage, inputs, outbox, team prefix, its own `passwd` and `group`), plus, read-only, the host program folders `/usr`, `/bin`, `/sbin`, `/lib`, `/lib32`, `/lib64`, `/libx32` and the `/etc` entries `ssl`, `ca-certificates`, `pki`, `alternatives`, `ld.so.*`, `localtime`, `nsswitch.conf`, `hosts`, where they exist; private `/tmp`, `/dev` and `/proc`: `.agents/bin/teamlib/bwrap.py::HOST_DIRS`, `.agents/bin/teamlib/bwrap.py::HOST_ETC`, `.agents/bin/teamlib/bwrap.py::BINDS`, `.agents/bin/teamlib/bwrap.py::PRIVATE`, `.agents/bin/teamlib/bwrap.py::host_mounts`, `.agents/bin/teamlib/bwrap.py::box_argv`. Test: `tests/test_bwrap_isolation.py::BoxArgvTest.test_exactly_the_mount_table_is_bound_and_nothing_else` (the argv's mount table equals the host mounts of `tests/test_bwrap_isolation.py::HOST_DIRS` and `tests/test_bwrap_isolation.py::HOST_ETC` plus the run's own and private mounts), runs everywhere.
- No home, project or runtime folder is a mount source: only the fixed host list and the run's own `BINDS` are mounted, and an unknown bind is refused (`.agents/bin/teamlib/bwrap.py::BINDS`, `.agents/bin/teamlib/bwrap.py::run_mounts`). Tests that run everywhere: `tests/test_bwrap_isolation.py::BoxArgvTest.test_no_home_project_or_runtime_folder_is_ever_a_source` (no source under `/home`, `/root`, `/run/user`, `/var`, the home folder or the working folder), `tests/test_bwrap_isolation.py::BoxArgvTest.test_bridge_and_unknown_networks_and_binds_are_refused` (a `home` bind is refused).
- The start message says "only its own folders" (`.agents/bin/teamlib/bwrap.py::WEAKER`, said once per run in `.agents/bin/teamlib/bwrap.py::stage`), which leaves out the read-only host mounts above; the guide follows the mount table. Test: `tests/test_bwrap_run.py::BwrapRunTest.test_a_run_returns_its_result_and_commits` (the message appears once in a real run), skipped without bubblewrap (`tests/test_bwrap_run.py::BwrapRunTest`). Real sandbox tests of the mounts, also skipped without bubblewrap: `tests/test_bwrap_isolation.py::BwrapIsolationTest.test_a_project_folder_and_home_with_ssh_key_cannot_be_found_or_read`, `tests/test_bwrap_isolation.py::BwrapIsolationTest.test_a_host_environment_variable_does_not_reach_the_sandbox`, `tests/test_bwrap_isolation.py::BwrapIsolationTest.test_the_bot_has_no_capabilities_and_cannot_gain_any`, `tests/test_bwrap_isolation.py::BwrapIsolationTest.test_no_network_but_own_loopback_and_no_host_socket_is_reachable`, `tests/test_bwrap_isolation.py::BwrapIsolationTest.test_only_bot_storage_is_writable_and_nothing_else_of_the_host_changes`.
- Team prefix stands in for the image: `.agents/bin/teamlib/bwrap.py::module docstring`, `.agents/team/config.ini::[environment] mode`. Test: `tests/test_bwrap_prefix.py::PrefixRecipeTest.test_a_bot_sandbox_gets_the_prefix_read_only_and_first_on_path`.
- Bubblewrap is weaker: no system call filter, said at every start: `.agents/bin/teamlib/bwrap.py::WEAKER`, `.agents/bin/teamlib/bwrap.py::stage`. Test: `tests/test_bwrap_run.py::BwrapRunTest.test_a_run_returns_its_result_and_commits`, skipped without bubblewrap. Root installs skipped: `INSTALL.md::3. Check the requirements`, `.agents/team/config.ini::[environment] mode`. Test: `tests/test_bwrap_prefix.py::PrefixRecipeTest.test_setup_is_skipped_and_the_lines_come_from_runner_and_provision` (setup that needs root is skipped).
- CPU, memory and process limits in `bwrap` mode only where a systemd user scope works: `scope_usable` starts a trial scope (`.agents/bin/teamlib/bwrap.py::scope_usable`); `limit_argv` then wraps the sandbox in `systemd-run --user --scope` with `MemoryMax` from `[environment] memory`, `CPUQuota` from `cpus` and `TasksMax=1024`, and otherwise says "no CPU, memory or process limit on this computer" and runs without them (`.agents/bin/teamlib/bwrap.py::limit_argv`); a bot run applies it in `.agents/bin/teamlib/bwrap.py::launch`, the gate in `.agents/bin/teamlib/bwrap.py::gate_check` (the limits) and `.agents/bin/teamlib/bwrap.py::gate_run`; `team doctor` checks the scope in `.agents/bin/teamlib/status.py::bwrap_doctor`; described in `.agents/team/config.ini::[environment] mode`, `INSTALL.md::3. Check the requirements`, `docs/DESIGN.md::2. Two places, one boundary`. Tests, all with a stand-in `systemd-run` and running everywhere: `tests/test_bwrap_doctor.py::BwrapDoctorTest.test_scope_limits_and_fallback` (the scope with the limits; with no usable scope, the command unchanged and the warning), `tests/test_bwrap_doctor.py::BwrapDoctorTest.test_bot_and_gate_use_scopes_with_configured_limits` (a bot run and the gate use the configured limits), `tests/test_bwrap_doctor.py::BwrapDoctorTest.test_doctor_reports_bwrap_requirements` (doctor names systemd). They check the command line; that systemd enforces the limits: test not found.
- Host mode: no sandbox, runs in `.agents/team/env/<id>/` with the CLI's safe defaults: `.agents/team/config.ini::[environment] mode`, `.agents/team/config.ini::[runner.claude] host_command`, `.agents/bin/teamlib/engine.py::bot_command`, `README.md::Where the bots run`. Tests: `tests/test_team_cli.py::RunPlanTest.test_host_mode_uses_the_safe_command`, `tests/test_team_cli.py::RunPlanTest.test_the_shipped_claude_runner_keeps_its_permission_checks`.

### Network and egress

- `bridge` default, open, reaches local network and metadata service: `.agents/team/config.ini::[environment] network`, `README.md::Limits`. Test not found for the shipped default value (test fixtures write their own config).
- `none` for local models in the container: `.agents/team/config.ini::[environment] network`. Container mode passes it to the engine as `--network`: `.agents/bin/teamlib/engine.py::box_command`. Test: `tests/test_egress_run.py::BridgeTest.test_none` (the spec's network is `none`, stand-in engine). bwrap: no network with `none`: `--unshare-all` without `--share-net`, `.agents/bin/teamlib/bwrap.py::FLAGS`, `.agents/bin/teamlib/bwrap.py::box_argv`. Test: `tests/test_bwrap_isolation.py::BwrapIsolationTest.test_no_network_but_own_loopback_and_no_host_socket_is_reachable`, skipped without bubblewrap (`tests/test_bwrap_isolation.py::BwrapIsolationTest`).
- `host` mode does not apply `network`, `none` included: the host run starts the CLI as a plain process with this computer's environment and network (`.agents/bin/teamlib/run.py::attach`, its branch for a mode that is neither `container` nor `bwrap`: `sh -c` with `os.environ`, no sandbox and no network option); the only host-mode network check refuses `egress` (`.agents/bin/teamlib/flow.py::prepare_egress`). Test for `egress`: `tests/test_egress_run.py::RefusalTest.test_host_mode_refuses_egress`. Test not found for `none` in host mode; the claim follows from the code, which has no network fence on the host path.
- `egress` in container mode: internal network for the bot, proxy on both networks: `.agents/team/config.ini::[egress]`. Test: `tests/test_egress_run.py::TopologyTest.test_two_networks_the_proxy_on_both_and_the_bot_on_the_internal_one_only`, checked against the commands sent to a stand-in engine, not a live network.
- `egress` in bwrap mode: the bot's sandbox never gets `--share-net` (`.agents/bin/teamlib/bwrap.py::FLAGS`, `.agents/bin/teamlib/bwrap.py::box_argv`); the proxy runs in a sandbox of its own with `--share-net` and listens on a Unix socket in the control folder (`.agents/bin/teamlib/bwrap.py::proxy_argv`); a relay inside the bot takes `127.0.0.1:3128` to that socket (`.agents/bin/teamlib/bwrap.py::RELAY`, started by `.agents/bin/teamlib/bwrap.py::egress_launch`). Tests: `tests/test_bwrap_egress.py::HandOffTest.test_the_bot_gets_the_relay_on_its_loopback_and_loopback_only_around_it` (the bot's proxy is the relay on its loopback; runs everywhere), `tests/test_bwrap_egress.py::BwrapEgressTest.test_the_bot_reaches_its_list_through_the_proxy_and_nothing_else` (a real run: the listed host through the proxy, unlisted hosts refused, direct addresses, the host's loopback and DNS fail), skipped without bubblewrap (`tests/test_bwrap_egress.py::BwrapEgressTest`, as `tests/test_bwrap_egress.py::module docstring` says).
- Base list plus the run's own CLI hosts; brief hosts need the lead's recorded yes: `.agents/team/config.ini::[egress] allow`. Tests: `tests/test_egress_run.py::RunnerNeedsTest.test_a_claude_run_and_a_codex_run_on_one_config_each_get_their_own_hosts`, `tests/test_egress_run.py::AllowlistTest.test_a_host_outside_the_base_list_without_a_lead_decision_refuses_the_run`, `tests/test_egress_run.py::AllowlistTest.test_a_recorded_lead_decision_lets_the_host_through_for_that_task_only`.
- Loopback goes around the proxy, directly, and only loopback; fixed in code, not widened by the config or a brief: `.agents/bin/teamlib/engine.py::EGRESS_ENV` (`NO_PROXY` is `localhost,127.0.0.1,::1`), `.agents/bin/teamlib/bwrap.py::BOT_PROXY` (bwrap mode takes the same variables, with the relay as the proxy). Tests: `tests/test_egress_run.py::LoopbackTest.test_the_bot_gets_no_proxy_for_its_loopback_only_next_to_the_four_proxy_variables`, `tests/test_egress_run.py::LoopbackTest.test_the_loopback_exception_is_fixed_in_code_and_does_not_widen` (config and brief cannot widen it), `tests/test_egress_run.py::LoopbackTest.test_urllib_reaches_loopback_directly_and_an_outside_host_through_the_proxy` (loopback reached directly, outside hosts through the proxy; a local stand-in proxy, not a live container), `tests/test_bwrap_egress.py::HandOffTest.test_the_bot_gets_the_relay_on_its_loopback_and_loopback_only_around_it` (bwrap uses the same list; runs everywhere). It is the bot's own loopback, not the host's: `tests/test_bwrap_egress.py::BwrapEgressTest.test_the_bot_reaches_its_list_through_the_proxy_and_nothing_else` (a service on the host's loopback is not reached, loopback inside the sandbox is), skipped without bubblewrap (`tests/test_bwrap_egress.py::BwrapEgressTest`). For container mode, test not found against a live container; it follows from the bot's own network namespace on the internal network.
- The proxy refuses private, loopback and link-local addresses: `.agents/tools/egress_proxy.py::_refusal`. Test: `tests/test_egress_proxy.py::ConnectTest.test_names_that_resolve_to_refused_addresses`.
- Old Docker and Podman refused: `.agents/bin/teamlib/engine.py::AARDVARK_MIN`, `.agents/bin/teamlib/engine.py::egress_engine_check`, `.agents/team/config.ini::[egress]`. Tests: `tests/test_egress_run.py::RefusalTest.test_an_old_aardvark_dns_or_cni_is_refused`, `tests/test_egress_run.py::DockerTest.test_a_docker_without_the_cve_2024_29018_fix_is_refused`.
- bwrap refuses `bridge`: `.agents/bin/teamlib/bwrap.py::box_argv` (the sandbox's argv), `.agents/bin/teamlib/bwrap.py::check` (before a run is staged), with the reason in `.agents/bin/teamlib/bwrap.py::BRIDGE`. Tests: `tests/test_bwrap_isolation.py::BoxArgvTest.test_bridge_and_unknown_networks_and_binds_are_refused`, `tests/test_bwrap_run.py::BwrapPlanTest.test_bridge_is_refused_before_anything_is_staged`, `tests/test_bwrap_egress.py::HandOffTest.test_bridge_stays_refused_and_egress_is_not`, all running everywhere. Host refuses `egress`: `.agents/bin/teamlib/flow.py::prepare_egress`. Test: `tests/test_egress_run.py::RefusalTest.test_host_mode_refuses_egress`.

### Keys

- Keys out of repository, chat and bot storage; typed in your own terminal; no command prints a value: `.agents/bin/secret::module docstring`, `.agents/rules.md::5. Secrets`, `README.md::Limits`. Tests: `tests/test_secret.py::SecretTest.test_set_refuses_without_a_terminal`, `tests/test_secret.py::SecretTest.test_there_is_no_get`.
- Keychain or Secret Service, else an owner-only file store refused inside a git repository: `.agents/bin/secret::module docstring`. Tests: `tests/test_secret.py::SecretTest.test_set_then_run_injects_and_masks` (modes 0600 and 0700), `tests/test_secret.py::SecretTest.test_refuses_a_store_inside_a_git_repository`.
- A key for one run on standard input, never in an argument or environment of the container command: `.agents/team/config.ini::[runner.claude] auth`, `docs/DESIGN.md::6. Keys are typed once and never stored with the bots`. Test: `tests/test_engine_calls.py::EngineCallsTest.test_keys_reach_the_bot_only_as_lines_on_its_stdin`; bwrap: `tests/test_bwrap_isolation.py::BwrapIsolationTest.test_a_key_on_stdin_reaches_the_script_and_no_command_line`, skipped without bubblewrap.
- A key route to a model gateway on your own network, the pair written twice in the config, given to the key proxy alone; the gateway's token only on the key proxy's standard input: `.agents/bin/teamlib/keyroute.py::route_host`, `.agents/bin/teamlib/keyroute.py::route_pair`, `.agents/bin/teamlib/bwrap.py::egress_pairs`, `.agents/bin/teamlib/bwrap.py::key_args`, `.agents/team/config.ini::[runner.claude] key_route`. Tests: `tests/test_key_route_private.py::RouteRuleTest.test_a_route_takes_one_pair_that_egress_private_names_too`, `tests/test_key_route_private.py::RouteRuleTest.test_any_other_private_name_or_address_is_refused_with_the_reason_and_the_line_to_add`, `tests/test_key_route_private.py::StartArgumentsTest.test_team_passes_the_pair_to_the_key_proxy_alone`, `tests/test_key_proxy_leaks.py::PrivateRouteLeakTest.test_one_marker_key_has_no_sink_outside_the_key_proxy`, skipped without bubblewrap.
- The key proxy dials a literal pair as it is and a host alias only where it resolves to private addresses, over TLS checked against the route's host, with one more CA from `[egress] key_ca`, and directly also with `[egress] parent`: `.agents/tools/key_proxy.py::KeyProxy._dial`, `.agents/tools/key_proxy.py::tls_context`, `.agents/bin/teamlib/keyroute.py::key_ca`. Tests: `tests/test_key_route_private.py::PrivatePairDialTest.test_an_alias_is_dialled_only_where_it_resolves_to_private_addresses`, `tests/test_key_route_private.py::PrivatePairDialTest.test_the_certificate_is_checked_against_the_routes_host`, `tests/test_key_route_private.py::KeyCaTest.test_key_ca_reaches_the_key_proxy_as_its_one_added_ca`, `tests/test_key_route_private.py::PrivatePairDialTest.test_a_parent_never_carries_the_pair`. A real gateway on a team's network: test not found (a local TLS stand-in).
- Keys in what a bot hands back are masked: `.agents/bin/teamlib/core.py::mask_secrets`. Tests: `tests/test_engine_calls.py::EngineCallsTest.test_results_are_masked_straight_into_out_and_receipt_values_never_reach_the_host_index`, `tests/test_team_cli.py::WayBackTest.test_a_key_split_over_output_lines_is_masked_whole`, `tests/test_secret_sinks.py::HandlerAndBinaryTest.test_binary_files_are_listed_and_only_their_secrets_are_masked`.

### Bot output is data

- Output framed as data from the bot, not instructions; the lead's role says so: `.agents/bin/teamlib/run.py::report` (a run's output), `.agents/bin/teamlib/status.py::FROM_BOT` (receipts and questions in the lead's context), `.agents/roles/lead.md::Never`, `README.md::Limits`. Tests: `tests/test_team.py::FirstRunDocsTest.test_bot_output_is_data_for_the_lead` (role text), `tests/test_live_state.py::RunEventsTest.test_a_bot_question_is_asked_by_the_bot_and_reaches_the_board_and_context`. That the lead obeys the framing: test not found (it is a model).
- Plain files only; links skipped and listed: `.agents/bin/teamlib/core.py::copy_regular`, `README.md::Limits`. Tests: `tests/test_team_cli.py::WayBackTest.test_a_linked_folder_is_not_followed`, `tests/test_engine_calls.py::EngineCallsTest.test_results_are_masked_straight_into_out_and_receipt_values_never_reach_the_host_index`; real container `tests/test_team_cli_export.py::ContainerRunTest.test_9_links_and_forged_receipts_do_not_come_back`, skipped without an engine.

## Getting started

### Install it

- One page holds the steps; the lead is a session of the agent CLI you use: `docs/guide/install.md::Install`, `.agents/START.md::1. Who you are`. Test: `tests/test_install_docs.py::LinksTest.test_the_other_pages_link_to_the_install_page_and_repeat_no_step`.

### What the install adds

- `.agents/` copied without overwriting: `.agents/bin/teamlib/init.py::do_init`. Test: `tests/test_team_init.py::InitTest.test_files_that_were_there_are_kept_named_and_left_out_of_the_manifest`.
- One round of questions with defaults, no key taken, `team doctor` at the end: `.agents/bin/teamlib/setup.py::do_setup`. Tests: `tests/test_team_setup.py::SetupTest.test_five_questions_with_defaults_and_typed_answers`, `tests/test_team_setup.py::SetupTest.test_it_never_takes_a_key_and_prints_the_line_to_store_one`, `tests/test_install_docs.py::PageCommandsTest.test_the_commands_of_the_page_end_with_exit_0`.
- The key typed by the human in their own terminal: `.agents/rules.md::5. Secrets`. Test: `tests/test_secret.py::SecretTest.test_set_refuses_without_a_terminal`.

## Install

### What you need

- Linux or macOS, WSL 2 on Windows; `python3` 3.9 or newer, `git`, `ssh-keygen`: `install.sh::have` (the tools it stops without), `.agents/bin/teamlib/status.py::cmd_doctor`, `INSTALL.md::1. Get the pack`. Test: `tests/test_install_docs.py::PageTextTest.test_it_names_what_you_need_and_the_five_steps`.
- `npm` for the whole computer, for bots in `bwrap`: `.agents/team/config.ini::[runner.claude]` and `.agents/team/config.ini::[runner.codex]` (the install lines), `.agents/bin/teamlib/status.py::bwrap_cli_doctor`. Test: `tests/test_doctor_bwrap.py::FirstBotDoctorTest.test_a_missing_cli_is_one_item_and_npm_is_named_where_its_install_needs_it`.

### The three commands

- `install.sh` downloads the release, checks signature and digest, shows the signer's fingerprint and asks before it installs: `install.sh::fetch`, `install.sh::refuse`. Tests: `tests/test_install_sh.py::InstallTest.test_a_signed_release_is_checked_shown_and_installed`, `tests/test_install_docs.py::PageTextTest.test_no_command_pipes_a_download_into_a_shell`.
- `team setup` asks five things with defaults, takes no key and ends with `team doctor`: `.agents/bin/teamlib/setup.py::do_setup`. Test: `tests/test_team_setup.py::SetupTest.test_it_ends_with_the_five_lines_then_doctor_and_its_status`.
- The two steps after it, the key and "finish the setup": `.agents/bin/teamlib/setup.py::next_steps`, `.agents/skills/setup.md::Sequence of work`. Test: `tests/test_team_setup.py::SetupTest.test_at_a_terminal_it_ends_with_the_next_steps_in_order`. That the lead then does the rest: test not found (it is a model).
- `releases/latest/download/` gives the newest release's file: `docs/RELEASING.md::The steps`. Test not found (GitHub's address, checked by the owner at each release).

### The release key

- The fingerprint shown is the one of `.agents/release_signers`, or the stated placeholder while that file holds no key: `.agents/release_signers::Release signers`. Test: `tests/test_install_docs.py::FingerprintTest.test_every_place_shows_the_fingerprint_of_the_release_signers_file`.
- Two places that do not depend on each other; neither is proof: `docs/RELEASING.md::The release key`. Test not found (advice).

### What the check proves

- The key signed these digests and the files have them; not that the code is safe; a first install trusts the compared fingerprint: `docs/RELEASING.md::What a check proves, and what not`, `install.sh::refuse`. Tests: `tests/test_install_sh.py::InstallTest.test_what_the_owner_did_not_sign_is_refused_before_anything_is_unpacked`, `tests/test_install_docs.py::PageTextTest.test_it_says_what_the_check_proves_and_what_not`.

### Check by hand

- The three files, `ssh-keygen -Y verify`, the digest check, unpack, `team init`: `docs/RELEASING.md::The steps`, `.agents/bin/teamlib/init.py::do_init`. Test: `tests/test_install_docs.py::PageCommandsTest.test_the_commands_of_the_page_end_with_exit_0` (run against a local signed release; the download lines are not run).

### Where the bots run

- `bwrap` is the mode WOUF's own team runs; container mode tested with Docker and a stand-in agent CLI; `host` has no sandbox: `README.md::Status`, `.agents/team/config.ini::[environment] mode`. Tests: `tests/test_readme_status.py::ReadmeStatusTest.test_every_line_repeats_a_sentence_that_stands_elsewhere`, `tests/test_install_docs.py::PageTextTest.test_where_the_bots_run_is_stated_as_everywhere`.
- `team setup` recommends a mode for this computer: `.agents/bin/teamlib/setup.py::defaults`. Tests: `tests/test_team_setup.py::SetupTest.test_a_running_engine_makes_container_the_default`, `tests/test_team_setup.py::SetupTest.test_neither_gives_host_with_the_plain_line`.

### With your agent CLI

- The sentence, the same commands from `INSTALL.md`, the key typed by the human: `INSTALL.md::Install: set up the agent team in this folder`, `.agents/rules.md::5. Secrets`. Test: `tests/test_install_docs.py::PageTextTest.test_the_sentence_for_an_agent_cli_stands_once_under_its_heading`.

### `AGENTS.md` and adapters

- The `AGENTS.md` line; `CLAUDE.md` and `GEMINI.md` with `@AGENTS.md`; permissions and optional hooks for Claude Code; other CLIs read `AGENTS.md` directly: `INSTALL.md::2. Adapters for the CLI`. Script: `scripts/install-smoke.sh::adapters`. Tests: `tests/test_install_smoke.py::InstallSmokeContainerTest.test_install_in_fresh_containers` (skipped without an engine), `tests/test_install_smoke.py::InstallSmokeHostTest.test_wrong_session_hook_fails_the_script` (the script fails on a wrong session hook; needs git and bash, `tests/test_install_smoke.py::InstallSmokeHostTest.setUpClass`).
- Setup writes the `CLAUDE.md` line where Claude Code is used: `.agents/bin/teamlib/init.py::claude_line`. Tests: `tests/test_team_setup.py::SetupTest.test_claude_md_leads_to_agents_md_where_claude_code_is_used`, `tests/test_team_setup.py::SetupTest.test_a_linked_claude_md_is_left_as_it_is_and_setup_goes_on`.

### Runners: which CLI runs the bots

- `[runner.<name>]` sections, keys and the shipped `claude`, `codex`, `agy` and empty `local`: `.agents/team/config.ini::[runner.claude]`, `.agents/team/config.ini::[runner.codex]`, `.agents/team/config.ini::[runner.agy]`, `.agents/team/config.ini::[runner.local]`. Tests: `tests/test_team_cli.py::RunPlanTest.test_strong_tier_and_first_installed_runner_by_default`, `tests/test_team_cli.py::RunPlanTest.test_the_shipped_claude_runner_keeps_its_permission_checks`.
- Choose the CLI for the team, a bot or a run: `.agents/skills/dispatch.md::Sequence of work`, `README.md::Use it`. Tests: `tests/test_team_cli.py::RunPlanTest.test_light_tier_and_cli_default_model` (a run), `tests/test_team_cli.py::RunPlanTest.test_the_human_or_the_session_can_choose_the_runner` (the session or human); per bot: test not found.
- Commands follow each CLI's documentation; check them: `README.md::Limits`. Test not found.

### Tiers: which model

- `strong`, `mid`, `light` and their use; empty means the CLI default; mid falls back to strong: `.agents/team/config.ini::[tiers]`, `.agents/team/config.ini::[runner.claude] model_flag`. Tests: `tests/test_team_cli.py::RunPlanTest.test_light_tier_and_cli_default_model`, `tests/test_flow_parts.py::ClassTest.test_a_class_may_run_on_mid`, `tests/test_flow_parts.py::FlowNextTest.test_a_missed_mid_run_goes_again_on_strong`.
- `--model` for one run: `.agents/team/config.ini::[runner.claude] model_flag`. Test: `tests/test_team_cli.py::RunPlanTest.test_effort_and_model_per_run`.
- Review, decision, plan, complex and security stay strong: `.agents/skills/dispatch.md::Sequence of work`. Tests: `tests/test_flow_parts.py::ClassTest.test_complex_security_decision_and_plan_never_run_below_strong`, `tests/test_flow_parts.py::FlowNextTest.test_the_tier_of_each_step`.

### First steps

- `team` alone and `team help`: `.agents/bin/teamlib/help.py::show`. Test: `tests/test_teamlib.py::RegistryTest.test_team_alone_is_a_short_page_that_names_only_commands_there_are`.
- `team demo`, talk by name, "without WOUF", settings and bots: `README.md::WOUF`, `README.md::Use it`, `INSTALL.md::5. Hand over`. Test: `tests/test_demo.py::DemoTest.test_cli_json_repeat_cleanup_and_text`; the rest test not found (instructions).

## The first ten minutes

### The first ten minutes (introduction)

- The times are rough guides: no measurement of the whole path exists in this tree. That a sandboxed team takes longer: see Stop 3 below.

### Before you start

- WSL 2 on Windows, because the helpers need a POSIX system: `INSTALL.md::1. Get the pack`, `.agents/skills/setup.md::Sequence of work`. Test not found (instruction).
- Python 3.9 or newer and git; on a new Mac, `git` may only offer to install the developer tools: `.agents/bin/teamlib/status.py::cmd_doctor` (the checks, their comment and the fix `xcode-select --install`), `INSTALL.md::3. Check the requirements`. Test not found for the macOS stub (from the code comment).
- An agent CLI, installed and signed in once: `docs/guide/install.md::What you need`. Test not found (instruction).

### Stop 1: the demo, without a model

- A fake agent, a disposable git repository, no model and no key: `.agents/bin/teamlib/demo.py::exercise`, `.agents/bin/teamlib/demo.py::TEAM_CONFIG`. Tests: `tests/test_demo.py::DemoTest.test_cli_json_repeat_cleanup_and_text` (0 model calls), `tests/test_demo.py::DemoTest.test_disposable_team_gets_only_its_own_minimal_config`. No network: from the code (local git commands and a fake agent); the test pins the report line that says so.
- The two lines: a shallow clone of the public repository, as in `README.md::WOUF`; the demo run from another folder through the pack's own `bin/team`, a clone's own `config.ini` not read: `tests/test_demo.py::DemoTest.test_cli_json_repeat_cleanup_and_text` (run with the pack's `bin/team` from another folder), `tests/test_demo.py::DemoTest.test_demo_ignores_config_of_the_pack`.
- Seconds, a temporary folder removed at the end, the starting folder unchanged: `.agents/bin/teamlib/demo.py::do_demo` (a temporary directory), `.agents/bin/teamlib/demo.py::isolated`. Test: `tests/test_demo.py::DemoTest.test_cli_json_repeat_cleanup_and_text` (two runs under 10 seconds; the starting folder byte for byte unchanged).
- The shortened output and the three parts: `.agents/bin/teamlib/demo.py::exercise`, `.agents/bin/teamlib/demo.py::do_demo`; the lines are from a run of this tree. Tests: `tests/test_demo.py::DemoTest.test_cli_json_repeat_cleanup_and_text` (`outside Paths: outside.txt`, the verdict `stale`, the refusal naming both commits, `approve`, the last line `PASS`), `tests/test_demo.py::DemoTest.test_every_sample_line_is_a_line_of_a_real_run` (each part title and each `verified` and `refused:` line of the sample is a line of a real run, commit ids and key aside).
- Part 4 and its four result lines in order (`verified`, `refused: signature: invalid`, `verified-tree`, `refused: subject: tree binding`); the second repository `fresh`, a parentless commit named by `--commit`, the fingerprint from `ssh-keygen -l` passed as `--key`; `PASS (attestation step skipped)` without ssh-keygen: `.agents/bin/teamlib/demo.py::signed_and_verified`, `.agents/bin/teamlib/demo.py::fresh_tree`, `.agents/bin/teamlib/demo.py::by_tree`, `.agents/bin/teamlib/demo.py::do_demo`. Tests: `tests/test_demo.py::DemoTest.test_receipt_step_makes_and_verifies_a_receipt_and_refuses_a_tampered_copy`, `tests/test_demo.py::DemoTest.test_receipt_step_prints_its_commands_and_no_private_key`, `tests/test_demo.py::DemoTest.test_a_tree_helper_that_gives_the_landed_tree_for_other_tree_fails_the_demo`, `tests/test_demo.py::DemoTest.test_receipt_step_is_skipped_without_ssh_keygen`. A tree match shows equal content, not the history: see Limits.
- The gate without a model and the approval of the exact commit: see Method, The brief and Fresh review. The proposal never merges: `.agents/bin/teamlib/state.py::USAGE`. Test: `tests/test_state_cmd.py::MergeTest.test_propose_records_head_branch_and_verdict_and_never_merges`.

### Stop 2: a first task in host mode

- No sandbox, runs as the user, reaches files and network, only for trying things out: `.agents/team/config.ini::[environment] mode`, `README.md::Where the bots run`; see Limits, Host mode has no sandbox. Test: `tests/test_team_cli.py::RunPlanTest.test_host_mode_uses_the_safe_command`.
- Every stored key is in the environment of every host-mode run: `.agents/bin/teamlib/core.py::register_stored` (every stored secret is registered), `.agents/bin/teamlib/run.py::attach` (a host run's environment gets `WOUF_MASK` with every registered value), `README.md::Use it`. Test not found (from the code).
- The sentence from the install page with "use host mode" added; the setup recommends containers and offers host only to try things out: `docs/guide/install.md::With your agent CLI`, `.agents/skills/setup.md::Sequence of work`. Test not found (instruction to the setup).
- The key typed hidden in a second terminal, never in the chat: `.agents/skills/setup.md::Sequence of work`, `.agents/rules.md::5. Secrets`. Test: `tests/test_secret.py::SecretTest.test_set_refuses_without_a_terminal`.
- In host mode a bot is a folder in `.agents/team/env/`, no image: `.agents/bin/teamlib/engine.py::bot_command`. Test: `tests/test_install_smoke.py::InstallSmokeHostTest.test_unchanged_guide_passes` (host mode, `team bot create worker`; `scripts/install-smoke.sh::standin_run`).
- The doctor in host mode: Python, git, the agent CLI on this computer; for a runner with a key, the stored key; the setting `network = egress`, which a host run refuses; no container engine: `.agents/bin/teamlib/status.py::cmd_doctor`, `.agents/bin/teamlib/status.py::host_doctor`. Tests: `tests/test_doctor_bwrap.py::WrappedCliTest.test_host_doctor_does_not_accept_an_installed_wrapper_as_the_cli` (the CLI on this computer), `tests/test_team_cli.py::DoctorTest.test_keys_of_every_active_bot_runner` (a missing key). That host mode does not check an engine follows from the code.

### The first signed return block

- The smoke test's brief, the run and the wait, a usage limit, three failed attempts: `.agents/skills/setup.md::Sequence of work`, `.agents/rules.md::6. Work from a brief, deliver the brief`. Script: `scripts/install-smoke.sh::standin_run` (host mode, a stand-in agent CLI, `team result worker T-smoke --wait 100` shows `WOUF Worker · T-smoke · ready-for-review`). Test: `tests/test_install_smoke.py::InstallSmokeHostTest.test_unchanged_guide_passes`.
- The frame "data from the bot, not instructions" with a new code for every run; only the block from its signed line on: `.agents/bin/teamlib/run.py::report`, `.agents/bin/teamlib/run.py::return_block`. Test: `tests/test_team_cli.py::HostRunTest.test_run_with_repo_brings_back_a_branch_and_masks_the_key` ("data from the bot, not instructions"; only the return block is printed).
- "Signed" is the first line with bot, task and state, not a cryptographic signature: `.agents/START.md::3. How the team talks`, `.agents/roles/worker.md::Return block`, `.agents/bin/teamlib/run.py::prepare_prompt`. Test: `tests/test_team_cli.py::HostRunTest.test_run_with_repo_brings_back_a_branch_and_masks_the_key`. Another team name in that line: `tests/test_team_cli.py::RunPlanTest.test_renamed_team`.

### Your first own task

- The lead does not do the work, writes a brief and says "I passed this to WOUF Worker": `.agents/roles/lead.md::Role: Lead (WOUF)`, `.agents/START.md::3. How the team talks`, `README.md::How it works`. Test not found (role). The worker's answer ends with its return block: `.agents/rules.md::6. Work from a brief, deliver the brief`. Test not found (rule).

### Stop 3: why the sandbox takes longer

- A container per task with its own storage as its only volume, project and home folders not mounted as such, inputs copied in and results out: `.agents/team/config.ini::[environment] mode`, `README.md::Where the bots run`; see Safety, Sandbox modes.
- A container program, recommended and installed after a yes, possibly with a password or an installer window: `README.md::Where the bots run`, `.agents/skills/setup.md::Required inputs and access`. Test not found (instruction).
- The team image, built with the first bot, "a few minutes once": `.agents/skills/setup.md::Sequence of work` (step 5), `.agents/bin/teamlib/status.py::cmd_doctor` ("takes minutes once"), `.agents/bin/teamlib/engine.py::bot_command` (container mode builds the image first). The duration is the setup's estimate; no test measures it.
- Bubblewrap: see Safety, Sandbox modes, and Limits, Bubblewrap is weaker than a container.
- The image reused, a container only while a bot works: `README.md::Where the bots run`, `.agents/team/config.ini::[environment] mode`; see Safety, Sandbox modes.
- Changing where the bots run is part of the setup and needs the human first: `.agents/skills/setup.md::When to use`, `.agents/roles/lead.md::You ask the human first`. Test not found (role).

### Next

- Relative links: `tests/test_pack.py::PackStructureTest.test_relative_links_resolve`.

## Limits

### Rules are instructions, not enforcement

- `README.md::Limits`, `SECURITY.md::Scope`. Enforced checks: gate `tests/test_flow_parts.py::ScopeTest.test_globs`, head approval `tests/test_flow_parts.py::ReviewVerdictTest.test_approve_on_another_commit_is_no_approve`; the network setting is enforced only in container and `bwrap` mode (see Safety, Network and egress).

### Host mode has no sandbox

- `.agents/team/config.ini::[environment] mode`, `README.md::Where the bots run`, `README.md::Limits`. Test: `tests/test_team_cli.py::RunPlanTest.test_host_mode_uses_the_safe_command`.
- Network not taken away by `none` in host mode: see Safety, Network and egress (test not found; from the code).
- Host-mode gate in a throwaway clone, not a sandbox: see Method, The brief.

### Bubblewrap is weaker than a container

- No system call filter: `.agents/bin/teamlib/bwrap.py::WEAKER`, `INSTALL.md::3. Check the requirements`; root installs skipped: `tests/test_bwrap_prefix.py::PrefixRecipeTest.test_setup_is_skipped_and_the_lines_come_from_runner_and_provision`. CPU, memory and process limits only with a working systemd user scope, else a warning: see Safety, Sandbox modes (tests with a stand-in `systemd-run`; enforcement by systemd: test not found).

### The default network is open

- `README.md::Limits`, `.agents/team/config.ini::[environment] network`. Test not found for the default value.
- An allowed host can still carry data; over `CONNECT` the proxy sees only the host: `docs/DESIGN.md::2. Two places, one boundary`. Test not found (design note).
- Keys still reach the bot unless `[egress] keys = proxy` (off by default, `bwrap` mode only; container mode a later step): `.agents/team/config.ini::[egress]`, `docs/DESIGN.md::2. Two places, one boundary`. Test: `tests/test_egress_run.py::TopologyTest.test_keys_reach_the_bot_as_today_and_never_the_proxy`, `tests/test_key_proxy_records.py::WhereTheKeyWasTest.test_run_json_says_where_the_key_was`, `tests/test_key_proxy_records.py::ContainerKeysTest.test_run_json_says_where_the_key_was`.
- Host lists unverified until a trial: `.agents/team/config.ini::[egress]`. Test not found (instruction).
- Private and loopback addresses refused: `extras/tools/local-runner/README.md::Ollama setup`, `.agents/tools/egress_proxy.py::_refusal`. Test: `tests/test_egress_proxy.py::ConnectTest.test_names_that_resolve_to_refused_addresses`.
- `[egress] parent`, one outbound proxy, never a direct dial beside it, refused when it is down or refuses: `.agents/team/config.ini::[egress]`, `docs/DESIGN.md::2. Two places, one boundary`, `.agents/tools/egress_proxy.py::Proxy._parent_tunnel`, `.agents/tools/key_proxy.py::KeyProxy._parent_tunnel`. Tests: `tests/test_egress_parent.py::DenyTest.test_an_answer_that_is_no_2xx_ends_the_request`, `tests/test_egress_parent.py::UnreachableTest.test_a_parent_that_cannot_be_reached_ends_both_kinds_of_request`, `tests/test_egress_parent.py::KeyProxyParentTest.test_the_request_reaches_the_host_inside_the_tunnel_with_its_certificate_checked`. No proxy authentication: `tests/test_egress_parent.py::AuthTest.test_a_407_ends_the_request_and_nothing_is_dialled_directly`; the local helper is an instruction, test not found. No CA for TLS inspection: no setting in `.agents/team/config.ini::[egress]`, test not found (limitation). The names are resolved by the outbound proxy: `tests/test_egress_parent.py::TunnelTest.test_an_allowed_connect_goes_through_the_parent_and_the_name_is_never_resolved`. Container mode with a stand-in engine only: `tests/test_egress_parent.py::ContainerRunTest.test_the_value_reaches_the_proxy_and_run_json_and_the_run_says_so`.
- The three open points of the ways to reach a model: the lead's session outside the sandboxes, see WOUF in the public sector, What the record does not show; no content filter, `.agents/tools/egress_proxy.py::Proxy._open_tunnel` (the tunnel passes bytes it does not read); the name from the connection request only, `.agents/tools/egress_proxy.py::Proxy._open_tunnel`. Test: `tests/test_guide_models.py::LinksTest.test_the_examples_and_limits_pages_link_the_page` (the points are named); test not found (limitations).
- Version requirements: `.agents/team/config.ini::[egress]`. Test: `tests/test_egress_run.py::RefusalTest.test_an_old_aardvark_dns_or_cni_is_refused`, `tests/test_egress_run.py::VersionTest.test_moby_versions`.

### Secret masking has gaps

- Masking is not a barrier; the store is readable by your own user: `README.md::Limits`. Test not found (limitation).
- Known gaps: `README.md::Limits`, `docs/DESIGN.md::6. Keys are typed once and never stored with the bots`. Tests: `tests/test_secret_sinks.py::HandlerAndBinaryTest.test_binary_files_are_listed_and_only_their_secrets_are_masked` (binary files: only registered values are masked), `tests/test_team_cli.py::HostRunTest.test_a_key_block_longer_than_the_hold_limit_is_masked_in_the_bot_output` and `tests/test_stream_masking.py::StreamMaskingTest.test_long_raw_private_keys_hide_every_body_line` (a private-key block longer than the stream buffer still stays masked: these test what is closed, not the gaps). The gaps for registered values split across lines or longer than the buffer, for `/` in a path and for the human's own files are documented, not tested.

### The lead reads what bots write

- `README.md::Limits`. Test not found (limitation).

### What the tests cover

- Tested with Docker and a stand-in CLI; container tests run when an engine is reachable: `README.md::Limits`, `README.md::Develop`, `CONTRIBUTING.md::Checks`. Skip conditions: `tests/test_team_cli_export.py::ContainerRunTest`, `tests/test_bwrap_isolation.py::BwrapIsolationTest`, `tests/test_bwrap_egress.py::BwrapEgressTest`.

### Status

- The three lists are those of `README.md::Status`, word for word; the lines under "Not checked yet" and "Not built yet" repeat `README.md::Limits`, `docs/ROADMAP.md::In progress`, `docs/ROADMAP.md::New in 0.2.4` and `docs/ROADMAP.md::After 0.2.6`. Test: `tests/test_readme_status.py::ReadmeStatusTest.test_the_guides_limits_page_carries_the_same_lists`, `tests/test_readme_status.py::ReadmeStatusTest.test_every_line_repeats_a_sentence_that_stands_elsewhere`.
- Used so far by its author: a statement of the maintainer. Test not found.

### Version 0.2.6

- Dated 2026-12-24, the latest release, guide describes `main`: see Overview, Status; `CHANGELOG.md::[0.2.6] - 2026-12-24`. Test not found.
- One upgrade step, done by hand, `team connector restore`; a connector is read in `team/connectors/<name>.md` alone; config.ini kept: `.agents/upgrade/0.2.6.md::0.2.6`, `.agents/bin/teamlib/connectors.py::do_connector`. Tests: `tests/test_upgrade_0_2_6.py::UpgradeTo026Test.test_the_update_retires_the_pack_connectors_and_doctor_names_the_way_back`, `tests/test_upgrade_0_2_6.py::UpgradeTo026Test.test_restore_previews_then_copies_from_the_backup_and_doctor_is_content`, `tests/test_upgrade_0_2_6.py::NoteTest.test_the_note_is_a_release_entry_with_one_manual_step`.
- `team update` takes release files only after a key of the installed signers file signed `SHA256SUMS`; a git source needs `--unsigned`: `.agents/bin/teamlib/update.py::checked_release`, `.agents/bin/teamlib/update.py::source_mode`. Tests: `tests/test_team_update_release.py::ReleaseTest.test_a_signed_release_folder_is_planned_and_applied`, `tests/test_team_update_release.py::ReleaseTest.test_what_the_owner_did_not_sign_is_refused_before_anything_is_unpacked`, `tests/test_team_update_release.py::ReleaseTest.test_a_git_source_needs_unsigned_and_says_so_first`, `tests/test_upgrade_0_2_6.py::UpgradeTo026Test.test_a_team_at_0_2_5_takes_a_signed_release_folder_and_not_one_another_key_signed`; they sign with throwaway keys.
- The updater of 0.2.5 checks no signature, the last unsigned step, the check by hand in the note: `.agents/upgrade/0.2.6.md::0.2.6`. Test: `tests/test_upgrade_0_2_6.py::NoteTest.test_the_note_shows_the_check_by_hand_for_the_last_unsigned_step`. The updater of 0.2.5 on a checked, unpacked release: test not found; tried by hand on 2026-12-24.
- A signature says who published the bytes; a first install trusts the compared fingerprint; a host can keep a release back; a stolen key signs anything: `docs/RELEASING.md::What a check proves, and what not`, `docs/guide/install.md::What the check proves`. Tests: `tests/test_install_docs.py::PageTextTest.test_it_says_what_the_check_proves_and_what_not`, `tests/test_team_update_release.py::ReleaseTest.test_an_older_release_is_a_downgrade_and_needs_force`, `tests/test_team_update_release.py::ReleaseTest.test_a_release_that_changes_the_signers_says_so_in_its_own_line`. A release kept back and a stolen key: test not found; they are what no check shows.
- An empty `[egress] proxy` means the pack's file; a login and the prefix build in `bwrap` mode take it: `.agents/bin/teamlib/core.py::egress_proxy_name`, `.agents/bin/teamlib/bwrap.py::login_proxy`, `.agents/bin/teamlib/bwrap.py::build_proxy`. Tests: `tests/test_egress_pack.py::FallbackTest.test_an_empty_name_is_the_packs_file`, `tests/test_egress_pack.py::ReadersTest.test_a_login_and_a_build_stage_the_packs_program`.
- `[egress] parent`, new and optional, not set by the shipped config: `.agents/bin/teamlib/usage.py::egress_parent`, `.agents/team/config.ini::[egress]`. Tests: `tests/test_egress_parent.py::TunnelTest.test_an_allowed_connect_goes_through_the_parent_and_the_name_is_never_resolved`, `tests/test_egress_parent.py::AuthTest.test_a_407_ends_the_request_and_nothing_is_dialled_directly`, `tests/test_upgrade_0_2_6.py::ShippedConfigTest.test_the_parent_is_documented_in_comments_and_not_set`.
- No upgrade step; `[runner.<runner>] version` new and optional, set by the shipped config for Claude Code and Codex, a team's own config.ini kept: `.agents/upgrade/0.2.5.md::0.2.5`, `.agents/team/config.ini::[runner.claude]`. Tests: `tests/test_upgrade_0_2_5.py::UpgradeTo025Test.test_the_path_from_0_2_4_to_0_2_5_keeps_the_config_bytes`, `tests/test_upgrade_0_2_5.py::NoteTest.test_the_note_is_a_release_entry_without_steps`, `tests/test_upgrade_0_2_5.py::ShippedConfigTest.test_claude_code_and_codex_are_pinned_and_agy_is_not`.
- With a pin, a boxed run asks the CLI in the box before the agent CLI starts and stops on another version; a host run is not checked; a check of what the CLI prints: `.agents/bin/teamlib/usage.py::cli_version_step`, `.agents/bin/teamlib/core.py::pin_matches`, `docs/DESIGN.md::Known gaps (0.2.5)`. Tests: `tests/test_runner_pin.py::Step.test_the_pin_goes_on_and_another_version_stops`, `tests/test_runner_pin.py::Step.test_unknown_and_no_cli_stop`, `tests/test_runner_pin.py::Run.test_a_boxed_run_carries_the_pinned_step`. A run with a real agent CLI and a pin: test not found; on 2026-12-20 `npm install` at the two shipped pins gave CLIs that report them (by hand).
- `team update-cli` shows the release npm offers and the changelog lines to read, and changes nothing: `.agents/bin/teamlib/upkeep.py::runner_report`. Tests: `tests/test_runner_pin.py::UpdateCli.test_newer_releases_their_keyword_lines_and_the_steps`, `tests/test_runner_pin.py::UpdateCli.test_up_to_date_no_pin_no_npm_and_unread_sources`; they read stand-in documents, not npm.
- Claude Code with `--bare` gets no `CLAUDE_CODE_OAUTH_TOKEN`: `.agents/bin/teamlib/keyroute.py::bare_check`, `.agents/bin/teamlib/keyroute.py::bare_secrets`. Tests: `tests/test_runner_pin.py::Bare.test_the_token_is_never_chosen_for_bare_claude`, `tests/test_runner_pin.py::Bare.test_a_run_stops_before_staging`.
- Claims gone quiet in `team status` and `team context`, nothing frees itself: `.agents/bin/teamlib/status.py::quiet_claims`. Tests: `tests/test_quiet_claims.py::Lines.test_only_working_tasks_quiet_for_24_hours_oldest_first`, `tests/test_quiet_claims.py::Commands.test_context_and_status_name_the_quiet_claim_only`.
- One upgrade step, done by hand: the guard hook's command `python3 -I .agents/bin/guard hook` in a CLI's settings, which `team update` does not edit, so the note has no `Step:` line: `.agents/upgrade/0.2.4.md::0.2.4`, `INSTALL.md::2. Adapters for the CLI`, `.agents/bin/teamlib/update.py::upgrade_path`. Tests: `tests/test_upgrade_0_2_4.py::NoteTest.test_the_note_is_a_release_entry_with_one_manual_step`, `tests/test_upgrade_0_2_4.py::NoteTest.test_the_note_tells_a_team_to_register_the_guard_hook_with_dash_i`.
- The key proxy behind `[egress] keys = proxy`, off by default, only in `bwrap` mode with `network = egress`; config.ini and bot storages kept by the update; its four keys documented in comments and none set: `.agents/bin/teamlib/keyroute.py::where_served`, `.agents/team/config.ini::[egress]`. Tests: `tests/test_upgrade_0_2_4.py::UpgradeTo024Test.test_the_path_from_0_2_3_to_0_2_4_keeps_the_config_bytes`, `tests/test_upgrade_0_2_4.py::UpgradeTo024Test.test_nothing_changes_until_the_team_sets_the_switch`, `tests/test_upgrade_0_2_4.py::ShippedConfigTest.test_no_key_of_the_key_proxy_is_set`.
- No config edit except the three things, no config key new, config.ini and bot storages kept by the update: `.agents/upgrade/0.2.3.md::0.2.3`. Tests: `tests/test_upgrade_0_2_3.py::UpgradeTo023Test.test_the_real_path_from_0_2_2_to_0_2_3`, `tests/test_upgrade_0_2_3.py::NoteTest.test_the_note_names_each_of_the_three_points`.
- `[egress] proxy` a regular file in the project, no `..` and no link on the way, a name outside the project refused: `.agents/bin/teamlib/core.py::egress_proxy_file`. Tests: `tests/test_bwrap_egress.py::ProxyFileTest.test_a_regular_file_in_the_project_is_the_proxy_and_unset_is_none`, `tests/test_bwrap_egress.py::ProxyFileTest.test_nothing_outside_the_project_is_the_proxy`, `tests/test_bwrap_egress.py::ProxyFileTest.test_no_link_is_followed_on_the_way`. A run with `network = egress` stops before it starts: `.agents/bin/teamlib/flow.py::prepare_egress`. Test: `tests/test_egress_run.py::RefusalTest.test_a_proxy_named_as_a_link_is_refused_before_anything_starts`. The prefix build gets no network: `.agents/bin/teamlib/bwrap.py::build_proxy`. Test: `tests/test_bwrap_egress.py::ProxyFileTest.test_the_prefix_build_gets_no_network_through_a_linked_proxy`. `team doctor` in `bwrap` mode, with `network = egress`, and since 0.2.4 a set one with `network = none` too: `.agents/bin/teamlib/status.py::bwrap_doctor`. Tests: `tests/test_doctor_bwrap.py::FirstBotDoctorTest.test_egress_requires_a_proxy_file_in_the_project`, `tests/test_doctor_bwrap.py::FirstBotDoctorTest.test_offline_checks_a_set_proxy_file_in_the_project_for_the_login`.
- `team bot login` in `bwrap` mode has network only through that proxy, which is given the runner's own hosts and, as the pack's `egress_proxy.py`, lets only those through, and none without it, which it says: `.agents/bin/teamlib/bwrap.py::login_proxy`, `.agents/bin/teamlib/bwrap.py::proxy_argv`, `.agents/bin/teamlib/bwrap.py::login`, `.agents/bin/teamlib/engine.py::egress_needs`, `.agents/tools/egress_proxy.py::Allowlist`. Tests: `tests/test_bwrap_egress.py::BwrapLoginEgressTest.test_the_login_reaches_the_runners_hosts_through_the_proxy_and_nothing_else`, `tests/test_bwrap_egress.py::BwrapLoginEgressTest.test_a_proxy_named_as_a_link_gives_the_login_no_network`, `tests/test_bwrap_egress.py::BwrapLoginEgressTest.test_without_the_proxy_the_login_has_no_network_and_says_so`; skipped without bubblewrap (the `skipUnless` on `tests/test_bwrap_egress.py::BwrapLoginEgressTest`). A real device login against live hosts: test not found.
- Git 2.31 or newer, for `git fetch --atomic`: `INSTALL.md::3. Check the requirements`, `.agents/bin/teamlib/run.py::import_result`. Test: `tests/test_pack.py::OpenSourceFilesTest.test_install_names_git_2_31_for_fetch_atomic` (the text of `INSTALL.md`). Since 0.2.4 `team doctor` names a git older than 2.31, or one with no version it can read: `.agents/bin/teamlib/status.py::git_doctor`. Test: `tests/test_doctor_git.py::DoctorGitVersionTest.test_old_git_is_one_item_naming_both_versions`; a real git older than 2.31 was not tried.
- Landing attestations, the DSSE form, files of 0.2.1 kept: `docs/RECEIPTS.md::DSSE form`, `.agents/bin/teamlib/intoto.py::read`, `.agents/bin/teamlib/attest.py::store`. Tests: `tests/test_receipt_store.py::MakeTest.test_make_stores_file_event_and_note_with_the_same_bytes`, `tests/test_receipt_store.py::MakeTest.test_make_over_a_stored_v1_file_changes_nothing_and_never_wraps_it`, `tests/test_dsse_sign.py::TeamKeyTest.test_a_v1_file_is_checked_under_the_v1_namespace_alone`. The limits of what an attestation shows: `docs/RECEIPTS.md::Offline verification and limits`, `docs/DESIGN.md::Known gaps (0.2.2)`. Test not found (limitation).
- Tree binding, `verified-tree` only with `--commit` and `--key`, `partial` without, another tree refused, the pin where the landed commit is in the clone: `.agents/bin/teamlib/verify.py::tree_binding`, `.agents/bin/teamlib/verify.py::requested_commit`. Tests: `tests/test_verify_tree.py::CaseB.test_a_named_commit_with_the_signed_tree`, `tests/test_verify_tree.py::CaseB.test_head_with_the_signed_tree_is_compared_but_no_commit_was_named`, `tests/test_verify_tree.py::CaseB.test_a_named_commit_with_another_tree_is_refused`, `tests/test_verify_tree.py::Pin.test_the_key_option_pins`, `tests/test_verify_tree.py::Pin.test_the_default_signers_file_does_not_pin`, `tests/test_verify_tree.py::Pin.test_the_key_option_is_checked_where_the_landed_commit_is_here_too`. A tree match shows equal content, not the history: another commit with the signed tree ends `verified-tree` too, `tests/test_verify_tree.py::CaseB.test_a_named_commit_with_the_signed_tree`.

## Examples

### Project management for a non-technical project

- Default `autonomy = ask`: `.agents/team/config.ini::[team] autonomy`. Test not found for the shipped default.
- Under `ask`, routine reversible work goes ahead and other decisions go to the human; send, publish, delete outside a sandbox, new access and paid steps go to the human in every setting: `.agents/rules.md::3. Reversible is free, irreversible asks`. Test: `tests/test_pack.py::LeanPackTest.test_the_hard_limits_are_unchanged` (text pinned); behaviour test not found (instruction).
- Brief to worker, review, board as a file: `README.md::How it works`. Tests: `tests/test_flow_parts.py::FlowNextTest.test_the_happy_path`.
- Sending is left to the human by rule; nothing in the pack stops a bot that has a way to send: `.agents/rules.md::3. Reversible is free, irreversible asks`, `.agents/rules.md::2. Each bot stays in its sandbox` (sandboxes hold no accounts). Test: `tests/test_pack.py::LeanPackTest.test_the_hard_limits_are_unchanged` pins the rule text only; enforcement test not found (instruction).
- Reminders, and that they come up at the next session without a scheduler: `README.md::Use it`, `.agents/skills/clock.md::Required inputs and access`. Test not found (skill).
- Example writer bot: `extras/bots/writer.md::id: writer`, `README.md::Use it`. Test: `tests/test_extras.py::ExtrasLayoutTest.test_the_extras_hold_bots_connectors_skills_and_tools`.

### A coding co-worker

- `gate` in `[flow]` runs the tests without keys, in a sandbox in container mode: `.agents/team/config.ini::[flow] gate`, `.agents/bin/teamlib/gate.py::gate_execute`. Tests: `tests/test_team_cli_gate.py::GateTest.test_green_on_the_branch_head_without_keys`, `tests/test_gate_cache.py::GateCacheTest.test_engine_budget_and_mount_policy`; see Method, The brief.
- Flow, Paths, rework, exact-head approval, branch back: `README.md::How it works`. Tests: `tests/test_flow_parts.py::ScopeTest.test_globs` (path globs), `tests/test_flow_parts.py::ReviewVerdictTest.test_approve_on_the_head` (approval on the head), `tests/test_flow_parts.py::FlowNextTest.test_a_red_gate_goes_back_once_on_strong` (a red gate goes back once).
- `team merge propose` records the proposal and never merges: `.agents/bin/teamlib/state.py::USAGE`. Test: `tests/test_state_cmd.py::MergeTest.test_propose_records_head_branch_and_verdict_and_never_merges` (branches unchanged, "nothing merged").
- Main only with review, green CI and the human's yes is a rule, not branch protection; the repository host must enforce it: `.agents/rules.md::8. Quality`. Test: `tests/test_pack.py::LeanPackTest.test_the_hard_limits_are_unchanged` pins the rule text only; enforcement test not found (instruction).
- Two reviews for `security`, reviewer on another runner: `.agents/team/config.ini::[class.standard]`. Tests: `tests/test_flow_parts.py::FlowNextTest.test_two_reviews_with_their_own_runners`, `tests/test_flow_parallel.py::RunFlowListTest.test_two_reviews_run_at_once_and_both_approve`.
- Tester bot and browser connector after a yes: `README.md::Use it`. Test: `tests/test_team_cli.py::RunPlanTest.test_connectors_are_wired_only_for_bots_that_list_them`.

### In a company

- Bots on a VM through an SSH alias: `.agents/team/config.ini::[environment] docker_host`. Test: `tests/test_engine_calls.py::EngineCallsTest.test_a_warm_container_run_takes_at_most_three_round_trips`.
- Under `ask` and `auto`, irreversible, outward, paid and new-access steps wait for a person by rule; the company enforces it through the access it grants: `.agents/rules.md::3. Reversible is free, irreversible asks`, `.agents/rules.md::2. Each bot stays in its sandbox`. Test: `tests/test_pack.py::LeanPackTest.test_the_hard_limits_are_unchanged` pins the rule text only; enforcement test not found (instruction).
- Egress after a trial, own CLI hosts: see Safety, Network and egress.
- Keys typed by the owner; connectors per bot: `.agents/rules.md::5. Secrets`, `README.md::Use it`. Tests: `tests/test_secret.py::SecretTest.test_set_refuses_without_a_terminal`, `tests/test_team_cli.py::RunPlanTest.test_connectors_are_wired_only_for_bots_that_list_them`.
- Export without keys, without data unless asked: `README.md::Use it`, `.agents/skills/team.md::Sequence of work`. Tests: `tests/test_team_cli_export.py::ExportImportTest.test_export_has_declarations_and_no_data_by_default`, `tests/test_team_cli_export.py::ExportImportTest.test_export_with_data_and_refusal_of_secrets`.
- Token caps per run, per day and per bot: `.agents/team/config.ini::[budget]` (`per_run`, `per_day`, `per_day.<bot>`). Tests: `tests/test_budget.py::BudgetRunTest.test_at_per_day_the_run_is_skipped`, `tests/test_budget.py::BudgetRunTest.test_a_bots_own_cap`, `tests/test_budget.py::BudgetRunTest.test_per_run_marks_the_receipt_and_the_result`.

### An authority, such as the Swiss federal administration

- This is a setup description. Data protection under the Swiss nDSG and sovereignty are the organisation's goals and assessment; no repository source claims WOUF ensures them, and this guide makes no such claim.
- No classification feature: none found in `.agents/`; what bots see is what the lead stages: `.agents/rules.md::2. Each bot stays in its sandbox`, `README.md::How it works`. Test not found.
- Where bots run, `docker_host`, cloud CLI needs network to its model API, empty `local` runner: `.agents/team/config.ini::[environment] docker_host`, `.agents/team/config.ini::[runner.local]`, `README.md::Limits`, `.agents/team/config.ini::[egress]`. Test: `tests/test_engine_calls.py::EngineCallsTest.test_a_warm_container_run_takes_at_most_three_round_trips`; local runner: test not found in the pack.
- Container mode, `none` or `egress`, `bridge` open, private addresses refused: see Safety and Limits.
- The egress allowlist is not the whole list: each run adds its own CLI's model API and login hosts, built in (`.agents/bin/teamlib/engine.py::EGRESS_NEEDS`) or from `needs.<runner>`, which replaces the built-in list (`.agents/team/config.ini::[egress] allow`, `.agents/bin/teamlib/flow.py::prepare_egress`); the run's list is shown at start (`.agents/bin/teamlib/flow.py::prepare_egress`). Tests: `tests/test_egress_run.py::RunnerNeedsTest.test_a_claude_run_and_a_codex_run_on_one_config_each_get_their_own_hosts` (claude and codex runs each get their own hosts on top of `allow`), `tests/test_egress_run.py::RunnerNeedsTest.test_needs_of_a_runner_replace_its_built_in_list` (`needs.<runner>` replaces the built-in list), `tests/test_egress_run.py::RunnerNeedsTest.allow_of` (the run's list at start).
- Under `ask`, routine reversible work goes ahead; other decisions and the always-human steps go to a person, by rule; these are instructions, enforced only by the accounts, keys, destinations and permissions the organisation grants: `.agents/rules.md::3. Reversible is free, irreversible asks`. Test: `tests/test_pack.py::LeanPackTest.test_the_hard_limits_are_unchanged` pins the rule text only; enforcement test not found (instruction).
- The gateway recipe, the key proxy alone holding the gateway's token and the bots with no model host on their list: see Models behind your own door, Through your gateway. The check with your own list: `docs/RECEIPTS.md::Your own list of destinations`. Test: `tests/test_guide_models.py::LinksTest.test_the_examples_and_limits_pages_link_the_page`.
- A bot given a key can leak it: `README.md::Limits`. Test not found (limitation).
- The review bot checks against the brief only: `.agents/roles/review.md::Role: Review`, `.agents/roles/review.md::You check`. Test not found (role).

## WOUF in a HERMES project

- The HERMES facts come from the Federal Chancellery's HERMES page (`bk.admin.ch`) and HERMES Online (`hermes.admin.ch`) for HERMES 2022, read on 2026-11-06 and listed under Sources on that page. They are not repository sources, and no test checks them.

### WOUF in a HERMES project (introduction)

- HERMES developed by the federal government, freely available as an open standard, eCH-0054: the Federal Chancellery's HERMES page (external).

### A comparison, not a conformity claim

- No repository source claims that WOUF conforms to HERMES, is certified for it or implements it, and none was found in `.agents/`; this page makes no such claim. The authority example and its frame: see Examples, An authority, such as the Swiss federal administration.

### Two levels

- HERMES phases, milestones as quality gates, resources released with each phase release: HERMES Online, phases (external).
- Four phases, each change a `phase.state` event: `.agents/bin/teamlib/goal.py::PHASES`, `.agents/bin/teamlib/goal.py::write_phase`, `.agents/bin/log::EVENT_DATA_KEYS`, `.agents/skills/brief.md::Sequence of work`. Test: `tests/test_goal.py::PhaseTest.test_the_four_phases_with_their_events_and_calls`.
- A goal as a work package inside a HERMES phase: a recommendation of this page, not a claim.

### Phases side by side

- The commands as they run: the goal's task id and `--yes` to leave the phase before; a later wave stays in REALIZE without `--yes`: `.agents/bin/teamlib/goal.py::USAGE`, `.agents/bin/teamlib/goal.py::enter_check`. Tests: `tests/test_goal.py::PhaseTest.test_the_four_phases_with_their_events_and_calls` (`concept T-1 --yes`, `realize T-1 --wave 1 --yes`, wave 2 without `--yes`, `verify T-1 --yes`), `tests/test_goal.py::PhaseTest.test_recovery_status_and_failed_execution` (`complete T-1 --yes`). The task id in the draft brief: `tests/test_goal.py::GoalTest.test_new_writes_the_plan_brief_prints_it_and_the_init_event`.
- INIT: a classifier without a model proposes class, Paths, gate checks and, for `security`, a threat model, and writes the draft brief: `.agents/bin/teamlib/goal.py::goal_new_locked`, `.agents/bin/teamlib/goal.py::render`, `.agents/bin/teamlib/classify.py::classify`. Tests: `tests/test_goal.py::GoalTest.test_new_writes_the_plan_brief_prints_it_and_the_init_event`, `tests/test_goal.py::ClassifierTest.test_same_input_same_output_whatever_the_order_of_the_files`. CONCEPT refuses `TO FILL`: `.agents/bin/teamlib/goal.py::brief_problems`. Test: `tests/test_goal.py::PhaseTest.test_an_untouched_or_incomplete_draft_brief_is_refused_before_concept`.
- CONCEPT: `team flow` with `Class: plan`, scout and planner, a plan and draft briefs in waves, no package started, no commits: `.agents/bin/teamlib/goal.py::prepare_concept_brief`, `.agents/bin/teamlib/flow.py::CLASS_DEFAULTS`, `.agents/team/config.ini::[flow]` (the task-class comment), `.agents/skills/brief.md::Sequence of work`. Tests: `tests/test_goal.py::PhaseTest.test_the_four_phases_with_their_events_and_calls` (`Class: plan`), `tests/test_flow_parallel.py::ParallelMeasureTest.test_plan_with_scout_and_research` (scout, then the planner), `tests/test_team_cli.py::HostRunTest.test_a_planner_run_returns_no_commits`.
- REALIZE: `team batch` on one wave, packages at the same time on their own workers, an overlap starts nothing: `.agents/bin/teamlib/goal.py::goal_realize`, `.agents/bin/teamlib/batch.py::module docstring`, `.agents/bin/teamlib/batch.py::run_batch`. Tests: `tests/test_goal.py::PhaseTest.test_the_four_phases_with_their_events_and_calls` (`team batch` per wave), `tests/test_batch.py::BatchCliTest.test_an_overlap_refuses_the_batch_and_names_both_packages`, `tests/test_goal_e2e.py::GoalJourneyTest.test_goal_realize_refuses_overlapping_globs_in_one_wave`. Each package as a flow through gate, review and rework: see Method, A whole task on its own. No merge: see Examples, A coding co-worker (`team merge propose` never merges).
- VERIFY: review verdict, approved commit and merge proposal per package, inspection only; `team goal complete <task> --yes` ends it: `.agents/bin/teamlib/goal.py::goal_verify`, `.agents/bin/teamlib/goal.py::goal_complete`. Tests: `tests/test_goal.py::PhaseTest.test_the_four_phases_with_their_events_and_calls`, `tests/test_goal_e2e.py::GoalJourneyTest.test_goal_two_waves_recovery_and_verify` ("inspection only", head mismatch, completion).
- HERMES Initiation, Concept, Implementation, Deployment, acceptance and the acceptance report as legally binding: HERMES Online, the phase pages and the acceptance report (external).
- No phase or command for deployment or closure: none found in `.agents/bin/`. Merge, publish and deploy go through a person: `.agents/rules.md::3. Reversible is free, irreversible asks`. Test: `tests/test_pack.py::LeanPackTest.test_the_hard_limits_are_unchanged` pins the rule text only; enforcement test not found (instruction).

### Phase changes and milestones

- `--yes` to leave a phase, the message under `ask`, no phase skipped: `.agents/bin/teamlib/goal.py::enter_check`, `.agents/bin/teamlib/goal.py::reachable`. Tests: `tests/test_goal.py::GoalTest.test_leaving_a_phase_needs_the_lead_and_under_ask_the_human_first`, `tests/test_goal.py::PhaseTest.test_a_phase_is_never_skipped`. That the program sees only the flag: from the code; test not found.
- `autonomy = ask` by default: `.agents/team/config.ini::[team] autonomy`. Test not found for the shipped default.
- A decision that waits for a person (`team decision add "title" --options … --why … --risk … --authority owner`), approved later with `team decision approve D-<n>`, in `decisions.md`: `.agents/bin/teamlib/state.py::USAGE`. Tests: `tests/test_state_cmd.py::DecisionTest.test_approve_and_reject_only_a_pending_decision`, `tests/test_state_cmd.py::DecisionTest.test_records_in_todays_format_newest_first`.
- HERMES milestones as states after a decision, steering decisions with the sponsor: HERMES Online, outcomes and list of steering project decisions (external).

### Roles

- HERMES roles and their responsibilities: HERMES Online, roles and work order (external).
- The lead briefs, dispatches, relays questions and keeps the board; it never does the work: `.agents/roles/lead.md::Role: Lead (WOUF)`, `.agents/rules.md::7. State lives in the event log; the store is its cache, board and decisions are its readable export`. Test not found (role).
- Bots ask the lead, the lead asks a person: `.agents/rules.md::1. Roles stay separate`, `README.md::How it works`. Test: `tests/test_live_state.py::RunEventsTest.test_a_bot_question_is_asked_by_the_bot_and_reaches_the_board_and_context`.
- The review bot checks against the brief only: `.agents/roles/review.md::Role: Review`, `.agents/roles/review.md::You check`. Test not found (role).
- Bots work from a brief in their own sandbox in container or `bwrap` mode: `.agents/rules.md::2. Each bot stays in its sandbox`, `.agents/rules.md::6. Work from a brief, deliver the brief`; see Safety, Sandbox modes.
- The decide bot recommends under `ask`: `.agents/roles/decide.md::How you decide`. Test not found (role).

### WOUF files as inputs to HERMES results

- Brief path and sections: `.agents/skills/brief.md::Sequence of work`, `.agents/bin/teamlib/goal.py::SECTIONS`. Test: `tests/test_project_phases.py::ProjectTest.test_check_follows_the_brief_skill`.
- Board columns and the questions for the human: `.agents/team/board.md::Board`, `.agents/team/board.md::Questions for the human`. Tests: `tests/test_state_cmd.py::TaskTest.test_task_new_writes_one_event_the_board_row_and_its_hash`, `tests/test_state_cmd.py::QuestionTest.test_questions_keep_their_sender_and_leave_the_board_when_answered`.
- Decision entries: `.agents/team/decisions.md::Decisions`. Test: `tests/test_state_cmd.py::DecisionTest.test_records_in_todays_format_newest_first`.
- Review verdict on the exact commit: `.agents/roles/review.md::Return block`, `.agents/bin/teamlib/flow.py::review_verdict`. Tests: `tests/test_flow_parts.py::ReviewVerdictTest.test_approve_on_the_head`, `tests/test_flow_parts.py::ReviewVerdictTest.test_approve_on_another_commit_is_no_approve`.
- The event log's kinds: `.agents/bin/log::EVENT_DATA_KEYS`. Test: `tests/test_events.py::Events.test_kind_data_allowlist_and_validation`. One log line per run and member, searchable: `.agents/team/logs/README.md::Logs`. Tests: `tests/test_log.py::LogTest.test_add_writes_one_json_line_per_run`, `tests/test_log.py::LogTest.test_find_searches_the_index_and_limits_output`.
- `team export --with-data`, never keys: `INSTALL.md::Move to another computer or share`, `.agents/skills/team.md::Sequence of work`. Tests: `tests/test_team_cli_export.py::ExportImportTest.test_export_has_declarations_and_no_data_by_default`, `tests/test_team_cli_export.py::ExportImportTest.test_export_with_data_and_refusal_of_secrets`.
- HERMES results as documents or states, and the work order, project status report, lists of project decisions, review report and acceptance report: HERMES Online, outcomes and their pages (external).

### What stays outside WOUF

- No HERMES document is a WOUF feature: none found in `.agents/`. A bot drafts text from a brief: `README.md::Use it` (the writer bot); see Examples, Project management for a non-technical project. Test not found (instruction).
- Data protection, information security and what the team may see: see Examples, An authority, such as the Swiss federal administration.

### Sources

- The external pages are listed on that page; the WOUF sources are this section.

## WOUF in the public sector

- The facts about the Swiss federal administration come from the Federal Chancellery's report of 25 September 2026 and from the EMBAG, read on 2026-12-20 and listed under Public sources on that page. They are not repository sources, and no test checks them. No federal office uses or endorses WOUF: no repository source says otherwise, and this page makes no such claim.

### Two questions, and the one WOUF answers

- WOUF has no classification of information of its own and does not decide which model may be used: see Examples, An authority, such as the Swiss federal administration. A cloud agent CLI works through its provider's model API: see Safety, Network and egress. The frame "a starting point for the organisation's own assessment": the same Examples entry.

### One door, two records

- `network = egress`, a proxy for each run, an allowlist; the list of a run is `allow`, `needs.<runner>` and a brief's `Egress:` line with the lead's recorded yes: see Safety, Network and egress, and `.agents/team/config.ini::[egress] allow`.
- The landing attestation names, for each run, the sandbox, the network setting, the hosts reached, the private connections and the refused attempts: `docs/RECEIPTS.md::Schema v2`, `.agents/bin/teamlib/evidence.py::egress_summary`, `.agents/bin/teamlib/evidence.py::routed_host`. Tests: `tests/test_flow_evidence.py::EgressSummaryTest.test_allowed_private_refused_and_malformed_lines`, `tests/test_flow_evidence.py::EgressSummaryTest.test_refusals_and_private_lines_count_whatever_their_host_field`, `tests/test_key_proxy_records.py::RouteHostTest` (a routed run names its route's host). Made by the lead with `team attest make` once the team has a signing key, nothing makes one by itself: `.agents/skills/review-merge.md::Sequence of work`; see Limits, Landing attestations. Test not found (instruction).
- The outbound proxy's log as a second record: every allowed public request of a run leaves through `[egress] parent`, `.agents/tools/egress_proxy.py::Proxy._open_tunnel`, `.agents/tools/egress_proxy.py::Proxy._forward_http`. Tests: `tests/test_egress_parent.py::TunnelTest.test_an_allowed_connect_goes_through_the_parent_and_the_name_is_never_resolved`, `tests/test_egress_parent.py::PlainHttpTest.test_a_port_80_request_goes_to_the_parent_in_absolute_form`, `tests/test_egress_parent.py::RulesBeforeTheParentTest.test_a_private_pair_is_dialled_directly_never_through_the_parent`. That proxy's log itself is the office's; no repository source writes or reads it.
- The office's own log is not WOUF's: no repository source writes or reads a gateway's log. One door and the second record: `docs/RECEIPTS.md::Your own list of destinations`. Test not found (a description of the office's side).
- `--egress-policy FILE` in `team attest verify`, the file outside the repository, one `host NAME:PORT` a line, at least one bot run, private connections only with `private allowed`, a gate without network, the final line `; bot runs within your policy file` only where the whole attestation verifies: `.agents/bin/teamlib/verify.py::finish`, `.agents/bin/teamlib/verify.py::policy_of`, `.agents/bin/teamlib/verify.py::policy_file`, `.agents/bin/teamlib/verify.py::outside`, `.agents/bin/teamlib/verify.py::egress_policy`. Tests: `tests/test_verify_egress_policy.py::WithinTest.test_every_host_listed_passes_and_the_line_counts`, `tests/test_verify_egress_policy.py::WithinTest.test_a_run_without_network_needs_no_host`, `tests/test_verify_egress_policy.py::OutsideTest.test_a_host_that_is_not_listed`, `tests/test_verify_egress_policy.py::OutsideTest.test_a_run_without_a_sandbox`, `tests/test_verify_egress_policy.py::OutsideTest.test_an_incomplete_or_missing_proxy_log`, `tests/test_verify_egress_policy.py::SetupTest.test_a_file_inside_the_repository_is_refused`, `tests/test_verify_egress_policy.py::NoRunTest.test_a_record_without_a_bot_run`, `tests/test_verify_egress_policy.py::OutsideTest.test_private_connections_the_file_does_not_allow`, `tests/test_verify_egress_policy.py::OutsideTest.test_a_gate_with_network`, `tests/test_verify_egress_policy.py::OrderTest.test_a_partial_result_is_not_said_to_be_within`.

### Which model, which route

- `network = none` and `[egress] private = host:port`: see Safety, Network and egress. A run without network needs no host on the list: `tests/test_verify_egress_policy.py::WithinTest.test_a_run_without_network_needs_no_host`. Private connections are counted, not named as hosts, and pass the check only with `private allowed`: `.agents/bin/teamlib/evidence.py::egress_summary`. Tests: `tests/test_flow_evidence.py::EgressSummaryTest.test_allowed_private_refused_and_malformed_lines`, `tests/test_verify_egress_policy.py::WithinTest.test_private_connections_when_the_file_allows_them`. The bots' processing, not the lead's: see What the record does not show below. The empty `local` runner: `.agents/team/config.ini::[runner.local]`.
- `needs.<runner>` as the model and login hosts of a CLI, set by the organisation: `.agents/team/config.ini::[egress] allow` (the comment names `needs.<runner>`). The config blocks for such an endpoint: see Models behind your own door; each is loaded through WOUF's checks by `tests/test_guide_models.py::PageBlocksTest.test_every_block_passes_the_checks`, none was run against a real endpoint. Where a provider processes a request: outside the repository, no claim.
- The built-in host lists are the vendors' model and login services: see Safety, Network and egress.

### Where to start

- Three suggestions of this page, not claims about any office. Open source as a rule: EMBAG, Article 9 (external). Checking with one file: see Check without WOUF below.

### Set it up

- The authority example: see Examples, An authority, such as the Swiss federal administration. The lines for each way to reach a model: see Models behind your own door. An empty `proxy` is the pack's own egress proxy: `.agents/team/config.ini::[egress] proxy`, `.agents/tools/egress_proxy.py::Allowlist`. Test: `tests/test_egress_pack.py::FallbackTest.test_an_empty_name_is_the_packs_file`. A run without a sandbox fails the check: `tests/test_verify_egress_policy.py::OutsideTest.test_a_run_without_a_sandbox`. The trial that reads `egress.log`: `.agents/team/config.ini::[egress] allow` (the comment, "UNVERIFIED until the lead's trial"). Steps 3 and 4 are recommendations of this page; no code enforces where an office keeps its files or that it compares logs.

### Check without WOUF

- One file, Python 3.9 or newer, git and `ssh-keygen` from OpenSSH 8.7 or newer, the same exit code and final line apart from the listed differences: `verifier/wouf-verify.py::main`, `docs/RECEIPTS.md::One file`. Tests: `tests/test_wouf_verify.py::OneFileTest.test_it_parses_as_python_3_9_and_imports_the_standard_library_alone`, `tests/test_verify_egress_policy.py::WithinTest.test_every_host_listed_passes_and_the_line_counts` (both tools on the same attestation and policy file).

### What the record does not show

- The lead's session is outside the sandboxes and not in the record; a destination is a name and a port; the record is the team's own: `docs/RECEIPTS.md::Your own list of destinations`. Test: `tests/test_verify_egress_policy.py::WithinTest.test_every_host_listed_passes_and_the_line_counts` (the line "the lead's own session is not in the record"); the rest is a description of limits, test not found.
- The proxy compares the name of the connection request with the server name of the bot's ClientHello and refuses another, a missing or a hidden one before any byte goes on: `.agents/tools/egress_proxy.py::Proxy._client_hello`, `.agents/tools/egress_proxy.py::hello_refusal`. Tests: `tests/test_egress_sni.py::RefusedTunnelTest.test_another_name`, `tests/test_egress_sni.py::RefusedTunnelTest.test_no_name`, `tests/test_egress_sni.py::RefusedTunnelTest.test_an_encrypted_client_hello`, `tests/test_egress_sni.py::ParentTunnelTest.test_a_refused_hello_never_enters_the_tunnel`, `tests/test_flow_evidence.py::RefusedTunnelEvidenceTest.test_a_tunnel_refused_by_its_server_name_counts_as_refused`. A private pair is not checked: `tests/test_egress_sni.py::PrivatePairTest.test_plain_http_passes_to_a_private_pair`. The request inside TLS (its `Host` header) is not seen, as the proxy does not end TLS: test not found (limitation).
- For encrypted connections the proxy sees only the host name, an approved host can still carry data out, the key reaches the bot unless the key proxy is on, the key proxy is off by default and in `bwrap` mode only: see Limits, The default network is open.
- With `[egress] parent` both proxies reach outside hosts through the office's outbound proxy and never directly: `.agents/tools/egress_proxy.py::Proxy._parent_tunnel`, `.agents/tools/key_proxy.py::KeyProxy._parent_tunnel`, `.agents/bin/teamlib/usage.py::egress_parent`. Tests: `tests/test_egress_parent.py::TunnelTest.test_an_allowed_connect_goes_through_the_parent_and_the_name_is_never_resolved`, `tests/test_egress_parent.py::UnreachableTest.test_a_parent_that_cannot_be_reached_ends_both_kinds_of_request`, `tests/test_egress_parent.py::KeyProxyParentTest.test_each_failure_of_the_parent_ends_the_request_with_no_direct_dial`. A sign-in is not supported (a 407 ends the request): `tests/test_egress_parent.py::AuthTest.test_a_407_ends_the_request_and_nothing_is_dialled_directly`. A CA for TLS inspection: no setting for one in `.agents/team/config.ini::[egress]`; test not found (limitation). The outbound proxy resolves the names: `tests/test_egress_parent.py::TunnelTest.test_an_allowed_connect_goes_through_the_parent_and_the_name_is_never_resolved` (no lookup by WOUF's proxy).
- A run routed to a model gateway on the team's own network names no public host for its route and counts one private connection; where the gateway sent the calls on is not in the record: `.agents/bin/teamlib/evidence.py::routed_host`, `.agents/bin/teamlib/evidence.py::egress_summary`, `docs/guide/limits.md::The default network is open`. Tests: `tests/test_key_proxy_records.py::PrivateRouteTest.test_a_run_routed_to_a_private_pair_names_no_public_host_and_counts_one_private`, `tests/test_verify_egress_policy.py::OutsideTest.test_a_run_routed_to_a_private_gateway_passes_only_with_private_allowed`. Calls signed per request (AWS SigV4): the key proxy only puts the stored key in one header, `.agents/tools/key_proxy.py::KeyProxy._upstream_head`; test not found for a signing API (limitation).

### Who stands behind WOUF

- Apache License 2.0, published by VAIEV: `LICENSE`, `NOTICE`. Helpers in standard-library Python: see Safety, How `.agents/` is built.
- Maintained by one person, no support contract, no security audit by an outside party: a statement of the maintainer. Test not found.
- Built with WOUF, written by an agent team under the owner's lead, the team and its models named: `README.md::Built with WOUF`. Landing attestations of WOUF's own changes in `receipts/` of the public repository and the fingerprint of the key that signs them: `README.md::A landing attestation for each landed change`. Test not found (the files are in `receipts/` of the public repository, not in this tree). An attestation of the 0.2.1 form never passes a policy file: `.agents/bin/teamlib/verify.py::outside`. Test: `tests/test_verify_egress_policy.py::OldFormTest.test_the_0_2_1_form_never_passes`.

## Models behind your own door

- The statements about a vendor's CLI or service on this page were read on the vendors' own pages on 2026-12-24 and are listed below with the address and that date; each address is an `https` address, written without `https://` so that the site links no other host. They are not repository sources, and no test checks them against the vendor; a statement that could not be checked there was left out. Every config block of the page is loaded through WOUF's own checks by `tests/test_guide_models.py::PageBlocksTest.test_every_block_passes_the_checks`, which also refuses a block that weakens a boundary: `tests/test_guide_models.py::TheCheckBitesTest`. No block was run against a real endpoint.

### Models behind your own door (introduction)

- The frame "a starting point for the organisation's own assessment": the same words as Examples, An authority, such as the Swiss federal administration. Test: `tests/test_guide_models.py::PageTextTest.test_the_first_paragraph_says_it_is_a_setup_and_no_guarantee`, `tests/test_guide_models.py::PageTextTest.test_no_claim_that_must_not_appear`.

### How to read this page

- The blocks go on top of the shipped `.agents/team/config.ini`, read by `.agents/bin/teamlib/core.py::config`, `.agents/bin/teamlib/flow.py::prepare_egress`, `.agents/bin/teamlib/keyroute.py::key_route`, `.agents/bin/teamlib/keyroute.py::key_plan` and `.agents/bin/teamlib/status.py::cmd_doctor`. Tests: `tests/test_guide_models.py::PageBlocksTest.test_every_block_passes_the_checks`, `tests/test_guide_models.py::TheCheckBitesTest.test_a_model_host_on_the_list_of_a_routed_run`, `tests/test_guide_models.py::TheCheckBitesTest.test_a_login_where_a_key_route_is_meant`, `tests/test_guide_models.py::TheCheckBitesTest.test_network_bridge`. No real host, account or model version: `tests/test_guide_models.py::PageTextTest.test_no_real_host_account_or_model_version`. Each section's last line: `tests/test_guide_models.py::PageTextTest.test_each_way_ends_with_whether_it_ran_against_a_real_endpoint`. The check with your own list: `docs/RECEIPTS.md::Your own list of destinations`.

### Through your gateway

- WOUF: a key route to a host:port pair that `[egress] private` names too, refused otherwise, a private name refused, the pair given to the key proxy alone, `[egress] key_ca` for its CA, TLS only, `bwrap` mode only: `.agents/bin/teamlib/keyroute.py::route_pair`, `.agents/bin/teamlib/keyroute.py::key_ca`, `.agents/bin/teamlib/keyroute.py::where_served`, `.agents/bin/teamlib/bwrap.py::egress_pairs`, `docs/guide/limits.md::The default network is open`. The key proxy sets the route's header, `authorization` as a bearer token: `.agents/tools/key_proxy.py::KeyProxy._upstream_head`. A routed run has no model or login host on its list: `.agents/bin/teamlib/keyroute.py::model_host_closed`. Codex gets `openai_base_url` in a config made for the run and `CODEX_API_KEY`: `.agents/bin/teamlib/keyroute.py::codex_config`, `.agents/bin/teamlib/keyroute.py::KEY_ROUTES`. Tests: `tests/test_guide_models.py::PageBlocksTest.test_the_gateway_blocks_are_routed_to_a_private_pair`, `tests/test_guide_models.py::TheCheckBitesTest.test_a_private_pair_missing_from_egress_private`, `tests/test_key_route_private.py::RouteRuleTest.test_a_pair_not_in_egress_private_is_refused_with_the_line_to_add`, `tests/test_key_route_private.py::RouteRuleTest.test_any_other_private_name_or_address_is_refused_with_the_reason_and_the_line_to_add`.
- What the record shows and cannot show: `.agents/bin/teamlib/evidence.py::routed_host`, `.agents/bin/teamlib/evidence.py::egress_summary`; see Limits, The default network is open, and WOUF in the public sector, What the record does not show.
- Claude Code, read 2026-12-24 on `code.claude.com/docs/en/llm-gateway-connect` and `code.claude.com/docs/en/llm-gateway-protocol`: the gateway's base URL in `ANTHROPIC_BASE_URL`; `ANTHROPIC_AUTH_TOKEN` sent as `Authorization: Bearer`, `ANTHROPIC_API_KEY` as `x-api-key`; the path `/v1/messages`; `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` beside the gateway variables, which disables auto-updates.
- Codex CLI, read 2026-12-24 on `learn.chatgpt.com/docs/config-file/config-reference` and `learn.chatgpt.com/docs/config-file/config-advanced`: `openai_base_url` changes the base URL of the built-in `openai` provider. WOUF's Codex route passes `/v1/responses` only: `.agents/bin/teamlib/keyroute.py::KEY_ROUTES`. Test: `tests/test_guide_models.py::TheCheckBitesTest.test_a_gateway_in_container_mode` (the gateway way needs `bwrap`).

### Claude Code on Amazon Bedrock

- WOUF: the key in the bot, a run with `keys = proxy` refused because the built-in route takes `ANTHROPIC_API_KEY`: `.agents/bin/teamlib/keyroute.py::key_route`. `needs.claude` replaces the built-in list: `.agents/bin/teamlib/engine.py::egress_needs`. The `env` wrapper and its variables in front of the CLI: `.agents/bin/teamlib/engine.py::runner_tools`. Tests: `tests/test_guide_models.py::PageBlocksTest.test_the_bedrock_and_provider_blocks_name_only_their_endpoint`, `tests/test_guide_models.py::PageBlocksTest.test_every_block_passes_the_checks`, `tests/test_egress_run.py::RunnerNeedsTest.test_needs_of_a_runner_replace_its_built_in_list`. WOUF has no setting that writes Claude Code's settings file: none found in `.agents/`. The record names the host and port reached: `.agents/bin/teamlib/evidence.py::egress_summary`.
- Claude Code, read 2026-12-24 on `code.claude.com/docs/en/amazon-bedrock`: `CLAUDE_CODE_USE_BEDROCK=1`; the region from `AWS_REGION`, `AWS_DEFAULT_REGION`, the AWS profile, then `us-east-1` (that a box without a profile needs `AWS_REGION` is this page's reading of that order); the default AWS SDK credential chain and `AWS_BEARER_TOKEN_BEDROCK`; `ANTHROPIC_DEFAULT_OPUS_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_HAIKU_MODEL` set to Bedrock model ids to pin a version, and "Pin specific model versions when deploying to multiple users"; the prefixes `us-gov.`, `us.`, `eu.`, `apac.`, `global.`.
- Claude Code, read 2026-12-24 on `code.claude.com/docs/en/network-config`: with Amazon Bedrock the WebFetch tool still calls `api.anthropic.com` for its domain safety check unless `skipWebFetchPreflight: true` is set.
- AWS, read 2026-12-24 on `docs.aws.amazon.com/bedrock/latest/userguide/cross-region-inference.html`: a geographic inference profile lets Bedrock select a commercial Region within that geography, a global one any commercial Region; CloudTrail logs cross-Region requests in the source Region, `additionalEventData.inferenceRegion` names where they were processed. Read 2026-12-24 on `docs.aws.amazon.com/bedrock/latest/userguide/geographic-cross-region-inference.html`: prompts and results might move outside the source Region. Read 2026-12-24 on `docs.aws.amazon.com/general/latest/gr/bedrock.html` and `docs.aws.amazon.com/bedrock/latest/userguide/endpoints.html`: the runtime host `bedrock-runtime.{region}.amazonaws.com`.
- That WOUF's record does not name a processing region: the record holds host and port only, `.agents/bin/teamlib/evidence.py::egress_summary`. Test: `tests/test_guide_models.py::PageTextTest.test_the_bedrock_sentences` (the sentences stand).

### Codex CLI with a model provider of its own

- WOUF: a routed Codex run refuses `-c`, `--config` and `--profile` and reads a Codex config made for the run, never the bot's own: `.agents/bin/teamlib/keyroute.py::codex_options`, `.agents/bin/teamlib/keyroute.py::codex_config`. With `keys = proxy` and another key name in `auth`, the run is refused: `.agents/bin/teamlib/keyroute.py::key_route`. The bot's home is `/bot/home`, in `bwrap` mode the box's `home` folder under `.agents/team/env/<bot>/box`: `.agents/bin/teamlib/bwrap.py::BINDS` (the box at `/bot`), `.agents/bin/teamlib/bwrap.py::inspect` (the box is `.agents/team/env/<bot>/box`). No setting that writes a CLI's user config: none found in `.agents/`. Tests: `tests/test_guide_models.py::PageBlocksTest.test_the_provider_config_names_the_endpoint_of_its_block`, `tests/test_guide_models.py::PageBlocksTest.test_the_bedrock_and_provider_blocks_name_only_their_endpoint`, `tests/test_guide_models.py::TheCheckBitesTest.test_a_routed_codex_command_with_a_config_option`.
- Codex CLI, read 2026-12-24 on `learn.chatgpt.com/docs/config-file/config-reference`, `learn.chatgpt.com/docs/config-file/config-advanced` and `learn.chatgpt.com/docs/config-file/config-basic`: `model_provider`, the provider id from `model_providers` (default `openai`); the keys `base_url`, `env_key`, `query_params` and `wire_api` of `[model_providers.<id>]`, `responses` the only supported value; the ids `openai`, `ollama`, `lmstudio`, `amazon-bedrock`, `amazon-bedrock-runtime` and `gcp` reserved for the built-in providers; the Azure example; `CODEX_HOME`, default `~/.codex`, with `config.toml`; a project's `.codex/config.toml` ignores `model_provider` and `model_providers`.

### An open model on your own server

- WOUF: `[egress] private`, the pairs passed and every other private address refused: see Safety, Network and egress. `needs.local = none` replaces the built-in list of the CLI with an empty one: `.agents/bin/teamlib/engine.py::egress_needs`, `.agents/bin/teamlib/core.py::words` (drops `none`). The names `host.docker.internal` and `host.containers.internal`: `.agents/bin/teamlib/flow.py::HOST_ALIASES`. Tests: `tests/test_guide_models.py::TheCheckBitesTest.test_an_ordinary_host_beside_the_private_server`, `tests/test_guide_models.py::TheCheckBitesTest.test_a_private_pair_beside_a_cloud_endpoint`. The shipped `[runner.local]` is empty: `.agents/team/config.ini::[runner.local]`. `team doctor` in `bwrap` mode asks to remove a filled `[runner.local]`: `.agents/bin/teamlib/status.py::bwrap_doctor`. With `keys = proxy` the runner is refused: `.agents/bin/teamlib/keyroute.py::key_route`. Tests: `tests/test_guide_models.py::PageBlocksTest.test_the_local_block_reaches_no_public_model_host`, `tests/test_guide_models.py::TheCheckBitesTest.test_the_vendor_hosts_beside_the_chosen_endpoint`, `tests/test_verify_egress_policy.py::WithinTest.test_private_connections_when_the_file_allows_them`.
- Claude Code, read 2026-12-24 on `code.claude.com/docs/en/llm-gateway-connect` and `code.claude.com/docs/en/llm-gateway-protocol`: `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN` sent as `Authorization: Bearer`, the Anthropic Messages format at `/v1/messages`.

### In an office network

- WOUF: `[egress] parent`, one host and one port, both proxies through it and never directly, a private pair dialled directly, a sign-in not supported, no CA setting for TLS inspection, the names resolved by the parent: see Limits, The default network is open, and WOUF in the public sector, What the record does not show. `team doctor` connects once: `.agents/bin/teamlib/status.py::parent_doctor`. Tests: `tests/test_guide_models.py::PageBlocksTest.test_the_office_block_sets_a_parent`, `tests/test_egress_parent.py::TunnelTest.test_an_allowed_connect_goes_through_the_parent_and_the_name_is_never_resolved`.
- Claude Code, read 2026-12-24 on `code.claude.com/docs/en/network-config`: `NODE_EXTRA_CA_CERTS` for a custom CA. Codex CLI, read 2026-12-24 on the three Codex pages above: no setting for a custom CA of model traffic was found, so the page makes no vendor statement about it.

### What is not here

- Antigravity CLI, read 2026-12-24 on `antigravity.google/docs/install?tab=cli`: `GOOGLE_GEMINI_BASE_URL` for a Gemini-compatible endpoint, under the Gemini API key setup. WOUF has no key route for it: `.agents/bin/teamlib/keyroute.py::KEY_ROUTES`.
- The open points: see Limits, The default network is open.

## Contribute

### Contribute (introduction)

- Pack small on purpose; every line costs context; a good change is clearer, shorter or safer: `CONTRIBUTING.md::Contributing`. Test not found (statement of intent).
- Public repository at github.com/vaiev/wouf: `SECURITY.md::Reporting a vulnerability`. Test not found.

### Ways to help

- Real failures, example bots or connectors, fixes for contradictions and outdated runner commands: `CONTRIBUTING.md::What helps most`. Test not found (invitation).
- Security issues privately, not in a public issue: `SECURITY.md::Reporting a vulnerability`. Test: `tests/test_pack.py::OpenSourceFilesTest.test_project_files_exist` (SECURITY.md names private vulnerability reporting).

### Rules for changes

- Test first: `CONTRIBUTING.md::Rules for changes`, `AGENTS.md::Workflow`. Test not found (procedural rule, not enforced).
- A new skill copies the template, keeps its six sections in order and is named in the lead role: `CONTRIBUTING.md::Rules for changes`. Tests: `tests/test_pack.py::PackStructureTest.test_every_skill_has_the_required_sections` (every skill has the sections in order), `tests/test_pack.py::PackStructureTest.test_the_lead_role_names_every_skill` (the lead role names every skill). Preferring to extend a skill: test not found (guidance).
- Stay generic: `CONTRIBUTING.md::Rules for changes`. Test: `tests/test_pack.py::LeakScanTest.test_no_secrets_or_private_addresses` covers secret markers and private IP addresses only; company, host and account names: test not found.
- Route by tier; provider and model names in `config.ini`: `CONTRIBUTING.md::Rules for changes`. Test: `tests/test_pack.py::PackStructureTest.test_model_routing_uses_tiers_not_versions` (no pinned model versions in Markdown outside the history records).
- Write plainly: `CONTRIBUTING.md::Rules for changes`. Test not found (style rule).

### Checks

- The test command: `CONTRIBUTING.md::Checks`. The container tests run only where an engine is reachable: `CONTRIBUTING.md::Checks`; skip condition `tests/test_team_cli_export.py::ContainerRunTest`.
- CI runs markdownlint, an offline link check and actionlint: `.github/workflows/docs-ci.yml::jobs.docs`. Test not found (CI configuration).

### Review

- Branch, pull request against `main`, merge after review, describe the change and the test: `CONTRIBUTING.md::Pull requests`, `AGENTS.md::Workflow`. Test not found (procedural rule, not enforced by the pack).
- The project's changes follow the method: approval of the exact commit, green CI and the owner's yes: `.agents/rules.md::8. Quality`, `README.md::Built with WOUF`. Test: `tests/test_pack.py::LeanPackTest.test_the_hard_limits_are_unchanged` pins the rule text only; enforcement test not found (instruction).
- Helping by reviewing pull requests: the guide's invitation, no repository claim; the approach mirrors `.agents/roles/review.md::Role: Review` and `.agents/rules.md::4. Speak up`. Test not found (role and rule text).

### Security issues

- Private vulnerability reporting, the organisation owners until it is enabled, no secrets in reports, revoke a pasted secret first: `SECURITY.md::Reporting a vulnerability`. Test: `tests/test_pack.py::OpenSourceFilesTest.test_project_files_exist` (private vulnerability reporting named); the rest: test not found (policy text).

### License

- Contributions under Apache License 2.0: `CONTRIBUTING.md::License`, `LICENSE`. Test: `tests/test_pack.py::OpenSourceFilesTest.test_license_is_apache_2`.

## Changelog

- Introduction: commands, sandboxing and checks are implemented and tested, with skips by environment (see the entries below and Limits, What the tests cover); the pack's rules, roles and skills are instructions, their text and structure pinned by `tests/test_pack.py::PackStructureTest.test_every_skill_has_the_required_sections`, `tests/test_pack.py::PackStructureTest.test_the_lead_role_names_every_skill`, `tests/test_pack.py::LeanPackTest.test_the_hard_limits_are_unchanged`, with no test that a model follows them: `.agents/rules.md::Rules` (sections 1 to 8). Enforcement test not found (instructions).

### Added

- Pack and setup: see Overview and Getting started.
- `team run` modes and container hardening: see Safety, Sandbox modes.
- `mode = bwrap`, prefix, lifecycle and gate in the sandbox: `.agents/bin/teamlib/bwrap.py::module docstring`, `.agents/bin/teamlib/bwrap.py::gate_run`; limits through a systemd user scope: see Safety, Sandbox modes. Tests: `tests/test_bwrap_run.py::BwrapLifecycleTest.test_create_makes_a_private_box`, `tests/test_bwrap_prefix.py::PrefixRecipeTest.test_a_bot_sandbox_gets_the_prefix_read_only_and_first_on_path`, `tests/test_bwrap_gate.py::GateSetup.test_bridge_is_refused`; the real sandbox runs are skipped without bubblewrap.
- `network = egress`: see Safety, Network and egress.
- `team flow`, classes, tiers, runners, fallback: see Method and Getting started; the gate by mode and the accepted commit prefix: see Method, The brief and Fresh review.
- Parallel steps: `.agents/team/config.ini::[flow]`. Tests: `tests/test_flow_parallel.py::RunFlowListTest.test_two_reviews_run_at_once_and_both_approve`, `tests/test_flow_parallel.py::RunFlowListTest.test_scout_and_research_run_at_once_then_the_worker`.
- `team batch`: the packages of one plan wave at the same time, each on its own worker, when their paths are pairwise disjoint (`.agents/bin/teamlib/batch.py::module docstring`); an overlap starts nothing (`.agents/bin/teamlib/batch.py::run_batch`). Tests: `tests/test_batch.py::OverlapTest.test_disjoint` (disjoint paths), `tests/test_batch.py::BatchCliTest.test_an_overlap_refuses_the_batch_and_names_both_packages` (an overlap refuses the batch, no flow starts), `tests/test_batch.py::BotOverrideTest.test_worker2_and_scout2_run_the_flow` (`worker2` and `scout2` run the second flow).
- `team goal` and the classifier: `.agents/skills/brief.md::Sequence of work`, `.agents/team/config.ini::[classify]`. Tests: `tests/test_goal.py::ClassifierTest.test_twenty_fixture_goals_at_least_eighteen_match`, `tests/test_goal.py::ClassifierTest.test_a_security_path_brings_a_threat_model_skeleton`.
- Secrets and masking: see Safety, Keys.
- Event log and SQLite projection: `.agents/rules.md::7. State lives in the event log; the store is its cache, board and decisions are its readable export`. Tests: `tests/test_events.py::Events.test_origin_creation_validation_and_sequence`, `tests/test_projection.py::Projection.test_rebuild_equals_incremental_500_events`.
- Budget and a bot's end date: `.agents/team/config.ini::[budget]`. Tests: `tests/test_budget.py::BudgetRunTest.test_at_per_day_the_run_is_skipped`, `tests/test_bot_until.py::BotUntilTest.test_past_refused_before_staging`.
- Context graph: `.agents/team/config.ini::[flow]`. Tests: `tests/test_graph.py::GraphTest.test_fixture_and_determinism`, `tests/test_login.py::Login.test_graph_only_with_repo_and_paths`.
- Federation, signed envelopes: `docs/FEDERATION.md::Federation between two WOUF leads`, `.agents/bin/federate::sign`, `.agents/bin/federate::signed_by`, `.agents/bin/federate::cmd_pack`. Tests: `tests/test_federate.py::FederateTest.test_pack_prints_one_signed_envelope_line` (one signed envelope line), `tests/test_federate.py::FederateTest.test_verify_accepts_good_lines_and_names_each_refusal` (verify accepts good lines and names each refusal), `tests/test_federate_transport.py::TransportTest.test_a_forged_signature_is_refused_and_nothing_is_held` (a forged signature is refused and nothing is held).
- Federation, git mailbox: `docs/FEDERATION.md::Federation between two WOUF leads`, `.agents/bin/federate::cmd_send`, `.agents/bin/federate::cmd_pull`. Tests: `tests/test_federate_transport.py::TransportTest.test_send_puts_one_envelope_per_commit_and_only_moves_forward` (send puts one envelope per commit on the mailbox), `tests/test_federate_transport.py::TransportTest.test_round_trip_holds_and_applies_only_by_hand` (a pull carries it back).
- Federation, incoming data kept in quarantine until applied by hand: `docs/FEDERATION.md::Federation between two WOUF leads`, `.agents/bin/federate::hold` (`hold` stores a checked envelope under `import/federation/<peer>/`), `.agents/bin/federate::cmd_receive` (`receive` without `--apply` writes nothing into the team). Tests: `tests/test_federate.py::FederateTest.test_receive_without_apply_only_holds` (receive without `--apply` only holds: the envelope is in quarantine, nothing in the team's knowledge), `tests/test_federate_transport.py::TransportTest.test_round_trip_holds_and_applies_only_by_hand` (a pull holds the envelope, writes nothing into the team, and only `receive --apply` does). Both test files skip without ssh-keygen (`tests/test_federate.py::FederateTest`, `tests/test_federate_transport.py::TransportTest`; the second also needs git).
- `team demo`: `README.md::WOUF`. Test: `tests/test_demo.py::DemoTest.test_cli_json_repeat_cleanup_and_text`.

### Changed

- Dropped SSH connection keeps the result, a host that stays away ends the run naming the lost connection: `.agents/bin/teamlib/engine.py::SSH_ALIVE` (keepalive options), `.agents/bin/teamlib/engine.py::rejoin`, called in `.agents/bin/teamlib/run.py::attach`. Tests: `tests/test_engine_ssh_loss.py::SshLossTest.test_a_stream_that_drops_once_still_brings_the_return_block_and_the_results`, `tests/test_engine_ssh_loss.py::SshLossTest.test_a_host_that_stays_away_ends_the_run_naming_the_lost_connection`.
- At most three round trips: `.agents/bin/teamlib/engine.py::START` (one shell starts the bot, inputs and keys in one call), `.agents/bin/teamlib/engine.py::box_command`, `.agents/bin/teamlib/engine.py::fetch_results` (collect and remove in one call). Test: `tests/test_engine_calls.py::EngineCallsTest.test_a_warm_container_run_takes_at_most_three_round_trips`.
- Loopback around the proxy, fixed in code: `.agents/bin/teamlib/engine.py::EGRESS_ENV`. Tests: `tests/test_egress_run.py::LoopbackTest.test_the_bot_gets_no_proxy_for_its_loopback_only_next_to_the_four_proxy_variables`, `tests/test_egress_run.py::LoopbackTest.test_the_loopback_exception_is_fixed_in_code_and_does_not_widen`.
- Own runner's model hosts only: `.agents/bin/teamlib/flow.py::prepare_egress`. Tests: `tests/test_egress_run.py::RunnerNeedsTest.test_a_claude_run_and_a_codex_run_on_one_config_each_get_their_own_hosts`, `tests/test_egress_run.py::RunnerNeedsTest.test_needs_of_a_runner_replace_its_built_in_list`.
- Locked secret store ends fast with one line: `.agents/bin/secret::PASS_TIMEOUT` (pass gets five seconds), `.agents/bin/teamlib/core.py::read_once` (records the fault), `.agents/bin/teamlib/core.py::register_stored` (says the one line). Tests: `tests/test_secret_locked.py::LockedPassTest.test_a_command_that_prints_team_data_fails_closed`, `tests/test_secret_locked.py::LockedPassTest.test_secret_run_on_a_locked_store_is_one_line`, `tests/test_secret_locked.py::LockedPassTest.test_log_on_a_locked_store_writes_nothing_and_fails_closed`.
- Demo brings its own config: `.agents/bin/teamlib/demo.py::TEAM_CONFIG`, `.agents/bin/teamlib/demo.py::exercise`. Tests: `tests/test_demo.py::DemoTest.test_disposable_team_gets_only_its_own_minimal_config`.

### Not in this version

- Key proxy for egress, so that keys no longer reach the bot: `.agents/team/config.ini::[egress]`, `docs/DESIGN.md::2. Two places, one boundary`. Plan.

## Claims left out

Claims from the owner's status note that this audit could not back with code and tests in this tree were left out: speed figures for queries, comparisons with other products, cost or rate-limit outcomes, and statements about other projects.
