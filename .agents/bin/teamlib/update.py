"""Update only the files whose ownership the installation manifest records."""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib

from teamlib import core, engine
from teamlib.core import PROJECT, die, say, visible

USAGE = """
  team update [--to X.Y.Z | --from DIR] [--yes] [--force]
                                      preview a pack update from signed release files (the newest release,
                                      release X.Y.Z, or a folder of release files); --yes applies it and runs
                                      doctor; --force permits uncommitted changes to managed files
  team update --unsigned [--from URL|PATH] [--ref REF] [--yes] [--force]
                                      the same from a git repository; no release signature is checked
  team update --rollback [ID]          restore a backup (latest when ID is omitted)
  team update --list-backups           list dated managed-file and team-state backups
  team update --bots [--yes] [--wait]  preview a bot image refresh; --yes rebuilds and checks logins;
                                      --wait waits for running bot tasks without stopping them
"""
DEFAULT_SOURCE = 'https://github.com/vaiev/wouf'
# Where release files live: <base>/latest/download/<file> and <base>/download/vX.Y.Z/<file>. WOUF_RELEASE_URL names
# a mirror; the signature decides either way, so a mirror can withhold a release but not change one.
RELEASES = DEFAULT_SOURCE + '/releases'
SIGNERS = '.agents/release_signers'
NAMESPACE = 'wouf-release'
SUMS, SIG = 'SHA256SUMS', 'SHA256SUMS.sig'
NUMBER = r'(?:0|[1-9][0-9]{0,4})'
RELEASE_VERSION = re.compile(rf'{NUMBER}\.{NUMBER}\.{NUMBER}')
SUM_LINE = re.compile(r'([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._-]{0,99})')
ARCHIVE = re.compile(rf'wouf-({NUMBER}\.{NUMBER}\.{NUMBER})\.tar\.gz')
SIGNER = re.compile(r'([A-Za-z0-9][A-Za-z0-9._@-]{0,99}) namespaces="wouf-release" '
                    r'(ssh-ed25519|sk-ssh-ed25519@openssh\.com) ([A-Za-z0-9+/]{20,1000}={0,2})')
ARMOR = re.compile(rb'-----BEGIN SSH SIGNATURE-----\n[A-Za-z0-9+/=\n]{1,8000}-----END SSH SIGNATURE-----\n?')
FINGERPRINT = re.compile(r'SHA256:[A-Za-z0-9+/]{43}')
LIMIT = 64 * 1024 * 1024  # the most bytes read from one release file or unpacked from the archive
SMALL = 64 * 1024  # the most bytes read from SHA256SUMS, its signature or a signers file
NO_SIGNER = ('refused: .agents/release_signers holds no release key, so no release can be checked: add the '
             "publisher's key line (docs/RELEASING.md), then use team update or --from DIR; or take a git "
             'source unchecked with --from URL|PATH --unsigned')
MANIFEST = '.agents/team/.pack-files'
VERSION = '.agents/VERSION'
BACKUPS = '.agents/team/backups'
OWNERSHIP = 'ownership manifest missing: stop; follow INSTALL.md Update ownership guidance'


@contextmanager
def read_only_store():
    """Keep masking secrets without the store helper's normal mkdir/chmod housekeeping."""
    original = core.secrets_module

    def readonly():
        store = original()
        base = os.environ.get('WOUF_SECRET_DIR') or os.path.join(
            os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'wouf', 'secrets')
        store.store_dir = lambda: Path(base).expanduser().resolve()
        return store

    core.secrets_module = readonly
    try:
        yield
    finally:
        core.secrets_module = original


def register_secrets():
    if sys.argv[1:2] == ['update'] and '--bots' in sys.argv[2:]:
        # This path emits names/status only, never build output or install commands.
        # It must work without opening, unlocking or querying the secret store.
        return
    with read_only_store():
        core.register_stored()


# Bootstrap the new pack's actual `team doctor` in a fresh interpreter. It may predate this updater;
# patch only store housekeeping, leaving its own startup, registry and doctor checks in control.
# It runs isolated (python3 -I) and loads teamlib by its path: .agents/bin is never on sys.path (T-43).
DOCTOR = """import importlib.util, os, runpy, sys
from pathlib import Path
team = Path(sys.argv[1]).resolve()
lib = team.parent / 'teamlib'
spec = importlib.util.spec_from_file_location('teamlib', lib / '__init__.py', submodule_search_locations=[str(lib)])
sys.modules['teamlib'] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sys.modules['teamlib'])
from teamlib import core
original = core.secrets_module
def readonly():
    store = original()
    base = os.environ.get('WOUF_SECRET_DIR') or os.path.join(
        os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'wouf', 'secrets')
    store.store_dir = lambda: Path(base).expanduser().resolve()
    return store
core.secrets_module = readonly
sys.argv = [str(team), 'doctor']
runpy.run_path(str(team), run_name='__main__')
"""


class UpdateParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default error echoes arbitrary arguments, which may contain credentials.
        die('usage: team update [--to X.Y.Z | --from DIR] [--yes] [--force], '
            'team update --unsigned [--from URL|PATH] [--ref REF] [--yes] [--force] '
            'or team update --bots [--yes] [--wait]')


def managed_name(name):
    parts = PurePosixPath(name).parts
    if (len(parts) < 2 or parts[0] != '.agents' or parts[1] == 'team'
            or any(p in ('.', '..') for p in name.split('/'))
            or '/'.join(parts) != name or not name.isprintable() or '\\' in name):
        die('invalid managed path: ownership must stay inside .agents/ and outside .agents/team/')
    if protected(name):
        die('unsafe managed path: secret stores, keys and bot data cannot be managed')
    return name


def protected(name):
    parts = PurePosixPath(name).parts
    if any(p.lower() in ('secrets', 'keys', 'storage', 'storages', 'logins') for p in parts):
        return True
    leaf = parts[-1].lower()
    if leaf.startswith('.env') or leaf in ('.salt', 'auth.json', 'login.json') or leaf.endswith(('.key', '.pem')):
        return True
    store = os.environ.get('WOUF_SECRET_DIR') or os.path.join(
        os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'wouf', 'secrets')
    target = (PROJECT / name).absolute()
    secret = Path(store).expanduser().resolve()
    return target == secret or secret in target.parents


def parents_safe(root, name):
    """No managed operation may follow a link or turn a user's file into a directory."""
    for parent in (root / name).parents:
        if parent == root:
            break
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            return False
    return True


def read_file(root, name):
    if not parents_safe(root, name):
        die('unsafe managed path: a parent is a symlink or is not a directory')
    path = root / name
    if path.is_symlink():
        die('unsafe managed path: symlinks cannot be replaced, even with --force')
    if not path.exists():
        return None
    mode = path.stat().st_mode
    if not stat.S_ISREG(mode):
        die('unsafe managed path: expected a regular file')
    return path.read_bytes(), stat.S_IMODE(mode)


def manifest_names(data):
    """Use the same ownership rules for installed and archived manifests."""
    return {managed_name(name) for name in data.decode('utf-8').splitlines() if name}


def manifest():
    saved = read_file(PROJECT, MANIFEST)
    if saved is None:
        die(OWNERSHIP)
    try:
        owned = manifest_names(saved[0])
    except UnicodeDecodeError:
        die('invalid ownership manifest: expected UTF-8 paths; follow INSTALL.md Update ownership guidance')
    if VERSION not in owned:
        die('pack VERSION is not managed: follow INSTALL.md Update ownership guidance')
    return saved, {name: read_file(PROJECT, name) for name in sorted(owned)}


def git(at, *args):
    # Git errors can echo a URL containing credentials. Report the failed step, never git's raw diagnostics.
    result = subprocess.run(['git', '-C', str(at), *args], stdin=subprocess.DEVNULL,
                            capture_output=True)
    if result.returncode:
        die('update: git operation failed; check the source, ref and repository access')
    return result.stdout


def source_files(repo):
    entries = git(repo, 'ls-tree', '-rz', 'HEAD', '--', '.agents').split(b'\0')
    names = []
    for entry in filter(None, entries):
        header, raw_name = entry.split(b'\t', 1)
        name = raw_name.decode('utf-8')
        mode, kind, _ = header.split()
        if not name.startswith('.agents/team/') and (kind != b'blob' or mode not in (b'100644', b'100755')):
            die('source is not a safe WOUF pack: only regular pack files are supported')
        names.append(name)
    return pack_files(names, lambda name: read_file(repo, name))


def pack_files(names, reader):
    """The pack's files by name, .agents/team/ left out; reader(name) gives (bytes, mode), or None for a name
    that is not a regular file."""
    files = {}
    for name in names:
        if name == '.agents/team' or name.startswith('.agents/team/'):
            continue
        managed_name(name)
        files[name] = reader(name)
        if files[name] is None:
            die('source is not a safe WOUF pack: only regular pack files are supported')
    required = ('.agents/START.md', '.agents/rules.md', '.agents/roles/lead.md',
                '.agents/bin/team', '.agents/bin/teamlib/core.py', VERSION)
    if not all(name in files for name in required) or reader('.agents/team/config.ini') is None:
        die('source is not a WOUF pack: required pack files are missing')
    return files


# ---- signed release files (T-63): nothing is unpacked before the signature and the digests check.

class Refused(Exception):
    """A release that does not check: the reason, one line."""


def refuse(reason):
    sys.stdout.flush()  # the refusal stays the last line where both streams go to one file
    say('refused: ' + visible(reason), err=True)
    raise SystemExit(1)


def read_plain(path, limit):
    """The bytes of a regular file, never through a link, at most limit."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise Refused(f'{path.name}: not a readable plain file') from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused(f'{path.name}: not a plain file')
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
        raise Refused(f'{path.name}: too large')
    return b''.join(pieces)


def signers_of(data):
    """(name, whole line) of each key line of a release signers file, as scripts/release_pack.py reads it."""
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        raise Refused('signers: not UTF-8 text') from None
    found = []
    for number, line in enumerate(text.split('\n'), 1):
        line = line[:-1] if line.endswith('\r') else line
        if not line.isprintable():
            raise Refused(f'signers: line {number} holds a character that is not printable')
        if not line.strip() or line.startswith('#'):
            continue
        match = SIGNER.fullmatch(line)
        if not match:
            raise Refused(f'signers: line {number} is not a release signer line')
        found.append((match.group(1), line))
    return found


def fingerprints(data):
    """The SHA256 fingerprints of a signers file's keys, as ssh-keygen prints them; ['none'] without a key."""
    try:
        keys = [SIGNER.fullmatch(line).group(3) for _, line in signers_of(data)]
    except Refused as why:
        return [f'unreadable ({why})']
    return ['SHA256:' + base64.b64encode(hashlib.sha256(base64.b64decode(key)).digest()).decode().rstrip('=')
            for key in keys] or ['none']


def sums_of(data):
    """(the version, digest by name) of a SHA256SUMS file: its archive line names the version, its .tar line too."""
    try:
        lines = data.decode('ascii').split('\n')
    except UnicodeDecodeError:
        raise Refused('sums: not plain text') from None
    if lines[-1] != '' or len(lines) < 2:
        raise Refused('sums: no final line end')
    listed = {}
    for number, line in enumerate(lines[:-1], 1):
        match = SUM_LINE.fullmatch(line)
        if not match or match.group(2) in listed or match.group(2) in (SUMS, SIG):
            raise Refused(f'sums: line {number}')
        listed[match.group(2)] = match.group(1)
    archives = [name for name in listed if ARCHIVE.fullmatch(name)]
    if len(archives) != 1 or archives[0][:-3] not in listed:
        raise Refused('sums: one archive line and its .tar line are required')
    return ARCHIVE.fullmatch(archives[0]).group(1), listed


def signed_by(sums, sig, signers):
    """(name, fingerprint) of the signer whose key made sig over sums in NAMESPACE; refuses when none did."""
    binary = shutil.which('ssh-keygen')
    if not binary:
        raise Refused('signature: ssh-keygen is required to check it')
    if not ARMOR.fullmatch(sig):
        raise Refused('signature: not one SSH signature')
    with tempfile.TemporaryDirectory(prefix='wouf-signers-', dir=temporary_root()) as folder:
        allowed, sigfile = Path(folder) / 'signers', Path(folder) / 'sig'
        core.put_bytes(allowed, ''.join(line + '\n' for _, line in signers).encode('ascii'), 0o600)
        core.put_bytes(sigfile, sig, 0o600)
        for name in dict.fromkeys(name for name, _ in signers):
            try:
                done = subprocess.run([binary, '-Y', 'verify', '-f', str(allowed), '-I', name, '-n', NAMESPACE,
                                       '-s', str(sigfile)], input=sums, capture_output=True, timeout=60,
                                      env={'PATH': os.environ.get('PATH', '')})
            except (OSError, subprocess.TimeoutExpired):
                raise Refused('signature: ssh-keygen did not run') from None
            found = FINGERPRINT.search(done.stdout.decode('utf-8', 'replace'))
            if done.returncode == 0 and found:
                return name, found.group(0)
    raise Refused('signature: not by a key of the installed .agents/release_signers')


def gunzip(archive):
    """The archive as gzip unpacks it: one member, nothing after it, at most LIMIT."""
    try:
        unpacker = zlib.decompressobj(wbits=31)
        tar = unpacker.decompress(archive, LIMIT + 1)
    except zlib.error:
        raise Refused('archive: not gzip data') from None
    if len(tar) > LIMIT or unpacker.unconsumed_tail or not unpacker.eof or unpacker.unused_data:
        raise Refused('archive: not one gzip member of a sane size')
    return tar


def host_allowed(url):
    """https, or plain http to this computer; never a name and password in the address."""
    try:
        parts = urllib.parse.urlsplit(url)
        local = parts.scheme == 'http' and parts.hostname in ('localhost', '127.0.0.1', '::1')
    except ValueError:
        return False
    return '@' not in parts.netloc and (parts.scheme == 'https' or local)


def release_base():
    base = (os.environ.get('WOUF_RELEASE_URL') or RELEASES).rstrip('/')
    if not host_allowed(base):
        raise Refused('download: the release host must use https (plain http only on this computer) and hold '
                      'no name or password')
    return base


class SameRules(urllib.request.HTTPRedirectHandler):
    """A redirect is followed only to an address release_base would take."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not host_allowed(newurl):
            raise urllib.error.URLError('redirect refused')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, name, limit):
    """The bytes at url, at most limit; a failure names the file, never the address or the host's answer."""
    request = urllib.request.Request(url, headers={'User-Agent': 'wouf-team-update'})
    opener = urllib.request.build_opener(SameRules)
    try:
        with opener.open(request, timeout=60) as answer:
            data = answer.read(limit + 1)
    except Exception:  # noqa: BLE001 - any failure of a hostile host is a refusal; its text is never shown
        raise Refused(f'download: {name} could not be fetched from the release host') from None
    if len(data) > limit:
        raise Refused(f'download: {name} is too large')
    return data


def release_files(folder, want):
    """(sums, sig, a reader of the archive by name) from a folder or from the release host."""
    if folder is not None:
        if folder.is_symlink() or not folder.is_dir():
            raise Refused(f'{folder.name}: not a folder')
        return (read_plain(folder / SUMS, SMALL), read_plain(folder / SIG, SMALL) if (folder / SIG).exists()
                else None, lambda name: read_plain(folder / name, LIMIT))
    base = release_base()
    where = f'{base}/download/v{want}' if want else f'{base}/latest/download'
    sums = fetch(f'{where}/{SUMS}', SUMS, SMALL)
    try:
        sig = fetch(f'{where}/{SIG}', SIG, SMALL)
    except Refused:
        sig = None
    return sums, sig, lambda name: fetch(f'{base}/download/v{ARCHIVE.fullmatch(name).group(1)}/{name}', name, LIMIT)


def checked_release(folder, want):
    """(version, signer, fingerprint, tar bytes) of a release the installed signers vouch for; refuses otherwise."""
    installed = PROJECT / SIGNERS
    signers = signers_of(read_plain(installed, SMALL)) if installed.exists() or installed.is_symlink() else []
    if not signers:
        sys.stdout.flush()
        say(NO_SIGNER, err=True)
        raise SystemExit(1)
    sums, sig, archive_of = release_files(folder, want)
    if sig is None:
        raise Refused(f'signature: no {SIG}')
    name, fingerprint = signed_by(sums, sig, signers)
    version, listed = sums_of(sums)
    if want and version != want:
        raise Refused(f'sums: they name release {version}, not the asked {want}')
    archive_name = f'wouf-{version}.tar.gz'
    archive = archive_of(archive_name)
    if hashlib.sha256(archive).hexdigest() != listed[archive_name]:
        raise Refused(f'digest: {archive_name}')
    tar = gunzip(archive)
    if hashlib.sha256(tar).hexdigest() != listed[archive_name[:-3]]:
        raise Refused(f'digest: {archive_name[:-3]} (the archive unpacked)')
    return version, name, fingerprint, tar


def member_parts(member, stem):
    parts = member.name.split('/')
    if (member.name.startswith('/') or parts[0] != stem or any(p in ('', '.', '..') for p in parts[1:])
            or not member.name.isprintable() or not (member.isreg() or member.isdir())):
        raise Refused(f'archive: member {visible(member.name)} is not a plain file or folder below {stem}/')
    return parts


def unpack(tar, version):
    """The archive's files below wouf-X.Y.Z/, read in memory: name (relative to that folder) -> (bytes, mode).
    A link, a device, an absolute name, '..', a name twice or a file that is also a folder refuses the archive."""
    stem, files, folders = f'wouf-{version}', {}, set()
    try:
        with tarfile.open(fileobj=io.BytesIO(tar), mode='r:') as archive:
            for member in archive:
                parts = member_parts(member, stem)
                name = '/'.join(parts[1:])
                if name in files or (member.isreg() and name in folders):
                    raise Refused(f'archive: member {visible(member.name)} appears twice')
                if member.isdir():
                    folders.add(name)
                    continue
                folders.update('/'.join(parts[1:end]) for end in range(2, len(parts)))
                files[name] = (archive.extractfile(member).read(), 0o755 if member.mode & 0o111 else 0o644)
    except (tarfile.TarError, EOFError):
        raise Refused('archive: not a tar') from None
    if folders & files.keys():
        raise Refused('archive: a name is both a file and a folder')
    return files


def dirty_check(owned, force):
    probe = subprocess.run(['git', '-C', str(PROJECT), 'rev-parse', '--is-inside-work-tree'],
                           capture_output=True)
    if probe.returncode:
        # A plain-folder installation has no git baseline against which to detect edits.
        if (PROJECT / '.git').exists():
            die('update: cannot check the project git repository for uncommitted changes')
        say('Managed-file git check: unavailable (project is not a git working tree).')
        return
    paths = sorted({*owned, MANIFEST})
    changed = git(PROJECT, '--no-optional-locks', '--literal-pathspecs', 'status',
                  '--porcelain=v1', '-z', '--untracked-files=all', '--', *paths)
    entries = changed.split(b'\0')
    say(f'Uncommitted managed changes: {sum(bool(entry) for entry in entries)}')
    for entry in filter(None, entries):
        say('  ' + visible(entry.decode('utf-8', errors='replace')))
    if changed and not force:
        die('uncommitted changes to managed files or the manifest: commit or restore them, or use --force')


def user_files(owned):
    kept = set()
    for folder, directories, files in os.walk(PROJECT / '.agents', followlinks=False):
        parent = Path(folder)
        directories[:] = sorted(name for name in directories if parent / name != PROJECT / '.agents/team')
        for name in [*directories, *files]:
            path = parent / name
            relative = path.relative_to(PROJECT).as_posix()
            if (path.is_symlink() or not path.is_dir()) and relative not in owned:
                kept.add(relative)
    return kept


def version(files):
    saved = files.get(VERSION)
    if saved is None:
        die('pack VERSION missing; follow INSTALL.md Update ownership guidance')
    value = saved[0].decode('ascii').strip()
    version_key(value)
    return value


def version_key(value):
    if not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value):
        die('invalid pack VERSION: expected MAJOR.MINOR.PATCH')
    return tuple(int(p) for p in value.split('.'))


def plan_update(owned, incoming):
    added, changed, desired = [], [], {}
    kept = user_files(owned)
    for name, saved in sorted(incoming.items()):
        if name not in owned and not parents_safe(PROJECT, name):
            if any(str(parent) in owned for parent in PurePosixPath(name).parents):
                die('update stopped: pack file/directory layout changed; use the INSTALL.md manual fallback')
            kept.add(name)
            continue
        if name not in owned and os.path.lexists(PROJECT / name):
            kept.add(name)
            continue
        desired[name] = saved
        if owned.get(name) is None:
            added.append(name)
        elif owned[name] != saved:
            changed.append(name)
    retired = sorted(owned.keys() - incoming.keys())
    caches = bytecode_files([*changed, *retired])
    return dict(added=added, changed=changed, retired=retired, caches=caches,
                kept=sorted(kept - caches.keys()), desired=desired)


def show_plan(owned, plan, source):
    for line in plan['notes']:
        say(line)
    say(f'Pack version now:   {version(owned)}')
    say(f'Pack version after: {version(plan["desired"])}')
    say(source)
    say('Upgrade path: ' + ' -> '.join(plan['path']))
    for name, descriptions in plan['steps_plan']:
        say('Step: ' + name)
        for description in descriptions:
            say('  ' + visible(description))
    say(f'Free disk space: {plan["free"]} bytes; required: {plan["required"]} bytes')
    for key, title in (('added', 'Added'), ('changed', 'Changed'), ('retired', 'Retired'),
                       ('kept', 'Kept (user-owned)'), ('caches', 'Managed bytecode caches removed')):
        say(f'{title}: {len(plan[key])}')
        for name in plan[key]:
            say('  ' + visible(name))
    say('Team state, board, decisions, secrets and bot storages are preserved.')


def bytecode_files(names):
    """Match only caches of changed/retired managed modules, without following a cache-directory link."""
    caches = {}
    for name in names:
        if not name.endswith('.py'):
            continue
        module = PurePosixPath(name)
        folder = module.parent / '__pycache__'
        path = PROJECT / folder
        if not parents_safe(PROJECT, str(folder / 'cache')) or not path.is_dir():
            continue
        for cache in path.iterdir():
            if (cache.name.startswith(module.stem + '.') and cache.name.endswith('.pyc')
                    and not cache.is_symlink() and cache.is_file()):
                relative = cache.relative_to(PROJECT).as_posix()
                caches[relative] = read_file(PROJECT, relative)
    return caches


def make_parents(path, created):
    missing = []
    parent = path.parent
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    for directory in reversed(missing):
        directory.mkdir()
        created.append(directory)


def write_file(name, saved, created):
    if not parents_safe(PROJECT, name):
        die('update stopped: an unsafe parent appeared during apply')
    path = PROJECT / name
    if saved is None and not os.path.lexists(path):
        return
    make_parents(path, created)
    # Replacing the inode also avoids changing user data linked to a managed file by a hard link.
    if os.path.lexists(path):
        path.unlink()
    if saved is not None:
        data, mode = saved
        if core.mask_bytes(data) != data:
            die('update refused: managed content contains secret material')
        core.put_bytes(path, data, mode)



def validate_plan(saved_manifest, owned, plan):
    if read_file(PROJECT, MANIFEST) != saved_manifest:
        die('update stopped: ownership manifest changed after planning; run again')
    for name, saved in owned.items():
        if read_file(PROJECT, name) != saved:
            die('update stopped: a managed file changed after planning; run again')
    for name in plan['added']:
        if name not in owned and (not parents_safe(PROJECT, name) or os.path.lexists(PROJECT / name)):
            die('update stopped: a new file appeared after planning; run again')
    for name, saved in plan['caches'].items():
        if read_file(PROJECT, name) != saved:
            die('update stopped: a managed bytecode cache changed after planning; run again')


def apply_plan(saved_manifest, owned, plan):
    validate_plan(saved_manifest, owned, plan)
    backup_id = make_backup(saved_manifest, owned, plan)
    created = []
    try:
        for name in [*plan['added'], *plan['changed']]:
            if name != VERSION:
                write_file(name, plan['desired'][name], created)
        for name in [*plan['retired'], *plan['caches']]:
            write_file(name, None, created)
        migrated = run_steps(plan['steps'], plan['desired'], apply=True)[1]
        for name, saved in migrated.items():
            if saved != plan['desired'][name]:
                write_file(name, saved, created)
        write_file(VERSION, plan['desired'][VERSION], created)
        manifest_data = ''.join(name + '\n' for name in sorted(plan['desired'])).encode('utf-8')
        write_file(MANIFEST, (manifest_data, saved_manifest[1]), created)
    except BaseException:
        try:
            restore_backup(backup_id, live_owned=set(plan['desired']))
            for directory in reversed(created):
                if directory.exists():
                    directory.rmdir()
        except BaseException:
            die('update failed and rollback was incomplete; use team update --rollback ' + backup_id, 1)
        die('update failed; automatically rolled back from backup ' + backup_id, 1)
    say('Backup: ' + backup_id)


def doctor(plan):
    say('Running team doctor:')
    try:
        result = subprocess.run([sys.executable, '-I', '-B', '-c', DOCTOR, str(PROJECT / '.agents/bin/team')],
                                cwd=PROJECT, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, errors='replace')
    except OSError:
        result = subprocess.CompletedProcess([], 1, '', 'team doctor could not be started')
    if result.stdout:
        say(result.stdout.rstrip())
    if result.stderr:
        say(result.stderr.rstrip(), err=True)
    counts = ', '.join(f'{len(plan[key])} {key}' for key in ('added', 'changed', 'retired'))
    status = 'doctor passed' if result.returncode == 0 else f'doctor failed (exit {result.returncode})'
    say(f'Update applied: {counts}; {len(plan["kept"])} user files kept; {status}.')
    return 0 if result.returncode == 0 else 1


def image_recipe():
    code = DOCTOR[:DOCTOR.index("sys.argv = [str(team), 'doctor']")] + """
import contextlib, hashlib, io
from teamlib.engine import recipe
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    text = recipe(core.config())
print(hashlib.sha256(text.encode('utf-8')).hexdigest())
"""
    try:
        result = subprocess.run([sys.executable, '-I', '-B', '-c', code, str(PROJECT / '.agents/bin/team')],
                                cwd=PROJECT, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, timeout=30)
        if result.returncode == 0 and re.fullmatch(r'[0-9a-f]{64}\n', result.stdout):
            return result.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def temporary_root():
    root = Path(tempfile.gettempdir()).resolve()
    # TMPDIR may point inside the project. The clone must stay outside it, even for previews.
    if root == PROJECT or PROJECT in root.parents:
        root = PROJECT.parent
    return root


# Steps exchange only managed bytes with a fresh interpreter, never project paths or environment secrets.
# The audit guard catches accidental direct IO; release scripts still must be trusted and reviewed.
STEP_RUNNER = r'''
import base64, contextlib, io, json, os, sys
request = json.load(sys.stdin)
stdlib = os.path.realpath(os.path.dirname(os.__file__)) + os.sep

def audit(event, args):
    if event == 'open':
        path, mode, flags = args
        if not isinstance(path, (str, bytes)):
            raise PermissionError('direct IO is unavailable to upgrade steps')
        path = os.path.realpath(os.fsdecode(path))
        if (not path.startswith(stdlib) or 'site-packages' in path.split(os.sep)
                or 'dist-packages' in path.split(os.sep)
                or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
            raise PermissionError('use the managed pack API')
    elif event.startswith(('subprocess.', 'socket.', 'ctypes.', 'shutil.', 'winreg.')):
        raise PermissionError('external operations are unavailable to upgrade steps')
    elif event.startswith('os.') and event not in ('os.listdir', 'os.scandir'):
        raise PermissionError('filesystem operations are unavailable to upgrade steps')

sys.addaudithook(audit)
files = {name: [base64.b64decode(saved[0]), saved[1]] for name, saved in request['files'].items()}

class Pack:
    def read_text(self, name):
        return files[name][0].decode('utf-8')

    def write_text(self, name, text):
        if not request['apply']:
            raise PermissionError('plan must be read only')
        if name not in files or name == '.agents/VERSION':
            raise PermissionError('steps can only modify target managed files other than VERSION')
        files[name][0] = text.encode('utf-8')

plans = []
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    for name, script in request['steps']:
        namespace = {'pack': Pack(), '__name__': 'wouf_upgrade_step'}
        exec(compile(script, name, 'exec'), namespace)
        if not callable(namespace.get('plan')) or not callable(namespace.get('apply')):
            raise ValueError('steps require plan() and apply()')
        description = namespace['plan']()
        if not isinstance(description, list) or not all(isinstance(s, str) for s in description):
            raise ValueError('plan() must return a list of descriptions')
        plans.append([name, description])
        if request['apply']:
            namespace['apply']()
json.dump({'plans': plans, 'files': {name: [base64.b64encode(saved[0]).decode('ascii'), saved[1]]
                                  for name, saved in files.items()}}, sys.stdout)
'''


def upgrade_path(current, target, incoming, opts):
    if version_key(target) < version_key(current):
        if not opts.force or not (opts.ref if opts.unsigned else opts.to == target):
            die('downgrade refused: name the older release with --to (or --unsigned with --ref) and --force')
        say('Explicit downgrade: no reverse steps; use a backup to restore older team state.')
        return [current, target], []
    versions = {}
    for name in incoming:
        match = re.fullmatch(r'\.agents/upgrade/([0-9]+\.[0-9]+\.[0-9]+)\.md', name)
        if match:
            value = match[1]
            if version_key(current) < version_key(value) <= version_key(target):
                versions[value] = name
    if target != current and target not in versions:
        die('upgrade path incomplete: target release entry missing')
    path, steps = [current], []
    for value in sorted(versions, key=version_key):
        text = incoming[versions[value]][0].decode('utf-8')
        previous = re.findall(r'^From: (\S+)\s*$', text, re.MULTILINE)
        if previous != [path[-1]]:
            die('upgrade path incomplete: each entry must name its immediate predecessor with From:')
        declared = re.findall(r'^Step: (\S+)\s*$', text, re.MULTILINE)
        actual = sorted(name for name in incoming if name.startswith(f'.agents/upgrade/{value}/')
                        and name.endswith('.py'))
        if len(set(declared)) != len(declared) or set(declared) != set(actual):
            die('upgrade path invalid: Step: lines must name each release script exactly once')
        for name in declared:
            steps.append((name, incoming[name][0].decode('utf-8')))
        path.append(value)
    return path, steps


def run_steps(steps, files, apply=False):
    if not steps:
        return [], files
    payload = dict(steps=steps, apply=apply,
                   files={name: [base64.b64encode(saved[0]).decode('ascii'), saved[1]]
                          for name, saved in files.items() if saved is not None})
    try:
        result = subprocess.run([sys.executable, '-I', '-B', '-c', STEP_RUNNER],
                                input=json.dumps(payload), capture_output=True, text=True,
                                cwd=temporary_root(), env={}, timeout=30)
        if result.returncode:
            die('upgrade step failed during ' + ('apply' if apply else 'dry-run'), 1)
        output = json.loads(result.stdout)
        migrated = {name: (base64.b64decode(saved[0], validate=True), saved[1])
                    for name, saved in output['files'].items()}
        if migrated.keys() != files.keys() or any(migrated[n][1] != files[n][1] for n in files):
            die('upgrade step changed ownership or modes', 1)
        if migrated[VERSION] != files[VERSION] or (not apply and migrated != files):
            die('upgrade step changed VERSION or wrote during dry-run', 1)
        return output['plans'], migrated
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        die('upgrade step failed: invalid result or exceeded 30 seconds', 1)


# Only known declarative/event state is archived. env/ contains logins, storage and caches;
# secrets.md is merely a list of names but is excluded along with all unknown private material.
STATE_FILES = {'board.md', 'decisions.md', 'config.ini', 'schedule.md', 'tools.md', 'provision.sh'}
STATE_DIRS = {'events', 'bots', 'skills', 'knowledge', 'logs'}


def state_name(name):
    parts = PurePosixPath(name).parts
    if len(parts) < 3 or parts[:2] != ('.agents', 'team') or protected(name):
        return False
    if any(p.startswith('.') or p in ('auth', 'login', 'logins') for p in parts[2:]):
        return False
    return ((len(parts) == 3 and parts[2] in STATE_FILES)
            or (parts[2] in STATE_DIRS and parts[-1].endswith(('.md', '.jsonl')))
            or name == '.agents/team/events/ORIGIN')


def state_files():
    result = {}
    team = PROJECT / '.agents/team'
    for folder, directories, files in os.walk(team, followlinks=False):
        parent = Path(folder)
        directories[:] = [name for name in directories
                          if (parent / name).relative_to(team).parts[0] in STATE_DIRS
                          and not (parent / name).is_symlink()]
        for leaf in files:
            path = parent / leaf
            name = path.relative_to(PROJECT).as_posix()
            if state_name(name) and not path.is_symlink():
                result[name] = read_file(PROJECT, name)
    return result


def backup_safe(files):
    for name, saved in files.items():
        data = name.encode('utf-8')
        if (core.mask_bytes(data) != data
                or (saved is not None and core.mask_bytes(saved[0]) != saved[0])):
            die('update refused: a managed or team-state file contains secret material; remove it first')


def backup_directory(create=False):
    if not parents_safe(PROJECT, BACKUPS + '/check'):
        die('unsafe backup directory: symlinks or non-directory parents refused')
    path = PROJECT / BACKUPS
    if protected(BACKUPS + '/archive'):
        die('backup path overlaps the secret store; choose a separate secret store before updating')
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    return path


def make_backup(saved_manifest, owned, plan):
    files = {**owned, **plan['caches'], **state_files(), MANIFEST: saved_manifest}
    backup_safe(files)
    metadata = dict(format=1, current=version(owned), target=version(plan['desired']),
                    owned=sorted(owned), added=plan['added'],
                    missing=sorted(name for name, saved in files.items() if saved is None))
    backup_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ-') + uuid.uuid4().hex[:8]
    folder = backup_directory(create=True)
    path = folder / (backup_id + '.tar.gz')
    try:
        with path.open('xb') as handle:
            os.fchmod(handle.fileno(), 0o600)
            with tarfile.open(fileobj=handle, mode='w:gz') as archive:
                for name, saved in {**files, 'wouf-backup.json':
                                    (json.dumps(metadata).encode('utf-8'), 0o600)}.items():
                    if saved is None:
                        continue
                    data, mode = saved
                    info = tarfile.TarInfo(name)
                    info.size, info.mode = len(data), mode
                    archive.addfile(info, io.BytesIO(data))
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return backup_id


def backup_ids():
    folder = backup_directory()
    return sorted(p.name[:-7] for p in folder.glob('*.tar.gz')
                  if re.fullmatch(r'[0-9]{8}T[0-9]{6}\.[0-9]{6}Z-[0-9a-f]{8}\.tar\.gz', p.name)
                  and p.is_file() and not p.is_symlink())


def restore_backup(backup_id, live_owned=None):
    if backup_id not in backup_ids():
        die('backup not found; use team update --list-backups')
    path = backup_directory() / (backup_id + '.tar.gz')
    try:
        with tarfile.open(path, 'r:gz') as archive:
            members = archive.getmembers()
            if any(not m.isfile() for m in members) or len({m.name for m in members}) != len(members):
                raise ValueError('invalid archive')
            metadata = json.load(archive.extractfile('wouf-backup.json'))
            if metadata['format'] != 1:
                raise ValueError('unknown format')
            owned = {managed_name(name) for name in metadata['owned']}
            added = {managed_name(name) for name in metadata['added']}
            files = {}
            for member in members:
                name = member.name
                if name == 'wouf-backup.json':
                    continue
                cache = ('/__pycache__/' in name and name.endswith('.pyc')
                         and managed_name(name))
                if name not in owned and name != MANIFEST and not state_name(name) and not cache:
                    raise ValueError('unsafe member')
                files[name] = archive.extractfile(member).read(), member.mode & 0o777
            for name in metadata['missing']:
                if name not in owned:
                    raise ValueError('unsafe missing path')
                files[name] = None
            if MANIFEST not in files or VERSION not in files:
                raise ValueError('missing manifest or version')
            recorded = manifest_names(files[MANIFEST][0])
            if recorded != owned or not owned <= files.keys():
                raise ValueError('inconsistent manifest')
    except (OSError, tarfile.TarError, ValueError, KeyError, TypeError, UnicodeError):
        die('backup invalid; nothing restored', 1)
    if live_owned is None:
        current_manifest = read_file(PROJECT, MANIFEST)
        live_owned = (manifest_names(current_manifest[0])
                      if current_manifest else set())
    retired = (live_owned | added) - owned
    # Read and validate everything before the first restoration write. Never use extractall.
    for name in files.keys() | retired:
        read_file(PROJECT, name)
    created = []
    for name in sorted(retired):
        write_file(name, None, created)
    for name, saved in files.items():
        write_file(name, saved, created)
    say('Restored backup: ' + backup_id)


def disk_check(owned, plan):
    backup_directory()
    snapshot = {**owned, **plan['caches'], **state_files()}
    backup_safe(snapshot)
    # An uncompressed backup estimate, replacement bytes and headroom for archive/filesystem metadata.
    required = (sum(len(v[0]) for v in snapshot.values() if v is not None)
                + sum(len(v[0]) for v in plan['desired'].values()) + 1024 * 1024)
    free = shutil.disk_usage(PROJECT).free
    if free < required:
        die('update refused: insufficient free disk space for backup and apply')
    return free, required


def recipe_parts(ini) -> dict:
    """Names and hashes only: identify changed install lines without saving or displaying their contents."""
    def digest(text):
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def install(name):  # the line with its pin, as engine.recipe takes it; unpinned the same digest as before 0.2.5
        line, pin = core.get(ini, f"runner.{name}", "install"), core.get(ini, f"runner.{name}", "version")
        return line + "\0" + pin if pin else line

    runners, _ = engine.image_runners(ini)
    installs = {name: digest(install(name)) for name in sorted(runners)}
    tools = {"base image": digest(engine.image(ini)), "image user": digest(engine.user(ini)),
             "environment setup": digest(core.get(ini, "environment", "setup"))}
    for name in engine.image_tools(ini, runners):
        tools["command " + name] = digest(name)
    for name in sorted({c for decl in core.active_bots() for c in core.words(decl.get("connectors", ""))}):
        try:
            tools["connector " + name] = digest(engine.connector(name).get("install", ""))
        except SystemExit:
            continue  # Match recipe(): only the bot listing a broken connector is stopped.
    provision = core.team_dir() / "provision.sh"
    lines = provision.read_text(encoding="utf-8").splitlines() if provision.is_file() else []
    for index, line in enumerate(line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")):
        tools[f"provision line {index + 1}"] = digest(line)
    return {"runners": installs, "tools": tools}


def image_state(ini) -> dict:
    """Read the installed image's recipe labels; an absent image needs an initial build."""
    result = engine.sh(ini, ["image", "inspect", "-f", "{{json .Config.Labels}}", engine.image_tag(ini)], check=False)
    if result.returncode:
        return {}
    try:
        data = json.loads(result.stdout)
        parts = json.loads(data.get("wouf.recipe-parts", "{}"))
        if not isinstance(parts, dict) or any(not isinstance(parts.get(k, {}), dict) for k in ("runners", "tools")):
            parts = {}
        return {"digest": data.get("wouf.recipe"), "parts": parts}
    except (ValueError, AttributeError, TypeError):
        die("cannot check the installed team image; refresh refused", 1)


def refresh_tasks(ini) -> bool:
    """Check engine tasks and local supervisors, including runs still staging their container."""
    result = engine.sh(ini, ["ps", "--filter", f"label=wouf.team={core.base(ini)}", "--filter", "label=wouf.task",
                             "--format", "{{.ID}}"], check=False)
    if result.returncode:
        die("cannot check running bot tasks; refresh refused", 1)
    if result.stdout.strip():
        return True
    for path in core.env_dir().glob("*/tasks/*/run.lock"):
        if core.alive(core.read_json(path).get("pid")):
            return True
    for path in core.env_dir().glob("*/tasks/*/result.json"):
        result = core.read_json(path)
        if result.get("state") == "running" and core.alive(result.get("pid")):
            return True
    return False


def refresh_image(ini, text: str, parts: dict, idle) -> bool:
    """Build under a temporary tag, then publish it only after a successful build and idle check."""
    at, tag = engine.where(ini), engine.image_tag(ini)
    candidate = tag + "-refresh-" + uuid.uuid4().hex[:12]
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    try:
        result = engine.sh(at, ["build", "-q", "-t", candidate, "--label", f"wouf.recipe={digest}",
                               "--label", "wouf.recipe-parts=" + json.dumps(parts), *engine.labels(ini), "-"],
                           check=False, input_text=text)
        if result.returncode:
            return False
        idle()  # A task may have started while the build was running; never stop it.
        if engine.sh(at, ["image", "tag", candidate, tag], check=False).returncode:
            return False
        try:
            engine.stamp_note(at, image=tag, digest=digest)
        except OSError:
            # The stamp is a cache; promotion already succeeded and must be reported as such.
            say("team: image refreshed, but its engine stamp could not be saved", err=True)
        return True
    finally:
        try:
            engine.sh(at, ["image", "rm", candidate], check=False)
        except OSError:
            say("team: temporary image tag could not be cleaned up", err=True)


def wait_bot_tasks(ini, wait):
    announced = False
    while refresh_tasks(ini):
        if not wait:
            die('bot task running; refresh refused. Use team update --bots --wait to wait for it.', 1)
        if not announced:
            say('Waiting for running bot tasks to finish; no task will be stopped.')
            sys.stdout.flush()
            announced = True
        time.sleep(1)


def show_bot_plan(current, parts, bots):
    say('Rebuild planned for the team image.')
    previous = current.get('parts', {})
    for section in ('runners', 'tools'):
        old, new = previous.get(section, {}), parts[section]
        if not previous:
            say('  Previous install/tool details unavailable; checking all current inputs.'
                if section == 'runners' else '  Tool inputs:')
        for name in sorted(old.keys() | new.keys()):
            if previous and old.get(name) == new.get(name):
                continue
            change = ('changed' if name in old and name in new else
                      'removed' if name not in new else 'added' if previous else 'needs checking')
            label = 'runner.' + name + ' install' if section == 'runners' else name
            say('  ' + visible(label) + ': ' + change)
    say('  Remaining image recipe/dependencies: changed or not recorded.'
        if previous == parts else '  Image recipe/dependencies will be rebuilt together.')
    say('Affected bots: ' + (', '.join(decl['id'] for decl in bots) or 'none'))


def check_bot_logins(ini, bots, wait):
    failed = False
    for decl in bots:
        wait_bot_tasks(ini, wait)
        member = decl['id']
        runner = decl.get('runner') or 'auto'
        if runner == 'auto':
            runner = core.get(ini, 'team', 'runner', 'auto')
        if runner not in engine.runner_names(ini):
            say(member + ': runner unknown; login not checked')
            failed = True
            continue
        # A -v mount would silently create an absent volume. Never let a check do that.
        if engine.sh(ini, ['volume', 'inspect', engine.volume(ini, member)], check=False).returncode:
            say(member + ': storage missing; login not checked and storage not created')
            failed = True
            continue
        status = engine.login_check(ini, member, runner, read_only=True)
        say(member + (': login OK' if status is True else ': login needs attention; no logout performed'
                      if status is False else ': login_check not configured'))
        failed = failed or status is False
    return 1 if failed else 0


def refresh_bots(opts):
    ini = core.config()
    if engine.mode(ini) == 'host':
        say('Host mode: no team image to refresh; team doctor reports missing host tools.')
        return 0
    if engine.mode(ini) != 'container':
        die('bot image refresh requires container mode; use team image for the bwrap prefix')
    idle = lambda: wait_bot_tasks(ini, opts.wait)
    idle()
    text, parts = engine.recipe(ini), recipe_parts(ini)
    current = image_state(ini)
    digest = hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]
    say('Bot storages, logins and keys stay; the secret store is not read.')
    if current.get('digest') == digest:
        say('Team image recipe unchanged; nothing to do.')
        return 0
    bots = core.active_bots()
    show_bot_plan(current, parts, bots)
    if not opts.yes:
        say('Plan only; nothing written. Run team update --bots --yes to rebuild and check each active login.')
        return 0
    idle()
    say('Building the new team image; the previous image stays in use until the build succeeds.')
    try:
        rebuilt = refresh_image(ini, text, parts, idle)
    except (OSError, SystemExit, KeyboardInterrupt):
        say('Refresh did not complete; the previous image stays in use.', err=True)
        raise
    if not rebuilt:
        say('Rebuild failed; the previous image stays in use. Storages, logins and keys stay.', err=True)
        return 1
    say('Team image refreshed. Checking active bot logins (read-only; no logout).')
    return check_bot_logins(ini, bots, opts.wait)


def bot_update_option(opts):
    if opts.bots:
        if any((opts.source, opts.ref, opts.to, opts.unsigned, opts.force, opts.rollback is not None,
                opts.list_backups)):
            die('--bots cannot be combined with pack source, force or backup options')
        return refresh_bots(opts)
    if opts.wait:
        die('--wait requires --bots')
    return None


def unsigned_files(opts, owned, tmp):
    """(files, source line, plan notes) of a git source; the installed release signers stay as they are."""
    repo = tmp / 'repo'
    git(PROJECT, 'clone', '--quiet', '--no-hardlinks', '--', opts.source or DEFAULT_SOURCE, str(repo))
    if opts.ref:
        revision = git(repo, 'rev-parse', '--verify', '--end-of-options', opts.ref + '^{commit}').strip()
        git(repo, 'checkout', '--quiet', '--detach', revision.decode('ascii'), '--')
    revision = git(repo, 'rev-parse', 'HEAD').decode('ascii').strip()
    incoming, notes = source_files(repo), []
    theirs = incoming.pop(SIGNERS, None)
    if owned.get(SIGNERS) is not None:
        incoming[SIGNERS] = owned[SIGNERS]
    if theirs is not None and theirs != owned.get(SIGNERS):
        notes.append('release signers kept: an unsigned source cannot change them' if os.path.lexists(
            PROJECT / SIGNERS) else 'release signers not added: an unsigned source cannot set them')
    return incoming, f'Source commit: {revision}', notes


def signed_files(opts, owned):
    """(files, source line, plan notes) of a release the installed signers vouch for; refuses any other."""
    try:
        release, signer, fingerprint, tar = checked_release(Path(opts.source) if opts.source else None, opts.to)
        files = unpack(tar, release)
    except Refused as why:
        refuse(str(why))
    incoming, notes = pack_files(sorted(name for name in files if name.startswith('.agents/')), files.get), []
    if version(incoming) != release:
        refuse(f'archive: its .agents/VERSION is not {release}')
    new_signers = incoming.get(SIGNERS, (b'', 0))[0]
    if SIGNERS not in owned and os.path.lexists(PROJECT / SIGNERS):
        notes.append('release signers kept: the installed file is not managed by the pack')
    elif new_signers != (owned.get(SIGNERS) or (b'', 0))[0]:
        notes.append('release signers change: ' + ', '.join(fingerprints(new_signers)))
    return incoming, f'Source: release {release}, signed by {visible(signer)} ({fingerprint})', notes


def source_mode(opts):
    """A release unless --unsigned: --to and a folder of release files are for releases, --ref is for git."""
    if opts.to is not None and not RELEASE_VERSION.fullmatch(opts.to):
        die('--to needs a release number X.Y.Z')
    if opts.unsigned:
        if opts.to:
            die('--to names a signed release; --unsigned takes --from URL|PATH and --ref')
        say('unsigned source: no release signature was checked')
        return
    if opts.ref:
        die('--ref selects a git commit, which is not signed: add --unsigned to take it unchecked')
    if opts.source is not None:
        folder = Path(opts.source)
        if folder.is_symlink() or not folder.is_dir() or not (folder / SUMS).exists():
            die('--from without --unsigned takes a folder of release files (SHA256SUMS, SHA256SUMS.sig, the '
                'archive); for a git repository add --unsigned')


def do_update(args):
    parser = UpdateParser(prog='team update', description='Preview or apply a managed pack update.')
    parser.add_argument('--from', dest='source', metavar='DIR|URL|PATH')
    parser.add_argument('--to', metavar='X.Y.Z')
    parser.add_argument('--unsigned', action='store_true')
    parser.add_argument('--ref', metavar='REF')
    parser.add_argument('--yes', action='store_true')
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--bots', action='store_true')
    parser.add_argument('--wait', action='store_true')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--rollback', nargs='?', const='', metavar='ID')
    group.add_argument('--list-backups', action='store_true')
    opts = parser.parse_args(args)
    bots_result = bot_update_option(opts)
    if bots_result is not None:
        return bots_result
    if opts.rollback is not None or opts.list_backups:
        if any((opts.source, opts.ref, opts.to, opts.unsigned, opts.yes, opts.force)):
            die('backup commands cannot be combined with update options')
        ids = backup_ids()
        if opts.list_backups:
            say('Backups (oldest first):')
            for backup_id in ids:
                say('  ' + backup_id)
            if not ids:
                say('  none')
            return 0
        if not ids:
            die('no update backups available')
        restore_backup(opts.rollback or ids[-1])
        return 0
    source_mode(opts)
    saved_manifest, owned = manifest()
    dirty_check(owned, opts.force)
    try:
        with tempfile.TemporaryDirectory(prefix='wouf-update-', dir=temporary_root()) as tmp:
            incoming, source, notes = (unsigned_files(opts, owned, Path(tmp)) if opts.unsigned
                                       else signed_files(opts, owned))
            backup_safe(incoming)
            current, target = version(owned), version(incoming)
            path, steps = upgrade_path(current, target, incoming, opts)
            plan = plan_update(owned, incoming)
            if VERSION not in plan['desired']:
                die('target VERSION collides with a user file; ownership must be resolved first')
            if any(name not in plan['desired'] for name, _ in steps):
                die('upgrade script collides with a user-owned file; resolve ownership first')
            plan['path'], plan['steps'], plan['notes'] = path, steps, notes
            plan['steps_plan'] = run_steps(steps, plan['desired'])[0]
            plan['free'], plan['required'] = disk_check(owned, plan)
            plan['image_changed'] = any(name.startswith(('.agents/connectors/', '.agents/bots/'))
                                        or name == '.agents/bin/teamlib/engine.py'
                                        for name in [*plan['added'], *plan['changed'], *plan['retired']])
            show_plan(owned, plan, source)
            if not opts.yes:
                say('Plan only; nothing written. Run with --yes to apply.')
                return 0
            recipe_before = image_recipe()
            apply_plan(saved_manifest, owned, plan)
            recipe_after = image_recipe()
            result = doctor(plan)
            if ((recipe_before is not None and recipe_after is not None and recipe_before != recipe_after)
                    or ((recipe_before is None or recipe_after is None) and plan['image_changed'])):
                say('Team image recipe changed or needs checking; run team update --bots to preview a safe '
                    'bot refresh, or run team image.')
            return result
    except (OSError, UnicodeError):
        die('update failed: could not read, copy or check the pack; temporary clone cleaned up', 1)


def version_command(command, commands):
    value = (Path(__file__).resolve().parents[2] / 'VERSION').read_text(encoding='utf-8').strip()
    say(value if command == '--version' else 'Pack version: ' + value)
    return 0 if command == '--version' else commands['doctor']([])


COMMANDS = {'update': do_update}
