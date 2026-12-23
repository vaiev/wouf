"""teamlib.connectors: `team connector restore` (T-67). From 0.2.6 the pack ships no example connectors and a
connector is read in team/connectors/<name>.md alone. The update from 0.2.5 is done by the updater the team has,
which retires the pack's copies (.agents/connectors/) and can write nothing into the team; its backup holds them.
This command copies every connector a bot declaration in team/bots names (a proposed bot's too: it is approved
with them) and the team does not have: from .agents/connectors/ where a file the team wrote itself is still there,
else from the newest update backup that holds it. It shows each one with the bots that name it, what it installs,
the keys it takes and its server; without --yes it writes nothing. It
never writes over a file, follows no link, unpacks no archive (it reads one named member) and refuses a connector
that holds a value that looks like a key."""

from __future__ import annotations

import os
import re
import stat
import tarfile
from pathlib import Path

from teamlib.core import (CONNECTOR, PACK, die, frontmatter, mask_bytes, mask_secrets, put_bytes, say, team_dir, visible,
                          words)

USAGE = """
  team connector restore [--yes]      after the update to 0.2.6: copy the connectors your bots name from the pack's
                                      old folder or the update's backup into team/connectors (no --yes: a preview)
"""

USAGE_LINE = "usage: team connector restore [--yes]"
OLD = ".agents/connectors"
LIMIT = 1 << 20  # a connector is a short Markdown file


def named() -> dict:
    """{connector name: the bots that name it, each with its status} over every declaration in team/bots."""
    names = {}
    for path in sorted((team_dir() / "bots").glob("*.md")):
        if path.is_file() and not path.is_symlink():
            try:
                fields = frontmatter(path)
            except (OSError, UnicodeError):
                continue
            for name in words(fields.get("connectors", "")):
                if CONNECTOR.match(name):
                    names.setdefault(name, []).append(f"{path.stem} ({fields.get('status', 'active')})")
    return dict(sorted(names.items()))


def shown(name: str, note: str, bots: list, data: bytes) -> str:
    """What a human judges a connector by before it is copied: where it comes from, the bots that name it, what
    it installs into the team image, the keys it takes and the server a bot's CLI starts or calls."""
    text = data.decode("utf-8", "replace")
    head = text[4:max(text.find("\n---", 4), 4)] if text.startswith("---\n") else ""
    fields = {key.strip(): value.strip() for key, sep, value in (line.partition(":") for line in head.split("\n")) if sep}
    block = re.search(r"```json\n(.*?)\n```", text, re.S)
    lines = [f"team/connectors/{name}.md  {note}", f"    named by: {', '.join(bots)}",
             f"    install: {fields.get('install') or 'nothing'}", f"    secrets: {fields.get('secrets') or 'none'}",
             f"    server: {' '.join(block.group(1).split()) if block else 'no json server block'}"]
    return "\n".join(visible(mask_secrets(line)) for line in lines)


def plain(path: Path) -> bytes | None:
    """The bytes of a regular file read without following a link, or None."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = handle.read(LIMIT + 1)
    return data if len(data) <= LIMIT else None


def from_backups(name: str) -> tuple:
    """(bytes, backup id) of .agents/connectors/NAME.md in the newest update backup that holds it as a regular
    file, or (None, ""). An archive that cannot be read is passed over."""
    folder = PACK / "team" / "backups"  # where every updater writes them, whatever WOUF_TEAM_DIR says
    if folder.is_symlink() or not folder.is_dir():
        return None, ""
    for path in sorted(folder.glob("*.tar.gz"), reverse=True):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            with tarfile.open(path, "r:gz") as archive:
                member = archive.getmember(f"{OLD}/{name}.md")
                if member.isfile() and member.size <= LIMIT:
                    return archive.extractfile(member).read(), path.name[:-len(".tar.gz")]
        except (OSError, tarfile.TarError, EOFError, KeyError):
            continue
    return None, ""


def source(name: str) -> tuple:
    """(bytes, where it comes from) for a connector the team lacks, or (None, the reason)."""
    if os.path.lexists(team_dir() / "connectors" / f"{name}.md"):  # a dangling link or a folder: doctor says missing
        return None, f"team/connectors/{name}.md is there but is no file; remove it and run again"
    data = plain(PACK / "connectors" / f"{name}.md")
    origin = f"{OLD}/{name}.md"
    if data is None:
        data, backup = from_backups(name)
        if data is None:
            return None, f"not in {OLD}/ and in no update backup; write team/connectors/{name}.md"
        origin = f"backup {backup} ({OLD}/{name}.md)"
    if mask_bytes(data) != data:
        return None, f"{OLD}/{name}.md holds a value that looks like a key; write team/connectors/{name}.md " \
                     "without it (keys go to the secret store)"
    return data, "from " + origin


def copied(folder: Path, name: str, data: bytes) -> bool:
    """Write team/connectors/NAME.md as a new file (never over one, never through a link); False when it cannot."""
    try:
        folder.mkdir(exist_ok=True)
        fd = os.open(folder / f"{name}.md", os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    except OSError:
        say(f"{name}: team/connectors/{name}.md could not be written", err=True)
        return False
    put_bytes(folder / f"{name}.md", data, 0o644, fd)
    return True


def do_connector(rest: list) -> int:
    if rest not in (["restore"], ["restore", "--yes"]):
        die(USAGE_LINE)
    apply, folder = rest[-1] == "--yes", team_dir() / "connectors"
    if folder.is_symlink() or (os.path.lexists(folder) and not folder.is_dir()):
        die("team/connectors is not a plain folder; make it one and run again")
    done = failed = 0
    for name, bots in named().items():
        if (folder / f"{name}.md").is_file():
            continue  # the team has it (its own file, or one copied before): kept
        data, note = source(name)
        if data is None:
            say(f"{name}: {note}", err=True)
        if data is None or (apply and not copied(folder, name, data)):
            failed += 1
            continue
        say(shown(name, note, bots, data))
        done += 1
    if done:
        say(f"{done} connector(s) copied into team/connectors/; check with .agents/bin/team doctor" if apply
            else f"{done} connector(s) to copy; nothing written. Run with --yes to copy.")
    elif not failed:
        say("every connector your bots name is in team/connectors/")
    return 1 if failed else 0


COMMANDS = {"connector": do_connector}
