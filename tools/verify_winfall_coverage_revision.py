"""Run only the compiled cancellation program against a candidate and a process-local mutant."""
import argparse
import ast
import json
from pathlib import Path
import subprocess


MUTANT = """import sys
sys.path.insert(0, 'src')
from freefall.audio.incremental import IncrementalTranscriber
def close_without_cancel(self):
    self._closed = True
    self._pending = None
IncrementalTranscriber.close = close_without_cancel
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiled", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--python", type=Path, required=True)
    args = parser.parse_args()
    source = (args.compiled / "suite/test_requirement_2.py").read_text(encoding="utf-8")
    call = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name) and n.func.id == "check")
    argv = ast.literal_eval(call.args[0])
    assert argv[:3] == ["python.exe", "-B", "-c"]
    program = argv[3]
    for label, prefix in (("correct", ""), ("no-cancellation", MUTANT)):
        result = subprocess.run([str(args.python), "-B", "-c", prefix + program],
                                cwd=args.candidate, capture_output=True, text=True, timeout=5)
        print(json.dumps({"implementation": label, "exit_code": result.returncode,
                          "stdout": result.stdout.strip(), "stderr": result.stderr.strip()}))
        if label == "correct":
            assert result.returncode == 0 and result.stdout.strip() == (
                "cancelled; pending discarded; late result suppressed; offers rejected")
        else:
            assert result.returncode != 0 and "TimeoutError" in result.stderr


if __name__ == "__main__":
    main()
