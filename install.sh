#!/bin/sh
# WOUF install: download this script, read it, then run it. Never pipe it into a shell.
#
#   curl -fLO https://github.com/vaiev/wouf/releases/latest/download/install.sh
#   less install.sh
#   sh install.sh [DIR]
#
# It installs the one release written below (VERSION) into DIR (default: this folder). Before anything is unpacked
# it checks, in this order: the signature over SHA256SUMS (ssh-keygen -Y verify, namespace wouf-release) by a key
# written below (SIGNERS), then the SHA-256 of wouf-VERSION.tar.gz against its line in SHA256SUMS. Any mismatch stops
# it with a last line "refused: <reason>" and exit 1; DIR stays as it was. It then shows the signer's fingerprint,
# asks before it installs, unpacks into a temporary folder it removes on every exit, and runs that release's
# ".agents/bin/team init DIR". It writes nothing else.
#
#   sh install.sh --from FOLDER [DIR]   the same from the three release files in FOLDER, without a download
#   sh install.sh --yes [DIR]           no question (also where no terminal is)
#
# Needs: ssh-keygen, tar with gzip, python3 3.9 or later, sha256sum or shasum; curl for the download if it is there
# (else python3 fetches the files, by the same rules: https only, redirects too, at most 64 MiB a file).
# Stated limit: whoever can change this file can change the key below. Compare the fingerprint it prints with the
# ones the publisher shows in the README, on wouf.dev and in the text of the release tag before you answer y.
#
# The two lines below are written by scripts/release_pack.py build; the copy in the repository is not a release.
VERSION=unreleased
SIGNERS=''

NAMESPACE=wouf-release
RELEASES=${WOUF_RELEASE_URL:-https://github.com/vaiev/wouf/releases/download}

say() { printf '%s\n' "$*"; }
refuse() { say "refused: $*" >&2; exit 1; }
stop() { say "$*" >&2; exit 2; }
have() { command -v "$1" >/dev/null 2>&1; }

case $VERSION in
  ''|*[!0-9.]*|.*|*.|*..*) stop "this copy is not a release: take install.sh from the release page" ;;
esac
[ -n "$SIGNERS" ] || stop "this copy is not a release: take install.sh from the release page"

FROM=
YES=
DIR=
while [ $# -gt 0 ]; do
  case $1 in
    --from) [ $# -ge 2 ] || stop "usage: sh install.sh [--from FOLDER] [--yes] [DIR]"; FROM=$2; shift 2 ;;
    --yes) YES=1; shift ;;
    -*) stop "usage: sh install.sh [--from FOLDER] [--yes] [DIR]" ;;
    *) [ -z "$DIR" ] || stop "usage: sh install.sh [--from FOLDER] [--yes] [DIR]"; DIR=$1; shift ;;
  esac
done
DIR=${DIR:-.}
if [ -e "$DIR/.agents/START.md" ] || [ -e "$DIR/.agents/team/.pack-files" ]; then
  say "this folder has the team: use .agents/bin/team update there" >&2; exit 1
fi

# ---- the tools, each named on its own when missing
for tool in ssh-keygen tar gzip python3 mktemp; do
  have "$tool" || stop "missing tool: $tool"
done
if have sha256sum; then SUM=sha256sum; elif have shasum; then SUM='shasum -a 256'; else
  stop "missing tool: sha256sum or shasum"
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null || stop "missing tool: python3 3.9 or later"

TMP=$(mktemp -d "${TMPDIR:-/tmp}/wouf-install.XXXXXX") || stop "cannot make a temporary folder"
trap 'rm -rf "$TMP"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 131' QUIT
trap 'exit 141' PIPE
trap 'exit 143' TERM
ARCHIVE=wouf-$VERSION.tar.gz

# ---- the three release files, into the temporary folder
LIMIT=67108864
# A redirect must keep to the same rule as the address: https, or plain http only to localhost (curl follows none
# there, since --proto-redir cannot name a host); no name or password.
fetch() {
  case $RELEASES in
    *@*) refuse "download: the release address must hold no name or password" ;;
    https://*) proto='=https' hops=10 ;;
    http://localhost:*|http://localhost/*) proto='=http' hops=0 ;;
    *) refuse "download: the release host must use https" ;;
  esac
  if have curl; then
    curl -fsSL --proto "$proto" --proto-redir "$proto" --max-redirs "$hops" --max-filesize "$LIMIT" -o "$TMP/$1" \
      "$RELEASES/v$VERSION/$1" 2>/dev/null || return 1
  else
    python3 -I -c '
import sys, urllib.parse, urllib.request
url, out, scheme, limit = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
def allowed(address):
    parts = urllib.parse.urlsplit(address)
    return "@" not in parts.netloc and (parts.scheme == "https" or (scheme == "=http" and parts.scheme == "http"
                                                                     and parts.hostname == "localhost"))
class Rules(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl):
            raise OSError("redirect refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)
try:
    with urllib.request.build_opener(Rules).open(url, timeout=60) as answer, open(out, "wb") as target:
        data = answer.read(limit + 1)
        if len(data) > limit:
            sys.exit(1)
        target.write(data)
except Exception:
    sys.exit(1)
' "$RELEASES/v$VERSION/$1" "$TMP/$1" "$proto" "$LIMIT" 2>/dev/null || return 1
  fi
  size=$(wc -c < "$TMP/$1") && [ $size -le "$LIMIT" ]
}
for name in SHA256SUMS SHA256SUMS.sig "$ARCHIVE"; do
  if [ -n "$FROM" ]; then
    [ -f "$FROM/$name" ] && [ ! -L "$FROM/$name" ] || refuse "$name: not in $FROM as a plain file"
    cp -- "$FROM/$name" "$TMP/$name" || refuse "$name: cannot be read"
  else
    fetch "$name" || refuse "download: $name could not be fetched"
  fi
done

# ---- first the signature, then the digest; nothing is unpacked before both hold
printf '%s\n' "$SIGNERS" > "$TMP/signers"
FINGERPRINT=
SIGNER=
set -f
for name in $(printf '%s\n' "$SIGNERS" | cut -d' ' -f1); do
  if out=$(ssh-keygen -Y verify -f "$TMP/signers" -I "$name" -n "$NAMESPACE" -s "$TMP/SHA256SUMS.sig" \
      < "$TMP/SHA256SUMS" 2>/dev/null); then
    FINGERPRINT=$(printf '%s\n' "$out" | sed -n 's/.*\(SHA256:[A-Za-z0-9+/]\{43\}\).*/\1/p' | head -n 1)
    [ -n "$FINGERPRINT" ] && SIGNER=$name && break
  fi
done
set +f
[ -n "$SIGNER" ] || refuse "signature: SHA256SUMS is not signed by the key in this script"

pattern="^[0-9a-f]\{64\}  $(printf '%s' "$ARCHIVE" | sed 's/\./\\./g')\$"
[ "$(grep -c "$pattern" "$TMP/SHA256SUMS")" = 1 ] || refuse "sums: SHA256SUMS has no single line for $ARCHIVE"
want=$(grep "$pattern" "$TMP/SHA256SUMS" | cut -c1-64)
have_sum=$(cd "$TMP" && $SUM "$ARCHIVE" | cut -c1-64)
[ "$want" = "$have_sum" ] || refuse "digest: $ARCHIVE is not the file SHA256SUMS lists"

# ---- the human compares the key, then says yes
say "WOUF $VERSION: SHA256SUMS signed by $SIGNER ($FINGERPRINT), $ARCHIVE has its digest."
say "Compare that fingerprint with the one in the README, on wouf.dev and in the text of tag v$VERSION."
if [ -z "$YES" ]; then
  [ -t 0 ] || stop "no terminal to ask: read the lines above, then run again with --yes"
  printf 'Install WOUF %s into %s? [y/N] ' "$VERSION" "$DIR"
  read -r answer || answer=
  case $answer in y|Y|yes|Yes) ;; *) say "Not installed."; exit 1 ;; esac
fi

# ---- unpack into the temporary folder, then team init writes below DIR
mkdir "$TMP/pack" && tar -xzof "$TMP/$ARCHIVE" -C "$TMP/pack" || refuse "archive: $ARCHIVE does not unpack"
[ -f "$TMP/pack/wouf-$VERSION/.agents/bin/team" ] || refuse "archive: no wouf-$VERSION/.agents/bin/team"
[ -d "$DIR" ] || mkdir "$DIR" || stop "cannot make $DIR"
python3 -I "$TMP/pack/wouf-$VERSION/.agents/bin/team" init "$DIR"
