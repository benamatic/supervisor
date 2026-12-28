"""Measure the Python distribution. Keep Radon out of the installed runtime."""
import argparse
import ast
import json
from pathlib import Path
from statistics import mean
import subprocess

from radon.complexity import cc_visit_ast


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ".supervisor-release.json"


def definitions(node, prefix=""):
    for child in ast.iter_child_nodes(node):
        scope = prefix
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = prefix + child.name
            if not isinstance(child, ast.ClassDef):
                yield name, child
            scope = name + "."
        yield from definitions(child, scope)


def snapshot(revision):
    def read(path):
        if revision:
            return subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=ROOT)
        return (ROOT / path).read_bytes()

    files = json.loads(read(MANIFEST))["files"]
    for path in sorted(files):
        if path.endswith(".py"):
            tree = ast.parse(read(path), filename=path)
            for name, node in definitions(tree):
                yield path, name, node


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="Git revision for reporting new definitions above 10")
    args = parser.parse_args()
    prior = {(path, name) for path, name, _ in snapshot(args.base)} if args.base else set()
    rows = []
    for path, name, node in snapshot(None):
        # Visit each definition separately so nested functions count once and
        # class aggregates do not double count their methods.
        module = ast.Module(body=[node], type_ignores=[])
        score = cc_visit_ast(module)[0].complexity
        rows.append((score, path, name, node.lineno))
    if not rows:
        raise SystemExit("Empty Python inventory")
    average = mean(row[0] for row in rows)
    maximum = max(row[0] for row in rows)
    print(f"{len(rows)} definitions, mean {average:.4f}, maximum {maximum}")
    for score, path, name, line in sorted(rows, reverse=True):
        if score > 30 or (args.base and score > 10 and (path, name) not in prior):
            print(f"{path}:{line} {name} scored {score}")
    if maximum > 30 or average > 8:
        raise SystemExit("Complexity exceeds the distribution limits (mean 8, maximum 30)")


if __name__ == "__main__":
    main()
