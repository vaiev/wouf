# Key proxy: implementation plan

Status: plan, 2026-12-14, for task T-21. No code. It builds on the spec
[EGRESS-AND-KEY-PROXY.md](../specs/EGRESS-AND-KEY-PROXY.md) (2026-10-29) and on the code at main `9699ab5` (main
`9972e03` changes only tests the plan does not name). Its eight open questions are decided; see "Decided
(2026-12-14)" at the end.

**Goal:** a bot holds no real model key. Its model calls go to a proxy that adds the key.

**Decided by the owner (rodev, 2026-12-04):**

- Variant C of the spec: an internal network and a proxy for each run.
- First Claude Code and Codex, each with an API key.
- Subscription logins (an OAuth token in the bot's box home) are a separate spike below. This plan does not
  promise them.
- A host on a brief's `Egress:` line that is not in the base list needs the lead's yes, as in the spec.

The owner left the key-proxy decisions to Claude (2026-12-04). Claude's answers to the plan's eight questions
(2026-12-14) are in "Decided (2026-12-14)" and are carried through the steps below: a switch `[egress] keys =
proxy`, off until the trial; no key route means the run is refused; a separate `key_proxy.py`; no model or login
host on `:3128` for routed runs; a request cap per run; Claude's API key through the proxy and its OAuth token kept
out; where the key was in run.json and `team result`; bwrap first, container after.

All code references are `file::function`. `teamlib/` stands for `.agents/bin/teamlib/`, and the proxy tool is
`catalog/tools/egress-proxy/egress_proxy.py`.

## Spec against today's code

Stage 1 of the spec (the allowlist on `:3128`) has shipped. Stage 2 (the key proxy on `:8080`) has not. DESIGN.md
"Egress" says so: "In stage 1 the keys are still in the bot". The README of the proxy tool says the key proxy was
left out "because the bots run on subscription logins". The owner's decision now puts API keys first, which
removes that reason.

| Spec point | Today (file::function) | Difference from the spec | What it changes for the plan |
| --- | --- | --- | --- |
| Networks | `teamlib/engine.py::egress_spec` names `wouf-<run>-in` and `wouf-<run>-out`. `teamlib/engine.py::egress_up` creates the first with `--internal` and the second without | None. Both carry the run's labels and `wouf.egress=<container>` | The key listener uses these networks. No new network is needed |
| Proxy container | `teamlib/engine.py::egress_up`: `create` on the team image with `HARDEN`, `--read-only`, `--cpus 0.5` and `--memory 256m`. It runs `python3 -I -c <program>`, where the program is the project's copy named in `[egress] proxy` and read through `teamlib/core.py::egress_proxy_file` and `egress_proxy_text`. The proxy is joined to `-out` with `network connect`, then `start`ed. `egress_up` waits up to 20 s for `egress-proxy: listening` | The tool is 689 lines, against "about 300" in the spec. It is started with `create`/`start`, with nothing on its standard input. It is copied into the project, not run from `catalog/` | The real keys must reach the key proxy on its standard input. Today that input is never attached, so the key proxy, a second container from `key_proxy.py` (decision 3), gets an attached start that the supervisor holds (step 11). Its code is the project's copy named in `[egress] key_proxy` (step 2), copied at setup like `egress_proxy.py` (step 9) |
| `:3128` | `egress_proxy.py::Proxy._check_host`, `_dial`, `_open_tunnel` and `_forward_http` cover CONNECT to 443 and `GET`/`HEAD` to 80. They refuse IP literals, refuse private addresses after resolving, and connect to exactly the checked address | As in the spec, plus two things the spec lacks. `--private host:port` (`egress_proxy.py::parse_private`, `teamlib/flow.py::egress_private`) is a narrow exception for a model server on the host. `--unix` and `--relay` serve bwrap mode | The key proxy is a file of its own (decision 3), so it carries its own copy of the address checks; a test pins that it refuses what `address_refusal` refuses. `--private` pairs get no key route: a local model server takes no real key |
| `:8080` | Absent. No code reads a model key outside the bot | Everything in the spec's `:8080` bullet is still to be written: path prefixes, key replacement, methods, budget, masked log | This is most of the work: step 1 (`key_proxy.py`), then step 4 (bwrap) and step 11 (container) |
| Bot environment | `teamlib/engine.py::EGRESS_ENV` (four proxy variables plus `NO_PROXY=localhost,127.0.0.1,::1`, fixed in code) is set in `teamlib/engine.py::box_command`. In bwrap the same values go through `teamlib/bwrap.py::BOT_PROXY` with `127.0.0.1`. Keys arrive as `NAME=value` lines on standard input and are exported by the run script (`teamlib/run.py::stage_run`, the `while IFS= read` step). `teamlib/run.py::execute` builds that input together with `WOUF_MASK` | No `*_BASE_URL` and no dummy key. The loopback `NO_PROXY` was not in the spec | The bot gets a base URL and a dummy key for each routed runner. The real value of a routed key goes only to the proxy. `WOUF_MASK` inside the bot then holds the dummy only. The lead still registers the real value (`teamlib/core.py::register`) for every sink on its own side |
| Allowlist | `teamlib/flow.py::prepare_egress` merges `[egress] allow`, `[egress] needs.<runner>` (`teamlib/engine.py::egress_needs`, else `EGRESS_NEEDS`, marked UNVERIFIED) and the brief's `Egress:` line (`teamlib/flow.py::brief_egress`) | The spec's base list "starts empty: only the model APIs through `:8080`". Today the model API host and the login hosts are on `:3128`, because the bot holds the key | With the key proxy, the model API host moves from the `:3128` list into the key proxy's routes. A routed run that uses an API key gets no model or login host on `:3128` (decision 4, step 2) |
| Opt in | `[environment] network = egress`. Host mode is refused (`teamlib/flow.py::prepare_egress`). The engine check (`teamlib/engine.py::egress_engine_check`) refuses aardvark-dns older than 1.11.0, a Podman without netavark, and Docker without the CVE-2024-29018 fix. A remote `docker_host` works through `teamlib/engine.py::where`. `gate_network` is unchanged | As in the spec | The key proxy gets a switch of its own, `[egress] keys = proxy`, off until the trial (decision 1, step 2). Remote engines: the real keys reach the engine's host as they do today, now held in the proxy container instead of the bot's container |
| Staging | `teamlib/engine.py::inbound` and `send_box` copy in through the engine. `teamlib/engine.py::fetch_results` copies out | As in the spec: no network used | No change |
| Rollout | Spec rollout steps 1 to 3 are done for `:3128` (tool, `team run`, brief and flow). Step 4, the trial on a rented Podman host, is not recorded in the repository. `config.ini` still says "UNVERIFIED until the lead's trial" | The trial is still open | The plan has two trials: on bwrap, the bench's mode (step 10), and on Podman and Docker after the container step (step 12). They also check the stage-1 lists |
| Tests | `tests/test_egress_run.py` (`TopologyTest`, `CleanUpTest`, `AllowlistTest`, `RunnerNeedsTest`, `ProxyLogTest`) uses a fake engine. `tests/test_bwrap_egress.py` (`BwrapEgressTest`, `BwrapLoginEgressTest`) uses a real bwrap. `catalog/tools/egress-proxy/test_egress_proxy.py` covers the proxy | No test runs on a real Podman or Docker. `TopologyTest.test_keys_reach_the_bot_as_today_and_never_the_proxy` asserts the opposite of G1 | That test stays valid for runs without the key proxy. Its counterpart for routed runs is new (step 11). The real-engine smoke test from the spec is still missing (step 12) |
| Owner's three decisions | (1) C, (2) Claude Code and Codex with API keys, subscription logins as a spike, (3) the lead's yes, which already exists: `teamlib/flow.py::egress_decided` takes a `decision.recorded` event titled `Egress: <hosts>` by lead or human | Decision 3 is implemented and decision 1 is half done. Decision 2 is the open work | The plan only builds decision 2 |

**What the spec did not know:**

- **bwrap mode.** There is no container and no network for the bot. The proxy runs in a sandbox of its own that
  shares the computer's network (`teamlib/bwrap.py::proxy_argv`). It listens on `ctl/egress.sock` (`--unix`,
  mode `0600`). In the bot's sandbox a relay (`teamlib/bwrap.py::RELAY`, `egress_proxy.py::Relay`) takes
  `127.0.0.1:3128` to that socket. `LIFELINE` ends the proxy when the supervisor's end of its stdin closes, and
  `teamlib/bwrap.py::proxy_down` collects the masked log. This mode is from T-9, T-10, T-13, T-15 and T-17. The key
  proxy needs a second relayed port here and, as a file of its own (decision 3), a second proxy process with its
  keys on its stdin.
- **The login through the proxy.** `teamlib/bwrap.py::login_proxy` and `login` (0.2.3, T-4 and T-4b) give
  `team bot login` only `needs.<runner>`. An API-key run needs no login, so the key proxy does not touch this path.
  The spike does.
- **The prefix build through the proxy** (`teamlib/bwrap.py::build_lines`). It has no keys, so nothing changes.
- **`needs.<runner>`.** Each run gets only its own runner's hosts, through `teamlib/engine.py::egress_needs`. The
  key routes follow the same pattern: a built-in table by CLI, which config can override.
- **Receipts.** `teamlib/evidence.py::egress_summary` and `egress_mode` write `runs[].egress` as `{mode, log,
  hosts, private, refused}`. `teamlib/receipt.py::check_runs` checks that shape against `EGRESS_KEYS`. A key-proxy
  run is `mode = proxy` today, the same as a stage-1 run, so nothing records whether the key stayed outside the bot.
  Decision 7: run.json and `team result` record it now (step 7); the signed field waits for the next receipt schema
  change.
- **Budget.** `teamlib/engine.py::budget_caps`, `budget_skip` and `over_run` check before a run starts and mark
  after it ends. A run is "never cut off mid-run" (`config.ini [budget]`). A stop inside the proxy would be the
  first mid-run stop. Decision 5: a request cap per run (steps 1, 2 and 7).
- **Auth alternatives.** `teamlib/run.py::stage_run` passes the first stored name of `[runner.X] auth`. For `claude`
  that list is `CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY`, so a team that stored the subscription token passes it
  first. Decision 6: with the switch on, the API key goes through the proxy and the token is not passed; a Claude
  with only a token is refused (step 2). For `codex` it is `OPENAI_API_KEY`. The Codex docs name `CODEX_API_KEY`
  for `codex exec` (see Sources).
- **Connector keys** (MCP servers, `teamlib/run.py::stage_run`, `needed`) still reach the bot. The key proxy
  covers model keys only. G1 holds for the model key, not for every key.

## Plan

There are six waves of twelve steps, plus the spike. bwrap mode comes first and container mode after it (decision
8): the bench, which is also the trial host, runs bwrap, so its trial gives real numbers before the container work
starts. Steps in one wave touch disjoint files and can run in parallel. A later wave needs the earlier ones merged;
step 5 (wave 2) needs step 3 (wave 1) in particular, as its findings decide how Codex is wired. Inside a wave, step
9 (the documents) merges last in wave 3, since it describes what steps 6 and 7 build. The switch, the routes and the
split of the run's keys between bot and proxy are built once, in step 2, so that the mode steps (4 for bwrap, 11 for
container) and the Codex step (5) do not edit the same functions. Review classes follow
`.agents/skills/dispatch.md`. Every step that moves a key or changes a sandbox is `security`. Steps that touch
`.agents/bin/teamlib` are `security` class as well, since the gate counts teamlib as host-executed code (`.agents/` is
on its built-in list): the plan said `standard` for steps 6 and 7, and the gate was right. Sizes: S is under 150
changed lines with tests, M is 150 to 500, L is over 500.

Both modes are covered: bwrap in step 4, container in step 11. Host mode stays refused under `egress`
(`teamlib/flow.py::prepare_egress`) and gets no key proxy, because there is no boundary to keep a key outside of.
Until step 11 is merged, `[egress] keys = proxy` with `mode = container` is refused with that reason (step 2).

### Bot environment for each runner

| Runner | Base URL | Key the bot gets | Real key | Header the proxy sets | Checked |
| --- | --- | --- | --- | --- | --- |
| Claude Code | `ANTHROPIC_BASE_URL=http://127.0.0.1:8080/anthropic` in bwrap (container: `http://key-proxy:8080/anthropic`) | `ANTHROPIC_API_KEY=wouf-dummy-<run>`; never `CLAUDE_CODE_OAUTH_TOKEN` (decision 6) | `ANTHROPIC_API_KEY` | `x-api-key` replaced. Any `Authorization` is dropped | Base URL and key variable: checked in the gateway docs (search excerpt). The header name is unverified, so step 3 records it |
| Codex | `openai_base_url` in the user config (`$CODEX_HOME/config.toml`, default `~/.codex`). A project-local `.codex/config.toml` is ignored for this key. A `-c openai_base_url=...` override on the command line is unverified. An `OPENAI_BASE_URL` variable is unverified, and the docs found do not mention it | `CODEX_API_KEY=wouf-dummy-<run>` for `codex exec` (docs), or `OPENAI_API_KEY` (today's config, unverified for `exec`) | `OPENAI_API_KEY` | `Authorization: Bearer` replaced | Config key: checked in the docs (search excerpt). Everything else is unverified until step 3 |

For Codex there are two ways to set the base URL; step 3 decides which one works. One is `-c` in the command line
the run builds (`teamlib/run.py::prepare_argv`). The other is a line in `/bot/home/.codex/config.toml` that the run
script writes before the CLI starts, in the bot's own storage.

**A run the key proxy cannot serve is refused** while `[egress] keys = proxy` is on (decisions 2 and 6). That is a
runner with no route (no built-in entry and no `[runner.X] key_route`), a runner with `auth = login`, and a Claude
runner with only `CLAUDE_CODE_OAUTH_TOKEN` stored. The run does not start; it says
`team: key proxy: <runner> <reason>; no run with its key in the bot while [egress] keys = proxy`, and `team doctor`
names it beforehand (step 6). Whoever turns the switch on asks for "no real key in the bot", so there is no quiet
fallback. With the switch off, every run behaves as today.

### Wave 1

**Step 1: the key proxy, `key_proxy.py`.**

- **Files:** new `catalog/tools/egress-proxy/key_proxy.py` and new `catalog/tools/egress-proxy/test_key_proxy.py`
  (class `KeyProxyTest`), and the tool's `README.md`. `egress_proxy.py` is not changed (decision 3).
- **What it adds:**
  - A self-contained standard-library program, run from its text with `python3 -I -c` as `egress_proxy.py` is, so
    it carries its own copy of the address checks.
  - Options: `--key-port N` or `--key-unix PATH`, and `--route PREFIX=HOST,HEADER,KEYNAME` (repeatable).
  - Keys are read as `NAME=value` lines from standard input until an empty line, never from argv or the
    environment. Standard input stays open after that: its EOF ends the proxy, as `LIFELINE` does today.
  - Only `GET` and `POST` under a route's prefix. The prefix is cut and the path checked against an allowed set
    of path prefixes for each route.
  - The client's auth header is replaced, and hop-by-hop, `Proxy-*` and client `Host` headers are dropped.
  - Upstream is TLS with certificate checks and SNI. The resolved address must be public, as on `:3128`.
  - Test seam: `--private HOST:PORT`, as `egress_proxy.py::parse_private` has it on `:3128`, allows exactly that
    private address and port for that route host; `--ca-file PATH`, new, adds one CA to the system store for
    upstream checks. `team` never passes either to the key proxy in this plan (a local model server takes no real
    key); only the tests do.
  - Streamed responses pass through without buffering.
  - `--max-requests N` answers `429` after N requests and logs `key-proxy: request cap N reached` once
    (decision 5).
  - One log line per request: `route`, path prefix, method, status, bytes, ms. No query, header or body.
  - Before it reads a key, the proxy sets `RLIMIT_CORE` to 0 (`resource.setrlimit`), in both modes.
- **Tests first:**
  - `test_route_replaces_the_dummy_x_api_key_with_the_real_one`
  - `test_route_replaces_a_bearer_token`
  - `test_an_unknown_prefix_is_refused_404_and_logged`
  - `test_put_delete_and_connect_on_the_key_port_are_refused_405`
  - `test_keys_come_from_stdin_only_and_eof_ends_the_proxy`
  - `test_no_key_value_in_the_log_or_in_an_error_reply`, which forces upstream failures, a bad header and a
    traceback path
  - `test_a_streamed_response_reaches_the_client_before_it_ends`
  - `test_an_upstream_with_an_untrusted_certificate_is_refused`, with a local TLS server and its own CA
  - `test_an_upstream_name_resolving_private_is_refused`
  - `test_its_address_checks_refuse_what_egress_proxy_refuses`, one shared table run against both files
  - `test_a_private_pair_allows_exactly_that_address_and_port_and_nothing_else`
  - `test_ca_file_adds_one_ca_and_an_unknown_ca_is_still_refused`
  - `test_max_requests_answers_429_and_logs_the_cap_once`
  - `test_the_key_listener_on_a_unix_socket_is_0600`
  - `test_the_key_listener_sets_no_core_dumps` (`RLIMIT_CORE` is 0 once keys are read)
- **Proves:** the key is added only for listed routes and never leaves the process except upstream; the file can
  be reviewed apart from the allowlist.
- **Review class:** security. **Size:** L.

**Step 2: the switch, key routes, and the split of the run's keys.**

- **Files:**
  - `teamlib/engine.py`:
    - `[egress] keys = proxy` (empty or `bot` is today's behaviour; any other value is refused);
    - new `KEY_ROUTES`, a built-in table by CLI name like `EGRESS_NEEDS`, and new `key_route(ini, runner)` with a
      `[runner.X] key_route` override;
    - `budget_caps`: a new `[budget] requests_per_run` (a number, empty for no cap), handed to the proxy as
      `--max-requests` (decision 5).
  - `teamlib/core.py`: `[egress] key_proxy = tools/key_proxy.py`, read by the same rule as `[egress] proxy`
    (`egress_proxy_file`: a regular file in the project, no link, no `..`).
  - `teamlib/run.py::execute` and `stage_run`, with the switch on:
    - routed key names go to a list for the mode's proxy start, and their dummy to the bot;
    - for Claude, `ANTHROPIC_API_KEY` is taken whatever the `auth` order, and `CLAUDE_CODE_OAUTH_TOKEN` is not
      passed into the bot (decision 6);
    - connector keys stay with the bot;
    - a run the key proxy cannot serve (no route, `auth = login`, Claude with only a token) is refused before
      anything starts (decisions 2 and 6);
    - `mode = container` is refused until step 11 (decision 8).
  - `teamlib/flow.py::prepare_egress`: with the switch on, a routed API-key run gets no model or login host of its
    runner on `:3128` (`needs.<runner>` is left out; decision 4). The brief's `Egress:` hosts and `[egress] allow`
    stay.
  - new `tests/test_key_routes.py`.
- **Tests first:**
  - `test_keys_is_off_unless_set_to_proxy_and_another_value_is_refused`
  - `test_with_the_switch_off_the_bots_stdin_and_the_3128_list_are_unchanged`
  - `test_claude_gets_the_anthropic_route_and_base_url_variable`
  - `test_codex_gets_the_openai_route`
  - `test_a_config_route_replaces_the_built_in_one`
  - `test_a_route_key_must_be_one_of_the_runners_auth_names`
  - `test_a_route_host_must_pass_egress_hosts`, so that no address or URL is accepted
  - `test_key_proxy_file_follows_the_egress_proxy_rule`
  - `test_with_the_switch_on_a_routed_key_leaves_the_bots_stdin_for_the_proxy_list` (a fake mode start)
  - `test_connector_keys_stay_with_the_bot`
  - `test_a_runner_without_a_route_is_refused_with_the_reason`
  - `test_a_login_runner_is_refused_with_the_reason`
  - `test_claude_with_a_token_and_an_api_key_passes_only_the_dummy_and_never_the_token`
  - `test_claude_with_only_a_token_is_refused`
  - `test_a_routed_run_has_no_model_or_login_host_on_3128`
  - `test_requests_per_run_reaches_the_proxy_list_and_a_bad_value_is_refused`
  - `test_container_mode_with_the_switch_on_is_refused_until_the_container_step`
- **Proves:** with the switch off nothing changes; with it on, a run either has its model key only in the proxy
  list, or does not start.
- **Review class:** security. **Size:** L.

**Step 3: vendor check of the two CLIs.** This step is a check; it changes no code.

- **Files:** none in the repository. A knowledge note in the task's `out/knowledge/`.
- **Method:** run each CLI in a throwaway box. Point its base URL at a local recording server and give it a
  dummy key, with no network. Record:
  - the path prefixes it calls;
  - the auth header it sends;
  - for Codex: whether `-c openai_base_url=`, `OPENAI_BASE_URL`, `CODEX_API_KEY` or `OPENAI_API_KEY` take effect
    in `codex exec`;
  - whether the CLI starts without any login host (telemetry and update checks refused), which decision 4 relies
    on.
- **Tests:** the recording is the evidence. Its findings become the fixture values of steps 2 and 5.
- **Proves:** that the table in "Bot environment for each runner" holds for the CLI versions in the team image
  at that time.
- **Review class:** analysis. **Size:** S.

### Wave 2

**Step 4: bwrap mode wiring.**

- **Files:**
  - `teamlib/bwrap.py`: a second proxy sandbox for `key_proxy.py` beside today's (`proxy_argv` and `proxy_up`
    take the program and its stdin), sharing the computer's network like the first, with `--key-unix
    ctl/key.sock`, `--route` and `--max-requests` arguments. Its start script is its own, not `LIFELINE` as it is:
    `LIFELINE` gives the egress proxy `/dev/null` as stdin and keeps the pipe on fd 3 only to see EOF, while
    `key_proxy.py` reads its keys from stdin and ends on its EOF (step 1), so the supervisor's pipe is the key
    proxy's own stdin, the keys written first and the pipe held open.
  - `teamlib/bwrap.py::RELAY` and `egress_launch`: a second relay `127.0.0.1:8080` to `key.sock`, plus the base
    URL in `--setenv`; the dummy key comes on the bot's stdin with the other keys (step 2's split), so that the
    sandbox's argv holds no key shape.
  - `teamlib/bwrap.py::proxy_down`: ends both proxies, removes `key.sock`, collects both logs masked.
  - Uses step 2's split: it hands the proxy list to the key proxy's start. No change in `teamlib/run.py`.
  - `tests/test_bwrap_egress.py`, new class `BwrapKeyProxyTest`.
- **Tests first:**
  - `test_the_bot_reaches_the_model_route_with_a_dummy_and_the_upstream_sees_the_real_key`, using a local TLS
    upstream and step 1's test seam (`--private` and `--ca-file`), set in the test's patched project copy of
    `key_proxy.py` as `EgressProject` patches the copy of `egress_proxy.py` today, never by `team`; the
    patched copy carries the test CA as text and writes it to a file in its own sandbox's private `/tmp`, so
    `--ca-file` needs no extra mount
  - `test_the_key_proxy_sandbox_has_the_key_on_stdin_and_no_variable` (`/proc/<pid>/environ` holds no key name
    or value; it does hold what `proxy_argv` and its `sh` set, such as `PATH` and `PWD`)
  - `test_key_sock_is_0600_and_gone_after_the_run`
  - `test_a_timeout_and_a_killed_supervisor_leave_no_proxy_holding_a_key`
  - `test_the_request_cap_reaches_the_key_proxy`
  - `test_the_login_proxy_is_unchanged` (`BwrapLoginEgressTest` keeps passing)
- **Acceptance criteria from step 2's review** (decided 2026-12-16, PR #240; step 2 starts no proxy in any mode,
  so neither case can happen before this step):
  - Step 2's end check (`teamlib/keyroute.py::end_check`) runs on the final bot environment and the wrapped argv
    that the bwrap start builds, not only on what `execute` passes on stdin: its `PATH`, the key proxy's address
    and the relay command included.
  - The key proxy starts only after its address is checked, and any refusal after the proxy start stops that
    proxy before the run ends, so no refused run leaves a proxy holding a key.
  - Tests: `test_the_end_check_sees_the_bwrap_environment_and_wrapped_argv` (a protected value in bwrap's `PATH`,
    in the proxy address and in the relay command each refuses the run, the place named);
    `test_the_key_proxy_starts_only_after_its_address_is_checked`;
    `test_a_refusal_after_the_key_proxy_start_stops_the_proxy` (no key proxy process and no `key.sock` after it).
- **Proves:** G1 in bwrap mode, within the limits of a shared host (see Risks).
- **Review class:** security. **Size:** M.

**Step 5: Codex wiring.** This step depends on step 3.

- **Files:** `teamlib/run.py::prepare_argv` (a `-c openai_base_url=...` override) or `teamlib/run.py::stage_run`
  (a step that writes `/bot/home/.codex/config.toml`), whichever step 3 found working, plus `config.ini`
  `[runner.codex] auth`, if `CODEX_API_KEY` is the name `exec` reads.
- **Tests first:** in `tests/test_run_prepare.py`:
  - `test_a_routed_codex_run_points_its_base_url_at_the_key_proxy`
  - `test_with_the_switch_off_a_codex_run_keeps_its_command_unchanged`
- **Proves:** that Codex calls go through `:8080`.
- **Threat model** (decided 2026-12-17, after three review rounds on #242): the routed command's options are the
  owner's configuration, not a boundary. Codex's option surface (`-c`, `--profile`, `--ignore-user-config`,
  `env CODEX_HOME=`, and more with each version) cannot be closed by a list. The boundary is one check before
  either proxy starts: no model or login host of the runner (its route's host, `EGRESS_NEEDS` by its boxed CLI,
  its `[egress] needs.<runner>`) is on the run's `:3128` list, exactly or by suffix, from `[egress] allow`, a
  needs entry or a decided `Egress:` host. The bot holds only its dummy, so a routed command that bypasses the
  base URL reaches only a refused connection carrying a dummy: it fails closed. The run's config line and the
  effort-only `-c` rule stay as early messages; no further option checks. The runner's CLI is the one of its boxed
  command (`[runner.X] command`), not `host_command`.
- **Review class:** security. **Size:** S.

### Wave 3

**Step 6: `team doctor`.**

- **Files:** `teamlib/status.py::cmd_doctor` and `bwrap_doctor`, and new `tests/test_doctor_key_proxy.py`.
- **What it adds:** with `[egress] keys = proxy`, one line for each runner a bot uses:
  - `ok <runner>: key proxy (route <prefix>)`
  - an item to fix `<runner>: no key route; its runs are refused while [egress] keys = proxy` (decision 2), and
    the same for `auth = login` and for a Claude runner with only `CLAUDE_CODE_OAUTH_TOKEN` stored (decision 6)
  - an item to fix when `[egress] key_proxy` is empty or refused
  - an item to fix with `mode = container`, until step 11
- **Tests first:**
  - `test_doctor_names_a_runner_without_a_route_as_an_item_to_fix`
  - `test_doctor_names_a_claude_with_only_a_token`
  - `test_doctor_checks_key_proxy_like_the_egress_proxy`
  - `test_doctor_is_silent_on_keys_with_the_switch_off`
- **Proves:** a team sees, before a run, which of its runners would be refused and why.
- **Review class:** standard. **Size:** S.

**Step 7: records.**

- **Files:**
  - `teamlib/run.py::stage_run`: run.json gets `egress.keys = proxy | bot` (decision 7).
  - `teamlib/run.py`: a run whose key proxy logged `request cap N reached` is marked `over_budget = requests
    N/N`, like `per_run` today, so its flow waits for the lead, and `team run` says
    `team: <bot> is over-budget: N/N requests in this run (requests_per_run)` instead of today's tokens wording;
    `limit_hit` does not take its `429` for a usage
    limit, so no fallback runner is tried.
  - `teamlib/engine.py::egress_report`: `team result` adds a count of model calls and of refused ones.
  - No receipt change: the signed `runs[].egress.keys` waits for the next schema change, together with the
    tool-result digests of 0.3.0 (spec PR #233), so receipts change once (decision 7).
  - new `tests/test_key_proxy_records.py`.
- **Tests first:**
  - `test_run_json_says_where_the_key_was`
  - `test_team_result_counts_model_calls_masked`
  - `test_a_request_cap_is_marked_over_budget_and_is_no_usage_limit`
  - `test_receipts_are_unchanged_by_the_key_proxy` (the golden receipts in `tests/golden/` stay byte for byte);
    later `test_a_routed_run_names_its_route_host`: the format stays, a routed run names its route's host
- **Proves:** each run's record says where its model key was, a capped run stops its flow without a fallback, and
  `team result` shows the calls without a key.
- **Review class:** standard. **Size:** S.

**Step 8: leak audit, bwrap.**

- **Files:** new `tests/test_key_proxy_leaks.py`.
- **Tests first:** one marker key must not appear in:
  - the bot's storage, `output.log`, `run.json`, `result.json` and both proxy logs;
  - the bwrap sandboxes' argv;
  - an archived bot (`team bot reset`).

  `test_a_bot_printing_its_dummy_key_is_harmless_and_masked`,
  `test_a_routed_run_on_a_box_used_with_keys_bot_is_refused_until_reset`. Step 11 adds the container cases to
  this module.
- **The repository the bot gets** (decided 2026-12-15, PR #240): step 2's end check covers everything `team` hands
  the bot except the repository bundle (`in/repo.bundle`). A real key committed in the task's repository is this
  step's case: a test commits the marker key into the repository and checks that the audit names it.
- **A box used with `keys = bot`** (decided by Claude 2026-12-17, T-27): a bot's persistent box (`env/MEMBER/box`,
  mounted at `/bot`) and the team prefix outlive runs, so a key a CLI stored there during a `keys = bot` run stays
  readable after the switch goes on. With the switch on, a routed run on a box that has not been reset since it
  last ran with `keys = bot` is refused, and the refusal names the reset command (`team bot reset MEMBER`); the
  box is not scanned for key shapes. The code comes with this step; its test is
  `test_a_routed_run_on_a_box_used_with_keys_bot_is_refused_until_reset` above.
- **Proves:** that the real value has no sink outside the key proxy process.
- **Review class:** security. **Size:** S.

**Step 9: documents and setup, for bwrap.**

It merges last in wave 3: it describes the doctor lines of step 6 and the records of step 7.

- **Files:**
  - `docs/DESIGN.md` ("Egress", "Bubblewrap", "Keys")
  - `.agents/team/config.ini` (`[egress] keys`, `[egress] key_proxy`, `[budget] requests_per_run` and
    `[runner.X] key_route` comments)
  - `catalog/tools/egress-proxy/README.md` (replacing the "subscription logins" reason; the two files)
  - `CHANGELOG.md`
  - `docs/ROADMAP.md`
  - `INSTALL.md`, where it copies `egress_proxy.py`: with the switch on, `key_proxy.py` is copied too
  - an upgrade note `.agents/upgrade/<next>.md`: nothing changes until a team sets the switch
- **Tests first:**
  - `tests/test_readme_claims.py` and the release-notes test of that version
  - `test_upgrade_<next>`: a team with the switch on and no `key_proxy.py` copy is named
- **Proves:** the documents, the shipped config and an upgraded team describe and run the key proxy as built.
- **Done** (2026-12-17, T-34): `docs/DESIGN.md` (sections 2 and 6), the comments of `.agents/team/config.ini` (no
  value changed, the switch stays off), the tool's `README.md`, `INSTALL.md`, `docs/ROADMAP.md`, `CHANGELOG.md`
  under `[Unreleased]` and the upgrade note `.agents/upgrade/0.2.4.md`, a release entry without steps (no version
  bump: the 0.2.4 release is a task of its own). Tests: `tests/test_upgrade_0_2_4.py`, `KeyProxyClaimsTest` in
  `tests/test_readme_claims.py` and `KeyProxyEntryTest` in `tests/test_release_notes.py`. No code in teamlib.
- **Review class:** security, not standard as planned: the gate counts `.agents/team/config.ini` and
  `.agents/upgrade/` as host-executed configuration. **Size:** M.

### Wave 4

**Step 10: trial on bwrap (the bench).**

- **Files:** none in code. A report in the task's `out/`.
- **Method:**
  - On the bench, with `[egress] keys = proxy`, check from inside the bot:
    - `env` holds no real key and no OAuth token;
    - a host off the list fails, also a model or login host (decision 4);
    - one Claude Code and one Codex model call succeed through `:8080`.
  - Then one worker and one review bot for a week against stage 1, measuring the numbers of "Cost per run" and
    the requests per run, which sets a sane `requests_per_run`.
  - The stage-1 `needs.<runner>` lists are checked on the way.
- **Exit:** the numbers recorded; a report for the lead on whether to go on to the container steps as planned.
- **Review class:** analysis. **Size:** M.

### Wave 5

**Step 11: container mode wiring.**

- **Files:**
  - `teamlib/engine.py::egress_up`: a second container `wouf-<run>-key` from `key_proxy.py` on the team image,
    under `HARDEN`, `--read-only` and `--ulimit core=0`, joined to `-in` and `-out`, started attached with `-i`
    and held by the supervisor, keys written first; `--key-port 8080` bound to its address on `-in` only, never
    on `-out`; `--route` and `--max-requests` arguments. The bot reaches it by the name `key-proxy`.
  - `teamlib/engine.py::box_command`: the base URL as `-e`; the dummy key goes on the bot's stdin with the other
    keys (step 2's split), so that the container configuration holds no key shape at all.
  - `teamlib/engine.py::egress_end` and `egress_clean`: also the key container, its stdin closed first.
  - `teamlib/run.py`: lifts step 2's refusal of `mode = container` with the switch on.
  - `teamlib/status.py::cmd_doctor` and `tests/test_doctor_key_proxy.py`: drops step 6's item for `mode =
    container`, and checks the key container's image and engine as for the egress proxy.
  - The lines step 9 wrote for bwrap only: `docs/DESIGN.md` ("Egress", "Keys"), `.agents/team/config.ini`
    (`[egress] keys` comment), `CHANGELOG.md` and the upgrade note of that release.
  - `tests/test_egress_run.py`: a new class `KeyProxyTest`; the fake engine `FAKE` already records the bot's
    start stdin (`start-stdin`) and must also record the key container's. `tests/test_key_proxy_leaks.py`: the
    container cases (the fake engine's recorded argv and env).
- **Tests first:**
  - `test_the_bot_gets_the_base_url_and_a_dummy_and_never_the_real_key` (stdin, `-e` and run.json)
  - `test_the_key_container_gets_the_real_key_on_stdin_never_in_argv_or_env`
  - `test_the_key_port_binds_the_internal_network_only`
  - `test_a_killed_supervisor_ends_the_key_container_by_its_stdin`
  - `test_a_leftover_key_container_is_cleaned_like_the_egress_proxy`
  - `test_doctor_no_longer_names_container_mode_with_the_switch_on`
  - `test_without_the_switch_every_egress_call_is_unchanged`, which compares the recorded engine calls with
    today's
  - the container cases of the leak audit
- **Proves:** G1 in container mode, with today's clean-up kept.
- **Review class:** security. **Size:** M.

### Wave 6

**Step 12: trial on Podman and Docker.**

- **Files:** none in code. A report in the task's `out/`.
- **Method:** the spec's topology smoke test on rootless Podman (netavark, aardvark-dns 1.11.0 or newer) and on
  Docker with the CVE fix, with the key container; the checks of step 10 from inside the bot; the attached start
  on a remote `ssh://` engine, and that a dropped SSH link ends the key container.
- **Exit:** the numbers recorded, and a decision on making the key proxy the default under `egress` (see "Still
  open").
- **Review class:** analysis. **Size:** M.

### Spike: subscription logins

- **Question:** can the key proxy hold, and refresh, a subscription login for each CLI, so that the box holds no
  OAuth token? This covers Claude Code's login in `/bot/home`, its `CLAUDE_CODE_OAUTH_TOKEN`, and Codex's
  `auth.json` under `CODEX_HOME`.
- **Method:**
  1. Use a throwaway box and a test subscription account provided by the owner. Read the subscription's terms on
     proxying, and record what they say.
  2. Log in once, then point the base URL at a local recording server, as in step 3, to see the header form and
     the token refresh calls.
  3. Move the token file out of the box into a proxy that replaces the bearer and does the refresh grant itself.
     Leave a dummy file in the box.
  4. Run model calls across at least one token expiry.
- **Exit criteria:** for each CLI, one of:
  - works with refresh, with no token in the box;
  - works until expiry, then needs `team bot login` again;
  - not feasible, or not allowed by the terms.

  The spike is time-boxed to two working days, and no code is merged from it.
- **No promise:** whatever the outcome, subscription runs keep today's behaviour with the switch off (token in the
  box, hosts on `:3128`), and are refused with it on (decision 6), until a separate decision.
- **Review class:** analysis. **Size:** S.

## Risks

- **The key proxy spends the key.** Through `:8080` the bot can make any call under the allowed path prefixes:
  uploads, batch jobs, other models of the same account. The proxy narrows this to the path prefixes from step 3,
  `GET` and `POST`, and the request cap per run (decision 5). It cannot judge intent, and a request cap does not
  bound tokens per request. Use a separate API key for the bots, with a spending limit at the provider (not
  checked here, and the owner's choice).
- **Logs.** The proxy logs no header, query or body. The bwrap logs go through `proxy_down` with the run's masks,
  the container log through `put` (masked, with the real value registered on the lead's side). A crash traceback
  prints no local variables by default, but an exception message could quote a header line. Step 1 tests this,
  and the logs are masked either way.
- **The upstream's own answers** (decided 2026-12-15, PR #239). The upstream is the route's public API host over
  verified TLS and already holds the key, so it is trusted for its own answers. The key proxy still masks an
  echoed key as defence in depth: a `2xx` answer streams with a fixed-length tail (the longest form of a key the
  mask matches, minus one byte, held whatever the content, so the stream's timing tells nothing about key
  prefixes; the end of a streamed event waits for the next read or the end); a non-`2xx` body up to
  64 KiB is masked on its decoded JSON strings (values and member names), or on its raw bytes if it is not JSON;
  a longer or undecodable one is replaced by the proxy's own JSON with the status, `retry-after` and
  `x-should-retry`. An encoding only a misbehaving upstream would produce is a documented limit, not a blocker.
- **Crash dumps.** Neither mode limits core dumps today: `HARDEN` has no `--ulimit core=0`, and nothing in the
  proxy tool or `teamlib/bwrap.py` sets `RLIMIT_CORE`. A host that collects core dumps centrally
  (systemd-coredump) would store the key. Step 1 makes the key proxy set `RLIMIT_CORE` to 0 itself
  (`resource.setrlimit`, both modes, test `test_the_key_listener_sets_no_core_dumps`), and step 11 adds
  `--ulimit core=0` to the key container.
- **The proxy process's environment.** The keys arrive on stdin and never as variables, so `podman inspect` and
  `/proc/<pid>/environ` show none. They do sit in the process's memory.
- **bwrap's shared host.** The key proxy runs as the human's own user. Any other process of that user can,
  depending on the `ptrace` scope, read its memory or connect to `key.sock` (mode `0600`, same user) and spend the
  key while the run lasts. The bot cannot read the proxy's memory: it has its own PID namespace. It can open
  `key.sock` directly as well as through the relay, since the relay runs inside its sandbox and `/run/wouf` is
  mounted there; that is the same access the relay gives, the key's use, never its value. bwrap mode moves the key
  out of the bot, not out of the user's account. bwrap comes first (decision 8), so this is the limit of the first
  release.
- **The key port on `-out`.** Today's egress proxy container listens on `*`, which includes `-out`, where the host
  and other containers on that bridge may reach it. `:3128` only exposes an allowlist there, but `:8080` would
  expose the key. Step 11 binds the key port to the `-in` address only and tests it.
- **DNS and rebinding.**
  - **In the bot:** without the key, a DNS channel carries data but no key. G1 does not rely on the engine
    versions; G2 does.
  - **In the proxy:** upstream names are resolved once and checked public, and TLS with SNI and certificate checks
    stops a rebind to another address.
- **Engine versions.** The check stays as it is: aardvark-dns 1.11.0 or newer and netavark, or Moby with the
  CVE-2024-29018 fix (`teamlib/engine.py::egress_engine_check`). The key proxy adds no engine requirement. The
  attached start (`start -ai`) must be checked on both engines and on a remote `ssh://` host in step 12.
- **Failure and clean-up after a crash.** In bwrap the lifeline ends both proxies when the supervisor's end of
  their stdin closes (step 4). In container mode `egress_clean` removes a dead run's containers at the next egress
  run or with `team doctor --clean`; until then a leftover key container would still hold the key, so step 11
  makes its stdin EOF end it, and a killed supervisor ends it at once. A remote engine whose SSH link drops closes
  that stdin too; step 12 checks it.
- **Refusals block work.** With the switch on, a runner without a route, a login runner and a Claude runner with
  only a token are refused (decisions 2 and 6). A flow whose fallback runner is such a runner stops there instead
  of falling back. `team doctor` names these before a run (step 6), and the switch is off until the trial.
- **Fewer hosts on `:3128`.** Routed runs lose their runner's model and login hosts there (decision 4). A CLI that
  needs a login or telemetry host to start would fail; step 3 checks this before step 2's list is relied on, and
  step 10 confirms it in real runs.
- **Budget stops.** Today's budget stops only between runs (`teamlib/engine.py::budget_skip`). The request cap
  stops a run mid-way with `429`. The CLI then fails or retries, and the run ends as a failure. Step 7 marks it
  over budget and keeps `limit_hit` from taking it for a usage limit, so the flow waits for the lead instead of
  switching to the fallback runner.
- **What masking must still cover.** The real value is registered on the lead's side for the proxy logs, `run.log`
  and `team result`. Connector keys stay in the bot with today's masking. Some CLIs echo the dummy, which is
  harmless, but it stays in `WOUF_MASK`, so a run never shows a key shape. The key-shape patterns in
  `teamlib/core.py::mask_secrets` must not match the dummy format, or every log line that has it is masked. Step 8
  tests this.
- **The project's copy of the key proxy.** The key code runs from `[egress] key_proxy`, a file in the project. A
  tampered copy holds the real key. The same rule as for `[egress] proxy` keeps it a regular file in the project,
  and as a file of its own it is small enough to compare with the catalog's (decision 3). Its content is not
  pinned, which is the same as today's `:3128` trust, but with more at stake.

## Cost per run

There is no bench of egress runs in the repository, and none of the numbers below was measured on a real engine
or sandbox (`tests/test_egress_run.py` uses a fake engine). Numbers taken from the code are marked so. Everything
else is an estimate for steps 10 and 12 to replace.

| | bwrap mode (first) | Container mode (after) |
| --- | --- | --- |
| Starts | Stage 1 already starts the egress proxy sandbox. The key proxy is a second sandbox process sharing the network (decision 3), plus a second relay in the bot (estimate: one more Python start, well under a second). Waits today: proxy up to 20 s (`PROXY_WAIT`), relay up to 10 s (`RELAY`), code | Stage 1 already starts the egress proxy container. The key proxy is a second container on the team image (decision 3), capped like the first (0.5 CPU, 256 MB, `egress_up`, code); one more container start (estimate) |
| Network creates | None | Two creates and two removes, already in stage 1. The key proxy adds none (code) |
| Engine calls | None | Stage 1 makes about 19 engine calls for each run beyond the bot's own: version check 1, leftover scan 2, `egress_up` 10 or more, `egress_end` 6 (counted from code). The key container adds about 5: create, network connect, attached start, stop, remove (estimate). With `ssh://` each call is its own round trip; the warm run without egress takes "at most three" (CHANGELOG 0.2.2) |
| Latency for each model call | One local hop plus the relay over a Unix socket, under 1 ms each (estimate). A new upstream TCP and TLS handshake if the proxy does not keep connections: 2 to 3 round trips to the API, about 30 to 300 ms depending on the host's location (estimate). Model calls take seconds, so with one kept-alive connection for each route the extra is under 5 % (estimate) | The same without the relay |
| Log volume | One line for each model call, about 130 bytes (estimate, by analogy with today's `:3128` line of about 105 bytes in the tool README). For 50 to 500 calls a run, that is about 7 to 65 KB (estimate); the request cap bounds it | The same |
| Memory | Uncapped unless a systemd user scope works (DESIGN.md "Bubblewrap") | Inside the key container's cap. A streamed response is not buffered (step 1) |

## Decided (2026-12-14)

The owner left the key-proxy decisions to Claude (2026-12-04). Claude's answers to the plan's eight questions:

1. **Default:** a switch `[egress] keys = proxy`, off until the trial is done. The spec's rollout puts a trial
   before any default; a switch keeps every existing egress run as it is. (Step 2.)
2. **A runner without a key route while the switch is on:** the run is refused, with the reason. Whoever turns the
   switch on asks for "no real key in the bot"; a quiet fallback would break that promise. With the switch off,
   nothing changes. (Steps 2 and 6.)
3. **Where the key listener lives:** a separate `key_proxy.py`. It holds the real keys, so it should be reviewable
   and testable apart from the allowlist; the setup copies two files instead of one. (Steps 1, 2, 4, 9 and 11.)
4. **Model API and login hosts on the `:3128` list of routed API-key runs:** removed. The bot has no key for them,
   so they would only be one more way out. (Step 2; checked in steps 3 and 10.)
5. **Budget stop in the proxy:** a request cap per run first. It is simple and needs no parsing of vendor usage
   fields; a token cap can follow once the trial shows the numbers. (Steps 1, 2 and 7.)
6. **Claude with both an OAuth token and an API key, switch on:** the API key through the proxy, and the OAuth
   token is not passed into the bot. Only a token: refused as in 2, until the login spike shows a way. (Steps 2
   and 6.)
7. **Where the key was:** run.json and `team result` now. The signed field `runs[].egress.keys` goes into the next
   schema change, together with the tool-result digests of 0.3.0 (spec PR #233), so receipts change once.
   (Step 7.)
8. **Order of the modes:** bwrap first, container after. The bench, the trial host, runs bwrap; a trial on the
   mode in use gives real numbers. Step 2 (the shared split of keys) stays first. (Steps 4 and 10 before steps
   11 and 12.)

### Still open

- **The default after the trials.** Decision 1 keeps the switch off until the trial is done; whether it then
  becomes the default under `egress` needs the numbers of steps 10 and 12, so it is decided after step 12.
- **A token cap.** Decision 5 starts with a request cap; whether a token cap follows depends on the requests and
  tokens per run that step 10 records.
- **Subscription logins.** Decision 6 refuses a token-only Claude with the switch on; whether a login can work
  behind the proxy is the spike's question, with no promise.
- **Codex's base URL and key name.** Which of `-c openai_base_url=`, the user config, `CODEX_API_KEY` and
  `OPENAI_API_KEY` work in `codex exec` is a fact for step 3 to establish, not a choice; step 5 follows it.

## Sources

Code, at main `9699ab5`:

- `teamlib/engine.py`: `egress_spec`, `egress_up`, `egress_end`, `egress_clean`, `egress_report`,
  `egress_engine_check`, `egress_prepare`, `egress_needs`, `EGRESS_NEEDS`, `EGRESS_ENV`, `box_ready`,
  `box_command`, `budget_caps`, `budget_skip`, `over_run`, `uses_login`, `bot_command`
- `teamlib/flow.py`: `EGRESS_LINE`, `brief_egress`, `egress_decided`, `egress_private`, `prepare_egress`,
  `flow_step`
- `teamlib/run.py`: `prepare`, `prepare_model`, `prepare_argv`, `stage_run`, `execute`, `attach`, `collect`,
  `limit_hit`
- `teamlib/bwrap.py`: `proxy_argv`, `proxy_up`, `proxy_down`, `egress_stage`, `egress_launch`, `RELAY`,
  `LIFELINE`, `BOT_PROXY`, `login_proxy`, `login`, `in_box`, `build_lines`
- `teamlib/core.py`: `egress_proxy_file`, `egress_proxy_text`, `HARDEN`, `register`, `register_stored`,
  `mask_secrets`
- `teamlib/status.py`: `cmd_doctor`, `bwrap_doctor`
- `teamlib/evidence.py`: `egress_mode`, `egress_summary`, `run_record`
- `teamlib/receipt.py`: `check_runs`, `EGRESS_KEYS`, `EGRESS_MODES`
- `catalog/tools/egress-proxy/egress_proxy.py`: `Proxy`, `Relay`, `address_refusal`, `parse_private`; and its
  [README](../../catalog/tools/egress-proxy/README.md)
- Documents: [DESIGN.md](../DESIGN.md), "Egress", "Bubblewrap", "Keys"; `CHANGELOG.md` 0.2.2 and 0.2.3;
  `.agents/team/config.ini` `[egress]`, `[runner.claude]`, `[runner.codex]` and `[budget]`

Vendor documents, read 2026-12-14. Direct fetches were refused in the worker's sandbox, so "checked" means read
in search excerpts of the official page, not the whole page:

- Claude Code, LLM gateway (`ANTHROPIC_BASE_URL` with `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`):
  <https://code.claude.com/docs/en/llm-gateway-connect>. Checked in an excerpt.
- Claude Code environment variables: <https://code.claude.com/docs/en/env-vars>. Unverified: the fetch was
  refused.
- Codex, advanced configuration (`openai_base_url`, project-local config ignored, `model_providers.<id>` with
  `base_url` and `env_key`): <https://developers.openai.com/codex/config-advanced>. Checked in an excerpt.
- Codex configuration reference: <https://developers.openai.com/codex/config-reference>. Checked in an excerpt.
- Codex non-interactive mode (`CODEX_API_KEY` for `codex exec`): <https://developers.openai.com/codex/noninteractive>.
  Checked in an excerpt.
- Codex authentication (`codex login --with-api-key`, `~/.codex/auth.json`): <https://developers.openai.com/codex/auth>.
  Checked in an excerpt.
- An `OPENAI_BASE_URL` variable for Codex: unverified. No official page found.
- The spec's sources [S1] to [S8] (aardvark-dns 1.11.0, Moby GHSA-mq39-4gv4-mvpx / CVE-2024-29018, Podman
  network options) were not read again for this plan.
