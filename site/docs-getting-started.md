# Getting started

## Install it

[Install](https://wouf.dev/docs-install.md) is the one page with the steps: what you need, three commands, and how to check the release yourself. It needs no AI.

An agent CLI, an AI assistant for the terminal, comes after that: the team's lead is a session of the one you use, signed in once. The same page has the sentence that lets it do the install for you.

## What the install adds

The pack is one folder, `.agents/`, copied without overwriting anything. `team setup` then asks one round of questions, each with a default: where the bots run, which agent CLI they use, the lead's name, how much it decides alone and your test command. It ends with `.agents/bin/team doctor`, which says what is still missing. One step stays yours: typing your key into your own terminal, so that no key ends up in a chat.

## `AGENTS.md` and adapters

Most agent CLIs read a file called `AGENTS.md` in the folder they start in. Setup adds one line at its end, or creates the file with it:

```text
This folder runs an agent team. Every agent session reads .agents/START.md first.
```

Some CLIs read their own file instead, so setup adds a small adapter:

- **Claude Code** reads `CLAUDE.md`: setup creates it with the single line `@AGENTS.md`, or adds that line at its end. With your yes the lead also lets the helpers run without prompts in `.claude/settings.json` and adds session hooks.
- **Gemini CLI** reads `GEMINI.md`: the lead adds the same line there.
- **Codex CLI, Antigravity, Grok Build, Cursor and GitHub Copilot** read `AGENTS.md` directly; nothing more to do.

So setup is a few added lines, not a single line for every CLI.

## Runners: which CLI runs the bots

The lead is your own session. The bots run a CLI too, headless, and each CLI is described once as a runner: a `[runner.<name>]` section in `.agents/team/config.ini`. The shipped runners are `claude`, `codex` and `agy`, plus an empty `local` section to fill in for a CLI that talks to a local model server.

A runner says how to install the CLI in the team image, how to start it in a container and on your computer, how to pass the model and the reasoning effort, and which environment variables carry its key or that it signs in with a subscription instead.

You can choose the CLI for the whole team, for one bot or for one run: "WOUF, use Codex for the worker." The commands in the shipped runners follow each CLI's documentation; check them against your versions.

## Tiers: which model

Bots ask for a tier, not a model name:

- `strong`: the provider's top model, the default for real work, review and decisions.
- `mid`: the provider's middle model, for bounded reading work such as the scout and the bugfixer. A runner without a mid model runs it on strong.
- `light`: the provider's small model, for mechanical, frequent work.

Each runner maps the tiers to its own models. An empty entry means the CLI's own default model. A brief can ask for another tier, and `team run --model NAME` picks an exact model for one run. Review, decisions, plans and `complex` or `security` work always stay on `strong`.

## First steps

- `.agents/bin/team` alone shows the few commands you may want yourself; `.agents/bin/team help` lists all of them.
- Try `.agents/bin/team demo` for an offline demonstration with a fake agent.
- Talk to the lead by name: "WOUF, what can you do?"
- Start a session with "without WOUF" when you want your CLI without the team.
- Settings live in `.agents/team/config.ini`, bots in `.agents/team/bots/`. You can change both by asking the lead.
