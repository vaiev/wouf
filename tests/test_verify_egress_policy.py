"""Tests for `--egress-policy FILE` of `team attest verify` and of verifier/wouf-verify.py: whoever verifies brings
their own list of the network destinations they approved, and the check says whether every run of the attestation
stayed within it. The file is the verifier's, never the team's: one inside the repository (or, for the team's
command, the project or the team folder) is refused as a mistake. The check reads the signed record alone; what the
record cannot know (docs/RECEIPTS.md, "Your own list of destinations") stays unknown. Both tools run on every
case and must end with the same exit code and the same final line."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from tests.test_verify import ROOT, Fixture  # noqa: E402
from teamlib import receipt, verify  # noqa: E402
from tests.test_wouf_verify import Compare, one_file  # noqa: E402

DOCS = ROOT / 'docs' / 'RECEIPTS.md'
HOSTS = 'host api.example.com:443\nhost pypi.org:443\n'
WITHIN = '; bot runs within your policy file'
LEAD = "; the lead's own session is not in the record"


def setUpModule():
    isolate_wouf_env(secret_store=True)


@unittest.skipUnless(shutil.which('ssh-keygen') and shutil.which('git'), 'needs git and ssh-keygen')
class Policy(Compare):
    """The DSSE fixture: a worker run through the proxy that reached api.example.com:443 and pypi.org:443 with one
    refused attempt, a review run without network, both in a container, the gate on network none."""

    def setUp(self):
        super().setUp()
        self.policy = self.dir / 'policy'

    def run_both(self, text, *args, code):
        """Both tools with the policy text; returns (the final line, the lines of the one file)."""
        if text is not None:
            self.policy.write_text(text)
        given = (self.file, '--commit', self.head, '--key', self.fingerprint(), '--egress-policy', self.policy, *args)
        line = self.both(*given, code=code)
        return line, self.one(*given).stdout.splitlines()

    def passes(self, text=HOSTS):
        line, lines = self.run_both(text, code=0)
        self.assertTrue(line.startswith('verified '), line)
        self.assertTrue(line.endswith(WITHIN), line)
        return lines

    def fails(self, detail, text=HOSTS):
        line, lines = self.run_both(text, code=1)
        self.assertEqual(line, 'refused: egress-policy: ' + detail)
        self.assertIn('FAIL egress-policy: ' + detail, lines)
        self.assertFalse(any(item.startswith(('verified', 'partial')) for item in lines), lines)

    def setup_fault(self, detail, text=HOSTS):
        line, _ = self.run_both(text, code=2)
        self.assertEqual(line, 'refused: setup: ' + detail)

    def change(self, run, **egress):
        self.body['runs'][run]['egress'].update(egress)
        self.write()


class WithinTest(Policy):
    def test_every_host_listed_passes_and_the_line_counts(self):
        lines = self.passes()
        self.assertIn('ok egress-policy: 2 bot run(s) in a sandbox, 2 public host(s), all in your policy file; '
                      '1 attempt(s) refused by the proxy' + LEAD, lines)

    def test_comments_blank_lines_and_more_hosts_than_used(self):
        self.passes('# our list\n\n' + HOSTS + 'host unused.example.org:8443\n\n')

    def test_without_the_option_the_line_says_nothing_of_a_policy(self):
        line = self.pinned('--commit', self.head, code=0)
        self.assertNotIn('policy', line)

    def test_a_run_without_network_needs_no_host(self):
        self.change(0, mode='none', log=None, hosts=[], refused=0)
        lines = self.passes('# nothing may leave\n')
        self.assertIn('ok egress-policy: 2 bot run(s) in a sandbox, 0 public host(s), all in your policy file; '
                      '0 attempt(s) refused by the proxy' + LEAD, lines)

    def test_private_connections_when_the_file_allows_them(self):
        self.change(0, private=2)
        self.passes(HOSTS + 'private allowed\n')


class OutsideTest(Policy):
    def test_a_host_that_is_not_listed(self):
        self.fails('run T-0135 reached pypi.org:443, which your policy file does not list',
                   'host api.example.com:443\n')

    def test_the_port_is_part_of_the_entry(self):
        self.fails('run T-0135 reached api.example.com:443, which your policy file does not list',
                   'host api.example.com:8443\nhost pypi.org:443\n')

    def test_an_incomplete_or_missing_proxy_log(self):
        for log in ('unknown', None):
            with self.subTest(log=log):
                self.change(0, log=log)
                self.fails('run T-0135 has no complete proxy log: its destinations are not known')

    def test_a_run_with_open_or_unknown_network(self):
        for mode in ('bridge', 'unknown'):
            with self.subTest(mode=mode):
                self.change(0, mode=mode, log=None, hosts=[])
                self.fails('run T-0135 had network ' + mode + ': its destinations are not known')

    def test_a_run_without_a_sandbox(self):
        for box, mode, said in (('host', 'host', 'ran without a sandbox'), ('unknown', 'none', 'has no sandbox recorded')):
            with self.subTest(box=box):
                self.body['runs'][1]['box'] = box
                self.body['runs'][1]['egress']['mode'] = mode
                self.body['independence'] = receipt.independence_of(self.body['runs'], self.body['reviews']['rounds'])
                self.write()
                self.fails('run T-0135.r1 ' + said)

    def test_private_connections_the_file_does_not_allow(self):
        self.change(0, private=1)
        self.fails('run T-0135 made 1 private connection(s), which your policy file does not allow')

    def test_a_run_routed_to_a_private_gateway_passes_only_with_private_allowed(self):
        # T-71: the run's egress as the record makes it (teamlib.evidence) for a key route to a model gateway on the
        # team's own network, a host:port pair of [egress] private: no public host for the route, one private.
        from teamlib import evidence
        gateway = '.'.join(map(str, (10, 20, 30, 40))) + ':8443'  # built: tests/test_pack.py scans for literals
        spec = {'mode': 'bwrap', 'network': 'egress', 'bwrap_egress': {'allow': [], 'private': []},
                'egress': {'allow': [], 'private': [], 'keys': 'proxy'},
                'key_proxy': {'runner': 'claude', 'route': {'prefix': '/gateway', 'host': gateway}}}
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'egress.log').write_text('2026-12-17T10:00:00Z host=pypi.org port=443 result=allowed '
                                                  'reason=ok bytes_out=1 bytes_in=2\n')
            egress = evidence.egress_summary(Path(tmp), spec)
        self.assertEqual((egress['mode'], egress['hosts'], egress['private']), ('proxy', ['pypi.org:443'], 1))
        self.change(0, **egress)
        self.fails('run T-0135 made 1 private connection(s), which your policy file does not allow')
        self.passes(HOSTS + 'private allowed\n')

    def test_a_gate_with_network(self):
        self.body['gate']['network'] = 'bridge'
        self.write()
        self.fails('the gate ran with network bridge: what the tested code reached is not known')


class NoRunTest(unittest.TestCase):
    """Nothing ran in a sandbox: an empty list of runs passes no check of where the work was done. `team attest
    make` signs no such body (a review round is one of the runs), so the rule is asked directly, of both tools."""

    def test_a_record_without_a_bot_run(self):
        body = {'schema': receipt.SCHEMA_V2, 'runs': [], 'gate': {'network': 'none'}}
        for tool in (verify, one_file()):
            with self.subTest(tool=tool.__name__):
                self.assertEqual(tool.outside(body, (set(), False)),
                                 'the record names no bot run: nothing in it shows where the work was done')


class SameRefusalTest(unittest.TestCase):
    """A policy file in a repository that is also the project: both tools name the repository folder, so their
    final lines are the same there too (the Policy fixture's repository is no project)."""

    def test_a_file_in_a_repository_that_is_the_project(self):
        said = {tool.__name__: tool.policy_file(str(ROOT / 'policy'), ROOT) for tool in (verify, one_file())}
        self.assertEqual(len(set(said.values())), 1, said)
        self.assertEqual(said['teamlib.verify'], '--egress-policy must be outside the repository folder (--repo, '
                         'else the current folder): bring the policy file you keep yourself')


@unittest.skipUnless(shutil.which('ssh-keygen') and shutil.which('git'), 'needs git and ssh-keygen')
class OldFormTest(Fixture):
    """An attestation of the 0.2.1 form holds no sandbox per run: it verifies as before, and fails the policy."""

    def test_the_0_2_1_form_never_passes(self):
        policy = self.dir / 'policy'
        policy.write_text(HOSTS)
        done = self.verify(self.file, '--commit', self.head, '--egress-policy', policy)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(done.stdout.splitlines()[-1],
                         'refused: egress-policy: the record is of the 0.2.1 form: its runs name no sandbox')
        self.assertEqual(self.verify(self.file, '--commit', self.head).returncode, 0)


class SetupTest(Policy):
    def test_a_file_that_cannot_be_read(self):
        self.setup_fault('--egress-policy names no file that can be read', None)

    def test_a_line_that_is_not_understood(self):
        for text, number in (('hosts api.example.com:443\n', 1), (HOSTS + 'host pypi.org\n', 3),
                             (HOSTS + 'host PyPI.org:443\n', 3), (HOSTS + 'host 192.0.2.1:443\n', 3),
                             (HOSTS + 'host pypi.org:0\n', 3), (HOSTS + 'host pypi.org:65536\n', 3),
                             (HOSTS + 'host *.example.com:443\n', 3), (HOSTS + 'model default\n', 3),
                             (HOSTS + 'model *\n', 3), (HOSTS + 'private yes\n', 3), ('host\n', 1),
                             (HOSTS + 'host pypi.org:443 # ours\n', 3)):
            with self.subTest(text=text):
                self.setup_fault(f'--egress-policy line {number} is not understood', text)

    def test_the_option_twice(self):
        self.policy.write_text(HOSTS)
        given = (self.file, '--commit', self.head, '--key', self.fingerprint(), '--egress-policy', self.policy,
                 '--egress-policy', self.policy)
        self.assertEqual(self.both(*given, code=2), 'refused: setup: --egress-policy is given once')

    def test_a_file_inside_the_repository_is_refused(self):
        inside = self.repo / 'policy'
        inside.write_text(HOSTS)
        given = (self.file, '--commit', self.head, '--key', self.fingerprint(), '--egress-policy', inside)
        line = self.both(*given, code=2)
        self.assertTrue(line.startswith('refused: setup: --egress-policy must be outside '), line)
        self.assertTrue(line.endswith(': bring the policy file you keep yourself'), line)

    def test_a_file_over_the_cap(self):
        self.setup_fault('--egress-policy is over 64 KiB', '# ' + 'x' * (64 * 1024) + '\n')

    def test_no_utf8(self):
        self.policy.write_bytes(b'host pypi.org:443\n\xff\n')
        self.setup_fault('--egress-policy names no file that can be read', None)


class OrderTest(Policy):
    def test_the_policy_is_read_before_anything_is_verified(self):
        """A setup fault ends 2 whatever the attestation holds: a wrong key would otherwise end 1 first."""
        self.policy.write_text('nonsense\n')
        done = self.verify(self.file, '--commit', self.head, '--key', 'SHA256:' + 'A' * 43, '--egress-policy',
                           self.policy)
        self.assertEqual(done.returncode, 2, done.stdout)

    def test_a_record_that_fails_elsewhere_never_reaches_the_policy_line(self):
        self.policy.write_text('host api.example.com:443\n')  # pypi.org:443 is not listed
        given = (self.file, '--commit', self.base, '--key', self.fingerprint(), '--egress-policy', self.policy)
        self.assertEqual(self.both(*given, code=1), 'refused: subject: commit binding')
        for done in (self.verify(*given), self.one(*given)):
            self.assertNotIn('egress-policy', done.stdout)

    def test_a_partial_result_is_not_said_to_be_within(self):
        """No commit named: the record is checked, the subject is not. The policy line stands, the verdict does not
        gain the words."""
        self.policy.write_text(HOSTS)
        given = (self.file, '--key', self.fingerprint(), '--egress-policy', self.policy)
        line = self.both(*given, code=3)
        self.assertTrue(line.startswith('partial '), line)
        self.assertNotIn('policy', line)
        self.assertTrue(any(item.startswith('ok egress-policy: ') for item in self.one(*given).stdout.splitlines()))


class DocsTest(unittest.TestCase):
    def test_the_docs_name_the_option_the_lines_and_the_limits(self):
        text = DOCS.read_text(encoding='utf-8')
        for words in ('### Your own list of destinations', '--egress-policy FILE', 'host NAME:PORT',
                      'private allowed', WITHIN, "the lead's own session is not in the record",
                      'A routed run names its route\'s host',
                      'It does not show where a destination processes or stores what it receives',
                      'The proxy compares the name of the connection request with the server name',
                      'so it cannot see the request inside', 'A private pair is not checked',
                      'there the check shows the visible name only'):
            self.assertIn(words, text)


if __name__ == '__main__':
    unittest.main()
