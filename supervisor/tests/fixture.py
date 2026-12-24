"""Create a self-contained disposable fixture, usable with fake or real Codex.

The destination must be absent or empty.
"""
import argparse
import json
from pathlib import Path
import sys


SOURCE = '''def add(a, b):
    return a - b


def multiply(a, b):
    return a + b  # multiply
'''

REGRESSIONS = '''import unittest
from calc import add, multiply


class ArithmeticTests(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(7, 3), 10)

    def test_multiply(self):
        self.assertEqual(multiply(7, 3), 21)


if __name__ == '__main__':
    unittest.main()
'''

# This validator is outside the editable source. Its process exit status, and
# not any model's assertion, decides whether the targeted acceptance test passed.
CHECK = '''import os
import json
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()
task = os.environ.get('AGENCY_TASK_ID')
cases = {'T-ADD': 'ArithmeticTests.test_add', 'T-MUL': 'ArithmeticTests.test_multiply'}
if task not in cases:
    raise SystemExit('Missing or unknown AGENCY_TASK_ID')
selected = ['test_calc.' + cases[task]]
# Revalidate earlier accepted regressions against this exact staged candidate.
state = Path(__file__).parent / 'state' / 'state.json'
if state.is_file():
    for decision in json.loads(state.read_text(encoding='utf-8'))['decisions']:
        previous = decision.get('task_id')
        if decision.get('outcome') == 'accepted' and previous in cases and previous != task:
            selected.append('test_calc.' + cases[previous])
raise SystemExit(subprocess.call([sys.executable, '-B', '-m', 'unittest', '-v',
                                  *selected], cwd=root))
'''


def create_fixture(directory, codex=None):
    root = Path(directory).resolve()
    if root.exists() and any(root.iterdir()):
        raise ValueError(f"Fixture destination must be empty: {root}")
    root.mkdir(parents=True, exist_ok=True)
    source = root / 'source'
    source.mkdir()
    (source / 'calc.py').write_text(SOURCE, encoding='utf-8')
    (source / 'test_calc.py').write_text(REGRESSIONS, encoding='utf-8')
    (root / 'check.py').write_text(CHECK, encoding='utf-8')
    tasks = [
        {'id': 'T-ADD', 'summary': 'Repair addition in calc.add',
         'scope': ['calc.py', 'test_calc.py'],
         'evidence': [str(source / 'test_calc.py')],
         'criteria': ['add(7, 3) returns 10; preserve the multiplication task']},
        {'id': 'T-MUL', 'summary': 'Repair multiplication in calc.multiply',
         'scope': ['calc.py', 'test_calc.py'],
         'evidence': [str(source / 'test_calc.py')],
         'criteria': ['multiply(7, 3) returns 21; preserve addition']},
    ]
    (root / 'tasks.json').write_text(json.dumps(tasks, indent=2), encoding='utf-8')
    if codex is None:
        codex = [sys.executable, '-B', str(Path(__file__).with_name('fake_codex.py').resolve())]
    config = {
        'mode': 'fixture', 'enabled': True,
        'source_root': str(source), 'state_dir': str(root / 'state'),
        'ownership_lock_root': str(root / 'locks'),
        'source_files': ['calc.py', 'test_calc.py'], 'tasks_file': str(root / 'tasks.json'),
        'codex': codex,
        'validation_commands': [[sys.executable, '-B', str(root / 'check.py')]],
        'max_packet_bytes': 16384,
    }
    config_path = root / 'config.json'
    config_path.write_text(json.dumps(config, indent=2), encoding='utf-8')
    return config_path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--real-codex', action='store_true',
                        help='configure installed codex for a real model probe')
    args = parser.parse_args()
    print(create_fixture(args.directory, ['codex', '-c', 'windows.sandbox=mxc'] if args.real_codex else None))
