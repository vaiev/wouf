# Landing attestations

Status: on main. R1: the format and signature, in `.agents/bin/teamlib/receipt.py` (`tests/test_receipt.py`). R2: the evidence each flow step and `gate.json` keep, in `.agents/bin/teamlib/evidence.py` (`tests/test_flow_evidence.py`, `tests/test_receipt_contract.py`).
R3: `team attest make` builds, signs and stores an attestation with its git note, and `team attest resign` signs a stored one again, in `.agents/bin/teamlib/attest.py` (`tests/test_receipt_build.py`, `tests/test_receipt_store.py`). R4: `team attest verify` checks an attestation offline against its local Git objects, in `.agents/bin/teamlib/verify.py` (`tests/test_verify.py`). R5: `team attest export --in-toto`, in `.agents/bin/teamlib/intoto.py` (`tests/test_receipt_export.py`).
From 0.2.2 `team attest make` stores a v2 body in a signed DSSE envelope (see "DSSE form"), in `.agents/bin/teamlib/intoto.py` (`tests/test_dsse.py`, `tests/test_dsse_sign.py`). An attestation stored by 0.2.1 keeps its form and still verifies.
A person can add a countersignature to a DSSE attestation with `team attest countersign` (`tests/test_countersign.py`), and `team attest verify --human-signers` checks it (`tests/test_countersign_verify.py`); see "A person's countersignature".
Nothing makes an attestation by itself: the lead runs `team attest make` after a landing (`.agents/skills/review-merge.md`).

`team demo` shows an attestation end to end in a disposable repository: made with `team attest make`, signed with a throwaway key, verified offline with `team attest verify`, and a tampered copy refused.

A landing attestation is a signed record of one landed change. It says which commit was reviewed (H) and which one landed
(L), with the green gate, the review rounds that count, every run of the task and its egress, all
signed with the team's federation key. Anyone with the team's public key and its published fingerprint can check it
offline. The trust root of WOUF's own attestations is the ED25519 key with fingerprint `SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47+Zvauk5Ac1w`. An attestation holds only ids, names from the config, hex, counts and hosts that passed the allowlist. No bot
text and no secret value goes into it.

## Names

Up to version 0.2.1 the record was called a "change receipt" and its commands were `team receipt ...` and
`team verify`. From 0.2.2 it is a landing attestation, and the commands are `team attest make`, `resign`, `export`,
`need` and `verify`. The earlier commands stay as aliases of the same handlers: `team receipt make`, `resign`,
`export` and `need`, and `team verify`. `team receipt verify` works as well: it is the same handler as
`team attest verify`.

What is stored or signed keeps its name, so every attestation made before 0.2.2 still verifies: the schema
`wouf.receipt.v1`, the signature namespace `wouf-receipt-v1`, the key `receipt` of the stored file, the folder
`team/receipts/`, the notes ref `refs/notes/wouf-receipts`, the events `receipt.signed`, `receipt.resigned` and
`receipt.countersigned`, the predicate type `https://wouf.dev/receipt/v1`, and the names of modules and functions (`receipt.py`, `check_receipt`).
The body that 0.2.2 adds follows the same naming: `wouf.receipt.v2` (see "Schema v2" under Fields), signed under
the namespace `wouf-receipt-v2` (see "DSSE form"), and a person's countersignature under `wouf-receipt-v2-human`.
"Receipt" alone otherwise means the log line a run leaves.

## Canonical form: wouf-cj1

The signed bytes are `canonical(receipt)`:

```python
json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
```

This is federation's canonical form (`docs/FEDERATION.md`) with two tightenings: ASCII only, and no floats. For this
value domain the bytes equal RFC 8785 (JCS), so any JCS library can check them.

Value domain of `receipt`: objects with text keys, arrays, text of printable ASCII (0x20 to 0x7e, at most 500
characters), integers 0 to 2^53-1 (a bool never counts as one), `true`, `false` and `null`. The `receipt` object is level 1,
and nesting goes to 8 levels at most.

The stored file of a v1 attestation is `canonical({"receipt": ..., "sig": ...})` followed by one `\n`, at most
64 KiB. A v2 body is stored in another form, see "DSSE form". `sig` is the
armored block of `ssh-keygen -Y sign`. It must match federation's `SIG` regex, newlines included. The value domain,
the field checks and the secret scan apply to `receipt` only.

`parse(data)` refuses, each with a message that names a field and a rule but never a value:

- a file over 64 KiB, or a byte that is not ASCII;
- text that is not JSON, a repeated key in any object, a float (`5.0`, `5e0`), `NaN`, `Infinity`;
- a file that does not hold exactly `receipt` and `sig`, or a `sig` that is not one armored signature;
- a key shape or a token anywhere in `receipt` (below), a value outside the domain, nesting over 8;
- bytes that are not byte-equal to the canonical form of what they parse to, such as a space, other key order,
  an escape like `\u0077` for `w`, `-0`, or a missing or second final newline. An attestation has exactly one byte form;
- a `receipt` that fails a field check.

`parse` does not check the signature. That is `signature_ok`.

## Fields

All keys are required at every level. A key that is unknown or missing at any level is refused. A value that is
not known is the string `"unknown"`, never a guess. The table lists what `check_receipt` checks. For where each
value comes from, see `teamlib/attest.py::build`. A closed flow (its `state.json` holds `closed`) is history, not evidence: the gate and
`change.base` then come from `gate.json`, and the runs and rounds from the run events, as without a flow.

| Field | Rule |
|---|---|
| `schema` | `"wouf.receipt.v1"` |
| `team` | The signer principal, `[federation] name`: `[a-z][a-z0-9-]{1,30}` |
| `signed_at`, `resigned_at` | A real UTC time `YYYY-MM-DDTHH:MM:SSZ`. `resigned_at` is `null`, or no earlier than `signed_at` |
| `repo` | A non-empty label |
| `task`, `class` | A task id (the shared task-id rules) and a class name |
| `brief` | `{sha256: 64 hex, source: "flow" or "file"}` |
| `change` | `base`, `reviewed`, `landed`, `landed_parent`, `tree`: 40 lower-case hex. `files`: from 1 (0 is refused: no change to vouch for). `merge`: `squash` or `fast-forward`. `pr`: from 1, or `null`. `landed_parent` equals `base` unless the merge is fast-forward |
| `gate` | `state` `green`. `head` equals `change.reviewed`, `base` equals `change.base`. `code` is `0`, or `null` (no gate command). `network`: `none`, `bridge`, `host`, `unknown`. `command_sha256`: 64 hex or `unknown`. `complexity`: `unknown` or `{files, functions, failures, accepted}` counts |
| `reviews` | `required` and `approved` are counts. Each round has `run`, `index` (from 1), `bot`, `runner`, `cli`, `vendor`, `model`, `verdict` (`approve`, `changes`, `stale`, `blocked`, `unknown`), `head` (40 hex or `unknown`), `approve_sha` (7 to 40 hex, or `null`), `counts` (a bool), `source` (`flow` or `run`) |
| `runs` | Each run has `run`, `role`, `bot`, `runner`, `cli`, `vendor`, `model`, `tier`, `commit` (40 hex or `unknown`), `outcome`, `tokens` (`a/b/c/d` or `unknown`), `egress` |
| `runs[].egress` | `mode`: `proxy`, `bridge`, `none`, `host`, `unknown`. `log`: the sha256 of the run's egress log (64 hex), `null` or `unknown`. `hosts`: sorted, unique `host:port`, the public hosts the egress proxy let the run reach. A routed run names its route's host there too (`[egress] keys = proxy`: the key proxy dials the model host beside the egress proxy, so the egress log never names it). `private`, `refused`: counts |
| `usage` | `known_runs` and `unknown_runs` count the runs with and without token numbers. `tokens` is the sum of their `a/b/c/d`. `cost` is `"unknown"` |
| `flags` | `{}` or `{"sovereign": true}` |

Rules across fields:

- A round with `counts: true` must be an `approve` whose `head` equals `change.reviewed` and whose `approve_sha` is a
  prefix of it, 7 to 40 hex. This is the rule of `flow.py` and of `team merge propose`. A round that meets the rule
  may still have `counts: false`, for example when a later gate or round replaced it.
- `approved` equals the number of rounds with `counts: true`.
- `cli` is a basename, never a path. `vendor` is the fixed map of it: `claude` is `anthropic`, `codex` is `openai`,
  `agy` and `gemini` are `google`, and anything else is `unknown`.
- `tier` is `light`, `mid`, `strong` or `unknown`. A fallback is written in ASCII as `mid->strong`: the run's own
  label `mid→strong` is not ASCII.

R1 fixed two values: the form of `runs[].egress.log` and the words of `verdict`. None of
the accepted forms can carry bot text.

### Schema v2

`wouf.receipt.v2` is v1 plus the fields below. Every one of them is required, and every v1 rule above holds
unchanged. `check_fields` takes the key set from the body's `schema`: a v2 body without one of the new keys is
refused, and so is a v1 body that holds one. v1 itself is frozen. `tests/test_receipt_golden.py` parses a published
v1 attestation (`tests/golden/receipt-v1.json`) byte for byte and checks its signature against its signer line.

A v2 body is never stored as `{"receipt": ..., "sig": ...}` and never signed under `wouf-receipt-v1`: `parse`,
`stored`, `sign` and `signature_ok` take v1 alone. v2 is held only as the predicate of a DSSE envelope, so a refusal
names its fields `predicate.<key>`, where a v1 refusal says `receipt.<key>`. The value domain is the same: printable
ASCII, at most 500 characters per text, nesting to 8 levels. `team attest make` builds the v2 body
(`attest.build(ini, task, o, "wouf.receipt.v2")`) and stores it in a DSSE envelope, and `make --dry-run` prints that
body. See "DSSE form".

| Field | Rule |
|---|---|
| `schema` | `"wouf.receipt.v2"` |
| `change.base_tree` | The tree of `change.base`: 40 lower-case hex |
| `runs[].box` | The kind of sandbox the run had: `container`, `bwrap`, `host` (no sandbox) or `unknown` |
| `runs[].commits` | Whether the run could commit: `true`, `false` or `"unknown"` |
| `gate.sandbox` | What the gate command ran in: `container`, `bwrap`, `none` or `unknown` |
| `gate.limits` | Whether the gate's sandbox had resource limits: `yes`, `no` or `unknown` |
| `gate.config_paths` | How many changed paths the gate counted as host-executed configuration: a count, or `unknown` |
| `gate.config_sha256` | The sha256 of those path names (64 hex), or `unknown` |
| `authority` | `{kind, decision, decision_sha256, by, head}`: the lead's record of who held merge authority |
| `independence` | `{same_bot, same_runner, same_vendor, same_model, boxed}`: each `true`, `false` or `"unknown"` |

Where the values come from:

- `runs[].box` is the mode in the run's `run.json`, which a flow step keeps (`evidence.run_record`). A step from
  before 0.2.2 has no box, and its box is `unknown`. For a review step the run's own `run.json` confirms the box
  while it is still there: it gives the box of a step that has none, and a review step that names another box than
  its own `run.json` is refused as evidence. The box of every other step (worker, bugfixer, scout, research) is the
  step's word alone, and nothing confirms it: such a run id repeats, so its `run.json` may be a later attempt's.
- `runs[].commits` says whether the run's own `run.json` holds a branch. `team run` names a branch only for a bot
  that commits, in a repository: then it is `true`. A `run.json` whose branch is `null` gives `false`. A flow step
  keeps the value (`evidence.run_record`), and a step from before 0.2.2 has none: then it is `"unknown"`. A flow step
  that says the opposite of the `run.json` of its run id and bot, while that file is still there, is refused as
  evidence. Where that file is gone, or the step names another bot than the one that ran, the value is the step's
  word alone. A run outside a flow takes the value from its own `run.json`.
- The four gate values are what `team gate` wrote into `gate.json` on the lead's machine. They say what the lead's
  computer recorded, and nothing outside it confirms them. A flow's gate step keeps them
  (`evidence.gate_step`), together with the nonce of the gate run the flow started. The nonce is not part of the body.
  It is compared like the other kept values: a flow gate step with a nonce, next to a `gate.json` on the same
  head with another nonce or none (a gate run again by hand), is refused. A `gate.json` alone, without a flow gate
  step on the reviewed head, is accepted as before. A gate step or a `gate.json` from before 0.2.2 gives `unknown` for
  all four, and so does a gate step whose `gate.json` a later gate on another head has replaced. They are never
  guessed from the mode the team runs in today.
- `gate.config_sha256` covers the names in `gate.json`'s `config_paths`: each name as UTF-8, sorted by byte, joined
  by one NUL byte. The body holds the count and this hash, never a name. No changed configuration path is the count
  `0` with the sha256 of no byte.
- `authority` is the lead's newest own `merge.authorized` event of the task for the reviewed head, which
  `team merge yes` writes. Without one it is unknown. An event by any other actor is ignored.
- `independence` is computed from the body itself (`receipt.independence_of`), and the checker computes it again.

Rules across the v2 fields:

- `gate.limits` is `yes` only with `gate.sandbox` `container` or `bwrap`. `gate.config_paths` and
  `gate.config_sha256` are `unknown` together.
- Where `runs[].box` or `runs[].egress.mode` says `host`, the other says `host` or `unknown`.
- Each round is exactly one entry of `runs`: the same `run`, with role `review`, the same `bot`, `runner`, `cli`,
  `vendor` and `model`, and the round's `head` as its `commit`.
- `authority.kind` is `standing`, `yes` or `unknown`. `standing` holds `decision` (`D-<n>`) and `decision_sha256`,
  `yes` holds `by` (a handle such as `owner`, never the word `unknown`), and `unknown` holds none of them. The
  parts a kind does not hold are `null`. `authority.head` equals `change.reviewed` for `standing` and `yes`, and
  is `"unknown"` for `unknown`.
- `runs[].commits` is `true`, `false` or `"unknown"`, and no other value.
- No two rounds name the same run.
- `independence` must equal what the runs and rounds give. It speaks only of the runs this body lists. The body
  does not list every run of the task: for a run id outside a flow it holds the newest run only, and inside a flow
  it holds the flow's steps, not a run made by hand under an id a step names. A run that is not listed is not
  compared, so `false` means "none of the listed runs", never "no run at all".
  A writer is a run whose role is `worker` or `bugfixer` and whose `commits` is `true`: its own record shows it
  could commit. No role, run id or bot name makes a run a writer. A bot that cannot commit and was run by hand
  under the task's id has the role `worker` and `commits` `false`, and is none. Beside a writer, a run with one of
  the two roles whose `commits` is `"unknown"` is compared as well: it may have written, but it is no writer. Where
  no run has `commits` `true`, there is no writer. The reviewers are the runs of the rounds that count.
  `same_bot`, `same_runner`, `same_vendor` and `same_model` are `true` when a reviewer shares a known value with a
  writer or a compared run, `"unknown"` when they share none but a value on either side is not known, and `false`
  otherwise. The model `default` is not known: the runner chose it. `boxed` is `false` when one of them ran in
  `host`, `true` when all of them ran in `container` or `bwrap`, and `"unknown"` otherwise. The value of `boxed` a
  reader relies on is `true`, and it speaks only of the listed runs, as `false` does for the four `same_*` values. Without a writer or
  without a counting round all five are `"unknown"`. `team attest verify` prints `writer none` where there is no
  writer, and `reviewer none` where no round counts.

What these fields do not say. A review by a bot is a review by a model, not by a second person: a bot review is
not a two-person review, and `independence` does not make it one. Runner, vendor and model are names from the
lead's config, not something a check observed. `independence` compares the runs the body lists, and a run the
lead's events hold beside them (an older run under the same run id, a run by hand beside a flow) is not among
them. It does not show that the listed writer runs produced the change: a commit made outside any run, by the lead
or by a person, is in no run, and a writer run that failed still counts as a writer. `commits` says that a run
could commit, not that it did. A review that does not count is no reviewer here, although its run stays listed
with its box. `authority` is the lead's claim that a human said yes, typed by the lead itself, and never proof. A
standing authority names an owner decision that the human approved, and `decision_sha256` lets a reader who has
the decision's text check that it is the same text.

`decision_sha256` is the sha256 of the decision's title, why and next, joined by single spaces, as UTF-8. Options,
risk, note and number are not covered. The three texts are the ones the decision's record holds: a decision added
without `--next` has the next step the store wrote for it. With the three texts in shell variables, this line gives
the value:

```sh
printf '%s %s %s' "$title" "$why" "$next" | sha256sum | cut -d ' ' -f 1
```

## DSSE form

From 0.2.2 `team attest make` stores a v2 body as a DSSE envelope with the team's SSH signature. A file that 0.2.1
stored, `{"receipt": ..., "sig": ...}` around a v1 body, keeps its form: it is never wrapped and never signed again
in the new form.

**The envelope.** The stored file is `canonical({"payload": ..., "payloadType": ..., "signatures": [...]})` followed
by one `\n`:

- `payloadType` is `application/vnd.in-toto+json`.
- `payload` is the base64 (standard alphabet, padded) of the canonical bytes of an in-toto Statement v1:
  `_type` `https://in-toto.io/Statement/v1`, `predicateType` `https://wouf.dev/receipt/v2`, one `subject` with
  `name` equal to `repo` and `digest` `{"gitCommit": change.landed, "gitTree": change.tree}`, and `predicate`, which
  is the v2 body alone. A Statement whose subject says another thing than its predicate is refused.
- `signatures` holds 1 to 4 entries, each exactly `{"keyid": ..., "sig": ...}`. `make` writes one entry: `sig` is
  the base64 of the armored block of `ssh-keygen -Y sign`, and `keyid` is the empty string.

**What is signed.** The DSSE pre-authentication encoding (PAE) of the payload, where both lengths count bytes:

```text
DSSEv1 28 application/vnd.in-toto+json <length of the payload bytes> <the payload bytes>
```

The team signs these bytes with `ssh-keygen -Y sign -n wouf-receipt-v2`. Only the PAE of a Statement whose body
passed the v2 checker is signed. A signature under `wouf-receipt-v1` or `wouf-a2a` does not verify here, and a
signature over the payload without the PAE does not either.

**One reader.** `intoto.read(data)` is the one function that decides what stored bytes are, for `make`, `resign`,
`export` and `verify` (a file, a note, the store and `pr:N`) and for `team demo`. The keys decide: exactly `receipt`
and `sig` is a v1 file, exactly `payload`, `payloadType` and `signatures` is a DSSE envelope, and anything else is
refused. A v2 body in a v1 file is refused, and so is a v1 body as the predicate of an envelope: the reader checks
the predicate against `wouf.receipt.v2` by name and does not ask the body which schema it is. So a signature of one
form never stands in for the other.

**One byte form.** A stored envelope must be byte-equal to `intoto.envelope()` of its parts: canonical JSON and one
final newline. A space, another key order or a second newline is refused, and every byte that `make`, `resign` and
the git note write comes from that function.

**Sizes.** A DSSE file is at most 128 KiB and its decoded payload at most 64 KiB, the cap of a v1 file. A file of
exactly the cap is read; one byte more is refused.

**Which entry is the team's.** `team attest verify` tries every entry as a team signature: over the PAE, namespace
`wouf-receipt-v2`, a plain Ed25519 line of the signers file for the body's `team`, at the body's time. Exactly one
entry must verify. No verifying entry, or two, ends `FAIL signature` (exit 1). An entry is the team's because it
verified, never because of its place in the list. `keyid` is unsigned text that anyone can write: no command chooses a key
by it or reads its value for a decision; it is part of the bytes that file comparisons cover. `verify`, `make`,
`resign` and `countersign` print it nowhere. As part of the stored bytes (at most 256 characters of printable
ASCII) it goes where the file goes: `export --in-toto` prints the stored file with it, a `make` that completes the
store from a note writes the note's bytes, and a comparison of whole files (`make`: note against file; `resign` and
`countersign`: the recorded sha256) depends on it. The fingerprint that `verify` prints, and that `--key` is
compared with, is the one `ssh-keygen` reports for the key that verified.

**Commands.** `make` again prints `unchanged`. `make` over a stored v1 file builds the v1 body, compares it and
prints `unchanged` too. `resign` keeps the stored form: a v1 file stays a v1 file under `wouf-receipt-v1`, and a DSSE
file becomes a DSSE file with the team's one new signature, and every other entry is dropped: a countersignature
covered the old bytes. `export --in-toto` prints a DSSE file as it is stored.
`make --dry-run` prints the v2 body also beside a stored v1 file, where `make` builds and compares the v1 body.

**Limits.**

- The signature is an SSH signature (SSHSIG) inside DSSE. Generic DSSE tools such as cosign cannot check it;
  `ssh-keygen -Y verify` over the PAE bytes can.
- One byte form covers the envelope and the payload. The armored block inside `sig` is not normalized: the same
  signature with its lines wrapped at another column is another `sig` value, so another file. It verifies the
  same, and its sha256 is not the one the `receipt.signed` event recorded.
- An entry that does not verify as the team's is carried and not judged, unless `team attest verify` is given
  `--human-signers`: then every other entry must be a countersignature (see "A person's countersignature"). `make`
  over a stored envelope compares the body and the team's signature only.
- `change.base_tree` is signed, but `team attest verify` does not compare it with the clone.
- `team attest verify` accepts both stored forms and does not demand the newer one. A reader who expects a v2 body
  checks that the final line holds `authority (lead's record)`; the final line of a v1 file ends
  `authority unknown`.

## Secret rule

For a DSSE file the rule below runs on the predicate, before any other check of it.

Before any other check, every text of `receipt` (keys included), and every integer as its digits, passes the
rule of `log add` and `federate`. It must hold no key shape that `secret_in` knows, no token-like run (receipt.py
writes `log`'s `TOKEN_LIKE` again, and a test compares the two), and no value registered for the process. A refusal
names the field path and the kind, such as `receipt.runs[0].model looks like it contains a secret (AWS access key)`,
and never the value. `sign` refuses before `ssh-keygen` runs, so no key shape reaches the signed bytes. `sig` is not
scanned: its base64 looks random by design.

## Signature and trust

- **Who signs:** the lead's own process. `team attest make` and `resign` run on the lead's computer and start
  `ssh-keygen` there. No sandbox gets the key: `team run` refuses a run whose bot would be given the key file or a
  folder that holds it, and the key must lie outside the project, the team folder and `[guard] write_roots`
  (`teamlib/signer.py`). The exception is `mode = host`: a bot there runs as the lead's user and can read the key
  file, and `team doctor` says so.
- **Sign:** `ssh-keygen -Y sign -q -f KEY -n NAMESPACE`. For a v2 body the namespace is `wouf-receipt-v2` and stdin
  is the PAE of its Statement (see "DSSE form"); for a v1 body, which only `resign` of a stored v1 file still signs,
  it is `wouf-receipt-v1` and `canonical(receipt)`. `KEY` is
  `[federation] signing_key`, checked as `federate` checks it: outside the team folder, its `.pub` next to it, and
  `ssh-ed25519`. The pack never opens the private key; only `ssh-keygen` reads it.
- **Verify:** `ssh-keygen -Y verify -f SIGNERS -I <team> -n NAMESPACE -s SIG -O verify-time=T`, plus
  `-r REVOKED` when a revocation file exists. A key listed there fails. `NAMESPACE` and the signed bytes are
  those of the stored form.
- **Namespace:** `wouf-receipt-v1` for a v1 file and `wouf-receipt-v2` for a DSSE envelope, never federation's
  `wouf-a2a`. A federation signature never checks as an attestation signature, an attestation signature never
  checks as a federation signature, and a signature of one stored form never checks for the other.
- **Signers:** lines look like `<team> namespaces="wouf-receipt-v1,wouf-receipt-v2" ssh-ed25519 AAAA...`. A line
  written for 0.2.1 names `wouf-receipt-v1` alone and does not verify a DSSE attestation: add `wouf-receipt-v2`
  to its `namespaces`. Where a DSSE signature is refused only for that, `team attest verify` prints one line
  before `FAIL signature` that starts `note signature:` and names the namespace to add. The result stays a refusal
  (exit 1). The line is printed when exactly one entry is a good `wouf-receipt-v2` signature by a key the file
  lists for the team at the body's time, and no revocation file is in use. It is printed only for a line that
  already allows `wouf-receipt-v1` by that name in its `namespaces` option. A line that names another namespace
  alone, such as `wouf-a2a` or `wouf-receipt-v2-human`, was restricted on purpose and gets no such line: a
  peer's or a person's key is never talked into signing as the team. An empty `--revoked` value names no file and
  is passed over; a `--revoked` name the system cannot look up fails the signature.
- **Which lines count:** only plain Ed25519 lines for the team, and only in one form. Words are separated by
  blanks or tabs: the names, without a double quote; then at most one options word made only of
  `namespaces="..."`, `valid-after="..."` and `valid-before="..."`, each at most once, each value in double quotes
  and without a blank; then the word `ssh-ed25519`; then the 68 base64 characters of an Ed25519 key; then nothing,
  or a comment. A line that holds a single quote, a backslash or a control character other than a tab anywhere,
  also in its comment, does not count. Every other line is dropped before `ssh-keygen` sees it, even where
  `ssh-keygen` would accept it: another key type, a `cert-authority` line in any spelling, names in quotes, a
  blank inside an option value (`namespaces="a, b"`), any other option, a key word that is shorter or longer. The
  rule names the one form that counts instead of listing what does not: up to 0.2.1 it read a line as a shell
  would, OpenSSH reads it otherwise, and a crafted line could show one key to the rule and another to
  `ssh-keygen`. A test with a real key shows for each form that counts that `ssh-keygen` reads the same key for
  the same name from it. A dropped line is dropped without a message: where a signature is refused although its
  key is listed, look at the form of that line first. A file is read as text, so Windows line ends do no harm.
  This is `federate`'s `trusted_lines` rule, one pattern in both, and a test compares the two on one table of
  lines.
  Options are comma-separated without spaces, as in
  `werkstatt valid-before="20271231Z",namespaces="wouf-receipt-v1,wouf-receipt-v2" ssh-ed25519 AAAA...`. Write times with `Z`:
  without it, `ssh-keygen` reads them in local time.
- **Verify time:** `T` is `resigned_at` when set, else `signed_at`, converted from `2026-11-06T12:00:00Z` to
  `20261106120000Z` (`verify_time`). `ssh-keygen` takes only `YYYYMMDD[HHMM[SS]][Z]` and exits 255 on the ISO form.
  The tests check both forms. A key's `valid-after` and `valid-before` must hold at `T`.
- **OpenSSH 8.7 or newer.** `verify-time` and the `valid-after`/`valid-before` options came with upstream commit
  d0bb1ce ("Let allowed signers files used by ssh-keygen(1) signatures support key lifetimes, and allow the
  verification mode to specify a signature time to check at", 2021-07-23). OpenSSH 8.7 (2021-08-20) was the first
  release to ship it. Source: the upstream changelog that Debian ships, `/usr/share/doc/openssh-client/changelog.gz`.
  The tests ran on OpenSSH 9.2p1. Federation alone needs only 8.1.
- **Trust root:** the key's fingerprint (the `SHA256:` form `ssh-keygen -l` prints), published in this repository (the README and this page) and on
  wouf.dev. Those two copies come from the same repository, so a careful user compares the fingerprint with a second
  copy, for example the release note of the tag, before trusting it. For WOUF's own attestations it is
  `SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47+Zvauk5Ac1w` (key type ED25519). An `allowed_signers` file in a repository
  is a convenience only, because whoever can write the repository can write that file.

## A person's countersignature

A DSSE attestation can carry a second signature: a person who holds a key of their own signs the bytes the team
signed, under the namespace `wouf-receipt-v2-human`. No WOUF process holds that key or signs under that
namespace. The pack only stores such a signature (`team attest countersign`) and checks it
(`team attest verify --human-signers`). A file of the 0.2.1 form holds one signature and takes no second one.

**The person's recipe.** It starts from the stored file and needs no WOUF code, only `jq`, `base64`, `printf`,
`git` and `ssh-keygen`. The person runs it in their own terminal with their own key. The lead never runs the
signing line: no lead recipe names a private key, and once the team has a signing key the lead's guard refuses a
command that holds `ssh-keygen ... -Y sign`. `FILE` is the stored file `team/receipts/<L>.json`, `REPO` a clone
the person trusts, `MERGED` the commit they merged there, and `KEY` their private Ed25519 key.

```sh
# 1. Unpack the Statement from the stored file and read what it attests: task, landed commit, tree.
jq -r .payload "$FILE" | base64 -d > statement.json
jq -r '.predicate | .task, .change.landed, .change.tree' statement.json
# 2. The commit you merged and its tree, from your own clone: the same two values, or you stop here.
git -C "$REPO" rev-parse "$MERGED" "$MERGED^{tree}"
# 3. The bytes to sign, the PAE, built from the Statement you just read.
printf 'DSSEv1 28 application/vnd.in-toto+json %s ' "$(wc -c < statement.json | tr -d ' ')" > pae
cat statement.json >> pae
# 4. Sign them with your key, only where the Statement names the commit you merged. This writes pae.sig.
[ "$(jq -r '.predicate.change | .landed, .tree' statement.json)" = \
  "$(git -C "$REPO" rev-parse "$MERGED" "$MERGED^{tree}")" ] &&
  ssh-keygen -Y sign -n wouf-receipt-v2-human -f "$KEY" pae ||
  echo 'nothing signed: not the commit you merged, or ssh-keygen failed'
```

The person rebuilds the bytes because a steered lead could hand them the bytes of another attestation. What they
sign is the PAE of a Statement they unpacked and read themselves, after they compared its landed commit and tree
with the commit they merged. The rest of the body (gate, reviews, runs, authority) is in `statement.json` too:
`jq .predicate statement.json` shows it, and the signature covers all of it.

**Storing it.** Two commands, run in the project, where the team folder is:

```sh
team attest countersign <L> --payload | cmp - pae
team attest countersign <L> --sig pae.sig --signer <NAME> --signers <the person's signers file>
```

The first prints the PAE of the stored attestation, exactly and without a final newline, and writes nothing: `cmp`
says whether the lead's bytes are the ones the person built. The second adds `pae.sig` as one more entry of
`signatures` (its `keyid` is empty), replaces the file and the note, and writes the event `receipt.countersigned`.
It takes no key and signs nothing. `<NAME>` is the person's name in their signers file, whose line reads
`<NAME> namespaces="wouf-receipt-v2-human" ssh-ed25519 AAAA...`. It is refused when the stored bytes are not the
ones the lead's newest attestation event records, when the signature does not verify for that name under that
namespace at the body's time, when the key is the team's own, when that key has countersigned already, or when the
attestation holds four entries. `team attest resign` drops every countersignature, since it covered the old bytes.

**Checking it.** Whoever verifies brings their own signers file:

```sh
team attest verify <L> --human-signers <your signers file> --key SHA256:<fingerprint> [--human-revoked <your revocation file>]
```

- After `ok signature`, every other entry is tried as a countersignature: over the PAE, namespace
  `wouf-receipt-v2-human`, a plain Ed25519 line of your file, at the body's time, for each plain name your file
  lists. For each key that verified one line is printed:
  `ok countersignature: key <fingerprint>, listed as <NAME> in your signers file`. The fingerprint is the one
  `ssh-keygen` reports for the key that verified, never a value of the file. One key in two entries, or under two
  names, is one key. The final line ends `countersigned by <n> key(s) of your signers file`.
- With the option, exit 0 needs a countersignature. An entry that is neither the team's signature nor a
  countersignature by a key of your file (an unlisted or revoked key, another namespace, other bytes, no
  signature), the team's own key as a countersigner, and no countersignature at all each end
  `FAIL countersignature` (exit 1). A file of the 0.2.1 form has none, so it fails with the option too. Your file
  lists every person whose countersignature you accept: an entry by anyone else fails.
- A `--human-revoked` that names no file is a setup error (exit 2), also an empty value: a revocation file you
  give is never passed over. A key listed in it fails the countersignature (exit 1).
- An entry is a countersignature because it verified, never by its place or its `keyid`. `--key` is compared with
  the team signer's key alone, and a countersigner's key never satisfies it.
- Without the option nothing is checked. Where an entry is an SSH signature over the PAE under
  `wouf-receipt-v2-human`, by whatever key, one line says `note: countersignature present, no human signers given`.
  It names no key, it is no check, and the result is not `partial` for it.
- A signers file inside the project, the team folder or the repository folder (`--repo`, else the current
  folder) is refused (exit 2), as it is written and where it resolves. This is a tripwire against a mistake and
  never a condition for exit 0: it asks git nothing, it looks at those folders and not at a work tree above them,
  and a file anywhere else passes, whoever wrote it. The same
  holds for `--signers` of `countersign`. What makes a countersignature count is that the file is yours.
- Each of the two options is given once, and its path is expanded once (`~`): the check and the read use that
  path.

**Limits.**

- A key holder signed these bytes. That the holder is a person, read the change or decided anything is not
  shown: the signature says only that the key your file lists was used on this attestation.
- The time of a countersignature is not recorded. It is checked at the body's time, as the team's signature is. A
  backdated attestation, countersigned with an old key, verifies unless that key is revoked: keep a revocation
  file and pass it with `--human-revoked`.
- Absence proves nothing. An attestation without a countersignature was not thereby rejected by anyone, and the
  note line without `--human-signers` says only that some key signed.
- A bot review is not a two-person review, and a countersignature does not make it one: it adds one key holder's
  signature to what the team recorded.
- Only a plain `ssh-ed25519` key countersigns. A key on a hardware token (`sk-ssh-ed25519@openssh.com`) and a
  certificate do not. A line of your file counts only in the one form "Signature and trust" describes.
- Every name in your file is tried as a person. Keep each line at `namespaces="wouf-receipt-v2-human"`, and do
  not pass the team's signers file as yours: a second key of the team that it lists would count as a person's.
- Your signers file holds at most 64 KiB and at most 64 names, and only plain names are tried (letters, digits and
  `. _ @ + -`): a pattern such as `*@example.org` is no name, so a key listed under a pattern alone does not
  count. More names or bytes are a setup error (exit 2).
- The team's own key is the key that signed this attestation as the team. Another key that your file lists as a
  person's is taken as a person's, also where it is or was a key of the team: your file says who the people are.
- `--revoked` is the team's revocation file and `--human-revoked` yours: neither is read for the other's keys.
- The event `receipt.countersigned` is the lead's record that the store step ran. `team attest verify` does not
  read it, and it is no evidence of how an entry came into the file.

## Events

`receipt.signed`, `receipt.resigned` and `receipt.countersigned` go through `event_append`, with exactly
`{task, landed, reviewed, sha256}`. `task` is a task id, `landed` and `reviewed` are 40 lower-case hex, and
`sha256` (of the stored file) is 64 lower-case hex. Any other key is refused, and so is a missing one. The event
cannot hold the attestation itself, since lines are capped at 4096 bytes and the signature's base64 is token-like.
`bin/log` keeps these kinds in `RECEIPT_EVENTS`, apart from `EVENT_DATA_KEYS`, because their keys are exact while
the kinds of `EVENT_DATA_KEYS` take any subset of their keys.

## Library

| Function | Does |
|---|---|
| `canonical(value)` | The wouf-cj1 bytes. Refuses a float, a non-text key or a non-JSON type |
| `check_receipt(receipt, schema=None)` | Secret rule, value domain, field checks of the body's schema. Raises `Refused`. A form that holds one schema passes it as `schema` |
| `independence_of(runs, rounds)` | The `independence` object of a v2 body, from its runs and rounds |
| `parties(runs, rounds)` | Of a v2 body: the writers (runs shown to commit), the runs compared beside them (`commits` unknown) and the reviewers (runs of the rounds that count) |
| `parse(data)` | The strict parser of the stored file. Returns `{"receipt": ..., "sig": ...}` |
| `stored(receipt, sig)` | The bytes of the stored file |
| `signing_key(value=None)` | The checked path of `[federation] signing_key` |
| `sign(receipt, key=None)` | The armored signature |
| `trusted_lines(text, team)` | The signers lines that count |
| `verify_time(stamp)`, `signature_time(receipt)` | The `verify-time` form, and the time a signature is checked at |
| `signature_ok(receipt, sig, signers, revoked=None)` | Whether the signature is good for the team's trusted key at `T` |
| `signer_of(data, sig, principal, namespace, at, signers, revoked=None)` | The fingerprint of the key whose good signature `sig` is, as `ssh-keygen` reports it, or `None` |
| `signers_line(team, public)` | A signers line for one public key, with both namespaces |
| `intoto.read(data)` | The one reader of a stored file: its form (`v1` or `dsse`), body, signature entries and the signed bytes |
| `intoto.sign(body, key=None)` | The envelope bytes of a checked v2 body, with the team's signature over the PAE |
| `intoto.team_key(kept, signers, revoked=None)` | The fingerprint of the key that signed a stored attestation as its team, or `None` |
| `intoto.human_key(kept, armor, principal, signers, revoked=None)` | The fingerprint of the key whose countersignature `armor` is for `principal`, or `None` |

`Refused` messages are safe to print: they name fields and rules, never values.

## Export as in-toto

A DSSE attestation is an in-toto Statement in an envelope already: `team attest export SHA --in-toto [--repo PATH]`
prints the stored file and checks no signature. Like all output it passes the secret mask, so a file that `make`
stored is printed byte for byte, and a file edited by hand to hold text shaped like a key is printed with that text
masked. The rest of this section is about a stored v1 file, whose export is the one 0.2.1 printed.

For a v1 file, `team attest export SHA --in-toto [--repo PATH]` prints a deterministic in-toto Statement v1. Its subject names the attestation's repository label and uses `change.landed` as its `gitCommit` digest. The predicate type is `https://wouf.dev/receipt/v1`; the predicate contains `receipt`, `sig`, and `namespace` (`wouf-receipt-v1`). The signed truth remains the attestation and its SSH signature, both unchanged by export.

Optionally, use your own tooling to sign a Statement predicate saved in a file, for example:

```sh
cosign attest-blob --type https://wouf.dev/receipt/v1 --predicate <file with .predicate>
```

Wouf does not run this command or sign the Statement.

## Offline verification and limits

Fetch the attestation notes before going offline. `COMMIT` is the full id of the landed commit, and the
fingerprint comes from a source other than the clone (see "Pin"):

```sh
git fetch origin 'refs/notes/wouf-receipts:refs/notes/wouf-receipts'
team attest verify COMMIT --signers /path/to/allowed_signers --key SHA256:<fingerprint>
```

An attestation names two commits, the reviewed one (H) and the landed one (L), and signs their tree (`change.tree`).
What `team attest verify` can check depends on which of the two the clone holds:

| The clone holds | Checked | Final line | Exit |
|---|---|---|---|
| L and H | every check on both commits | `verified <L> ...` | 0 |
| L, not H (case A) | tree, parent and file count on L | `verified <L> ...; H not in this clone; ...` | 0 |
| not L (case B), a commit with the signed tree | the tree of that commit; H too where it is here | `verified-tree <C> ...` with a commit named by id and `--key`, else `partial <C> ...` | 0 with both, else 3 |
| not L, no such commit | the record alone | `partial ...` | 3 |

**Case A: L is here, H is not.** After a squash merge H is not on main, and no WOUF command publishes it. A clone of
main alone then checks on L what the record says about the change: the tree of L is `change.tree`, the one parent of L
is `change.base`, and the diff from the base to L holds `change.files` files. The final line starts `verified` and
says `H not in this clone`. L must be named: it is the target (a commit, or `pr:N`), or `--commit L` beside a file; a
file alone stays `partial`. A base that is missing too (a shallow clone) leaves `reviewed` unchecked, and the result is
`partial` (exit 3). The approvals and the gate were recorded on H; that H had the signed tree is the signer's statement,
which this clone cannot check again.

**Case B: L is not here.** A clone whose history was rebuilt, such as a published export that squashes each release,
holds neither commit. Then only content can be compared. From 0.2.6 the public repository has one commit for each
landed change (`scripts/export_public.py`, `docs/RELEASING.md`): the commit that adds `receipts/<L>.json` is the one
with the tree the team signed for L, and `git log --diff-filter=A --format=%H -- receipts/<L>.json` names it. It proves
the content, not the private history behind it: who wrote the change and how it was reviewed rest on the attestation
and the team's key. The candidate is the commit you name (`--commit C` with a
file or `pr:N`, or the commit given as the target), else `HEAD`. There is no search through the history. If the tree
of the candidate is `change.tree`, the final line names the candidate with its full id and says
`content equal; history, parent and base not checked`. It starts `verified-tree` (exit 0) only when you named the
commit by its id and the key is pinned (see Pin). `HEAD` is what the clone checked out, not what you named: a match
on it is reported, but the final line starts `partial`, says `no commit named` and asks for `--commit <full id>`
(exit 3). The same holds for a target that is a file, `pr:N`, or any name that is no id, such as a tag or a branch:
none of them names a commit here. A named commit with another tree ends
`refused: subject: tree binding` (exit 1). Without a named commit and without a match the result is `partial` (exit 3).
A named id that is neither L nor a commit of the clone is refused (`commit binding`), and so is a commit
target with a `--commit` that names another commit. A commit is named by its id, full or shortened: the id is looked
up among the objects only, so a branch or tag of the clone that carries the same name changes nothing, and the id
of an annotated tag is no commit. A shortened id that two commits share, or that no commit has, names nothing
(with `--commit` a setup error, exit 2; as the target `refused: subject: commit binding`, exit 1). An id is 4 to 40
hex characters, as for git, and a target of that form is always read as an id, never as a file name;
write `./<name>` for a file of such a name. Every name on the command line counts in every case: a `--commit` beside a commit
target, or beside `pr:N` where L is here, must name the same commit, or the command refuses. `--commit` is given once: a second one is a
setup error (exit 2). Pass the full id you got from a source other than the clone; a short id is only as good as
the clone's set of objects.

```sh
team attest verify receipts/<landed>.json --commit <release commit> --key SHA256:<fingerprint>
```

Accept the result only when the command ends 0 and its final line starts `verified-tree` followed by the full id
you passed as `<release commit>`.

**Exclusion.** A published tree may carry the attestations themselves in a top-level folder `receipts/`, which the
signed tree does not contain. The candidate also matches when its tree equals `change.tree` without that folder, and the
output then says `receipts/ left out`. The folder is left out only when it is flat and holds nothing but regular
files (mode 100644) named `<40 hex>.json` or `allowed_signers`; with a subfolder, a link, an executable file or any
other name there is no match. The content of those files is not covered by the tree match. The tree id is computed
from `git ls-tree` rows in memory; verification writes no object and changes no file.

**Pin.** In case B the clone may be all an attacker needs to control: the commits, the notes, `receipts/` and the
`allowed_signers` in it. So a tree match ends `verified-tree` with exit 0 only when `--key SHA256:...` is given and
equals the fingerprint of the key that verified the signature. Without `--key` the final line starts `partial`, says
`key not pinned` and prints the fingerprint; the exit code is 3. Compare that fingerprint with a source other than
the clone, then pass it with `--key`. `--key` works in every case: a signature by any other key ends
`refused: signature: key pin` (exit 1), and a value that is empty or no `SHA256:` fingerprint is a setup error
(exit 2). Where L is in the clone, exit 0 does not mean a pinned key: compare the printed fingerprint, or pass
`--key` there too.

**What a tree match does not prove.** `verified-tree` says that the content of the candidate, file by file, is the
content the team signed for L. It does not say that the candidate is the landing, that it is on main, that it is the
current state, or which commits came before it. Whoever holds an old valid attestation can build a commit with that
old tree, and it will match: compare the commit named in the final line with the one you mean to use. Where L is in
the clone, a tree match never stands in for it: with a file, `--commit X` other than L stays `FAIL subject: commit binding`
(exit 1), even when X has the same tree. Git objects are read as the clone serves them; run `git fsck` on a clone you
do not trust. A missing object stays missing: a partial clone's remote is never asked.

The parser rejects a red or mismatched gate and forged counting approvals as `FAIL form`; the later gate and reviews checks also defend those rules.

Both stored forms are verified, and the bytes decide which one a target is (see "DSSE form"). The checks after the
signature are the same for both. For a DSSE envelope `ok signature:` prints the fingerprint of the one entry that
verified as the team's, and `--key` is compared with that key and with no other entry's. A payload changed to another
canonical Statement, a replaced signature, a signature from another namespace, a key past its `valid-before` and a
revoked key all end `FAIL signature` (exit 1). A payload byte changed in place that leaves no canonical Statement
ends `FAIL form` (exit 1). With `--human-signers FILE` a person's countersignature is checked as well, against the
file you bring (see "A person's countersignature"). A script that reads the output finds the `note:` line and the
`ok countersignature` lines between `ok signature` and `ok subject`; the first two words of the final line do not
change with them.

A final line that starts `verified` or `verified-tree` ends with what the record says. For a v1 attestation that is
the gate, `<n> bot approval(s) on H` with the reviewers' vendors, and `authority unknown`, because v1 holds no
authority. For a v2 body it is the gate, `<n> bot approval(s) on H`, `authority (lead's record):` with
`standing D-<n>`, `yes by <name>` or `unknown`, the runner, vendor and model of the writers (`writer`, the runs shown to
commit), of the runs compared beside them where there are any (`may have written`), and of the counting reviewers
followed by `(configured, not observed)`, and the number of runs that ran in `host` (plus the number of
runs with no box recorded, when there are any). An approval is a bot's approval. The line reports what was recorded
and draws no conclusion from it about how separate writer and reviewer were.

`team attest verify` never fetches. It also accepts `pr:N` from `team/receipts/`, or an attestation file; use `--commit` with a file to check its subject. Exit 0 means the landed commit was checked (with H, or on L alone in case A) or, in case B, a tree match with the key named by `--key`; 3 means a partial check, 1 means a refusal, and 2 means a usage or setup error. Compare the final line's key fingerprint with the fingerprint of the signer. For WOUF's own attestations it is `SHA256:kQfxHJ5w0JRzMT4JIburS5E0zGHlwk47+Zvauk5Ac1w`, published in this repository and on wouf.dev; compare it with a second copy too, for example the release note of the tag, because the repository copy alone is not independent of the repository. A signers file in the repository is only a convenience and is not a trust root.

An attestation proves what the team recorded and signed, not code correctness, model honesty, or that a reviewer read every line. The signer is trusted: a compromised lead can sign anything. There is no independent witness or transparency log, and a team may withhold an attestation. It proves facts about the landed commit, not that it is on a repository's main branch; `repo` is a label.

Token counts are reported inside bot storage and can be changed there. Complexity is printed by the gate command, which runs the head's scripts. Egress records show what passed the proxy, not how the lead configured the sandbox, and a private host may relay traffic. Signature time is the signer's clock, which key validity windows trust. Vendor is inferred from the CLI name; a CLI can use another backend, and outside-flow runs use configuration at the time the attestation is made.

### Your own list of destinations

`flags.sovereign` is the team's own word: no run reached a public host. Most teams use a hosted model, so their
runs do reach public hosts, and the question of whoever checks is another one: did the bots reach only the
destinations I approved? `--egress-policy FILE` asks it, with `team attest verify` and with the one file alike:

```sh
team attest verify <L> --key SHA256:<fingerprint> --egress-policy <your policy file>
```

The file is yours. Keep it outside the clone you check, as you keep your signers file: a policy file inside the
repository folder (for `team attest verify` also inside the project or the team folder) is refused as a mistake,
`refused: setup: --egress-policy must be outside ...` (exit 2). It is plain text of at most 64 KiB, one entry a
line:

```
# what our office approved for this class of work
host api.example.com:443
host pypi.org:443
private allowed
```

- `host NAME:PORT` approves one public destination: a lower-case host name and its port, as the record names it.
  No address, no pattern, no suffix: `host example.com:443` does not approve `api.example.com:443`.
- `private allowed` accepts runs that made connections to the private `host:port` pairs of the team's config
  (`[egress] private`, a model on the team's own network, say). Without the line a run with `private` above 0
  fails. The record counts those connections and does not name them, and a private host can pass traffic on.
- Empty lines and lines that begin with `#` are skipped. Any other line ends `refused: setup: --egress-policy line
  <n> is not understood` (exit 2): a file that is read otherwise than you meant stops, it never passes.

The check runs after the flags check and reads the signed record alone. It ends `FAIL egress-policy` (exit 1)
with the first reason it finds:

- the record names no bot run;
- a run ran without a sandbox (`box` is `host` or `unknown`);
- a run had a network other than `none` or the proxy (`bridge`, `unknown`): its destinations are not known;
- a proxy run has no complete log (`log` is `null` or `unknown`);
- a run reached a `host:port` your file does not list;
- a run made private connections and your file has no `private allowed`;
- the gate ran with a network: what the tested code reached is not known.

Otherwise it prints `ok egress-policy: <n> bot run(s) in a sandbox, <m> public host(s), all in your policy file;
<r> attempt(s) refused by the proxy; the lead's own session is not in the record`, and a final line that starts
`verified` or `verified-tree` ends `; bot runs within your policy file`. A `partial` result never gains those
words. An attestation of the 0.2.1 form names no sandbox per run and fails the check.

What the check shows, and what it does not:

- It finds a team that was set up otherwise than you approved: a bot outside a sandbox, an open network, a host
  you never listed. It is no proof of what left the computer. The record is the team's own, made and signed by the
  lead, and a lead that lies or is taken over can sign anything (see the limits above).
- It covers bot runs. The lead's own session, the agent CLI that plans, dispatches and signs, runs outside the
  sandboxes and is not in the record: the lead's own session is not in the record, so what it sent and where is
  yours to control by other means (the lead's own network rules, a managed configuration of its CLI).
- A destination is a name and a port. It does not show where a destination processes or stores what it receives,
  which model answered there, under which account or contract the run spoke to it, or what was sent. A host that
  several services share (a cloud front end, a code host, a package index) is one entry: approving it approves
  everything behind that name. The proxy compares the name of the connection request with the server name the
  bot's TLS handshake opens with, and closes a tunnel whose handshake names another host, names none, hides it
  (Encrypted Client Hello) or is no TLS: such a tunnel is a refusal, never a host of the record. For a host a human
  named in `[egress] ech` a hidden name passes when the visible one is right (logged `ok-ech`, a host of the
  record): there the check shows the visible name only. It does not end
  TLS, so it cannot see the request inside: a front end that serves several services under one certificate can be
  asked there for another of them (by its `Host` header). The office's own gateway, or the key proxy for the model
  host, is what sees that. A private pair is not checked: it may carry plain HTTP.
- A run that kept its own model key can use that key, or another one, on any listed host. With `[egress] keys =
  proxy` the bot holds no model key and the model host is reachable through the key proxy alone; the record then
  names the route's host. The attestation does not yet say which of the two a run was.

For an office that must show where its data went, the list is one of two records. The other is the office's own:
the log of the proxy or model gateway its network forces every connection through. Where the bots' only approved
destination is that gateway, the attestation says the bots had one door, and the gateway's log says what went
through it.

## Checking without WOUF

A stranger can check a stored DSSE attestation with public tools and no WOUF code: `jq`, `base64`, `printf` and
`ssh-keygen`, run by bash. The recipe below is the one `tests/test_dsse_outside.py` runs as written, with a PATH
that holds those four tools and nothing else, and `docs-ci.yml` runs that test in its job `interop`, where a
skipped test fails the job. It runs under `set -eu`, evaluates no text it reads, and asks git nothing, so nothing
a clone configures runs.

Save the block as `check.sh` and run it in an empty folder of your own, as
`bash check.sh FILE KEYLINE NAME FINGERPRINT [PEOPLE PERSON]`:

- `FILE` is the stored attestation, such as `receipts/<landed>.json` of a published clone.
- `KEYLINE` is the signer's public key line, `ssh-ed25519 AAAA...`. A comment after the key
  and any line after the first are dropped.
- `NAME` is the team name the attestation names in `predicate.team`, one plain name.
- `FINGERPRINT` is the `SHA256:` fingerprint you expect for that key. The recipe fails unless the key's
  fingerprint, as `ssh-keygen -l` prints it, equals this argument.
- `PEOPLE` and `PERSON` are optional and go together: your own signers file of people and one name in it. Only
  with both does the recipe check a person's countersignature, and then it needs at least one; there is no
  revocation input for the person's key, so drop a key you no longer trust from your own file.

It writes `signer.pub`, `allowed`, `statement.json`, `pae`, `sigs` and `sig` into the current folder.

<!-- outside-check -->
```sh
set -eu
file=$1 keyline=$2 name=$3 expect=$4 people=${5-} person=${6-}
fail() { printf 'FAIL %s\n' "$1" >&2; exit 1; }
case $name in ''|*[!A-Za-z0-9._@+-]*) fail 'name: one plain name (letters, digits and . _ @ + -)' ;; esac
case $expect in SHA256:?*) ;; *) fail 'fingerprint: give the SHA256: form' ;; esac
if [ -n "$people$person" ]; then
  [ -n "$people" ] && [ -n "$person" ] || fail 'countersignature: give your signers file and a name in it'
  case $person in *[!A-Za-z0-9._@+-]*) fail 'countersignature: one plain name' ;; esac
fi
# 1. The key: one plain Ed25519 key, the first two words of the key line, whose fingerprint is the one you expect.
read -r kind key _ << EOF
$keyline
EOF
[ "$kind" = ssh-ed25519 ] || fail 'key: not an ssh-ed25519 public key line'
case $key in AAAAC3NzaC1lZDI1NTE5*) ;; *) fail 'key: not an Ed25519 key' ;; esac
case $key in *[!A-Za-z0-9+/=]*) fail 'key: not base64' ;; esac
[ "${#key}" -eq 68 ] || fail 'key: not the length of an Ed25519 key'
printf 'ssh-ed25519 %s\n' "$key" > signer.pub
print=$(ssh-keygen -l -f signer.pub)
read -r _ fingerprint _ << EOF
$print
EOF
[ "$fingerprint" = "$expect" ] || fail "key: its fingerprint is $fingerprint, not $expect"
printf 'ok key %s\n' "$fingerprint"
printf '%s ssh-ed25519 %s\n' "$name" "$key" > allowed
# 2. The Statement and the bytes that were signed, the DSSE PAE: DSSEv1 28 <payloadType> <byte length> <payload>.
[ "$(jq -r 'keys | join(",")' "$file")" = payload,payloadType,signatures ] ||
  fail 'form: not a DSSE envelope (a file of the 0.2.1 form is checked the 0.2.1 way)'
payload=$(jq -r .payload "$file")
rest=${payload%=}
rest=${rest%=}
case $payload in ''|*[!A-Za-z0-9+/=]*) fail 'form: the payload is not base64' ;; esac
case $rest in *=*) fail 'form: the payload is not base64' ;; esac
[ $((${#payload} % 4)) -eq 0 ] || fail 'form: the payload is not base64'
length=$((${#payload} / 4 * 3 - ${#payload} + ${#rest}))
printf '%s' "$payload" | base64 -d > statement.json
printf 'DSSEv1 28 application/vnd.in-toto+json %s ' "$length" > pae
printf '%s' "$payload" | base64 -d >> pae
# 3. Each entry is tried; its keyid and its place in the list mean nothing. Nothing of the payload is read before
#    the key's signature over it verified.
jq -r '.signatures[].sig' "$file" > sigs
tried() {
  signers=$1 principal=$2 namespace=$3
  shift 3
  while IFS= read -r entry; do
    if printf '%s' "$entry" | base64 -d > sig 2> /dev/null &&
      ssh-keygen -Y verify -f "$signers" -I "$principal" -n "$namespace" -s sig "$@" < pae > /dev/null 2>&1; then
      return 0
    fi
  done < sigs
  return 1
}
tried allowed "$name" wouf-receipt-v2 ||
  fail "signature: no entry is a signature of this key for $name under wouf-receipt-v2"
jq -e --arg name "$name" '.predicateType == "https://wouf.dev/receipt/v2" and .predicate.team == $name' \
  statement.json > /dev/null || fail "statement: not a WOUF v2 attestation that names $name"
printf 'ok signature: this key, %s, wouf-receipt-v2\n' "$name"
# 4. Only with your signers file and a name in it: a person's countersignature, at the time the body states.
if [ -n "$people" ]; then
  at=$(jq -r '.predicate | .resigned_at // .signed_at | gsub("[-:T]"; "")' statement.json)
  tried "$people" "$person" wouf-receipt-v2-human -O verify-time="$at" ||
    fail "countersignature: no entry is a signature by $person of your signers file"
  printf 'ok countersignature: %s, wouf-receipt-v2-human\n' "$person"
fi
# 5. What was signed: task, landed commit and tree.
jq -r '.predicate | "task \(.task)", "landed \(.change.landed)", "tree \(.change.tree)"' statement.json
```

**What it proves.** Exit 0 says that this key signed these bytes for this team and namespace: the key whose
fingerprint you gave signed the PAE of this Statement under `wouf-receipt-v2`, and the Statement names the team you
gave. With `PEOPLE` and
`PERSON` it also says that a key your signers file lists for that person signed the same bytes under
`wouf-receipt-v2-human`, at the time the body states. The last three lines are task, landed commit and tree from
the payload that was checked: compare the commit and the tree with your own clone. The rest of the body is in
`statement.json` (see "Schema v2" under Fields). Any other result is a failure, and the recipe prints the three
lines only after every check passed.

**What it does not prove.**

- The fingerprint is the trust root, and it must come from outside the repository under test: from the
  published fingerprint and a second copy such as the release note of the tag, never from a file of the clone.
  The recipe takes no key from the clone; an `allowed_signers` file there is not read.
- There is no transparency log. Nothing shows that this is the only attestation the team made for that commit, or
  that the team did not withhold one.
- Generic DSSE verifiers such as cosign cannot check an SSH signature: the signature in each entry is SSHSIG
  (`ssh-keygen -Y sign`), so only `ssh-keygen -Y verify` over the PAE checks it.
- The recipe checks the signature and the team name, not the rest of the body against the clone: that is what
  `team attest verify` adds (tree, parent, files, gate, reviews).
- The recipe does not read `payloadType` (the PAE it builds always names the in-toto type), and a `payload`
  string with a NUL or a final newline verifies as the same bytes without them, since bash command substitution
  drops both; a verifier that reads `payloadType` refuses another type, and a strict base64 decoder
  refuses such a payload string, while the bytes checked are still the bytes signed.

**Entries and `keyid`.** A file that `team attest make` wrote holds one entry, the team's. A countersigned file
holds two or more, in any order. The recipe tries each entry under `wouf-receipt-v2` for the team, and each under
`wouf-receipt-v2-human` for the person, and never reads `keyid` or an entry's place: `keyid` is unsigned text that
anyone can write, and means nothing. A person's entry never passes as the team's, since it was signed under the
other namespace. One entry that verifies is enough here; `team attest verify` wants exactly one team entry.

**Signers lines and the 0.2.1 form.** The recipe writes its own signers line from `KEYLINE`, without options:
`-n wouf-receipt-v2` names the one namespace it checks. With `team attest verify` the team's signers line needs both namespaces,
`namespaces="wouf-receipt-v1,wouf-receipt-v2"`: v1 for files of the 0.2.1 form, v2 for DSSE files. A file of the
0.2.1 form (`receipt` and `sig`, no payload) is refused by this recipe; it is checked the 0.2.1 way, with
`team attest verify` and a line that allows `wouf-receipt-v1`. To check a countersignature with WOUF, pass
`--human-signers` (see "A person's countersignature").

**Tools.** Tested with OpenSSH 9.6 (`-O verify-time` needs 8.7 or newer), jq 1.7 (`gsub` needs 1.5 or newer),
GNU coreutils `base64` and bash 5.

### One file

`verifier/wouf-verify.py` checks a stored DSSE attestation the way `team attest verify` checks it, compared with a
clone, and is one file: it needs Python 3.9 or newer (the standard library alone), git and `ssh-keygen` from OpenSSH
8.7 or newer, and no other WOUF code. Download that file alone and keep it outside the clone you check: a copy
inside the clone, such as its own `verifier/wouf-verify.py`, is the clone's, and so is any Python file beside it.
Run it with `-I`, which keeps the clone's folders off Python's module path, and name the clone with `--repo`:

```sh
python3 -I /path/to/wouf-verify.py receipts/<landed>.json --repo . --key SHA256:<fingerprint> --commit <full id>
```

Without `-I` the file still drops its own folder from the module path before it imports anything.

`--repo PATH` names another clone, `--signers FILE` another signers file (by default `receipts/allowed_signers` of
the clone, which is no trust root: the key you pin is), `--brief FILE` compares a brief with `brief.sha256`, and
`--egress-policy FILE` checks the runs against your own list (see "Your own list of destinations"; here the file
must lie outside the repository folder). It
runs the checks of "Offline verification and limits" in their order: form, the team's signature (exactly one entry
over the PAE under `wouf-receipt-v2`, by a plain Ed25519 line for the body's team, at the body's time), the key pin,
the commit or tree binding for the three states of a clone, landed and reviewed commit, gate, approvals, flags and
brief. Its lines name the same checks as those of `team attest verify`, without `ok secrets` and with other note
lines, and for an attestation of the DSSE form that `team attest make` stored, given the same `--key` and
`--signers`, its final line and exit code are the same. `tests/test_wouf_verify.py` runs both on the same
attestations, clones and signers files and compares exit code and final line; the CI job `interop` runs that test
on every pull request, and the job `test` runs it on Python 3.9 there.

Checked by hand on 2026-12-20, not by a test: in a clone of the public vaiev/wouf repository the two attestations
that 0.2.4 added end the same with either tool: `partial` (exit 3) without `--commit` or with their own landed id,
since the signature and the record check out but the export holds neither commit they name, and `refused: subject:
tree binding` (exit 1) with the release commit, whose tree is not theirs.

Where it differs from `team attest verify`, on purpose:

- `--key SHA256:...` is required. Without it the result is a setup error (exit 2), also where the landed commit
  is in the clone.
- The target is a file. A commit id, `pr:N` and the notes ref are not read; a target of 4 to 40 hex characters is a
  setup error (write `./<name>` for a file of such a name).
- It reads the DSSE form only: a file of the 0.2.1 form is refused (`refused: form`).
- The body is checked for the fields it reads and their types, not by the full checker of `wouf.receipt.v2`, and
  the secret rule does not run. Only a key holder can make a signed body the checker refuses, since `team attest
  make` checks the schema before it signs. Such a body ends `refused: form` with `team attest verify`; here it can
  end at another check, or pass where the fields this file reads hold together (a body with one more key, say, or
  without `usage`): exit 0 here and exit 1 there.
- A person's countersignature is not checked. Further entries are carried, as without `--human-signers`, and one
  line `note: <n> further signature entr(ies) not checked here` counts them.
- No revocation file is read: pin a key you still trust. `valid-after` and `valid-before` of a signers line hold,
  but they protect only in a `--signers` file you bring: the clone writes its own `receipts/allowed_signers`, and
  there the `--key` pin is the one protection.
- The signers file is `--signers` or the clone's `receipts/allowed_signers`, never the one of a team folder on
  this machine, which `team attest verify` reads first where it exists.
- Options are written in full (no `--re` for `--repo`), and those it lacks (`--revoked`, `--human-signers`,
  `--human-revoked`) end 2.
- `--egress-policy FILE` is refused here only inside the repository folder. `team attest verify` also refuses a
  file inside the project or the team folder of the machine it runs on (exit 2), where this file goes on and
  checks the record against it: for such a file the two can end with different exit codes.
- `--help` ends 2, not 0: exit 0 always means a check.
