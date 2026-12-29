#!/usr/bin/env python3
"""Forward bounded native control events. Never grants permissions or launches agents."""
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    payload = json.load(sys.stdin)
    if not payload.get('session_id') or not isinstance(payload.get('cwd'), str):
        return
    arguments = [str(Path(__file__).with_name('oh')), '--root', payload['cwd'],
                 'native-control', sys.argv[1]]
    os.environ['OH_NATIVE_CONTROL_LAUNCHER'] = arguments[0]
    # Codex already bounds each event. A second, shorter deadline can kill
    # PreToolUse before it records the command. Reuse the launcher's Python.
    reuse_python = sys.flags.utf8_mode if os.name == 'nt' else sys.flags.isolated and sys.argv[1] == 'codex'
    if reuse_python:
        import io
        import runpy
        sys.stdin = io.StringIO(json.dumps(payload))
        sys.argv = arguments
        runpy.run_path(sys.argv[0], run_name='__main__')
        return
    # Other launchers still need the isolated subprocess and its original input.
    command = [sys.executable, '-I', *(['-X', 'utf8'] if os.name == 'nt' else []), *arguments]
    done = subprocess.run(command, input=json.dumps(payload), capture_output=True,
                          text=True, encoding='utf-8', timeout=2.5, env=os.environ.copy())
    if done.returncode:
        print('OH could not verify native Stop control: ' + done.stderr.strip()[-500:], file=sys.stderr)
        raise SystemExit(1)
    elif done.stdout.strip():
        print(done.stdout.strip())


try:
    main()
except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
    print('OH native control is unavailable: ' + str(exc), file=sys.stderr)
    raise SystemExit(1)
