#!/usr/bin/env python3
"""Check the changelog fragments in changelog.d/ and collect them into CHANGELOG.md (Python 3.9+, stdlib only).

Usage: scripts/changelog.py --check | --collect [--root DIR]

A branch adds changelog.d/T-N.SECTION.md (SECTION: added, changed, fixed or removed) and never edits CHANGELOG.md;
changelog.d/README.md describes the format. --check prints `file:line: reason` for each problem (line 0 for a
problem of the whole file, such as its name) and exits 1 if there is one, else 0 without output. --collect moves
every fragment's bullets under the matching `### ` heading of `## [Unreleased]` in CHANGELOG.md, then deletes the
fragments it took; it writes nothing when a fragment fails the check, when CHANGELOG.md does not hold the line
`## [Unreleased]` exactly once (as a whole line, outside a code block), or when `git status` shows CHANGELOG.md or
anything in changelog.d/ changed or untracked (or DIR is no git checkout). DIR defaults to the repository this script
is in. No link in changelog.d, nor changelog.d or CHANGELOG.md as a link, is followed: each is refused. A usage error
exits 2.

Every `T-<digits><letters>` token in a bullet, whatever surrounds it, must be the file's own id, the bullet ends in
`(T-N)` (a period may follow), and an id never has a leading zero.

Stated limit: --collect is a release step run by one process on a clean checkout. A writer that changes
CHANGELOG.md or changelog.d/ while it runs is outside what it guards against (its claims of the fragments narrow
that window, they do not close it).
"""
import argparse
import errno
import importlib.util
import os
import re
import stat
import subprocess
import sys

FOLDER = "changelog.d"
README = "README.md"
CHANGELOG = "CHANGELOG.md"
SECTIONS = ("added", "changed", "fixed", "removed")
HEADINGS = ["### " + section.capitalize() for section in SECTIONS]
FRAGMENT = re.compile(r"T-([1-9][0-9]*)([a-z]*)\.(added|changed|fixed|removed)\.md")
SECTION_LIKE = re.compile(r"T-[0-9]+[a-z]*\.([^.]+)\.md")
TASK_ID = re.compile(r"T-[0-9]+[a-z]*")  # anywhere, whatever surrounds it (emphasis, code, links)
UNRELEASED = "## [Unreleased]"
SUBSECTION = re.compile(r"^###(?:[ \t]|$)")
TOP = re.compile(r"^#{1,2}(?:[ \t]|$)")
LIST_LINE = re.compile(r"^(?:- |[ \t]+\S)")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
CLAIM = ".claim.%d." % os.getpid()
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
HERE = os.path.dirname(os.path.abspath(__file__))


def load_mdlint():
    """scripts/mdlint.py beside this script (never one from --root)."""
    spec = importlib.util.spec_from_file_location("changelog_mdlint", os.path.join(HERE, "mdlint.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def open_dir(parent_fd, name):
    """A descriptor of folder `name` (in `parent_fd`, or a path), opened without following a link."""
    info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    if stat.S_ISLNK(info.st_mode):
        raise ValueError("a link, not followed")
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("not a folder")
    return os.open(name, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | NOFOLLOW, dir_fd=parent_fd)


def read_file(dir_fd, name):
    """(bytes, stat) of regular file `name` in `dir_fd`; a link, a folder, a FIFO or a device is refused unopened."""
    info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    if stat.S_ISLNK(info.st_mode):
        raise ValueError("a link, not followed")
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("not a regular file")
    handle = os.open(name, os.O_RDONLY | NOFOLLOW | getattr(os, "O_NONBLOCK", 0), dir_fd=dir_fd)
    try:
        info = os.fstat(handle)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("not a regular file")
        chunks = []
        while True:
            chunk = os.read(handle, 1 << 16)
            if not chunk:
                return b"".join(chunks), info
            chunks.append(chunk)
    finally:
        os.close(handle)


def name_problem(name):
    """Why `name` is no fragment name, or None."""
    if FRAGMENT.fullmatch(name):
        return None
    match = SECTION_LIKE.fullmatch(name)
    if match and match.group(1) in SECTIONS:
        return "file name is not T-N.SECTION.md (an id has no leading zero)"
    if match:
        return "unknown section %r (added, changed, fixed or removed)" % match.group(1)
    return "file name is not T-N.SECTION.md (T-N as on the board, SECTION added, changed, fixed or removed)"


def decode(data):
    """(text, None) or (None, (line, reason)) for the bytes of a fragment."""
    if not data:
        return None, (1, "empty file")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        return None, (data[:error.start].count(b"\n") + 1, "not UTF-8")
    if text.startswith("﻿"):
        return None, (1, "byte order mark at the start")
    if not text.strip():
        return None, (1, "empty file (only blank lines)")
    return text, None


def line_problem(line, task):
    """Why `line` is no bullet of task `task`, or None."""
    if "\r" in line:
        return "carriage return (line ends are LF only)"
    if not line.strip():
        return "blank line"
    if re.match(r" {0,3}#", line):
        return "heading (a fragment holds only bullets)"
    if not re.match(r"- \S", line):
        return "not a bullet (each line starts with '- ', one line per bullet)"
    if line != line.rstrip():
        return "trailing whitespace"
    others = sorted(set(TASK_ID.findall(line)) - {task})
    if others:
        return "names another task, %s (only %s belongs in %s's fragment)" % (", ".join(others), task, task)
    if not re.search(r"\(%s\)\.?$" % re.escape(task), line):
        return "bullet does not end in its task as (%s)" % task
    return None


def content_problems(text, task, mdlint, rules):
    """(line, reason) for each problem of a fragment's text."""
    ends = text.endswith("\n")
    lines = (text[:-1] if ends else text).split("\n")
    tail = len(lines)
    while tail > 1 and not lines[tail - 1].strip():
        tail -= 1
    found = [(n, reason) for n, reason in ((i + 1, line_problem(line, task)) for i, line in enumerate(lines[:tail]))
             if reason]
    if tail < len(lines):
        found.append((tail + 1, "more than one newline at the end"))
    if not ends:
        found.append((len(lines), "no newline at the end"))
    if not found:
        found = [(n, "%s %s" % (rule, reason)) for n, rule, reason in mdlint.lint_text(text, rules)]
    return found


class Scan:
    """The check of changelog.d: its problems and its fragments, read once through descriptors."""

    def __init__(self, root):
        self.root, self.problems, self.fragments, self.dir_fd = root, [], [], None
        self.mdlint = load_mdlint()
        self.rules = self.mdlint.enabled_rules(os.path.join(root, ".markdownlint-cli2.yaml"))

    def problem(self, name, line, reason):
        shown = "".join(c if c.isprintable() else repr(c)[1:-1] for c in name or "")
        self.problems.append(("%s/%s" % (FOLDER, shown) if name else FOLDER, line, reason))

    def run(self):
        try:
            self.dir_fd = open_dir(None, os.path.join(self.root, FOLDER))
        except FileNotFoundError:
            return self.problem(None, 0, "missing folder")
        except (OSError, ValueError) as error:
            return self.problem(None, 0, getattr(error, "strerror", None) or str(error))
        names = sorted(os.listdir(self.dir_fd))
        if README not in names:
            self.problem(README, 0, "missing (the folder's README stays)")
        for name in names:
            self.entry(name)

    def entry(self, name):
        problem = None if name == README else name_problem(name)
        if problem:
            return self.problem(name, 0, problem)
        try:
            data, info = read_file(self.dir_fd, name)
        except (OSError, ValueError) as error:
            return self.problem(name, 0, getattr(error, "strerror", None) or str(error))
        if name == README:
            return None
        number, suffix, section = FRAGMENT.fullmatch(name).groups()
        task = "T-%s%s" % (number, suffix)
        text, problem = decode(data)
        found = [problem] if problem else content_problems(text, task, self.mdlint, self.rules)
        for line, reason in found:
            self.problem(name, line, reason)
        if not found:
            key = (int(number), suffix, SECTIONS.index(section))
            self.fragments.append((key, name, section, text[:-1].split("\n"), identity(info)))
        return None

    def report(self):
        for path, line, reason in self.problems:
            print("%s:%d: %s" % (path, line, reason))
        return 1 if self.problems else 0


def identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def outside_fences(lines):
    """The indexes of the lines that are not in a fenced code block (fence lines included; an open one runs on)."""
    kept, fence = [], None
    for i, line in enumerate(lines):
        match = FENCE.match(line)
        if fence is None:
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                fence = match.group(1)
            else:
                kept.append(i)
        elif match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) \
                and not match.group(2).strip():
            fence = None
    return kept


def in_comment(lines, kept, index):
    """Whether line `index` is inside an HTML comment opened on an earlier line outside code blocks."""
    text = "\n".join(lines[i] for i in kept if i < index)
    return text.rfind("<!--") > text.rfind("-->")


def unreleased(lines):
    """(start, end, heads) of `## [Unreleased]`: its heading line, the next `#`/`##` heading (or the end) and the
    `###` headings between them; a line in a fenced code block is no heading."""
    kept = outside_fences(lines)
    if lines.count(UNRELEASED) != 1:  # exactly once, as a whole line: a fenced or commented copy refuses
        return None
    start = lines.index(UNRELEASED)
    if start not in kept or in_comment(lines, kept, start):
        return None
    end = next((i for i in kept if i > start and TOP.match(lines[i])), len(lines))
    return start, end, [i for i in kept if start < i < end and SUBSECTION.match(lines[i])]


def place(lines, heads, end, title):
    """Where a missing heading `title` goes: before the next of the four, else after the last of them."""
    known = {}
    for i in heads:
        known.setdefault(lines[i].rstrip(), i)
    rank = HEADINGS.index(title)
    later = next((known[t] for t in HEADINGS[rank + 1:] if t in known), None)
    if later is not None:
        return later
    earlier = [known[t] for t in HEADINGS[:rank] if t in known]
    if earlier:
        return next((j for j in heads if j > max(earlier)), end)
    return heads[0] if heads else end


def add_heading(lines, at, title, bullets):
    block = [title, ""] + bullets
    if at > 0 and lines[at - 1].strip():
        block = [""] + block
    if at < len(lines):
        block.append("")
    lines[at:at] = block


def append_under(lines, head, stop, bullets):
    """Bullets after the last line under the heading at `head` (its subsection ends at `stop`)."""
    last = max((j for j in range(head + 1, stop) if lines[j].strip()), default=head)
    block = list(bullets)
    if last == head or not LIST_LINE.match(lines[last]):
        block = [""] + block
    if last + 1 < len(lines) and lines[last + 1].strip():
        block.append("")
    lines[last + 1:last + 1] = block


def insert(lines, title, bullets):
    _, end, heads = unreleased(lines)
    head = next((i for i in heads if lines[i].rstrip() == title), None)
    if head is None:
        add_heading(lines, place(lines, heads, end, title), title, bullets)
    else:
        append_under(lines, head, next((j for j in heads if j > head), end), bullets)


def merged(text, fragments):
    """CHANGELOG.md's text with the fragments' bullets in place, or None without `## [Unreleased]`."""
    ends = text.endswith("\n")
    lines = (text[:-1] if ends else text).split("\n")
    if unreleased(lines) is None:
        return None
    for index, section in enumerate(SECTIONS):
        bullets = [b for _, _, s, lines_of, _ in sorted(fragments) if s == section for b in lines_of]
        if bullets:
            insert(lines, HEADINGS[index], bullets)
    return "\n".join(lines) + ("\n" if ends else "")


def refuse(reason):
    print("%s:0: %s" % (CHANGELOG, reason))
    print("changelog.py: nothing collected", file=sys.stderr)
    return 1


def claim(scan):
    """Rename every fragment to a claim name in changelog.d and check it is still the file that was read: [claim
    names]. A fragment written again from now on keeps its own name and is neither collected nor deleted."""
    claimed = []
    try:
        for _, name, _, _, seen in sorted(scan.fragments):
            taken = CLAIM + name
            os.rename(name, taken, src_dir_fd=scan.dir_fd, dst_dir_fd=scan.dir_fd)
            claimed.append(taken)
            if identity(os.stat(taken, dir_fd=scan.dir_fd, follow_symlinks=False)) != seen:
                raise ValueError("%s/%s changed during the collect" % (FOLDER, name))
    except BaseException:
        give_back(scan, claimed)
        raise
    return claimed


def give_back(scan, claimed):
    """Each claimed file under its own name again, unless a new file took that name (then the claim stays)."""
    for taken in claimed:
        name = taken[len(CLAIM):]
        try:
            restore(scan.dir_fd, taken, name)
        except OSError as error:
            print("changelog.py: %s/%s is still %s (%s)" % (FOLDER, name, taken, error.strerror), file=sys.stderr)


def restore(dir_fd, taken, name):
    """Claim `taken` back to `name`, never over a file that has the name now."""
    try:
        os.link(taken, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)
    except (FileExistsError, FileNotFoundError):
        raise
    except OSError:  # no hard links on this file system: a rename, still only to a free name
        if not free(dir_fd, name):
            raise FileExistsError(errno.EEXIST, "a new file has the name")
        os.rename(taken, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        return
    os.unlink(taken, dir_fd=dir_fd)


def write_changelog(root_fd, data, mode, scan):
    """Write CHANGELOG.md in one step (a temporary file renamed over it) once every fragment is claimed: [claims]."""
    temp = ".%s.%d.tmp" % (CHANGELOG, os.getpid())
    handle = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, mode, dir_fd=root_fd)
    claimed = []
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        claimed = claim(scan)
        os.replace(temp, CHANGELOG, src_dir_fd=root_fd, dst_dir_fd=root_fd)
    except BaseException:
        os.unlink(temp, dir_fd=root_fd)
        give_back(scan, claimed)
        raise
    return claimed


def clean_problem(root):
    """Why the checkout at root is not clean for a collect, or None: git status shows CHANGELOG.md or anything in
    changelog.d/ changed or untracked, or root is no git checkout."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    try:
        done = subprocess.run(["git", "-C", root, "status", "--porcelain", "--untracked-files=all", "--", CHANGELOG,
                               FOLDER], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    except OSError as error:
        return "git status cannot run (%s); collect runs on a clean git checkout" % (error.strerror or error)
    if done.returncode:
        return "not a git checkout; collect runs on a clean git checkout"
    if done.stdout.strip():
        return "git status shows CHANGELOG.md or changelog.d/ changed or untracked; collect runs on a clean checkout"
    return None


def collect(root, scan):
    # The clean checkout first, before the fragments: a fragment deleted but not committed refuses, not "no fragments".
    unclean = clean_problem(root)
    if unclean:
        return refuse(unclean)
    if scan.report():
        print("changelog.py: nothing collected", file=sys.stderr)
        return 1
    if not scan.fragments:
        return 0
    root_fd = os.open(root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0))
    try:
        data, info = read_file(root_fd, CHANGELOG)
        text = merged(data.decode("utf-8"), scan.fragments)
        if text is None:
            return refuse("the line '## [Unreleased]' is not there exactly once, as a whole line outside a code block")
        claimed = write_changelog(root_fd, text.encode("utf-8"), stat.S_IMODE(info.st_mode), scan)
    except (OSError, ValueError) as error:
        return refuse(getattr(error, "strerror", None) or str(error))
    finally:
        os.close(root_fd)
    left = []
    for taken in claimed:
        try:
            os.unlink(taken, dir_fd=scan.dir_fd)
        except OSError as error:
            left.append("%s/%s (%s)" % (FOLDER, taken, error.strerror))
    if left:
        print("changelog.py: CHANGELOG.md has the bullets, but these claimed fragments are still there: "
              + ", ".join(left), file=sys.stderr)
    return 1 if left else 0


def main(argv):
    parser = argparse.ArgumentParser(prog="changelog.py", description=__doc__.strip().splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="check every file in changelog.d/")
    mode.add_argument("--collect", action="store_true", help="move the fragments' bullets into CHANGELOG.md")
    parser.add_argument("--root", default=os.path.dirname(HERE), help="the repository (default: this script's)")
    args = parser.parse_args(argv)
    if not os.path.isdir(args.root):
        parser.error("--root %s is no folder" % args.root)
    scan = Scan(args.root)
    try:
        scan.run()
        return collect(args.root, scan) if args.collect else scan.report()
    finally:
        if scan.dir_fd is not None:
            os.close(scan.dir_fd)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
