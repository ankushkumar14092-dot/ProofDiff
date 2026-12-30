import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tomllib
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

RUFF_VERSION = '0.17.8'
ESLINT_VERSION = '10.17.0'
WOLFI_ESLINT = Path('/usr/lib/node_modules/eslint/bin/eslint.js')
JS_RULES = ('no-debugger', 'no-eval', 'no-implied-eval', 'no-new-func', 'no-script-url')
SCANNERS = {'.py': 'ruff', '.js': 'eslint', '.cjs': 'eslint', '.mjs': 'eslint'}
MAX_FILES = 100
MAX_BYTES = 1_048_576
CONFIG_NAMES = {'ruff.toml', '.ruff.toml', 'pyproject.toml'}
ADVICE = {
    'S101': 'Use explicit runtime validation instead of assert, or review the test-only exception.',
    'S105': 'Remove embedded credentials. Use an approved secret provider or a documented test fixture.',
    'S106': 'Pass credentials from an approved secret provider rather than a literal.',
    'S107': 'Remove the credential default and require an explicit value.',
    'no-debugger': 'Remove the debugging statement before shipping. Keep debugging local.',
    'no-eval': 'Replace dynamic code execution with an explicit operation or a data parser.',
    'no-implied-eval': 'Use a callback instead of a string of code.',
    'no-new-func': 'Use a statically defined function instead of generating one from text.',
    'no-script-url': 'Replace the script URL with a safe destination and an event handler.',
}


class Incomplete(Exception):
    pass


def run(*command, data=None, accepted=(0,)):
    tool = command[0]
    stage = 'version check' if '--version' in command else 'scan' if data is not None else command[1]
    timeout = 90 if tool == 'eslint' else 15
    if command[0] == 'eslint' and os.environ.get('CHAINGUARD_BASE_REVISION') and WOLFI_ESLINT.is_file():
        command = ('node', str(WOLFI_ESLINT), *command[1:])
    try:
        result = subprocess.run(command, check=False, input=data or b'', capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise Incomplete(f'{tool} {stage} timed out after {timeout}s') from error
    except OSError as error:
        raise Incomplete(f'{command[0]} unavailable: {error.strerror}') from error
    if result.returncode not in accepted:
        raise Incomplete(f'{tool} {stage} failed (exit {result.returncode})')
    return result.stdout


def resolve(ref):
    return run('git', 'rev-parse', '--verify', '--end-of-options', ref + '^{tree}').strip().decode()


def changes(base, head):
    raw = run('git', 'diff', '--no-ext-diff', '--no-textconv', '--raw', '--no-abbrev',
              '--find-renames', '-z', base, head, '--')
    records = iter(raw.split(b'\0'))
    for record in records:
        if not record:
            break
        old_mode, new_mode, old_id, new_id, status = record[1:].decode().split()
        old_path = next(records).decode()
        new_path = next(records).decode() if status.startswith('R') else old_path
        yield (old_mode, old_id, old_path), (new_mode, new_id, new_path)


def blob(entry):
    mode, object_id, path = entry
    if mode == '000000':
        return b''
    if mode not in ('100644', '100755'):
        raise Incomplete(f'{path!a}: expected a regular file')
    if int(run('git', 'cat-file', '-s', object_id)) > MAX_BYTES:
        raise Incomplete(f'{path!a}: exceeds the 1 MiB input limit')
    return run('git', 'cat-file', 'blob', object_id)


def config(entry):
    mode, _, path = entry
    name = PurePosixPath(path).name
    if name not in CONFIG_NAMES or mode == '000000':
        return None
    try:
        contents = tomllib.loads(blob(entry).decode())
    except ValueError as error:
        raise Incomplete(f'{path!a}: unreadable TOML') from error
    if name == 'pyproject.toml':
        tool = contents.get('tool', {})
        if not isinstance(tool, dict):
            raise Incomplete(f'{path!a}: invalid tool table')
        return tool.get('ruff')
    return contents


def diagnostics(source, ignore):
    flags = ['--ignore-noqa'] if ignore else []
    output = run('ruff', 'check', '--isolated', '--no-cache', '--select', 'S',
                 '--output-format', 'json', '--stdin-filename', 'input.py', *flags, '-',
                 data=source, accepted=(0, 1))
    findings = json.loads(output)
    if not isinstance(findings, list):
        raise Incomplete('Unexpected Ruff output')
    locations = Counter()
    for issue in findings:
        code = issue['code']
        if not isinstance(code, str) or not code.startswith('S') or not code[1:].isdigit():
            raise Incomplete('Ruff returned a non-security diagnostic; check file syntax')
        location = issue['location']
        locations[code, location['row'], location['column']] += 1
    return locations


def identities(tree, locations, lines):
    points = sorted({(line, len(lines[line - 1][:column - 1].encode()))
                     for _, line, column in locations})
    context = {}
    scopes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

    def visit(node, scope):
        if isinstance(node, scopes):
            scope = (*scope, node.name)
        if isinstance(node, ast.stmt):
            start = bisect_left(points, (node.lineno, node.col_offset))
            end = bisect_left(points, (node.end_lineno, node.end_col_offset))
            for point in points[start:end]:
                context[point] = (scope, node)
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    if points:
        visit(tree, ())
    statements = {}
    for code, line, column in sorted(locations.elements(), key=lambda item: item[1:]):
        point = line, len(lines[line - 1][:column - 1].encode())
        if point not in context:
            raise Incomplete('Could not match a diagnostic to a Python statement')
        scope, statement = context[point]
        if statement not in statements:
            statements[statement] = ast.dump(statement, include_attributes=False)
        identity = (code, scope, statements[statement])
        yield identity, line, column


@dataclass
class Snapshot:
    hidden: list
    visible: list


def javascript(source, suffix, text):
    rules = [argument for rule in JS_RULES for argument in ('--rule', rule + ':error')]
    command = ['eslint', '--no-config-lookup', '--no-ignore', '--stdin', '--stdin-filename',
               'input' + suffix, '--format', 'json', *rules]

    def execute(*flags):
        result, = json.loads(run(*command, *flags, data=source, accepted=(0, 1)))
        if result['fatalErrorCount'] or not isinstance(result['messages'], list):
            raise Incomplete('JavaScript parsing failed')
        found = Counter()
        for message in result['messages']:
            rule = message['ruleId']
            if rule is None and message['severity'] == 2:
                raise Incomplete('ESLint returned a configuration error')
            if rule in JS_RULES:
                found[rule, message['line'], message['column']] += 1
        return found

    visible = execute()
    raw = execute('--no-inline-config')
    if visible - raw:
        raise Incomplete('Inconsistent inline ESLint configuration')
    lines = re.split(r'\r\n?|\n|\u2028|\u2029', text)

    def signatures(found):
        for rule, row, column in found.elements():
            line = re.sub(r'\s*(?://|/\*)\s*eslint-disable-line\b.*$', '', lines[row - 1])
            yield (rule, line.strip()), row, column

    return Snapshot(list(signatures(raw - visible)), list(signatures(visible)))


def scan(entry, scanner):
    mode, _, path = entry
    suffix = PurePosixPath(path).suffix
    if mode == '000000' or SCANNERS.get(suffix) != scanner:
        return Snapshot([], [])
    source = blob(entry)
    try:
        text = source.decode('utf-8-sig')
        if scanner == 'eslint':
            return javascript(source, suffix, text)
        lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
        tree = ast.parse(text)
        visible = diagnostics(source, False)
        raw = diagnostics(source, True)
        if visible - raw:
            raise Incomplete('Normal and audit scans disagree')
        return Snapshot(list(identities(tree, raw - visible, lines)), list(identities(tree, visible, lines)))
    except (SyntaxError, UnicodeDecodeError, RecursionError, ValueError) as error:
        raise Incomplete(f'{path!a}: unable to parse source or scanner output') from error


def compare(old, new, path):
    inherited = Counter(key for key, _, _ in old.hidden)
    exposed = Counter(key for key, _, _ in old.visible)
    for key, line, column in new.hidden:
        if inherited[key]:
            inherited[key] -= 1
            continue
        kind = 'newly_hidden'
        if exposed[key]:
            kind = 'visible_to_hidden'
            exposed[key] -= 1
        code = key[0]
        yield {'path': path, 'line': line, 'column': column, 'rule': code, 'change': kind,
               'action': ADVICE.get(code, f'Review {code}. Fix the cause or request an independent exception review.')}


def verify_version(scanner):
    expected = f'ruff {RUFF_VERSION}' if scanner == 'ruff' else f'v{ESLINT_VERSION}'
    if run(scanner, '--version').decode().strip() != expected:
        raise Incomplete(f'Expected {scanner} version {expected}; install the pinned version')
    return RUFF_VERSION if scanner == 'ruff' else ESLINT_VERSION


def check(base, head):
    if run('git', 'rev-parse', '--show-prefix').strip():
        raise Incomplete('Run ProofDiff from the Git repository root')
    base_tree, head_tree = resolve(base), resolve(head)
    report = {'schema': 2, 'base_tree': base_tree, 'head_tree': head_tree, 'scanners': {},
              'files': [], 'findings': [], 'policy_review': [], 'skipped': [], 'errors': []}
    planned = []
    for old, new in changes(base_tree, head_tree):
        path = new[2]
        names = [PurePosixPath(entry[2]).name for entry in (old, new)]
        try:
            before, after = config(old), config(new)
            if (before != after or (after is not None and old[2] != path)
                    or any(name.startswith(('eslint.config.', '.eslintrc', '.eslintignore')) for name in names)):
                report['policy_review'].append(path)
        except Incomplete as error:
            report['errors'].append({'path': path, 'reason': str(error)})
        scanner = SCANNERS.get(PurePosixPath(path).suffix)
        if new[0] != '000000' and old[2] != path and PurePosixPath(old[2]).suffix in SCANNERS and not scanner:
            report['errors'].append({'path': path, 'reason': 'Renamed from a supported file to an unsupported extension; verify scope.'})
        if not scanner or new[0] == '000000':
            report['skipped'].append({'path': path, 'reason': 'deleted' if new[0] == '000000' else 'out of scope'})
            continue
        planned.append((old, new, scanner))
    for index, (old, new, scanner) in enumerate(planned):
        path = new[2]
        try:
            if index >= MAX_FILES:
                raise Incomplete('File limit exceeded; split the review')
            if scanner not in report['scanners']:
                report['scanners'][scanner] = verify_version(scanner)
            previous, candidate = scan(old, scanner), scan(new, scanner)
        except Incomplete as error:
            report['errors'].append({'path': path, 'scanner': scanner, 'reason': str(error)})
            continue
        report['files'].append({'path': path, 'scanner': scanner, 'hidden_before': len(previous.hidden),
                                'hidden_after': len(candidate.hidden), 'visible_before': len(previous.visible),
                                'visible_after': len(candidate.visible)})
        report['findings'].extend(compare(previous, candidate, path))
    completed = len(report['files'])
    report['coverage'] = {'expected': len(planned), 'completed': completed,
                          'missing': len(planned) - completed, 'skipped': len(report['skipped'])}
    report['status'] = 'incomplete' if report['errors'] else 'fail' if report['findings'] else 'pass'
    return report


def render(report):
    if 'error' in report:
        print('ProofDiff | INCOMPLETE |', report['error'])
        return
    for path in report['policy_review']:
        print(f'REVIEW {path!a}: scanner configuration changed. Verify scope independently.')
    coverage = report['coverage']
    if not coverage['expected'] and not report['errors']:
        return
    print(f"ProofDiff | {report['status'].upper()} | {coverage['completed']}/{coverage['expected']} in-scope files scanned")
    for error in report['errors']:
        print(f"INCOMPLETE {error['path']!a}: {error['reason']}")
    for summary in report['files']:
        print(f"{summary['path']!a}  {summary['scanner']}  visible {summary['visible_before']} -> {summary['visible_after']}"
              f"  hidden {summary['hidden_before']} -> {summary['hidden_after']}")
    for item in report['findings']:
        print(f"{item['path']!a}:{item['line']}:{item['column']}  {item['rule']}  {item['change']}")
        print('  Fix:', item['action'])
    if report['status'] == 'pass':
        print('No newly hidden findings in the selected profiles.')


def main():
    parser = argparse.ArgumentParser(description='Compare suppressed Ruff security findings in two Git trees.')
    parser.add_argument('--base', default=os.environ.get('CHAINGUARD_BASE_REVISION'))
    parser.add_argument('--head', default='HEAD')
    parser.add_argument('--json', action='store_true')
    options = parser.parse_args()
    try:
        if not options.base:
            raise Incomplete('Set --base or CHAINGUARD_BASE_REVISION to the reviewed revision')
        report = check(options.base, options.head)
    except Incomplete as error:
        report = {'status': 'incomplete', 'error': str(error)}
    except (KeyError, TypeError, ValueError, IndexError, StopIteration, RecursionError):
        report = {'status': 'incomplete', 'error': 'Malformed Git, scanner or source input'}
    if options.json:
        print(json.dumps(report, indent=2))
    else:
        render(report)
    return {'pass': 0, 'fail': 1, 'incomplete': 2}[report['status']]


if __name__ == '__main__':
    sys.exit(main())
