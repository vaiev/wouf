"""scripts/export_public.py: one public commit per landed change, each one's attestation checked by tree (T-66)."""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from tests.test_receipt import sample, sample_v2, keypair, public  # noqa: E402
from tests.test_verify import intoto  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "export_public.py"
TEAM = ROOT / ".agents" / "bin" / "team"
OWNER = "Owner Name <160801213+owner@users.noreply.github.com>"
DEV_AUTHOR = ("Dev Bot", "bot@dev.example")
TRAILERS = "\n\nCo-Authored-By: Claude <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_x\n"
DENIED = "internal-host-name"
# Built at run time, so this file holds no such value.
AWS = "AKIA" + "QWERTYUIOPASDFGH"
PRIVATE4 = ".".join(("10", "20", "0", "40"))
PRIVATE6 = ":".join(("fd12", "3456", "789a", "", "7"))
LINK6 = "fe80" + "::" + "1a2b:3cff:fe4d:5e6f"
SHORT6 = "fd12:3456" + "::"
ID6 = "fdab" + "::"


def setUpModule():
    isolate_wouf_env(secret_store=True)


def run_git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env={**os.environ, **(env or {})}).stdout.strip()


def fingerprint(key):
    return subprocess.check_output(["ssh-keygen", "-l", "-f", f"{key}.pub"], text=True).split()[1]


class Export(unittest.TestCase):
    """A development repository with a base commit A and three landed changes, a public repository whose main holds
    A's tree and receipts/allowed_signers, and a DSSE v2 attestation of each change signed with a throwaway team key."""

    def setUp(self):
        for tool in ("git", "ssh-keygen"):  # signing tests must not skip
            self.assertTrue(shutil.which(tool), f"needs {tool}")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.dev = self.init("dev")
        self.put(self.dev, {"README.md": "base\n", "tool.py": "print('a')\n"})
        self.base = self.commit(self.dev, "base")
        self.changes = []
        self.land({"tool.py": "print('b')\n"}, "feat: the first change (#11)")
        self.land({"docs.md": "words\n"}, "fix: the second change (#12)")
        self.land({"README.md": "base and more\n"}, "docs: the third change (#13)")
        self.public = self.init("public")
        self.put(self.public, {"README.md": "base\n", "tool.py": "print('a')\n"})
        self.key = keypair(self.dir / "key")
        self.put(self.public, {"receipts/allowed_signers":
                               f'werkstatt namespaces="wouf-receipt-v1,wouf-receipt-v2" {public(self.key)}\n'})
        self.tip = self.commit(self.public, "WOUF 0.0.1")
        self.receipts = self.dir / "receipts"
        self.receipts.mkdir()
        (self.receipts / ".lock").write_text("")  # team attest make keeps its lock in the store
        for commit in self.changes:
            self.attest(commit)
        self.deny = self.dir / "deny.txt"
        self.deny.write_text(f"# words that stay private\n{DENIED}\n")

    def init(self, name):
        repo = self.dir / name
        repo.mkdir()
        run_git(repo, "init", "-q", "-b", "main")
        run_git(repo, "config", "user.name", DEV_AUTHOR[0])
        run_git(repo, "config", "user.email", DEV_AUTHOR[1])
        return repo

    def put(self, repo, files):
        for name, content in files.items():
            path = repo / name
            if content is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

    def commit(self, repo, message):
        run_git(repo, "add", "-A")
        run_git(repo, "commit", "-qm", message)
        return run_git(repo, "rev-parse", "HEAD")

    def land(self, files, subject, body=TRAILERS):
        self.put(self.dev, files)
        self.changes.append(self.commit(self.dev, subject + body))
        return self.changes[-1]

    def attest(self, commit, tree=None, repo=None):
        parent = run_git(self.dev, "rev-parse", commit + "^")
        v1, body = sample(), sample_v2()
        for key in ("change", "gate"):
            body[key].update(v1[key])
        body["change"].update(base=parent, landed_parent=parent, reviewed=commit, landed=commit, files=1,
                              tree=tree or run_git(self.dev, "rev-parse", commit + "^{tree}"), merge="fast-forward",
                              base_tree=run_git(self.dev, "rev-parse", parent + "^{tree}"))
        body["gate"].update(head=commit, base=parent)
        body["reviews"] = v1["reviews"]
        body["reviews"]["rounds"][0].update(head=commit, approve_sha=commit[:12])
        body["runs"][1]["commit"] = commit
        if repo:
            body["repo"] = repo
        (self.receipts / f"{commit}.json").write_bytes(intoto.sign(body, str(self.key)))

    def export(self, *extra, deny=True, receipts=True, to=None):
        args = [sys.executable, str(SCRIPT), "--dev", str(self.dev), "--from", self.base, "--to", to or self.changes[-1],
                "--public", str(self.public), "--author", OWNER]
        if deny:
            args += ["--deny", str(self.deny)]
        if receipts:
            args += ["--receipts", str(self.receipts), "--key", fingerprint(self.key)]
        return subprocess.run(args + list(extra), capture_output=True, text=True)

    def state(self):
        """The public repository's refs and every object it holds."""
        refs = run_git(self.public, "for-each-ref", "--format=%(refname) %(objectname)")
        objects = sorted(p.name for p in (self.public / ".git" / "objects").rglob("*") if p.is_file())
        return refs, objects

    def assert_untouched(self, before, done, code):
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        self.assertEqual(self.state(), before)

    def new_commits(self):
        return run_git(self.public, "rev-list", "--reverse", f"{self.tip}..main").split()


class ExportTest(Export):
    def test_three_changes_become_three_public_commits_each_verified_by_tree(self):
        done = self.export()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        made = self.new_commits()
        self.assertEqual(len(made), 3)
        self.assertEqual(run_git(self.public, "rev-list", "--count", "main"), "4")
        name, mail = re.fullmatch(r"(.+) <(.+)>", OWNER).groups()
        for number, (public_commit, commit) in enumerate(zip(made, self.changes), 1):
            with self.subTest(change=number):
                self.assertEqual(run_git(self.public, "log", "-1", "--format=%an|%ae|%cn|%ce", public_commit),
                                 f"{name}|{mail}|{name}|{mail}")
                self.assertEqual(run_git(self.public, "log", "-1", "--format=%aI|%cI", public_commit),
                                 run_git(self.dev, "log", "-1", "--format=%aI|%cI", commit))
                subject = run_git(self.dev, "log", "-1", "--format=%s", commit)[:-len(" (#1N)")]
                self.assertEqual(run_git(self.public, "cat-file", "-p", public_commit).split("\n\n", 1)[1],
                                 f"{subject}\n\nSigned-off-by: {OWNER}")
                for path in ("README.md", "tool.py"):
                    self.assertEqual(run_git(self.public, "rev-parse", f"{public_commit}:{path}"),
                                     run_git(self.dev, "rev-parse", f"{commit}:{path}"))
                top = run_git(self.public, "ls-tree", "--name-only", public_commit).split("\n")
                self.assertEqual(sorted(top), sorted(run_git(self.dev, "ls-tree", "--name-only", commit).split("\n")
                                                     + ["receipts"]))
                held = run_git(self.public, "ls-tree", "--name-only", f"{public_commit}:receipts").split("\n")
                self.assertEqual(sorted(held), sorted(["allowed_signers"] + [f"{c}.json" for c in self.changes[:number]]))
                self.assertIn(f"verified-tree: {commit[:12]} -> public {public_commit[:12]}", done.stdout)
        history = run_git(self.public, "log", "--format=%an %ae %cn %ce%n%B", "main")
        for banned in ("Co-Authored-By", "Claude-Session", "(#"):
            self.assertNotIn(banned, history)
        self.assertEqual(set(re.findall(r"[\w.+-]+@[\w.-]+", history)) - {mail, DEV_AUTHOR[1]}, set())
        self.assertNotRegex(history.replace(DEV_AUTHOR[1], ""), r"noreply@(?!users\.noreply)|#\d")
        self.assertEqual(run_git(self.public, "tag", "-l"), "")
        self.assertIn(f"push origin {made[-1]}:refs/heads/main", done.stdout)
        self.assertIn(f"tag -a vX.Y.Z -m 'WOUF vX.Y.Z' {made[-1]}", done.stdout)
        self.assertIn("3 commits written onto main", done.stdout)

    def test_an_outsider_verifies_every_attestation_by_tree_in_a_fresh_clone(self):
        self.assertEqual(self.export().returncode, 0)
        clone = self.dir / "clone"
        subprocess.run(["git", "clone", "-q", "--no-local", str(self.public), str(clone)], check=True)
        team = self.dir / "team"
        team.mkdir()
        for public_commit, commit in zip(self.new_commits(), self.changes):
            done = subprocess.run([sys.executable, str(TEAM), "attest", "verify", str(clone / "receipts" / f"{commit}.json"),
                                   "--repo", str(clone), "--commit", public_commit, "--key", fingerprint(self.key),
                                   "--signers", str(clone / "receipts" / "allowed_signers")],
                                  capture_output=True, text=True, env={**os.environ, "WOUF_TEAM_DIR": str(team)})
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertTrue(done.stdout.splitlines()[-1].startswith("verified-tree " + public_commit), done.stdout)
            self.assertEqual(run_git(clone, "log", "--diff-filter=A", "--format=%H", "--", f"receipts/{commit}.json"),
                             public_commit)

    def test_dry_run_prints_the_plan_and_writes_nothing(self):
        before = self.state()
        done = self.export("--dry-run")
        self.assert_untouched(before, done, 0)
        plans = [line for line in done.stdout.splitlines() if line.startswith("plan: ")]
        self.assertEqual(len(plans), 3)
        for line, commit in zip(plans, self.changes):
            tree = run_git(self.dev, "rev-parse", commit + "^{tree}")
            self.assertIn(f"tree {tree[:12]}", line)
            self.assertNotIn("(#", line)
        self.assertIn("feat: the first change | ", plans[0])
        self.assertIn("attestations 3", plans[2])
        self.assertIn("nothing written", done.stdout)

    def test_without_receipts_the_commits_are_written_and_nothing_is_verified(self):
        done = self.export(receipts=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(len(self.new_commits()), 3)
        self.assertNotIn("verified-tree", done.stdout)
        self.assertEqual(run_git(self.public, "ls-tree", "--name-only", "main:receipts"), "allowed_signers")

    def test_an_attestation_outside_the_range_is_named_and_left_out(self):
        (self.receipts / ("b" * 40 + ".json")).write_text("{}")
        done = self.export()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(f"left out: {'b' * 40}.json", done.stdout)
        self.assertNotIn("b" * 40, run_git(self.public, "ls-tree", "-r", "--name-only", "main"))


class RefusalTest(Export):
    def test_without_deny_it_stops_and_says_why(self):
        before = self.state()
        done = self.export(deny=False)
        self.assert_untouched(before, done, 2)
        self.assertIn("--deny FILE is required", done.stderr)
        self.assertIn("host names", done.stderr)

    def test_a_deny_file_inside_a_repository_is_refused(self):
        inside = self.dev / "deny.txt"
        inside.write_text("other\n")
        before = self.state()
        done = self.export("--deny", str(inside))
        self.assert_untouched(before, done, 2)
        self.assertIn("outside", done.stderr)

    def test_a_leak_in_an_intermediate_tree_stops_before_anything_is_written(self):
        leaks = {"deny": (f"server {DENIED.upper()} here\n", DENIED.upper(), "--deny line 2"),
                 "key": (f"key = {AWS}\n", AWS, "key pattern AWS access key"),
                 "ipv4": (f"host {PRIVATE4}:22\n", PRIVATE4, "private or link-local IPv4 address"),
                 "ipv6 unique local": (f"via {PRIVATE6} now\n", PRIVATE6, "link-local or unique local IPv6 address"),
                 "ipv6 link-local": (f"via [{LINK6}]:80\n", LINK6, "link-local or unique local IPv6 address"),
                 "ipv4 ending a sentence": (f"the node is at {PRIVATE4}.\n", PRIVATE4,
                                            "private or link-local IPv4 address"),
                 "ipv6 prefix alone": (f"net {SHORT6} here\n", SHORT6, "link-local or unique local IPv6 address"),
                 "ipv6 global id in the first group": (f"net {ID6} here\n", ID6,
                                                       "link-local or unique local IPv6 address"),
                 "ipv4 after a dot": (f"node.{PRIVATE4} up\n", PRIVATE4, "private or link-local IPv4 address")}
        for name, (content, value, rule) in leaks.items():
            with self.subTest(leak=name):
                self.setUp()
                leaked = self.land({"notes/leak.txt": content}, "chore: a note (#14)")
                self.land({"notes/leak.txt": None}, "chore: the note removed (#15)")
                self.attest(self.changes[-1])
                before = self.state()
                done = self.export()
                self.assert_untouched(before, done, 1)
                self.assertIn(f"leak: {leaked[:12]} notes/leak.txt: {rule}", done.stderr)
                self.assertNotIn(value, done.stdout + done.stderr)

    def test_a_leak_in_a_subject_stops(self):
        self.land({"x.md": "x\n"}, f"fix: the {DENIED} case (#14)")
        before = self.state()
        done = self.export()
        self.assert_untouched(before, done, 1)
        self.assertIn(f"leak: {self.changes[-1][:12]} subject: --deny line 2", done.stderr)

    def test_a_deny_word_matches_in_any_case_also_beyond_ascii(self):
        self.deny.write_text("Zürich-Gateway\n")
        leaked = self.land({"notes.md": "via zÜRICH-gateway\n"}, "docs: notes (#14)")
        before = self.state()
        done = self.export()
        self.assert_untouched(before, done, 1)
        self.assertIn(f"leak: {leaked[:12]} notes.md: --deny line 1", done.stderr)

    def test_a_denied_word_in_a_file_or_folder_name_stops(self):
        leaked = self.land({f"hosts/{DENIED}/notes.md": "plain\n"}, "docs: notes (#14)")
        before = self.state()
        done = self.export()
        self.assert_untouched(before, done, 1)
        self.assertIn(f"leak: {leaked[:12]} path name: --deny line 2", done.stderr)
        self.assertNotIn(DENIED, done.stdout + done.stderr)

    def test_an_attestation_is_scanned_inside_its_envelope(self):
        self.attest(self.changes[1], repo=f"{DENIED}-repo")
        before = self.state()
        done = self.export()
        self.assert_untouched(before, done, 1)
        self.assertIn(f"leak: attestation {self.changes[1][:12]}: --deny line 2", done.stderr)

    def test_a_deny_word_beyond_ascii_is_found_in_an_attestation(self):
        self.deny.write_text("Zürich-gw\n")  # a signed body is ASCII only; a forged one escapes the umlaut
        payload = json.dumps({"repo": "zürich-GW-repo"}).encode()
        (self.receipts / f"{self.changes[1]}.json").write_text(json.dumps(
            {"payload": base64.b64encode(payload).decode(), "payloadType": "application/vnd.in-toto+json",
             "signatures": []}))
        before = self.state()
        done = self.export()
        self.assert_untouched(before, done, 1)
        self.assertIn(f"leak: attestation {self.changes[1][:12]}: --deny line 1", done.stderr)

    def test_base64_in_an_envelope_never_matches_a_deny_word(self):
        envelope = json.loads((self.receipts / f"{self.changes[0]}.json").read_text())
        plain = base64.b64decode(envelope["payload"]).decode().casefold()
        signature = envelope["signatures"][0]["sig"]
        word = next(envelope["payload"][at:at + 6] for at in range(len(envelope["payload"]))
                    if envelope["payload"][at:at + 6].isalpha() and envelope["payload"][at:at + 6].casefold() not in plain
                    and envelope["payload"][at:at + 6].casefold() not in signature.casefold())
        self.deny.write_text(word + "\n")
        done = self.export()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_subject_replaces_a_subject_the_export_cannot_take(self):
        named = self.land({"x.md": "x\n"}, "fix: follow-ups to #7 (#14)")
        self.attest(named)
        self.assertEqual(self.export("--dry-run").returncode, 1)
        refused = {f"{named}=still #7": (1, "names a pull request"),
                   f"{named}=by noreply@example.org": (1, "trailer or a noreply address"),
                   f"{named[:12]}=short id": (2, "--subject takes FULL_ID=TEXT"),
                   "nothing": (2, "--subject takes FULL_ID=TEXT"),
                   f"{named}=ok \x1b[2Jclear": (2, "--subject takes FULL_ID=TEXT"),
                   f"{named}=tab\there": (2, "--subject takes FULL_ID=TEXT")}
        for value, (code, reason) in refused.items():
            with self.subTest(value=value):
                before = self.state()
                done = self.export("--subject", value)
                self.assert_untouched(before, done, code)
                self.assertIn(reason, done.stderr)
        done = self.export("--subject", f"{named}=fix: follow-ups to the earlier change")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(run_git(self.public, "log", "-1", "--format=%s", "main"), "fix: follow-ups to the earlier change")

    def test_only_the_envelope_loses_its_base64_fields(self):
        payload = json.dumps({"payload": DENIED, "sig": DENIED, "predicate": {}}).encode()
        (self.receipts / f"{self.changes[1]}.json").write_text(json.dumps(
            {"payload": base64.b64encode(payload).decode(), "payloadType": "application/vnd.in-toto+json",
             "signatures": [{"keyid": "", "sig": "c2ln"}]}))
        before = self.state()
        done = self.export()
        self.assert_untouched(before, done, 1)
        self.assertIn(f"leak: attestation {self.changes[1][:12]}: --deny line 2", done.stderr)

    def test_a_trailer_in_the_first_paragraph_never_reaches_the_subject(self):
        self.land({"x.md": "x\n"}, "feat: thing (#14)\nCo-Authored-By: Claude <noreply@anthropic.com>", body="")
        done = self.export(receipts=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(run_git(self.public, "log", "-1", "--format=%B", "main"), f"feat: thing\n\nSigned-off-by: {OWNER}")
        for subject in ("feat: thing Co-Authored-By: Claude", "feat: a Claude-Session: x", "fix: by bot noreply@example.org"):
            with self.subTest(subject=subject):
                self.setUp()
                self.land({"x.md": "x\n"}, subject)
                before = self.state()
                done = self.export(receipts=False)
                self.assert_untouched(before, done, 1)
                self.assertIn("trailer", done.stderr)

    def test_a_development_tree_with_its_own_receipts_folder_is_refused(self):
        self.land({"receipts/x.json": "{}\n"}, "chore: receipts (#14)")
        before = self.state()
        done = self.export()
        self.assert_untouched(before, done, 2)
        self.assertIn("receipts/", done.stderr)

    def test_an_allow_file_inside_a_repository_is_refused(self):
        inside = self.dev / "allow.txt"
        inside.write_text("key pattern AWS access key: tests/fixture.py\n")
        before = self.state()
        done = self.export("--allow", str(inside))
        self.assert_untouched(before, done, 2)
        self.assertIn("outside", done.stderr)

    def test_public_examples_pass_the_scan(self):
        documentation = ".".join(("192", "0", "2", "7"))
        self.land({"doc.md": f"{documentation} 2001:db8::1 ::1 1.2.3.4.5 fe80 version 10.2 the nets fc00:: and fe80::/10\n"}, "docs: examples (#14)")
        self.attest(self.changes[-1])
        done = self.export()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_allow_lets_a_named_fixture_pass_and_nothing_else(self):
        leaked = self.land({"tests/fixture.py": f"KEY = '{AWS}'\n"}, "test: a fixture (#14)")
        self.attest(leaked)
        allow = self.dir / "allow.txt"
        allow.write_text("# test fixtures\nkey pattern AWS access key: tests/fixture.py\n")
        refused = self.export("--dry-run")
        self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
        done = self.export("--allow", str(allow), "--dry-run")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("allowed: tests/fixture.py: key pattern AWS access key", done.stdout)
        cases = {"another path": "key pattern AWS access key: tests/other.py\n",
                 "another rule": "private or link-local IPv4 address: tests/fixture.py\n"}
        for name, line in cases.items():
            with self.subTest(allow=name):
                allow.write_text(line)
                self.assertEqual(self.export("--allow", str(allow), "--dry-run").returncode, 1)
        allow.write_text("--deny line 2: tests/fixture.py\n")
        bad = self.export("--allow", str(allow), "--dry-run")
        self.assertEqual(bad.returncode, 2, bad.stdout + bad.stderr)
        self.assertIn("--allow line 1", bad.stderr)

    def test_a_subject_that_still_names_a_pull_request_is_refused(self):
        self.land({"x.md": "x\n"}, "fix: as in #7, the case (#14)")
        before = self.state()
        done = self.export()
        self.assert_untouched(before, done, 1)
        self.assertIn("names a pull request", done.stderr)

    def test_a_merge_commit_in_the_range_is_refused(self):
        run_git(self.dev, "checkout", "-q", "-b", "side", self.changes[0])
        side = self.land({"side.md": "side\n"}, "side")
        run_git(self.dev, "checkout", "-q", "main")
        run_git(self.dev, "merge", "-q", "--no-ff", "-m", "merge", side)
        before = self.state()
        done = self.export(to=run_git(self.dev, "rev-parse", "HEAD"))
        self.assert_untouched(before, done, 2)
        self.assertIn("2 parents", done.stderr)

    def test_a_public_tip_without_the_tree_of_from_is_refused(self):
        self.put(self.public, {"README.md": "other\n"})
        self.tip = self.commit(self.public, "drift")
        before = self.state()
        done = self.export()
        self.assert_untouched(before, done, 2)
        self.assertIn("does not hold the exported tree of --from", done.stderr)

    def test_from_not_an_ancestor_of_to_is_refused(self):
        run_git(self.dev, "checkout", "-q", "--orphan", "lone")
        lone = self.commit(self.dev, "lone")
        before = self.state()
        done = self.export(to=lone)
        self.assert_untouched(before, done, 2)
        self.assertIn("is not an ancestor of", done.stderr)

    def test_an_attestation_that_does_not_verify_leaves_the_branch_where_it_was(self):
        self.attest(self.changes[1], tree=run_git(self.dev, "rev-parse", self.base + "^{tree}"))
        refs = run_git(self.public, "for-each-ref", "--format=%(refname) %(objectname)")
        done = self.export()
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(f"attestation {self.changes[1][:12]} does not verify", done.stderr)
        self.assertEqual(run_git(self.public, "for-each-ref", "--format=%(refname) %(objectname)"), refs)

    def test_another_key_is_refused(self):
        other = keypair(self.dir / "other")
        done = self.export("--key", fingerprint(other))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(self.new_commits(), [])

    def test_an_attestation_already_public_is_refused(self):
        self.put(self.public, {f"receipts/{self.changes[0]}.json": "{}"})
        self.tip = self.commit(self.public, "early")
        before = self.state()
        done = self.export()
        self.assert_untouched(before, done, 2)
        self.assertIn("public already", done.stderr)

    def test_a_bad_author_or_key_is_a_usage_error(self):
        for args in (("--author", "no mail"), ("--key", "SHA256:short")):
            with self.subTest(args=args):
                before = self.state()
                self.assert_untouched(before, self.export(*args), 2)


if __name__ == "__main__":
    unittest.main()
