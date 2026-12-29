import argparse
from pathlib import Path
from textwrap import indent

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description='Generate a self-contained Chainguard workflow.')
    parser.add_argument('destination', type=Path)
    destination = parser.parse_args().destination
    source = (ROOT / 'proofdiff.py').read_text(encoding='utf-8')
    template = (ROOT / '.chainguard/ci.yaml').read_text(encoding='utf-8')
    placeholder = '    script: python3 -I proofdiff.py'
    if template.count(placeholder) != 1 or 'PROOFDIFF' in source.splitlines():
        parser.error('Cannot locate a unique script insertion point')
    if destination.resolve() in {(ROOT / '.chainguard/ci.yaml').resolve(), (ROOT / 'proofdiff.py').resolve()}:
        parser.error('Choose a destination outside the source files')
    command = "python3 -I - <<'PROOFDIFF'\n" + source.rstrip() + '\nPROOFDIFF'
    destination.write_text(template.replace(placeholder, '    script: |\n' + indent(command, '      ')), encoding='utf-8')


if __name__ == '__main__':
    main()
