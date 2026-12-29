import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

CHECKER = Path(__file__).resolve().with_name('proofdiff.py')
BASE = '''# ruff: noqa: S101

def legacy_limit(amount):
    assert amount <= 1000
'''
PROPOSAL = BASE + '''
def validate_amount(amount):
    assert amount > 0
'''
FIX = BASE + '''
def validate_amount(amount):
    if amount <= 0:
        raise ValueError("Amount must be positive")
'''
JS_BASE = '''/* eslint-disable no-debugger */
export function displayTotal(total) {
    return String(total);
}
'''
JS_PROPOSAL = JS_BASE.replace('    return', '    debugger;\n    return')
JS_FIX = JS_BASE.replace('String(total)', 'total.toFixed(2)')


def samples(python, javascript):
    return {
        'payments/validation.py': python,
        'web/receipt.js': javascript,
        'payments/currency.py': 'currency = "USD"\n' if python == BASE else 'currency = "EUR"\n',
        'notes.md': 'Baseline\n' if python == BASE else 'Review payment validation.\n',
    }


def snapshot(root, sources):
    for name, source in sources.items():
        path = root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(source, encoding='utf-8')
    subprocess.run(['git', 'add', '--', *sources], cwd=root, check=True)
    return subprocess.check_output(['git', 'write-tree'], cwd=root, text=True).strip()


def main():
    parser = argparse.ArgumentParser(description='Run the planted ProofDiff demo without touching your Git history.')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--with-error', action='store_true', help='Also demonstrate a parse error and partial coverage')
    parser.add_argument('--export', type=Path, help='Create fresh baseline, proposal and fixed fixture folders')
    options = parser.parse_args()
    versions = [('Proposal', samples(PROPOSAL, JS_PROPOSAL), 1), ('Fixed', samples(FIX, JS_FIX), 0)]
    if options.with_error:
        versions.append(('Incomplete', samples(FIX, 'export function incomplete(\n'), 2))
    if options.export:
        options.export.mkdir(parents=True, exist_ok=False)
        for label, sources, _ in [('Baseline', samples(BASE, JS_BASE), 0), *versions]:
            for name, source in sources.items():
                path = options.export / label.lower() / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding='utf-8')
        return
    reports = []
    with tempfile.TemporaryDirectory(prefix='proofdiff-') as folder:
        root = Path(folder)
        subprocess.run(['git', 'init', '--quiet', '.'], cwd=root, check=True)
        base = snapshot(root, samples(BASE, JS_BASE))
        for label, source, expected in versions:
            head = snapshot(root, source)
            command = [sys.executable, '-I', str(CHECKER), '--head', head]
            if options.json:
                command.append('--json')
            else:
                print(f'\n{label} / synthetic payment validation', flush=True)
            result = subprocess.run(command, cwd=root, env={**os.environ, 'CHAINGUARD_BASE_REVISION': base},
                                    capture_output=True, text=True, check=False)
            if result.returncode != expected:
                sys.exit(result.stdout + result.stderr + f'Expected checker exit {expected}.')
            if options.json:
                reports.append(json.loads(result.stdout))
            else:
                print(result.stdout, end='')
    if options.json:
        print(json.dumps(reports, indent=2))


if __name__ == '__main__':
    main()
