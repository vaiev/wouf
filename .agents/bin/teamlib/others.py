"""teamlib.others: a bot's commits outside its task branch. keep_others brings the branches of its other.bundle
(refs/heads/* and a detached HEAD, refs/wouf/detached) that point to a commit back as <result branch>--<name>; every
other ref the bundle names (a tag, a note, a remote-tracking ref, HEAD, a branch to a tag, a tree or a blob) is
ignored: never a branch, never an error, named in the outputs.
others_signal and others_lines say what came back. Standard library and teamlib.core only: teamlib.engine
re-exports them and gives keep_others its own git, which team batch wraps in its lock (batch.lock_refs)."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from teamlib.core import PROJECT, visible

DETACHED = "refs/wouf/detached"
INCOMING = "refs/wouf/incoming"  # a taken ref waits here, outside refs/heads and refs/tags, while its type is read
SHOWN = 5  # ignored refs named in an output, then "and N more"


def taken(ref: str) -> bool:
    """A ref keep_others fetches: a branch (refs/heads/*) or the detached HEAD; never a tag or any other ref."""
    return ref == DETACHED or ref.startswith("refs/heads/")


def bundle_refs(bundle: Path, at) -> list[str]:
    """The refs the bundle names, one per LF-ended record of `git bundle list-heads`, read byte for byte: a crafted
    name may hold a space, a byte that is no UTF-8 (kept as os.fsdecode keeps it, so a fetch names the same ref)
    or a character str.splitlines takes for a line end (U+2028, U+0085). Only reads the bundle file: no lock."""
    listed = subprocess.run(["git", "-C", str(at or PROJECT), "bundle", "list-heads", str(bundle)],
                            capture_output=True).stdout.split(b"\n")
    return [ref for ref in (os.fsdecode(line.partition(b" ")[2]) for line in listed) if ref]


def branch_names(ref: str) -> tuple[str, str]:
    """A taken ref's name as said in the reason and error (escaped, cut to 60), and its safe part of the new
    branch's name."""
    if ref == DETACHED:
        return "detached HEAD", "detached"
    name = ref[len("refs/heads/"):]
    return visible(name)[:60], re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-")[:60] or "branch"


def fetch_commit(bundle: Path, ref: str, target: str, git, at) -> bool | None:
    """Fetches a taken ref into a temporary ref (INCOMING/<pid>, forced: it is this run's own), reads the type of its
    object there (a tag is not peeled) and, only for a commit, fetches it on to refs/heads/<target> (never forced).
    True when kept, False when a fetch failed, None when the object is no commit. The temporary ref is always
    deleted, after a failure too."""
    incoming = f"{INCOMING}/{os.getpid()}"
    try:
        if git("fetch", "-q", "--no-tags", str(bundle), f"+{ref}:{incoming}", check=False, at=at).returncode:
            return False
        if git("cat-file", "-t", incoming, check=False, at=at).stdout.strip() != "commit":
            return None
        return not git("fetch", "-q", "--no-tags", ".", f"{incoming}:refs/heads/{target}", check=False,
                       at=at).returncode
    finally:
        git("update-ref", "-d", incoming, check=False, at=at)


def keep_others(spec: dict, git) -> dict:
    """The bot's commits outside its task branch, brought back as <result branch>--<name, made safe> (never
    forced), with git (engine's, so the fetch takes team batch's lock). Returns kept (the new branches), reason (set
    when its task branch has no new commits: then the sandbox wrote no result.bundle), error and, only when the
    bundle names refs that are no branch or a branch to no commit, ignored (those refs as the bundle names them)."""
    out, at, base = Path(spec["stage"]) / "out", spec.get("repo_dir"), spec.get("branch")
    bundle = out / "other.bundle"
    if not base or not bundle.is_file():
        return {"kept": [], "reason": None, "error": None}
    refs = bundle_refs(bundle, at)
    kept, names, failed, no_commit = [], [], [], []
    for ref in filter(taken, refs):
        name, safe = branch_names(ref)
        target = f"{base}--{safe}"
        target += f"-{len(names)}" if target in kept + failed else ""
        fetched = fetch_commit(bundle, ref, target, git, at)
        if fetched is None:
            no_commit.append(ref)
            continue
        (kept if fetched else failed).append(target)
        names.append(name)
    error = (f"the commits of {', '.join(names)} did not reach {', '.join(failed)}; they are in {bundle}"
             if failed else None)
    reason = (f"no new commits on its task branch, only on {', '.join(names)} (kept as {', '.join(kept) or 'none'})"
              if names and not (out / "result.bundle").is_file() else None)
    ignored = [ref for ref in refs if not taken(ref) or ref in no_commit]
    return {"kept": kept, "reason": reason, "error": error, **({"ignored": ignored} if ignored else {})}


def ignored_refs(ignored: list) -> str:
    """The ignored refs as the bundle names them, each escaped and cut to 60 characters: five, then "and N more"."""
    shown = ", ".join(visible(ref)[:60] for ref in ignored[:SHOWN])
    return shown + (f" and {len(ignored) - SHOWN} more" if len(ignored) > SHOWN else "")


def others_signal(member: str, branch: str | None, others: dict) -> str:
    """The lead's receipt of a run that returned: its branch, the kept other branches, or why it needs attention;
    and the refs of its other.bundle that were ignored."""
    ignored = f", ignored {ignored_refs(others['ignored'])}" if others.get("ignored") else ""
    if others["reason"]:
        return f"{member} needs attention: {others['reason']}{ignored}"
    return (f"{member} returned" + (f", branch {branch}" if branch else "")
            + (f", also kept {', '.join(others['kept'])}" if others["kept"] else "") + ignored)


def others_lines(name: str, result: dict) -> list[str]:
    """What team run and team result say about commits kept outside the task branch and the refs ignored."""
    lines = [f"team: {name}'s commits outside its task branch were kept on {', '.join(result['kept'])}"
             ] if result.get("kept") else []
    if result.get("ignored"):
        lines.append(f"team: ignored in {name}'s other.bundle (only branches are taken): "
                     f"{ignored_refs(result['ignored'])}")
    if result.get("state") == "needs-attention":
        lines.append(f"team: needs attention: {result.get('reason')}")
    return lines
