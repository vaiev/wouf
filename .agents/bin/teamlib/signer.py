"""teamlib.signer: the signing key stays with the lead. One rule for both helpers that sign (teamlib.receipt and
bin/federate), and the checks team run and team doctor reach through their hook lists (run.SIGNER, status.DOCTOR).

- where the key may be: outside the project, the team folder and [guard] write_roots, as written and where it resolves;
- which ssh-keygen signs: one that resolves outside those folders, run with an environment of its own (no agent
  socket, no askpass program, nothing else of the caller's), a time limit, and its error text masked;
- what a bot is given: no planned input, knowledge or team-skill file that is the key or a folder that holds it, links
  followed, and no --repo commit whose tree holds the key's path;
- what team doctor says: one item on the key (place, .pub, type, mode bits) and, in host mode, that a bot there runs as
  this user and can read the key.

The private key is never opened here: only ssh-keygen reads it. Not solved, and said by doctor: mode = host."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

from teamlib import core, run, status
from teamlib.core import KNOWN, die, get, git, mask_secrets, say, team_dir, visible, words

REFUSAL = "the signing key is never given to a bot"
KEY_TYPE = "ssh-ed25519"
TIMEOUT = 120
TIMED_OUT = f"ssh-keygen did not sign within {TIMEOUT} seconds (a key with a passphrase?)"
# All a signing ssh-keygen gets of an environment, with the caller's HOME (sign_env): no SSH_AUTH_SOCK, no SSH_ASKPASS,
# no DISPLAY, nothing else of the caller's.
SIGN_ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
SAID = 200


def settings():
    """The team's config, or None where there is none: a library call never stops on a missing config.ini."""
    return core.config() if (team_dir() / "config.ini").is_file() else None


def roots(ini=None) -> list[tuple[Path, str]]:
    """The folders that never hold the key or the signing binary, each with why: a bot's work lands in the project,
    the team folder goes into git, and the lead's own session may write the write_roots."""
    ini = ini if ini is not None else settings()
    extra = words(get(ini, "guard", "write_roots")) if ini is not None else []
    return [(team_dir(), "the team folder, which goes into git"),
            (core.PROJECT.resolve(), "the project, where a bot's work lands"),
            *((Path(os.path.expanduser(item)).resolve(), "[guard] write_roots, which the lead's session may write")
              for item in extra)]


def places(value: str) -> list[Path]:
    """A path as it is written (made absolute, links kept) and where it resolves."""
    path = Path(os.path.expanduser(value))
    return [Path(os.path.abspath(path)), path.resolve()]


def under(value: str, ini=None) -> str | None:
    """Why the path is in one of the roots (as written or where it resolves), or None."""
    for root, why in roots(ini):
        for place in places(value):
            if place == root or root in place.parents:
                return why
    return None


def key_problem(value: str, ini=None) -> str | None:
    """Why [federation] signing_key may not be where it is, or None."""
    why = under(value, ini)
    return f"[federation] signing_key must be outside {why}" if why else None


def keygen(found: str, ini=None) -> tuple[str, str | None]:
    """(the ssh-keygen to run, where it resolves; why it is refused or None). A binary in the project, the team
    folder or the write_roots is one a bot or a steered lead could have put there."""
    why = under(found, ini)
    problem = f"ssh-keygen resolves to {visible(str(Path(found).resolve()))}, in {why}: refused, it is not the " \
              "system's own" if why else None
    return str(Path(found).resolve()), problem


def sign_env() -> dict:
    """SIGN_ENV and the caller's HOME, when it has one: ssh-keygen -Y sign reads no file there, and a caller that
    set its own HOME (team demo) keeps it."""
    return {**SIGN_ENV, **({"HOME": os.environ["HOME"]} if os.environ.get("HOME") else {})}


def sign(binary: str, key: str, namespace: str, data: bytes) -> subprocess.CompletedProcess:
    """ssh-keygen -Y sign over data: the checked binary, sign_env, TIMEOUT (subprocess.TimeoutExpired past it)."""
    return subprocess.run([binary, "-Y", "sign", "-q", "-f", key, "-n", namespace], input=data, capture_output=True,
                          timeout=TIMEOUT, env=sign_env())


def said(stderr: bytes) -> str:
    """What ssh-keygen wrote, safe to print: masked before it is cut, so no half of a key is left over."""
    return visible(mask_secrets(stderr.decode("utf-8", "replace").strip(), KNOWN))[:SAID]


# ---------------------------------------------------------------- team run (run.SIGNER)

def configured(ini) -> Path | None:
    """Where [federation] signing_key resolves, or None when no key is set. The file is not looked at."""
    value = get(ini, "federation", "signing_key")
    return Path(value).expanduser().resolve() if value else None


def identity(path: Path) -> tuple | None:
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_dev, info.st_ino


def holds(source: Path, key: Path) -> bool:
    """Whether a copy of source, links followed, would hold the key: source or anything in it is the key (by path or
    as another name of the same file) or a folder above it."""
    same, seen, todo = identity(key), set(), [source]
    while todo:
        path = todo.pop()
        try:
            real, info = path.resolve(), path.stat()
        except (OSError, RuntimeError):
            continue
        if real == key or real in key.parents or (same and (info.st_dev, info.st_ino) == same):
            return True
        if stat.S_ISDIR(info.st_mode) and real not in seen:
            seen.add(real)
            try:
                todo += [Path(entry.path) for entry in os.scandir(path)]
            except OSError:
                continue
    return False


def in_commit(repo_dir: Path | None, commit: str, key: Path) -> bool:
    """Whether the tree of the run's commit holds the key's path (a key that was committed once)."""
    top = git("rev-parse", "--show-toplevel", check=False, at=repo_dir).stdout.strip() if commit else ""
    if not top:
        return False
    try:
        name = key.relative_to(Path(top).resolve()).as_posix()
    except ValueError:
        return False
    listed = git("ls-tree", "-r", "-z", "--name-only", commit, at=repo_dir).stdout.split("\0")
    return name.casefold() in {item.casefold() for item in listed}


def staging_check(ini, o: dict, repo_dir: Path | None, commit: str) -> None:
    """team run, before anything is staged: refuse a run whose bot would be given the key."""
    key = configured(ini)
    if key is None:
        return
    planned = [(Path(item), f"input {visible(Path(item).name)}") for item in o["inputs"]]
    planned.append((team_dir() / "knowledge", "the team's knowledge"))
    planned += [(path, f"team skill {visible(path.name)}")
                for path in run.staged_team_skills(run.stage_of(o["member"], o["task"]))]
    for source, what in planned:
        if holds(source, key):
            die(f"{REFUSAL}: {what} is the key or holds it (links followed)")
    if in_commit(repo_dir, commit, key):
        die(f"{REFUSAL}: the --repo commit holds the key's path")


# ---------------------------------------------------------------- team doctor (status.DOCTOR)

def key_state(value: str, path: Path, ini) -> list[str]:
    """What is wrong with the key (value as the config writes it, path where it resolves), each with its fix. Only
    names and stat: the key file is never opened."""
    found = []
    problem = key_problem(value, ini)
    if problem:
        found.append(f"{problem} (move it, for example to ~/.ssh/)")
    try:
        info = os.stat(path)
    except OSError:
        return [*found, "no such file (a person makes it: ssh-keygen -t ed25519 -f ~/.ssh/wouf-a2a)"]
    if not stat.S_ISREG(info.st_mode):
        return [*found, "not a regular file"]
    public = Path(f"{path}.pub")
    if not public.is_file():
        found.append(f"{public.name} is not next to it (ssh-keygen -y -f KEY > KEY.pub)")
    elif public.read_text(encoding="utf-8", errors="replace").split()[:1] != [KEY_TYPE]:
        found.append("not an Ed25519 key (ssh-keygen -t ed25519)")
    if info.st_mode & 0o077:
        found.append(f"mode {stat.S_IMODE(info.st_mode):04o} lets others read it (chmod 600)")
    return found


def doctor(ini, check) -> None:
    """One item when a key is set, and the host-mode line. Nothing when no key is set."""
    path = configured(ini)
    if path is None:
        return
    found = key_state(get(ini, "federation", "signing_key"), path, ini)
    check(not found, f"signing key {visible(str(path))}" + (
        "" if found else ": outside the project, the team folder and write_roots, .pub next to it, Ed25519, "
        f"mode {stat.S_IMODE(os.stat(path).st_mode):04o}"), "; ".join(found))
    if get(ini, "environment", "mode", "undeclared") == "host":
        say("note signing key: in mode = host a bot runs as this user and can read the key file; "
            "mode = container or bwrap keeps it out of the bot's reach")


# A run.py or status.py without the hook list (main's, which tests swap in) is left as it is.
getattr(run, "SIGNER", [])[:] = [staging_check]
getattr(status, "DOCTOR", [])[:] = [doctor]
