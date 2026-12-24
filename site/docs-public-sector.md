# WOUF in the public sector

This page is for an authority, for a supplier that writes software for one, and for any team that has to show where its data went. It uses the Swiss federal administration as its example, because the rules there are public. The example is a scenario: no federal office uses or endorses WOUF. A short overview, also in German, French and Italian, is [WOUF for the public sector](https://wouf.dev/public-sector.html); this page gives the details, and Sources lists the code and test behind each of its statements about WOUF.

## Two questions, and the one WOUF answers

An office asks two questions before AI agents may work on its files.

- **May this information go to this model?** WOUF does not answer that. The office decides it from the classification of the information and from its own rules. If information may not leave the office's systems, no tool changes that: a cloud model receives what a bot sends to it, whichever route the request takes.
- **Can we show afterwards where the agents ran and what they connected to?** This is the question WOUF is built for.

So WOUF does not decide which model an office may use. It keeps a signed record of the agent work, with whichever model the office allows. It is a starting point for the office's own assessment, not a compliance, legal or sovereignty guarantee.

## One door, two records

1. **One door.** With `network = egress`, a bot in a sandbox reaches outside hosts only through a proxy that starts for each run, and the proxy lets through only the hosts on a list. The list of a run is `allow`, the hosts in `needs.<runner>` for its agent CLI and any host a brief adds with the lead's recorded yes. An office can keep all of that to one destination: the model gateway it runs or approved.
2. **The team's record.** After a change has landed, the lead can make and sign a landing attestation with `team attest make`, once the team has a signing key; nothing makes one by itself. For each bot run it names the sandbox, the network setting, every `host:port` the run reached through the proxy, how many connections went to an approved private address and how many attempts the proxy refused.
3. **The office's record.** The office's model gateway, which the bots reach as their one approved destination, keeps its own log. WOUF does not write that log and cannot change it. Where the gateway is the bots' only approved destination, the attestation says the bots had one door, and the gateway's log says what went through it. Where the office's network has an outbound proxy and `[egress] parent` names it, every connection of a bot run to a public host passes that proxy, and its log is a second record of the office's own: where the bots went, written by a system WOUF does not control.

Whoever checks brings a list of their own, the way they bring their own signers file:

```sh
team attest verify <L> --key SHA256:<fingerprint> --egress-policy <your policy file>
```

The policy file is plain text, one approved destination a line, such as `host gateway.example.org:443`, and it is kept outside the repository that is checked. The check passes only where the record names at least one bot run, every run was in a sandbox, had no network or a complete proxy log and reached no host outside the file, private connections were made only if the file says `private allowed`, and the gate ran without network. Where the whole attestation verifies as well, the final line ends `; bot runs within your policy file`. The format and every reason to fail are in [Your own list of destinations](https://github.com/vaiev/wouf/blob/main/docs/RECEIPTS.md#your-own-list-of-destinations).

## Which model, which route

- **An open model on the office's own servers.** The bots' processing stays on those systems; the lead's own agent CLI is a separate choice. A run with `network = none` has no network at all. A run with `egress` that connects only to the pairs in `[egress] private = host:port` reaches no public host, and its record lists none. The pack ships only an empty `local` runner to fill in, and the office has to verify that setup itself.
- **A cloud model under the office's own contract.** The office points the agent CLI at the endpoint it approved and sets `needs.<runner>` in the `[egress]` section to the hosts it approved. [Models behind your own door](https://wouf.dev/docs-models.md) has config blocks for such an endpoint, checked against WOUF's own code and not run against a real endpoint. A regional endpoint does not by itself mean that requests are processed in that region; which regions can process a request is a question for the provider and the contract.
- **A personal subscription or a vendor login.** The built-in host lists are the vendors' own model and login services. They are made for one person at their own computer, and an office replaces them with what it approved.

## Where to start

- **Public code.** Software that a federal authority develops is published as open source as a rule (EMBAG, Article 9). Code that is public anyway is the least sensitive material an office has, so it is the easiest place for a first trial, and a signed record beside the code fits it.
- **Suppliers.** A company that writes software for an office can use WOUF without a purchase by the office, and hand over the attestations with its work. The office checks them with one file.
- **Own models.** Where an office runs open models on its own servers, the record shows for each change whether a bot run reached a public host.

## Set it up

Start from [An authority, such as the Swiss federal administration](https://github.com/vaiev/wouf/blob/main/docs/guide/examples.md#an-authority-such-as-the-swiss-federal-administration): who decides what information may be used, where it is processed, which destinations are allowed, keys, autonomy and the review the organisation arranges itself. The `[runner.<runner>]` and `[egress]` lines for each way to reach a model, through the office's gateway, a cloud provider's endpoint or its own servers, are in [Models behind your own door](https://wouf.dev/docs-models.md). For the record described on this page, add four steps.

1. Use container mode or `bwrap`, never `host`. A run without a sandbox fails the check above.
2. Set `network = egress`; the egress proxy ships with the pack, so `proxy` in the `[egress]` section can stay empty. In that section set `needs.<runner>` and `allow` to the hosts the office approved; without `needs.<runner>`, a CLI the pack knows gets its vendor's hosts. A brief's `Egress:` line can add a host for one task, with the lead's recorded yes. Run each agent CLI once, read the refused hosts in `egress.log`, and decide about each of them.
3. Keep the policy file and the signers file where the team cannot change them, outside the repository.
4. After each landed change, check its attestation with the policy file, and compare a sample with the gateway's log.

## Check without WOUF

An auditor does not need WOUF. `verifier/wouf-verify.py` is one file that needs Python 3.9 or newer, git and `ssh-keygen` from OpenSSH 8.7 or newer, and no other WOUF code:

```sh
python3 -I /path/to/wouf-verify.py receipts/<landed>.json --repo . --key SHA256:<fingerprint> --commit <full id> --egress-policy <your policy file>
```

For a stored attestation it ends with the same exit code and final line as `team attest verify`, apart from the differences listed in [One file](https://github.com/vaiev/wouf/blob/main/docs/RECEIPTS.md#one-file).

## What the record does not show

- **The lead.** The lead's own session, the agent CLI that plans, hands out the work and signs, runs outside the sandboxes and is not in the record. What it sends and where is the office's to control by other means.
- **Content.** For encrypted connections the proxy sees only the host name, and it records no content. An approved host can still carry data out.
- **Place, model and account.** A destination is a name and a port. The record does not show where that destination processes what it receives, which model answered, or under which account. The proxy takes the name from the connection request and compares it with the visible server name of the ClientHello, the start of the encrypted connection. What stays unseen is the `Host` header inside TLS, so a client can still ask an approved host for another name there. For a host in `[egress] ech` only the visible name is checked.
- **An honest signer.** The record is the team's own. A lead that is taken over can sign a false one. The check finds a team that was set up otherwise than the office approved; it is no proof of what left a computer.
- **An office network with a mandatory outbound proxy.** With `[egress] parent = host:port` the egress proxy and the key proxy reach outside hosts through the office's outbound proxy and never directly. Two things stay open: an outbound proxy that asks for a sign-in is not supported, and neither is one that inspects TLS and needs its own CA. With it the outbound proxy resolves the names, so refusing a destination inside the office's network is that proxy's job.
- **Keys.** A bot that holds its model key can use it on any approved host. The key proxy, which keeps the key out of the bot, is off by default and works in `bwrap` mode only.

The full list is in [Limits](https://wouf.dev/docs-limits.md).

## Who stands behind WOUF

- WOUF is open source under the Apache License 2.0, published by VAIEV. The helpers are standard-library Python, so an office can read everything that runs.
- It is maintained by one person. There is no support contract and there has been no security audit by an outside party.
- WOUF is built with WOUF. The code and documentation of its repository are written by an agent team under the owner's lead; the README names the team and its models under [Built with WOUF](https://github.com/vaiev/wouf/blob/main/README.md#built-with-wouf), and the public repository carries landing attestations of WOUF's own changes in `receipts/`, signed with the key whose fingerprint the README gives. Most of them are in the older 0.2.1 form, whose runs name no sandbox; only the newer ones can be checked against a policy file.
- An office that uses WOUF takes it as open-source software that it reviews and runs on its own responsibility.

## Public sources

The example of the Swiss federal administration rests on public documents, read on 2026-12-20:

- Federal Chancellery, report on the legal framework for the use of AI in the federal administration, 25 September 2026 (published in German): the classification of information decides whether an external service may be used, passing information to an external service can itself breach official secrecy, whatever the provider does with it, and data flows have to be traceable. The report is a legal reading, not a directive; each office decides for itself.
- Federal Act on the Use of Electronic Means to Carry Out Official Tasks (EMBAG), Article 9: federal authorities disclose the source code of software they develop, with exceptions.

WOUF: every statement about WOUF on this page is listed with its source in the code and its test in [Sources](https://wouf.dev/docs-sources.md), under "WOUF in the public sector".
