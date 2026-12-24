"""The install page (T-65): docs/guide/install.md is the one description of how to install WOUF. Its commands are
run here against a local signed release (the fixture of tests/test_install_sh.py: this working tree's pack, a
throwaway key, nothing downloaded), and its fingerprint line is compared with .agents/release_signers."""
from __future__ import annotations

import os
from pathlib import Path
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_install_sh as fixture  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/guide/install.md"
# Shown while .agents/release_signers holds no key line; with a key, the fingerprint itself stands in its place.
PLACEHOLDER = "The release key's fingerprint is not published yet: no release before 0.2.6 is signed."
# Where the fingerprint (or the placeholder) must stand.
SHOWN_IN = ("docs/guide/install.md", "site/docs-install.html", "site/docs-install.md", "README.md")
FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
NETWORK = ("curl ", "sh install.sh ")  # a line that downloads; everything else runs here


def blocks(text: str) -> list:
    return re.findall(r"^```bash\n(.*?)^```$", text, re.S | re.M)


def key_lines() -> list:
    return [line for line in (ROOT / ".agents/release_signers").read_text().splitlines()
            if line.strip() and not line.startswith("#")]


def in_terminal(argv: list, cwd: Path, env: dict, seconds: float = 120) -> tuple:
    """Run argv on a terminal of its own and press Enter at every question: (exit status, output)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        os.execvpe(argv[0], argv, env)
    out, deadline = b"", time.monotonic() + seconds
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([fd], [], [], 0.5)
            if not ready:
                os.write(fd, b"\n")
                continue
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            out += data
    finally:
        os.close(fd)
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), out.decode("utf-8", "replace")


class PageTextTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = PAGE.read_text(encoding="utf-8")

    def test_it_names_what_you_need_and_the_five_steps(self) -> None:
        for needed in ("Linux or macOS", "WSL 2", "`python3` 3.9 or newer", "`git`", "`ssh-keygen`",
                       "SHA256SUMS.sig", "ssh-keygen -Y verify", "| sha256sum -c -",
                       "team init my-project", ".agents/bin/team setup", "sh install.sh my-project"):
            self.assertIn(needed, self.text, needed)

    def test_every_place_downloads_the_installer_of_the_newest_release(self) -> None:
        # A stranger pastes the line as it stands: no X.Y.Z to look up first (T-79).
        line = "curl -fLO https://github.com/vaiev/wouf/releases/latest/download/install.sh"
        for name in ("docs/guide/install.md", "README.md", "INSTALL.md", "install.sh"):
            with self.subTest(place=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                self.assertEqual(text.count(line), 1)
                self.assertNotIn("vX.Y.Z/install.sh", text)
        for name in ("docs/guide/install.md", "README.md"):
            self.assertIn('"WOUF, finish the setup."', (ROOT / name).read_text(encoding="utf-8"), name)

    def test_no_command_pipes_a_download_into_a_shell(self) -> None:
        for block in blocks(self.text):
            for line in block.splitlines():
                self.assertNotRegex(line, r"\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b", line)
        self.assertIn("never pipe a download into a shell", self.text)

    def test_it_says_what_the_check_proves_and_what_not(self) -> None:
        for sentence in ("It proves that the release key signed exactly these digests and that the files you "
                         "downloaded have them.",
                         "It does not prove that the code is safe.",
                         "A first install has no earlier key to go by. It trusts the fingerprint you compared."):
            self.assertIn(sentence, self.text, sentence)

    def test_the_check_by_hand_asks_for_the_fingerprint_comparison_and_one_archive(self) -> None:
        # A good signature by the key in your own file says nothing until that key's fingerprint is compared.
        by_hand = self.text.split("## Check by hand", 1)[1].split("\n## ", 1)[0]
        for needed in ("Make a new, empty folder", "between the quotes after `SIGNERS=`", "`.agents/release_signers` at the release tag",
                       '`Good "wouf-release" signature for NAME with ED25519 key SHA256:...`',
                       'Compare the fingerprint it prints with the one under "The release key" above, and stop if '
                       "they differ.", "`wouf-X.Y.Z.tar.gz: OK`"):
            self.assertIn(needed, by_hand, needed)
        self.assertNotIn("--ignore-missing", self.text)  # it passes on any other listed file that is there
        self.assertIn("wouf.dev and the text of the release tag on GitHub", self.text)
        self.assertIn("An older signed release still passes the check.", self.text)
        agent = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
        self.assertIn("do not compare the fingerprint for them", agent)

    def test_the_sentence_for_an_agent_cli_stands_once_under_its_heading(self) -> None:
        self.assertEqual(self.text.count("Set up the agent team from"), 1)
        section = self.text.split("## With your agent CLI", 1)[1].split("\n## ", 1)[0]
        self.assertIn("Set up the agent team from <https://github.com/vaiev/wouf/blob/main/INSTALL.md> in this "
                      "folder.", section)
        self.assertIn("The agent runs the same commands from `INSTALL.md`", section)

    def test_where_the_bots_run_is_stated_as_everywhere(self) -> None:
        self.assertIn("On Linux, `bwrap` is the mode WOUF's own team runs. Container mode is tested with Docker "
                      "and a stand-in agent CLI. `host` mode has no sandbox and is for trying things out.", self.text)
        needs = self.text.split("## What you need", 1)[1].split("\n## ", 1)[0]
        self.assertNotRegex(needs, r"(?i)docker|podman|container")


class LinksTest(unittest.TestCase):
    def test_the_other_pages_link_to_the_install_page_and_repeat_no_step(self) -> None:
        for name in ("getting-started.md", "first-ten-minutes.md"):
            with self.subTest(page=name):
                text = (ROOT / "docs/guide" / name).read_text(encoding="utf-8")
                self.assertIn("](install.md", text)
                self.assertNotIn("Set up the agent team from", text)  # the sentence stands once, on the page
                for step in ("install.sh", "team init", "SHA256SUMS", "ssh-keygen -Y"):
                    self.assertNotIn(step, text, step)

    def test_the_home_page_and_install_md_link_to_the_page(self) -> None:
        self.assertIn('<a href="docs-install.html">', (ROOT / "site/index.html").read_text(encoding="utf-8"))
        self.assertIn("(docs/guide/install.md)", (ROOT / "INSTALL.md").read_text(encoding="utf-8"))
        self.assertIn("(docs/guide/install.md)", (ROOT / "README.md").read_text(encoding="utf-8"))

    def test_no_guide_page_calls_a_container_engine_a_requirement(self) -> None:
        # The sections that say what you need; a container engine is one of three places bots can run, never a need.
        self.assertNotIn("Requirements: an agent CLI", (ROOT / "README.md").read_text(encoding="utf-8"))
        step3 = (ROOT / "INSTALL.md").read_text(encoding="utf-8").split("## 3. Check the requirements", 1)[1]
        self.assertIn("none of the three places is a requirement", step3.split("\n## ", 1)[0])
        for name, heading in (("docs/guide/install.md", "## What you need"),
                              ("docs/guide/getting-started.md", "## Install it"),
                              ("docs/guide/first-ten-minutes.md", "## Before you start"), ("README.md", "## Install")):
            with self.subTest(page=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                section = text.split(heading, 1)[1].split("\n## ", 1)[0]
                self.assertNotRegex(section, r"(?i)docker|podman|container|orbstack|colima")


class FingerprintTest(unittest.TestCase):
    def test_every_place_shows_the_fingerprint_of_the_release_signers_file(self) -> None:
        lines = key_lines()
        with tempfile.TemporaryDirectory() as tmp:
            wanted = []
            for number, line in enumerate(lines):
                pub = Path(tmp) / f"{number}.pub"
                pub.write_text(" ".join(line.split()[-2:]) + "\n")
                done = subprocess.run(["ssh-keygen", "-l", "-E", "sha256", "-f", str(pub)], capture_output=True,
                                      text=True, check=True)
                wanted.append(done.stdout.split()[1])
        for name in SHOWN_IN:
            with self.subTest(place=name):
                text = (ROOT / name).read_text(encoding="utf-8").replace("&#x27;", "'").replace("&#39;", "'")
                if name == "README.md":  # its attestation samples show team keys: only the Install section counts
                    text = text.split("\n## Install\n", 1)[1].split("\n## ", 1)[0]
                    self.assertLessEqual(len(text.strip().splitlines()), 15)
                shown = set(FINGERPRINT.findall(text))
                self.assertEqual(sorted(shown), sorted(wanted))
                self.assertEqual(text.count(PLACEHOLDER), 0 if wanted else 1)


@unittest.skipUnless(shutil.which("ssh-keygen"), "needs ssh-keygen")
class PageCommandsTest(unittest.TestCase):
    """Every command line of the page's bash blocks that downloads nothing, run in order in one folder that holds a
    local release, as a reader would after the downloads."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.base = Path(tempfile.mkdtemp(prefix="wouf-install-docs-"))
        cls.owner = fixture.key(cls.base, "owner")
        cls.repo = fixture.release_repo(cls.base, [fixture.signer_line("owner", cls.owner)])
        cls.version, cls.files = fixture.release_pack.build_files(cls.repo, "HEAD")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.base, ignore_errors=True)

    def test_the_commands_of_the_page_end_with_exit_0(self) -> None:
        work = Path(tempfile.mkdtemp(prefix="wouf-install-docs-run-"))
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        for name, data in self.files.items():
            (work / name).write_bytes(data)
        fixture.sign(work, self.owner)
        (work / "release_signers").write_text(fixture.signer_line("owner", self.owner) + "\n")
        env = {"PATH": os.environ["PATH"], "HOME": str(work), "TERM": "dumb"}
        ran, skipped, setup = [], [], []
        for block in blocks(PAGE.read_text(encoding="utf-8")):
            for line in block.splitlines():
                if line.startswith(NETWORK):
                    skipped.append(line)
                    continue
                command = line.replace("X.Y.Z", self.version).replace("-I NAME", "-I owner")
                if "team setup" in command:
                    setup.append(command)
                    continue
                done = subprocess.run(["sh", "-c", command], cwd=work, env=env, capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, f"{command}\n{done.stdout}{done.stderr}")
                if command.startswith("ssh-keygen -Y verify"):
                    self.assertIn(f'Good "wouf-release" signature for owner with ED25519 key '
                                  f"{fixture.fingerprint(self.owner)}", done.stdout)
                if "sha256sum -c" in command:
                    self.assertEqual(done.stdout.strip(), f"wouf-{self.version}.tar.gz: OK")
                ran.append(line)
        # the page's own two ways meet here: the short form's last line is the by-hand way's next step
        self.assertEqual(len(skipped), 5, skipped)
        self.assertEqual(len(ran), 5, ran)
        self.assertEqual(setup, ["cd my-project && .agents/bin/team setup"])
        self.assertTrue((work / "my-project/.agents/START.md").is_file())
        # team setup needs a terminal, and its last step, team doctor, a key and an agent CLI to end with 0: here it
        # must ask its questions, take the defaults and reach the doctor's list of what is still missing.
        status, out = in_terminal(["sh", "-c", setup[0]], work, env)
        self.assertIn(status, (0, 1), out)
        self.assertRegex(out, r"(?m)^ok   git\r?$")
        self.assertRegex(out, r"all good|item\(s\) to fix")
        self.assertNotIn("Traceback", out)


if __name__ == "__main__":
    unittest.main()
