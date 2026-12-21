"""Verify change receipts offline against trusted keys and local Git objects.

A record names the reviewed commit H and the landed commit L and signs their tree (change.tree). Three states of a
clone (REL022 T-J):
- L and H are here: every check runs on both, as before.
- L is here, H is not (a squash; case A): tree, parent == base and the file count are checked on L.
- L is not here (a rebuilt history; case B): one candidate, the named commit (the target when it is a commit, else
  --commit; the two must not differ), else HEAD, never a search. Its tree,
  computed here from `git ls-tree` rows (tree_id), must be change.tree, as it is or without a flat top-level store
  folder. That proves equal content only, and the clone may supply its own signers file, so it ends 0 only when
  --key names the key that signed. It ends 0 only for a commit the caller named by id, too: HEAD is the clone's
  choice, and a target the caller meant as a commit may be read as a file the clone carries, so a match on HEAD
  stays partial. Where a file lies is never asked: no rule of place holds against a clone built to deceive.
Where L is here, a named commit other than L is refused even with an equal tree.

A record is stored in one of two forms, and intoto.read alone decides which (REL022 T-L): the file of 0.2.1 around a
v1 body, or a DSSE envelope around a v2 body. Every path that finds bytes (a file, a note, the store, pr:N) hands them
to that reader, and intoto.team_key finds the key that signed as the team: for an envelope the one entry that
verifies, never an entry by its place or keyid. --key is compared with that key, after it verified.

A person's countersignature (REL022 T-N) is a further entry of a DSSE envelope. With --human-signers, the file of
whoever verifies, every entry but the team's must verify as one (intoto.human_key, per name of that file), and each
key is printed by the fingerprint ssh-keygen reports for it. Without the option, one note line says that such an
entry is there, and nothing about who made it. The team's key is never a person's, and --key never names one.

With --egress-policy, the file of whoever verifies lists the network destinations they approved (host NAME:PORT
lines, private allowed). The record must then show at least one bot run, every run in a sandbox, with no network or
behind the proxy with a complete log, every public destination on that list, and a gate without network (outside).
It is a check of the signed record alone, and the record is the team's own: it finds a team set up otherwise than
you approved, it does not prove what left the computer. Where a destination processes what it gets, the lead's own
session, what was sent to a listed host and under which account are not in it."""
from __future__ import annotations

import argparse
import configparser
import hashlib
import importlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from teamlib.core import put, say, team_dir, visible

def leaf(name):
    return importlib.import_module(f"teamlib.{name}")

receipt = leaf("receipt")
intoto = leaf("intoto")

USAGE = """  team attest verify TARGET [--repo PATH] [--commit SHA] [--signers FILE] [--revoked FILE] [--brief FILE]
                     [--key SHA256:...] [--human-signers FILE [--human-revoked FILE]] [--egress-policy FILE]
                                      verify an attestation offline; compare the printed key fingerprint out of band"""
LIMITS = "An attestation records what the team signed; it does not prove correctness, honest review, repository membership, or an uncompromised signer. Compare the key fingerprint out of band. Token, gate and egress records depend on the team and sandbox; private hosts may relay. Signer clocks and CLI vendor mappings are not independently verified."

STORE = 'receipts'
STORED = re.compile(rb'[0-9a-f]{40}\.json|allowed_signers')
ROW = re.compile(rb'([0-7]{6}) ([a-z]+) ([0-9a-f]{40})\t([^\0]+)')
KEY = re.compile(r'SHA256:[A-Za-z0-9+/]{43}')
HEXNAME = re.compile(r'[0-9a-fA-F]{4,40}')  # git reads ids from four characters, and the clone sets how short it prints them
OPTION = re.compile(r'([A-Za-z-]+)(?:="([^"]*)")?(?:,(?=.)|$)')  # one option of a signers line, as ssh-keygen writes them
PERSON = re.compile(r'[A-Za-z0-9][A-Za-z0-9._@+-]{0,99}')  # one name of --human-signers, no pattern (as countersign's --signer)
MAX_PEOPLE = 64 * 1024  # --human-signers, read whole
MAX_NAMES = 64  # its names: each entry is tried under each
MAX_POLICY = 64 * 1024  # --egress-policy, read whole
LABEL = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
DESTINATION = re.compile(rf'(?=.{{1,253}}:)({LABEL}(?:\.{LABEL})*):([1-9][0-9]{{0,4}})', re.ASCII)  # a host line's NAME:PORT
BOXED = ('container', 'bwrap')
OUTSIDE_REPO = 'the repository folder (--repo, else the current folder)'

def git(repo, *args):
    env = {**os.environ, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
           'GIT_TERMINAL_PROMPT': '0', 'GIT_NO_REPLACE_OBJECTS': '1',
           # A missing object is missing: no promisor remote of the clone is asked (its config may name a command).
           # GIT_ALLOW_PROTOCOL empty allows no transport, whatever protocol.<name>.allow the clone sets.
           'GIT_NO_LAZY_FETCH': '1', 'GIT_ALLOW_PROTOCOL': '', 'GIT_CONFIG_COUNT': '1',
           'GIT_CONFIG_KEY_0': 'protocol.allow', 'GIT_CONFIG_VALUE_0': 'never'}
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES',
                'GIT_COMMON_DIR', 'GIT_CONFIG_PARAMETERS', 'GIT_NAMESPACE', 'GIT_CEILING_DIRECTORIES'):
        env.pop(key, None)
    try:
        return subprocess.run(['git', '-C', str(repo), *args], env=env, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None

def kind_of(repo, oid):
    """The type of an object of this clone (commit, tree, blob, tag); '' when it is not here."""
    result = git(repo, 'cat-file', '-t', oid)
    return result.stdout.decode('ascii', 'replace').strip() if result and result.returncode == 0 else ''

def objects(repo, prefix):
    """The ids of the objects whose id begins with a hex prefix."""
    result = git(repo, 'rev-parse', '--disambiguate=' + prefix)
    return result.stdout.decode('ascii', 'replace').split() if result and result.returncode == 0 else []

def resolve(repo, name):
    """The commit whose id begins with the hex typed, when exactly one commit does (other objects with that prefix
    do not count, as for git). Never a ref: git looks for a ref of a short name before an object, and the clone
    names its refs. An annotated tag's id is no commit."""
    if not HEXNAME.fullmatch(name):
        return None
    found = [oid for oid in objects(repo, name.lower()) if receipt.SHA.fullmatch(oid) and kind_of(repo, oid) == 'commit']
    return found[0] if len(found) == 1 else None

def head(repo):
    result = git(repo, 'rev-parse', '--verify', 'HEAD^{commit}')
    value = result.stdout.decode('ascii', 'replace').strip() if result and result.returncode == 0 else ''
    return value if receipt.SHA.fullmatch(value) else None

def rows(repo, name):
    """The entries of one tree as `git ls-tree --full-tree -z` prints them: (mode, kind, id, name) in bytes; None when unreadable."""
    result = git(repo, 'ls-tree', '--full-tree', '-z', name)
    if not result or result.returncode != 0:
        return None
    found = [ROW.fullmatch(row) for row in result.stdout.split(b'\0')[:-1]]
    return [row.groups() for row in found] if all(found) else None

def flat(repo, tree):
    """Whether a tree holds only what the store folder holds: plain files named <40 hex>.json or allowed_signers."""
    found = rows(repo, tree) if kind_of(repo, tree) == 'tree' else None
    return found is not None and all(mode == b'100644' and kind == b'blob' and STORED.fullmatch(name)
                                     for mode, kind, _, name in found)

def tree_id(repo, commit, without=None):
    """The SHA-1 tree id of a commit, hashed here from its top-level rows; no object is written. With `without`, the
    top-level folder of that name is left out, and the answer is None unless that folder is flat."""
    found = rows(repo, commit + '^{tree}')
    if found is None:
        return None
    data = b''
    for mode, kind, oid, name in found:
        if without is not None and name == without.encode():
            if kind != b'tree' or not flat(repo, oid.decode()):
                return None
            continue
        data += mode.lstrip(b'0') + b' ' + name + b'\0' + bytes.fromhex(oid.decode())
    return hashlib.sha1(b'tree %d\0' % len(data) + data).hexdigest()

def in_use(revoked):
    """Whether a --revoked name is a revocation file in use: something is there, a dangling link too. A name that is
    not there is passed over, as in 0.2.1. A name the system cannot look up raises OSError, on every Python: pathlib
    answers False for it from 3.14 on, so the name is looked up here."""
    try:
        os.lstat(revoked)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return False
    return True

def signature(kept, signers, revoked):
    """The fingerprint of the key that signed the record as its team (intoto.team_key), else None. ssh-keygen is the
    one on PATH: verify reads no team config. An empty --revoked names no file and is passed over, as in 0.2.1; a
    name the system cannot look up refuses the signature (in_use)."""
    try:
        if revoked:
            in_use(revoked)
        return intoto.team_key(kept, signers, revoked or None, shutil.which('ssh-keygen'))
    except (OSError, UnicodeError, receipt.Refused):
        return None

def allows_v1(line):
    """Whether a signers line allows the namespace of a 0.2.1 attestation by its name: the one word between its
    principals and the key type is read strictly as options, and its one namespaces option lists that name. A
    pattern is not expanded, and a line without options allows every namespace and needs no hint."""
    words = line.split()
    if len(words) < 4 or words[2] != receipt.KEY_TYPE:
        return False
    values, at = [], 0
    while at < len(words[1]):
        item = OPTION.match(words[1], at)
        if item is None:
            return False
        if item.group(1).lower() == 'namespaces':
            values.append(item.group(2) or '')
        at = item.end()
    return len(values) == 1 and receipt.NAMESPACE in values[0].split(',')

def v1_lines_lack_v2(kept, signers):
    """intoto.namespace_missing, asked of the lines of the signers file that already allow the namespace of 0.2.1
    (allows_v1) and of no other line."""
    lines = [line for line in Path(signers).read_text(encoding='utf-8').split('\n') if allows_v1(line)]
    with tempfile.TemporaryDirectory() as folder:
        put(Path(folder) / 'signers', ''.join(line + '\n' for line in lines))
        return bool(lines) and intoto.namespace_missing(kept, Path(folder) / 'signers', shutil.which('ssh-keygen'))

def namespace_hint(kept, signers, revoked):
    """The one line for a DSSE record whose signature was refused although exactly one entry is a good signature by
    a key the signers file lists for the team: that line does not allow the namespace (DECISIONS 24). Only a line
    that already allows the namespace of 0.2.1 counts (v1_lines_lack_v2; DECISIONS 25): a line restricted on purpose to
    another namespace, a peer's or a person's, is never told to let its key sign as the team. Empty where that is
    not shown, and where a revocation file is in use, since a revoked key is not told apart here; a --revoked name
    the system cannot look up is in use. It explains the refusal that follows and changes nothing of it."""
    try:
        if revoked and in_use(revoked):
            return ''
        missing = v1_lines_lack_v2(kept, signers)
    except (OSError, UnicodeError, receipt.Refused):
        return ''
    if not missing:
        return ''
    return ('note signature: a key the signers file lists for ' + visible(kept.body['team']) + ' signed this, but its '
            'line does not allow the namespace ' + receipt.NAMESPACE_V2 + ': add it to the namespaces of that line, as in '
            'namespaces="' + receipt.NAMESPACE + ',' + receipt.NAMESPACE_V2 + '"')

def read_receipt(path):
    with open(path, 'rb') as stream:
        return stream.read(intoto.MAX_ENVELOPE + 1)

def file_target(target):
    """The bytes of an attestation file, else an exit code. A name of 4 to 40 hex characters is an id and never a
    path: where it named no commit it names nothing, and a file the clone carries under that name is not read
    (`./name` reaches such a file)."""
    if HEXNAME.fullmatch(target):
        say('FAIL subject: commit binding\nrefused: subject: commit binding')
        return 1
    try:
        return read_receipt(target)
    except OSError:
        say('refused: setup: unreadable target')
        return 2

def requested_commit(repo, given):
    """The commit --commit names: None when the option was not given, '' when it was given and is wrong. An empty
    value is given, and wrong; so is a second --commit, since every name counts and one of two would be passed over."""
    if given is None:
        return None
    if len(given) != 1:
        return ''
    return resolve(repo, given[0]) or (given[0] if receipt.SHA.fullmatch(given[0]) else '')

def setup(state):
    parser = argparse.ArgumentParser(prog='team attest verify', description=LIMITS)
    parser.add_argument('target')
    for name in ('repo', 'signers', 'revoked', 'brief', 'key'):
        parser.add_argument('--' + name)
    for name in ('commit', 'human-signers', 'human-revoked', 'egress-policy'):  # each counted: a second one is never passed over
        parser.add_argument('--' + name, action='append')
    try:
        opt = parser.parse_args(state['args'])
    except SystemExit as exc:
        return int(exc.code)
    repo = Path(opt.repo or os.getcwd())
    signers = Path(opt.signers) if opt.signers else team_dir() / 'receipts' / 'allowed_signers'
    if not opt.signers and not signers.is_file():
        signers = repo / 'receipts' / 'allowed_signers'
    if not shutil.which('ssh-keygen') or not shutil.which('git') or not signers.is_file():
        say('refused: setup: git, ssh-keygen and a signers file are required')
        return 2
    requested = requested_commit(repo, opt.commit)
    if requested == '':
        say('refused: setup: invalid commit')
        return 2
    if opt.key is not None and not KEY.fullmatch(opt.key):  # an empty value is given, and wrong
        say('refused: setup: invalid key fingerprint')
        return 2
    state['opt'] = opt
    state['repo'] = repo
    state['signers'] = signers
    state['requested'] = requested

def own_path(name):
    """A path the caller gave, with ~ expanded once: the tripwire and every read take this one text, so no step
    reads another file than the one that was checked. A name that still begins with ~ (no such user) is the relative
    path it spells, and is written as that, so that nothing expands it later."""
    path = os.path.expanduser(name)
    return os.path.join(os.curdir, path) if path.startswith('~') else path

def inside(path, repo):
    """Why a --human-signers file lies where a bot or a steered lead writes, or None: in the project or the team
    folder (teamlib.signer.under: the path as written and where it resolves), or in the folder read as the
    repository. A tripwire against a mistake and never a condition for exit 0 (DECISIONS 18): git is asked nothing,
    no team config is read, and a file anywhere else passes, whoever wrote it."""
    signer = leaf('signer')
    why = signer.under(path, configparser.ConfigParser())
    roots = (Path(os.path.abspath(repo)), Path(repo).resolve())
    if not why and any(place == root or root in place.parents for place in signer.places(path) for root in roots):
        why = OUTSIDE_REPO
    return why

def names_of(text):
    """The plain names a signers file lists, each once, in its order: the first word of a line, split at commas. A
    pattern or a negation is no name. They only say what to try: which line trusts which key for a name is decided
    by intoto.human_key, with ssh-keygen."""
    found = []
    for line in text.split('\n'):
        words = line.split()
        for name in words[0].split(',') if words and not words[0].startswith('#') else []:
            if PERSON.fullmatch(name) and name not in found:
                found.append(name)
    return found

def people_file(path, repo):
    """The names of --human-signers, else the reason it is refused: a plain file outside the project, the team
    folder and the repository folder, at most MAX_PEOPLE bytes of UTF-8 with at most MAX_NAMES names."""
    try:
        why = inside(path, repo)
        if why:
            return '--human-signers must be outside ' + why + ': bring the signers file you keep yourself'
        if not Path(path).is_file():
            raise OSError
        with open(path, 'rb') as stream:
            data = stream.read(MAX_PEOPLE + 1)
        names = names_of(data.decode('utf-8'))
    except (OSError, RuntimeError, ValueError):  # a name the system cannot look up, a link loop, no UTF-8
        return '--human-signers names no file that can be read'
    if len(data) > MAX_PEOPLE:
        return f'--human-signers is over {MAX_PEOPLE // 1024} KiB'
    return f'--human-signers lists over {MAX_NAMES} names' if len(names) > MAX_NAMES else names

def revoked_file(given):
    """(path, problem) of --human-revoked: a revocation file that is given and is no file is a setup fault and is
    never passed over (an empty value too), unlike --revoked, which keeps the behaviour of 0.2.1."""
    path = own_path(given[0]) if given else None
    try:
        missing = path is not None and not Path(path).is_file()
    except (OSError, ValueError):  # a name the system cannot look up
        missing = True
    return path, '--human-revoked names no file that can be read' if missing else None

def people(state):
    """--human-signers FILE [--human-revoked FILE]: the signers file of whoever verifies, and their revocation
    file. Each is given once, and its path is expanded once (own_path)."""
    opt = state['opt']
    state['people'] = state['human_revoked'] = None
    problem = None
    if opt.human_signers is None:
        problem = '--human-revoked needs --human-signers' if opt.human_revoked is not None else None
    elif len(opt.human_signers) != 1 or len(opt.human_revoked or ['']) != 1:
        problem = '--human-signers and --human-revoked are each given once'
    else:
        path = own_path(opt.human_signers[0])
        found = people_file(path, state['repo'])
        if isinstance(found, str):
            problem = found
        else:
            state['people'] = (path, found)
            state['human_revoked'], problem = revoked_file(opt.human_revoked)
    if problem:
        say('refused: setup: ' + problem)
        return 2

def policy_of(text):
    """(hosts, private) of a policy file, or the number of its first line that is not understood. A line is
    `host NAME:PORT` (a lower-case host name, no address, no pattern; the port is part of the entry),
    `private allowed`, empty, or a comment that begins with #. Nothing else: a file that is read otherwise than its
    owner meant must stop, not pass. No line names a model: the record holds the name the team's config gave a
    model, not what the destination served."""
    hosts, private = set(), False
    for number, line in enumerate(text.split('\n'), 1):
        words = line.split()
        if not words or words[0].startswith('#'):
            continue
        found = DESTINATION.fullmatch(words[1]) if len(words) == 2 and words[0] == 'host' else None
        if found and int(found.group(2)) <= 65535 and not found.group(1).rsplit('.', 1)[-1].isdigit():
            hosts.add(words[1])
        elif words == ['private', 'allowed']:
            private = True
        else:
            return number
    return hosts, private

def policy_file(path, repo):
    """The policy of --egress-policy, else the reason it is refused: a plain file outside the repository folder
    (named first, as the one-file verifier names it, so both end alike), the project and the team folder (inside:
    the same tripwire as --human-signers), at most MAX_POLICY bytes of UTF-8, every line understood."""
    try:
        signer = leaf('signer')
        roots = (Path(os.path.abspath(repo)), Path(repo).resolve())
        why = OUTSIDE_REPO if any(place == root or root in place.parents for place in signer.places(path)
                                  for root in roots) else inside(path, repo)
        if why:
            return '--egress-policy must be outside ' + why + ': bring the policy file you keep yourself'
        if not Path(path).is_file():
            raise OSError
        with open(path, 'rb') as stream:
            data = stream.read(MAX_POLICY + 1)
        if len(data) > MAX_POLICY:
            return f'--egress-policy is over {MAX_POLICY // 1024} KiB'
        found = policy_of(data.decode('utf-8'))
    except (OSError, RuntimeError, ValueError):  # a name the system cannot look up, a link loop, no UTF-8
        return '--egress-policy names no file that can be read'
    return f'--egress-policy line {found} is not understood' if isinstance(found, int) else found

def policy(state):
    """--egress-policy FILE: the destinations whoever verifies approved, read before anything is verified, so that
    a file that cannot be used ends 2 whatever the attestation holds."""
    given = state['opt'].egress_policy
    state['policy'] = None
    if given is None:
        return None
    found = policy_file(own_path(given[0]), state['repo']) if len(given) == 1 else '--egress-policy is given once'
    if isinstance(found, str):
        say('refused: setup: ' + found)
        return 2
    state['policy'] = found

def find_subject(state):
    opt = state['opt']
    repo = state['repo']
    requested = state['requested']
    subject = resolve(repo, opt.target)
    state['named'] = subject or requested
    data = None
    if subject:
        note = git(repo, 'notes', '--ref=wouf-receipts', 'show', subject)
        if note and note.returncode == 0:
            data = note.stdout
        else:
            path = team_dir() / 'receipts' / (subject + '.json')
            if path.is_file():
                try:
                    data = read_receipt(path)
                except OSError:
                    pass
        if data is None:
            say('refused: subject: no attestation')
            return 1
    elif re.fullmatch(r'pr:[1-9][0-9]*', opt.target):
        for path in sorted((team_dir() / 'receipts').glob('*.json')):
            try:
                candidate = read_receipt(path)
                change = intoto.read(candidate).body['change']
                if change['pr'] == int(opt.target[3:]):
                    data = candidate
                    subject = change['landed']
                    break
            except (OSError, receipt.Refused):
                continue
        if data is None:
            say('refused: subject: no attestation')
            return 1
    else:
        data = file_target(opt.target)
        if isinstance(data, int):
            return data
        subject = requested
    state['subject'] = subject
    state['data'] = data

def form(state):
    data = state['data']
    try:
        kept = intoto.read(data)
    except receipt.Refused as exc:
        why = str(exc)
        name = 'secrets' if 'looks like it contains a secret' in why else 'form'
        say('FAIL ' + name + ': invalid attestation')
        say('refused: ' + name + ': invalid attestation')
        return 1
    say('ok form: canonical attestation')
    say('ok secrets: none found')
    state['body'] = kept.body
    state['kept'] = kept

def verify_signature(state):
    kept = state['kept']
    signers = state['signers']
    opt = state['opt']
    fingerprint = signature(kept, signers, opt.revoked)
    if not fingerprint:
        hint = namespace_hint(kept, signers, opt.revoked)
        say((hint + '\n' if hint else '') + 'FAIL signature: untrusted or invalid signature\nrefused: signature: invalid')
        return 1
    say('ok signature: ' + fingerprint)
    if opt.key and opt.key != fingerprint:
        say('FAIL signature: key pin\nrefused: signature: key pin')
        return 1
    state['fingerprint'] = fingerprint

def human_entry(kept, binary):
    """Whether an entry is an SSH signature over the signed bytes under the namespace of a person's
    countersignature, by whatever key (ssh-keygen -Y check-novalidate): no signers file is read, so this says that
    such an entry is there and nothing about who made it."""
    for entry in kept.signatures:
        armor = intoto.armor_of(entry)
        if type(armor) is str and receipt.SIG.match(armor):
            done = receipt.keygen_checks([binary, '-Y', 'check-novalidate', '-n', intoto.NAMESPACE_HUMAN],
                                         {'-s': armor}, kept.signed)
            if done is not None and done.returncode == 0:
                return True
    return False

def countersigners(kept, names, signers, revoked, binary):
    """(fingerprint -> names, entries left over) of a stored attestation: each entry is tried as a countersignature
    under each name of the verifier's file (intoto.human_key: the human namespace, a plain Ed25519 line, the body's
    time, not revoked). An entry is one because it verified, never by its place or keyid, and the fingerprint is the
    one ssh-keygen reports for the key that verified. One key in two entries, or under two names, is one key."""
    found, left = {}, 0
    for entry in kept.signatures:
        keys = {name: intoto.human_key(kept, intoto.armor_of(entry), name, signers, revoked, binary) for name in names}
        if not any(keys.values()):
            left += 1
        for name, key in keys.items():
            if key:
                found.setdefault(key, set()).add(name)
    return found, left

def human_note(kept):
    """Without --human-signers nothing is checked: one note line where an entry beside the team's is a signature
    under the human namespace. It is no line of the check list, the result is not partial for it, and where the
    question cannot be asked nothing is said."""
    try:
        present = len(kept.signatures) > 1 and human_entry(kept, shutil.which('ssh-keygen'))
    except (OSError, UnicodeError, receipt.Refused):
        present = False
    if present:
        say('note: countersignature present, no human signers given')

def countersignature(state):
    """After the team's signature verified. With --human-signers the caller asked for a person's countersignature,
    so exit 0 needs one: every entry but the team's one must verify as a countersignature by a key of that file, at
    least one must be there, and the key that signed as the team is never a person's. A check that cannot be made
    is a failed one."""
    kept = state['kept']
    if state['people'] is None:
        return human_note(kept)
    (signers, names), revoked = state['people'], state['human_revoked']
    try:
        found, left = countersigners(kept, names, signers, revoked, shutil.which('ssh-keygen'))
    except (OSError, UnicodeError, receipt.Refused):
        found, left = {}, len(kept.signatures)
    if left > (kept.form == intoto.DSSE):  # the one entry left over is the team's, which verified before
        return fail(state, 'countersignature', 'untrusted, revoked or invalid countersignature')
    if state['fingerprint'] in found:
        return fail(state, 'countersignature', "the team's own key")
    if not found:
        return fail(state, 'countersignature', 'none present')
    for key in sorted(found):
        check(state, 'countersignature', True, f"key {key}, listed as {', '.join(sorted(found[key]))} in your signers file")
    state['humans'] = len(found)

def fail(state, name, detail):
    check(state, name, False, detail)
    return 1

def check(state, name, result, detail):
    if result is None:
        state['skipped'].append(name)
        say('skip ' + name + ': ' + detail)
    elif result:
        say('ok ' + name + ': ' + detail)
    else:
        say('FAIL ' + name + ': ' + detail)
        say('refused: ' + name + ': ' + detail)
    return result is not False

def obj(repo, sha):
    kind = git(repo, 'cat-file', '-t', sha)
    if not kind or kind.returncode != 0:
        return None
    if kind.stdout.strip() != b'commit':
        return ''
    result = git(repo, 'cat-file', '-p', sha)
    return result.stdout.decode('utf-8', 'replace') if result and result.returncode == 0 else None

def headers(text, name):
    return [line[len(name)+1:] for line in text.split('\n\n', 1)[0].splitlines() if line.startswith(name + ' ')]

def tree_binding(state):
    """Case B, L is not in this clone: the named commit, else HEAD, is the one candidate. A named id that is no commit
    of this clone cannot be compared and is not L, and a commit target with another --commit names two: both are
    refused. A named commit with another tree is refused; HEAD with another tree leaves the subject unchecked. A match
    is kept as (commit, note) and binds content only."""
    repo, named = state['repo'], state['named']
    if named and (not obj(repo, named) or state['requested'] not in (None, named)):
        check(state, 'subject', False, 'commit binding')
        return 1
    commit = named or head(repo)
    tree = state['body']['change']['tree']
    note = None
    if commit and tree_id(repo, commit) == tree:
        note = ''
    elif commit and tree_id(repo, commit, STORE) == tree:
        note = f' ({STORE}/ left out)'
    if note is None:
        return None if check(state, 'subject', False if named else None, 'tree binding') else 1
    say('ok subject: tree binding' + note)
    state['tree'] = (commit, note)

def bound(state):
    """Whether the names given are the landed commit: None when none was given. Every name counts, so a --commit
    beside a commit or pr:N target must name the same commit; none is passed over."""
    names = {name for name in (state['subject'], state['requested']) if name}
    return names == {state['body']['change']['landed']} if names else None

def subject_binding(state):
    body = state['body']
    change = body['change']
    state['landed'] = obj(state['repo'], change['landed'])
    state['reviewed'] = obj(state['repo'], change['reviewed'])
    if state['landed'] is None and state['named'] != change['landed']:
        return tree_binding(state)
    if not check(state, 'subject', bound(state), 'commit binding'):
        return 1

def landed_check(state):
    repo = state['repo']
    body = state['body']
    change = body['change']
    landed = state['landed']
    if state.get('tree'):
        say('skip landed: L not in this clone; history, parent and base not checked')
        return None
    if landed is None:
        good = None
    else:
        parents = headers(landed, 'parent')
        good = headers(landed, 'tree') == [change['tree']] and len(parents) == 1 and (change['merge'] == 'fast-forward' and change['landed'] == change['reviewed'] or change['merge'] == 'squash' and parents[0] == change['landed_parent'] == change['base'])
    if not check(state, 'landed', good, 'tree and parent'):
        return 1

def reviewed_absent(state):
    """H is not in this clone. With a tree match (case B) that is said and nothing more. Case A, a squash whose L is
    here: landed_check has compared tree and parent == base on L, and the file count is taken from base to L; a base
    that is not here leaves it unchecked."""
    change = state['body']['change']
    if state.get('tree'):
        say('skip reviewed: H not in this clone')
        return None
    good = None
    if state['landed'] and change['merge'] == 'squash':
        diff = git(state['repo'], 'diff-tree', '-r', '--no-renames', '--ignore-submodules=none', '--name-only', '-z', change['base'], change['landed'])
        if diff is not None and diff.returncode == 0:
            good = len([x for x in diff.stdout.split(b'\0') if x]) == change['files']
    state['on_landed'] = good
    detail = {None: 'tree, base and files', True: 'H not in this clone; tree, parent and files checked on L', False: 'files on L'}[good]
    if not check(state, 'reviewed', good, detail):
        return 1

def reviewed_check(state):
    repo = state['repo']
    body = state['body']
    change = body['change']
    reviewed = state['reviewed']
    if reviewed is None:
        return reviewed_absent(state)
    else:
        ancestor = git(repo, 'merge-base', '--is-ancestor', change['base'], change['reviewed'])
        diff = git(repo, 'diff-tree', '-r', '--no-renames', '--ignore-submodules=none', '--name-only', '-z', change['base'], change['reviewed'])
        good = headers(reviewed, 'tree') == [change['tree']] and ancestor is not None and ancestor.returncode == 0 and diff is not None and diff.returncode == 0 and len([x for x in diff.stdout.split(b'\0') if x]) == change['files']
    if not check(state, 'reviewed', good, 'tree, base and files'):
        return 1

def gate_check(state):
    body = state['body']
    change = body['change']
    gate, reviews = body['gate'], body['reviews']
    if not check(state, 'gate', gate['state'] == 'green' and gate['head'] == change['reviewed'] and gate['base'] == change['base'], 'gate consistency'):
        return 1

def reviews_check(state):
    body = state['body']
    change = body['change']
    reviews = body['reviews']
    count = sum(x['counts'] for x in reviews['rounds'])
    if not check(state, 'reviews', count >= reviews['required'] and count == reviews['approved'] and all(not x['counts'] or receipt.counts(x, change['reviewed']) for x in reviews['rounds']), 'approval consistency'):
        return 1
    state['count'] = count

def flags_check(state):
    body = state['body']
    gate = body['gate']
    sovereign = not body['flags'] or (gate['network'] == 'none' and all(r['egress']['mode'] == 'proxy' and isinstance(r['egress']['log'], str) and receipt.SHA256.fullmatch(r['egress']['log']) and not r['egress']['hosts'] for r in body['runs']))
    if not check(state, 'flags', bool(sovereign), 'flag consistency'):
        return 1

def outside(body, policy):
    """Why the record leaves your policy, or None: no bot run at all (nothing was done in a sandbox), else the first
    run without a sandbox, with a network other than none or the proxy, with a proxy log that is not complete, with
    a public destination the file does not list or with private connections the file does not allow, else a gate
    with network. A v1 body names no sandbox per run, so it never passes."""
    hosts, private = policy
    if body['schema'] != receipt.SCHEMA_V2:
        return 'the record is of the 0.2.1 form: its runs name no sandbox'
    if not body['runs']:
        return 'the record names no bot run: nothing in it shows where the work was done'
    for run in body['runs']:
        name, egress = 'run ' + visible(run['run']), run['egress']
        if run['box'] not in BOXED:
            return name + (' ran without a sandbox' if run['box'] == 'host' else ' has no sandbox recorded')
        if egress['mode'] not in ('proxy', 'none'):
            return f"{name} had network {visible(egress['mode'])}: its destinations are not known"
        log = egress.get('log')
        if egress['mode'] == 'proxy' and not (isinstance(log, str) and receipt.SHA256.fullmatch(log)):
            return name + ' has no complete proxy log: its destinations are not known'
        for host in egress['hosts']:
            if host not in hosts:
                return f"{name} reached {visible(host)}, which your policy file does not list"
        if egress['private'] and not private:
            return f"{name} made {egress['private']} private connection(s), which your policy file does not allow"
    if body['gate']['network'] != 'none':
        return f"the gate ran with network {visible(body['gate']['network'])}: what the tested code reached is not known"
    return None

def egress_policy(state):
    """--egress-policy: every run of the record within the caller's policy (outside), else FAIL, exit 1."""
    if state['policy'] is None:
        return None
    runs = state['body']['runs']
    why = outside(state['body'], state['policy'])
    if why:
        return fail(state, 'egress-policy', why)
    reached = {host for run in runs for host in run['egress']['hosts']}
    refused = sum(run['egress']['refused'] for run in runs)
    say(f"ok egress-policy: {len(runs)} bot run(s) in a sandbox, {len(reached)} public host(s), all in your policy "
        f"file; {refused} attempt(s) refused by the proxy; the lead's own session is not in the record")
    state['within'] = True

def brief_check(state):
    body = state['body']
    opt = state['opt']
    if opt.brief:
        try:
            match = hashlib.sha256(Path(opt.brief).read_bytes()).hexdigest() == body['brief']['sha256']
        except OSError:
            say('refused: setup: unreadable brief')
            return 2
        if not check(state, 'brief', match, 'brief hash'):
            return 1
    else:
        say('skip brief: no brief supplied')

def tools(runs):
    """runner/vendor/model of runs, each once, sorted: names from the lead's config, as the record holds them."""
    return ', '.join(sorted({'/'.join(visible(r[k]) for k in ('runner', 'vendor', 'model')) for r in runs})) or 'none'

def authority(found):
    """The lead's record of who held merge authority, as the record states it: it is a claim, checked by nobody."""
    if found['kind'] == 'standing':
        return 'standing ' + visible(found['decision'])
    return 'yes by ' + visible(found['by']) if found['kind'] == 'yes' else 'unknown'

def record(state):
    """What the record says of gate, approvals, authority and tools, for the final line. An approval is a bot's. A
    v1 record holds no authority. For v2: the authority the lead recorded, the writers' and counting reviewers'
    runner, vendor and model as configured, and how many runs had no sandbox (and how many have no box recorded).
    `writer` names runs shown to commit alone (receipt.parties); a run compared beside them, of which that is not
    known, follows as `may have written`."""
    body = state['body']
    gate, rounds, runs = body['gate'], body['reviews']['rounds'], body['runs']
    text = f"; gate green (network {visible(gate['network'])}); {state['count']} bot approval(s) on H"
    if body['schema'] != receipt.SCHEMA_V2:
        vendors = ', '.join(sorted({visible(r['vendor']) for r in rounds if r['counts']}))
        return text + f" ({vendors}); authority unknown"
    writers, compared, reviewers = receipt.parties(runs, rounds)
    wrote = f"writer {tools(writers)}" + (f"; may have written {tools(compared)}" if compared else '')
    boxes = [r['box'] for r in runs]
    unboxed = f"{boxes.count('host')} host-box run(s)"
    if boxes.count(receipt.UNKNOWN):
        unboxed += f", {boxes.count(receipt.UNKNOWN)} run(s) with no box recorded"
    return (text + f"; authority (lead's record): {authority(body['authority'])}; {wrote}; "
            f"reviewer {tools(reviewers)} (configured, not observed); {unboxed}")

def outcome(state):
    """The final line's status, subject and detail, and the exit code."""
    body = state['body']
    change = body['change']
    landed = visible(change['landed'][:12])
    if state['skipped']:
        return 'partial', landed, '; record ok; not checked here: ' + ', '.join(state['skipped']), 3
    if not state.get('tree'):
        how = f"; tree of L = tree of H {visible(change['reviewed'][:12])}"
        if state.get('on_landed'):
            how = '; H not in this clone; tree, parent and files checked on L'
        return 'verified', landed, how + record(state), 0
    commit, note = state['tree']
    how = f"; tree = signed tree of L {landed}{note}; content equal; history, parent and base not checked"
    open_points = []
    if not state['named']:  # HEAD was compared: the clone chose it, not the caller
        open_points.append('no commit named: pass the id you expect with --commit <full id>')
    if not state['opt'].key:  # with --key it named the key that signed; another key was refused after the signature check
        open_points.append('key not pinned: compare its fingerprint with a source other than the clone, then pass it with --key')
    if open_points:
        return 'partial', commit, how + '; ' + '; '.join(open_points), 3
    return 'verified-tree', commit, how + record(state), 0

def finish(state):
    body = state['body']
    status, subject, detail, code = outcome(state)
    if state.get('humans'):  # --human-signers: the keys of the caller's file that countersigned, each line above
        detail += f"; countersigned by {state['humans']} key(s) of your signers file"
    if state.get('within') and code == 0:  # --egress-policy: said only of a record that is verified
        detail += '; bot runs within your policy file'
    say(f"{status} {subject} {visible(body['task'])}: signed by {visible(body['team'])} key {state['fingerprint']}" + detail)
    return code

def do_verify(args):
    state = {'args': args, 'skipped': []}
    for step in (setup, people, policy, find_subject, form, verify_signature, countersignature, subject_binding,
                 landed_check, reviewed_check, gate_check, reviews_check,
                 flags_check, egress_policy, brief_check, finish):
        result = step(state)
        if result is not None:
            return result

COMMANDS = {'verify': do_verify}
