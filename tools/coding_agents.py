"""Shared paths, configuration, and validated package activation."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parents[1]
USER = Path(os.environ.get('CODING_AGENTS_USER_DIR', str(Path.home()))).resolve()
CODEX = Path(os.environ.get('CODEX_HOME', str(USER / '.codex'))).resolve()
SYSTEM = Path(os.environ.get('CODING_AGENTS_SYSTEM_DIR', '/etc/codex'))
STATE = USER / '.local/state/coding-agents'
INSTALL = USER / '.local/share/coding-agents-tools'
CURRENT = INSTALL / 'current'
BIN = USER / '.local/bin'
COMMANDS = {'codex': ('--version',), 'arb': ('--help',), 'agent-rollback': ('--help',)}
BEGIN = '# BEGIN coding-agents'
END = '# END coding-agents'


def say(message):
    print(f'coding-agents: {message}', file=sys.stderr)


def run(*args, cwd=None, timeout=60, check=True, env=None):
    result = subprocess.run(args, cwd=cwd, timeout=timeout, env=env, text=True, capture_output=True)
    if check and result.returncode:
        raise RuntimeError(f'{args[0]} failed: {result.stderr.strip() or result.stdout.strip()}')
    return result


def main(action):
    try:
        return action() or 0
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        say(str(error))
        return 1


def read_json(path):
    return json.loads(path.read_text())


def write(path, contents, mode=0o600):
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(contents)
        temporary.chmod(mode)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


@contextlib.contextmanager
def lock():
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / 'environment.lock').open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def links():
    entries = {
        CODEX / 'AGENTS.md': REPO / 'codex/AGENTS.md',
        USER / '.agents/skills': REPO / 'codex/skills',
        USER / '.config/coding-agents/github-pat': CODEX / 'secrets/github-pat',
    }
    for name in ('config.toml', 'hooks.json'):
        entries[SYSTEM / name] = REPO / 'codex' / name
    for name in ('github-mcp-headers', 'agent-rollback-mcp', 'coding-agents-update'):
        entries[SYSTEM / name] = REPO / 'tools' / name
    for name in ('coding-agents-update', 'set-github-pat'):
        entries[BIN / name] = REPO / 'tools' / name
    for name in COMMANDS:
        entries[BIN / name] = CURRENT / 'bin' / name
    return entries


def check_link(path, source):
    if path.is_symlink() and os.readlink(path) == str(source):
        return
    if os.path.lexists(path):
        raise RuntimeError(f'{path} が既に存在します。既存のファイルやリンクを確認してください。')


def place_links():
    for path, source in links().items():
        check_link(path, source)
        if not path.is_symlink():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(source)


def shell_block(wsl):
    update = shlex.quote(str(BIN / 'coding-agents-update'))
    lines = [
        BEGIN,
        f'case "$PATH" in {shlex.quote(str(BIN))}|{shlex.quote(str(BIN))}:*) ;;',
        f'  *) export PATH={shlex.quote(str(BIN))}:"$PATH" ;;',
        'esac',
    ]
    if wsl:
        lines += [
            'if [ -z "${CODING_AGENTS_SHELL_STARTED:-}" ]; then',
            '  CODING_AGENTS_SHELL_STARTED=1',
            f'  {update} --automatic || true',
            'fi',
        ]
    return '\n'.join([*lines, END, ''])


def shell_files():
    for name in ('.bash_profile', '.bash_login', '.profile'):
        login = USER / name
        if os.path.lexists(login):
            break
    return USER / '.bashrc', login


def check_shell_files(wsl):
    block = shell_block(wsl)
    for path in shell_files():
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise RuntimeError(f'{path} を安全に編集できません。')
        if path.exists():
            content = path.read_text()
            if (BEGIN in content or END in content) and block not in content:
                raise RuntimeError(f'{path} の旧設定を先に解除してください。')


def place_shell_entries(wsl):
    check_shell_files(wsl)
    block = shell_block(wsl)
    for path in shell_files():
        content = path.read_text() if path.exists() else ''
        if block not in content:
            mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
            write(path, content + ('\n' if content else '') + block, mode)


def check_environment(*, allow_missing=False, scheduled=False):
    args = [REPO / 'tools/coding-agents-check-env']
    if allow_missing:
        args.append('--allow-missing')
    if scheduled:
        args.append('--scheduled')
    return run(*args, check=False)


def ensure_system_directory(interactive):
    if os.path.lexists(SYSTEM):
        if SYSTEM.is_dir() and not SYSTEM.is_symlink() and os.access(SYSTEM, os.W_OK):
            return
        raise RuntimeError(f'{SYSTEM} を確認してください。書き込める通常のディレクトリが必要です。')
    args = ['install', '-d', '-m', '0755', '-o', str(os.getuid()), '-g', str(os.getgid()), SYSTEM]
    if os.geteuid():
        args = ['sudo', *([] if interactive else ['-n']), *args]
    subprocess.run(args, check=True)


def npm_environment(runtime):
    return dict(os.environ, PATH=str(Path(runtime['node']).parent) + os.pathsep + os.environ.get('PATH', ''))


def requested_versions(runtime):
    wanted = read_json(REPO / 'tools.json')['packages']
    return {
        package: json.loads(run(runtime['npm'], 'view', package, 'version', '--json',
                                '--fetch-retries=1', '--fetch-timeout=20000',
                                cwd=REPO, timeout=55, env=npm_environment(runtime)).stdout)
        if version == 'latest' else version
        for package, version in wanted.items()
    }


def validate(prefix):
    for name, args in COMMANDS.items():
        run(prefix / 'bin' / name, *args, timeout=20, cwd=prefix)


def prepare_release(runtime):
    versions = requested_versions(runtime)
    manifest = CURRENT / 'versions.json'
    if manifest.is_file() and read_json(manifest) == versions:
        try:
            validate(CURRENT.resolve())
            return None
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            pass
    INSTALL.mkdir(parents=True, exist_ok=True)
    release = Path(tempfile.mkdtemp(prefix='release-', dir=INSTALL))
    try:
        run(runtime['npm'], 'install', '--prefix', release, '--include=optional',
            '--save-exact', '--no-audit', '--no-fund',
            *(f'{package}@{version}' for package, version in versions.items()),
            cwd=release, timeout=180, env=npm_environment(runtime))
        for package, version in versions.items():
            installed = read_json(release / 'node_modules' / package / 'package.json')['version']
            if installed != version:
                raise RuntimeError(f'{package}: expected {version}, installed {installed}')
        (release / 'bin').mkdir()
        for name in COMMANDS:
            executable = release / 'node_modules/.bin' / name
            write(release / 'bin' / name,
                  '#!/bin/sh\nexec ' + shlex.join([runtime['node'], str(executable)]) + ' "$@"\n',
                  0o755)
        validate(release)
        write(release / 'versions.json', json.dumps(versions))
        return release
    except BaseException:
        shutil.rmtree(release)
        raise


def activate(release):
    if release is None:
        return
    with tempfile.TemporaryDirectory(dir=INSTALL) as temporary:
        pointer = Path(temporary) / 'current'
        pointer.symlink_to(release, target_is_directory=True)
        pointer.replace(CURRENT)
