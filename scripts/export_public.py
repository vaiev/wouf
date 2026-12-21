#!/usr/bin/env python3
"""Write the public history of a release: one public commit per landed change (Python 3.9+, stdlib, git).

Usage: scripts/export_public.py --dev REPO --from A --to B --public REPO2 --author 'NAME <MAIL>'
                                --deny FILE [--allow FILE] [--receipts DIR --key SHA256:...] [--branch main]
                                [--subject FULL_ID=TEXT]... [--dry-run]

It walks the first-parent commits of the development repository REPO after A up to B and writes, onto the branch of
REPO2 (default main) whose tip holds A's exported tree, one commit per development commit: the same tree, plus the
folder receipts/ of the public tip with every attestation of DIR (files <landed commit>.json) whose landed commit is
that change or an earlier one in the range. Each public commit has NAME <MAIL> as author and committer, the
development commit's dates, its subject without a trailing "(#N)", and one trailer: Signed-off-by for NAME <MAIL>. The
development commit's body is dropped, and with it every other trailer.

Before anything is written to REPO2 a leak scan reads every blob of every tree in the range, also of files B no
longer has, and every subject: the key patterns of the pack (teamlib.core.SECRET_PATTERNS), private, shared and
link-local addresses, and each line of FILE, matched without regard to case (host names and account names the owner
keeps out of the public; FILE must lie outside both repositories). One finding ends exit 1 with the commit, the path
and the rule, never the value, and REPO2 unchanged. Without --deny it stops and says why the list is needed. --allow
FILE, also outside both repositories, takes lines 'RULE: PATH' for test fixtures; a deny line cannot be allowed. Path
names, the subjects (the first line of each message) and every attestation of the range, as stored and its decoded
DSSE payload, are scanned too, and none of them can be allowed. A subject that names a pull request (#N) or holds a
trailer or a noreply address stops the export (exit 1); --subject FULL_ID=TEXT gives that commit another subject,
checked the same way.

Only trees and blobs are copied into REPO2, never a development commit: a clone holding the landed commit would make
team attest verify compare commits, not trees. With --receipts, every attestation whose landed commit lies in the
range is checked against its public commit (team attest verify FILE --repo REPO2 --commit C --key KEY, with the
public tip's receipts/allowed_signers); one that does not end verified-tree ends exit 1 and the branch is not moved.
Only then is the branch set to the last new commit. It never pushes, tags or signs: it prints the commands the owner
runs. --dry-run prints the plan (one line per commit: subject, tree, attestations) and writes nothing.

Exit 0 done (or planned), 1 a finding or a check that failed, 2 a usage error or a range it does not take: a commit
with two parents, a public tip whose tree is not A's exported tree, A not an ancestor of B.
"""
import argparse
import base64
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / ".agents" / "bin"))
from teamlib.core import SECRET_PATTERNS  # noqa: E402

STORE = "receipts"
SIGNERS = "allowed_signers"
STORED = re.compile(r"([0-9a-f]{40})\.json")
AUTHOR = re.compile(r"([^<>\n]+?) <([^<>\s]+@[^<>\s]+)>")
PULL = re.compile(r"\s*\(#\d+\)$")
TRAILER = re.compile(r"co-authored-by|signed-off-by|claude-session|noreply@", re.IGNORECASE)
FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
IPV4 = re.compile(rb"(?<!\d)(?<!\d\.)(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})(?!\.?\d)")
IPV6 = re.compile(rb"(?<![0-9A-Fa-f:])((?:fe[89ab][0-9a-f]|f[cd][0-9a-f]{2}):[0-9A-Fa-f:]{1,})", re.IGNORECASE)
# Built from numbers, so no address stands in this file: 10/8, 172.16/12, 192.168/16, 100.64/10 (shared, such as a
# mesh VPN's), 169.254/16 (link-local); IPv6 link-local fe80::/10 and unique local fc00::/7.
PRIVATE = tuple(ipaddress.IPv4Network((net << 24 | rest, bits)) for net, rest, bits in
                ((10, 0, 8), (172, 16 << 16, 12), (192, 168 << 16, 16), (100, 64 << 16, 10), (169, 254 << 16, 16)))
BASES6 = {ipaddress.IPv6Address(first << 112) for first in (0xFC00, 0xFD00, 0xFE80)}  # net names, no global ID
PRIVATE6 = (ipaddress.IPv6Network((0xFE80 << 112, 10)), ipaddress.IPv6Network((0xFC00 << 112, 7)))
RULES = ("private or link-local IPv4 address", "link-local or unique local IPv6 address")
WHY_DENY = ("--deny FILE is required: the key patterns cannot know the host names, account names and internal words "
            "that must not become public. List them in a file outside the repositories, one per line (# starts a "
            "comment); every blob of every tree in the range is checked against it before anything is written.")


class Stop(Exception):
    """A reason to stop, one line, and its exit code."""

    def __init__(self, text, code):
        super().__init__(text)
        self.code = code


def git(repo, *args, data=None, env=None):
    done = subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True,
                          env={**os.environ, **(env or {})})
    if done.returncode:
        raise Stop(f"git {args[0]} failed in {repo}: {done.stderr.decode('utf-8', 'replace').strip()[:200]}", 2)
    return done.stdout


def text(repo, *args):
    return git(repo, *args).decode("utf-8", "replace").strip()


def full(repo, name):
    return text(repo, "rev-parse", "--verify", "--end-of-options", name + "^{commit}")


def entries(repo, tree, leave_out=None):
    """The top-level rows (mode kind oid\\tname) of tree, without the one named leave_out; nothing is written."""
    rows = [row for row in git(repo, "ls-tree", "-z", tree).split(b"\0") if row]
    return [row for row in rows if leave_out is None or row.split(b"\t", 1)[1] != leave_out.encode()]


def range_of(dev, start, end):
    """The first-parent commits after start up to end, oldest first, each with one parent."""
    if subprocess.run(["git", "-C", str(dev), "merge-base", "--is-ancestor", start, end]).returncode:
        raise Stop(f"--from {start[:12]} is not an ancestor of --to {end[:12]}", 2)
    commits = text(dev, "rev-list", "--first-parent", "--reverse", f"{start}..{end}").split()
    if not commits:
        raise Stop("the range holds no commit", 2)
    for commit in commits:
        parents = text(dev, "rev-list", "--parents", "-n", "1", commit).split()[1:]
        if len(parents) != 1:
            raise Stop(f"{commit[:12]} has {len(parents)} parents: the export takes one landed change per commit", 2)
    return commits


def replacements(given, commits):
    """{commit: subject} from --subject FULL_ID=TEXT, each naming a commit of the range."""
    replaced = {}
    for item in given or ():
        commit, sep, subject = item.partition("=")
        if not sep or commit not in commits or not subject.isprintable() or not subject.strip():
            raise Stop("--subject takes FULL_ID=TEXT, the full id of a commit in the range and one line of text", 2)
        replaced[commit] = subject
    return replaced


def subject_of(dev, commit, replaced):
    """The first line of the message without a trailing (#N), or the --subject given for the commit; git's %s would
    join the whole first paragraph."""
    first = replaced.get(commit) or text(dev, "log", "-1", "--format=%B", commit).split("\n", 1)[0]
    subject = PULL.sub("", first.strip())
    if not subject or re.search(r"#\d", subject):
        raise Stop(f"{commit[:12]}: the subject names a pull request; give it another with --subject", 1)
    if TRAILER.search(subject):
        raise Stop(f"{commit[:12]}: the subject holds a trailer or a noreply address; give it another with --subject",
                   1)
    return subject


def outside(path, repos):
    """path, refused when it lies inside one of the repositories (a list kept there could be exported)."""
    if path is None:
        raise Stop(WHY_DENY, 2)
    place = Path(path).resolve()
    for repo in repos:
        if place == repo.resolve() or repo.resolve() in place.parents:
            raise Stop(f"{path} lies inside {repo}: keep the list outside the repositories", 2)
    return place


def lines_of(path):
    """(number, line) of the file's lines that are not empty and not a # comment."""
    rows = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").split("\n"), 1):
        line = line.strip()
        if line and not line.startswith("#"):
            rows.append((number, line))
    return rows


def deny_words(path, repos):
    words = [(number, line.casefold()) for number, line in lines_of(outside(path, repos))]
    if not words:
        raise Stop("--deny FILE lists nothing: " + WHY_DENY, 2)
    return words


def allowed_of(path, repos):
    """{path: rules} from --allow FILE, lines 'RULE: PATH' for a test fixture the scan would stop at. A --deny line
    cannot be allowed."""
    allowed = {}
    if path is None:
        return allowed
    for number, line in lines_of(outside(path, repos)):
        rule, _, where = line.partition(": ")
        if not where or not (rule in RULES or rule.startswith("key pattern ")):
            raise Stop(f"--allow line {number}: write 'RULE: PATH' with a rule of the scan (a --deny line cannot be "
                       "allowed)", 2)
        allowed.setdefault(where, set()).add(rule)
    return allowed


def address_rules(data):
    rules = set()
    for match in IPV4.findall(data):
        try:
            address = ipaddress.IPv4Address(match.decode())
        except ValueError:
            continue
        if any(address in net for net in PRIVATE):
            rules.add(RULES[0])
    for match in IPV6.findall(data):
        token = match.decode()
        for candidate in (token, token.rstrip(":")):
            try:
                address = ipaddress.IPv6Address(candidate)
            except ValueError:
                continue
            if any(address in net for net in PRIVATE6) and address not in BASES6:
                rules.add(RULES[1])
            break
    return rules


def findings(data, words):
    """The rules a blob or subject breaks, as names; never the value found."""
    decoded = data.decode("utf-8", "replace")
    rules = {f"key pattern {kind}" for kind, pattern in SECRET_PATTERNS if pattern.search(decoded)}
    rules |= address_rules(data)
    lowered = decoded.casefold()
    rules |= {f"--deny line {number}" for number, word in words if word in lowered}
    return rules


def blobs_of(dev, commit):
    """(path, blob id) of every blob of the commit's tree."""
    found = []
    for row in git(dev, "ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
        if not row:
            continue
        head, path = row.split(b"\t", 1)
        mode, kind, oid = head.split()
        if kind == b"commit":
            raise Stop(f"{commit[:12]}: {path.decode('utf-8', 'replace')} is a submodule; the export takes files only", 2)
        if path.split(b"/", 1)[0] == STORE.encode():
            raise Stop(f"{commit[:12]}: the tree has its own top-level {STORE}/; the export adds that folder", 2)
        found.append((path.decode("utf-8", "replace"), oid.decode()))
    return found


def leak_scan(dev, commits, subjects, words, allowed):
    """Every blob of every tree in the range, each blob once, and every subject; the first finding a path does not
    allow stops. Returns the count of blobs read."""
    seen = {}
    for commit in commits:
        for path, oid in blobs_of(dev, commit):
            seen.setdefault(oid, []).append((commit, path))
    batch = git(dev, "cat-file", "--batch", data="".join(f"{oid}\n" for oid in seen).encode())
    at, used = 0, set()
    for oid, places in seen.items():
        header_end = batch.index(b"\n", at)
        size = int(batch[at:header_end].split()[2])
        rules = findings(batch[header_end + 1:header_end + 1 + size], words)
        at = header_end + 1 + size + 1
        for commit, path in places:
            named = findings(path.encode("utf-8"), words)
            if named:
                raise Stop(f"leak: {commit[:12]} path name: {sorted(named)[0]}", 1)
            left = rules - allowed.get(path, set())
            if left:
                raise Stop(f"leak: {commit[:12]} {path}: {sorted(left)[0]}", 1)
            used |= {(path, rule) for rule in rules}
    for commit, subject in zip(commits, subjects):
        rules = findings(subject.encode("utf-8"), words)
        if rules:
            raise Stop(f"leak: {commit[:12]} subject: {sorted(rules)[0]}", 1)
    for path, rule in sorted(used):
        print(f"allowed: {path}: {rule}")
    return len(seen)


def decoded(data):
    """The stored JSON and, for a DSSE envelope, its payload as values, so an escaped character reads as itself."""
    values = []
    try:
        values.append(json.loads(data))
        values.append(json.loads(base64.b64decode(values[0]["payload"], validate=True)))
    except (ValueError, KeyError, TypeError):
        pass
    return values


def plain(value):
    """The stored value without the envelope's base64 fields (its payload, the sig of each signature, a v1 file's
    sig), which hold no word but match short ones by chance; a field of that name in the body stays."""
    kept = without(value, ("payload", "sig"))
    if isinstance(kept, dict) and isinstance(kept.get("signatures"), list):
        kept["signatures"] = [without(entry, ("sig",)) for entry in kept["signatures"]]
    return kept


def without(value, keys):
    """A dict without the keys named; anything else as it is."""
    return {key: item for key, item in value.items() if key not in keys} if isinstance(value, dict) else value


def scan_attestations(attestations, words):
    """Each attestation as stored and, for a DSSE envelope, its decoded payload: they go public as they are."""
    for landed, data in attestations.items():
        rules = findings(data, ())  # the stored bytes: base64 would match short deny words by chance
        for at, value in enumerate(decoded(data)):  # the stored value without its base64, then the payload whole
            rules |= findings(json.dumps(plain(value) if at == 0 else value, ensure_ascii=False).encode("utf-8"),
                              words)
        if rules:
            raise Stop(f"leak: attestation {landed[:12]}: {sorted(rules)[0]}", 1)


def receipts_of(folder, commits):
    """(landed commit -> file bytes) of the attestations in folder whose landed commit lies in the range; others are
    named and left out."""
    found, outside = {}, []
    if folder is None:
        return found, outside
    for path in sorted(Path(folder).iterdir()):
        if path.name.startswith("."):  # the store's .lock
            continue
        match = STORED.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file():
            if path.name != SIGNERS:
                raise Stop(f"--receipts holds {path.name}, which is not an attestation <landed>.json", 2)
            continue
        if match.group(1) in commits:
            found[match.group(1)] = path.read_bytes()
        else:
            outside.append(path.name)
    return found, outside


def copy_trees(dev, public, commits):
    """Puts the trees and blobs of the commits into the public repository, and no commit."""
    tips = "".join(text(dev, "rev-parse", f"{commit}^{{tree}}") + "\n" for commit in commits).encode()
    objects = git(dev, "rev-list", "--objects", "--stdin", data=tips)
    pack = git(dev, "pack-objects", "--stdout", data=b"\n".join(line.split(b" ")[0] for line in
                                                                 objects.split(b"\n") if line) + b"\n")
    git(public, "index-pack", "--stdin", "--fix-thin", data=pack)


def public_tree(public, dev_tree, store_rows):
    """The development tree with receipts/ built from rows (mode kind oid\\tname)."""
    store = git(public, "mktree", "-z", data=b"".join(row + b"\0" for row in store_rows)).decode().strip()
    rows = entries(public, dev_tree)
    rows.append(b"040000 tree " + store.encode() + b"\t" + STORE.encode())
    return git(public, "mktree", "-z", data=b"\0".join(rows) + b"\0").decode().strip()


def verify(public, attestations, made, key, signers):
    team = ROOT / ".agents" / "bin" / "team"
    with tempfile.TemporaryDirectory(prefix="wouf-export-") as folder:
        signers_file = Path(folder) / "allowed_signers"
        signers_file.write_bytes(signers)
        for landed, data in attestations.items():
            path = Path(folder) / f"{landed}.json"
            path.write_bytes(data)
            done = subprocess.run([sys.executable, "-I", str(team), "attest", "verify", str(path), "--repo",
                                   str(public), "--commit", made[landed], "--key", key, "--signers",
                                   str(signers_file)], capture_output=True, text=True,
                                  env={**os.environ, "WOUF_TEAM_DIR": folder})
            last = (done.stdout.strip().splitlines() or [""])[-1]
            if done.returncode or not last.startswith("verified-tree " + made[landed]):
                raise Stop(f"attestation {landed[:12]} does not verify against {made[landed][:12]}: {last[:200]}", 1)
            print(f"verified-tree: {landed[:12]} -> public {made[landed][:12]}")


def plan(opts):
    dev, public = Path(opts.dev), Path(opts.public)
    author = AUTHOR.fullmatch(opts.author)
    if not author:
        raise Stop("--author takes 'NAME <MAIL>'", 2)
    if opts.receipts and not (opts.key and FINGERPRINT.fullmatch(opts.key)):
        raise Stop("--receipts needs --key SHA256:... (the team key's fingerprint, from a source other than a clone)",
                   2)
    words = deny_words(opts.deny, (dev, public))
    allowed = allowed_of(opts.allow, (dev, public))
    start, end = full(dev, getattr(opts, "from")), full(dev, opts.to)
    commits = range_of(dev, start, end)
    tip = full(public, f"refs/heads/{opts.branch}")
    tip_tree = text(public, "rev-parse", f"{tip}^{{tree}}")
    if entries(public, tip_tree, STORE) != entries(dev, f"{start}^{{tree}}"):
        raise Stop(f"the public {opts.branch} ({tip[:12]}) does not hold the exported tree of --from {start[:12]}", 2)
    replaced = replacements(opts.subject, commits)
    subjects = [subject_of(dev, commit, replaced) for commit in commits]
    attestations, left_out = receipts_of(opts.receipts, set(commits))
    return dev, public, author, (words, allowed), commits, subjects, tip, attestations, left_out


def public_store(public, tip, branch, attestations):
    """The rows of receipts/ at the public tip; refused without allowed_signers to check with, or where an
    attestation of the range is public already."""
    store_rows = [row for row in git(public, "ls-tree", "-z", f"{tip}:{STORE}").split(b"\0") if row] \
        if text(public, "ls-tree", tip, STORE) else []
    names = {row.split(b"\t", 1)[1].decode() for row in store_rows}
    if SIGNERS not in names and attestations:
        raise Stop(f"the public {branch} has no {STORE}/{SIGNERS} to check the attestations with", 2)
    for landed in attestations:
        if f"{landed}.json" in names:
            raise Stop(f"{STORE}/{landed}.json is public already", 2)
    return store_rows


def dry_run(dev, commits, subjects, attestations):
    held = 0
    for commit, subject in zip(commits, subjects):
        here = commit in attestations
        held += here
        tree = text(dev, "rev-parse", f"{commit}^{{tree}}")
        print(f"plan: {subject} | tree {tree[:12]} | attestations {held} new"
              + (f", {commit[:12]} here" if here else ""))
    print(f"dry run: {len(commits)} commits planned, nothing written")
    return 0


def write_commits(dev, public, author, commits, subjects, tip, attestations, store_rows):
    """One public commit per development commit, each on the one before; returns {development commit: public}."""
    name, mail = author.group(1), author.group(2)
    parent, made = tip, {}
    for commit, subject in zip(commits, subjects):
        if commit in attestations:
            blob = git(public, "hash-object", "-w", "--no-filters", "--stdin", data=attestations[commit]).decode().strip()
            store_rows.append(f"100644 blob {blob}\t{commit}.json".encode())
        tree = public_tree(public, text(dev, "rev-parse", f"{commit}^{{tree}}"), store_rows)
        dates = text(dev, "log", "-1", "--format=%aI%n%cI", commit).split("\n")
        env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": mail, "GIT_COMMITTER_NAME": name,
               "GIT_COMMITTER_EMAIL": mail, "GIT_AUTHOR_DATE": dates[0], "GIT_COMMITTER_DATE": dates[1]}
        message = f"{subject}\n\nSigned-off-by: {name} <{mail}>\n".encode("utf-8")
        parent = git(public, "commit-tree", tree, "-p", parent, data=message, env=env).decode().strip()
        made[commit] = parent
        print(f"commit {parent} <- {commit[:12]} {subject}")
    return made


def run(opts):
    dev, public, author, rules, commits, subjects, tip, attestations, left_out = plan(opts)
    scanned = leak_scan(dev, commits, subjects, *rules)
    scan_attestations(attestations, rules[0])
    for name in left_out:
        print(f"left out: {name} (its landed commit is not in the range)")
    store_rows = public_store(public, tip, opts.branch, attestations)
    print(f"leak scan: {scanned} blobs in {len(commits)} trees and their subjects, no finding")
    if opts.dry_run:
        return dry_run(dev, commits, subjects, attestations)
    copy_trees(dev, public, commits)
    made = write_commits(dev, public, author, commits, subjects, tip, attestations, store_rows)
    last = made[commits[-1]]
    if attestations:
        verify(public, attestations, made, opts.key, git(public, "cat-file", "blob", f"{tip}:{STORE}/{SIGNERS}"))
    git(public, "update-ref", f"refs/heads/{opts.branch}", last, tip)
    print(f"{len(commits)} commits written onto {opts.branch} ({tip[:12]} -> {last[:12]}); nothing pushed, tagged "
          "or signed. The owner checks them, then runs:")
    print(f"  git -C {public} push origin {last}:refs/heads/{opts.branch}")
    print(f"  git -C {public} tag -a vX.Y.Z -m 'WOUF vX.Y.Z' {last} && git -C {public} push origin vX.Y.Z")
    return 0


def main(argv):
    parser = argparse.ArgumentParser(prog="export_public.py", description="One public commit per landed change.")
    parser.add_argument("--dev", required=True)
    parser.add_argument("--from", required=True)
    parser.add_argument("--to", required=True)
    parser.add_argument("--public", required=True)
    parser.add_argument("--author", required=True)
    parser.add_argument("--deny")
    parser.add_argument("--allow")
    parser.add_argument("--subject", action="append")
    parser.add_argument("--receipts")
    parser.add_argument("--key")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--dry-run", action="store_true")
    opts = parser.parse_args(argv)
    try:
        return run(opts)
    except Stop as why:
        print(f"stop: {why}", file=sys.stderr)
        return why.code
    except OSError as error:
        print(f"stop: {error.strerror or error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
