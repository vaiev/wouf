"""teamlib.attest: the unsigned change receipt of one landed commit (receipts v1, R3a; docs/RECEIPTS.md). Built from
the team's own records only: the flow's state.json and its steps (with the evidence teamlib.evidence kept), gate.json,
the run.finished events and each review run's run.json and output.log, and git. A step of a hand-edited state.json
counts only where the events and run.json agree with it. Nothing is signed or stored here (R3b): `team receipt make
... --dry-run` prints the canonical body, after teamlib.receipt.check_receipt passed it. A leaf: receipt, evidence and
state are leaves too, reached at call time.

Without --dry-run, make signs the body with the federation key and stores it as SPEC 2.6 says (R3b): the file
team/receipts/<landed>.json, the receipt.signed event and the note refs/notes/wouf-receipts on the landed commit, one
set of bytes. resign is the one replacement of a stored receipt: same body, signed_at kept, resigned_at set, the
current key. Nothing is pushed or fetched here (R5).

build takes a schema (REL022 T-K): for the v2 body it adds the tree of the base, each run's box, what the gate step
kept of the sandbox and the changed configuration paths, the lead's record of merge authority (authority_of) and
independence, each unknown where no record holds it.

make builds the v2 body and stores it in a DSSE envelope with the team's signature (REL022 T-L, teamlib.intoto.sign).
A file of 0.2.1, {receipt, sig} around a v1 body, is kept as it is and never wrapped: make over it compares the v1
body, and resign signs it again in its own form. Every stored byte is read by the one reader, teamlib.intoto.read
(sealed, kept_of), before it is written and after it is found.

countersign (REL022 T-M) adds a person's signature to a stored DSSE attestation: --payload prints the bytes the team
signed, the person signs them outside WOUF with a key no WOUF process holds, and the signature comes back as a file.
It is hostile input and becomes a further signatures entry only when ssh-keygen verifies it over those bytes
(teamlib.intoto.human_key); nothing here signs under that namespace. File, note and the receipt.countersigned event
hold the new bytes; make finds them unchanged, resign drops the added entries."""

from __future__ import annotations

import copy
import fcntl
import importlib
import tempfile

from teamlib.core import *  # noqa: F401,F403
from teamlib.flow import FLOW_RUN, RUN_KINDS, class_options, flow_dir, review_verdict
from teamlib.gate import evidence
from teamlib.run import masked_lines, return_block, stage_of

USAGE = """
  team attest make TASK --reviewed SHA --landed SHA [--repo PATH] [--repo-name LABEL] [--pr N] [--brief FILE]
                    --dry-run                   the unsigned landing attestation of one landed commit, checked;
                                                prints its canonical body and signs nothing (refused, in one line,
                                                without a green gate on the reviewed head, enough approvals or the
                                                reviewed tree)
                    without --dry-run           signs it with [federation] signing_key and stores it as a DSSE
                                                envelope: the file team/receipts/<landed>.json, the receipt.signed
                                                event and the note refs/notes/wouf-receipts on the landed commit (the
                                                same bytes); the same attestation again changes nothing, another one
                                                is refused; a stored file of 0.2.1 is kept in its form
  team attest resign SHA [--repo PATH]          signs the stored attestation of landed commit SHA again with the
                                                current key, in the form it is stored in: signed_at kept, resigned_at
                                                set, nothing else changed; replaces the file and the note, writes
                                                receipt.resigned
  team attest countersign SHA --payload         print the bytes the team signed in the stored DSSE attestation of
                                                landed commit SHA, exactly and with no newline, for a person to sign
                                                outside WOUF with their own key (namespace wouf-receipt-v2-human);
                                                writes nothing
                    --sig FILE --signer NAME --signers FILE [--repo PATH]
                                                adds that signature as one more entry when ssh-keygen verifies FILE
                                                over those bytes for NAME, a plain Ed25519 line of the person's
                                                signers file (kept outside the project and the team folder); replaces
                                                the file and the note, writes receipt.countersigned; takes no key
  team attest export SHA --in-toto [--repo PATH]  print a stored DSSE attestation as it is stored, and one of 0.2.1
                                                as an in-toto Statement
  team attest need TASK                         the reviews the task's class requires: reviews <n>
  team receipt ACTION ..., team verify ...      aliases: the earlier names of the six attest commands, kept"""
COUNTERSIGN_USAGE = ("usage: team attest countersign SHA --payload | team attest countersign SHA --sig FILE "
                     "--signer NAME --signers FILE [--repo PATH]")

UNKNOWN = "unknown"
HEX40 = re.compile(r"[0-9a-f]{40}")
HEX64 = re.compile(r"[0-9a-f]{64}")
SHA_PREFIX = re.compile(r"[0-9a-f]{7,40}")
SHA1_ONLY = "v1 is SHA-1 only (SPEC 2.1)"
# git reads no system or global config (a hook, a replace ref or an alias of this computer's user changes nothing),
# and no GIT_* variable of the caller points it elsewhere.
GIT_ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_NO_REPLACE_OBJECTS": "1", "GIT_TERMINAL_PROMPT": "0"}
# A gate step recorded before R2.1 has no code: its why, the gate's own fixed words (teamlib.gate), tells it.
OLD_GATE_CODE = {"gate command passed": 0, "paths checked; no gate command in [flow] gate": None}
NOTES_REF = "refs/notes/wouf-receipts"
# The times a signature sets; every other byte of a stored receipt is fixed once it is stored (SPEC 2.6).
TIMES = ("signed_at", "resigned_at")
RUN_SUFFIX = {"worker": "", "bugfixer": "", "scout": ".scout", "research": ".research"}
# What a gate step says that only gate.json could confirm: unknown where gate.json no longer holds that gate.
UNHELD = ("network", "sandbox", "limits", "config_paths", "config_sha256")
BOXES = ("container", "bwrap", "host")
# The lead's events that record the bytes of a stored attestation (bin/log RECEIPT_EVENTS).
STORE_EVENTS = ("receipt.signed", "receipt.resigned", "receipt.countersigned")
MAX_SIG = 4096  # the file of a person's signature, read whole: an Ed25519 one takes some 300 bytes
MAX_SIGNERS = 1024 * 1024  # the person's signers file
SIGNER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+-]{0,99}")  # one principal of a signers file, no pattern


def lib(name: str):
    """A leaf of teamlib (receipt, evidence, state), loaded when a command runs."""
    return importlib.import_module(f"teamlib.{name}")


def refuse(reason: str) -> None:
    raise lib("receipt").Refused(reason)


# ---------------------------------------------------------------- git

def git_out(repo: str, *args: str) -> str | None:
    done = subprocess.run(["git", "--no-replace-objects", "-C", repo, *args], env=GIT_ENV, capture_output=True,
                          text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def sha1(value, what: str) -> str:
    """value when it is a full SHA-1 commit id; a SHA-256 id (64 hex, which R2 records) is refused: v1 holds SHA-1."""
    if isinstance(value, str) and HEX64.fullmatch(value):
        refuse(f"{what} is a SHA-256 commit id: {SHA1_ONLY}")
    if not isinstance(value, str) or not HEX40.fullmatch(value):
        refuse(f"{what} must be a full commit id (40 lower-case hex)")
    return value


def recorded_sha(value, what: str) -> str:
    """A commit a record holds: 40 hex as it is, else unknown; 64 hex is refused (sha1)."""
    if isinstance(value, str) and HEX64.fullmatch(value):
        sha1(value, what)
    return value if isinstance(value, str) and HEX40.fullmatch(value) else UNKNOWN


def commit_in(repo: str, value: str, what: str) -> str:
    sha1(value, what)
    if git_out(repo, "rev-parse", "-q", "--verify", f"{value}^{{commit}}") != value:
        refuse(f"{what} is no commit in the repository")
    return value


def change_of(repo: str, base: str, reviewed: str, landed: str, pr) -> dict:
    """receipt.change: squash (landed^1 is base, tree(landed) is tree(reviewed)) or fast-forward (landed is reviewed);
    one parent, at least one file (submodules counted), reachable from refs/heads/main."""
    if git_out(repo, "rev-parse", "--show-object-format") not in (None, "sha1"):
        refuse(f"the repository is no SHA-1 repository: {SHA1_ONLY}")
    for value, what in ((base, "change.base"), (reviewed, "--reviewed"), (landed, "--landed")):
        commit_in(repo, value, what)
    parents = (git_out(repo, "rev-list", "--parents", "-n", "1", landed) or "").split()[1:]
    if len(parents) != 1:
        refuse(f"the landed commit has {len(parents)} parents: an attestation vouches for a squash or a fast-forward")
    if landed == reviewed:
        merge = "fast-forward"
        if git_out(repo, "merge-base", "--is-ancestor", base, reviewed) is None:
            refuse("fast-forward: change.base is not an ancestor of the reviewed commit")
    elif git_out(repo, "merge-base", "--is-ancestor", reviewed, landed) is not None:
        refuse("fast-forward: the landed commit is not the reviewed commit")
    else:
        merge = "squash"
        if parents[0] != base:
            refuse("squash: landed^1 is not change.base (main moved before the merge, or another base)")
        if git_out(repo, "rev-parse", f"{landed}^{{tree}}") != git_out(repo, "rev-parse", f"{reviewed}^{{tree}}"):
            refuse("squash: the landed tree is not the reviewed tree")
    names = git_out(repo, "diff", "--name-only", "-z", "--no-renames", "--ignore-submodules=none", base, landed)
    files = len([n for n in (names or "").split("\0") if n])
    if not files:
        refuse("files = 0: the change holds no file, nothing to vouch for")
    if git_out(repo, "merge-base", "--is-ancestor", landed, "refs/heads/main") is None:
        refuse("the landed commit is not reachable from refs/heads/main")
    return {"base": base, "reviewed": reviewed, "landed": landed, "landed_parent": parents[0],
            "tree": git_out(repo, "rev-parse", f"{landed}^{{tree}}"), "files": files, "merge": merge, "pr": pr}


# ---------------------------------------------------------------- the gate

def gate_of(flow: dict, task: str, reviewed: str, base: str, events: dict) -> dict:
    """receipt.gate: the flow's last green gate step on the reviewed head, else gate.json on it, green; its base must
    be change.base. Values of R2.1 as they are; a step of before R2.1 gets its code from its fixed why. A step counts
    only where an independent record holds it: gate.json while it is on the reviewed head, else a green gate event
    bound to that head (flow_gate); a step only the event holds keeps network unknown (no flag rests on a value
    nothing corroborates), and so sandbox, limits and the configuration paths (UNHELD). A gate event without a head
    (an older flow) binds nothing: such a flow builds from gate.json, or is refused.

    Every key evidence.gate_step keeps comes back, the nonce too: a step that holds the nonce of the flow's own gate
    run is compared on it like on any kept key, so a gate.json on the same head with another nonce or none (a gate
    run again by hand) is refused. build takes the keys of its schema. A step or a gate.json of before 0.2.2 lacks
    the new keys: they are unknown."""
    steps = flow.get("steps") or []
    found = [at for at, st in enumerate(steps) if isinstance(st, dict) and st.get("kind") == "gate"
             and st.get("head") == reviewed and st.get("outcome") == "green"]
    state = read_json(env_dir() / "gate" / task / "gate.json")
    on_head = state.get("head") == reviewed and state.get("state") == "green"
    if found:
        step = steps[found[-1]]
        kept = evidence("gate_step", step)
        if "code" not in step:
            kept["code"] = OLD_GATE_CODE.get(step.get("why"), UNKNOWN)
        recorded = evidence("gate_step", state)
        if state.get("head") == reviewed:
            # gate.json, which team gate itself writes, holds the gate of this head: the step must be that gate. A key
            # a step of before R2.1 lacks is not compared.
            if not on_head or any(kept[k] != recorded[k] for k in kept if k in step or k == "code"):
                refuse("the flow's green gate step on the reviewed head is not the gate gate.json records (another "
                       "gate on it): a hand-edited state.json is refused as evidence")
        elif flow_gate(reviewed, base, events):
            # A later gate on another head overwrote gate.json: the gate's own event holds this one.
            kept.update(dict.fromkeys(UNHELD, UNKNOWN))
        else:
            refuse("the flow's green gate step on the reviewed head is held by no record (gate.json is on another "
                   "head, no gate event on the reviewed head): a hand-edited state.json is refused as evidence")
    else:
        if not on_head:
            refuse("no green gate on the reviewed head (no flow gate step, and gate.json is not one)")
        kept = evidence("gate_step", state)
    if kept["code"] == UNKNOWN:
        refuse("the green gate's exit code is not recorded")
    if kept["base"] != base:
        refuse("the gate's base is not change.base")
    return {"state": "green", "head": reviewed, **kept}


def flow_gate(head: str, base: str, events: dict) -> bool:
    """Whether the event log holds a green gate flow.step event of the task on head (flow.step_event binds a gate's
    head and base): its head is head, and its base, when it has one, change.base. State.json is not read: its steps,
    their heads and their order are the editor's."""
    return any(data.get("head") == head and data.get("base", base) == base for data in events["gates"])


def sync_events(task: str) -> list:
    """The data of the lead's flow.sync events of the task (team flow TASK --sync), oldest first, each of exactly its
    shape: the task's own id and 40-hex old base, new base and merge. Another actor's is never read."""
    return [e["data"] for e in lead_events() if e.get("kind") == "flow.sync" and e.get("task") == task
            and synced(task, e["data"])]


def synced(task: str, data: dict) -> bool:
    """Whether data is a flow.sync event's of the task: exactly task, old, new and merge, the ids 40-hex."""
    keys = {"task", "old", "new", "merge"}
    return set(data) == keys and data["task"] == task and \
        all(isinstance(data[k], str) and HEX40.fullmatch(data[k]) for k in keys - {"task"})


def flow_base(repo: str, base: str, reviewed: str, life: list) -> None:
    """The open flow's base as change.base, anchored in the lead's events and in git (open_flow has compared
    state.json with what the events hold): after a sync since the newest start, its merge must have that base as
    its second parent and be in the reviewed head; with a start event that holds a base, that base is the flow's;
    a flow started before start events held one keeps the git anchor of before: no sync, and change.base on the
    reviewed head's first-parent line."""
    since = life_since_start(life)
    syncs = [data for kind, data in since if kind == "sync"]
    if syncs:
        merge = syncs[-1]["merge"]
        if git_out(repo, "rev-parse", "-q", "--verify", f"{merge}^2") != base or \
                git_out(repo, "merge-base", "--is-ancestor", merge, reviewed) is None:
            refuse("change.base: the merge of the newest lead flow.sync event is no merge of it into the reviewed "
                   "head")
        return
    if held_base(life):
        return
    if base not in (git_out(repo, "rev-list", "--first-parent", reviewed) or "").split():
        refuse("change.base is not on the reviewed head's first-parent line and no lead flow.sync event moved the "
               "flow's base to it (main merged by hand: take it in with team flow TASK --sync)")


# ---------------------------------------------------------------- the records

def lead_events() -> list:
    """The lead's local events in this team's own event file (a copied or federated file is not read), with a data
    object."""
    log = lib("state").store()
    folder = Path(log.events_dir())
    try:
        origin = (folder / "ORIGIN").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return []
    path = folder / f"{origin}.jsonl"
    if path.is_symlink() or not path.is_file():
        return []
    return [e for e in log.event_read(path)[0] if e.get("actor") == "lead" and e.get("scope") == "local"
            and isinstance(e.get("data"), dict)]


def run_events(task: str) -> dict:
    """The lead's records of the task in this team's own event file (the lead wrote it, locally; a copied or federated
    file is not read): "runs", the newest run.finished event of each run (TASK, TASK.scout, TASK.r<n>, ...); "bots",
    the newest of each run and bot ((run, bot): a worker and a bugfixer share a run id); "gates", the data of each
    green gate flow.step event of the task."""
    found = {"runs": {}, "bots": {}, "gates": []}
    for event in lead_events():
        name, data = event.get("task"), event.get("data")
        mine = name == task or (isinstance(name, str) and (FLOW_RUN.fullmatch(name) or [None, None])[1] == task)
        if event.get("kind") == "run.finished" and mine:
            found["runs"][name] = found["bots"][(name, data.get("bot"))] = data
        elif event.get("kind") == "flow.step" and name == task and data.get("kind") == "gate" \
                and data.get("status") == "green":
            found["gates"].append(data)
    return found


def stage_agrees(run_id: str, data, review: bool):
    """(stage, run.json) of a run when they are the run its event names, else None: another bot or task, or another
    commit than the event's ref (a review's ref is its commit; a worker's may be its branch)."""
    data = data if isinstance(data, dict) else {}
    bot_id = str(data.get("bot") or "")
    stage = stage_of(bot_id, run_id) if member_problem(bot_id) is None else None
    spec = read_json(stage / "run.json") if stage else {}
    ref = data.get("ref")
    same = spec.get("task") == run_id and spec.get("member") == data.get("bot") and isinstance(ref, str) and \
        (ref == spec.get("commit") or (not review and spec.get("branch") and ref == spec.get("branch")))
    return (stage, spec) if same else None


def stage_record(run_id: str, data: dict, review: bool) -> tuple[Path, dict]:
    """stage_agrees, refused as evidence when they are not the run of its event (a reused stage folder)."""
    agrees = stage_agrees(run_id, data, review)
    if agrees is None:
        refuse(f"run {run_id}: its run.json is not the run of its run.finished event (another commit, bot or task: "
               "a reused stage folder); refused as evidence")
    return agrees


def event_of(run_id: str, step: dict, events: dict):
    """The run.finished event of a flow step's run and bot, or None. A step whose bot is no text (a hand-edited
    state.json) has no event: nothing of it is corroborated, and the body's own check refuses the bot."""
    bot_id = step.get("bot")
    return events["bots"].get((run_id, bot_id)) if isinstance(bot_id, str) else None


def egress_kept(run_id: str, kind: str, step: dict, events: dict) -> dict:
    """runs[].egress of a flow step. A step that claims a complete proxy log (a sha256) holds it only where its run
    corroborates it: its run.finished event (this run and bot), run.json (stage_agrees, the step's commit) and the
    summary of the stage's egress.log as teamlib.evidence reads it are the step's. Else the egress is unknown (fail
    closed: a hand-edited step gives no flag). Any other log (unknown, null) is taken as it is."""
    kept = egress_of(step.get("egress"))
    if not (isinstance(kept["log"], str) and HEX64.fullmatch(kept["log"])):
        return kept
    agrees = stage_agrees(run_id, event_of(run_id, step, events), kind == "review")
    if agrees and agrees[1].get("commit") == step.get("commit") and \
            egress_of(lib("evidence").egress_summary(*agrees)) == kept:
        return kept
    return egress_of({})


def typed_sha(lines: list, name: str, run_id: str):
    """The commit a review typed after APPROVE in its last signed block, when it is 7 to 40 hex; else None."""
    start = return_block(lines, name, run_id)
    rest = lines[start].split(f"{name} · {run_id} · ", 1)[-1].split() if start is not None else []
    typed = rest[1].lower() if len(rest) > 1 and rest[0].upper() == "APPROVE" else ""
    return typed if SHA_PREFIX.fullmatch(typed) else None


def confirmed(run_id: str, bot_id, commit: str, events: dict):
    """(verdict, approve_sha) as review_verdict reads the run's own output.log for its commit, when its run.finished
    event (done, ref = commit) and its run.json (this task, bot and commit) agree; None when they do not."""
    data = events["runs"].get(run_id)
    if not data or data.get("outcome") != "done" or data.get("ref") != commit or data.get("bot") != bot_id \
            or commit == UNKNOWN:
        return None
    stage = stage_of(str(bot_id), run_id)
    spec = read_json(stage / "run.json")
    if (spec.get("task"), spec.get("member"), spec.get("commit")) != (run_id, bot_id, commit):
        return None
    lines, name = masked_lines(stage / "output.log"), str(spec.get("name") or "")
    verdict = review_verdict(lines, name, run_id, commit)["verdict"] or UNKNOWN
    return verdict, typed_sha(lines, name, run_id) if verdict in ("approve", "stale") else None


def tool_of(ini, runner, cli, model) -> dict:
    """runner, cli, vendor and model: names from the config, else unknown; the vendor is the CLI's fixed map."""
    receipt = lib("receipt")
    runner = runner if isinstance(runner, str) and receipt.NAME.fullmatch(runner) else UNKNOWN
    if not (isinstance(cli, str) and receipt.NAME.fullmatch(cli)):
        cli = lib("evidence").cli_name(ini, None if runner == UNKNOWN else runner, None)
    model = model if isinstance(model, str) and receipt.MODEL.fullmatch(model) else UNKNOWN
    return {"runner": runner, "cli": cli, "vendor": receipt.VENDORS.get(cli, UNKNOWN), "model": model}


def egress_of(kept) -> dict:
    """runs[].egress as a step keeps it. R2.1's log (64 hex, unknown, null) as it is; before R2.1 (true, false) or
    without the key it is unknown: no sha was kept."""
    kept = kept if isinstance(kept, dict) else {}
    log = kept.get("log", UNKNOWN)
    if not (log is None or (isinstance(log, str) and (log == UNKNOWN or HEX64.fullmatch(log)))):
        log = UNKNOWN
    hosts = kept.get("hosts") if isinstance(kept.get("hosts"), list) else []
    mode = kept.get("mode")
    return {"mode": mode if mode in lib("receipt").EGRESS_MODES else UNKNOWN, "log": log,
            "hosts": sorted({str(h) for h in hosts}),
            **{k: kept[k] if type(kept.get(k)) is int else 0 for k in ("private", "refused")}}


def tier_of(value) -> str:
    """A tier as the receipt names it: the fallback arrow of before R2.1 (mid→strong) in ASCII (mid->strong)."""
    tier = str(value or "").replace("→", "->")
    return tier if lib("receipt").TIER.fullmatch(tier) else UNKNOWN


def run_entry(ini, run_id: str, role: str, bot_id, kept: dict, outcome, v2: bool = False) -> dict:
    """One runs[] entry from what a step or run_record kept. For the v2 body it copies the box (the kind of sandbox,
    evidence.box_of: one of three fixed words) and commits (evidence.commits_of: true or false), each unknown where
    nothing of that shape was kept, as for a step of before 0.2.2. role is a label: who wrote is commits' to say."""
    tokens = kept.get("tokens")
    return {"run": run_id, "role": role, "bot": str(bot_id or UNKNOWN),
            **tool_of(ini, kept.get("runner"), kept.get("cli"), kept.get("model")), "tier": tier_of(kept.get("tier")),
            "commit": recorded_sha(kept.get("commit"), f"run {run_id} commit"),
            "outcome": outcome if isinstance(outcome, str) and outcome else UNKNOWN,
            "tokens": tokens if isinstance(tokens, str) and lib("receipt").TOKENS.fullmatch(tokens) else UNKNOWN,
            "egress": egress_of(kept.get("egress")),
            **({"box": box_word(kept.get("box")), "commits": commits_word(kept.get("commits"))} if v2 else {})}


def box_word(value) -> str:
    """A box as a step or run_record kept it: one of the three fixed words, else unknown."""
    return value if isinstance(value, str) and value in BOXES else UNKNOWN


def commits_word(value):
    """Whether a run could commit, as a step or run_record kept it: true or false, else unknown (a step of before
    0.2.2 kept nothing, and no number or word reads as one of the two)."""
    return value if value is True or value is False else UNKNOWN


def commits_held(run_id: str, kind: str, step: dict, events: dict, word):
    """runs[].commits of a flow step: the step's word, which evidence.run_record took from the run's run.json. Where
    the run.json of this run id and bot is still there (stage_agrees: it may be a later attempt's, by the same bot)
    and says the opposite, the step is refused as evidence: no writer is named, and none is hidden, against a record
    the lead still holds."""
    agrees = stage_agrees(run_id, event_of(run_id, step, events), kind == "review")
    found = lib("evidence").commits_of(agrees[1]) if agrees else UNKNOWN
    if UNKNOWN not in (word, found) and word is not found:
        refuse(f"flow step {run_id} says another thing of committing than its run.json: a hand-edited state.json is "
               "refused as evidence")
    return word


def held(run_id: str, kind: str, step: dict, events: dict, run: dict) -> dict:
    """box and commits of a flow step for the v2 body, as the run's own run.json lets them stand."""
    return {"box": box_held(run_id, step, events, run["box"]) if kind == "review" else run["box"],
            "commits": commits_held(run_id, kind, step, events, run["commits"])}


def box_held(run_id: str, step: dict, events: dict, box: str) -> str:
    """runs[].box of a review step of the flow. A review run id never repeats, so where the run's own run.json is
    there (stage_agrees, the step's commit: always so for a review that counts, see confirmed) it is the record of
    this very run: the box is that record's, also for a step that names none (a flow of before 0.2.2), and a step
    that names another one is refused as evidence. Without it the step's word stands. The box of any other step is
    the step's word alone (run_entry): a worker's run id repeats, and its run.json may be a later attempt's."""
    agrees = stage_agrees(run_id, event_of(run_id, step, events), True)
    if not agrees or agrees[1].get("commit") != step.get("commit"):
        return box
    found = lib("evidence").box_of(agrees[1])
    if box not in (UNKNOWN, found):
        refuse(f"flow step {run_id} names another box than its run.json: a hand-edited state.json is refused as "
               "evidence")
    return found


def round_entry(run: dict, reviewed: str, verdict, typed, source: str, proof) -> dict:
    """One reviews.rounds[] entry: its head is the run's input commit; it counts only when its own output.log
    confirmed an approve of exactly that commit (proof) and the commit is the reviewed one."""
    verdict = verdict if verdict in lib("receipt").VERDICTS else UNKNOWN
    counts = bool(proof) and proof[0] == "approve" and run["commit"] == reviewed and isinstance(proof[1], str) \
        and reviewed.startswith(proof[1])
    return {"run": run["run"], "index": 0, "bot": run["bot"], "runner": run["runner"], "cli": run["cli"],
            "vendor": run["vendor"], "model": run["model"], "verdict": verdict, "head": run["commit"],
            "approve_sha": typed, "counts": counts, "source": source}


def step_runs(task: str, steps: list) -> list:
    """(step, kind, run id) of each step of the flow; a run id the step lacks (it never ran) is the flow's own."""
    found, reviews = [], 0
    for step in steps:
        kind = step.get("kind") if isinstance(step, dict) else None
        reviews += kind == "review"
        run_id = None
        if kind in RUN_KINDS:
            run_id = str(step.get("task") or (f"{task}.r{reviews}" if kind == "review" else task + RUN_SUFFIX[kind]))
        found.append((step, kind, run_id))
    return found


def flow_records(ini, task: str, flow: dict, reviewed: str, events: dict, v2: bool = False) -> tuple[list, list]:
    """runs[] and rounds of the flow's bot steps. A worker run id repeats (worker, then bugfixer); a review run id
    never does, so a repeated one is refused. A step's egress counts as its run corroborates it (egress_kept); in
    the v2 body a review's box is its run.json's and no step contradicts its run.json on committing (held)."""
    runs, rounds, seen = [], [], set()
    for step, kind, run_id in step_runs(task, flow.get("steps") or []):
        if kind not in RUN_KINDS:
            continue
        run = run_entry(ini, run_id, kind, step.get("bot"), step, step.get("outcome"), v2)
        run["egress"] = egress_kept(run_id, kind, step, events)
        if v2:
            run.update(held(run_id, kind, step, events, run))
        runs.append(run)
        if kind == "review":
            # A review run id is new for every round (flow_step: r<n+1>); a repeat is a copied step, not a round.
            if run_id in seen:
                refuse(f"flow step {run_id} repeats a review run: a hand-edited state.json is refused as evidence")
            seen.add(run_id)
            proof = confirmed(run_id, step.get("bot"), run["commit"], events)
            verdict = proof[0] if proof else step.get("verdict")
            rounds.append(round_entry(run, reviewed, verdict, proof[1] if proof else None, "flow", proof))
    return runs, rounds


def outside_records(ini, task: str, known: set, reviewed: str, events: dict, v2: bool = False) -> tuple[list, list]:
    """runs[] and rounds of the task's runs outside the flow, from their run.finished events: their stage folder
    (checked against the event), run_record for commit, model, tokens and egress, cli from the config."""
    runs, rounds = [], []
    for run_id in sorted(set(events["runs"]) - known):
        data = events["runs"][run_id]
        found = FLOW_RUN.fullmatch(run_id)
        kind = run_id.rsplit(".", 1)[1] if found else "worker"
        review = kind.startswith("r") and kind[1:].isdigit()
        stage, spec = stage_record(run_id, data, review)
        kept = {**evidence("run_record", ini, stage, spec, read_json(stage / "result.json"), spec.get("runner")),
                "runner": spec.get("runner"), "tier": spec.get("tier")}
        if HEX64.fullmatch(str(spec.get("commit"))):
            sha1(spec["commit"], f"run {run_id} commit")
        run = run_entry(ini, run_id, "review" if review else kind, data.get("bot"), kept, data.get("outcome"), v2)
        runs.append(run)
        if review:
            proof = confirmed(run_id, data.get("bot"), run["commit"], events)
            rounds.append(round_entry(run, reviewed, proof[0] if proof else UNKNOWN, proof[1] if proof else None,
                                      "run", proof))
    return runs, rounds


def sovereign(runs: list, gate: dict) -> dict:
    """The flag of SPEC 2.5 as R2.1 sets it: every run's egress.log is a sha256 (a complete proxy log) and names no
    public host (private pairs only), and the gate ran on network none. Anything else gives no flag."""
    whole = bool(runs) and all(isinstance(r["egress"]["log"], str) and HEX64.fullmatch(r["egress"]["log"])
                               and not r["egress"]["hosts"] for r in runs)
    return {"sovereign": True} if whole and gate["network"] == "none" else {}


def usage_of(runs: list) -> dict:
    known = [r["tokens"] for r in runs if r["tokens"] != UNKNOWN]
    return {"tokens": sum(int(n) for t in known for n in t.split("/")), "known_runs": len(known),
            "unknown_runs": len(runs) - len(known), "cost": UNKNOWN}


def class_of(task: str, flow: dict) -> str:
    """The task's class: its flow's, else the store's."""
    if flow.get("class"):
        return str(flow["class"])
    state = lib("state")
    item = next((t for t in state.snapshot(state.store())["tasks"] if t.get("id") == task), None)
    if not item or not item.get("class"):
        refuse(f"the class of {task} is not known (no flow, not in the store)")
    return str(item["class"])


def brief_of(flow_folder: Path, file: str | None) -> dict:
    path, source = (Path(file), "file") if file else (flow_folder / "brief.md", "flow")
    if path.is_symlink() or not path.is_file():
        refuse("no brief: the flow has no brief.md and no --brief FILE was given")
    return {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "source": source}


def stamp() -> str:
    """Now, UTC, as a receipt writes a time."""
    return datetime.now(timezone.utc).strftime(lib("receipt").TIME)


def repo_of(task: str, given) -> str:
    """The repository of the task: --repo, else the flow's, else this project."""
    return str(given or read_json(flow_dir(task) / "state.json").get("repo") or PROJECT)


CLOSE_EVENT = {"kind": "end", "status": "closed"}  # the data of the flow.step event team flow TASK --close writes


# The trust boundary of a flow as evidence (Claude, 2026-12-18): state.json is never evidence of a flow's lifecycle or
# base; the lead's own event stream is. team flow writes the base a flow starts from into its start event, --sync
# its new base into a flow.sync event, --close its close event; attest takes the newest of them and only compares
# state.json's base and status with it, and a mismatch refuses. A stated limit, not a bug: attest trusts the lead's
# event stream, so whoever can write the lead's log can forge a flow's history.


def open_flow(task: str, flow: dict) -> tuple:
    """(the flow as evidence of a landing, the lead's events that make its life). The newest of the lead's start,
    sync and close events of the task decides: a close makes the flow history, not evidence, and build reads as
    without a flow (base and gate from gate.json, runs and rounds from the run events: the lead may drive a task by
    hand after its flow closed); otherwise state.json must hold the flow open, on the base those events hold
    (held_base). A task whose events hold no flow has none: a state.json of its own is refused."""
    life = flow_life(task)
    return flow_shown(task, flow, life), life


def flow_shown(task: str, flow: dict, life: list) -> dict:
    """state.json compared with the lead's events (life): the open flow it holds, or {} where the events hold none."""
    shown = flow if flow and not shown_closed(flow) else {}
    if not open_in(task, life):
        if flow and flow.get("status") != "closed":  # held closed: any status but closed disagrees
            refuse(NOT_OPEN[bool(life)])
        return {}
    held = held_base(life)
    if not shown or (held and shown.get("base") != held):
        refuse(NOT_SHOWN if not shown else NOT_HELD)
    return shown


def shown_closed(flow: dict) -> bool:
    """Whether state.json shows the flow closed: its status, or a closed record."""
    return flow.get("status") == "closed" or isinstance(flow.get("closed"), dict)


NOT_OPEN = {True: "the lead's events closed the flow of the task, but state.json holds it open (edited by hand)",
            False: "state.json holds a flow of the task that the lead's events do not hold"}
NOT_SHOWN = ("state.json holds no flow (missing, empty, unreadable or closed), but the lead's events hold an open "
             "flow of the task")
NOT_HELD = ("state.json's base is not the base the lead's events hold for the flow (its start event, or the newest "
            "lead flow.sync since it)")


def open_in(task: str, life: list) -> bool:
    """Whether the lead's events hold an open flow of the task: its newest start, sync or close is no close; a flow of
    before start events, by its flow.step events alone."""
    return life[-1][0] != "close" if life else stepped(task)


def flow_life(task: str) -> list:
    """The lead's events of the task that make a flow's life, oldest first, as (kind, data): "start" (team flow and
    a restart write the base it starts from), "sync" (of sync_events' shape) and "close" (team flow TASK --close)."""
    life = []
    for event in lead_events():
        data = event["data"]
        if event.get("task") != task:
            continue
        if event.get("kind") == "flow.step" and (data == CLOSE_EVENT or data.get("kind") == "start"):
            life.append(("close" if data == CLOSE_EVENT else "start", data))
        elif event.get("kind") == "flow.sync" and synced(task, data):
            life.append(("sync", data))
    return life


def life_since_start(life: list) -> list:
    """The flow's life from its newest start on (all of it without one)."""
    starts = [at for at, (kind, _) in enumerate(life) if kind == "start"]
    return life[starts[-1]:] if starts else life


def held_base(life: list) -> str | None:
    """The base the lead's events hold for an open flow: the new base of the newest flow.sync since its newest start,
    else that start's base; None where no event holds one (a flow started before start events held its base)."""
    since = life_since_start(life)
    syncs = [data["new"] for kind, data in since if kind == "sync"]
    if syncs:
        return syncs[-1]
    base = since[0][1].get("base") if since and since[0][0] == "start" else None
    return base if isinstance(base, str) and HEX40.fullmatch(base) else None


def stepped(task: str) -> bool:
    """Whether the lead's events hold any flow.step of the task (a flow of before start events wrote its steps)."""
    return any(e.get("kind") == "flow.step" and e.get("task") == task for e in lead_events())


def authority_of(task: str, reviewed: str) -> dict:
    """authority of a v2 body: the lead's newest own merge.authorized event of the task for the reviewed head (team
    merge yes), when it has one of the two exact shapes of that event; else unknown. Only lead_events are read: bin/log
    takes the event from any actor, and another actor's is ignored, however new. The newest counts even where an
    older one differs (standing, then yes). It is the lead's record, a claim and never proof; the decision's text is
    not read again here, its sha256 is the one the event recorded."""
    receipt = lib("receipt")
    unknown = {"kind": UNKNOWN, "decision": None, "decision_sha256": None, "by": None, "head": UNKNOWN}
    found = [e["data"] for e in lead_events() if e.get("kind") == "merge.authorized" and e.get("task") == task
             and e["data"].get("task") == task and e["data"].get("head") == reviewed]
    data = found[-1] if found else {}
    kind = data.get("authority")
    parts = receipt.AUTHORITY_PARTS.get(kind) if isinstance(kind, str) and kind != UNKNOWN else None
    if parts is None or set(data) != {"task", "head", "authority", *parts}:
        return unknown
    authority = {**unknown, "kind": kind, "head": reviewed, **{key: data[key] for key in parts}}
    try:
        receipt.check_authority(authority, {"reviewed": reviewed})
    except receipt.Refused:  # a value of another shape (a file written by hand): no claim is made of it
        return unknown
    return authority


def v2_parts(repo: str, task: str, change: dict, runs: list, rounds: list) -> dict:
    """What the v2 body holds beyond v1 outside gate and runs: the tree of the base in change, authority and
    independence."""
    tree = git_out(repo, "rev-parse", f"{change['base']}^{{tree}}")
    if not tree or not HEX40.fullmatch(tree):
        refuse("the tree of change.base cannot be read")
    return {"change": {**change, "base_tree": tree}, "authority": authority_of(task, change["reviewed"]),
            "independence": lib("receipt").independence_of(runs, rounds)}


def build(ini, task: str, o: dict, schema: str | None = None) -> dict:
    """The unsigned body of one landed commit, checked by receipt.check_receipt for its schema: wouf.receipt.v1 by
    default, which make stores; receipt.SCHEMA_V2 for the v2 body. Raises receipt.Refused."""
    receipt = lib("receipt")
    schema = receipt.schema_of(None, schema)  # v1 without one; any other name is refused
    v2 = schema == receipt.SCHEMA_V2
    flow = read_json(flow_dir(task) / "state.json")
    evident, life = open_flow(task, flow)
    reviewed, landed = sha1(o["--reviewed"], "--reviewed"), sha1(o["--landed"], "--landed")
    base = evident.get("base") if evident else read_json(env_dir() / "gate" / task / "gate.json").get("base")
    base = sha1(base, "change.base")
    repo = repo_of(task, o["--repo"])
    change = change_of(str(repo), base, reviewed, landed, o["--pr"])
    if evident:
        flow_base(str(repo), base, reviewed, life)
    events = run_events(task)
    gate = gate_of(evident, task, reviewed, base, events)
    runs, rounds = flow_records(ini, task, evident, reviewed, events, v2)
    more_runs, more_rounds = outside_records(ini, task, {r["run"] for r in runs}, reviewed, events, v2)
    runs, rounds = runs + more_runs, rounds + more_rounds
    for index, item in enumerate(rounds, 1):
        item["index"] = index
    klass = class_of(task, flow)
    required, approved = class_options(ini, klass)["reviews"], sum(1 for r in rounds if r["counts"])
    if approved < required:
        refuse(f"{approved} counting approvals of the reviewed head; class {klass} requires {required}")
    team = get(ini, "federation", "name")
    if not team:
        refuse("[federation] name is not set: the attestation names its team")
    body = {"schema": schema, "team": team, "signed_at": stamp(), "resigned_at": None,
            "repo": o["--repo-name"] or Path(str(repo)).resolve().name, "task": task, "class": klass,
            "brief": brief_of(flow_dir(task), o["--brief"]), "change": change,
            "gate": {key: gate[key] for key in receipt.keys_of(schema, "gate")},
            "reviews": {"required": required, "approved": approved, "rounds": rounds}, "runs": runs,
            "usage": usage_of(runs), "flags": sovereign(runs, gate),
            **(v2_parts(str(repo), task, change, runs, rounds) if v2 else {})}
    receipt.check_receipt(body, schema)
    return body


# ---------------------------------------------------------------- the store (SPEC 2.6, R3b)

def key_of(ini) -> str:
    """[federation] signing_key, checked by receipt.signing_key (outside the team folder, .pub next to it, Ed25519);
    only its .pub is read, the private key is opened by ssh-keygen alone. Refused before anything is written."""
    return lib("receipt").signing_key(get(ini, "federation", "signing_key") or "")


def team_signer(kept, key: str) -> str | None:
    """The fingerprint of the key whose .pub lies next to key, when a stored attestation (what intoto.read returned)
    carries the team's signature of its form by it: for a DSSE file exactly one entry that verifies, wherever it
    stands (intoto.team_key). Else None."""
    words = Path(f"{key}.pub").read_text(encoding="utf-8", errors="replace").split()[:2]
    with tempfile.TemporaryDirectory() as folder:
        signers = Path(folder) / "allowed_signers"
        put(signers, lib("receipt").signers_line(kept.body["team"], words) + "\n")
        return lib("intoto").team_key(kept, signers)


def signed_by(kept, key: str) -> bool:
    """Whether a stored attestation carries the team's signature by the key whose .pub lies next to key."""
    return team_signer(kept, key) is not None


def sealed(form: str, body: dict, key: str) -> tuple:
    """(bytes, what intoto.read returns of them) of body signed now by key, in the form given: a v2 body in its DSSE
    envelope (intoto.sign), a v1 body as the file of 0.2.1. Every byte the store writes comes from here or was
    found by the reader."""
    receipt, intoto = lib("receipt"), lib("intoto")
    data = intoto.sign(body, key) if form == intoto.DSSE else receipt.stored(body, receipt.sign(body, key))
    kept = intoto.read(data)
    if kept.form != form or kept.body != body:
        refuse("the signed attestation is not the body in its form")
    return data, kept


def without_times(body: dict) -> bytes:
    return lib("receipt").canonical({k: v for k, v in body.items() if k not in TIMES})


def receipt_path(landed: str) -> Path:
    path = team_dir() / "receipts" / f"{landed}.json"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        refuse(f"team/receipts/{landed}.json is no plain file")
    return path


def read_stored(path: Path) -> bytes | None:
    """The bytes of the stored file, at most one over the reader's cap (which refuses them), or None."""
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        return stream.read(lib("intoto").MAX_ENVELOPE + 1)


def kept_of(data: bytes, note_alone: bool):
    """What the one reader makes of the bytes found for the landed commit. A note without a stored file may be
    anyone's note: where it is no attestation, the refusal says so."""
    try:
        return lib("intoto").read(data)
    except lib("receipt").Refused:
        if note_alone:
            refuse("the attestation note on the landed commit holds no attestation (another note)")
        raise


def notes_env(repo: str) -> dict:
    """GIT_ENV and the caller's own git identity (its user.name and user.email, as git var tells it), which the
    notes commit needs; refused before anything is written when git has none."""
    caller = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or
              k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")}
    done = subprocess.run(["git", "-C", repo, "var", "GIT_COMMITTER_IDENT"], env=caller, capture_output=True,
                          text=True)
    found = re.fullmatch(r"(.+) <([^<>]+)> [0-9]+ [+-][0-9]{4}", done.stdout.strip()) if not done.returncode else None
    if not found:
        refuse("git has no user.name and user.email for the commit of the attestation note")
    name, email = found.groups()
    return {**GIT_ENV, "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": email}


def note_of(repo: str, landed: str) -> bytes | None:
    """The bytes of the note on landed in refs/notes/wouf-receipts, else None."""
    base = ["git", "--no-replace-objects", "-C", repo, "notes", f"--ref={NOTES_REF}"]
    listed = subprocess.run([*base, "list", landed], env=GIT_ENV, capture_output=True)
    if listed.returncode:
        return None
    shown = subprocess.run([*base, "show", landed], env=GIT_ENV, capture_output=True)
    if shown.returncode:
        refuse("the attestation note on the landed commit cannot be read")
    return shown.stdout


def write_receipt(path: Path, data: bytes, replace: bool) -> None:
    """The file, whole or not at all: written next to it, read back (a mask on the way would change the signed
    bytes), then linked in (never over an existing file) or, for resign, moved over the old one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.unlink(missing_ok=True)
    try:
        put_bytes(temp, data)
        if temp.read_bytes() != data:
            refuse("the attestation file would not hold the signed bytes")
        if replace:
            os.replace(temp, path)
        else:
            try:
                os.link(temp, path)
            except FileExistsError:
                refuse("an attestation for the landed commit was stored meanwhile")
    finally:
        temp.unlink(missing_ok=True)


def add_note(repo: str, landed: str, path: Path, data: bytes, env: dict, force: bool) -> None:
    done = subprocess.run(["git", "--no-replace-objects", "-C", repo, "notes", f"--ref={NOTES_REF}", "add",
                           *(["-f"] if force else []), "-F", str(path), landed], env=env, capture_output=True)
    if done.returncode:
        refuse("git notes add failed for the attestation note")
    if note_of(repo, landed) != data:
        refuse("the attestation note does not hold the bytes of the stored file")


def recorded(landed: str, digest: str) -> bool:
    """Whether a receipt event of the lead already holds this stored file."""
    return any(e.get("kind") in STORE_EVENTS and e["data"].get("landed") == landed
               and e["data"].get("sha256") == digest for e in lead_events())


def last_recorded(landed: str) -> str | None:
    """The sha256 of the newest receipt event of the lead for landed (STORE_EVENTS), else None."""
    found = [e["data"].get("sha256") for e in lead_events()
             if e.get("kind") in STORE_EVENTS and e["data"].get("landed") == landed]
    return found[-1] if found else None


def receipt_event(kind: str, body: dict, data: bytes) -> None:
    change = body["change"]
    lib("state").store().event_append(kind, "lead", body["task"], {
        "task": body["task"], "landed": change["landed"], "reviewed": change["reviewed"],
        "sha256": hashlib.sha256(data).hexdigest()})


def receipts_lock():
    """One store command at a time (team/receipts/.lock); event_append takes its own lock."""
    folder = team_dir() / "receipts"
    folder.mkdir(parents=True, exist_ok=True)
    handle = (folder / ".lock").open("a+b")
    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
    return handle


def store(ini, task: str, o: dict) -> str:
    """make without --dry-run: the key is checked, the body built, signed and its signature checked before anything
    is written. A stored file or note for the landed commit that holds the same attestation (all but its times) and
    a good signature by the current key is kept as it is, and only a missing part is added; any other is refused.
    The body is v2 in a DSSE envelope; over a kept v1 file the v1 body is built and compared, and the file stays."""
    receipt, intoto = lib("receipt"), lib("intoto")
    key = key_of(ini)
    o = {**o, "--repo": repo_of(task, o["--repo"])}
    landed = commit_in(o["--repo"], sha1(o["--landed"], "--landed"), "--landed")
    env = notes_env(o["--repo"])
    with receipts_lock():
        path = receipt_path(landed)
        on_file, note = read_stored(path), note_of(o["--repo"], landed)
        if on_file is not None and note is not None and on_file != note:
            refuse("the attestation note on the landed commit is not the stored file")
        data = on_file if on_file is not None else note
        kept = kept_of(data, on_file is None) if data is not None else None
        body = build(ini, task, o, receipt.SCHEMA if kept and kept.form == intoto.V1 else receipt.SCHEMA_V2)
        if kept is None:
            data, kept = sealed(intoto.DSSE, body, key)
        elif without_times(kept.body) != without_times(body):
            refuse("a different attestation for the landed commit is stored; only team attest resign replaces it")
        if not signed_by(kept, key):
            refuse("the attestation is not signed by the current key (team attest resign signs a stored one again)")
        done = []
        if on_file is None:
            write_receipt(path, data, replace=False)
            done.append(f"stored team/receipts/{landed}.json")
        if note is None:
            add_note(o["--repo"], landed, path, data, env, force=False)
            done.append(f"note {NOTES_REF}")
        kind = "receipt.resigned" if kept.body["resigned_at"] is not None else "receipt.signed"
        if not recorded(landed, hashlib.sha256(data).hexdigest()):
            receipt_event(kind, kept.body, data)
            done.append(f"event {kind}")
    return f"attestation {landed}: " + (", ".join(done) if done else f"unchanged (team/receipts/{landed}.json)")


def resigned_of(body: dict, at: str) -> dict:
    """The stored body signed again: signed_at kept, resigned_at now."""
    return {**copy.deepcopy(body), "resigned_at": at}


def same_note(note: bytes | None, kept, data: bytes) -> bool:
    """Whether the note on the landed commit, when there is one, holds the stored attestation: its bytes, or the
    same body but for its times."""
    if note is None or note == data:
        return True
    try:
        return without_times(lib("intoto").read(note).body) == without_times(kept.body)
    except lib("receipt").Refused:
        return False


def resign(ini, landed: str, o: dict) -> str:
    """team attest resign: the stored attestation of landed signed with the current key, in the form it is stored in
    (a v1 file stays {receipt, sig}, a DSSE file a DSSE file with the team's one new signature). Refused unless the
    new body without signed_at and resigned_at is byte-equal to the stored one and signed_at is kept; then the file
    and the note (git notes add -f) are replaced and receipt.resigned is written."""
    key = key_of(ini)
    landed = sha1(landed, "the landed commit")
    with receipts_lock():
        path = receipt_path(landed)
        data = read_stored(path)
        if data is None:
            refuse(f"no stored attestation for {landed} (team/receipts/{landed}.json): team attest make first")
        # Only the bytes the lead recorded last are signed again: a hand-edited file (its old signature kept or not)
        # would otherwise come out of resign as a good signature by the current key.
        if last_recorded(landed) != hashlib.sha256(data).hexdigest():
            refuse("the stored attestation is not the one the lead's newest attestation event records (an edited "
                   "file); resign signs only a recorded attestation")
        kept = lib("intoto").read(data)
        old = kept.body
        if old["change"]["landed"] != landed:
            refuse("the stored attestation is not the attestation of its file name's commit")
        repo = repo_of(old["task"], o["--repo"])
        commit_in(repo, landed, "the landed commit")
        env = notes_env(repo)
        if not same_note(note_of(repo, landed), kept, data):
            refuse("the attestation note on the landed commit holds another attestation than the stored file")
        body = resigned_of(old, stamp())
        if without_times(body) != without_times(old) or body.get("signed_at") != old["signed_at"] \
                or set(body) != set(old):
            refuse("a resign changes signed_at and resigned_at only: the new body differs in another field")
        data, new = sealed(kept.form, body, key)
        if not signed_by(new, key):
            refuse("the attestation is not signed by the current key")
        write_receipt(path, data, replace=True)
        add_note(repo, landed, path, data, env, force=True)
        receipt_event("receipt.resigned", body, data)
    return f"attestation {landed}: re-signed at {body['resigned_at']}, replaced team/receipts/{landed}.json and note " \
           f"{NOTES_REF}, event receipt.resigned{dropped(len(kept.signatures) - len(new.signatures))}"


def dropped(count: int) -> str:
    """What resign says of the entries beside the team's that the file held: the new file holds the team's new
    signature alone, and a countersignature covered the old bytes (DECISIONS 25)."""
    if count < 1:
        return ""
    return f"; {count} other signature entr{'ies' if count > 1 else 'y'} dropped: a countersignature covered the " \
           "old bytes, the new ones are countersigned anew"


# ---------------------------------------------------------------- a person's countersignature (REL022 T-M)

def recorded_file(landed: str) -> tuple:
    """(path, bytes, what intoto.read returns) of the stored DSSE attestation of landed, only where the bytes are
    the ones the lead's newest attestation event records: a person is given, and signs, no edited file. A file of
    0.2.1 holds one signature over its body and takes no second one."""
    intoto = lib("intoto")
    path = receipt_path(landed)
    data = read_stored(path)
    if data is None:
        refuse(f"no stored attestation for {landed} (team/receipts/{landed}.json): team attest make first")
    if last_recorded(landed) != hashlib.sha256(data).hexdigest():
        refuse("the stored attestation is not the one the lead's newest attestation event records (an edited "
               "file); only a recorded attestation is countersigned")
    kept = intoto.read(data)
    if kept.form != intoto.DSSE:
        refuse("the stored attestation is of the 0.2.1 form, which holds one signature and takes no "
               "countersignature")
    if kept.body["change"]["landed"] != landed:
        refuse("the stored attestation is not the attestation of its file name's commit")
    return path, data, kept


def payload_text(landed: str) -> str:
    """team attest countersign SHA --payload: the bytes the team signed (the PAE), which are ASCII. Nothing is
    written and no lock is taken. They are printed exactly or not at all: where the secret mask of every output
    would change them, a person would sign other bytes."""
    kept = recorded_file(sha1(landed, "the landed commit"))[2]
    text = kept.signed.decode("ascii")
    if mask_secrets(text, KNOWN) != text:
        refuse("the secret mask would change the attestation's bytes: they are not printed")
    return text


def read_sig(name: str) -> str:
    """The armored SSH signature in the file a person made outside WOUF. Hostile input: a plain file (a pipe or a
    device is never opened), at most MAX_SIG bytes, ASCII, the one shape receipt.SIG takes (which is shorter than
    MAX_SIG, so no file is taken by its first bytes)."""
    path = Path(name)
    try:
        plain = path.is_file()
    except OSError:  # a name the system cannot look up
        plain = False
    if not plain:
        refuse("--sig names no plain file")
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_SIG + 1)
        text = data.decode("ascii")
    except (OSError, UnicodeDecodeError):
        text = ""
    if len(text) > MAX_SIG or not lib("receipt").SIG.match(text):
        refuse(f"--sig holds no armored SSH signature (one, as ssh-keygen writes it, at most {MAX_SIG} bytes)")
    return text


def signers_file(ini, name: str) -> str:
    """--signers: the person's own signers file. One inside the project, the team folder or [guard] write_roots is
    refused, as written and where it resolves (teamlib.signer.under). That is a tripwire against a mistake, not a
    trust rule: git is asked nothing, and whoever checks the countersignature later brings their own file."""
    try:
        why = lib("signer").under(name, ini)
        size = Path(name).stat().st_size if Path(name).is_file() else None
    except (OSError, RuntimeError):  # a name the system cannot resolve, such as a link loop
        refuse("--signers cannot be resolved")
    if why:
        refuse(f"--signers must be outside {why}: a person's signers file is kept where no bot and no lead session "
               "writes")
    if size is None:
        refuse("--signers names no file")
    if size > MAX_SIGNERS:
        refuse(f"--signers is over {MAX_SIGNERS // 1024} KiB")
    return name


def countersigned_by(kept, armor: str, name: str, signers: str, key: str) -> bytes:
    """The stored bytes with armor as one more entry (intoto.countersigned), when it is a countersignature
    (intoto.human_key) by a key the signers file lists for name that is neither the team's own key nor a key that
    countersigned already. An entry is what it verifies as: no place and no keyid is read. The team's entry stays
    the one that verifies as the team's."""
    intoto = lib("intoto")
    team = team_signer(kept, key)
    if team is None:
        refuse("the attestation is not signed by the current key (team attest resign signs a stored one again)")
    who = intoto.human_key(kept, armor, name, signers)
    if who is None:
        refuse(f"--sig is no signature over the attestation's bytes (team attest countersign SHA --payload) under "
               f"the namespace {intoto.NAMESPACE_HUMAN} by a key that a plain Ed25519 line of --signers lists for "
               "--signer")
    if who == team:
        refuse("--sig is made with the team's own key: a countersignature is a person's, by a key no WOUF process "
               "holds")
    if any(intoto.human_key(kept, intoto.armor_of(entry), name, signers) == who for entry in kept.signatures):
        refuse("that key has countersigned this attestation already")
    data = intoto.countersigned(kept, armor)
    if team_signer(intoto.read(data), key) != team:
        refuse("the countersigned attestation would not carry the team's one signature")
    return data


def countersign(ini, landed: str, o: dict) -> str:
    """team attest countersign SHA --sig FILE --signer NAME --signers FILE: every check runs before anything is
    written; then the file and the note (git notes add -f) are replaced and receipt.countersigned is written, one
    set of bytes. No key is opened and nothing is signed here."""
    key = key_of(ini)
    landed = sha1(landed, "the landed commit")
    if not SIGNER_NAME.fullmatch(o["--signer"]):
        refuse("--signer takes one name of the signers file (letters, digits and . _ @ + -, no pattern)")
    signers = signers_file(ini, o["--signers"])
    armor = read_sig(o["--sig"])
    with receipts_lock():
        path, data, kept = recorded_file(landed)
        repo = repo_of(kept.body["task"], o["--repo"])
        commit_in(repo, landed, "the landed commit")
        env = notes_env(repo)
        if note_of(repo, landed) not in (None, data):
            refuse("the attestation note on the landed commit is not the stored file")
        new = countersigned_by(kept, armor, o["--signer"], signers, key)
        write_receipt(path, new, replace=True)
        try:
            add_note(repo, landed, path, new, env, force=True)
        except lib("receipt").Refused:
            write_receipt(path, data, replace=True)  # no note of the new bytes: the file holds the old ones again
            raise
        receipt_event("receipt.countersigned", kept.body, new)
    return f"attestation {landed}: countersignature added ({len(kept.signatures) + 1} signatures), replaced " \
           f"team/receipts/{landed}.json and note {NOTES_REF}, event receipt.countersigned"


def countersign_args(rest: list[str]) -> dict:
    """SHA, then --sig, --signer and --signers, each once with a value, and --repo at most once, in any order. Any
    other word is a usage error: the command takes no key (-f, --key), since it signs nothing."""
    o = {"--sig": None, "--signer": None, "--signers": None, "--repo": None}
    words = rest[1:]
    for name, value in zip(words[0::2], words[1::2]):
        if name not in o or o[name] is not None or not value:
            die(COUNTERSIGN_USAGE)
        o[name] = value
    if not rest or len(words) % 2 or None in (o["--sig"], o["--signer"], o["--signers"]):
        die(COUNTERSIGN_USAGE)
    return o


def cmd_countersign(ini, rest: list[str]) -> int:
    try:
        if len(rest) == 2 and rest[1] == "--payload":
            # Through the masked sink, which payload_text held to change nothing: say() would add a newline to
            # the bytes a person signs.
            sink(sys.stdout, payload_text(rest[0]))
            sys.stdout.flush()
        else:
            say(countersign(ini, rest[0] if rest else "", countersign_args(rest)))
    except lib("receipt").Refused as problem:
        die(f"attestation {visible(rest[0][:40])}: refused: {problem}", 1)
    return 0


# ---------------------------------------------------------------- commands

def make_args(args: list[str]) -> tuple[str, dict, bool]:
    o = {"--reviewed": None, "--landed": None, "--repo": None, "--repo-name": None, "--pr": None, "--brief": None}
    positional, dry = [], False
    it = iter(args)
    for arg in it:
        if arg in o:
            o[arg] = next(it, None)
        elif arg == "--dry-run":
            dry = True
        else:
            positional.append(arg)
    if len(positional) != 1 or not o["--reviewed"] or not o["--landed"] or None in [o[k] for k in o if k in args]:
        die("usage: team attest make TASK --reviewed SHA --landed SHA [--repo PATH] [--repo-name LABEL] [--pr N] "
            "[--brief FILE] [--dry-run]")
    if o["--pr"] is not None and not re.fullmatch(r"[1-9][0-9]{0,8}", o["--pr"]):
        die("--pr takes a pull request number from 1")
    o["--pr"] = int(o["--pr"]) if o["--pr"] else None
    task_arg(positional[0])
    return positional[0], o, dry


def cmd_receipt(ini, args: list[str]) -> int:
    action, rest = (args[0] if args else ""), args[1:]
    if action == "export":
        return lib("intoto").cmd_export(rest)
    if action == "need" and len(rest) == 1:
        task_arg(rest[0])
        try:
            klass = class_of(rest[0], read_json(flow_dir(rest[0]) / "state.json"))
        except lib("receipt").Refused as problem:
            die(f"attestation {rest[0]}: {problem}", 1)
        say(f"reviews {class_options(ini, klass)['reviews']}")
        return 0
    if action == "resign":
        o = {"--repo": None}
        if len(rest) == 3 and rest[1] == "--repo":
            o["--repo"] = rest[2]
        elif len(rest) != 1:
            die("usage: team attest resign SHA [--repo PATH]")
        try:
            say(resign(ini, rest[0], o))
        except lib("receipt").Refused as problem:
            die(f"attestation {rest[0][:40]}: refused: {problem}", 1)
        return 0
    if action == "countersign":
        return cmd_countersign(ini, rest)
    if action != "make":
        die("usage: team attest make TASK --reviewed SHA --landed SHA ... [--dry-run] | team attest resign SHA "
            "| team attest countersign SHA --payload | team attest export SHA --in-toto [--repo PATH] "
            "| team attest need TASK | team attest verify TARGET ...")
    task, o, dry = make_args(rest)
    try:
        if not dry:
            say(store(ini, task, o))
            return 0
        body = build(ini, task, o, lib("receipt").SCHEMA_V2)  # the body make would sign
    except lib("receipt").Refused as problem:
        die(f"attestation {task}: refused: {problem}", 1)
    say(lib("receipt").canonical(body).decode("ascii"))
    return 0


def do_receipt(rest: list[str]) -> int:
    """team attest ACTION ..., and under its earlier name team receipt ACTION ...: one handler, so the two names cannot
    drift. verify is teamlib.verify's own command (team verify is its earlier name): it reads no team config, and
    what follows the action word is its TARGET, whatever that is called."""
    if rest[:1] == ["verify"]:
        return lib("verify").do_verify(rest[1:])
    return cmd_receipt(config(), rest)


def task_arg(task: str) -> None:
    """A task id, never a run id (T-1.r1)."""
    problem = task_problem(task)
    if problem or "." in task:
        die(f"task {task!r}: {problem or 'a task id, not a run id'}")


# The documented name first; "receipt" is its alias, kept on the same handler.
COMMANDS = {"attest": do_receipt, "receipt": do_receipt}
