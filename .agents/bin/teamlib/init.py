"""teamlib.init: `team init [DIR]` puts this pack into a folder without an agent CLI, git, a network or a model (T-61).

It does what INSTALL.md steps 1 and 2 do. It copies the pack's .agents/ into DIR and never replaces a file there; it
writes .agents/team/.pack-files with the pack files that were not there before, sorted by code point (what `sort`
gives with LC_ALL=C), and adds the adapter lines to AGENTS.md and, asked for, CLAUDE.md or GEMINI.md. It prints the
two blocks of .claude/settings.json for the human and never writes that file.

Of the pack's team layer (.agents/team/) it copies the shipped defaults only: no bot data, logs, events, backups,
installation key or .env file of the folder it runs from, and it refuses to run from an installed team.

Everything is checked before the first write: a folder that has a team, a folder that is the pack or lies inside it
(a release unpacked inside the folder is fine), and a link or a file that is not regular anywhere on a path it would
write. The writes then go folder by folder without following a link, so a link put on the way while it runs stops it.
A write that fails half way, or Ctrl-C, removes what this call made and cuts the added lines off again."""

from __future__ import annotations

import os
import re
import shlex
import stat
from pathlib import Path

from teamlib.core import (PACK, PROJECT, die, folder_below, mask_bytes, open_below, put_below, put_bytes, say, visible,
                           walk_below)

USAGE = """
  team init [DIR] [--adapter claude|gemini]...
                                      put this pack into DIR (default: this folder) from an unpacked release or a
                                      clone, as INSTALL.md steps 1 and 2 do: .agents/ without replacing a file, its
                                      .pack-files, the AGENTS.md line (--adapter: CLAUDE.md or GEMINI.md too); needs
                                      no git, network or model; then .agents/bin/team setup
"""

USAGE_LINE = "usage: team init [DIR] [--adapter claude|gemini]..."
MANIFEST = ".agents/team/.pack-files"
TEAM = ".agents/team/"
# A team's own folders: of these only the README.md ships.
LOCAL_DIRS = ("env", "logs", "events", "backups")
# Folders only a working team has: a pack holding one is that team's checkout, not a release.
TEAM_STATE = ("flows", "receipts", "federation", "import", "practice")
LINE = "This folder runs an agent team. Every agent session reads .agents/START.md first."
ADAPTERS = {"claude": "CLAUDE.md", "gemini": "GEMINI.md"}
# INSTALL.md step 2, the two blocks for .claude/settings.json (tests/test_team_init.py compares them).
SETTINGS = """{ "permissions": { "allow": ["Bash(.agents/bin/team:*)", "Bash(.agents/bin/log:*)", \
"Bash(.agents/bin/secret has:*)", "Bash(.agents/bin/secret list)"] } }"""
HOOKS = """{ "hooks": {
  "SessionStart": [{ "matcher": "startup|resume|compact", "hooks": [{ "type": "command", \
"command": ".agents/bin/team context --claude" }] }],
  "SessionEnd": [{ "hooks": [{ "type": "command", "command": ".agents/bin/team session end --claude" }] }]
} }"""


FENCED = re.compile(rb"^ {0,3}(```|~~~).*?(?:^ {0,3}\1|\Z)", re.M | re.S)  # Claude Code imports nothing in a code block
IMPORT = re.compile(rb"(?:^|\s)@(?:\./)?AGENTS\.md(?![\w/-]|\.\w)")


class Refused(Exception):
    """A path init will not write; the message names it."""


def parse(args: list[str]) -> tuple[Path, list[str]]:
    folder, adapters, rest = None, [], list(args)
    while rest:
        arg = rest.pop(0)
        if arg == "--adapter" and rest and rest[0] in ADAPTERS:
            adapters.append(rest.pop(0))
        elif arg.startswith("-") or folder is not None:
            die(USAGE_LINE)
        else:
            folder = arg
    return Path(folder or os.getcwd()), sorted(set(adapters))


def private(rel: str) -> bool:
    """A name for keys, logins or bot data, as `team update` refuses to manage it (update.protected)."""
    parts = rel.lower().split("/")
    leaf = parts[-1]
    return (any(p in ("secrets", "keys", "storage", "storages", "logins") for p in parts)
            or leaf.startswith(".env") or leaf in (".salt", "auth.json", "login.json")
            or leaf.endswith((".key", ".pem")))


def ships(rel: str) -> bool:
    """Whether a file below .agents/team/ is part of the shipped team layer, not a team's own data."""
    parts = rel.split("/")
    leaf = parts[-1]
    if rel == ".pack-files" or leaf in (".salt", ".index.sqlite"):
        return False
    if leaf.startswith(".env") or leaf.endswith((".env", ".key", ".pem")):
        return False
    return parts[0] not in LOCAL_DIRS or rel == parts[0] + "/README.md"


def read_regular(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise Refused(f"the pack's {visible(path.relative_to(PROJECT).as_posix())} is not a regular file")
        return handle.read()


def refuse_a_team() -> None:
    """A pack that is an installed team, or a checkout a team works in, is not a pack to init from."""
    if os.path.lexists(PACK / "team" / ".pack-files"):
        raise Refused("this pack is an installed team (.agents/team/.pack-files): run team init from an unpacked "
                      "release or a clone")
    for name in TEAM_STATE:
        if os.path.lexists(PACK / "team" / name):
            raise Refused(f"this pack holds a working team's .agents/team/{name}: run team init from an unpacked "
                          "release or a fresh clone")


def refuse_unreadable(error: OSError) -> None:
    raise Refused(f"a folder of the pack cannot be read: {error.strerror or error}")


def pack_files() -> dict:
    """The pack's files by name below its folder: (bytes, mode). Links and other non-regular entries are refused."""
    refuse_a_team()
    files = {}
    for top, dirs, names in os.walk(PACK, onerror=refuse_unreadable):
        here = Path(top)
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in dirs + sorted(names):
            path = here / name
            rel = path.relative_to(PROJECT).as_posix()
            if name.endswith(".pyc") or (rel.startswith(TEAM) and not ships(rel[len(TEAM):])):
                continue
            if path.is_symlink():
                raise Refused(f"the pack's {visible(rel)} is a link")
            if name in dirs:
                continue
            if private(rel):
                raise Refused(f"the pack holds {visible(rel)}, a name kept for keys and bot data")
            data = read_regular(path)
            if mask_bytes(data) != data:
                raise Refused(f"the pack's {visible(rel)} holds a stored secret value")
            files[rel] = (data, 0o755 if os.lstat(path).st_mode & 0o111 else 0o644)
    return files


def state(root: Path, rel: str) -> str:
    """'new' or 'kept' for a file init would write at root/rel; Refused for a link or a non-folder on the way."""
    path = root
    for part in rel.split("/")[:-1]:
        path = path / part
        if path.is_symlink():
            raise Refused(f"{visible(path.relative_to(root).as_posix())} is a link")
        if os.path.lexists(path) and not path.is_dir():
            raise Refused(f"{visible(path.relative_to(root).as_posix())} is not a folder")
    leaf = root / rel
    if leaf.is_symlink():
        raise Refused(f"{visible(rel)} is a link")
    if not os.path.lexists(leaf):
        return "new"
    if not stat.S_ISREG(os.lstat(leaf).st_mode):
        raise Refused(f"{visible(rel)} is not a regular file")
    return "kept"


def leads(name: str, now: bytes) -> bool:
    """The file already has what a session needs: the team's line in AGENTS.md, the import @AGENTS.md in an adapter.
    AGENTS.md named in words, or in backticks, is not loaded: the CLI opens it only if it chooses to."""
    if b"\0" in now:
        raise Refused(f"{name} is not UTF-8 text")
    return LINE.encode() in now.splitlines() if name == "AGENTS.md" else bool(IMPORT.search(FENCED.sub(b"", now)))


def adapter_plan(root: Path, adapters: list[str]) -> list[tuple[str, bytes | None, bytes]]:
    """(file, its bytes now or None, the bytes to add) for each adapter that needs a line."""
    plan = []
    for name, line in (("AGENTS.md", LINE), *((ADAPTERS[a], "@AGENTS.md") for a in adapters)):
        now = read_regular_at(root, name) if state(root, name) == "kept" else None
        if now is not None and os.lstat(root / name).st_nlink > 1:
            raise Refused(f"{name} has another name (a hard link): the line would land in both")
        if now is not None and leads(name, now):
            continue
        end = b"\r\n" if now and now.endswith(b"\r\n") else b"\n"
        lead = end if now and not now.endswith(b"\n") else b""
        plan.append((name, now, lead + line.encode() + end))
    return plan


def read_regular_at(root: Path, name: str) -> bytes:
    fd = os.open(root / name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as handle:
        return handle.read()


def write_new(root: Path, rel: str, data: bytes, mode: int, made: list) -> None:
    """Write a file that is not there, making its folders. Each folder is opened from the one before without following
    a link (core.folder_below), so a link put on the way while init runs is an error, not a way out of root; the file
    is claimed with O_EXCL and written and set through that descriptor. Every folder and file made goes into made with
    its device and inode, for undo. Where core.walk_below says no (Windows), by name: a known limit there."""
    parts, umask = rel.split("/"), os.umask(0)
    os.umask(umask)
    if not walk_below():
        return write_new_by_name(root, rel, data, mode & ~umask, made)
    for depth in range(1, len(parts)):
        here = folder_below(root, parts[:depth - 1], False)
        try:
            os.mkdir(parts[depth - 1], dir_fd=here)
            found = os.stat(parts[depth - 1], dir_fd=here, follow_symlinks=False)
            made.append((parts[:depth], found.st_dev, found.st_ino))
        except FileExistsError:
            pass
        finally:
            os.close(here)
    here = folder_below(root, parts[:-1], False)
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(parts[-1], flags, 0o600, dir_fd=here)
    finally:
        os.close(here)
    found = os.fstat(fd)
    made.append((parts, found.st_dev, found.st_ino))
    put_bytes(root / rel, data, mode & ~umask, fd=fd)  # the pack's byte sink, through this descriptor only


def write_new_by_name(root: Path, rel: str, data: bytes, mode: int, made: list) -> None:
    parts, missing, parent = rel.split("/"), [], (root / rel).parent
    while not os.path.lexists(parent):
        missing.append(parent)
        parent = parent.parent
    for folder in reversed(missing):
        folder.mkdir()
        found = os.lstat(folder)
        made.append((folder.relative_to(root).as_posix().split("/"), found.st_dev, found.st_ino))
    os.close(os.open(root / rel, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600))
    found = os.lstat(root / rel)
    made.append((parts, found.st_dev, found.st_ino))
    put_bytes(root / rel, data, mode)


def append(root: Path, name: str, line: bytes) -> None:
    """The line added at the end of the file (O_APPEND, no link followed): the file's own text is never rewritten."""
    put_below(root, (name,), line.decode("utf-8"), "a")


def undo(root: Path, made: list, appended: list) -> None:
    """Take back what this call did: an appended line is cut off where the file is still its size before plus the
    line; a file or folder it made is removed only where the same one (device, inode) is still at that name, reached
    without following a link. Anything else is left as it is."""
    for name, size, added in reversed(appended):
        try:
            fd = open_below(root, (name,), os.O_WRONLY) if walk_below() else os.open(root / name, os.O_WRONLY)
            try:
                if os.fstat(fd).st_size == size + added:
                    os.ftruncate(fd, size)
            finally:
                os.close(fd)
        except OSError:
            pass
    for parts, dev, ino in reversed(made):
        try:
            remove_made(root, parts, dev, ino)
        except OSError:
            pass


def remove_made(root: Path, parts: list, dev: int, ino: int) -> None:
    if not walk_below():
        path = root.joinpath(*parts)
        found = os.lstat(path)
        if (found.st_dev, found.st_ino) == (dev, ino):
            path.rmdir() if stat.S_ISDIR(found.st_mode) else path.unlink()
        return
    here = folder_below(root, parts[:-1], False)
    try:
        found = os.stat(parts[-1], dir_fd=here, follow_symlinks=False)
        if (found.st_dev, found.st_ino) == (dev, ino):
            if stat.S_ISDIR(found.st_mode):
                os.rmdir(parts[-1], dir_fd=here)
            else:
                os.unlink(parts[-1], dir_fd=here)
    finally:
        os.close(here)


def target_of(folder: Path) -> Path:
    if not folder.is_dir():
        die(f"{visible(str(folder))} is not a folder: make it first")
    root, pack = folder.resolve(), PROJECT.resolve()
    agents = root / ".agents"
    if root == pack or pack in root.parents or agents == pack or agents in pack.parents:
        die("the folder and the pack overlap: unpack the pack elsewhere, then run its team init for this folder")
    return root


def plan_for(root: Path, adapters: list[str]):
    if (root / ".agents").is_symlink():
        raise Refused(".agents is a link")
    if os.path.lexists(root / ".agents" / "START.md"):
        die("this folder has the team: use team update", 1)
    files = pack_files()
    states = {rel: state(root, rel) for rel in files}
    if state(root, MANIFEST) != "new":
        raise Refused(f"{MANIFEST} is there already")
    return files, states, adapter_plan(root, adapters)


def claude_line(root: Path) -> str:
    """For team setup: CLAUDE.md in root leads Claude Code to AGENTS.md. It reads AGENTS.md by itself only from 2.1.277 on
    and only where no CLAUDE.md stands here or above, so a project with one of its own would never meet the team.
    Says what was done, or why not; '' when the file imports AGENTS.md already."""
    try:
        plan = {name: (before, line) for name, before, line in adapter_plan(root, ["claude"])}
        if "CLAUDE.md" not in plan:
            return ""
        before, line = plan["CLAUDE.md"]
        if before is None:
            write_new(root, "CLAUDE.md", line, 0o644, [])
        else:
            append(root, "CLAUDE.md", line)
        return (f"CLAUDE.md: {'created with the line @AGENTS.md' if before is None else 'line @AGENTS.md added at its end'}"
                + (f"; AGENTS.md does not name the team yet; add the line: {LINE}" if "AGENTS.md" in plan
                   else ", so Claude Code meets the team"))
    except (Refused, OSError) as why:
        said = str(why) if isinstance(why, Refused) else f"CLAUDE.md: {why.strerror or why}"
        return f"CLAUDE.md: left as it is ({said}); Claude Code meets the team only if it leads to AGENTS.md"


def do_init(args: list[str]) -> int:
    folder, adapters = parse(args)
    root = target_of(folder)
    try:
        files, states, lines = plan_for(root, adapters)
    except Refused as why:
        die(f"refused: {why}; nothing was written", 1)
    except OSError as error:
        die(f"refused: {error.strerror or error}; nothing was written", 1)
    new = sorted(rel for rel, how in states.items() if how == "new")
    owned = [rel for rel in new if not rel.startswith(TEAM)]
    made, appended, current = [], [], MANIFEST
    try:
        for current in new:
            write_new(root, current, *files[current], made)
        current = MANIFEST
        write_new(root, MANIFEST, "".join(f"{rel}\n" for rel in owned).encode(), 0o644, made)
        for current, before, line in lines:
            if before is None:
                write_new(root, current, line, 0o644, made)
            else:
                appended.append((current, len(before), len(line)))
                append(root, current, line)
    except BaseException as error:  # Ctrl-C as well: never half a copy that team update could not take over
        undo(root, made, appended)
        if not isinstance(error, OSError):
            raise
        die(f"init stopped at {visible(current)}: {error.strerror or error}; what this call wrote is removed", 1)
    report(root, files, states, owned, lines, adapters)
    here = root == Path(os.getcwd()).resolve()
    say(f"next: {'' if here else f'cd {visible(shlex.quote(str(folder)))} && '}.agents/bin/team setup")
    return 0


def report(root: Path, files: dict, states: dict, owned: list, lines: list, adapters: list[str]) -> None:
    for rel in sorted(rel for rel, how in states.items() if how == "kept"):
        say(f"kept: {visible(rel)} (it was here; the pack's copy was not written)")
    version = files.get(".agents/VERSION", (b"?", 0))[0].decode("utf-8", "replace").strip()
    kept = sum(how == "kept" for how in states.values())
    say(f"WOUF {visible(version)}: {len(files) - kept} files written below {visible(str(root))}/.agents, {kept} kept; "
        f"{MANIFEST} lists {len(owned)}")
    for name, before, _ in lines:
        say(f"{name}: {'line added' if before is not None else 'created'}")
    if "claude" in adapters:
        say("Claude Code: add these two blocks to .claude/settings.json yourself (INSTALL.md step 2); "
            "team init never writes that file:")
        say(SETTINGS)
        say(HOOKS)


COMMANDS = {"init": do_init}
