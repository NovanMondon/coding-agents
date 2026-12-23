"""Check the installation and update boundaries in isolated environments."""
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import shutil
import subprocess
import tempfile
import termios
import time
import tomllib
import unittest

REPO = Path(__file__).resolve().parents[1]
TOOLS = REPO / 'tools'

MOCK_NPM = '''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
if args == ['--version']:
    print('10.0.0')
elif args[0] == 'view':
    print(os.environ.get('TEST_NPM_VIEW_JSON', json.dumps('9.8.7')))
elif args[0] == 'install':
    modules = Path(args[args.index('--prefix') + 1]) / 'node_modules'
    (modules / '.bin').mkdir(parents=True)
    cli, arb = args[-2:]
    for spec in (cli, arb):
        name, version = spec.rsplit('@', 1)
        manifest = modules / name / 'package.json'
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({'version': version}))
    if os.environ.get('TEST_BROKEN_CODEX') != '1':
        (modules / '.bin/codex').write_text(
            'console.log(' + json.dumps(cli.rsplit('@', 1)[1]) + ')'
        )
    for name in ('arb', 'agent-rollback'):
        (modules / '.bin' / name).write_text(
            'console.log(JSON.stringify(process.argv.slice(2)))'
        )
else:
    sys.exit(1)
'''


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        node = shutil.which('node')
        if node is None:
            self.skipTest('Node.js is required for installation tests')
        temp = tempfile.TemporaryDirectory(prefix='coding agents test ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.user = self.root / 'user'
        self.system = self.root / 'system'
        self.mock = self.root / 'mock'
        self.bin = self.user / '.local/bin'
        self.active = self.user / '.local/share/coding-agents-tools/current'
        for path in (self.system, self.mock, self.bin):
            path.mkdir(parents=True)
        (self.mock / 'node').symlink_to(node)
        self.executable(self.mock / 'npm', MOCK_NPM)
        self.env = dict(os.environ)
        self.env.pop('CODEX_HOME', None)
        self.env.update(CODING_AGENTS_USER_DIR=str(self.user),
                        CODING_AGENTS_SYSTEM_DIR=str(self.system),
                        PATH=os.pathsep.join(map(str, (self.bin, self.mock, os.defpath))))

    @staticmethod
    def executable(path, contents):
        path.write_text(contents)
        path.chmod(0o755)

    def call(self, *args, ok=True, cwd=None, **kwargs):
        result = subprocess.run(args, cwd=cwd or self.root, env=self.env,
                                text=True, capture_output=True, timeout=30, **kwargs)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result

    def tty(self, command, prompt, response, ok):
        master, slave = pty.openpty()

        def terminal():
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        process = subprocess.Popen([command], env=self.env, cwd=self.root,
                                   stdin=slave, stdout=slave, stderr=slave, preexec_fn=terminal)
        os.close(slave)
        output = b''
        sent = False
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if not select.select([master], [], [], 0.1)[0]:
                    continue
                try:
                    output += os.read(master, 65536)
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    break
                if prompt in output and not sent:
                    os.write(master, response + b'\n')
                    sent = True
            self.assertTrue(sent, output)
            self.assertEqual(process.wait(timeout=5) == 0, ok, output)
            return output
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            os.close(master)

    def test_npm_12_version_array(self):
        self.env['TEST_NPM_VIEW_JSON'] = json.dumps(['9.8.7'])
        self.call(TOOLS / 'coding-agents-install')
        self.assertEqual(self.call('codex', '--version').stdout.strip(), '9.8.7')
        versions = json.loads((self.active / 'versions.json').read_text())
        self.assertEqual(versions['@openai/codex'], '9.8.7')

    def test_invalid_npm_versions(self):
        for value in ([], ['9.8.7', '9.8.8'], [None], '', ['  ']):
            with self.subTest(value=value):
                self.env['TEST_NPM_VIEW_JSON'] = json.dumps(value)
                result = self.call(TOOLS / 'coding-agents-install', ok=False)
                self.assertIn('@openai/codex: unexpected npm version', result.stderr)
                self.assertFalse(self.active.exists())

    def test_external_cli_requires_consent_and_is_preserved(self):
        external = self.mock / 'codex'
        original = '#!/bin/sh\nprintf "external\\n"\n'
        self.executable(external, original)
        install = TOOLS / 'coding-agents-install'
        refused = self.call(install, ok=False, input='')
        self.assertIn(str(external), refused.stderr)
        self.call(install, '--devcontainer', ok=False)
        self.tty(install, b'[y/N]', b'n', False)
        self.assertFalse((self.user / '.local/state').exists())
        self.tty(install, b'[y/N]', b'y', True)
        self.assertEqual(self.call('codex', '--version').stdout.strip(), '9.8.7')
        self.env['PATH'] = os.pathsep.join((str(self.mock), os.defpath))
        selected = self.call('bash', '--noprofile', '--norc', '-c',
                             '. "$1"; command -v codex', 'bash', self.user / '.bashrc')
        self.assertEqual(selected.stdout.strip(), str(self.bin / 'codex'))
        self.assertEqual(external.read_text(), original)

    def test_existing_files_block_install_before_mutation(self):
        codex = self.bin / 'codex'
        self.executable(codex, '#!/bin/sh\nexit 0\n')
        result = self.call(TOOLS / 'coding-agents-install', ok=False)
        self.assertIn(str(codex), result.stderr)
        self.assertTrue(codex.is_file())
        codex.unlink()
        config = self.system / 'config.toml'
        config.write_text('personal settings')
        self.call(TOOLS / 'coding-agents-install', ok=False)
        self.assertEqual(config.read_text(), 'personal settings')
        self.assertFalse(self.active.exists())

    def test_broken_update_preserves_current_release_and_throttles(self):
        self.call(TOOLS / 'coding-agents-install')
        current = self.active.resolve()
        self.env.update(TEST_NPM_VIEW_JSON=json.dumps('9.8.8'), TEST_BROKEN_CODEX='1')
        update = self.bin / 'coding-agents-update'
        result = self.call(update, '--source-ready', ok=False)
        self.assertIn('codex', result.stderr)
        self.assertEqual(self.active.resolve(), current)
        self.assertEqual(self.call('codex', '--version').stdout.strip(), '9.8.7')
        self.assertEqual(list(self.active.parent.glob('release-*')), [current])
        self.env.pop('TEST_BROKEN_CODEX')
        self.call(update, '--automatic')
        self.assertEqual(self.active.resolve(), current)
        self.call(update, '--source-ready')
        self.assertNotEqual(self.active.resolve(), current)
        self.assertEqual(self.call('codex', '--version').stdout.strip(), '9.8.8')

    def test_wsl_gateway_migration(self):
        self.call(TOOLS / 'coding-agents-install')
        self.check_gateway_migration(False, '127.0.0.1')

    def test_devcontainer_gateway_migration(self):
        self.call(TOOLS / 'coding-agents-install', '--devcontainer')
        self.check_gateway_migration(True, 'host.docker.internal')

    def check_gateway_migration(self, devcontainer, host):
        config = self.system / 'config.toml'
        runtime = self.user / '.local/state/coding-agents/runtime.json'
        expected = {'url': f'http://{host}:18400/github/mcp'}
        self.assertEqual(tomllib.loads(config.read_text())['mcp_servers']['github'], expected)
        data = json.loads(runtime.read_text())
        self.assertEqual(data.pop('devcontainer'), devcontainer)
        runtime.write_text(json.dumps(data))
        config.unlink()
        config.symlink_to(REPO / 'codex/config.toml')
        helper = self.system / 'github-mcp-headers'
        helper.symlink_to(TOOLS / helper.name)
        secret = self.user / '.codex/secrets/github-pat'
        secret.parent.mkdir(parents=True, exist_ok=True)
        secret.touch()
        link = self.user / '.config/coding-agents/github-pat'
        link.parent.mkdir(parents=True)
        link.symlink_to(secret)
        self.call(self.bin / 'coding-agents-update', '--source-ready')
        self.assertFalse(link.is_symlink())
        self.assertTrue(secret.is_file())
        self.assertFalse(helper.is_symlink())
        self.assertFalse(config.is_symlink())
        self.assertEqual(json.loads(runtime.read_text())['devcontainer'], devcontainer)
        self.assertEqual(tomllib.loads(config.read_text())['mcp_servers']['github'], expected)

    def test_work_directories_survive_throttled_update(self):
        self.call(TOOLS / 'coding-agents-install', '--devcontainer')
        cache = self.user / '.cache/coding-agents'
        tmp = cache / 'tmp'
        memory = self.user / '.local/state/coding-agents/memory'
        config = tomllib.loads((self.system / 'config.toml').read_text())
        rules = config['permissions']['my-default']['filesystem']
        self.assertEqual(rules['~/.cache/coding-agents'], 'write')
        self.assertEqual(config['shell_environment_policy']['set']['TMPDIR'], str(tmp))
        for directory in (tmp, cache, memory):
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            directory.rmdir()
        self.call(self.bin / 'coding-agents-update', '--automatic')
        self.assertTrue(tmp.is_dir())
        self.assertTrue(memory.is_dir())
        tmp.rmdir()
        tmp.symlink_to(memory)
        self.call(self.bin / 'coding-agents-update', '--automatic', ok=False)

    def test_directory_memory(self):
        self.call(TOOLS / 'coding-agents-install', '--devcontainer')
        cli = self.bin / 'memory'
        draft = self.root / 'draft.txt'
        self.call(cli, 'download', draft)
        self.assertEqual(draft.read_bytes(), b'')
        content = '記憶\r\n' + '🌱' * 9996
        draft.write_bytes(content.encode())
        self.call(cli, 'download', draft, ok=False)
        self.call(cli, 'upload', draft)
        self.assertIn('0 / 10000', self.call(cli, 'read', cwd=self.user).stdout)
        draft.write_text(content + '余')
        self.assertIn('1 字削減', self.call(cli, 'upload', draft, ok=False).stderr)
        saved = self.root / 'saved.txt'
        self.call(cli, 'download', saved)
        self.assertEqual(saved.read_bytes(), content.encode())
        result = self.call(self.system / 'memory', 'hook', cwd=self.user,
                           input=json.dumps({'cwd': str(self.root)}))
        output = json.loads(result.stdout)['hookSpecificOutput']
        self.assertEqual(output['hookEventName'], 'SessionStart')
        self.assertTrue(output['additionalContext'].endswith(content))

    def test_mcp_works_without_shell_initialization(self):
        self.call(TOOLS / 'coding-agents-install', '--devcontainer')
        workspace = self.root / 'workspace'
        self.call('git', 'init', '-q', workspace)
        subdir = workspace / 'subdir'
        subdir.mkdir()
        self.env['PATH'] = os.defpath
        result = self.call(self.system / 'agent-rollback-mcp', cwd=subdir)
        self.assertEqual(json.loads(result.stdout), ['--cwd', str(workspace), 'mcp'])
        hook = json.loads((self.system / 'hooks.json').read_text())['hooks']
        self.assertEqual(list(hook), ['SessionStart'])
        self.call(self.system / 'coding-agents-update', '--automatic', input='{}')
        self.assertFalse((workspace / '.agent-rollback').exists())

    def test_devcontainer_entrypoints_use_tools_directly(self):
        feature = REPO.parent / 'codex-devcontainer-feature/src/codex'
        dotfiles = REPO.parent / 'codex-devcontainer-dotfiles/install-devcontainer.sh'
        if not feature.is_dir() or not dotfiles.is_file():
            self.skipTest('Adjacent Dev Container repositories are not available')
        checkout = self.user / '.local/share/coding-agents'
        checkout.parent.mkdir(parents=True)
        checkout.symlink_to(REPO)
        lifecycle = json.loads((feature / 'devcontainer-feature.json').read_text())
        launcher = feature / 'coding-agents'
        for event in ('postCreateCommand', 'postStartCommand', 'postAttachCommand'):
            self.call(launcher, lifecycle[event].split()[1])
        self.call(dotfiles)
        self.assertEqual(self.call('codex', '--version').stdout.strip(), '9.8.7')

    def test_update_restarts_using_new_checkout(self):
        publisher = self.root / 'publisher'
        checkout = self.root / 'checkout'
        publisher.mkdir()
        shutil.copytree(TOOLS, publisher / 'tools', ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(REPO / 'codex', publisher / 'codex')
        for name in ('tools.json', '.gitignore'):
            shutil.copyfile(REPO / name, publisher / name)
        self.call('git', 'init', '-q', publisher)
        self.call('git', 'add', '.', cwd=publisher)
        git = ('git', '-c', 'user.name=Testing', '-c', 'user.email=test@example.test')
        self.call(*git, 'commit', '-qm', 'initial', cwd=publisher)
        self.call('git', 'clone', '-q', publisher, checkout)
        self.call(checkout / 'tools/coding-agents-install')

        script = publisher / 'tools/coding-agents-update'
        script.write_text(script.read_text().replace('更新を反映しました。', 'Updated using the new checkout.'))
        self.call(*git, 'commit', '-qam', 'change the updater', cwd=publisher)
        result = self.call(self.bin / 'coding-agents-update')
        self.assertIn('Updated using the new checkout.', result.stderr)


if __name__ == '__main__':
    unittest.main()
