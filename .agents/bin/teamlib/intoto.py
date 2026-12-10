"""The in-toto side of a receipt: the export of a stored file, the DSSE core of v2 (the Statement of a receipt
body, the pre-authentication encoding and a strict envelope parser), and the two forms a stored file has (REL022 T-L):
read is the one function that decides which form given bytes are, sign makes the envelope of a v2 body with the
team's signature, team_key finds the key that signed as the team. No process is started and no file is written
here: the signature is made and checked by teamlib.receipt (armored, signer_of), which runs OpenSSH's tool.

A countersignature (REL022 T-M) is a person's signature over the same bytes, made outside WOUF under the namespace
NAMESPACE_HUMAN: human_key checks one, countersigned adds one as a further entry. Nothing here signs under that
namespace."""
from __future__ import annotations
import base64
import binascii
import copy
import importlib
import json
import re
from typing import NamedTuple

from teamlib.core import die, say, team_dir

USAGE = 'usage: team attest export SHA --in-toto [--repo PATH]'
STATEMENT_TYPE = 'https://in-toto.io/Statement/v1'
PREDICATE_TYPE = 'https://wouf.dev/receipt/v2'
PAYLOAD_TYPE = 'application/vnd.in-toto+json'
MAX_ENVELOPE = 128 * 1024  # the one size cap: the whole envelope, so its payload and signatures too
MAX_SIGNATURES = 4
MAX_KEYID = 256
ENVELOPE_KEYS = {'payload', 'payloadType', 'signatures'}
STATEMENT_KEYS = {'_type', 'subject', 'predicateType', 'predicate'}
# The digest names of the one subject and where the predicate states the same value.
DIGESTS = {'gitCommit': 'landed', 'gitTree': 'tree'}
V1, DSSE = 'v1', 'dsse'  # the two forms of a stored file (read)
# The namespace of a person's countersignature. It is made outside WOUF, by a key no WOUF process holds: the pack
# only verifies under this name (human_key) and never signs under it.
NAMESPACE_HUMAN = 'wouf-receipt-v2-human'
V1_KEYS = ('receipt', 'sig')


class Envelope(NamedTuple):
    """What parse_envelope returns. No signature is checked: signatures are the entries as they came (keyid and
    order are unsigned and carry no meaning), pae the bytes a signature must cover."""
    predicate: dict
    signatures: list
    pae: bytes


class Stored(NamedTuple):
    """What read returns of a stored file. form is V1 ({receipt, sig}: body is the wouf.receipt.v1 body, sig its one
    armored signature, signatures empty) or DSSE (body is the wouf.receipt.v2 predicate, sig None, signatures the
    entries as they came). signed is what a team signature covers: the canonical body, or the PAE. No signature is
    checked by read (team_key)."""
    form: str
    body: dict
    sig: str | None
    signatures: list
    signed: bytes


def lib():
    """teamlib.receipt, loaded when it is used: a leaf module imports no other leaf statically."""
    return importlib.import_module('teamlib.receipt')


def refuse(reason: str) -> None:
    """Refuse with a field and a rule, never an input value, so the message is safe to print."""
    raise lib().Refused(reason)


# ---------------------------------------------------------------- statement and pre-authentication encoding

def subject_of(predicate, what: str) -> dict:
    """The one subject a predicate names: its repo, landed commit and tree."""
    if type(predicate) is not dict:
        refuse(f'{what} must be an object')
    change = predicate.get('change')
    if type(predicate.get('repo')) is not str or type(change) is not dict:
        refuse(f'{what} must hold repo as text and change as an object')
    if any(type(change.get(field)) is not str for field in DIGESTS.values()):
        refuse(f'{what}.change must hold landed and tree as text')
    return {'name': predicate['repo'], 'digest': {name: change[field] for name, field in DIGESTS.items()}}


def statement(body) -> dict:
    """The in-toto Statement v1 of a receipt body: one subject (the repo, with the landed commit and its tree) and
    a deep copy of the body as predicate, so a change to the result never reaches the body. The body is the receipt
    alone, never a stored file with its sig."""
    return {'_type': STATEMENT_TYPE, 'subject': [subject_of(body, 'the attestation body')],
            'predicateType': PREDICATE_TYPE, 'predicate': copy.deepcopy(body)}


def payload(body) -> bytes:
    """The payload bytes of the envelope: the canonical form (wouf-cj1) of the Statement."""
    return lib().canonical(statement(body))


def pae(payload_type: bytes, body: bytes) -> bytes:
    """The DSSE pre-authentication encoding, the bytes a signature covers: both lengths count bytes."""
    if type(payload_type) is not bytes or type(body) is not bytes:
        refuse('the pre-authentication encoding takes bytes')
    return b'DSSEv1 %d %b %d %b' % (len(payload_type), payload_type, len(body), body)


# ---------------------------------------------------------------- envelope

def strict_json(data: bytes, what: str):
    """ASCII JSON without a repeated key, a float, NaN or Infinity, nested no deeper than receipt allows."""
    receipt = lib()
    try:
        text = data.decode('ascii')
    except UnicodeDecodeError:
        refuse(f'{what} holds a byte that is not ASCII')
    if receipt.bracket_depth(text) > 4 * receipt.MAX_DEPTH:
        refuse(f'{what} is nested too deep')
    try:
        return json.loads(text, object_pairs_hook=receipt.unique, parse_constant=receipt.no_constant,
                          parse_float=receipt.no_float)
    except receipt.Refused as problem:
        refuse(f'{what}: {problem}')
    except RecursionError:
        refuse(f'{what} is nested too deep')
    except ValueError:
        refuse(f'{what} is not JSON')


def unbase64(value, what: str) -> bytes:
    """Padded standard base64 in its one form: what decodes must encode to the same text again."""
    if type(value) is not str or not value:
        refuse(f'{what} must be base64 text')
    try:
        data = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        refuse(f'{what} is not padded standard base64')
    if base64.b64encode(data).decode('ascii') != value:
        refuse(f'{what} is base64 with a second form (padding or unused bits)')
    return data


def check_signatures(entries) -> list:
    """1 to 4 entries, each exactly keyid and sig, no sig twice: a repeated signature is not a second signer."""
    if type(entries) is not list or not 1 <= len(entries) <= MAX_SIGNATURES:
        refuse(f'signatures must be an array of 1 to {MAX_SIGNATURES} entries')
    for index, entry in enumerate(entries):
        where = f'signatures[{index}]'
        if type(entry) is not dict or set(entry) != {'keyid', 'sig'}:
            refuse(f'{where} must hold exactly keyid and sig')
        keyid = entry['keyid']
        if type(keyid) is not str or len(keyid) > MAX_KEYID or not all(' ' <= c <= '~' for c in keyid):
            refuse(f'{where}.keyid must be at most {MAX_KEYID} characters of printable ASCII')
        unbase64(entry['sig'], f'{where}.sig')
    if len({entry['sig'] for entry in entries}) != len(entries):
        refuse('signatures holds one sig value twice')
    return entries


def check_statement(raw: bytes) -> dict:
    """The payload read strictly; returns its predicate. The secret rule runs on the predicate before any check
    that compares values, then the value domain of a receipt (printable ASCII text, integers, depth); the predicate's
    own schema is not checked here."""
    receipt = lib()
    value = strict_json(raw, 'the payload')
    if type(value) is not dict or set(value) != STATEMENT_KEYS:
        refuse('the payload must hold exactly _type, subject, predicateType and predicate')
    predicate = value['predicate']
    if type(predicate) is not dict:
        refuse('predicate must be an object')
    receipt.refuse_secrets(predicate)
    receipt.check_domain(predicate)
    if raw != receipt.canonical(value):
        refuse(f'the payload is not in its canonical form ({receipt.PROFILE})')
    if value['_type'] != STATEMENT_TYPE:
        refuse('_type is not the in-toto Statement v1 type')
    if value['predicateType'] != PREDICATE_TYPE:
        refuse('predicateType is not the landing attestation v2 type')
    check_subject(value['subject'], subject_of(predicate, 'predicate'))
    return predicate


def check_subject(subject, expected: dict) -> None:
    """Exactly one subject, and it says what the predicate says: no other digest name, no other key."""
    if type(subject) is not list or len(subject) != 1:
        refuse('subject must hold exactly one entry')
    entry = subject[0]
    if type(entry) is not dict or set(entry) != {'name', 'digest'}:
        refuse('subject[0] must hold exactly name and digest')
    digest = entry['digest']
    if type(digest) is not dict or set(digest) != set(DIGESTS):
        refuse('subject[0].digest must hold exactly gitCommit and gitTree')
    if entry['name'] != expected['name']:
        refuse('subject[0].name is not predicate.repo')
    for name, field in DIGESTS.items():
        if digest[name] != expected['digest'][name]:
            refuse(f'subject[0].digest.{name} is not predicate.change.{field}')


def parse_envelope(data: bytes) -> Envelope:
    """A DSSE envelope, read strictly (see the checks above); every input byte is hostile. Returns the predicate,
    the signature entries and the pre-authentication bytes. No signature is checked here."""
    if type(data) is not bytes:
        refuse('an envelope is read as bytes')
    if len(data) > MAX_ENVELOPE:
        refuse(f'the envelope is over {MAX_ENVELOPE // 1024} KiB')
    value = strict_json(data, 'the envelope')
    if type(value) is not dict or set(value) != ENVELOPE_KEYS:
        refuse('the envelope must hold exactly payload, payloadType and signatures')
    if value['payloadType'] != PAYLOAD_TYPE:
        refuse('payloadType is not the in-toto JSON type')
    entries = check_signatures(value['signatures'])
    raw = unbase64(value['payload'], 'payload')
    return Envelope(check_statement(raw), entries, pae(PAYLOAD_TYPE.encode('ascii'), raw))


def envelope(raw: bytes, entries: list) -> bytes:
    """The envelope bytes for payload bytes and signature entries: canonical JSON and one newline. Only what
    parse_envelope accepts is ever written."""
    if type(raw) is not bytes:
        refuse('the payload is given as bytes')
    data = lib().canonical({'payload': base64.b64encode(raw).decode('ascii'), 'payloadType': PAYLOAD_TYPE,
                            'signatures': entries}) + b'\n'
    parse_envelope(data)
    return data


# ---------------------------------------------------------------- the stored file and the team's signature

def read(data: bytes) -> Stored:
    """The one reader of a stored file, a note or a file given to verify; every byte is hostile. Its keys decide the
    form and nothing else does: exactly receipt and sig is v1, read by receipt.parse (at most receipt.MAX_FILE, a v1
    body alone); exactly payload, payloadType and signatures is a DSSE envelope (read_envelope); anything else is
    refused. So no form carries the other's body, and a v1 file is never wrapped."""
    if type(data) is not bytes:
        refuse('a stored attestation is read as bytes')
    if len(data) > MAX_ENVELOPE:
        refuse(f'the stored attestation is over {MAX_ENVELOPE // 1024} KiB')
    value = strict_json(data, 'the stored attestation')
    keys = set(value) if type(value) is dict else None
    if keys == set(V1_KEYS):
        kept = lib().parse(data)
        return Stored(V1, kept['receipt'], kept['sig'], [], lib().canonical(kept['receipt']))
    if keys == ENVELOPE_KEYS:
        return read_envelope(data)
    refuse(f"a stored attestation holds exactly {' and '.join(V1_KEYS)}, or exactly payload, payloadType and "
           'signatures')


def read_envelope(data: bytes) -> Stored:
    """A stored DSSE envelope: what parse_envelope accepts (at most MAX_ENVELOPE), whose decoded payload is at most
    receipt.MAX_FILE, whose bytes are envelope() of its parts (one attestation has one byte form) and whose predicate
    passes the checker of wouf.receipt.v2, named here and not taken from the predicate's own schema field."""
    receipt = lib()
    found = parse_envelope(data)
    raw = payload(found.predicate)  # check_statement held the payload to be these bytes
    if pae(PAYLOAD_TYPE.encode('ascii'), raw) != found.pae:
        refuse('the payload is not the Statement of its predicate')
    if len(raw) > receipt.MAX_FILE:
        refuse(f'the payload is over {receipt.MAX_FILE // 1024} KiB')
    if data != envelope(raw, found.signatures):
        refuse(f'the envelope is not in its canonical form ({receipt.PROFILE}, one newline at the end)')
    receipt.check_receipt(found.predicate, receipt.SCHEMA_V2)
    return Stored(DSSE, found.predicate, None, found.signatures, found.pae)


def sign(body, key: str | None = None) -> bytes:
    """The stored bytes of a v2 body: its envelope with one entry, the team's signature. The body passes the checker
    of wouf.receipt.v2 first, and what is signed is the PAE of its Statement and nothing else, under the namespace
    receipt.NAMESPACE_V2 (teamlib.receipt.armored: the federation key, which only OpenSSH's tool opens). sig is the
    armored signature in base64; keyid is empty, since it is unsigned and means nothing. The result went through
    read, so nothing is signed that the reader would refuse."""
    receipt = lib()
    receipt.check_receipt(body, receipt.SCHEMA_V2)
    raw = payload(body)
    if len(raw) > receipt.MAX_FILE:
        refuse(f'the payload is over {receipt.MAX_FILE // 1024} KiB')
    armor = receipt.armored(pae(PAYLOAD_TYPE.encode('ascii'), raw), receipt.NAMESPACE_V2, key)
    data = envelope(raw, [{'keyid': '', 'sig': base64.b64encode(armor.encode('ascii')).decode('ascii')}])
    read(data)
    return data


def armor_of(entry: dict):
    """The armored signature a signatures entry holds, or None where its sig is no ASCII text. keyid is not read."""
    try:
        return base64.b64decode(entry['sig'], validate=True).decode('ascii')
    except (binascii.Error, ValueError):
        return None


def team_key(kept: Stored, signers, revoked=None, binary: str | None = None):
    """The fingerprint of the key that signed a stored attestation as its team, or None (receipt.signer_of: a plain
    Ed25519 line of the signers file for the body's team, valid at the body's time, not revoked). v1: its one
    signature over the canonical body, namespace receipt.NAMESPACE. DSSE: every entry is tried as a team signature
    over the PAE under receipt.NAMESPACE_V2, and exactly one must verify. An entry is the team's because it
    verified, never by its place or its keyid, which is not read, printed or compared."""
    receipt = lib()
    team, at = kept.body['team'], receipt.signature_time(kept.body)
    if kept.form == V1:
        return receipt.signer_of(kept.signed, kept.sig, team, receipt.NAMESPACE, at, signers, revoked, binary)
    found = [receipt.signer_of(kept.signed, armor_of(entry), team, receipt.NAMESPACE_V2, at, signers, revoked, binary)
             for entry in kept.signatures]
    found = [key for key in found if key]
    return found[0] if len(found) == 1 else None


def namespace_missing(kept: Stored, signers, binary: str | None = None) -> bool:
    """Whether a DSSE attestation that team_key refused carries exactly one entry that is a good signature over the
    PAE under receipt.NAMESPACE_V2 by a key the signers file lists for the team, valid at the body's time
    (receipt.listed). Then the one thing its line lacks is that namespace (DECISIONS 24). It explains a refusal and
    never softens one; a revoked key is not told apart here, so the caller asks only where no revocation file is in
    use."""
    receipt = lib()
    if kept.form != DSSE:
        return False
    team, at = kept.body['team'], receipt.signature_time(kept.body)
    return [receipt.listed(kept.signed, armor_of(entry), team, receipt.NAMESPACE_V2, at, signers, binary)
            for entry in kept.signatures].count(True) == 1


def human_key(kept: Stored, armor, principal: str, signers, revoked=None, binary: str | None = None):
    """The fingerprint of the key that made armor as a countersignature of a stored DSSE attestation, or None: one
    armored SSH signature over the bytes the team signed (the PAE), under NAMESPACE_HUMAN, by a key that a plain
    Ed25519 line of the signers file lists for principal (receipt.signer_of), not revoked. It is checked at the
    body's time, as the team's signature is: the time of a countersignature is recorded nowhere. A signature under
    the team's namespace is none, and one under this namespace is never the team's (team_key), so no entry is both.
    The fingerprint is the one OpenSSH's tool prints for the key that verified; a keyid is not read. This only
    verifies: nothing signs under NAMESPACE_HUMAN."""
    receipt = lib()
    if kept.form != DSSE:
        return None
    return receipt.signer_of(kept.signed, armor, principal, NAMESPACE_HUMAN, receipt.signature_time(kept.body),
                             signers, revoked, binary)


def countersigned(kept: Stored, armor: str) -> bytes:
    """The stored bytes of a DSSE attestation with one more signatures entry, armor (an armored SSH signature the
    caller checked with human_key): the payload and every entry as they were read, the new entry last with an empty
    keyid. The bytes come from envelope(), so the one byte form and the cap of MAX_ENVELOPE hold with the added
    entry too, and they went through read: the body and the signed bytes are the stored ones. Refused: a v1 file,
    which holds one signature, and a file that holds MAX_SIGNATURES entries already."""
    if kept.form != DSSE:
        refuse('only a DSSE attestation takes a countersignature')
    if len(kept.signatures) >= MAX_SIGNATURES:
        refuse(f'the attestation holds {MAX_SIGNATURES} signatures already: it takes no further entry')
    if type(armor) is not str or not lib().SIG.match(armor):
        refuse('a countersignature is one armored SSH signature')
    entries = [*kept.signatures, {'keyid': '', 'sig': base64.b64encode(armor.encode('ascii')).decode('ascii')}]
    data = envelope(payload(kept.body), entries)
    new = read(data)
    if (new.form, new.body, new.signed, new.signatures) != (DSSE, kept.body, kept.signed, entries):
        refuse('the countersigned attestation is not the stored one with one more entry')
    return data


def kept_for(sha: str) -> tuple:
    """(bytes, Stored) of the stored file of landed commit sha, read by read; refused where it is not there."""
    receipt = lib()
    if not re.fullmatch(r'[0-9a-f]{40}', sha):
        refuse('SHA must be 40 lowercase hex')
    path = team_dir() / 'receipts' / (sha + '.json')
    if path.is_symlink() or (path.exists() and not path.is_file()):
        refuse('stored attestation is not a plain file')
    try:
        with path.open('rb') as stream:
            data = stream.read(MAX_ENVELOPE + 1)
    except FileNotFoundError:
        raise receipt.Refused('no stored attestation for SHA') from None
    except OSError:
        raise receipt.Refused('cannot read stored attestation') from None
    kept = read(data)
    if kept.body['change']['landed'] != sha:
        refuse('attestation change.landed does not match SHA')
    return data, kept


def cmd_export(args):
    """A stored DSSE file is in-toto already and is printed as it is stored; a v1 file is printed as the Statement
    0.2.1 printed, byte for byte."""
    if not (len(args) == 2 and args[1] == '--in-toto' or
            len(args) == 4 and args[1] == '--in-toto' and args[2] == '--repo' and args[3]):
        die(USAGE)
    receipt = lib()
    sha = args[0]
    try:
        data, kept = kept_for(sha)
    except receipt.Refused as problem:
        die(f'attestation export: refused: {problem}', 1)
    if kept.form == DSSE:
        say(data.decode('ascii')[:-1])
        return 0
    statement = {'_type': 'https://in-toto.io/Statement/v1',
                 'subject': [{'name': kept.body['repo'], 'digest': {'gitCommit': sha}}],
                 'predicateType': 'https://wouf.dev/receipt/v1',
                 'predicate': {'receipt': kept.body, 'sig': kept.sig, 'namespace': receipt.NAMESPACE}}
    say(json.dumps(statement, sort_keys=True, separators=(',', ':'), ensure_ascii=True))
    return 0
