# Models behind your own door

This page is for a team that may not use a vendor's consumer login and reaches its model through the organisation's model gateway, through a cloud provider's endpoint or on its own servers, each also inside an office network. This is how you can set it up. It is a starting point for the organisation's own assessment, not a compliance, legal or sovereignty guarantee. Which model, which provider and which region the organisation may use is its own decision; WOUF does not make it.

## How to read this page

- Each way has a config block for `.agents/team/config.ini`: the lines to set in the `[environment]`, `[runner.<runner>]` and `[egress]` sections, on top of the shipped file. Words in angle brackets, such as `<region>` or `<model id>`, are placeholders for your own values; the page never names a real account, host or model version.
- Every block on this page is read by `tests/test_guide_models.py`, with stand-in values for the placeholders, and loaded through WOUF's own checks: the config reader, the check of a run's host list, the key route and `team doctor` with a stand-in CLI. A block the code would refuse fails that test, and so does a block that puts a model host on the open list of a routed run, uses a login where a key route is meant, or sets `network = bridge`. No test calls a real endpoint.
- What the page says about a vendor's CLI or service was read on the vendor's own pages on 2026-12-24. Vendors change their pages: [Sources](https://wouf.dev/docs-sources.md) lists each page with its address and that date, under "Models behind your own door". Check them again before you rely on them.
- Each section ends with whether its way was run against a real endpoint.
- The record named below is the landing attestation of a landed change, and the check with your own list of destinations is described in [Your own list of destinations](https://github.com/vaiev/wouf/blob/main/docs/RECEIPTS.md#your-own-list-of-destinations).

## Through your gateway

The organisation runs a model gateway on its own network, and the agent CLI reaches it through WOUF's key proxy. The bot gets a stand-in key and the key proxy's address; the real token for the gateway stays in the key proxy, and the egress proxy never gets the gateway's address. This needs `mode = bwrap`; container mode has no key proxy yet.

For a gateway that speaks the Anthropic Messages format, Claude Code is the CLI:

```ini
[environment]
mode = bwrap
network = egress

[runner.claude]
auth = ANTHROPIC_API_KEY
key_route = prefix=/gateway host=<gateway address>:<port> header=x-api-key key=ANTHROPIC_API_KEY dummy=ANTHROPIC_API_KEY base_url=ANTHROPIC_BASE_URL paths=/v1/messages
command = env CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 claude -p {prompt} --permission-mode auto
strong = <model id>
light = <model id>

[egress]
keys = proxy
private = <gateway address>:<port>
key_ca = <gateway CA file>
```

For a gateway that speaks the OpenAI Responses API, Codex CLI is the CLI:

```ini
[environment]
mode = bwrap
network = egress

[runner.codex]
auth = OPENAI_API_KEY
key_route = prefix=/gateway host=<gateway address>:<port> header=authorization key=OPENAI_API_KEY dummy=CODEX_API_KEY paths=/v1/responses
strong = <model id>
light = <model id>

[egress]
keys = proxy
private = <gateway address>:<port>
key_ca = <gateway CA file>
```

- `<gateway address>:<port>` is a literal private address and one port, written the same in `key_route` and in `[egress] private`; WOUF refuses a route whose pair is missing there. A host name of your own network is refused, except the two container host aliases `host.docker.internal` and `host.containers.internal`: write the address. `<gateway CA file>` is a file in the project, outside `.agents/team/env` and the logs, with the one CA certificate the gateway's certificate is signed with; a gateway without TLS is refused.
- Store the gateway's token under the route's key name, in your own terminal: `.agents/bin/secret set ANTHROPIC_API_KEY` or `.agents/bin/secret set OPENAI_API_KEY`. WOUF hands the bot a stand-in under the dummy's name and the key proxy puts the real token into the header the route names (`x-api-key`, or `authorization` as a bearer token).
- What WOUF sets for each run: for Claude Code, `ANTHROPIC_BASE_URL` (the key proxy's address) and `ANTHROPIC_API_KEY` (the stand-in). For Codex CLI, `CODEX_API_KEY` (the stand-in) and the key proxy's address in a Codex config made for the run.
- Claude Code's documentation says: set the gateway's address in `ANTHROPIC_BASE_URL`; `ANTHROPIC_API_KEY` goes in the `x-api-key` header; set `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` beside it, which also turns off automatic updates. The gateway serves `/v1/messages`.
- Codex's documentation says that `openai_base_url` changes the address of its built-in `openai` provider. WOUF's route for Codex passes only `/v1/responses`, so the gateway has to serve that path.
- `strong` and `light` name the models the gateway offers; leave `mid` empty to run mid on strong.
- A gateway reached under a public host name takes the same lines with `host=<gateway host name>` in the route and without `private` and `key_ca`; WOUF then checks the gateway's certificate against the system's CAs only.

What the record then shows: for such a run, no public host for the route, and one private connection. A check with your own list passes it only with the line `private allowed`. A run routed to a public gateway name shows that name.

What it cannot show: where the gateway sent the calls on, which model answered, and what the gateway kept. A private host can pass traffic on; only the gateway's own log says where, and that log is the organisation's second record.

Run against a real endpoint: no.

## Claude Code on Amazon Bedrock

Claude Code has its own Bedrock mode. The key stays in the bot in this way: WOUF has no tested key route for Bedrock, so leave `[egress] keys` empty. With `keys = proxy` such a run is refused, because the built-in route of Claude Code takes `ANTHROPIC_API_KEY`, which this `auth` does not name.

```ini
[environment]
mode = bwrap
network = egress

[runner.claude]
auth = AWS_BEARER_TOKEN_BEDROCK
command = env CLAUDE_CODE_USE_BEDROCK=1 AWS_REGION=<region> ANTHROPIC_DEFAULT_OPUS_MODEL=<model id> ANTHROPIC_DEFAULT_HAIKU_MODEL=<model id> CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 claude -p {prompt} --permission-mode auto

[egress]
needs.claude = bedrock-runtime.<region>.amazonaws.com
```

- `CLAUDE_CODE_USE_BEDROCK=1` turns the Bedrock mode on. Claude Code takes the region from `AWS_REGION`, then `AWS_DEFAULT_REGION`, then the active AWS profile, and uses `us-east-1` when none is set; a box has no AWS profile, so set `AWS_REGION`.
- The key: Claude Code uses the default AWS credential chain, and authenticates with `AWS_BEARER_TOKEN_BEDROCK` when that is set. Store it in your own terminal with `.agents/bin/secret set AWS_BEARER_TOKEN_BEDROCK`; it reaches the bot as its run's key.
- The models: Claude Code's documentation says to pin a model version by setting `ANTHROPIC_DEFAULT_OPUS_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL` and `ANTHROPIC_DEFAULT_HAIKU_MODEL` to Bedrock model ids, and to pin them when the setup serves several users. The team writes the ids it chose in place of `<model id>`. WOUF's shipped `[runner.claude]` asks for the models `opus` and `haiku` by name, so set at least those two variables.
- Claude Code's documentation lists the prefixes of the inference profiles: `us-gov.`, `us.`, `eu.`, `apac.` and `global.`. A geographic profile (prefix such as `eu.`) lets AWS pick the processing region within that geography, a global profile any commercial region. AWS says that with cross-Region inference the prompts and results might move outside the source Region.
- The host: `needs.claude` replaces the built-in list of Claude Code, so the run reaches `bedrock-runtime.<region>.amazonaws.com` and not the vendor's own login hosts. Claude Code's documentation says its WebFetch tool still calls `api.anthropic.com` for a domain safety check unless the setting `skipWebFetchPreflight` is on; that call is refused here and shows in `egress.log`. WOUF has no setting that writes Claude Code's settings file in the box.

What the record then shows: `bedrock-runtime.<region>.amazonaws.com:443` as the host the run reached, and the count of refused attempts, not each one.

What it cannot show: WOUF's record names only the endpoint host and so does not say in which region a call was processed. The account's CloudTrail does (`additionalEventData.inferenceRegion`), which is the second record here. Nor does the record show which model answered, or under which account; and the bot holds its Bedrock key, so it could use it on any host its list allows.

Run against a real endpoint: no.

## Codex CLI with a model provider of its own

Codex CLI can send its calls to a model provider defined in its user config: an Azure deployment, or another endpoint that speaks the OpenAI Responses API. That config is `config.toml` in `CODEX_HOME`, which is `~/.codex` unless set. Codex ignores a provider in a project's own `.codex/config.toml`, so it cannot come from the repository.

How this meets the rule of a routed run: a Codex run through the key proxy allows only `-c model_reasoning_effort=<effort>` (the runner's effort setting) as a config override. WOUF refuses any other `-c`, `--config`, `--profile` or `-p`. Codex reads a Codex config made for the run, which holds only the key proxy's address. So a provider of Codex's own never applies to a routed run. It runs with the key in the bot: leave `[egress] keys` empty. With `keys = proxy` such a run is refused, because the built-in route of Codex takes `OPENAI_API_KEY`, which this `auth` does not name. An endpoint that speaks the Responses API at `/v1/responses` and takes a bearer token needs no provider of its own: use the key route of [Through your gateway](#through-your-gateway), which keeps the key out of the bot.

```ini
[environment]
mode = bwrap
network = egress

[runner.codex]
auth = AZURE_OPENAI_API_KEY
strong = <model id>
light = <model id>

[egress]
needs.codex = <project>.openai.azure.com
```

And Codex's user config, `.codex/config.toml` in the bot's home:

```toml
model_provider = "azure"

[model_providers.azure]
name = "Azure"
base_url = "https://<project>.openai.azure.com/openai"
env_key = "AZURE_OPENAI_API_KEY"
query_params = { api-version = "<api version>" }
wire_api = "responses"
```

- Codex's documentation names these keys: `model_provider`, the id of the provider to use (default `openai`); in `[model_providers.<id>]`, `base_url`, the provider's address; `env_key`, the variable that holds its key; `query_params`, added to each request; `wire_api`, where `responses` is the only value. Codex reserves the ids `openai`, `ollama`, `lmstudio`, `amazon-bedrock`, `amazon-bedrock-runtime` and `gcp` for its built-in providers: give your provider another id.
- The variable the CLI needs is the one `env_key` names. Store it in your own terminal with `.agents/bin/secret set AZURE_OPENAI_API_KEY`; `auth` names the same.
- Where the file goes: the bot's home is `/bot/home` in its box. In `bwrap` mode that is `.agents/team/env/<bot>/box/home` on your computer, so the file is `.agents/team/env/<bot>/box/home/.codex/config.toml`. WOUF has no setting that writes it, and no tested way to put it into a container's storage.
- `needs.codex` replaces the built-in list of Codex CLI, so the run reaches the provider's host and not the vendor's own login hosts.

What the record then shows: `<project>.openai.azure.com:443` as the host the run reached, and the count of refused attempts, not each one.

What it cannot show: which deployment or model answered, or where the provider processed the call. The bot holds the provider's key, so it could use it on any host its list allows.

Run against a real endpoint: no.

## An open model on your own server

An open model runs on a server of the team: on this computer or on a private address of the organisation's network. The bots reach it through the egress proxy's one exception for private addresses, `[egress] private`, and reach no public host for the model. The shipped `[runner.local]` is empty; here it is filled for Claude Code and a model server that answers the Anthropic Messages format at `/v1/messages`.

```ini
[environment]
mode = container
network = egress

[runner.local]
install = npm install -g @anthropic-ai/claude-code@{version}
version = <version>
command = env ANTHROPIC_BASE_URL=<server URL> CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 claude -p {prompt} --permission-mode auto
model_flag = --model
strong = <model id>
light = <model id>
auth = ANTHROPIC_AUTH_TOKEN

[egress]
private = host.docker.internal:<port>
needs.local = none
```

- `<server URL>` is the model server's URL as Claude Code calls it, with the host and port of the pair in `private`.
- Give the bots this runner with `runner: local` in their declaration, or `[team] runner = local`.
- This block is for container mode: in `bwrap` mode `team doctor` still asks to remove a filled `[runner.local]`.
- `host.docker.internal` and `host.containers.internal` are the two names WOUF accepts in `private` for the computer the containers run on (`HOST_ALIASES` in `.agents/bin/teamlib/flow.py`). For a server elsewhere on the network, write its literal private address and port in `private` and in `<server URL>`. The proxy lets exactly the pairs in `private` through and refuses every other private address.
- `needs.local = none` replaces the built-in list of the CLI with an empty one. Without it a run of this runner would also get Claude Code's own model and login hosts. Do not put the server's name there: it would open ordinary web ports to it beside the one pair in `private`.
- `version` is the version of Claude Code you checked, as in `[runner.claude]`.
- `auth = ANTHROPIC_AUTH_TOKEN`: Claude Code sends it as `Authorization: Bearer`. Store the token your server expects with `.agents/bin/secret set ANTHROPIC_AUTH_TOKEN`; it reaches the bot. With `[egress] keys = proxy` this runner is refused, because the built-in route of Claude Code takes `ANTHROPIC_API_KEY`. A server with TLS can take a key route instead, as in [Through your gateway](#through-your-gateway).

What the record then shows: no public host for the model, and the number of connections to private pairs. A check with your own list passes such a run only with the line `private allowed`.

What it cannot show: which private pair a connection went to, which model answered, and where the server sent anything on. A private host can pass traffic on.

Run against a real endpoint: no.

## In an office network

In an office network where nothing connects to the internet directly, name the office's outbound proxy as the parent. These lines go on top of each of the ways above, in its mode.

```ini
[environment]
network = egress

[egress]
parent = <office proxy>:<port>
```

- The egress proxy and the key proxy then reach every public host through the office's proxy and never directly; when it is down, refuses a tunnel or asks for a sign-in, the request is refused, with no fallback. A private pair is still dialled directly. `team doctor` tries one plain connection to the parent.
- `<office proxy>` is one host name or address and one port: a URL, a user or a second entry is refused.
- A sign-in at the office's proxy is not supported: run a local helper that signs in and name it as the parent.
- An office that inspects TLS: WOUF has no setting for it yet. The CLI in the box would need the office's CA, and so would the key proxy for a public host; WOUF puts neither there. Claude Code's documentation names `NODE_EXTRA_CA_CERTS`, the path of a CA file, for a custom CA; WOUF has no tested way to put that file into the box. WOUF has no tested way to give Codex CLI the office's CA.

What the record then shows: the same hosts as without the parent. Every connection to a public host also passes the office's proxy, and its log is a second record of the office's own.

What it cannot show: what the office's proxy did with a connection. With a parent, the office's proxy resolves the names, so refusing a listed public name that it resolves to an inside address is that proxy's job.

Run against a real endpoint: no.

## What is not here

- The Antigravity CLI: its install page names `GOOGLE_GEMINI_BASE_URL` for a Gemini-compatible endpoint, with its Gemini API key setup. WOUF has no key route for it and tested nothing, so this page has no recipe for it.
- A vendor whose CLI documentation does not confirm the setting, and any statement about a contract, a region or a class of data.
- The points that stay open in every way: the lead's own session runs outside the sandboxes and no proxy filters content. For public hosts, the egress proxy compares the CONNECT name with the visible server name in the TLS handshake (ClientHello SNI). For a host in `[egress] ech`, only the visible name is checked. The proxy cannot see the `Host` header inside the encrypted connection, so a client can still ask an approved host for another name there. See [Limits](https://wouf.dev/docs-limits.md).
