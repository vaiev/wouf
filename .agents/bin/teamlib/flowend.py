"""Explicit flow endings: preserve all evidence, record closure and require a new brief to restart. And --sync: main
taken into a flow's branch by a merge (never a rebase), its base moved there with one lead flow.sync event."""

from __future__ import annotations

import importlib
import os
import re
import sys
import tempfile
from pathlib import Path

from teamlib import flow
from teamlib.core import (KNOWN, PROJECT, die, git, lead_log, mask_secrets, now, put, read_json, say, visible,
                          write_json)
from teamlib.engine import event_problem
from teamlib.run import STORE, record, split_repo

USAGE = """
  team flow TASK --close --reason TEXT    close a blocked, limited, question or retry flow, keeping every step
                                          (reason required; running and ready flows cannot close)
  Closed flows cannot resume (exit 6); --brief FILE starts a fresh flow, preserving the previous flow's evidence.
  team flow TASK --sync                   take main in by a merge, never by hand: attest needs the moved base
"""

CLOSABLE = ("blocked", "limited", "question", "retry")


def reason_text(reason: str | None) -> str:
    """Mask before cutting, and again after joining controls: a split secret cannot survive."""
    text = mask_secrets(reason or "", KNOWN)
    text = mask_secrets(re.sub(r"[\x00-\x1f\x7f\s]+", " ", text), KNOWN).strip()
    if not text:
        die("--close requires --reason TEXT")
    return text[:200]


def running(folder: Path, state: dict) -> bool:
    return (state.get("status") == "running" or flow.pid_running(state.get("pid")) or
            flow.pid_running(read_json(folder / "flow.lock").get("pid")))


def check_close(task: str, folder: Path, state: dict) -> None:
    if not state:
        die(f"no flow for {task}")
    if running(folder, state):
        die(f"the flow of {task} is running; cannot close a live flow")
    if state.get("status") not in (*CLOSABLE, "closed"):
        die(f"the flow of {task} is {state.get('status')}; cannot close it")


def close(task: str, folder: Path, reason: str | None) -> int:
    reason = reason_text(reason)
    state = read_json(folder / "state.json")
    check_close(task, folder, state)
    lock = flow.flow_lock(folder, task)
    try:
        # Re-read under the same lock as run_flow: a simultaneous resume must finish before a close.
        state = read_json(folder / "state.json")
        # Our own lock is live now; only the state's worker pid and status matter under it.
        if state.get("status") == "running" or flow.pid_running(state.get("pid")):
            die(f"the flow of {task} is running; cannot close a live flow")
        if state.get("status") == "closed":
            say(f"the flow of {task} is already closed")
            return 0
        if state.get("status") not in CLOSABLE:
            die(f"the flow of {task} is {state.get('status')}; cannot close it")
        state["closed"] = {"at": now(), "reason": reason, "from": state["status"]}
        state["status"] = "closed"
        write_json(folder / "state.json", state)
        # flow.step already projects end/status into the flows cache, without changing the board.
        record([("flow.step", "lead", task, {"kind": "end", "status": "closed"})])
        lead_log(task, "done", f"flow closed: {reason}")
        say(f"the flow of {task} is closed: {reason}")
        return 0
    finally:
        lock.unlink(missing_ok=True)


def write_state(folder: Path, state: dict) -> None:
    """A command edit cannot overwrite a close after reading an older state outside the lock."""
    lock = flow.flow_lock(folder, state["task"])
    try:
        if read_json(folder / "state.json").get("status") == "closed":
            say(f"the flow of {state['task']} is closed")
            raise SystemExit(flow.FLOW_EXIT["closed"])
        write_json(folder / "state.json", state)
    finally:
        lock.unlink(missing_ok=True)


def restart(ini, task: str, folder: Path, opts: dict, flags: set) -> int:
    """An explicit new brief starts with no steps; previous runs remain embedded as history."""
    text = Path(opts["--brief"]).read_text(encoding="utf-8")
    header = flow.flow_header(text)
    member = flow.active_id(opts["--bot"]) if opts["--bot"] else flow.class_options(ini, header["class"])["bot"]
    flow.plan_commits_nothing(header["class"], member)
    flow.bot(member)
    if opts["--scout"]:
        flow.bot(flow.active_id(opts["--scout"]))
    lock = flow.flow_lock(folder, task)
    try:
        old = read_json(folder / "state.json")
        if old.get("status") != "closed":
            die(f"the flow of {task} is no longer closed; cannot restart it")
        repo, ref = split_repo(opts["--repo"]) if opts["--repo"] else (Path(old["repo"]), old["branch"])
        repo = repo or PROJECT
        start = git("rev-parse", "-q", "--verify", f"{ref}^{{commit}}", check=False, at=repo).stdout.strip()
        if not start and not opts["--repo"]:  # the branch is gone: the base the lead's events hold, never state.json's
            attest = importlib.import_module("teamlib.attest")
            start = attest.held_base(attest.flow_life(task))
            if not start:
                die(f"{ref}: no such commit, and the lead's events hold no base of the flow of {task}; restart it "
                    "with --repo PATH@REF")
        if not start:
            die(f"--repo {opts['--repo']}: no such commit")
        # Keep the old brief and state, including every step, without moving or deleting flow folders.
        history = old.pop("history", [])
        history.append({**old, "brief": (folder / "brief.md").read_text(encoding="utf-8")})
        fresh = {"task": task, "repo": str(repo), "base": start, "branch": old["branch"],
                 "class": header["class"], "scout": flow.preflight_scout(header), "research": header["research"],
                 "steps": [], "status": "new", "started": now(), "history": history,
                 **({"bot": opts["--bot"]} if opts["--bot"] else {}),
                 **({"scout_bot": opts["--scout"]} if opts["--scout"] else {})}
        record_start(task, start)  # before state.json: a flow whose start event is not stored does not start
        put(folder / "brief.md", text)
        write_json(folder / "state.json", fresh)
        lead_log(task, "started", "fresh flow from a new brief after closure")
    finally:
        lock.unlink(missing_ok=True)
    return flow.cmd_flow(ini, [task, *sorted(flags)])


def answer_grant(state: dict, opts: dict) -> tuple[str, str]:
    """What a lead's --answer grants: ("work", "") runs the worker or bugfixer again with it, ("round", "") one more
    fix round after the review round limit, ("", why) nothing. The last round is every review after the last work or
    gate step, so parallel reviews count whatever order they were recorded in."""
    steps, status = state.get("steps", []), state.get("status")
    last = steps[-1] if steps else {}
    if status in ("question", "blocked") and last.get("kind") in ("worker", "bugfixer") \
            and last.get("status") in ("questions", "blocked"):
        return "work", ""
    if status != "blocked":
        return "", f"the flow is {status}, not blocked or waiting for an answer"
    start = len(steps)
    while start and steps[start - 1]["kind"] == "review":
        start -= 1
    if not any(st.get("verdict") == "changes" for st in steps[start:]):
        return "", "its last review round asked for no changes"
    if state.get("extra_round"):
        return "", "the one extra review round was used already"
    rounds = opts.get("rounds", flow.FLOW_ROUNDS)
    if flow.flow_next(state, opts, {}, now()) != {"end": "blocked", "why": f"{rounds} review rounds without APPROVE"}:
        return "", "it is not blocked by the review round limit"
    return "round", ""


def sync_refusal(task: str, folder: Path, state: dict, locked: bool) -> int | None:
    """Why --sync does nothing: no flow, a closed one (exit 6), a live one, a flow of team batch, or a worker's
    question still open or answered (its answer comes first). Under the flow's own lock the lock file is ours."""
    if not state:
        die(f"no flow for {task}")
    if state.get("status") == "closed":
        say(f"the flow of {task} is closed; nothing to sync")
        return flow.FLOW_EXIT["closed"]
    if state.get("status") == "running" or flow.pid_running(state.get("pid")) or \
            (not locked and flow.pid_running(read_json(folder / "flow.lock").get("pid"))):
        die(f"the flow of {task} is running; cannot sync a live flow")
    if state.get("batch") or os.environ.get("WOUF_BATCH"):
        die(f"the flow of {task} is a flow of team batch; --sync takes main into a single flow only")
    if state.get("status") in ("question", "answered"):
        die(f"the flow of {task} is {state['status']}: the worker's question and its answer come before --sync")
    if not full_id(state.get("base")):
        die("--sync: the flow's base is no full commit id (40 lower-case hex); nothing to sync")
    return None


def full_id(value) -> bool:
    """A full SHA-1 commit id, as bin/log takes it in a flow.sync event and attest reads it."""
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def merge_in(tree: Path, branch: str, head: str, main: str) -> str:
    """git merge --no-ff of main into head, checked out alone in tree: the merge commit, first parent head and second
    main. A conflict aborts the merge and names the paths, never their contents."""
    done = git("merge", "--no-ff", "--no-edit", "-m", f"Merge branch 'main' into {branch}", main, check=False, at=tree)
    if done.returncode:
        names = git("diff", "--name-only", "--diff-filter=U", "-z", check=False, at=tree).stdout.split("\0")
        git("merge", "--abort", check=False, at=tree)
        conflicts = ", ".join(visible(name) for name in names[:10] if name)
        if conflicts:
            die(f"--sync: main does not merge into {branch}: conflicts in {conflicts}; nothing changed")
        die(f"--sync: git merge failed: {visible(mask_secrets(done.stderr.strip(), KNOWN))[:300]}; nothing changed")
    merged = git("rev-parse", "HEAD", at=tree).stdout.strip()
    if git("rev-list", "--parents", "-n", "1", merged, at=tree).stdout.split()[1:] != [head, main]:
        die(f"--sync: the merge of main into {branch} is no merge of {head[:12]} and {main[:12]}; nothing changed")
    return merged


def merge_main(task: str, state: dict) -> tuple[str, str, str]:
    """(old head, main, merge commit): main merged into the old head in a worktree of its own, so the project's
    checkout stays as it is; sync moves the branch to the merge (only if it is still on the old head) once the event
    is stored. No rebase, no reset, no push: the old head stays an ancestor."""
    repo, branch, head = state["repo"], state["branch"], flow.head_of(state)
    main = git("rev-parse", "-q", "--verify", "refs/heads/main^{commit}", check=False, at=repo).stdout.strip()
    if not head or not main:
        die(f"--sync: {branch if not head else 'main'} is no branch in {repo}; nothing to sync")
    if not git("merge-base", "--is-ancestor", main, head, check=False, at=repo).returncode:
        die(f"--sync: main {main[:12]} is in {branch} already; nothing to take in")
    if f"branch refs/heads/{branch}" in git("worktree", "list", "--porcelain", at=repo).stdout.splitlines():
        die(f"--sync: {branch} is checked out in {repo}; switch that checkout to another branch first")
    with tempfile.TemporaryDirectory(prefix="wouf-sync-") as tmp:
        tree = Path(tmp) / "tree"
        git("worktree", "add", "--detach", str(tree), head, at=repo)
        try:
            merged = merge_in(tree, branch, head, main)
        finally:
            git("worktree", "remove", "--force", str(tree), check=False, at=repo)
            git("worktree", "prune", check=False, at=repo)
    if not all(full_id(value) for value in (head, main, merged)):
        die(f"--sync: git gave no full commit id (40 lower-case hex) for {branch} or main; nothing changed")
    return head, main, merged


def record_start(task: str, start: str) -> None:
    """The lead's start event of a flow, with the base it starts from (attest reads it), stored before state.json is
    written, as record_sync stores its event: a flow whose start event is not stored does not start."""
    data = {"kind": "start", "status": "running", "base": start}
    try:
        state = STORE[0]
        log = state.store()
        with state.locked():
            problem = event_problem(state, log, "flow.step", "lead", task, data)
            if problem:
                raise ValueError(problem)
            log.event_append("flow.step", "lead", task, data)
    except (Exception, SystemExit) as problem:
        die(f"the start event of the flow of {task} was not stored ({problem.__class__.__name__}); the flow did not "
            "start")


def record_sync(data: dict) -> None:
    """The lead's flow.sync event, stored before the branch or the state moves. record keeps a run going when the
    store cannot be written; --sync stops instead (nothing changed), so no merge stands on the branch without the
    event attest reads. The same writer and checks as record, under the same state lock."""
    task = data["task"]
    try:
        state = STORE[0]
        log = state.store()
        with state.locked():
            problem = event_problem(state, log, "flow.sync", "lead", task, data)
            if problem:
                raise ValueError(problem)
            log.event_append("flow.sync", "lead", task, data)
    except (Exception, SystemExit) as problem:
        die(f"--sync: the flow.sync event was not stored ({problem.__class__.__name__}); nothing changed")


def sync(task: str, folder: Path, flags: set, opts: dict) -> int:
    """team flow TASK --sync: main merged into the flow's branch, the flow's base moved to that main commit, one lead
    flow.sync event (task, old base, new base, merge); the flow goes on from a sync step to the next gate on the new
    base (synced). attest accepts the moved base only where the lead's newest flow.sync holds it."""
    if flags != {"--sync"} or any(value is not None for value in opts.values()):
        die("--sync takes no other option")
    refused = sync_refusal(task, folder, read_json(folder / "state.json"), False)
    if refused is not None:
        return refused
    lock = flow.flow_lock(folder, task)
    try:
        state = read_json(folder / "state.json")  # under the lock, as close: a resume finishes first
        refused = sync_refusal(task, folder, state, True)
        if refused is not None:
            return refused
        old = state["base"]
        head, main, merged = merge_main(task, state)
        record_sync({"task": task, "old": old, "new": main, "merge": merged})
        git("update-ref", "-m", f"team flow {task} --sync", f"refs/heads/{state['branch']}", merged, head,
            at=state["repo"])
        state["steps"].append({"kind": "sync", "outcome": "done", "status": "synced", "old": old, "new": main,
                               "head_before": head, "head": merged, "ended": now()})
        state.update(base=main, head=merged, status="retry", why=None, current=None)
        write_json(folder / "state.json", state)
        lead_log(task, "done", f"flow synced: main {main[:12]} merged into {state['branch']} as {merged[:12]}")
        say(f"the flow of {task} took main in: {state['branch']} {merged}, base {main}; go on with team flow {task}")
        return 0
    finally:
        lock.unlink(missing_ok=True)


def synced(state: dict, last: dict, chain: list, opts: dict, again) -> dict | list:
    """After a sync step: the merge is a head no gate has passed, so the step after the worker's (the gate)."""
    return flow.enter(flow.after(chain, "worker"), opts)


def handle(ini, task: str, folder: Path, opts: dict, flags: set) -> int | None:
    if "--close" in flags:
        if flags != {"--close"} or any(value for key, value in opts.items() if key != "--reason"):
            die("--close takes only --reason TEXT")
        return close(task, folder, opts["--reason"])
    if "--sync" in flags:
        return sync(task, folder, flags, opts)
    if opts["--reason"] is not None:
        die("--reason requires --close")
    if read_json(folder / "state.json").get("status") == "closed":
        if opts["--brief"]:
            return restart(ini, task, folder, opts, flags)
        say(f"the flow of {task} is closed; use --brief FILE to start a fresh flow")
        return flow.FLOW_EXIT["closed"]
    return None


flow.FLOW_END[:] = [sys.modules[__name__]]
flow.STEP_HANDLERS["sync"] = synced
