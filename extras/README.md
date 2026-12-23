# Extras

Optional examples a team may copy: bots, connectors, skills and tools. They are outside the pack. Nothing in `.agents/` loads this folder, no release archive holds it, and a team works the same without it. Copy what you need, read it, adapt it.

Each table says from which WOUF release an entry works and whether using it calls a service outside your own machines. "no" means the entry itself calls nothing outside; the note after it names what it still fetches or reaches.

## Bots (`bots/`)

Example bot declarations. `.agents/bin/team bot add ID --from extras` copies `bots/ID.md` into `team/bots/` as proposed; the human's yes makes it active. A bot that names a connector needs that connector in `team/connectors/` (next table).

| Entry | What it is | Works with WOUF from | Calls an outside service |
| --- | --- | --- | --- |
| [ops](bots/ops.md) | Runs routines: change-checks, daily digests, board hygiene, log and routine audits | 0.2.6 | no |
| [research](bots/research.md) | Finds, checks and summarises information with sources; names the context7 connector | 0.2.6 | no: its connector does |
| [tester](bots/tester.md) | Tests what the worker built: failing tests first, test suites, web apps; names the playwright connector | 0.2.6 | no |
| [writer](bots/writer.md) | Writes and edits texts in the team's tone: documentation, drafts, release notes | 0.2.6 | no |

## Connectors (`connectors/`)

Example connectors (MCP servers), one Markdown file each; [connectors/README.md](connectors/README.md) explains the format and how one is turned on. To use one, copy it into the team: `cp extras/connectors/<name>.md .agents/team/connectors/`. A connector is read there alone.

| Entry | What it is | Works with WOUF from | Calls an outside service |
| --- | --- | --- | --- |
| [context7](connectors/context7.md) | Current documentation and code examples for libraries and frameworks | 0.2.6 | yes: `mcp.context7.com`, every query goes there |
| [github](connectors/github.md) | GitHub's hosted MCP server: issues, pull requests, files, workflow runs, as far as the token allows | 0.2.6 | yes: `api.githubcopilot.com`, with the bot's `GITHUB_TOKEN` |
| [memory](connectors/memory.md) | A persistent note store in the bot's own storage | 0.2.6 | no: the image build fetches its pinned npm package |
| [playwright](connectors/playwright.md) | A headless browser inside the bot's sandbox | 0.2.6 | no: the image build fetches its pinned npm packages, and the browser reaches what the sandbox's network allows |

## Skills (`skills/`)

Playbooks for running a small sovereign platform with coding agents. They use placeholders (`<project>`, `<zone>`, documentation IP ranges), never real values. To use one, copy its folder into the team's skills: `cp -r extras/skills/<name> .agents/team/skills/`.

| Entry | What it is | Works with WOUF from | Calls an outside service |
| --- | --- | --- | --- |
| [openstack-cloud](skills/openstack-cloud/SKILL.md) | Servers, networks, volumes or object storage on an OpenStack cloud with OpenTofu | 0.2.6 | no: a text; the cloud it describes is yours |
| [knot-dnssec](skills/knot-dnssec/SKILL.md) | Own authoritative name servers with Knot DNS and automatic DNSSEC | 0.2.6 | no |
| [dns-cutover](skills/dns-cutover/SKILL.md) | Moving a zone to new name servers without SERVFAIL (glue, DS, NS order) | 0.2.6 | no |
| [postgres-dual-backup](skills/postgres-dual-backup/SKILL.md) | pgBackRest PITR plus age-encrypted dumps, pruning, restore drill | 0.2.6 | no |
| [sops-secrets](skills/sops-secrets/SKILL.md) | Any work that touches secrets: store, SOPS + age, wrappers, rotation | 0.2.6 | no |
| [project-starter](skills/project-starter/SKILL.md) | Starting a project: agent setup, stack evaluation, setup order | 0.2.6 | no |

## Tools (`tools/`)

To use one, copy its folder anywhere (for example `cp -r extras/tools/hub ~/tools/`) and follow its README. hub and control-mcp are standalone; companion needs the WOUF pack beside the team folder (for its secret patterns). All need only Python 3.9+ (control-mcp reads TOML: Python 3.11+, or `pip install tomli`; its server also needs the MCP SDK from its `requirements.txt`); optional packages are named in their READMEs.

| Entry | What it is | Works with WOUF from | Calls an outside service |
| --- | --- | --- | --- |
| [companion](tools/companion/README.md) | A read-only cockpit for a team folder (phase gates, task waves, bots, federation, log), live over server-sent events, and a single-file showcase export | 0.2.6 | no |
| [hub](tools/hub/README.md) | A knowledge hub: SQLite full-text search over notes, decisions and documents, plus work claims and handoffs between agents | 0.2.6 | no |
| [control-mcp](tools/control-mcp/README.md) | A template MCP server that lets an agent run only allow-listed actions, with approvals and an audit log | 0.2.6 | no: it runs the actions you allow |
| [local-runner](tools/local-runner/README.md) | Check a local model server and generate a Codex runner section | 0.2.6 | no: it asks the model server you name |

The manual of the egress proxy and the key proxy, which ship in the pack (`.agents/tools/`), is [docs/EGRESS-PROXY.md](../docs/EGRESS-PROXY.md).

## Tests

`tests/test_extras.py` checks this folder (the tables above, skill frontmatter, no private values, Markdown form) and skips when the folder is absent. The tools' own tests run in their own CI job, not in the pack suite: `WOUF_EXTRAS_TOOLS=1 python3 -m unittest tests.test_extras` from the repository root. Tests that need an optional package are skipped with the reason.
