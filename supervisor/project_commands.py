"""Canonical paths and working directories for pinned project commands."""
import json
from pathlib import Path, PurePosixPath


GROUPS = ("test_commands", "validation_commands")


def load(path):
    path = Path(path).resolve(strict=True)
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    native = data.get("native_qa") or {}

    def resolve_fields(row, keys):
        for key in keys:
            if row.get(key):
                row[key] = str((path.parent / row[key]).resolve())

    resolve_fields(native, ("install_root", "attestations"))
    for node in native.get("nodes", {}).values():
        resolve_fields(node, ("ca", "cert", "key"))
    for recipe in native.get("builds", {}).values():
        resolve_fields((recipe.get("remote") or {}).get("endpoint", {}), ("ca", "cert", "key"))
        deployment = recipe.get("deployment", {})
        resolve_fields(deployment.get("runtime", {}), ("python", "browser"))
        for vm in ((recipe.get("guest_build") or {}).get("vm") or {}, (deployment.get("config") or {}).get("vm") or {}):
            resolve_fields(vm, ("disk",))
            resolve_fields(vm.get("guest", {}), ("ca", "cert", "key"))
            resolve_fields(vm.get("qemu", {}), ("root",))
            for entry in vm.get("backing_chain", []):
                resolve_fields(entry, ("path",))
    resolve_fields((data.get("change_qa") or {}).get("dependency_manifest") or {}, ("path",))
    resolve_fields(data.get("python_dependencies") or {}, ("lock", "wheelhouse"))
    resolve_fields(data.get("npm_dependencies") or {}, ("cache", "cache_manifest", "node", "npm_cli"))
    for item in data.get("locked_dependencies", []):
        resolve_fields(item, ("cache", "cache_manifest"))
    qa = data.get("project_qa") or {}
    resolve_fields(qa, ("scratch_root",))
    for item in qa.get("system_tools", []):
        resolve_fields(item, ("path",))
    for item in qa.get("read_roots", []):
        resolve_fields(item, ("path", "manifest"))
    if "toolchain_roots" in data:
        if not isinstance(data["toolchain_roots"], list) or any(not isinstance(p, str) for p in data["toolchain_roots"]):
            raise ValueError("toolchain_roots must list explicitly selected runtime directories")
        data["toolchain_roots"] = [str((path.parent / p).resolve()) for p in data["toolchain_roots"]]
    return data


def working_directories(config):
    """Validate optional per-command directories; old argv-only profiles use root."""
    selected = config.get("command_working_directories", {})
    if not isinstance(selected, dict) or set(selected) - set(GROUPS):
        raise ValueError("Invalid command working directories")
    result = {}
    for group in GROUPS:
        rows = selected.get(group, ["."] * len(config.get(group, [])))
        if not isinstance(rows, list) or len(rows) != len(config.get(group, [])):
            raise ValueError("Each project command needs one working directory")
        for value in rows:
            if (not isinstance(value, str) or not value or "\\" in value or ":" in value
                    or PurePosixPath(value).is_absolute() or ".." in PurePosixPath(value).parts):
                raise ValueError("Command working directory must be inside the product")
        result[group] = rows
    return result
