#!/usr/bin/env python3
"""Build the release files of a commit, and check a folder of release files (Python 3.9+, stdlib, git, ssh-keygen).

Usage: scripts/release_pack.py build --commit C --out DIR [--repo DIR]
       scripts/release_pack.py check DIR --signers FILE

build writes into DIR, which must be empty or not exist:
  wouf-X.Y.Z.tar.gz   the pack of commit C: .agents/, INSTALL.md, LICENSE, NOTICE (and install.sh where C has it)
                      below wouf-X.Y.Z/, X.Y.Z from .agents/VERSION at C
  wouf-verify.py      verifier/wouf-verify.py at C, byte for byte
  SHA256SUMS          one line for each of the two and one for wouf-X.Y.Z.tar, the archive unpacked by gzip
The tar is what `git -c core.autocrlf=false -c core.eol=lf -c tar.umask=0022 archive --format=tar
--prefix=wouf-X.Y.Z/ C -- <the paths>` prints, so anyone with the tagged commit gets the .tar line without these
files. build then reads its own tar back and refuses unless it holds exactly the commit's pack files, each a regular
file with the bytes and the mode of its blob: a git attribute or filter that changes or drops a file (export-ignore,
export-subst, a line-end rule, a smudge filter, in the commit or in the builder's own git settings) stops the build
instead of changing the release. Two builds of one commit give the same bytes on one zlib; the gzip header is written
here and does not depend on the Python version. build never signs and reads no key: it prints the command the owner
runs (docs/RELEASING.md).

check ends 0 with a last line starting `verified-release X.Y.Z` only when SHA256SUMS.sig is a signature over
SHA256SUMS in the namespace wouf-release by a key of FILE, the archive is there, every listed file that is there
has its digest, the archive unpacks to the bytes of the .tar line, and DIR holds no file the sums do not list.
Anything else ends 1 with a last line `refused: <reason>`. A usage error ends 2. check runs on Linux, macOS or WSL:
on a system without os.O_NOFOLLOW or os.O_NONBLOCK (Windows) it cannot open a file without following a link and
refuses.

FILE is a release signers file (.agents/release_signers): comment lines, and lines of the form
`NAME namespaces="wouf-release" ssh-ed25519 KEY` (or sk-ssh-ed25519@openssh.com for a key on a hardware token).

Every line printed about a file or a folder shows its name with anything but plain printable characters escaped, so
no name can write a line of its own.

Stated limits: the signature says who published these bytes, not that the code is safe. Nothing here knows whether
FILE is the right signers file: compare the key's fingerprint with the places the owner published it. The gzip
bytes can differ between zlib versions; the .tar line does not, which is why it is listed. build runs where agents
run: the owner builds again on the signing computer and signs that folder (docs/RELEASING.md).
"""
import argparse
import hashlib
import io
import os
import re
import shlex
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import zlib
from pathlib import Path

NAMESPACE = "wouf-release"
PATHS = (".agents", "INSTALL.md", "LICENSE", "NOTICE")
OPTIONAL = ("install.sh",)
INSTALLER = "install.sh"
# The two lines of the repository's install.sh that build writes for the release (and nothing else).
PLACEHOLDERS = (b"VERSION=unreleased", b"SIGNERS=''")
VERIFIER = "verifier/wouf-verify.py"
SUMS, SIG = "SHA256SUMS", "SHA256SUMS.sig"
NUMBER = r"(?:0|[1-9][0-9]{0,4})"
VERSION = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}")
SUM_LINE = re.compile(r"([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._-]{0,99})")
ARCHIVE = re.compile(rf"wouf-({NUMBER}\.{NUMBER}\.{NUMBER})\.tar\.gz")
SIGNER = re.compile(r'([A-Za-z0-9][A-Za-z0-9._@-]{0,99}) namespaces="wouf-release" '
                    r"(ssh-ed25519|sk-ssh-ed25519@openssh\.com) ([A-Za-z0-9+/]{20,1000}={0,2})")
ARMOR = re.compile(rb"-----BEGIN SSH SIGNATURE-----\n[A-Za-z0-9+/=\n]{1,8000}-----END SSH SIGNATURE-----\n?")
FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
ARCHIVE_GIT = ("-c", "core.autocrlf=false", "-c", "core.eol=lf", "-c", "tar.umask=0022")
LIMIT = 64 * 1024 * 1024  # far more than any pack: the most bytes read from one file or unpacked from the archive
SMALL = 64 * 1024  # the most bytes read from SHA256SUMS, its signature or a signers file
# The gzip header written here: deflate, no flags, no time, "best compression", system unknown. Python's gzip module
# writes another system byte from 3.11 on, so its bytes would depend on the Python version.
GZIP_HEAD = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff"


class Refused(Exception):
    """A release folder that does not check, or a commit that cannot be built: the reason, one line."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def shown(text) -> str:
    """A name or a reason as it is printed: plain printable ASCII as it is, anything else escaped, so no file name
    writes a line of its own or steers a terminal."""
    return "".join(c if " " <= c <= "~" and c != "\\" else c.encode("unicode_escape").decode("ascii")
                   for c in str(text))


def git(repo: Path, *args: str) -> bytes:
    try:
        done = subprocess.run(["git", "-C", str(repo), *args], stdin=subprocess.DEVNULL, capture_output=True)
    except OSError:
        raise Refused("setup: git is required") from None
    if done.returncode:
        raise Refused(f"git {args[0] if args[0] != '-c' else 'archive'} failed in {repo}")
    return done.stdout


def gzipped(data: bytes) -> bytes:
    """data as one gzip member with GZIP_HEAD: the same bytes on every Python for one zlib."""
    packer = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    return (GZIP_HEAD + packer.compress(data) + packer.flush()
            + struct.pack("<II", zlib.crc32(data) & 0xFFFFFFFF, len(data) & 0xFFFFFFFF))


# ---------------------------------------------------------------- build

def release_of(repo: Path, commit: str) -> tuple[str, str, list[str]]:
    """(the commit's full id, its version, the paths its archive holds)."""
    full = git(repo, "rev-parse", "--verify", "--end-of-options", commit + "^{commit}").decode("ascii").strip()
    version = git(repo, "cat-file", "blob", f"{full}:.agents/VERSION").decode("utf-8", "replace").strip()
    if not VERSION.fullmatch(version):
        raise Refused(".agents/VERSION of the commit is not a version X.Y.Z")
    names = set(git(repo, "ls-tree", "-z", "--name-only", full).decode("utf-8", "surrogateescape").split("\0"))
    missing = [path for path in PATHS if path not in names]
    if missing:
        raise Refused(f"the commit has no {missing[0]}")
    return full, version, [*PATHS, *(path for path in OPTIONAL if path in names)]


def committed(repo: Path, full: str, paths: list) -> dict:
    """(mode, blob id) by name of every pack file of the commit; anything but a regular file there (a link, a
    submodule) refuses, as team update refuses such a pack."""
    files = {}
    for entry in filter(None, git(repo, "ls-tree", "-r", "-z", full, "--", *paths).split(b"\0")):
        head, name = entry.split(b"\t", 1)
        mode, kind, blob = head.decode("ascii").split()
        if kind != "blob" or mode not in ("100644", "100755"):
            raise Refused(f"the commit's {name.decode('utf-8', 'surrogateescape')} is not a regular file")
        files[name.decode("utf-8", "surrogateescape")] = (0o755 if mode == "100755" else 0o644, blob)
    return files


def archived(tar: bytes, stem: str, form: str) -> dict:
    """(mode, blob id) by name of every file in the tar below stem/, the id made as git makes a blob's; anything but
    folders and regular files below stem/ refuses."""
    files = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(tar), mode="r:") as members:
            for member in members:
                if member.isdir() and (member.name == stem or member.name.startswith(stem + "/")):
                    continue
                if not member.isreg() or not member.name.startswith(stem + "/"):
                    raise Refused(f"the archive's {member.name} is not a regular file below {stem}/")
                data = members.extractfile(member).read()
                blob = hashlib.new(form, b"blob %d\0" % len(data) + data).hexdigest()
                files[member.name[len(stem) + 1:]] = (member.mode & 0o777, blob)
    except tarfile.TarError:
        raise Refused("git archive did not print a tar") from None
    return files


def as_committed(repo: Path, full: str, paths: list, tar: bytes, stem: str) -> None:
    """Refuses unless the tar holds exactly the commit's pack files, each with the bytes and mode of its blob."""
    form = git(repo, "rev-parse", "--show-object-format").decode("ascii").strip()
    if form not in ("sha1", "sha256"):
        raise Refused("the repository's object format is not sha1 or sha256")
    want, have = committed(repo, full, paths), archived(tar, stem, form)
    for name in sorted(set(want) | set(have)):
        if want.get(name) != have.get(name):
            raise Refused(f"the archive would not hold {name} as committed (a git attribute or filter changes or "
                          "drops it); build where none does")


def released_installer(repo: Path, full: str, version: str) -> bytes:
    """install.sh of the commit with its two placeholder lines written: the version and the key lines of
    .agents/release_signers at the commit."""
    script = git(repo, "cat-file", "blob", f"{full}:{INSTALLER}")
    try:
        signers = signers_of(git(repo, "cat-file", "blob", f"{full}:.agents/release_signers"))
    except Refused as why:  # no key line yet, or a line that is not one: such a script could check nothing
        raise Refused(f"{INSTALLER} needs the key lines of .agents/release_signers at the commit "
                      f"(docs/RELEASING.md): {why}") from None
    lines = script.split(b"\n")
    for placeholder, line in ((PLACEHOLDERS[0], f"VERSION={version}"),
                              (PLACEHOLDERS[1], "SIGNERS='" + "\n".join(whole for _, whole in signers) + "'")):
        if lines.count(placeholder) != 1:
            raise Refused(f"{INSTALLER} must hold the line {placeholder.decode()} once")
        lines[lines.index(placeholder)] = line.encode("ascii")
    return b"\n".join(lines)


def build_files(repo: Path, commit: str) -> tuple[str, dict]:
    """(the version, the release files by name) of a commit; the same bytes each time."""
    full, version, paths = release_of(repo, commit)
    stem = f"wouf-{version}"
    tar = git(repo, *ARCHIVE_GIT, "archive", "--format=tar", f"--prefix={stem}/", full, "--", *paths)
    as_committed(repo, full, paths, tar, stem)
    files = {f"{stem}.tar.gz": gzipped(tar),
             "wouf-verify.py": git(repo, "cat-file", "blob", f"{full}:{VERIFIER}")}
    if INSTALLER in paths:
        files[INSTALLER] = released_installer(repo, full, version)
    listed = {**files, f"{stem}.tar": tar}
    files[SUMS] = "".join(f"{digest(listed[name])}  {name}\n" for name in sorted(listed)).encode("ascii")
    return version, files


def build(repo: Path, commit: str, out: Path) -> int:
    if out.is_symlink() or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        raise Refused(f"{out} is not an empty folder")
    version, files = build_files(repo, commit)
    out.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (out / name).write_bytes(data)
    print(f"WOUF {version}: {len(files)} files in {shown(out)}")
    print(files[SUMS].decode("ascii"), end="")
    print("Not signed. The owner builds again on a computer no agent runs on and signs that folder "
          "(docs/RELEASING.md):")
    print(f"  ssh-keygen -Y sign -f KEY -n {NAMESPACE} {shown(shlex.quote(str(out / SUMS)))}")
    print(f"then checks: python3 scripts/release_pack.py check {shown(shlex.quote(str(out)))} "
          "--signers .agents/release_signers")
    return 0


# ---------------------------------------------------------------- check

def read_plain(path: Path, limit: int = LIMIT) -> bytes:
    """The bytes of a regular file, never through a link, at most limit; read in pieces, so a large file costs no
    more memory than it has bytes below the limit."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise Refused(f"{path.name}: not a readable plain file") from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused(f"{path.name}: not a plain file")
        pieces, size = [], 0
        while size <= limit:
            piece = os.read(fd, min(1 << 20, limit + 1 - size))
            if not piece:
                break
            pieces.append(piece)
            size += len(piece)
    finally:
        os.close(fd)
    if size > limit:
        raise Refused(f"{path.name}: too large")
    return b"".join(pieces)


def signers_of(data: bytes) -> list[tuple[str, str]]:
    """(name, whole line) of each key line of a release signers file; any other line that is not a comment refuses.
    A line ends at a line feed (one carriage return before it is dropped) and nowhere else, and holds printable
    characters only, so a comment cannot carry a key line behind a character that only some readers take for a line
    end."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("signers: not UTF-8 text") from None
    found = []
    for number, line in enumerate(text.split("\n"), 1):
        line = line[:-1] if line.endswith("\r") else line
        if not line.isprintable():
            raise Refused(f"signers: line {number} holds a character that is not printable")
        if not line.strip() or line.startswith("#"):
            continue
        match = SIGNER.fullmatch(line)
        if not match:
            raise Refused(f"signers: line {number} is not a release signer line")
        found.append((match.group(1), line))
    if not found:
        raise Refused("signers: no release signer in the file")
    return found


def sums_of(data: bytes) -> tuple[str, dict]:
    """(the version, digest by name) of a SHA256SUMS file: its archive line names the version, its .tar line too."""
    try:
        lines = data.decode("ascii").split("\n")
    except UnicodeDecodeError:
        raise Refused("sums: not plain text") from None
    if lines[-1] != "" or len(lines) < 2:
        raise Refused("sums: no final line end")
    listed = {}
    for number, line in enumerate(lines[:-1], 1):
        match = SUM_LINE.fullmatch(line)
        if not match or match.group(2) in listed or match.group(2) in (SUMS, SIG):
            raise Refused(f"sums: line {number}")
        listed[match.group(2)] = match.group(1)
    archives = [name for name in listed if ARCHIVE.fullmatch(name)]
    if len(archives) != 1 or archives[0][:-3] not in listed:
        raise Refused("sums: one archive line and its .tar line are required")
    return ARCHIVE.fullmatch(archives[0]).group(1), listed


def signed_by(sums: bytes, sig: bytes, signers: list) -> tuple[str, str]:
    """(name, fingerprint) of the signer whose key made sig over sums in NAMESPACE; refuses when none did. The
    fingerprint is the one ssh-keygen prints for the key that verified."""
    binary = shutil.which("ssh-keygen")
    if not binary:
        raise Refused("setup: ssh-keygen is required")
    if not ARMOR.fullmatch(sig):
        raise Refused("signature: not one SSH signature")
    with tempfile.TemporaryDirectory() as folder:
        allowed, sigfile = Path(folder) / "signers", Path(folder) / "sig"
        allowed.write_text("".join(line + "\n" for _, line in signers), encoding="ascii")
        sigfile.write_bytes(sig)
        for name in dict.fromkeys(name for name, _ in signers):
            try:
                done = subprocess.run([binary, "-Y", "verify", "-f", str(allowed), "-I", name, "-n", NAMESPACE,
                                       "-s", str(sigfile)], input=sums, capture_output=True, timeout=60,
                                      env={"PATH": os.environ.get("PATH", "")})
            except (OSError, subprocess.TimeoutExpired):
                raise Refused("setup: ssh-keygen did not run") from None
            found = FINGERPRINT.search(done.stdout.decode("utf-8", "replace"))
            if done.returncode == 0 and found:
                return name, found.group(0)
    raise Refused("signature: not by a key of the signers file")


def unpacked(archive: bytes) -> bytes:
    """The archive as gzip unpacks it: one member, nothing after it, at most LIMIT."""
    try:
        unpacker = zlib.decompressobj(wbits=31)
        tar = unpacker.decompress(archive, LIMIT + 1)
    except zlib.error:
        raise Refused("archive: not gzip data") from None
    if len(tar) > LIMIT or unpacker.unconsumed_tail or not unpacker.eof or unpacker.unused_data:
        raise Refused("archive: not one gzip member of a sane size")
    return tar


def check(folder: Path, signers_file: Path) -> int:
    for flag in ("O_NOFOLLOW", "O_NONBLOCK"):  # Windows has neither: refuse rather than read through a link
        if not hasattr(os, flag):
            raise Refused(f"this system cannot open a file without following a link (os.{flag}); "
                          "run the check on Linux, macOS or WSL")
    if folder.is_symlink() or not folder.is_dir():
        raise Refused(f"{folder}: not a folder")
    signers = signers_of(read_plain(signers_file, SMALL))
    present = sorted(entry.name for entry in folder.iterdir())
    if SUMS not in present:
        raise Refused(f"sums: no {SUMS}")
    sums = read_plain(folder / SUMS, SMALL)
    if SIG not in present:
        raise Refused(f"signature: no {SIG}")
    name, fingerprint = signed_by(sums, read_plain(folder / SIG, SMALL), signers)
    version, listed = sums_of(sums)
    archive = f"wouf-{version}.tar.gz"
    if archive not in present:
        raise Refused(f"archive: no {archive}")
    for entry in present:
        if entry in (SUMS, SIG):
            continue
        if entry not in listed:
            raise Refused(f"unlisted file: {entry}")
        data = read_plain(folder / entry)
        if digest(data) != listed[entry]:
            raise Refused(f"digest: {entry}")
        if entry == archive and digest(unpacked(data)) != listed[archive[:-3]]:
            raise Refused(f"digest: {archive[:-3]} (the archive unpacked)")
    checked = len([entry for entry in present if entry in listed])
    print(f"verified-release {version}: {SUMS} signed by {name} ({fingerprint}); {checked} of {len(listed)} "
          f"listed files here, each with its digest")
    return 0


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(prog="release_pack.py", description="Build or check WOUF release files.")
    commands = parser.add_subparsers(dest="command", required=True)
    build_args = commands.add_parser("build")
    build_args.add_argument("--commit", required=True)
    build_args.add_argument("--out", required=True, type=Path)
    build_args.add_argument("--repo", type=Path, default=Path(__file__).resolve().parent.parent)
    check_args = commands.add_parser("check")
    check_args.add_argument("folder", type=Path)
    check_args.add_argument("--signers", required=True, type=Path)
    opts = parser.parse_args(argv)
    try:
        if opts.command == "build":
            return build(opts.repo, opts.commit, opts.out)
        return check(opts.folder, opts.signers)
    except Refused as why:
        print(f"refused: {shown(why)}")
        return 1
    except OSError as error:  # a folder that cannot be listed or made, a name too long: one line, no traceback
        print(f"refused: {shown(error.strerror or type(error).__name__)}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
