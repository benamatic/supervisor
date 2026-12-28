"""Read-only project inventories and bounded task selection for the supervisor.

No product code is imported. Git is used only to enumerate the working tree.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from contextlib import nullcontext
from pathlib import Path, PurePosixPath


def issue_gateway(config):
    """Load the optional external authorization adapter at the local boundary."""
    if config.get("adapter_module") == "github_issues":
        import github_issues
        return github_issues
    return None


def assignment_monitor(config, state):
    gateway = issue_gateway(config)
    return gateway.AssignmentMonitor(config, state) if gateway else nullcontext()


def authorized_ids(config, state, ids):
    gateway = issue_gateway(config)
    return gateway.dispatch_ids(config, state, ids) if gateway else list(ids)


def assignment_authorized(config, state, task_id):
    gateway = issue_gateway(config)
    return gateway.eligible(config, task_id, state) if gateway else True


def git_environment():
    # Command-scoped credential configuration can contain empty values that
    # Windows process creation drops. Local inventory needs no credential helpers.
    return {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_CONFIG_")}


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path: Path) -> str:
    from inventory import sha
    return sha(path)


def json_hash(value) -> str:
    raw = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def executable_modes(root, files):
    if os.name == "nt":
        return {}
    return {name: mode for name, digest in files.items() if digest is not None
            and (mode := (root / name).stat().st_mode & 0o111)}


def git_index(root):
    """Read a single Git index observation for tracked names and Windows modes."""
    raw = subprocess.check_output(["git", "--no-optional-locks", "-C", str(root),
        "ls-files", "-z", "--stage", "--recurse-submodules"], timeout=60, env=git_environment(),
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    entries = []
    for row in raw.decode("utf-8", "surrogateescape").split("\0"):
        if row:
            metadata, name = row.split("\t", 1)
            entries.append((metadata.split(), name))
    return entries


def windows_git_modes(root, files, index=None):
    """Windows has no executable bit. Preserve Git's index modes as topology."""
    if os.name != "nt" or not (root / ".git").exists():
        return {}
    modes = {}
    for (mode, _, stage), name in git_index(root) if index is None else index:
        if stage != "0":
            raise ValueError("Resolve Git index conflicts before supervision")
        if mode not in ("100644", "100755", "120000"):
            raise ValueError("Unsupported Git topology: " + name)
        # Windows may check out a Git symlink as a regular file containing its
        # target. Preserve that index mode alongside the materialized content.
        if mode in ("100755", "120000") and files.get(name) is not None:
            modes[name] = mode
    return modes


def tree_identity(files, modes):
    items = list(files.items())
    return json_hash([items, sorted(modes.items())]) if modes else json_hash(items)


def checked_file(root: Path, name: str) -> Path:
    # Git path names use forward slashes. Reject traversal and links, including
    # Windows junctions that resolve outside the working tree.
    from project_scope import relative_path
    relative = relative_path(name)
    path = root.joinpath(*relative.parts)
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError(f"Inventory path escapes the working tree: {name!r}")
    return path


def git_names(root: Path, index=None) -> list[str]:
    tracked = git_tracked_names(root, index)
    others = subprocess.check_output(["git", "--no-optional-locks", "-C", str(root), "ls-files",
        "-z", "--others", "--exclude-standard"], timeout=60, env=git_environment(),
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    return sorted(set(tracked) | (set(others.decode("utf-8", "surrogateescape").split("\0")) - {""}))


def git_tracked_names(root: Path, index=None) -> list[str]:
    names = []
    for (mode, _, _), name in git_index(root) if index is None else index:
        if mode == "160000":
            raise ValueError("Initialize the pinned submodule before adoption: " + name)
        names.append(name)
    return names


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
                "ls-files", "-z", "--cached", "--", name], timeout=60, env=git_environment(),
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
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


def source_names(config: dict, *, index=None) -> list[str]:
    root = Path(config["source_root"]).resolve()
    exclusions = [] if config.get("_staged") else config.get("source_excludes", [])
    if config["mode"] == "project" and not config.get("_staged") and (root / ".git").exists():
        names = git_names(root, index)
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
    index = git_index(root) if mode == "project" and not config.get("_staged") and (root / ".git").exists() else None
    names = source_names(config, index=index)
    files = {}
    for name in names:
        path = checked_file(root, name)
        if mode != "project" or path.is_file():
            files[name] = digest(path) if path.is_file() else None
    modes = executable_modes(root, files)
    git_modes = windows_git_modes(root, files, index) if mode == "project" else {}
    tree_id = tree_identity(files, modes)
    return {"source_id": tree_id, "tree_id": tree_id, "files": files,
            "candidate_id": ("project-" if mode == "project" else "fixture-") + tree_id[:12],
            "candidate_matches_source": True, **({"executable_modes": modes} if modes else {}),
            **({"git_modes": git_modes} if os.name == "nt" and mode == "project" else {})}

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
