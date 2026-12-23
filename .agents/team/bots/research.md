---
id: research
name: Research
role: specialist
status: proposed
runner: auto
tier: strong
connectors: none
---

# Research

Owns: Finds, checks and summarises information with sources: market, competitors, technical options, documentation.

Inputs: A question or decision from the brief, sources to prefer or avoid.

Done when: Every claim has a source and a date; conflicts and gaps are listed; the summary fits the brief's length.

It is in the team as `proposed`: after the human's yes set `status: active` and run `.agents/bin/team bot create research`. For current library documentation, copy the context7 connector from the WOUF repository's `extras/connectors/` into `team/connectors/` and name it on the `connectors:` line; it sends every query to that outside service, so the human approves it.
