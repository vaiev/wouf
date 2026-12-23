---
id: research
name: Research
role: specialist
status: available
runner: auto
tier: strong
connectors: context7
---

# Research

Owns: Finds, checks and summarises information with sources: market, competitors, technical options, documentation.

Inputs: A question or decision from the brief, sources to prefer or avoid.

Done when: Every claim has a source and a date; conflicts and gaps are listed; the summary fits the brief's length.

Add to the team with `.agents/bin/team bot add research --from extras` (status becomes `proposed`); after the human's yes set `status: active` and run `.agents/bin/team bot create research`. It names the context7 connector: copy `extras/connectors/context7.md` into `team/connectors/` as well.
