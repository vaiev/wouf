"""Gate isolation in a real bubblewrap sandbox, and what the gate's bwrap call holds."""
import glob
import json
import os
import sys
import tempfile
from unittest.mock import patch
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env, wouf_env
from test_team_cli import KEY, Project
from test_team_cli_gate import PLANT, VICTIM, branch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '.agents/bin'))
from teamlib import bwrap


def setUpModule():
    isolate_wouf_env()


class GateSetup(unittest.TestCase):
    def setUp(self):
        isolated = tempfile.TemporaryDirectory()
        self.addCleanup(isolated.cleanup)
        home = Path(isolated.name) / 'home'
        home.mkdir()
        with patch.dict('os.environ', {'HOME': str(home), 'WOUF_TEAM_DIR': isolated.name}):
            self.p = Project(mode='bwrap', runner='fake')
        self.addCleanup(self.p.close)
        self.p.env['HOME'] = str(home)
        self.p.env['WOUF_TEAM_DIR'] = str(self.p.root / '.agents/team')
        self.p.git('branch', '-M', 'main')
        self.p.config.write_text(self.p.config.read_text() + '\n[flow]\ngate = true\n')

    def gate(self, command, task='T-1', ref='main', *options):
        text = self.p.config.read_text().split('\n[flow]')[0]
        self.p.config.write_text(text + '\n[flow]\ngate = ' + command + '\n')
        return self.p.team('gate', task, '--repo', ref, '--base', 'main', *options)

    def test_bridge_is_refused(self):
        self.p.config.write_text(self.p.config.read_text() + 'gate_network = bridge\n')
        result = self.p.team('gate', 'T-1', '--repo', 'main', '--base', 'main')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('none', result.stderr + result.stdout)


# REL022 T-F: what the gate's bwrap call may hold, with the number of values each flag takes. A flag that is not here
# (--dev-bind, --bind-try, --share-net, --overlay-src, --file) fails the test below.
BWRAP_FLAGS = {"--unshare-all": 0, "--unshare-user": 0, "--clearenv": 0, "--new-session": 0, "--die-with-parent": 0,
               "--disable-userns": 0, "--cap-drop": 1, "--symlink": 2, "--ro-bind": 2, "--bind": 2, "--tmpfs": 1,
               "--dev": 1, "--proc": 1, "--chdir": 1, "--setenv": 2}
FAKE_BWRAP = """#!{python}
import json, sys
if sys.argv[1:] == ["--version"]:
    print("bubblewrap 0.9.0")
    sys.exit(0)
open({calls!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")
"""


def box_options(argv: list) -> list:
    """The options of a bwrap call as (flag, values) pairs, up to the -- before the command. A flag outside
    BWRAP_FLAGS raises."""
    found, rest = [], list(argv)
    while rest and rest[0] != "--":
        flag = rest.pop(0)
        if flag not in BWRAP_FLAGS:
            raise AssertionError(f"bwrap flag {flag} is not on the allow-list")
        found.append((flag, [rest.pop(0) for _ in range(BWRAP_FLAGS[flag])]))
    if not rest:
        raise AssertionError("the bwrap call has no -- before its command")
    return found


class GateBoxMountsTest(unittest.TestCase):
    """What the gate's sandbox holds of this computer: the fixed read-only lists and the run's own stage folders,
    nothing else. A stand-in bwrap keeps the call; no sandbox is needed."""

    def setUp(self):
        isolated = tempfile.TemporaryDirectory()
        self.addCleanup(isolated.cleanup)
        self.home = Path(isolated.name) / 'home'
        self.home.mkdir()
        with patch.dict('os.environ', {'HOME': str(self.home), 'WOUF_TEAM_DIR': isolated.name}):
            self.p = Project(mode='bwrap', runner='fake')
        self.addCleanup(self.p.close)
        self.p.env['HOME'] = str(self.home)
        self.p.env['WOUF_TEAM_DIR'] = str(self.p.root / '.agents/team')
        self.p.git('branch', '-M', 'main')
        self.calls = Path(self.p.tmp.name) / 'bwrap-calls.jsonl'
        fake = self.p.bin / 'bwrap'
        fake.write_text(FAKE_BWRAP.format(python=sys.executable, calls=str(self.calls)))
        fake.chmod(0o755)
        self.p.config.write_text(self.p.config.read_text() + '\n[flow]\ngate = make test\n')
        self.stage = self.p.root / '.agents/team/env/gate/T-1'

    def gate_call(self) -> list:
        result = self.p.team('gate', 'T-1', '--repo', 'main', '--base', 'main')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()]
        self.assertEqual(len(calls), 2, 'the trial sandbox, then the gate')
        return calls[-1]

    def test_the_gate_box_binds_only_the_host_lists_and_its_stage_folders(self):
        options = box_options(self.gate_call())
        etc = [path for pattern in bwrap.HOST_ETC for path in glob.glob(os.path.join('/etc', pattern))]
        binds = [(flag, values) for flag, values in options if flag in ('--bind', '--ro-bind')]
        staged = {}
        for flag, (source, inside) in binds:
            with self.subTest(flag=flag, source=source):
                if source in bwrap.HOST_DIRS or source in etc:
                    self.assertEqual((flag, inside), ('--ro-bind', source))
                else:
                    self.assertEqual(Path(source).parent, self.stage, 'a path of this computer outside the stage')
                    staged[Path(source).name] = (flag, inside)
        self.assertEqual(staged, {'repo.bundle': ('--ro-bind', '/repo.bundle'), 'hooks': ('--ro-bind', '/bot/hooks'),
                                  'cache': ('--bind', '/bot/cache')})
        self.assertEqual([values[0] for flag, values in binds if flag == '--bind'], [str(self.stage / 'cache')],
                         'only the copied cache is writable')
        for flag, values in options:
            if flag == '--symlink':
                self.assertIn(values[1], bwrap.HOST_DIRS)
        said = json.dumps(options)
        for private in (str(self.home), str(self.p.root / '.agents/team/config.ini'), str(self.p.store), '.sock'):
            self.assertNotIn(private, said)
        self.assertNotIn(str(self.p.root) + '"', said, 'the project folder itself is bound')

    def test_the_gate_box_has_every_fixed_flag_and_no_host_environment(self):
        self.p.env['WOUF_CANARY'] = 'host-env-canary'
        options = box_options(self.gate_call())
        flags = [flag for flag, _ in options]
        for flag in ('--unshare-all', '--unshare-user', '--clearenv', '--new-session', '--die-with-parent'):
            self.assertIn(flag, flags)
        self.assertIn(('--cap-drop', ['ALL']), options)
        names = [values[0] for flag, values in options if flag == '--setenv']
        self.assertEqual(sorted(names), ['BUNDLE', 'GATE', 'GIT_CONFIG_GLOBAL', 'GIT_CONFIG_NOSYSTEM', 'HOME', 'LANG',
                                         'PATH', 'WOUF_BASE', 'WOUF_CACHE', 'WOUF_HEAD'])
        self.assertNotIn('host-env-canary', json.dumps(options))

    def test_the_parser_refuses_what_is_not_listed(self):
        for bad in (['--dev-bind', '/', '/', '--', 'sh'], ['--share-net', '--', 'sh'], ['--bind-try', '/home', '/home',
                    '--', 'sh'], ['--ro-bind', '/usr', '/usr', 'sh']):
            with self.subTest(argv=bad):
                self.assertRaises(AssertionError, box_options, bad)

    def test_the_record_says_bwrap_and_whether_limits_held(self):
        self.gate_call()
        state = json.loads((self.stage / 'gate.json').read_text())
        with wouf_env():
            limited = bwrap.scope_usable()
        self.assertEqual((state['sandbox'], state['limits']), ('bwrap', 'yes' if limited else 'no'))


class BwrapGateTest(GateSetup):
    @classmethod
    def setUpClass(cls):
        # Asked here, not when the module is imported: setUpModule has not dropped the caller's WOUF_* by then, and
        # bwrap --version and the trial sandbox would be started with them.
        with wouf_env():
            usable = bwrap.bwrap_usable()
        if not usable:
            raise unittest.SkipTest('bwrap cannot start a sandbox here')

    def ok(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_an_earlier_gate_cannot_change_a_later_checkout_or_test(self):
        base = self.p.git('rev-parse', 'HEAD').strip()
        branch(self.p, 'attack', {'gate.sh': PLANT})
        branch(self.p, 'victim', {'gate.sh': VICTIM})
        self.p.config.write_text(self.p.config.read_text().split('\n[flow]')[0] + '\n[flow]\ngate = sh gate.sh\n')
        # REL022 T-B: the branches change the file [flow] gate executes: Class security, the exact file in Paths
        self.p.brief.write_text('Class: security\nPaths: gate.sh\nObjective: a gate\n')
        for task, ref in [('T-81', 'attack'), ('T-82', 'victim')]:
            result = self.p.team('gate', task, '--repo', ref, '--base', base, '--brief', str(self.p.brief))
            self.assertEqual(result.returncode, 0 if task == 'T-81' else 1, result.stdout + result.stderr)
        state = json.loads((self.p.root / '.agents/team/env/gate/T-82/gate.json').read_text())
        self.assertEqual((state['code'], state['head']), (7, self.p.git('rev-parse', 'victim').strip()))

    def test_no_key_host_environment_or_network(self):
        self.p.store_secret('ALPHA_KEY', KEY)
        self.p.env['WOUF_CANARY'] = 'host-env-canary'
        self.p.env['ALPHA_KEY'] = KEY
        host_key = Path(self.p.env['HOME']) / 'host-key'
        host_key.write_text(KEY)
        command = ('test -z "${ALPHA_KEY-}${WOUF_CANARY-}" && test ! -e "$HOME/.ssh" && '
                   f'test ! -e {host_key} && '
                   'test "$(tail -n +3 /proc/net/dev | cut -d: -f1 | tr -d " ")" = lo && test ! -s "$HOME/.gitconfig" && '
                   'test ! -w /bot/hooks && test ! -w "$BUNDLE"')
        self.ok(self.gate(command))

    def test_cache_warm_fresh_and_branch_rule(self):
        self.ok(self.gate('echo trusted > "$WOUF_CACHE/value"', 'T-W', 'main', '--warm-cache'))
        self.ok(self.gate('test "$(cat "$WOUF_CACHE/value")" = trusted && echo bad > "$WOUF_CACHE/value"'))
        self.ok(self.gate('test "$(cat "$WOUF_CACHE/value")" = trusted'))
        self.ok(self.p.team('gate', '--fresh-cache'))
        self.ok(self.gate('test ! -e "$WOUF_CACHE/value"'))
        self.p.git('checkout', '-qb', 'task')
        (self.p.root / 'file.txt').write_text('branch\n')
        self.p.git('commit', '-qam', 'branch')
        result = self.gate('true', 'T-W', 'task', '--warm-cache')
        self.assertIn('reachable from main', result.stdout + result.stderr)
        self.assertNotEqual(result.returncode, 0)
