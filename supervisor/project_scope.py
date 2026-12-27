"""Shared canonical path-scope semantics for approved project assignments."""
import os
from pathlib import Path, PurePosixPath
import stat


def relative_path(name):
    """Validate a forward-slash inventory path before filesystem checks."""
    path = PurePosixPath(name)
    if not name or path.is_absolute() or ".." in path.parts or ":" in name or "\\" in name:
        raise ValueError(f"Unsafe inventory path: {name!r}")
    return path


def reference_path(value, origin):
    """Resolve a reference at its contract origin without following links."""
    if not isinstance(value, (str, Path)) or not str(value):
        raise ValueError("Invalid reference path")
    path = Path(origin) / value
    if not path.is_absolute():
        raise ValueError("Reference origin must be absolute")
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current = current.parent if part == ".." else current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Reference path contains a link: " + str(current))
    return current.resolve()


def canonical_reference(ref, allowed):
    """Resolve a planning citation to its frozen evidence identity."""
    base = ref.split("#", 1)[0].replace("\\", "/")
    while base.startswith("./"):
        base = base[2:]
    if ref in ("context.json#/request", "context.json: request"):
        base = "client-request"
    if base not in allowed:
        matches = [name for name in allowed if name.casefold() == base.casefold()]
        if len(matches) == 1:
            base = matches[0]
    return base if base in allowed else ref


def canonical_scope(entries, files=()):
    if not isinstance(entries, list) or not entries:
        raise ValueError("Editable scope must contain relative paths")
    result = []
    for entry in entries:
        if entry == ".":
            result.append(entry)
            continue
        if not isinstance(entry, str):
            raise ValueError("Unsafe scope path")
        relative_path(entry)
        name = entry.rstrip("/")
        if any(p in ("", ".", ".git") for p in name.split("/")):
            raise ValueError("Unsafe scope path")
        if entry.endswith("/") or any(_normal(f).startswith(_normal(name) + "/") for f in files):
            name += "/"
        result.append(name)
    return list(dict.fromkeys(result))


def _normal(path):
    return os.path.normcase(path).replace("\\", "/")


def matches(name, entries):
    name = _normal(name)
    return any(entry == "." or (_normal(entry).endswith("/") and name.startswith(_normal(entry)))
               or name == _normal(entry) for entry in entries)


def within(child, parent):
    for entry in child:
        if entry == ".":
            if "." not in parent:
                return False
        elif entry.endswith("/"):
            if not any(p == "." or (p.endswith("/") and _normal(entry).startswith(_normal(p))) for p in parent):
                return False
        elif not matches(entry, parent):
            return False
    return True


def resolve_paths(base, mapping, keys, *, optional=False):
    """Normalize configured resource paths at the owning document's directory."""
    for key in keys:
        if not optional or mapping.get(key):
            mapping[key] = str((base / mapping[key]).resolve())


def native_resource_bindings(native):
    """Enumerate configured VM objects and coordinator endpoint objects."""
    vms = []
    endpoints = list((native.get("nodes") or {}).values())
    for recipe in (native.get("builds") or {}).values():
        remote = (recipe.get("remote") or {}).get("endpoint")
        if remote:
            endpoints.append(remote)
        vms.extend(vm for vm in ((recipe.get("guest_build") or {}).get("vm"),
                                  ((recipe.get("deployment") or {}).get("config") or {}).get("vm")) if vm)
    return vms, endpoints
