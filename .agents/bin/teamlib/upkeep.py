"""teamlib.upkeep: `team update-cli`, the checked update step of the runner CLIs (T-50). It reads and changes nothing:
for each runner whose install line takes its pin from npm (`npm install -g PACKAGE@{version}`), the release npm
offers (the stable tag where the package has one, else latest), the releases between the pin and it, and the lines of
their changelog that touch how a team runs the CLI (KEYWORDS); then the steps that take a new version. A new version
reaches the bots only when a person sets it as [runner.X] version: the image or the prefix is built again from the
pinned install line, team doctor compares the pin with the CLI, a smoke run shows a live reply."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from teamlib.core import *  # noqa: F401,F403
from teamlib.engine import image_runners, runner_names

NPM = "https://registry.npmjs.org/"
# Where each package's changelog is read: a Markdown file with one `## <version>` section per release, or GitHub's
# release list (JSON) with the version in each tag. Only these packages have one; another gets its releases only.
CHANGELOGS = {"@anthropic-ai/claude-code": "https://raw.githubusercontent.com/anthropics/claude-code/main/CHANGELOG.md",
              "@openai/codex": "https://api.github.com/repos/openai/codex/releases?per_page=100"}
PACKAGE = re.compile(r"\bnpm\s+(?:install|i)\s+(?:(?:-g|--global)\s+)+(@?[a-z0-9][a-z0-9._-]*(?:/[a-z0-9][a-z0-9._-]*)?)"
                     r"@\{version\}(?:\s|$)")
RELEASE = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)")
# The lines worth a person's reading before a team takes a release: how the CLI runs headless and with which key,
# its sandbox and proxy, how it updates itself, and what broke, went away or got a security fix.
KEYWORDS = re.compile(r"--bare|\bbare mode|headless|non-interactive|--print\b|\bexec\b|oauth|"
                      r"api[ _-]?key|setup-token|sandbox|bubblewrap|\bbwrap\b|proxy|--permission-mode|auto mode|"
                      r"dangerously|breaking|deprecat|\bremoved\b|security|cve-|vulnerab|auto-?updat|env_scrub", re.I)
# npm's short document of @openai/codex was 6.7 MB on 2026-12-20 and grows with every release.
MAX_BYTES, SECONDS, PER_RELEASE, SHOWN = 32 * 1024 * 1024, 20, 12, 80


class HttpsOnly(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to another https address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.URLError(f"a redirect away from https: {newurl[:120]}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str) -> bytes:
    """The body of url (https only, redirects too), at most MAX_BYTES; an error is OSError or ValueError."""
    if not url.startswith("https://"):
        raise ValueError(f"not an https address: {url}")
    # npm's short document (dist-tags and versions, no readme or times): the long one of a package with many
    # platform builds is larger than MAX_BYTES.
    accept = "application/vnd.npm.install-v1+json" if url.startswith(NPM) else "*/*"
    request = urllib.request.Request(url, headers={"User-Agent": "wouf-update-cli", "Accept": accept})
    with urllib.request.build_opener(HttpsOnly()).open(request, timeout=SECONDS) as answer:
        body = answer.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError(f"more than {MAX_BYTES} bytes")
    return body


def release(text: str) -> tuple | None:
    """A plain release X.Y.Z as numbers; None for anything else (a pre-release included)."""
    found = RELEASE.fullmatch(text or "")
    return tuple(int(part) for part in found.groups()) if found else None


def package_of(install: str) -> str | None:
    """The npm package an install line takes at its pin, or None (another installer, no {version})."""
    found = PACKAGE.search(install or "")
    return found.group(1) if found else None


def offered(document: dict) -> tuple[str | None, str, list[str]]:
    """(the release npm offers, the tag it came from, every plain release npm lists) from the registry's document."""
    tags = document.get("dist-tags") if isinstance(document.get("dist-tags"), dict) else {}
    tag = "stable" if isinstance(tags.get("stable"), str) else "latest"
    candidate = tags.get(tag) if isinstance(tags.get(tag), str) else None
    versions = document.get("versions") if isinstance(document.get("versions"), dict) else {}
    return candidate, tag, sorted((name for name in versions if release(name)), key=release)


def between(versions: list[str], pin: str, candidate: str) -> list[str]:
    """The plain releases after the pin up to the candidate, oldest first; none when either is no plain release."""
    low, high = release(pin), release(candidate)
    if low is None or high is None:
        return []
    return [name for name in versions if low < release(name) <= high]


def sections(text: str, url: str) -> dict:
    """{release: its changelog lines} from a Markdown changelog (`## X.Y.Z`) or GitHub's release list (JSON)."""
    found: dict = {}
    if "api.github.com" in url:
        try:
            items = json.loads(text)
        except (ValueError, RecursionError):
            return found
        for item in [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []:
            tag = item.get("tag_name")
            version = RELEASE.search(tag) if isinstance(tag, str) else None
            body = item.get("body") if isinstance(item.get("body"), str) else ""
            if version and not item.get("prerelease"):
                found.setdefault(version.group(0), body.splitlines())
        return found
    current = None
    for line in text.splitlines():
        heading = re.match(r"^##\s+\[?v?([0-9]+\.[0-9]+\.[0-9]+)\]?(?:\s|$)", line)
        if heading:
            current = heading.group(1)
            found.setdefault(current, [])
        elif line.startswith("## "):
            current = None
        elif current and line.strip():
            found[current].append(line)
    return found


def marked(lines: list[str]) -> tuple[list[str], int]:
    """(the lines with a keyword, at most PER_RELEASE, shown as plain text of at most 200 characters; how many more)."""
    hits = [visible(line.strip())[:200] for line in lines if KEYWORDS.search(line)]
    return hits[:PER_RELEASE], max(0, len(hits) - PER_RELEASE)


def runner_report(ini, name: str, get_url=fetch) -> tuple[list[str], bool]:
    """(the lines for one runner, whether each source could be read)."""
    section, pin = f"runner.{name}", runner_pin(ini, name)
    package = package_of(get(ini, section, "install"))
    if not pin:
        return [f"{name}: no pin ([{section}] version is empty): its runs take what the install line got"], True
    if package is None:
        return [f"{name}: pinned {pin}; its install line takes no npm package at {{version}}, so this step reads "
                f"no registry: check the vendor's releases yourself"], True
    try:
        document = json.loads(get_url(NPM + package.replace("/", "%2F")).decode("utf-8", "replace"))
        candidate, tag, versions = offered(document if isinstance(document, dict) else {})
    except (OSError, ValueError) as error:
        return [f"{name}: pinned {pin}; npm could not be read: {visible(str(error))[:160]}"], False
    if candidate is None:
        return [f"{name}: pinned {pin}; npm names no {tag} release of {package}"], True
    if None in (release(pin), release(candidate)) and candidate != pin:
        return [f"{name}: pinned {pin}; npm {tag} {visible(candidate)}; one is no plain release: compare them "
                f"yourself"], True
    newer = between(versions, pin, candidate)
    if not newer:
        state = "the pin" if candidate == pin else "not newer than the pin"
        return [f"{name}: pinned {pin}; npm {tag} {visible(candidate)} ({state}): nothing to take"], True
    lines = [f"{name}: pinned {pin}; npm {tag} {visible(candidate)}, {len(newer)} newer release(s): "
             + ", ".join(visible(v) for v in newer[-10:]) + (" (and older ones)" if len(newer) > 10 else "")]
    url, read = CHANGELOGS.get(package), True
    if url is None:
        lines.append(f"  no changelog source for {package} here: read its release notes before taking it")
    else:
        try:
            notes = sections(get_url(url).decode("utf-8", "replace"), url)
        except (OSError, ValueError) as error:
            notes, read = None, False
            lines.append(f"  the changelog could not be read ({visible(str(error))[:160]}): {url}")
        if notes is not None:
            lines.append(f"  changelog lines to read before taking it (keywords only; the whole text: {url}):")
            shown = hidden = 0
            for version in reversed(newer):
                hits, more = marked(notes.get(version, []))
                if shown >= SHOWN:  # past SHOWN lines the older releases are counted in one line
                    hidden += len(hits) + more
                    continue
                if version not in notes:
                    lines.append(f"  {visible(version)}: not in the changelog")
                room = hits[:SHOWN - shown]
                for hit in room:
                    lines.append(f"  {visible(version)}: {hit}")
                shown, more = shown + len(room), more + len(hits) - len(room)
                if more:
                    lines.append(f"  {visible(version)}: {more} more line(s) with a keyword")
            if hidden:
                lines.append(f"  older releases: {hidden} more line(s) with a keyword")
    lines.append(f"  to take {visible(candidate)}: on a branch set [{section}] version = {visible(candidate)}; then "
                 f".agents/bin/team image (bwrap: the team prefix), .agents/bin/team doctor (its pin line must say "
                 f"ok) and the smoke run of skills/setup.md step 6; set {pin} again to go back")
    return lines, read


def report(ini, names: list[str], get_url=fetch) -> int:
    """Each runner's lines; exit 0, or 1 when a registry or changelog could not be read. Nothing is changed."""
    ok = True
    for name in names:
        lines, read = runner_report(ini, name, get_url)
        ok = ok and read
        for line in lines:
            say(line)
    say("team: update-cli changed nothing; a new version reaches the bots only through [runner.X] version")
    return 0 if ok else 1


def do_update_cli(rest: list[str]) -> int:
    ini = config()
    known = runner_names(ini)
    if len(rest) > 1 or rest[:1] and rest[0] not in known:
        die(f"usage: team update-cli [RUNNER] (one of: {', '.join(known) or 'none'})")
    if rest:
        names = rest
    else:
        used, _ = image_runners(ini)
        names = sorted(name for name in used if name in known) or sorted(
            name for name in known if get(ini, f"runner.{name}", "version"))
    return report(ini, names)


COMMANDS = {"update-cli": do_update_cli}
USAGE = """
  team update-cli [RUNNER]            the checked update step of the runner CLIs: for each pinned runner whose install
                                      takes an npm package at {version}, the release npm offers, the releases since the
                                      pin and their changelog lines about headless runs, sign-in, keys, sandbox and
                                      defaults, then how to take it; changes nothing (exit 1: a source not read)"""
