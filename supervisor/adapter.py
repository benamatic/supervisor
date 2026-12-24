"""Read-only project inventories and bounded task selection for the supervisor.

No product code is imported. Git is used only to enumerate the working tree.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
from pathlib import Path, PurePosixPath


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path: Path) -> str:
    from inventory import sha
    return sha(path)


def json_hash(value) -> str:
    raw = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def checked_file(root: Path, name: str) -> Path:
    # Git path names use forward slashes. Reject traversal and links, including
    # Windows junctions that resolve outside the working tree.
    relative = PurePosixPath(name)
    if not name or relative.is_absolute() or ".." in relative.parts or ":" in name or "\\" in name:
        raise ValueError(f"Unsafe inventory path: {name!r}")
    path = root.joinpath(*relative.parts)
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError(f"Inventory path escapes the working tree: {name!r}")
    return path


def git_names(root: Path) -> list[str]:
    raw = subprocess.check_output(
        ["git", "--no-optional-locks", "-C", str(root), "ls-files", "-z",
         "--cached", "--others", "--exclude-standard"], timeout=60
    )
    return sorted(set(raw.decode("utf-8", "surrogateescape").split("\0")) - {""})


def excluded_source_path(name: str, exclusions: list[str]) -> bool:
    normalized = os.path.normcase(name).replace("\\", "/").rstrip("/")
    for entry in exclusions:
        prefix = os.path.normcase(entry).replace("\\", "/").rstrip("/")
        if normalized == prefix or normalized.startswith(prefix + "/"):
            return True
    return False


def validate_source_excludes(root: Path, exclusions) -> None:
    if not isinstance(exclusions, list):
        raise ValueError("source_excludes must be an array of relative tooling directories")
    for name in exclusions:
        if not isinstance(name, str) or not PurePosixPath(name).parts:
            raise ValueError("Invalid source exclusion")
        checked_file(root, name)
        if (root / ".git").exists():
            tracked = subprocess.check_output(["git", "--no-optional-locks", "--literal-pathspecs", "-C", str(root),
                "ls-files", "-z", "--cached", "--", name], timeout=60)
            if tracked:
                raise ValueError("Source exclusion overlaps tracked product files: " + name)


def checkout_excludes(source: Path, checkout: Path) -> list[str]:
    source, checkout = source.resolve(), checkout.resolve()
    if source != checkout and checkout.is_relative_to(source):
        exclusions = [checkout.relative_to(source).as_posix()]
        validate_source_excludes(source, exclusions)
        return exclusions
    return []


def fixture_names(root: Path, exclusions=()) -> list[str]:
    excluded = {".git", "__pycache__", ".pytest_cache", ".venv"}
    names = []
    for base, directories, files in os.walk(root, followlinks=False):
        directories[:] = [name for name in directories if name not in excluded and
                          not excluded_source_path((Path(base) / name).relative_to(root).as_posix(), exclusions)]
        for name in directories:
            path = Path(base) / name
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError(f"Linked directory in disposable workspace: {path}")
        names.extend((Path(base) / name).relative_to(root).as_posix() for name in files)
    return sorted(names)


def source_names(config: dict) -> list[str]:
    root = Path(config["source_root"]).resolve()
    exclusions = [] if config.get("_staged") else config.get("source_excludes", [])
    if config["mode"] == "project" and not config.get("_staged") and (root / ".git").exists():
        names = git_names(root)
    else:
        names = sorted(set(fixture_names(root, exclusions)) | set(config.get("_inventory_names", [])))
    return [name for name in names if not excluded_source_path(name, exclusions)]


def snapshot(config: dict) -> dict:
    root = Path(config["source_root"]).resolve()
    if not root.is_dir():
        raise ValueError(f"Missing source directory: {root}")
    mode = config["mode"]
    if mode not in ("fixture", "project"):
        raise ValueError(f"Unknown profile mode: {mode}")
    names = source_names(config)
    files = {}
    for name in names:
        path = checked_file(root, name)
        if mode != "project" or path.is_file():
            files[name] = digest(path) if path.is_file() else None
    tree_id = json_hash(list(files.items()))
    return {"source_id": tree_id, "tree_id": tree_id, "files": files,
            "candidate_id": ("project-" if mode == "project" else "fixture-") + tree_id[:12],
            "candidate_matches_source": True}

def _short(value, length=240) -> str:
    return str(value or "").replace("\r", " ").replace("\n", " ")[:length]


def _unique(values):
    return list(dict.fromkeys(value for value in values if isinstance(value, str) and value))


def make_packet(config: dict, state: dict) -> dict:
    if config["mode"] not in ("fixture", "project"):
        raise ValueError("Unknown profile mode")
    tasks = read_json(Path(config["tasks_file"]))
    if isinstance(tasks, dict):
        tasks = tasks["tasks"]
    references = [str(config["tasks_file"])]
    if config.get("requirements_file"):
        references.append(str(config["requirements_file"]))
    references.extend(str(path) for value in config.get("codex_read_roots", [])
                      if (path := Path(value)).is_file() and path.suffix.lower() in (".md", ".json", ".txt"))
    return {"objective": config.get("objective", "Complete the isolated fixture acceptance tasks"),
            "ready_tasks": tasks, "blockers": config.get("blockers", []),
            "references": list(dict.fromkeys(references))}
