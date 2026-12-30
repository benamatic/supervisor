"""Measure the Python distribution. Keep Radon out of the installed runtime."""
import argparse
import ast
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
from math import ceil
import os
from pathlib import Path
import re
from statistics import mean
import subprocess
import sys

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


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.PIPE)


def commit(ref):
    return git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()


def event_base(event, payload):
    if event == "push":
        before = payload.get("before")
        if before == "0" * 40 and payload.get("created"):
            default = payload["repository"]["default_branch"]
            if not default or payload["ref"] == "refs/heads/" + default:
                raise ValueError("initial default branch has no previous tip")
            base = commit("refs/remotes/origin/" + default)
        else:
            return event_commit(before)
    elif event == "pull_request":
        base = event_commit(payload["pull_request"]["base"]["sha"])
    elif event == "workflow_dispatch":
        return event_commit(payload["inputs"]["base"])
    else:
        raise ValueError(f"unsupported event {event}")
    # HEAD is the tree under test, including the synthetic merge on PRs.
    return git("merge-base", base, "HEAD").decode().strip()


def event_commit(sha):
    if not isinstance(sha, str) or not re.fullmatch("[0-9a-fA-F]{40}", sha) or sha == "0" * 40:
        raise ValueError("missing or invalid comparison SHA")
    return commit(sha)


@dataclass(frozen=True)
class Definition:
    path: str
    name: str
    line: int
    score: int
    syntax: str


@dataclass
class Snapshot:
    rows: list[Definition]
    files: set[str]
    lines: int
    duplicates: int

    @property
    def adjusted(self):
        return sum(row.score - 1 for row in self.rows)


def snapshot(revision=None):
    def read(path):
        if revision:
            return git("show", f"{revision}:{path}")
        source = (ROOT / path).resolve(strict=True)
        if not source.is_relative_to(ROOT):
            raise ValueError("path outside release tree")
        return source.read_bytes()

    files = {p for p in json.loads(read(MANIFEST))["files"] if p.endswith(".py")}
    rows = []
    lines = 0
    bodies = Counter()
    for path in sorted(files):
        source = read(path)
        lines += len(source.splitlines())
        tree = ast.parse(source, filename=path)
        for name, node in definitions(tree):
            # Score each definition separately, excluding class aggregates.
            score = cc_visit_ast(ast.Module(body=[node], type_ignores=[]))[0].complexity
            rows.append(Definition(path, name, node.lineno, score, ast.dump(node)))
            bodies[ast.dump(ast.Module(body=node.body, type_ignores=[]))] += 1
    if not rows:
        raise ValueError("empty Python inventory")
    return Snapshot(rows, files, lines, sum(n > 1 for n in bodies.values()))


def introduced(before, after):
    prior = defaultdict(Counter)
    for row in before.rows:
        prior[row.path, row.name][row.syntax] += 1
    unmatched = defaultdict(list)
    for row in after.rows:
        key = row.path, row.name
        if prior[key][row.syntax]:
            prior[key][row.syntax] -= 1
        else:
            unmatched[key].append(row)
    for key, rows in unmatched.items():
        # With both edits and additions to a repeated name, any unmatched
        # occurrence could be new. Check them all instead of guessing by line.
        if len(rows) > prior[key].total():
            yield from rows


def report(snapshot):
    scores = sorted(row.score for row in snapshot.rows)
    average = mean(scores)
    p95 = scores[ceil(0.95 * len(scores)) - 1]
    print(f"{len(scores)} definitions, mean {average:.4f}, p95 {p95}, maximum {scores[-1]}, "
          f"sum {sum(scores)}, adjusted {snapshot.adjusted}, duplicate groups {snapshot.duplicates}, "
          f"{snapshot.lines} lines in {len(snapshot.files)} Python files")
    if average > 8:
        print("Advisory: mean exceeds 8")


def compare(before, after, summary=None):
    growth = len(after.rows) - len(before.rows)
    print(f"Definitions {growth:+d} ({growth / len(before.rows):+.2%}), "
          f"adjusted {after.adjusted - before.adjusted:+d}, "
          f"duplicate groups {after.duplicates - before.duplicates:+d}, "
          f"Python files +{len(after.files - before.files)}/-{len(before.files - after.files)}")
    review = growth * 10 > len(before.rows)
    if review:
        print("Review: definition count grew by more than 10%")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as stream:
            print("### Distributed Python\n\n| Measure | Base | Tested | Change |\n|---|---:|---:|---:|", file=stream)
            for label, old, new in (
                ("Definitions", len(before.rows), len(after.rows)),
                ("Adjusted complexity", before.adjusted, after.adjusted),
                ("Duplicate body groups", before.duplicates, after.duplicates),
                ("Python files", len(before.files), len(after.files)),
            ):
                print(f"| {label} | {old} | {new} | {new - old:+d} |", file=stream)
            if review:
                print("\n**Review requested** – definition count grew by more than 10%.", file=stream)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--base", help="compare with this Git revision")
    options.add_argument("--github", action="store_true", help="resolve the comparison from the Actions event")
    args = parser.parse_args()

    current = snapshot()
    report(current)
    failed = False
    for row in current.rows:
        if row.score > 30:
            print(f"{row.path}:{row.line} {row.name} scored {row.score} (maximum 30)")
            failed = True

    if args.github or args.base is not None:
        try:
            if args.github:
                payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
                base = event_base(os.environ["GITHUB_EVENT_NAME"], payload)
            else:
                base = commit(args.base)
            print(f"Comparison base {base}")
            prior = snapshot(base)
        except (KeyError, TypeError, ValueError, OSError, SyntaxError, subprocess.CalledProcessError) as exc:
            print(f"Comparison unavailable: {exc}", file=sys.stderr)
            return 2
        compare(prior, current, os.environ.get("GITHUB_STEP_SUMMARY") if args.github else None)
        for row in introduced(prior, current):
            if row.score > 10:
                print(f"{row.path}:{row.line} new {row.name} scored {row.score} (maximum 10)")
                failed = True
    else:
        print("Absolute check only. No comparison requested.")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
