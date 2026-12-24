# Releasing: the files of a release and their signature

This page is for the owner of the repository. It says how the files of a release are made, who signs them and what the signature does and does not prove. Agents build and check; only the owner signs.

## The files

A release has these files, all made from the tagged commit:

| File | What it is |
|---|---|
| `wouf-X.Y.Z.tar.gz` | the pack: `.agents/`, `INSTALL.md`, `LICENSE`, `NOTICE`, and `install.sh` once the commit has one, below `wouf-X.Y.Z/` |
| `wouf-verify.py` | the verifier in one file, `verifier/wouf-verify.py` at that commit |
| `install.sh` | once the commit has one: the installer with its two placeholder lines written, `VERSION=X.Y.Z` and `SIGNERS='...'` from the key lines of `.agents/release_signers` at that commit; build refuses while that file holds no key |
| `SHA256SUMS` | one line for each of these, and one for `wouf-X.Y.Z.tar`, the archive unpacked by gzip |
| `SHA256SUMS.sig` | the owner's signature over `SHA256SUMS`, namespace `wouf-release` |

The line for `wouf-X.Y.Z.tar` ties the download to the public history. Anyone with the tagged commit can make that tar and compare its digest, without the release files:

```bash
git -c core.autocrlf=false -c core.eol=lf -c tar.umask=0022 archive --format=tar \
  --prefix=wouf-X.Y.Z/ vX.Y.Z -- .agents INSTALL.md LICENSE NOTICE | sha256sum
```

A commit that has an `install.sh` names it too, after `NOTICE`. `sha256sum --ignore-missing -c SHA256SUMS` checks the downloaded files against their lines; without `--ignore-missing` it reports the `.tar` line as a file it cannot open and ends with an error, because that file is not part of a release.

## The release key

The key that signs releases is the owner's own. It is not the team's signing key: the lead, an agent, can make the team key sign, and a release must not depend on an agent.

- Make it on a computer no agent runs on, or on a hardware token, with a passphrase: `ssh-keygen -t ed25519 -f wouf-release -C wouf-release`. For a token: `-t ed25519-sk`.
- Add its public half as one line to `.agents/release_signers`: `NAME namespaces="wouf-release" ssh-ed25519 KEY`. This file ships in the pack.
- Publish the fingerprint (`ssh-keygen -l -f wouf-release.pub`) where people can compare it: in the README, on the website and in the text of the release tag. Two hosts are better than one; neither is proof.

## The steps

1. Build from the tagged commit of the public repository. Any checkout will do, and an agent may run this for a first look: it reads no key.

   ```bash
   python3 scripts/release_pack.py build --commit vX.Y.Z --out release-X.Y.Z
   ```

   The build reads its own archive back and stops unless it holds exactly the pack files of the commit, each with the bytes and the mode of its blob. A git attribute or filter that would change or drop a file ends the build with `refused:`.

2. On the signing computer, a computer no agent runs on, run step 1 again in a clone of your own of the public repository, and sign that folder, not one an agent or another computer handed you: whoever builds the folder chooses its content, the verifier's line included. If a folder was built elsewhere first, compare the two `SHA256SUMS` files: they are the same, or only the `.tar.gz` line differs (another zlib packs differently; the `.tar` line and the verifier's line never differ). Any other difference means the other folder is not the public commit.

3. Sign there. This writes `SHA256SUMS.sig` next to the file.

   ```bash
   ssh-keygen -Y sign -f wouf-release -n wouf-release release-X.Y.Z/SHA256SUMS
   ```

4. Check what you are about to upload, in a checkout of the tagged commit, so that `.agents/release_signers` is the file that ships in this release:

   ```bash
   python3 scripts/release_pack.py check release-X.Y.Z --signers .agents/release_signers
   ```

   The last line starts `verified-release X.Y.Z` and names the key's fingerprint. Anything else ends `refused: <reason>`. The check runs on Linux, macOS or WSL: it opens every file without following a link, and a system without `os.O_NOFOLLOW` or `os.O_NONBLOCK` (Windows) cannot, so there the check ends `refused:` and says so.

5. Upload the five files to the release: the archive, `wouf-verify.py`, `install.sh`, `SHA256SUMS` and `SHA256SUMS.sig` (four for a commit without `install.sh`). Mark the release as the latest one: the README and the install page download `install.sh` from `releases/latest/download/`, which answers only for the release GitHub calls latest. Check that this address gives you the `install.sh` you uploaded.

## The public history

The public repository gets one commit for each change that landed on the development branch, not one for each release. `scripts/export_public.py` writes them; it never pushes, tags or signs. Run it first with `--dry-run`, which prints one line per commit and writes nothing, then without:

```bash
python3 scripts/export_public.py --dev ../wouf-dev --from DEV_COMMIT_OF_LAST_RELEASE --to DEV_RELEASE_COMMIT \
  --public ../wouf --author 'NAME <MAIL>' --deny ~/wouf-deny.txt --allow ~/wouf-allow.txt \
  --receipts ATTESTATIONS --key SHA256:TEAM_KEY_FINGERPRINT --dry-run
```

- Each public commit has the tree of its development commit and a top-level `receipts/` that holds the public tip's files and every attestation of `--receipts` up to that change. Its author and committer are `--author`, its dates those of the development commit, its message the first line of the development message without a trailing `(#N)` and one `Signed-off-by` line. The body and every other trailer are dropped. A subject that still names a pull request (`#N`) or holds a trailer or a `noreply@` address stops the export; `--subject FULL_ID=TEXT` gives that commit another subject, checked the same way.
- Before anything is written, a leak scan reads every blob of every tree in the range, also files a later change removed, every path name, every subject and every attestation of `--receipts`, as stored and with its DSSE payload decoded: the key patterns of the pack, private, shared and link-local addresses, and each line of `--deny` in any case. The deny list names the host names, account names and words that stay private. `--allow` lines `RULE: PATH` let a test fixture's content through: one line lets every value of that rule in that file through, so read the file before you add its line, and keep the list short. Both lists lie outside both repositories, where no landed change can edit them. One finding ends exit 1, names the commit, the path and the rule but never the value, and leaves the public repository unchanged.
- The attestations are published as they are. They name the pull request (`change.pr`), the runners and models, the repository label and the hosts the runs reached; the deny list is where a name among them that must stay private goes.
- With `--receipts` the script runs `team attest verify` on every attestation against its public commit. Only when each ends `verified-tree` does it move the branch; otherwise the branch stays where it was, and the objects already written stay unreferenced until `git gc`.
- It prints the push and the tag command. Check the new commits, push, and before you tag, start `docs-ci` by hand on the public `main` (Actions, docs-ci, Run workflow, which is its `workflow_dispatch` trigger) and wait until every job is green. The workflow never runs after a push, so nothing else tests the pushed commits there; a release tag cannot move, so a red job found later means a new release; and only GitHub's own runners, which the public repository uses, run the container tests with Docker. Then tag the last one, then build and sign the release files from that tag as in the steps above.

What an outsider can check: for each published attestation, the commit that adds `receipts/<L>.json` has the tree the team signed for the change L (`git log --diff-filter=A --format=%H -- receipts/<L>.json` finds it, `team attest verify receipts/<L>.json --commit <that commit> --key SHA256:...` ends `verified-tree`; see `docs/RECEIPTS.md`, case B). What still rests on trust: the development history, its pull requests and reviews stay private; the public commit proves the tree, not who typed it; its author is the owner who published it, not the writer; a change that landed without an attestation has a public commit and nothing to check it against.

## What a check proves, and what not

- It proves that the key in the signers file signed exactly these digests, and that the files here have them. A file changed on the way, on a mirror or at the host fails the check.
- It does not prove that the code is safe. It says who published the bytes.
- A first install has no earlier signers file to go by. It trusts the fingerprint a person compared, or it trusts nothing.
- A stolen release key signs anything. There is no revocation short of a new release whose signers file leaves the key out, and a team only gets that file by installing a release.
- A host can keep a newer release back. A signature does not show that a release is the latest.
- The gzip bytes can differ between zlib versions, so a rebuilt `.tar.gz` may not match its line. The script writes the gzip header itself, so the Python version does not change them. The `.tar` line does not depend on zlib, which is why it is listed.
- The `git archive` command above sets the three settings that most often change its output (line ends twice, the mode mask). Git attributes and filters change it too: `export-ignore`, `export-subst`, a line-end rule or a smudge filter, in the commit or in the settings of the computer that runs it. The build refuses where one of them changes a pack file. Someone who makes the `.tar` line by hand on a computer with such settings gets another digest, and the fault is then in their settings, not in the release.
- A check reads the signers file, `SHA256SUMS` and its signature only up to 64 KiB each, and no other file beyond 64 MiB.
