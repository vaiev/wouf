#!/usr/bin/env python3
"""wouf-verify: check a stored WOUF attestation with one file and no WOUF code.

Needs Python 3.9 or newer (standard library only), OpenSSH's ssh-keygen 8.7 or newer, and git. Download this file
alone, keep it outside the clone you check (a copy inside the clone is the clone's), and run it:

    python3 -I /path/to/wouf-verify.py receipts/<landed>.json --repo . --key SHA256:<fingerprint> [--commit <full id>]
                                        [--egress-policy <your list of destinations>]

It reads a DSSE attestation of the form `team attest make` stores (an in-toto Statement v1 whose predicate is a
wouf.receipt.v2 body, signed by the team's SSH key), checks the team's signature with ssh-keygen against the key
you pin with --key, and checks what the record says against the commits of the clone: the same checks and the same
final line as `team attest verify` for that file. tests/test_wouf_verify.py runs both on the same attestations and
clones and compares exit code and final line. What this file does not do (docs/RECEIPTS.md, "One file"):

- --key is required: the fingerprint, from a source other than the clone, is the trust root.
- The target is a file. A commit id, pr:N and the notes ref are not read.
- Only the DSSE form is read; a file of the 0.2.1 form ({receipt, sig}) is refused.
- The body is checked for what this file reads, not by the full wouf.receipt.v2 schema checker, and the secret
  scan does not run. Only the team's key signs, and its process checks the full schema first: a signed body that
  checker refuses (one more key, say) ends refused by team attest verify and may pass here.
- A person's countersignature is not checked: further entries are counted in one note line.
- No revocation file is read: pin a key you still trust.
- The signers file is --signers or the clone's receipts/allowed_signers, never that of a team folder on this
  machine. Options are written in full, and those of team attest verify this file lacks (--revoked,
  --human-signers, --human-revoked) end 2.

Exit 0: checked (verified, or verified-tree for a commit you named by id). 3: partial. 1: refused. 2: usage or
setup, --help too. Nothing is written but temporary files, git is asked nothing that runs a program the clone
configures, and nothing is fetched."""
import sys

if __name__ == '__main__' and not sys.flags.isolated and not getattr(sys.flags, 'safe_path', False):
    # Python put the folder of this file first on the module path. Where that folder is a clone, a planted json.py
    # or argparse.py would run before any check: the standard library comes from the standard library alone.
    del sys.path[0]

import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

STATEMENT_TYPE = 'https://in-toto.io/Statement/v1'
PREDICATE_TYPE = 'https://wouf.dev/receipt/v2'
PAYLOAD_TYPE = 'application/vnd.in-toto+json'
SCHEMA_V2 = 'wouf.receipt.v2'
NAMESPACE_V2 = 'wouf-receipt-v2'
MAX_ENVELOPE = 128 * 1024
MAX_FILE = 64 * 1024
MAX_SIGNATURES = 4
MAX_KEYID = 256
MAX_DEPTH = 8
MAX_TEXT = 500
MAX_INT = 2 ** 53 - 1
UNKNOWN = 'unknown'
WRITERS = ('worker', 'bugfixer')
MERGES = ('squash', 'fast-forward')
STORE = 'receipts'

SHA = re.compile(r'[0-9a-f]{40}')
SHA256 = re.compile(r'[0-9a-f]{64}')
SHA_PREFIX = re.compile(r'[0-9a-f]{7,40}')
TEAM = re.compile(r'[a-z][a-z0-9-]{1,30}')
AT = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z')
SIG = re.compile(r'^-----BEGIN SSH SIGNATURE-----\n[A-Za-z0-9+/=\n]{1,4000}-----END SSH SIGNATURE-----\n?\Z')
FINGERPRINT = re.compile(rb'SHA256:[A-Za-z0-9+/]{43}')
KEY = re.compile(r'SHA256:[A-Za-z0-9+/]{43}')
HEXNAME = re.compile(r'[0-9a-fA-F]{4,40}')
STORED = re.compile(rb'[0-9a-f]{40}\.json|allowed_signers')
ROW = re.compile(rb'([0-7]{6}) ([a-z]+) ([0-9a-f]{40})\t([^\0]+)')
# The one form of a signers line that counts, as teamlib/receipt.py and bin/federate write it (a test compares them).
PLAIN_LINE = re.compile(
    r'[ \t]*([^ \t"#][^ \t"]*)[ \t]+(?:((?:[A-Za-z-]+="[^ \t"]*",)*[A-Za-z-]+="[^ \t"]*")[ \t]+)?'
    r'ssh-ed25519[ \t]+AAAAC3NzaC1lZDI1NTE5[A-Za-z0-9+/]{48}(?:[ \t].*)?')
UNSAFE = re.compile(r"['\\\x00-\x08\x0a-\x1f\x7f-\x9f]")
OPTIONS = {'namespaces', 'valid-after', 'valid-before'}
MAX_POLICY = 64 * 1024  # --egress-policy, read whole
LABEL = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
DESTINATION = re.compile(rf'(?=.{{1,253}}:)({LABEL}(?:\.{LABEL})*):([1-9][0-9]{{0,4}})', re.ASCII)  # a host line's NAME:PORT
BOXED = ('container', 'bwrap')


class Refused(ValueError):
    """Bytes that are no attestation of the form read here."""


def say(text):
    print(text, flush=True)


def visible(text):
    """Text as a person sees it: control and invisible characters escaped, so nothing hides on a terminal."""
    return ''.join(c if c.isprintable() else c.encode('unicode_escape').decode('ascii') for c in str(text))


# ---------------------------------------------------------------- the envelope, read strictly

def bracket_depth(text):
    """The deepest nesting of [ and { outside JSON strings, counted before json.loads."""
    depth = deepest = 0
    in_string = escaped = False
    for char in text:
        if escaped:
            escaped = False
        elif in_string:
            escaped = char == '\\'
            in_string = char != '"'
        elif char == '"':
            in_string = True
        elif char in '[{':
            depth += 1
            deepest = max(deepest, depth)
        elif char in ']}':
            depth -= 1
    return deepest


def unique(pairs):
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise Refused('a key appears twice in one object')
    return dict(pairs)


def no_number(text):
    raise Refused('a float, NaN or Infinity')


def strict_json(data):
    """ASCII JSON without a repeated key, a float, NaN or Infinity, not nested too deep."""
    try:
        text = data.decode('ascii')
    except UnicodeDecodeError:
        raise Refused('a byte that is not ASCII') from None
    if bracket_depth(text) > 4 * MAX_DEPTH:
        raise Refused('nested too deep')
    try:
        return json.loads(text, object_pairs_hook=unique, parse_constant=no_number, parse_float=no_number)
    except RecursionError:
        raise Refused('nested too deep') from None
    except Refused:
        raise
    except ValueError:
        raise Refused('not JSON') from None


def canonical(value):
    """wouf-cj1: sorted keys, no spaces, ASCII escapes."""
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('ascii')


def unbase64(value):
    """Padded standard base64 in its one form."""
    if type(value) is not str or not value:
        raise Refused('base64 text expected')
    try:
        data = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise Refused('not padded standard base64') from None
    if base64.b64encode(data).decode('ascii') != value:
        raise Refused('base64 with a second form')
    return data


def domain(value, depth=1):
    """The value domain of a body: text of printable ASCII up to 500 characters, integers 0 to 2^53-1, true, false,
    null, objects and arrays, nested at most 8 levels."""
    kind = type(value)
    if kind in (dict, list):
        if depth > MAX_DEPTH:
            raise Refused('nested deeper than 8 levels')
        for key, item in (value.items() if kind is dict else enumerate(value)):
            if kind is dict:
                domain(key, depth)
            domain(item, depth + 1)
    elif kind is str:
        if len(value) > MAX_TEXT or not all(' ' <= c <= '~' for c in value):
            raise Refused('text that is too long or not printable ASCII')
    elif kind is int:
        if not 0 <= value <= MAX_INT:
            raise Refused('an integer outside 0 to 2^53-1')
    elif value is not None and kind is not bool:
        raise Refused('no JSON value')


def check_entries(entries):
    """1 to 4 entries, each exactly keyid and sig, no sig twice."""
    if type(entries) is not list or not 1 <= len(entries) <= MAX_SIGNATURES:
        raise Refused('signatures must hold 1 to 4 entries')
    for entry in entries:
        if type(entry) is not dict or set(entry) != {'keyid', 'sig'}:
            raise Refused('an entry must hold exactly keyid and sig')
        keyid = entry['keyid']
        if type(keyid) is not str or len(keyid) > MAX_KEYID or not all(' ' <= c <= '~' for c in keyid):
            raise Refused('keyid must be printable ASCII')
        unbase64(entry['sig'])
    if len({entry['sig'] for entry in entries}) != len(entries):
        raise Refused('one sig twice')


def subject_of(predicate):
    change = predicate.get('change')
    if type(predicate.get('repo')) is not str or type(change) is not dict:
        raise Refused('the predicate must hold repo and change')
    if type(change.get('landed')) is not str or type(change.get('tree')) is not str:
        raise Refused('change must hold landed and tree')
    return [{'name': predicate['repo'], 'digest': {'gitCommit': change['landed'], 'gitTree': change['tree']}}]


def read_envelope(data):
    """(predicate, entries, pae) of a stored DSSE attestation: canonical JSON and one newline, exactly payload,
    payloadType and signatures, the in-toto type, a canonical Statement v1 of the v2 predicate type whose one
    subject says what its predicate says. No signature is checked here."""
    if len(data) > MAX_ENVELOPE:
        raise Refused('over 128 KiB')
    value = strict_json(data)
    if type(value) is not dict or set(value) != {'payload', 'payloadType', 'signatures'}:
        raise Refused('not a DSSE envelope (a file of the 0.2.1 form is checked with team attest verify)')
    if value['payloadType'] != PAYLOAD_TYPE:
        raise Refused('payloadType is not the in-toto JSON type')
    check_entries(value['signatures'])
    raw = unbase64(value['payload'])
    if len(raw) > MAX_FILE:
        raise Refused('the payload is over 64 KiB')
    if data != canonical(value) + b'\n':
        raise Refused('the envelope is not in its canonical form')
    statement = strict_json(raw)
    if type(statement) is not dict or set(statement) != {'_type', 'subject', 'predicateType', 'predicate'}:
        raise Refused('not an in-toto Statement')
    predicate = statement['predicate']
    if type(predicate) is not dict:
        raise Refused('predicate must be an object')
    domain(predicate)
    if raw != canonical(statement):
        raise Refused('the payload is not in its canonical form')
    if statement['_type'] != STATEMENT_TYPE or statement['predicateType'] != PREDICATE_TYPE:
        raise Refused('not a WOUF v2 attestation')
    if statement['subject'] != subject_of(predicate):
        raise Refused('the subject is not what the predicate says')
    pae = b'DSSEv1 %d %b %d %b' % (len(PAYLOAD_TYPE), PAYLOAD_TYPE.encode('ascii'), len(raw), raw)
    return predicate, value['signatures'], pae


# ---------------------------------------------------------------- the body: what this file reads of it

def need(value, kind, rule=None):
    if type(value) is not kind or (rule is not None and not rule(value)):
        raise Refused('the body does not hold what is read here')
    return value


def text_of(rule):
    return lambda value: rule.fullmatch(value) is not None


def check_round(item):
    need(item, dict)
    for key in ('run', 'verdict', 'head', 'vendor'):
        need(item[key], str)
    need(item['counts'], bool)


def check_run(run):
    need(run, dict)
    for key in ('run', 'role', 'runner', 'vendor', 'model', 'box'):
        need(run[key], str)
    if run['commits'] is not True and run['commits'] is not False and run['commits'] != UNKNOWN:
        raise Refused('commits is true, false or unknown')
    egress = need(run['egress'], dict)
    need(egress['mode'], str)
    for host in need(egress['hosts'], list):
        need(host, str)
    for key in ('private', 'refused'):  # read by --egress-policy
        need(egress[key], int, lambda value: value >= 0)


def check_authority(found):
    need(found, dict)
    need(found['kind'], str)
    if found['kind'] == 'standing':
        need(found['decision'], str)
    elif found['kind'] == 'yes':
        need(found['by'], str)


def shape(body):
    """The fields this file reads, each of the type it reads: a body that the full checker of wouf.receipt.v2 would
    refuse for another field passes here (see the module text)."""
    try:
        if body['schema'] != SCHEMA_V2:
            raise Refused('the predicate is no wouf.receipt.v2 body')
        need(body['team'], str, text_of(TEAM))
        need(body['task'], str)
        need(body['flags'], dict)
        change, gate, reviews = need(body['change'], dict), need(body['gate'], dict), need(body['reviews'], dict)
        for key in ('base', 'reviewed', 'landed', 'landed_parent', 'tree'):
            need(change[key], str, text_of(SHA))
        need(change['files'], int, lambda value: value >= 1)
        need(change['merge'], str, lambda value: value in MERGES)
        for key in ('state', 'head', 'base', 'network'):
            need(gate[key], str)
        need(reviews['required'], int)
        need(reviews['approved'], int)
        for item in need(reviews['rounds'], list):
            check_round(item)
        for run in need(body['runs'], list):
            check_run(run)
        need(need(body['brief'], dict)['sha256'], str)
        check_authority(body['authority'])
        verify_time(signature_time(body))
    except (KeyError, TypeError):
        raise Refused('the body does not hold what is read here') from None


def signature_time(body):
    return body['resigned_at'] if body.get('resigned_at') is not None else body['signed_at']


def verify_time(stamp):
    """2026-11-06T12:00:00Z -> 20261106120000Z, the form ssh-keygen's verify-time takes."""
    if type(stamp) is not str or not AT.fullmatch(stamp):
        raise Refused('no UTC time')
    try:
        moment = datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    except ValueError:
        raise Refused('no real UTC time') from None
    # strftime would write year 500 as 500, not 0500, on some C libraries: the digits are written here.
    m = moment
    return f'{m.year:04d}{m.month:02d}{m.day:02d}{m.hour:02d}{m.minute:02d}{m.second:02d}Z'


# ---------------------------------------------------------------- the team's signature

def trusted_lines(text, principal):
    """The signers lines that trust a plain Ed25519 key for principal, in the one form that counts."""
    found = []
    for line in text.split('\n'):
        form = None if UNSAFE.search(line) else PLAIN_LINE.fullmatch(line)
        names = [name.lower() for name in re.findall(r'(?:^|",)([A-Za-z-]+)="', form.group(2) or '')] if form else []
        if form and principal in form.group(1).split(',') and len(set(names)) == len(names) and set(names) <= OPTIONS:
            found.append(line)
    return found


def armor_of(entry):
    try:
        return base64.b64decode(entry['sig'], validate=True).decode('ascii')
    except (binascii.Error, ValueError):
        return None


def signer_of(pae, armor, team, at, lines):
    """The fingerprint ssh-keygen prints for the key that made armor over pae under wouf-receipt-v2, by a key the
    lines trust for team at the time at; else None."""
    if type(armor) is not str or not SIG.match(armor):
        return None
    with tempfile.TemporaryDirectory() as folder:
        signers, sig = Path(folder) / 'signers', Path(folder) / 'sig'
        signers.write_text(''.join(line + '\n' for line in lines), encoding='utf-8')
        sig.write_text(armor, encoding='ascii')
        command = [shutil.which('ssh-keygen'), '-Y', 'verify', '-I', team, '-n', NAMESPACE_V2,
                   '-O', 'verify-time=' + at, '-f', str(signers), '-s', str(sig)]
        try:
            done = subprocess.run(command, input=pae, capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
    found = FINGERPRINT.search(done.stdout) if done.returncode == 0 else None
    return found.group().decode('ascii') if found else None


def team_key(body, entries, pae, signers):
    """The fingerprint of the one entry that verifies as the team's; None where none or two do. An entry is the
    team's because it verified, never by its place or its keyid."""
    try:
        lines = trusted_lines(Path(signers).read_text(encoding='utf-8'), body['team'])
    except (OSError, UnicodeError):
        return None
    if not lines:
        return None
    at = verify_time(signature_time(body))
    found = [key for key in (signer_of(pae, armor_of(entry), body['team'], at, lines) for entry in entries) if key]
    return found[0] if len(found) == 1 else None


# ---------------------------------------------------------------- the clone

def git(repo, *args):
    """git with no config of the system or the user, no replace objects, no transport and no lazy fetch: nothing
    the clone configures runs, and a missing object stays missing."""
    env = {**os.environ, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
           'GIT_TERMINAL_PROMPT': '0', 'GIT_NO_REPLACE_OBJECTS': '1',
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
    result = git(repo, 'cat-file', '-t', oid)
    return result.stdout.decode('ascii', 'replace').strip() if result and result.returncode == 0 else ''


def resolve(repo, name):
    """The commit whose id begins with the hex given, when exactly one commit does; never a ref."""
    if not HEXNAME.fullmatch(name):
        return None
    result = git(repo, 'rev-parse', '--disambiguate=' + name.lower())
    oids = result.stdout.decode('ascii', 'replace').split() if result and result.returncode == 0 else []
    found = [oid for oid in oids if SHA.fullmatch(oid) and kind_of(repo, oid) == 'commit']
    return found[0] if len(found) == 1 else None


def head(repo):
    result = git(repo, 'rev-parse', '--verify', 'HEAD^{commit}')
    value = result.stdout.decode('ascii', 'replace').strip() if result and result.returncode == 0 else ''
    return value if SHA.fullmatch(value) else None


def rows(repo, name):
    result = git(repo, 'ls-tree', '--full-tree', '-z', name)
    if not result or result.returncode != 0:
        return None
    found = [ROW.fullmatch(row) for row in result.stdout.split(b'\0')[:-1]]
    return [row.groups() for row in found] if all(found) else None


def flat(repo, tree):
    found = rows(repo, tree) if kind_of(repo, tree) == 'tree' else None
    return found is not None and all(mode == b'100644' and kind == b'blob' and STORED.fullmatch(name)
                                     for mode, kind, _, name in found)


def tree_id(repo, commit, without=None):
    """The tree id of a commit, hashed here from its top-level rows (no object is written); with without, that
    top-level folder is left out, and only when it is flat."""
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


def obj(repo, sha):
    """A commit's text; '' for another object; None when it is not here."""
    kind = git(repo, 'cat-file', '-t', sha)
    if not kind or kind.returncode != 0:
        return None
    if kind.stdout.strip() != b'commit':
        return ''
    result = git(repo, 'cat-file', '-p', sha)
    return result.stdout.decode('utf-8', 'replace') if result and result.returncode == 0 else None


def headers(text, name):
    return [line[len(name) + 1:] for line in text.split('\n\n', 1)[0].splitlines() if line.startswith(name + ' ')]


def changed_files(repo, base, commit):
    diff = git(repo, 'diff-tree', '-r', '--no-renames', '--ignore-submodules=none', '--name-only', '-z', base, commit)
    if diff is None or diff.returncode != 0:
        return None
    return len([name for name in diff.stdout.split(b'\0') if name])


# ---------------------------------------------------------------- the checks, in the order team attest verify runs them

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


def places(path):
    """Where a path lies: as written (made absolute) and where it resolves."""
    return {Path(os.path.abspath(path)), Path(path).resolve()}


def policy_file(given, repo):
    """The policy of --egress-policy, else the reason it is refused: a plain file outside the repository folder (a
    file in the clone is the clone's, not yours: a tripwire against a mistake, never a condition for exit 0), at
    most MAX_POLICY bytes of UTF-8, every line understood."""
    path = os.path.expanduser(given)
    path = os.path.join(os.curdir, path) if path.startswith('~') else path
    try:
        if any(place == root or root in place.parents for place in places(path) for root in places(repo)):
            return ('--egress-policy must be outside the repository folder (--repo, else the current folder): bring '
                    'the policy file you keep yourself')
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


def setup(state):
    parser = argparse.ArgumentParser(prog='wouf-verify.py', description=(__doc__ or '').split('\n\n')[0],
                                     allow_abbrev=False)
    parser.add_argument('target', help='the stored attestation file, such as receipts/<landed>.json')
    parser.add_argument('--key', help='SHA256:... fingerprint of the team key, from a source other than the clone')
    parser.add_argument('--repo', help='the clone to check against (default: the current folder)')
    parser.add_argument('--signers', help='an allowed_signers file (default: <repo>/receipts/allowed_signers)')
    parser.add_argument('--brief', help='the brief file, compared with brief.sha256')
    parser.add_argument('--commit', action='append', help='the commit you mean, by its full id')
    parser.add_argument('--egress-policy', action='append',
                        help='your own list of approved destinations, kept outside the clone')
    try:
        opt = parser.parse_args(state['args'])
    except SystemExit as stop:
        return int(stop.code) or 2  # --help checked nothing: never exit 0
    repo = Path(opt.repo or os.getcwd())
    signers = Path(opt.signers) if opt.signers else repo / STORE / 'allowed_signers'
    try:
        found = signers.is_file()
    except OSError:  # a name too long, a folder without access: no signers file
        found = False
    if not shutil.which('ssh-keygen') or not shutil.which('git') or not found:
        say('refused: setup: git, ssh-keygen and a signers file are required')
        return 2
    requested = None
    if opt.commit is not None:
        given = opt.commit[0] if len(opt.commit) == 1 else ''
        requested = resolve(repo, given) or (given if SHA.fullmatch(given) else '')
        if not requested:
            say('refused: setup: invalid commit')
            return 2
    if opt.key is None:
        say('refused: setup: --key SHA256:<fingerprint> is required (the trust root, from outside the clone)')
        return 2
    if not KEY.fullmatch(opt.key):
        say('refused: setup: invalid key fingerprint')
        return 2
    if HEXNAME.fullmatch(opt.target):
        say('refused: setup: the target is an attestation file; write ./' + visible(opt.target)
            + ' for a file of that name')
        return 2
    state.update(opt=opt, repo=repo, signers=signers, requested=requested, named=requested, policy=None)


def policy(state):
    """--egress-policy FILE: your list of destinations, read before anything is verified, so that a file that
    cannot be used ends 2 whatever the attestation holds."""
    given = state['opt'].egress_policy
    if given is None:
        return None
    found = policy_file(given[0], state['repo']) if len(given) == 1 else '--egress-policy is given once'
    if isinstance(found, str):
        say('refused: setup: ' + found)
        return 2
    state['policy'] = found
    return None


def read_target(state):
    try:
        with open(state['opt'].target, 'rb') as stream:
            data = stream.read(MAX_ENVELOPE + 1)
    except OSError:
        say('refused: setup: unreadable target')
        return 2
    try:
        state['body'], state['entries'], state['pae'] = read_envelope(data)
        shape(state['body'])
    except Refused:
        say('FAIL form: invalid attestation\nrefused: form: invalid attestation')
        return 1
    say('ok form: canonical attestation')


def signature(state):
    body = state['body']
    fingerprint = team_key(body, state['entries'], state['pae'], state['signers'])
    if not fingerprint:
        say('FAIL signature: untrusted or invalid signature\nrefused: signature: invalid')
        return 1
    say('ok signature: ' + fingerprint)
    if state['opt'].key != fingerprint:
        say('FAIL signature: key pin\nrefused: signature: key pin')
        return 1
    state['fingerprint'] = fingerprint
    if len(state['entries']) > 1:
        say(f"note: {len(state['entries']) - 1} further signature entr(ies) not checked here (a person's "
            'countersignature: team attest verify --human-signers)')


def tree_binding(state):
    """L is not in this clone: the named commit, else HEAD, is the one candidate; its tree must be the signed tree,
    as it is or without a flat top-level receipts/ folder. That binds content only."""
    repo, named = state['repo'], state['named']
    if named and not obj(repo, named):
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


def subject_binding(state):
    change = state['body']['change']
    state['landed'] = obj(state['repo'], change['landed'])
    state['reviewed'] = obj(state['repo'], change['reviewed'])
    if state['landed'] is None and state['named'] != change['landed']:
        return tree_binding(state)
    good = None if state['named'] is None else state['named'] == change['landed']
    if not check(state, 'subject', good, 'commit binding'):
        return 1


def landed_check(state):
    change, landed = state['body']['change'], state['landed']
    if state.get('tree'):
        say('skip landed: L not in this clone; history, parent and base not checked')
        return None
    good = None
    if landed is not None:
        parents = headers(landed, 'parent')
        fast = change['merge'] == 'fast-forward' and change['landed'] == change['reviewed']
        squash = change['merge'] == 'squash' and len(parents) == 1 and parents[0] == change['landed_parent'] == change['base']
        good = headers(landed, 'tree') == [change['tree']] and len(parents) == 1 and (fast or squash)
    if not check(state, 'landed', good, 'tree and parent'):
        return 1


def reviewed_check(state):
    repo, change, reviewed = state['repo'], state['body']['change'], state['reviewed']
    if reviewed is None:
        if state.get('tree'):
            say('skip reviewed: H not in this clone')
            return None
        good = None
        if state['landed'] and change['merge'] == 'squash':
            count = changed_files(repo, change['base'], change['landed'])
            good = None if count is None else count == change['files']
        state['on_landed'] = good
        detail = {None: 'tree, base and files', True: 'H not in this clone; tree, parent and files checked on L',
                  False: 'files on L'}[good]
        return None if check(state, 'reviewed', good, detail) else 1
    ancestor = git(repo, 'merge-base', '--is-ancestor', change['base'], change['reviewed'])
    good = (headers(reviewed, 'tree') == [change['tree']] and ancestor is not None and ancestor.returncode == 0
            and changed_files(repo, change['base'], change['reviewed']) == change['files'])
    if not check(state, 'reviewed', good, 'tree, base and files'):
        return 1


def counts(item, reviewed):
    typed = item.get('approve_sha')
    return (item['verdict'] == 'approve' and item['head'] == reviewed and type(typed) is str
            and SHA_PREFIX.fullmatch(typed) is not None and reviewed.startswith(typed))


def record_checks(state):
    body = state['body']
    change, gate, reviews = body['change'], body['gate'], body['reviews']
    green = gate['state'] == 'green' and gate['head'] == change['reviewed'] and gate['base'] == change['base']
    if not check(state, 'gate', green, 'gate consistency'):
        return 1
    count = sum(item['counts'] for item in reviews['rounds'])
    approved = (count >= reviews['required'] and count == reviews['approved']
                and all(not item['counts'] or counts(item, change['reviewed']) for item in reviews['rounds']))
    if not check(state, 'reviews', approved, 'approval consistency'):
        return 1
    state['count'] = count
    sovereign = not body['flags'] or (gate['network'] == 'none' and all(
        run['egress']['mode'] == 'proxy' and isinstance(run['egress'].get('log'), str)
        and SHA256.fullmatch(run['egress']['log']) and not run['egress']['hosts'] for run in body['runs']))
    if not check(state, 'flags', bool(sovereign), 'flag consistency'):
        return 1


def outside(body, policy):
    """Why the record leaves your policy, or None: no bot run at all (nothing was done in a sandbox), else the first
    run without a sandbox, with a network other than none or the proxy, with a proxy log that is not complete, with
    a public destination the file does not list or with private connections the file does not allow, else a gate
    with network."""
    hosts, private = policy
    if not body['runs']:
        return 'the record names no bot run: nothing in it shows where the work was done'
    for run in body['runs']:
        name, egress = 'run ' + visible(run['run']), run['egress']
        if run['box'] not in BOXED:
            return name + (' ran without a sandbox' if run['box'] == 'host' else ' has no sandbox recorded')
        if egress['mode'] not in ('proxy', 'none'):
            return f"{name} had network {visible(egress['mode'])}: its destinations are not known"
        log = egress.get('log')
        if egress['mode'] == 'proxy' and not (isinstance(log, str) and SHA256.fullmatch(log)):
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
    """--egress-policy: every run of the record within your policy (outside), else FAIL, exit 1."""
    if state['policy'] is None:
        return None
    runs = state['body']['runs']
    why = outside(state['body'], state['policy'])
    if why:
        check(state, 'egress-policy', False, why)
        return 1
    reached = {host for run in runs for host in run['egress']['hosts']}
    refused = sum(run['egress']['refused'] for run in runs)
    say(f"ok egress-policy: {len(runs)} bot run(s) in a sandbox, {len(reached)} public host(s), all in your policy "
        f"file; {refused} attempt(s) refused by the proxy; the lead's own session is not in the record")
    state['within'] = True
    return None


def brief_check(state):
    if not state['opt'].brief:
        say('skip brief: no brief supplied')
        return None
    try:
        match = hashlib.sha256(Path(state['opt'].brief).read_bytes()).hexdigest() == state['body']['brief']['sha256']
    except OSError:
        say('refused: setup: unreadable brief')
        return 2
    if not check(state, 'brief', match, 'brief hash'):
        return 1


# ---------------------------------------------------------------- the final line

def parties(runs, rounds):
    """(writers, compared, reviewers): a writer is a run of a writer role whose commits is true; beside a writer, a
    run of those roles whose commits is unknown may have written; a reviewer is the run of a counting round."""
    counting = {item['run'] for item in rounds if item['counts']}
    named = [run for run in runs if run['role'] in WRITERS]
    writers = [run for run in named if run['commits'] is True]
    compared = [run for run in named if run['commits'] == UNKNOWN] if writers else []
    return writers, compared, [run for run in runs if run['role'] == 'review' and run['run'] in counting]


def tools(runs):
    return ', '.join(sorted({'/'.join(visible(run[key]) for key in ('runner', 'vendor', 'model')) for run in runs})) or 'none'


def authority(found):
    if found['kind'] == 'standing':
        return 'standing ' + visible(found['decision'])
    return 'yes by ' + visible(found['by']) if found['kind'] == 'yes' else 'unknown'


def record(state):
    """What the record says: gate, bot approvals, the authority the lead recorded, writers and reviewers as
    configured, and runs without a sandbox. A claim of the signer, checked by nobody."""
    body = state['body']
    runs, rounds = body['runs'], body['reviews']['rounds']
    writers, compared, reviewers = parties(runs, rounds)
    wrote = f'writer {tools(writers)}' + (f'; may have written {tools(compared)}' if compared else '')
    boxes = [run['box'] for run in runs]
    unboxed = f"{boxes.count('host')} host-box run(s)"
    if boxes.count(UNKNOWN):
        unboxed += f', {boxes.count(UNKNOWN)} run(s) with no box recorded'
    return (f"; gate green (network {visible(body['gate']['network'])}); {state['count']} bot approval(s) on H"
            f"; authority (lead's record): {authority(body['authority'])}; {wrote}; "
            f'reviewer {tools(reviewers)} (configured, not observed); {unboxed}')


def outcome(state):
    change = state['body']['change']
    landed = visible(change['landed'][:12])
    if state['skipped']:
        return 'partial', landed, '; record ok; not checked here: ' + ', '.join(state['skipped']), 3
    if not state.get('tree'):
        how = f"; tree of L = tree of H {visible(change['reviewed'][:12])}"
        if state.get('on_landed'):
            how = '; H not in this clone; tree, parent and files checked on L'
        return 'verified', landed, how + record(state), 0
    commit, note = state['tree']
    how = f'; tree = signed tree of L {landed}{note}; content equal; history, parent and base not checked'
    if not state['named']:
        return 'partial', commit, how + '; no commit named: pass the id you expect with --commit <full id>', 3
    return 'verified-tree', commit, how + record(state), 0


def finish(state):
    body = state['body']
    status, subject, detail, code = outcome(state)
    if state.get('within') and code == 0:  # --egress-policy: said only of a record that is verified
        detail += '; bot runs within your policy file'
    say(f"{status} {subject} {visible(body['task'])}: signed by {visible(body['team'])} key {state['fingerprint']}"
        + detail)
    return code


def main(args):
    state = {'args': args, 'skipped': []}
    for step in (setup, policy, read_target, signature, subject_binding, landed_check, reviewed_check, record_checks,
                 egress_policy, brief_check, finish):
        result = step(state)
        if result is not None:
            return result
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
