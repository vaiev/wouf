"""teamlib.gate_paths: the gate's default deny of host-executed configuration (REL022 T-B, hardened in T-E). A worker
bot, or text steering it, could commit a file that the lead's or a user's computer runs or obeys once it is checked
out: an agent CLI's settings and hooks, an editor task, a git hook runner's config, a CI workflow, the gate's own
script. The gate therefore refuses a change (added, modified or deleted) to such a path before anything runs, unless
the brief's Class is security and its Paths names that file exactly, without a wildcard. The paths are
core.CONFIG_ROOTS and the team folder when it lies in the project (a root matches its bare name and all below it, at
any depth), every word of the host's `[flow] gate` command that names a changed file (command_files) and the globs of
`[gate] config_paths`, which only add. Brief and Class are the lead's, a model session: the rule forces a named file
and the two reviews of Class security, not a human's yes. `--warm-cache` is exempt: its head is on main already.
gate.json keeps config_paths (the changed configuration paths, sorted) and config_denied (those the brief does not
allow).
The worker bot controls every name, mode and link of its branch, so the module reads the change itself
(`git diff --raw -z`) and the head tree's links (`git ls-tree -r -z`): a submodule pointer (mode 160000) or a
symbolic link (mode 120000) that the branch adds, changes, retargets or deletes is a config path under any name; a
name is compared as a file system may fold it (fold); and a path counts under every name the links of the head tree
give it (aliases), so a change below a link that is there is seen under the link's name. Where a name may or may not
be a link, depending on how the file system folds, both readings count; links too many, too long or too deep to
follow, and a link that leads above itself, make every change (below it) a config path. Not covered: hard links,
the content of a submodule, a file system's short names (NAME~1), a wildcard or an unknown variable in the gate
command, scripts the gate script calls (the owner names them in `[gate] config_paths`), a link of the base that
leads out of the repository.
A leaf: teamlib.gate reaches it through gate.CONFIG_PATHS, which this module fills when bin/team loads it (as
teamlib.gate_series fills gate.SERIES)."""

from __future__ import annotations

import posixpath
import shlex
import unicodedata

from teamlib.core import *  # noqa: F401,F403
from teamlib import gate

WHY = "host-executed configuration: "
SHOWN = 10
WILDCARD = re.compile(r"[*?]|/$")
GITLINK, LINK = "160000", "120000"
# Unicode's Default_Ignorable_Code_Point (DerivedCoreProperties): a file system or a terminal may drop them.
IGNORABLE = re.compile("[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
                       "\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8\U0001bca0-\U0001bca3"
                       "\U0001d173-\U0001d17a\U000e0000-\U000e0fff]")
OPERATOR = re.compile(r"&&|\|\||[;|&<>]")
# $PWD/x.sh, $(pwd)/x.sh: the folder is not known, the rest is a candidate
VARIABLE = re.compile(r"^(\$\{?\w+\}?|\$\([^)]*\)|`[^`]*`)/")
FOLDERS = 64  # folders the command's cd words may add up to; beyond that they are no longer combined
EDGE = "()<>{}`$\"'"  # shell punctuation around a word: `(cd d`, `$(cat x.sh)`
CHDIR = ("cd", "pushd", "-C")
NESTED = 4  # how deep a quoted word of the gate command is split again
ALIASES = 1024  # names one path may get through links; more is a config path (the safe side)
ROWS = 20000  # places all links of a tree may lead to; more: every changed path is a config path
DEPTH = 40  # links followed inside one another, as a file system allows; more is read as too long (STEPS)
STEPS = 256  # link targets read while one link is resolved; more: not resolved (the safe side)


class TooMany(Exception):
    """A path has more names through the head tree's links than ALIASES, or names without end."""


def fold(component: str) -> str:
    """One path component as a file system may fold it onto another name: NFKC, casefold, without default-ignorable
    code points, cut at `:` (an NTFS stream), without trailing dots and spaces. Upper case first: a file system
    that folds by an upper-case table takes a dotless i for an i."""
    text = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", component).upper().casefold())
    return IGNORABLE.sub("", text).split(":")[0].rstrip(". ")


def fold_parts(path: str) -> tuple:
    """A path's folded components; a backslash separates too, as it does on Windows."""
    return tuple(fold(part) for part in re.split(r"[/\\]", path))


def odd_dot(parts: tuple) -> bool:
    """A component that begins with `.` and is not ASCII: a look-alike of a dot folder is denied, not compared."""
    return any(part.startswith(".") and not part.isascii() for part in parts)


def below(parts: tuple, roots) -> bool:
    return any(parts[i:i + len(root)] == root for root in roots for i in range(len(parts) - len(root) + 1))


def under_root(path: str, roots=CONFIG_ROOTS) -> bool:
    """Whether path is a root's bare name or lies below it, the root at any depth, both folded (fold)."""
    return below(fold_parts(path), [fold_parts(root.strip("/")) for root in roots])


def team_root() -> list:
    """The team folder as a deny root when it lies inside the project (WOUF_TEAM_DIR may move it there)."""
    try:
        inside = team_dir().relative_to(PROJECT.resolve())
    except ValueError:
        return []
    return [fold_parts(inside.as_posix())] if inside.parts else []


def shell_words(text: str, depth: int = 0) -> list[str]:
    """The words of a command: shell split; a word that holds white space is kept and also split again (the string
    of `sh -c`); the others are split at && || ; | & < and >."""
    try:
        found = shlex.split(text)
    except ValueError:  # an open quote: the words as they stand
        found = text.split()
    out: list[str] = []
    for word in found:
        if depth < NESTED and re.search(r"\s", word):
            out += [word, *shell_words(word, depth + 1)]
        else:
            out += [piece for piece in OPERATOR.split(word) if piece]
    return out


def unrooted(word: str) -> str:
    """A word without shell punctuation around it and without a leading $VARIABLE/ or $(command)/."""
    return VARIABLE.sub("", word.lstrip("(\"'{")).strip(EDGE)


def word_names(word: str) -> set:
    """The paths one word of the command may name: itself, what follows a `=` (NAME=x, --opt=x), each also without
    shell punctuation around it and without a leading $VARIABLE/."""
    found = set()
    for form in (word, word.partition("=")[2]):
        bare = form.strip(EDGE)
        found.update((form, bare, unrooted(form)))
    return found


def command_files(command: str) -> set:
    """Every path the `[flow] gate` command may execute, folded: each word (word_names; ./ removed), `a/b.py` and
    `a/b/__main__.py` for a word `a.b` (python's -m and what follows it), and each of them below every folder a
    `cd`, `pushd` or `-C` names, alone and after the folders named before. No table of interpreters and options:
    too many candidates is the safe side."""
    found = shell_words(command)
    bare = [word.strip(EDGE) for word in found]
    names, dirs = set(), [""]
    for place, word in enumerate(bare):
        names.update(word_names(found[place]))
        for module in filter(None, (word, word[2:] if word.startswith("-m") else "")):
            names.update((module.replace(".", "/") + ".py", module.replace(".", "/") + "/__main__.py"))
        after = next((unrooted(later) for later in found[place + 1:place + 3] if later.strip(EDGE) != "--"), "")
        if word in CHDIR and after:
            dirs += [posixpath.join(folder, after) for folder in (dirs if len(dirs) < FOLDERS else [""])]
    return {"/".join(fold_parts(posixpath.normpath(posixpath.join(folder, name))))
            for folder in dirs for name in names if name}


def rules_of(ini, command: str) -> dict:
    """What makes a folded path host-executed configuration: the roots, the gate command's files, the globs of
    [gate] config_paths (case folded as the paths are)."""
    globs = [glob_regex(unicodedata.normalize("NFKC", word).casefold())
             for word in words(get(ini, "gate", "config_paths"))]
    return {"roots": [*(fold_parts(root.strip("/")) for root in CONFIG_ROOTS), *team_root()],
            "files": command_files(command), "globs": globs}


def is_config(parts: tuple, rules: dict) -> bool:
    path = "/".join(parts)
    return (odd_dot(parts) or below(parts, rules["roots"]) or path in rules["files"]
            or any(glob.match(path) for glob in rules["globs"]))


def git_z(repo_dir, *args: str, feed: bytes | None = None) -> bytes:
    """git's NUL-separated output as bytes (a name need not be UTF-8); a failure stops the gate."""
    done = subprocess.run(["git", "-C", str(repo_dir or PROJECT), *args], capture_output=True, input=feed)
    if done.returncode:
        die(f"config paths: git {args[0]} failed: {done.stderr.decode('utf-8', 'replace').strip()[:300]}", 1)
    return done.stdout


def text_of(raw: bytes) -> str:
    return raw.decode("utf-8", "surrogateescape")


def changes(repo_dir, base: str, head: str) -> dict:
    """path -> the modes at base and at head of every entry changed between the two commits; no setting hides a
    submodule pointer, and a name a hand-written tree holds twice keeps the modes of each of its entries."""
    fields = text_of(git_z(repo_dir, "diff", "--raw", "-z", "--no-renames", "--ignore-submodules=none", base,
                           head)).split("\0")
    changed: dict = {}
    for meta, path in zip(fields[0::2], fields[1::2]):
        changed[path] = (*changed.get(path, ()), *meta[1:].split(" ")[:2])
    return changed


def tree_links(repo_dir, head: str) -> dict:
    """The symbolic links (mode 120000) of the head tree with their targets."""
    entries = [entry.split("\t", 1) for entry in text_of(git_z(repo_dir, "ls-tree", "-r", "-z", head)).split("\0")
               if entry]
    linked = [(meta.split(" ")[2], path) for meta, path in entries if meta.startswith(LINK + " ")]
    blobs = git_z(repo_dir, "cat-file", "--batch", feed="".join(f"{sha}\n" for sha, _ in linked).encode())
    links, at = {}, 0
    for _, path in linked:  # each answer: "<sha> blob <size>\n<content>\n"
        end = blobs.index(b"\n", at)
        size = int(blobs[at:end].split(b" ")[2])
        links[path] = text_of(blobs[end + 1:end + 1 + size])
        at = end + size + 2
    return links


def resolve(folder: tuple, parts: list, targets: dict, state: dict) -> set:
    """Every place a link's target may lead to, read in the link's folder component by component as a file system
    reads it: `..` goes one folder up from where the path really is, and a component that folds onto a link of the
    tree (targets: folded name -> its targets) is read both ways, as that link and as a folder of that name, since
    only the file system knows whether the two names are one. A reading that leaves the repository or comes back to
    a link being read (a loop) is dropped: it names nothing in the tree. More than STEPS components in all, or more
    than DEPTH links inside one another: state["over"], and what is returned is not whole."""
    places = {folder}
    for part in parts:
        places = {found for now in places for found in step(now, part, targets, state)}
    return places


def step(now: tuple, part: str, targets: dict, state: dict) -> set:
    """resolve's places after one more component of the target."""
    state["steps"] -= 1
    if state["steps"] < 0 or len(state["stack"]) > DEPTH:
        state["over"] = True
        return set()
    if part == ".." and not now:
        return set()
    if part in ("", ".", ".."):
        return {now[:-1] if part == ".." else now}
    here = now + fold_parts(part)
    return {here}.union(*(follow(here, target, targets, state) for target in targets.get(here, ())))


def follow(here: tuple, target: str, targets: dict, state: dict) -> set:
    """resolve for the target of the link at here. A link that is being read already (state["stack"]: its folded
    name with its target, as two links may fold onto one name) is a loop. An absolute target counts only below the
    repository's own folder (state["home"])."""
    inside = (target + "/").startswith(state["home"])
    if (here, target) in state["stack"] or (target.startswith("/") and not inside):
        return set()
    state["stack"].append((here, target))
    found = resolve(() if inside else here[:-1], (target[len(state["home"]):] if inside else target).split("/"),
                    targets, state)  # the folder itself, without a slash at its end: no component, the top
    state["stack"].pop()
    return found


def link_table(links: dict, repo_dir=None) -> dict:
    """The links of the head tree. table: (a link's folded name, a folded place its target may lead to), one row
    for every such place in the repository; first: the table's places by the first component of the target (None:
    the top); over: a link took more than STEPS components or DEPTH links to read, or the links lead to more than
    ROWS places: the table is not whole. A link whose name holds a backslash is read in both folders it may lie
    in."""
    targets: dict = {}
    for name, target in links.items():
        targets.setdefault(fold_parts(name), []).append(target)
    found: dict = {"table": [], "first": {}, "over": False}
    state = {"home": str(Path(repo_dir or PROJECT).resolve()) + "/", "over": False}
    for name, target in sorted(links.items()):
        state.update(steps=STEPS, stack=[])
        places = follow(fold_parts(name), target, targets, state)
        if "\\" in name and "/" in name:
            places |= resolve(fold_parts(posixpath.dirname(name)), target.split("/"), targets, state)
        elif "\\" in name:
            places |= resolve((), target.split("/"), targets, state)
        if state["over"] or len(found["table"]) + len(places) > ROWS:
            found["over"] = True
            break
        for where in sorted(places):
            found["first"].setdefault(where[0] if where else None, []).append(len(found["table"]))
            found["table"].append((fold_parts(name), where))
    return found


def aliases(parts: tuple, links: dict) -> set:
    """Every name the links give a path, chains included: a link's name replaces its target at the start of the
    path. A link that would be taken a second time in one chain (it leads to a folder above itself) gives names
    without end: TooMany, as for more than ALIASES names."""
    table, first = links["table"], links["first"]
    seen = {(parts, frozenset())}
    todo = list(seen)
    while todo:
        now, used = todo.pop()
        for place in (*first.get(now[0], ()), *first.get(None, ())):
            name, target = table[place]
            if now[:len(target)] != target:
                continue
            if place in used:  # a link to a folder above itself: names without end
                raise TooMany
            found = (name + now[len(target):], used | {place})
            if found not in seen:
                if len(seen) >= ALIASES:
                    raise TooMany
                seen.add(found)
                todo.append(found)
    return {name for name, _ in seen}


def is_changed_config(path: str, modes: tuple, links: dict, rules: dict) -> bool:
    """Whether a changed path is host-executed configuration: a submodule pointer or a symbolic link at base or head
    (added, changed, retargeted, deleted, turned into a file or made from one), under any name; a path that is a
    config path under its own name or under a name a link of the head tree gives it; too many names to tell."""
    if GITLINK in modes or LINK in modes:
        return True
    try:
        return any(is_config(name, rules) for name in aliases(fold_parts(path), links))
    except TooMany:  # the safe side
        return True


def config_of(rules: dict, changed: dict, links: dict) -> list[str]:
    """The changed paths that are host-executed configuration (is_changed_config); every changed path when the
    tree's links are too many to follow."""
    if links["over"]:
        return sorted(changed)
    return sorted(path for path, modes in changed.items() if is_changed_config(path, modes, links, rules))


def flow_class(brief: Path) -> str | None:
    """The Class a flow saved when it started, where brief is a flow's brief.md (its state.json beside it): the class
    that sets the flow's scout and reviews. None for a brief outside a flow; "" for a state.json without one."""
    state = brief.parent / "state.json"
    if brief.name != "brief.md" or not state.exists():
        return None
    value = read_json(state).get("class")
    return value if isinstance(value, str) else ""


def check(ini, brief: str | None, command: str, names: str, warm: bool, result: dict, repo_dir=None) -> str | None:
    """Fill result's config_paths and config_denied from the change between result's base and head, which this
    module reads itself (names, the gate's own list, is not trusted to show every entry), and return why the gate is
    red, or None. A path is allowed only when the brief's Class is security and one of its Paths equals the path and
    holds no wildcard; without a brief nothing is allowed. In a flow the Class it started with must be security too:
    a brief.md edited later (or an --answer that adds a Class line) never grants a path without the two reviews."""
    config = config_of(rules_of(ini, command), changes(repo_dir, result["base"], result["head"]),
                       link_table(tree_links(repo_dir, result["head"]), repo_dir))
    header = brief_header(Path(brief).read_text(encoding="utf-8")) if brief else {"class": "", "paths": []}
    security = header["class"] == "security" and flow_class(Path(brief)) in (None, "security")
    named = {entry for entry in header["paths"] if not WILDCARD.search(entry)} if security else ()
    denied = [] if warm else [path for path in config if path not in named]
    result.update(config_paths=config, config_denied=denied)
    return WHY + ", ".join(visible(path) for path in denied[:SHOWN]) if denied else None


# teamlib.gate reaches this module only through this hook (gate.config_paths); a gate.py without it is left as it is.
getattr(gate, "CONFIG_PATHS", [])[:] = [sys.modules[__name__]]
