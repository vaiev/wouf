"""teamlib.receipt: the change receipt's format and signature, schema wouf.receipt.v1 (docs/RECEIPTS.md). A library
without commands: the canonical JSON of profile wouf-cj1, a strict parser of the stored file, the field checks of the
schema, and signing and checking through OpenSSH's ssh-keygen -Y with the namespace wouf-receipt-v1 and the
federation key. Building a receipt, storing it and the verify command use it; none of them lives here.

The body wouf.receipt.v2 (REL022 T-K) is v1 and the evidence fields listed at V2_ADDS, all required. check_fields
takes the key set of the body's schema; a refusal names a v2 body as `predicate`, since v2 is held only as the
predicate of a DSSE envelope. The stored file {receipt, sig}, sign and signature_ok take v1 alone.

The signature of both stored forms is made and checked here (REL022 T-L): armored signs given bytes in a namespace
and signer_of names the key that made a good signature; teamlib.intoto holds the DSSE form, signs a v2 body's PAE
under wouf-receipt-v2 and decides which form stored bytes are.

Every refusal raises Refused, whose message names a field path and a rule, never a value: the bytes of a receipt are
hostile until they are checked, and a value may hold a key. Kernel order: core <- receipt."""

from __future__ import annotations

import importlib
import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from teamlib.core import (CLASS_NAME, KNOWN, MODEL, config, get, member_problem, put, secret_in, task_problem,
                          team_dir)

SCHEMA = "wouf.receipt.v1"
SCHEMA_V2 = "wouf.receipt.v2"
ROOTS = {SCHEMA: "receipt", SCHEMA_V2: "predicate"}  # how a refusal names the body of each schema
PROFILE = "wouf-cj1"
NAMESPACE = "wouf-receipt-v1"  # never federation's wouf-a2a: an envelope signature is no receipt signature
NAMESPACE_V2 = "wouf-receipt-v2"  # the team's signature over the PAE of a DSSE envelope (teamlib.intoto), never v1's
FINGERPRINT = re.compile(rb"SHA256:[A-Za-z0-9+/]{43}")  # a key as ssh-keygen prints it
KEY_TYPE = "ssh-ed25519"
UNKNOWN = "unknown"
MAX_FILE = 64 * 1024
MAX_DEPTH = 8          # the receipt object is level 1
MAX_TEXT = 500
MAX_INT = 2 ** 53 - 1  # the integers every JSON reader holds exactly
TIME = "%Y-%m-%dT%H:%M:%SZ"
AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
# federate's SIG, written again: the armored block of ssh-keygen -Y sign, newlines allowed (tests compare the two).
SIG = re.compile(r"^-----BEGIN SSH SIGNATURE-----\n[A-Za-z0-9+/=\n]{1,4000}-----END SSH SIGNATURE-----\n?\Z")
# log's TOKEN_LIKE, written again (tests compare the two): long runs of key characters.
TOKEN_LIKE = re.compile(r"[A-Za-z0-9+_=]{32,}")
SHA = re.compile(r"[0-9a-f]{40}")           # SHA-1 repositories only in v1
SHA_PREFIX = re.compile(r"[0-9a-f]{7,40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
TEAM = re.compile(r"[a-z][a-z0-9-]{1,30}")  # federate's PEER: a [federation] name
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}")  # a runner, role or outcome name; a CLI's basename, no path
TIER = re.compile(r"(?:light|mid|strong)(?:->(?:light|mid|strong))?")  # mid->strong: ASCII for the fallback
TOKENS = re.compile(r"[0-9]{1,12}/[0-9]{1,12}/[0-9]{1,12}/[0-9]{1,12}")  # usage.TOKENS: in/cache_read/cache_write/out
HOST_PORT = re.compile(r"(?:[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?|\[[0-9A-Fa-f:.]{2,45}\]):[0-9]{1,5}")
PATH_KEY = re.compile(r"[a-z][a-z0-9_]{0,39}")  # a key a refusal may name; any other is shown as ?
VENDORS = {"claude": "anthropic", "codex": "openai", "agy": "google", "gemini": "google"}
VERDICTS = ("approve", "changes", "stale", "blocked", UNKNOWN)
NETWORKS = ("none", "bridge", "host", UNKNOWN)
EGRESS_MODES = ("proxy", "bridge", "none", "host", UNKNOWN)
MERGES = ("squash", "fast-forward")

# The keys of each object. bin/team reads COMMANDS and USAGE of every teamlib module: this one defines neither.
TOP_KEYS = ("schema", "team", "signed_at", "resigned_at", "repo", "task", "class", "brief", "change", "gate",
            "reviews", "runs", "usage", "flags")
BRIEF_KEYS = ("sha256", "source")
CHANGE_KEYS = ("base", "reviewed", "landed", "landed_parent", "tree", "files", "merge", "pr")
GATE_KEYS = ("state", "head", "base", "code", "network", "command_sha256", "complexity")
COMPLEXITY_KEYS = ("files", "functions", "failures", "accepted")
REVIEWS_KEYS = ("required", "approved", "rounds")
ROUND_KEYS = ("run", "index", "bot", "runner", "cli", "vendor", "model", "verdict", "head", "approve_sha",
              "counts", "source")
RUN_KEYS = ("run", "role", "bot", "runner", "cli", "vendor", "model", "tier", "commit", "outcome", "tokens",
            "egress")
EGRESS_KEYS = ("mode", "log", "hosts", "private", "refused")
USAGE_KEYS = ("tokens", "known_runs", "unknown_runs", "cost")
KEYS = {"top": TOP_KEYS, "change": CHANGE_KEYS, "gate": GATE_KEYS, "run": RUN_KEYS}
# What wouf.receipt.v2 adds to those objects, every key required; its two new objects follow.
V2_ADDS = {"top": ("authority", "independence"), "change": ("base_tree",),
           "gate": ("sandbox", "limits", "config_paths", "config_sha256"), "run": ("box", "commits")}
AUTHORITY_KEYS = ("kind", "decision", "decision_sha256", "by", "head")
# The keys each kind of authority holds; every other one of the three is null.
AUTHORITY_PARTS = {"standing": ("decision", "decision_sha256"), "yes": ("by",), UNKNOWN: ()}
WRITERS = ("worker", "bugfixer")  # the roles of a writer; a run is one only with commits true (parties)
INDEPENDENCE_KEYS = ("same_bot", "same_runner", "same_vendor", "same_model", "boxed")
BOXES = ("container", "bwrap", "host", UNKNOWN)      # runs[].box: host is a run without a sandbox
SANDBOXES = ("container", "bwrap", "none", UNKNOWN)  # gate.sandbox: none is a gate without one
LIMITS = ("yes", "no", UNKNOWN)
DECISION = re.compile(r"D-[0-9]{1,9}")  # state's DID, as merge.authorized holds it
NO_PATHS_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"  # the sha256 of no byte


def schema_of(receipt, schema: str | None = None) -> str:
    """The schema whose rules check a body: the one its form holds (schema), else v2 where the body says so, else
    v1."""
    if schema is not None:
        if type(schema) is not str or schema not in ROOTS:
            raise Refused(f"the schema must be {SCHEMA} or {SCHEMA_V2}")
        return schema
    return SCHEMA_V2 if type(receipt) is dict and receipt.get("schema") == SCHEMA_V2 else SCHEMA


def keys_of(schema: str, name: str) -> tuple:
    """The keys of one object of a schema: v1's, and for v2 what it adds."""
    return KEYS[name] + (V2_ADDS[name] if schema == SCHEMA_V2 else ())


class Refused(ValueError):
    """A receipt, or bytes that claim to be one, that does not pass. The message names a field and a rule, never a
    value, so it is safe to print."""


# ---------------------------------------------------------------- canonical JSON (wouf-cj1)

def json_types(value, depth: int = 0) -> None:
    """Only the JSON types, exactly: objects with text keys, arrays, text, integers, true, false and null. A float,
    a tuple or a subclass would have a second byte form, or none."""
    if depth > 4 * MAX_DEPTH:
        raise Refused("the value is nested too deep")
    kind = type(value)
    if kind is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise Refused("an object key that is not text")
            json_types(item, depth + 1)
    elif kind is list:
        for item in value:
            json_types(item, depth + 1)
    elif kind is float:
        raise Refused("a float: wouf-cj1 holds integers only")
    elif value is not None and kind not in (str, int, bool):
        raise Refused("a value that is no JSON type")


def canonical(value) -> bytes:
    """The one byte form of a value (SPEC 2.3, profile wouf-cj1): sorted keys, no spaces, ASCII escapes, no NaN.
    The signed bytes are canonical(receipt); the stored file is canonical({"receipt": ..., "sig": ...}) + newline."""
    json_types(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def child(path: str, key) -> str:
    """The path of an item. A key is named only when it looks like a schema name: other keys are input."""
    if type(key) is int:
        return f"{path}[{key}]"
    return f"{path}.{key}" if PATH_KEY.fullmatch(key) and not secret_kind(key) else f"{path}.?"


def deeper(path: str, depth: int) -> None:
    if depth > MAX_DEPTH:
        raise Refused(f"{path} is nested deeper than {MAX_DEPTH} levels")


def check_domain(receipt, root: str | None = None) -> None:
    """The value domain of a receipt (SPEC 2.3): objects with text keys, arrays, text of printable ASCII (0x20-0x7e,
    at most 500 characters), integers 0 to 2^53-1 (never a bool for one), true, false, null; nesting at most 8. The
    same for both schemas; root is the name a refusal gives the body (by default its schema's)."""
    def walk(value, path: str, depth: int) -> None:
        kind = type(value)
        if kind in (dict, list):
            deeper(path, depth)
            for key, item in (value.items() if kind is dict else enumerate(value)):
                if kind is dict:
                    if type(key) is not str:
                        raise Refused(f"{path} has a key that is not text")
                    text(key, f"a key of {path}")
                walk(item, child(path, key), depth + 1)
        elif kind is str:
            text(value, path)
        elif kind is int:
            if not 0 <= value <= MAX_INT:
                raise Refused(f"{path} is an integer outside 0 to 2^53-1")
        elif kind is float:
            raise Refused(f"{path} is a float: a receipt holds integers only")
        elif value is not None and kind is not bool:
            raise Refused(f"{path} is no JSON value")

    def text(value: str, path: str) -> None:
        if len(value) > MAX_TEXT:
            raise Refused(f"{path} is longer than {MAX_TEXT} characters")
        if not all(" " <= c <= "~" for c in value):
            raise Refused(f"{path} holds a character that is not printable ASCII (a control or non-ASCII character)")

    root = root or ROOTS[schema_of(receipt)]
    if type(receipt) is not dict:
        raise Refused(f"{root} must be an object")
    walk(receipt, root, 1)


# ---------------------------------------------------------------- the secret rule

def token_like(text: str) -> bool:
    """log's token_like: a long run of key characters that mixes upper case, lower case and digits."""
    for match in TOKEN_LIKE.finditer(text):
        word = match.group(0)
        if all(re.search(c, word) for c in ("[A-Z]", "[a-z]", "[0-9]")):
            return True
    return False


def secret_kind(text: str) -> str | None:
    """The rule of log add and federate: a key shape main's patterns know, or a random-looking token; and any value
    registered for this process."""
    if any(value and value in text for value in KNOWN):
        return "a registered secret value"
    return secret_in(text) or ("a token" if token_like(text) else None)


def refuse_secrets(receipt, root: str | None = None) -> None:
    """Before any other check, so no later diagnostic can stand next to a key. Every text of the receipt, keys
    included, and every integer as the digits it is in the file; sig is never part of a receipt. root is the name a
    refusal gives the body (by default its schema's)."""
    def walk(value, path: str, depth: int) -> None:
        kind = type(value)
        if kind in (dict, list):
            deeper(path, depth)
            for key, item in (value.items() if kind is dict else enumerate(value)):
                if kind is dict and type(key) is str and secret_kind(key):
                    found(f"a key of {path}", secret_kind(key))
                walk(item, child(path, key) if type(key) in (str, int) else f"{path}.?", depth + 1)
        elif kind in (str, int):  # an integer outside the domain is refused later; its digits need not be made
            kind_found = secret_kind(value if kind is str else str(value) if abs(value) <= MAX_INT else "")
            if kind_found:
                found(path, kind_found)

    def found(where: str, kind: str) -> None:
        raise Refused(f"{where} looks like it contains a secret ({kind}); a receipt holds ids, names, hex and "
                      "counts, never values")

    walk(receipt, root or ROOTS[schema_of(receipt)], 1)


# ---------------------------------------------------------------- field checks (SPEC 2.1)

def need(value, keys: tuple, path: str) -> dict:
    """An object with exactly these keys. An unknown key is not named: it is input."""
    if type(value) is not dict:
        raise Refused(f"{path} must be an object")
    if set(value) - set(keys):
        raise Refused(f"{path} has an unknown key")
    missing = [k for k in keys if k not in value]
    if missing:
        raise Refused(f"{path} misses the key {missing[0]}")
    return value


def matches(value, rule: re.Pattern, path: str, what: str, unknown: bool = False) -> str:
    if unknown and value == UNKNOWN:
        return value
    if type(value) is not str or not rule.fullmatch(value):
        raise Refused(f"{path} must be {what}" + (" or unknown" if unknown else ""))
    return value


def sha(value, path: str, unknown: bool = False) -> str:
    return matches(value, SHA, path, "40 lower-case hex (a SHA-1 commit id)", unknown)


def whole(value, path: str, low: int = 0) -> int:
    if type(value) is not int or not low <= value <= MAX_INT:
        raise Refused(f"{path} must be a whole number from {low}")
    return value


def one_of(value, choices: tuple, path: str):
    if type(value) is not str or value not in choices:
        raise Refused(f"{path} must be one of: {', '.join(choices)}")
    return value


def moment(value, path: str) -> datetime:
    try:
        if type(value) is not str or not AT.fullmatch(value):
            raise ValueError
        return datetime.strptime(value, TIME).replace(tzinfo=timezone.utc)
    except ValueError:
        raise Refused(f"{path} must be a real UTC time YYYY-MM-DDTHH:MM:SSZ") from None


def named(value, check, path: str, what: str) -> str:
    if type(value) is not str or check(value):
        raise Refused(f"{path} must be {what}")
    return value


def check_brief(brief, root: str = "receipt") -> None:
    need(brief, BRIEF_KEYS, f"{root}.brief")
    matches(brief["sha256"], SHA256, f"{root}.brief.sha256", "64 lower-case hex")
    one_of(brief["source"], ("flow", "file"), f"{root}.brief.source")


def check_change(change, schema: str = SCHEMA) -> dict:
    path = f"{ROOTS[schema]}.change"
    need(change, keys_of(schema, "change"), path)
    for key in ("base", "reviewed", "landed", "landed_parent", "tree"):
        sha(change[key], f"{path}.{key}")
    whole(change["files"], f"{path}.files", 1)  # files = 0: no change to vouch for
    one_of(change["merge"], MERGES, f"{path}.merge")
    if change["pr"] is not None:
        whole(change["pr"], f"{path}.pr", 1)
    if change["merge"] != "fast-forward" and change["landed_parent"] != change["base"]:
        raise Refused(f"{path}.landed_parent must equal {path}.base unless the merge is fast-forward")
    return change


def check_gate(gate, change: dict, schema: str = SCHEMA) -> None:
    root = ROOTS[schema]
    path = f"{root}.gate"
    need(gate, keys_of(schema, "gate"), path)
    one_of(gate["state"], ("green",), f"{path}.state")
    sha(gate["head"], f"{path}.head")
    sha(gate["base"], f"{path}.base")
    if gate["code"] is not None and (type(gate["code"]) is not int or gate["code"] != 0):
        raise Refused(f"{path}.code must be 0 or null (no gate command) for a green gate")
    one_of(gate["network"], NETWORKS, f"{path}.network")
    matches(gate["command_sha256"], SHA256, f"{path}.command_sha256", "64 lower-case hex", unknown=True)
    if gate["complexity"] != UNKNOWN:
        need(gate["complexity"], COMPLEXITY_KEYS, f"{path}.complexity")
        for key in COMPLEXITY_KEYS:
            whole(gate["complexity"][key], f"{path}.complexity.{key}")
    if gate["head"] != change["reviewed"]:
        raise Refused(f"{path}.head must equal {root}.change.reviewed")
    if gate["base"] != change["base"]:
        raise Refused(f"{path}.base must equal {root}.change.base")


def check_tool(item: dict, path: str) -> None:
    """runner, cli, vendor and model of a round or a run: names from the config, the CLI's basename only."""
    matches(item["runner"], NAME, f"{path}.runner", "a runner name")
    matches(item["cli"], NAME, f"{path}.cli", "the basename of the CLI program (no path)")
    if item["vendor"] != VENDORS.get(item["cli"], UNKNOWN):
        raise Refused(f"{path}.vendor must be the vendor of {path}.cli (claude: anthropic, codex: openai, "
                      "agy and gemini: google, else unknown)")
    matches(item["model"], MODEL, f"{path}.model", "a model name, default or unknown")


def counts(item: dict, reviewed: str) -> bool:
    """The rule of flow.py and team merge propose: an approve on exactly the reviewed head, whose typed sha is a
    prefix of it of 7 to 40 hex."""
    typed = item["approve_sha"]
    return (item["verdict"] == "approve" and item["head"] == reviewed and type(typed) is str
            and SHA_PREFIX.fullmatch(typed) is not None and reviewed.startswith(typed))


def check_reviews(reviews, change: dict, root: str = "receipt") -> None:
    path = f"{root}.reviews"
    need(reviews, REVIEWS_KEYS, path)
    whole(reviews["required"], f"{path}.required")
    whole(reviews["approved"], f"{path}.approved")
    if type(reviews["rounds"]) is not list:
        raise Refused(f"{path}.rounds must be a list")
    for index, item in enumerate(reviews["rounds"]):
        at = f"{path}.rounds[{index}]"
        need(item, ROUND_KEYS, at)
        named(item["run"], task_problem, f"{at}.run", "a run id")
        whole(item["index"], f"{at}.index", 1)
        named(item["bot"], member_problem, f"{at}.bot", "a bot id")
        check_tool(item, at)
        one_of(item["verdict"], VERDICTS, f"{at}.verdict")
        sha(item["head"], f"{at}.head", unknown=True)
        if item["approve_sha"] is not None:
            matches(item["approve_sha"], SHA_PREFIX, f"{at}.approve_sha", "7 to 40 lower-case hex or null")
        if type(item["counts"]) is not bool:
            raise Refused(f"{at}.counts must be true or false")
        one_of(item["source"], ("flow", "run"), f"{at}.source")
        if item["counts"] and not counts(item, change["reviewed"]):
            raise Refused(f"{at}.counts is true, but only an approve on {root}.change.reviewed whose approve_sha "
                          "is a prefix of it (7 to 40 hex) counts")
    if reviews["approved"] != sum(1 for item in reviews["rounds"] if item["counts"]):
        raise Refused(f"{path}.approved must be the number of rounds that count")


def check_runs(runs, schema: str = SCHEMA) -> list:
    root = ROOTS[schema]
    if type(runs) is not list:
        raise Refused(f"{root}.runs must be a list")
    for index, item in enumerate(runs):
        at = f"{root}.runs[{index}]"
        need(item, keys_of(schema, "run"), at)
        named(item["run"], task_problem, f"{at}.run", "a run id")
        matches(item["role"], NAME, f"{at}.role", "a role name")
        named(item["bot"], member_problem, f"{at}.bot", "a bot id")
        check_tool(item, at)
        matches(item["tier"], TIER, f"{at}.tier", "light, mid, strong or a fallback such as mid->strong",
                unknown=True)
        sha(item["commit"], f"{at}.commit", unknown=True)
        matches(item["outcome"], NAME, f"{at}.outcome", "an outcome name")
        matches(item["tokens"], TOKENS, f"{at}.tokens", "in/cache_read/cache_write/out numbers", unknown=True)
        egress = need(item["egress"], EGRESS_KEYS, f"{at}.egress")
        one_of(egress["mode"], EGRESS_MODES, f"{at}.egress.mode")
        if egress["log"] is not None:
            matches(egress["log"], SHA256, f"{at}.egress.log", "64 lower-case hex, null", unknown=True)
        hosts = egress["hosts"]
        if type(hosts) is not list or not all(type(h) is str and HOST_PORT.fullmatch(h) for h in hosts):
            raise Refused(f"{at}.egress.hosts must be a list of host:port")
        if hosts != sorted(set(hosts)):
            raise Refused(f"{at}.egress.hosts must be sorted, each once")
        whole(egress["private"], f"{at}.egress.private")
        whole(egress["refused"], f"{at}.egress.refused")
    return runs


def check_usage(usage, runs: list, root: str = "receipt") -> None:
    path = f"{root}.usage"
    need(usage, USAGE_KEYS, path)
    for key in ("tokens", "known_runs", "unknown_runs"):
        whole(usage[key], f"{path}.{key}")
    if usage["cost"] != UNKNOWN:
        raise Refused(f"{path}.cost must be unknown (there is no price table)")
    known = [item["tokens"] for item in runs if item["tokens"] != UNKNOWN]
    if usage["known_runs"] != len(known) or usage["unknown_runs"] != len(runs) - len(known):
        raise Refused(f"{path}.known_runs and unknown_runs must count the runs with and without token numbers")
    if usage["tokens"] != sum(int(n) for tokens in known for n in tokens.split("/")):
        raise Refused(f"{path}.tokens must be the sum of the known token numbers of {root}.runs")


def check_fields(receipt, schema: str | None = None) -> None:
    """The fields of a body and their rules, on one that passed refuse_secrets and check_domain. The key set is its
    schema's: wouf.receipt.v1, or wouf.receipt.v2 where the body says so (v1 and what V2_ADDS lists, check_v2).
    A form that holds one schema alone passes it as schema: the stored file {receipt, sig} is v1."""
    schema = schema_of(receipt, schema)
    root = ROOTS[schema]
    need(receipt, keys_of(schema, "top"), root)
    if receipt["schema"] != schema:
        raise Refused(f"{root}.schema must be {schema}")
    matches(receipt["team"], TEAM, f"{root}.team", "a [federation] name (a-z, 0-9, -)")
    signed = moment(receipt["signed_at"], f"{root}.signed_at")
    if receipt["resigned_at"] is not None and moment(receipt["resigned_at"], f"{root}.resigned_at") < signed:
        raise Refused(f"{root}.resigned_at must not be earlier than {root}.signed_at")
    if type(receipt["repo"]) is not str or not receipt["repo"].strip():
        raise Refused(f"{root}.repo must be a label")
    named(receipt["task"], task_problem, f"{root}.task", "a task id")
    matches(receipt["class"], CLASS_NAME, f"{root}.class", "a class name")
    check_brief(receipt["brief"], root)
    change = check_change(receipt["change"], schema)
    check_gate(receipt["gate"], change, schema)
    check_reviews(receipt["reviews"], change, root)
    check_usage(receipt["usage"], check_runs(receipt["runs"], schema), root)
    flags = receipt["flags"]  # only true flags: {"sovereign": 1} is no flag
    if type(flags) is dict and set(flags) - {"sovereign"}:
        raise Refused(f"{root}.flags has an unknown key")
    if type(flags) is not dict or (flags and flags["sovereign"] is not True):
        raise Refused(f'{root}.flags must be {{}} or {{"sovereign": true}}')
    if schema == SCHEMA_V2:
        check_v2(receipt, root)


# ---------------------------------------------------------------- what wouf.receipt.v2 adds (REL022 T-K)

def check_gate_v2(gate: dict, path: str) -> None:
    """gate.sandbox, limits, config_paths and config_sha256: what team gate wrote into gate.json on the lead's
    computer. A limit needs a sandbox; the count of changed configuration paths and the sha256 of their list are
    known together, and no path is the sha256 of no byte."""
    one_of(gate["sandbox"], SANDBOXES, f"{path}.sandbox")
    one_of(gate["limits"], LIMITS, f"{path}.limits")
    if gate["limits"] == "yes" and gate["sandbox"] not in ("container", "bwrap"):
        raise Refused(f"{path}.limits must not be yes unless {path}.sandbox is container or bwrap")
    count, digest = gate["config_paths"], gate["config_sha256"]
    if count != UNKNOWN:
        whole(count, f"{path}.config_paths")
    matches(digest, SHA256, f"{path}.config_sha256", "64 lower-case hex", unknown=True)
    if (count == UNKNOWN) != (digest == UNKNOWN) or (count == 0) != (digest == NO_PATHS_SHA256):
        raise Refused(f"{path}.config_paths and {path}.config_sha256 must be unknown together, and the count 0 "
                      "goes with the sha256 of no path")


def check_boxes(runs: list, path: str) -> None:
    """runs[].box, and its one tie to v1: a run on the host has no sandbox, so where box or egress.mode says host the
    other says host or unknown."""
    for index, item in enumerate(runs):
        at = f"{path}[{index}]"
        said = {one_of(item["box"], BOXES, f"{at}.box"), item["egress"]["mode"]}
        if "host" in said and said - {"host", UNKNOWN}:
            raise Refused(f"{at}.box and {at}.egress.mode must agree on host: where one is host, the other is host "
                          "or unknown")


def check_commits(runs: list, path: str) -> None:
    """runs[].commits: true where the run's own record shows it could commit, false where it shows it could not,
    else the word unknown. No other value, and no number, reads as one of them."""
    for index, item in enumerate(runs):
        value = item["commits"]
        if not (value is True or value is False or (type(value) is str and value == UNKNOWN)):
            raise Refused(f"{path}[{index}].commits must be true, false or unknown")


def check_rounds(rounds: list, runs: list, root: str) -> None:
    """Each round is exactly one entry of runs[], and no two rounds are the same run: independence reads a counting
    review's box and tool there, and one review run is one approval at most."""
    if len({item["run"] for item in rounds}) != len(rounds):
        raise Refused(f"{root}.reviews.rounds must not name a run twice")
    for index, item in enumerate(rounds):
        found = [run for run in runs if run["run"] == item["run"]]
        if len(found) != 1 or found[0]["role"] != "review" or found[0]["commit"] != item["head"] or \
                any(found[0][key] != item[key] for key in ("bot", "runner", "cli", "vendor", "model")):
            raise Refused(f"{root}.reviews.rounds[{index}] must be exactly one entry of {root}.runs: its run, with "
                          "role review, its bot, runner, cli, vendor and model, and its head as commit")


def check_authority(authority, change: dict, root: str = ROOTS[SCHEMA_V2]) -> None:
    """authority, the lead's record of who held merge authority (team merge yes), never proof: standing names an
    owner decision and the sha256 of its text, yes names a handle, unknown names nothing; a known kind is for the
    reviewed head, an unknown one for none."""
    path = f"{root}.authority"
    need(authority, AUTHORITY_KEYS, path)
    kind = one_of(authority["kind"], tuple(AUTHORITY_PARTS), f"{path}.kind")
    if {key for key in ("decision", "decision_sha256", "by") if authority[key] is not None} != \
            set(AUTHORITY_PARTS[kind]):
        raise Refused(f"{path}: standing holds decision and decision_sha256, yes holds by, unknown holds none of "
                      "them, and every other one of the three is null")
    if kind == "standing":
        matches(authority["decision"], DECISION, f"{path}.decision", "a decision id D-<n>")
        matches(authority["decision_sha256"], SHA256, f"{path}.decision_sha256", "64 lower-case hex")
    elif kind == "yes":
        matches(authority["by"], NAME, f"{path}.by", "a handle")
        if authority["by"] == UNKNOWN:
            raise Refused(f"{path}.by must name a handle: where nobody is named, kind is unknown")
    if authority["head"] != (UNKNOWN if kind == UNKNOWN else change["reviewed"]):
        raise Refused(f"{path}.head must equal {root}.change.reviewed, and be unknown where kind is unknown")


def shared(writers: list, reviewers: list, key: str, unknown: tuple = (UNKNOWN,)):
    """Whether a counting review ran on the same value of key as a writer: true where a known value is on both
    sides, else unknown where a value on either side is not known, else false."""
    wrote, reviewed = ({run[key] for run in runs} for runs in (writers, reviewers))
    if (wrote & reviewed) - set(unknown):
        return True
    return UNKNOWN if (wrote | reviewed) & set(unknown) else False


def parties(runs: list, rounds: list) -> tuple:
    """(writers, compared, reviewers) of a body, the one definition for the checker and for verify's line
    (DECISIONS 22: positive evidence). A writer is named by nothing but the record that its run could commit: a run
    with one of the roles WRITERS whose commits is true. Beside a writer, a run of those roles whose commits is
    unknown is compared as well, because it may have written; it is no writer, and without a writer nothing is
    compared. A run whose commits is false, or with any other role, is neither. A reviewer is the run of a round
    that counts."""
    counting = {item["run"] for item in rounds if item["counts"]}
    named = [run for run in runs if run["role"] in WRITERS]
    writers = [run for run in named if run["commits"] is True]
    compared = [run for run in named if run["commits"] == UNKNOWN] if writers else []
    return writers, compared, [run for run in runs if run["role"] == "review" and run["run"] in counting]


def independence_of(runs: list, rounds: list) -> dict:
    """independence, from the body alone: the builder writes it and the checker computes it again, over the writers,
    the runs compared beside them and the reviewers of parties. same_bot, same_runner, same_vendor and same_model
    say whether a reviewer shares that value with a writer or a compared run (shared; the model `default` is not
    known: the runner chose it). boxed is false where one of them ran on the host, true where every one of them ran
    in a container or under bwrap, else unknown. Without a writer (no run shown to commit) or a counting round
    every value is unknown. The values are what the lead's config named, not what a model observed."""
    shown, compared, reviewers = parties(runs, rounds)
    writers = shown + compared
    if not shown or not reviewers:
        return dict.fromkeys(INDEPENDENCE_KEYS, UNKNOWN)
    boxes = {run["box"] for run in writers + reviewers}
    return {"same_bot": shared(writers, reviewers, "bot"), "same_runner": shared(writers, reviewers, "runner"),
            "same_vendor": shared(writers, reviewers, "vendor"),
            "same_model": shared(writers, reviewers, "model", (UNKNOWN, "default")),
            "boxed": False if "host" in boxes else UNKNOWN if UNKNOWN in boxes else True}


def check_v2(receipt: dict, root: str) -> None:
    """What wouf.receipt.v2 adds, on a body whose v1 fields passed: the tree of the base, the gate's sandbox, each
    run's box, authority and independence. No rule here lets a value that is not known stand as a claim."""
    change, runs, rounds = receipt["change"], receipt["runs"], receipt["reviews"]["rounds"]
    matches(change["base_tree"], SHA, f"{root}.change.base_tree", "40 lower-case hex (a SHA-1 tree id)")
    check_gate_v2(receipt["gate"], f"{root}.gate")
    check_boxes(runs, f"{root}.runs")
    check_commits(runs, f"{root}.runs")
    check_rounds(rounds, runs, root)
    check_authority(receipt["authority"], change, root)
    stated = need(receipt["independence"], INDEPENDENCE_KEYS, f"{root}.independence")
    if any(type(value) is not bool and value != UNKNOWN for value in stated.values()):
        raise Refused(f"{root}.independence holds true, false or unknown")
    if stated != independence_of(runs, rounds):
        raise Refused(f"{root}.independence must be what {root}.runs and the counting rounds give")


def check_receipt(receipt, schema: str | None = None) -> None:
    """Every rule a body meets before it is signed or believed: the secret rule first, the value domain, then the
    fields of its schema (check_fields; schema where the form holds one schema alone)."""
    schema = schema_of(receipt, schema)
    refuse_secrets(receipt, ROOTS[schema])
    check_domain(receipt, ROOTS[schema])
    check_fields(receipt, schema)


# ---------------------------------------------------------------- the stored file

def unique(pairs: list) -> dict:
    """json object_pairs_hook: a repeated key would be a second reading of one signed object."""
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise Refused("a key appears twice in one object")
    return dict(pairs)


def no_constant(name: str):
    raise Refused("NaN or Infinity: not wouf-cj1")


def no_float(text: str):
    raise Refused("a float: a receipt holds integers only")


def stored(receipt, sig: str) -> bytes:
    """The bytes of the stored file: canonical({"receipt": ..., "sig": ...}) and one newline, at most 64 KiB."""
    check_receipt(receipt, SCHEMA)
    if type(sig) is not str or not SIG.match(sig):
        raise Refused("sig is not one armored SSH signature")
    data = canonical({"receipt": receipt, "sig": sig}) + b"\n"
    if len(data) > MAX_FILE:
        raise Refused("the receipt file would be over 64 KiB")
    return data


def bracket_depth(text: str) -> int:
    """The deepest nesting of [ and { outside JSON strings. Checked before json.loads, because whether the
    decoder raises RecursionError on deep input depends on the Python version (3.14 parses 5000 levels)."""
    depth = deepest = 0
    in_string = escaped = False
    for char in text:
        if escaped:
            escaped = False
        elif in_string:
            escaped = char == "\\"
            in_string = char != '"'
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            deepest = max(deepest, depth)
        elif char in "]}":
            depth -= 1
    return deepest


def parse(data: bytes) -> dict:
    """The stored file, read strictly: at most 64 KiB of ASCII, JSON without a repeated key, a float, NaN or
    Infinity; exactly receipt and sig; sig one armored signature; the receipt passing check_receipt; and the bytes
    equal to the canonical form of what they parse to, so a receipt has one byte form. The signature is not checked
    here (signature_ok)."""
    if type(data) is not bytes:
        raise Refused("a receipt file is read as bytes")
    if len(data) > MAX_FILE:
        raise Refused("the receipt file is over 64 KiB")
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        raise Refused("the receipt file holds a byte that is not ASCII") from None
    if bracket_depth(text) > 4 * MAX_DEPTH:
        raise Refused("the receipt file is nested too deep")
    try:
        value = json.loads(text, object_pairs_hook=unique, parse_constant=no_constant, parse_float=no_float)
    except Refused:
        raise
    except RecursionError:
        raise Refused("the receipt file is nested too deep") from None
    except ValueError:
        raise Refused("the receipt file is not JSON") from None
    if type(value) is not dict or set(value) != {"receipt", "sig"}:
        raise Refused("the receipt file must hold exactly receipt and sig")
    if type(value["sig"]) is not str or not SIG.match(value["sig"]):
        raise Refused("sig is not one armored SSH signature")
    refuse_secrets(value["receipt"], ROOTS[SCHEMA])
    check_domain(value["receipt"], ROOTS[SCHEMA])
    if data != canonical(value) + b"\n":
        raise Refused(f"the receipt file is not in its canonical form ({PROFILE}, one newline at the end)")
    check_fields(value["receipt"], SCHEMA)  # this form holds v1 alone: a v2 body is a DSSE predicate
    return value


# ---------------------------------------------------------------- signature (SPEC 2.4)

def signer():
    """teamlib.signer, the rule this module shares with bin/federate: where the key may be, which ssh-keygen runs and
    how. Loaded by name: a leaf module imports no other leaf."""
    return importlib.import_module("teamlib.signer")


def ssh_keygen() -> str:
    found = shutil.which("ssh-keygen")
    if not found:
        raise Refused("ssh-keygen (OpenSSH 8.7 or newer) is needed to sign and check receipts")
    binary, problem = signer().keygen(found)
    if problem:
        raise Refused(problem)
    return binary


def signing_key(value: str | None = None) -> str:
    """The path of the federation's private key, [federation] signing_key (or value), checked as federate does:
    outside the team folder, the project and [guard] write_roots (teamlib.signer), its .pub next to it, Ed25519. The
    private key itself is never opened here; only ssh-keygen reads it."""
    if value is None:  # a library refuses, it never exits: no config.ini is no key
        value = get(config(), "federation", "signing_key") if (team_dir() / "config.ini").is_file() else ""
    if not value:
        raise Refused("set [federation] signing_key in team/config.ini to an Ed25519 key outside the team folder")
    path = Path(value).expanduser().resolve()
    problem = signer().key_problem(value)
    if problem:
        raise Refused(problem)
    if not path.is_file():
        raise Refused("[federation] signing_key: no such file")
    public = Path(f"{path}.pub")  # the key type is read from here
    if not public.is_file():
        raise Refused("[federation] signing_key needs its .pub next to it (ssh-keygen writes both)")
    if public.read_text(encoding="utf-8", errors="replace").split()[:1] != [KEY_TYPE]:
        raise Refused("[federation] signing_key must be an Ed25519 key (ssh-keygen -t ed25519)")
    return str(path)


def armored(data: bytes, namespace: str, key: str | None = None) -> str:
    """One armored SSH signature over data in namespace, made by ssh-keygen with the federation key (signing_key,
    teamlib.signer). It signs what it is given: its two callers are sign (the checked v1 body) and teamlib.intoto.sign
    (the PAE of a checked v2 body), and a test holds that there is no third."""
    path = signing_key(key)
    try:
        done = signer().sign(ssh_keygen(), path, namespace, data)
    except subprocess.TimeoutExpired:
        raise Refused(signer().TIMED_OUT) from None
    signature = done.stdout.decode("ascii", "replace")
    if done.returncode or not SIG.match(signature):
        raise Refused(f"ssh-keygen could not sign the receipt: {signer().said(done.stderr)}")
    return signature


def sign(receipt, key: str | None = None) -> str:
    """The armored signature of canonical(receipt), namespace wouf-receipt-v1, made by ssh-keygen with the
    federation key. The receipt passes check_receipt first: no key shape reaches the signed bytes."""
    check_receipt(receipt, SCHEMA)  # the namespace wouf-receipt-v1 signs v1 alone
    return armored(canonical(receipt), NAMESPACE, key)


def signers_line(team: str, public: list) -> str:
    """The allowed_signers line that trusts one public key (its type and base64 words) for a team's attestations of
    both forms: a line that names wouf-receipt-v1 alone does not verify a DSSE attestation (DECISIONS 24)."""
    return f'{team} namespaces="{NAMESPACE},{NAMESPACE_V2}" {" ".join(public[:2])}'


PLAIN_LINE = re.compile(
    r'[ \t]*([^ \t"#][^ \t"]*)[ \t]+(?:((?:[A-Za-z-]+="[^ \t"]*",)*[A-Za-z-]+="[^ \t"]*")[ \t]+)?'
    r'ssh-ed25519[ \t]+AAAAC3NzaC1lZDI1NTE5[A-Za-z0-9+/]{48}(?:[ \t].*)?')
UNSAFE = re.compile(r"['\\\x00-\x08\x0a-\x1f\x7f-\x9f]")
OPTIONS = {"namespaces", "valid-after", "valid-before"}


def trusted_lines(text: str, principal: str) -> list[str]:
    """The allowed_signers lines that trust a plain Ed25519 key for principal: federate's trusted_lines, written
    again (tests compare the two on one table). Other key types and CA lines never count, whatever ssh-keygen would
    accept. A line counts only in one form (DECISIONS 28), so that this rule and ssh-keygen read the same key from
    it: no single quote, backslash or control character; split at blank and tab, a principals word without a double
    quote, at most one options word (namespaces, valid-after, valid-before, each once, values quoted and without a
    blank), the word ssh-ed25519, a key word of 68 base64 characters that starts as an Ed25519 key does, and after
    it nothing or a comment. Every other line is skipped."""
    found = []
    for line in text.split("\n"):
        form = None if UNSAFE.search(line) else PLAIN_LINE.fullmatch(line)
        names = [name.lower() for name in re.findall(r'(?:^|",)([A-Za-z-]+)="', form.group(2) or "")] if form else []
        if form and principal in form.group(1).split(",") and len(set(names)) == len(names) and set(names) <= OPTIONS:
            found.append(line)
    return found


def verify_time(stamp: str) -> str:
    """A receipt time as ssh-keygen's verify-time takes it: 2026-11-06T12:00:00Z -> 20261106120000Z. ssh-keygen
    takes only YYYYMMDD[HHMM[SS]][Z] and exits 255 on the ISO form; Z keeps it UTC."""
    t = moment(stamp, "the time")
    return f"{t.year:04d}{t.month:02d}{t.day:02d}{t.hour:02d}{t.minute:02d}{t.second:02d}Z"


def signature_time(receipt: dict) -> str:
    """The time a signature is checked at: resigned_at when set, else signed_at."""
    return receipt["resigned_at"] if receipt.get("resigned_at") is not None else receipt["signed_at"]


def keygen_checks(command: list, files: dict, data: bytes):
    """ssh-keygen -Y <command> over data, with the named texts as files in a temp folder (each written through the
    masked sink, as federate does: a mask can only fail the check) and passed by their option. The finished process,
    or None where it could not run or did not end in time."""
    with tempfile.TemporaryDirectory() as folder:
        for index, (option, text) in enumerate(files.items()):
            put(Path(folder) / str(index), text)
            command = [*command, option, str(Path(folder) / str(index))]
        try:
            return subprocess.run(command, input=data, capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None


def signer_of(data: bytes, sig, principal: str, namespace: str, at: str, signers, revoked=None,
              binary: str | None = None) -> str | None:
    """The fingerprint (SHA256:...) of the key that made sig, when sig is one armored SSH signature over data in
    namespace by a key the signers file trusts for principal at the time `at` (a time as a body writes it): only
    plain Ed25519 lines count (trusted_lines), their namespaces, valid-after and valid-before hold, and a key listed
    in revoked (when that file exists) fails. Else None. The fingerprint is the one ssh-keygen prints for the key
    that verified, never a value of the checked file. binary is the ssh-keygen to run: the checked one (ssh_keygen)
    unless the caller names its own, as team attest verify does, which reads no team config."""
    if type(sig) is not str or not SIG.match(sig):
        return None
    try:
        lines = trusted_lines(Path(signers).read_text(encoding="utf-8"), principal)
    except (OSError, UnicodeError):
        return None
    if not lines:
        return None
    command = [binary or ssh_keygen(), "-Y", "verify", "-I", principal, "-n", namespace,
               "-O", f"verify-time={verify_time(at)}"]
    if revoked is not None and (Path(revoked).exists() or Path(revoked).is_symlink()):
        command += ["-r", str(revoked)]
    done = keygen_checks(command, {"-f": "".join(f"{line}\n" for line in lines), "-s": sig}, data)
    found = FINGERPRINT.search(done.stdout) if done is not None and done.returncode == 0 else None
    return found.group().decode("ascii") if found else None


def listed(data: bytes, sig, principal: str, namespace: str, at: str, signers, binary: str | None = None) -> bool:
    """Whether sig is a good SSH signature over data in namespace (ssh-keygen -Y check-novalidate) by a key that a
    plain Ed25519 line of the signers file lists for principal and that is valid at the time `at` (-Y
    find-principals, which does not read a line's namespaces option). It trusts nothing: it only tells why signer_of
    said no, namely that such a line does not allow the namespace. Revocation is not looked at, and a line whose
    principals hold a negation (!name) answers no: whether such a line names the principal is ssh-keygen's to say."""
    if type(sig) is not str or not SIG.match(sig):
        return False
    try:
        lines = trusted_lines(Path(signers).read_text(encoding="utf-8"), principal)
    except (OSError, UnicodeError):
        return False
    tool = binary or ssh_keygen()
    good = keygen_checks([tool, "-Y", "check-novalidate", "-n", namespace], {"-s": sig}, data) if lines else None
    if good is None or good.returncode:
        return False
    found = keygen_checks([tool, "-Y", "find-principals", "-O", f"verify-time={verify_time(at)}"],
                          {"-f": "".join(f"{line}\n" for line in lines), "-s": sig}, b"")
    names = found.stdout.split() if found is not None and found.returncode == 0 else []
    return principal.encode("ascii") in names and not any(name.startswith(b"!") for name in names)


def signature_ok(receipt, sig, signers, revoked=None) -> bool:
    """Whether sig is a good wouf-receipt-v1 signature over canonical(receipt) by a key the signers file trusts for
    the receipt's team, at the receipt's time: only plain Ed25519 lines count, their valid-after and valid-before
    hold at that time, and a key listed in revoked (when that file exists) fails. A receipt that does not pass
    check_receipt is never well signed."""
    try:
        check_receipt(receipt, SCHEMA)
    except Refused:
        return False
    return signer_of(canonical(receipt), sig, receipt["team"], NAMESPACE, signature_time(receipt), signers,
                     revoked) is not None
