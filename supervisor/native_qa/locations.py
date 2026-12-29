"""Passive tool lookup. Only an explicit operator action can persist a custom path."""
import json
import os
from pathlib import Path
import shutil
import sys
import uuid
import time

TOOLS = {"qemu": ("qemu-system-x86_64","qemu-img"), "docker": ("docker",)}


def defaults():
    if os.name == "nt":
        base = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
        return {"qemu":base/"qemu", "docker":base/"Docker/Docker"}
    return {"qemu":Path("/usr/bin"), "docker":Path("/Applications/Docker.app" if sys.platform == "darwin" else "/usr/bin")}


def config(key):
    return Path(os.environ.get("LOCALAPPDATA", Path.home()/".local/share"))/"Supervisor/infrastructure"/(key+".json")


def resolve(key, directory):
    if not directory:
        return None
    folder = Path(directory)
    if not folder.is_absolute() or str(folder).startswith(("//","\\\\")):
        return None
    suffix = ".exe" if os.name == "nt" else ""
    folders = [folder] if key == "qemu" else [folder,folder/"resources/bin",folder/"Contents/Resources/bin"]
    return next((p for p in folders if all((p/(name+suffix)).is_file() for name in TOOLS[key])), None)


def saved_folder(key):
    saved = config(key)
    try:
        return Path(json.loads(saved.read_text(encoding="utf8"))["directory"])
    except (ValueError, KeyError, TypeError, OSError):
        return None


def find(key):
    custom = saved_folder(key)
    preferred = resolve(key, os.environ.get("SUPERVISOR_"+key.upper()+"_ROOT")) or resolve(key, custom)
    if preferred:
        return str(preferred)
    exe = shutil.which(TOOLS[key][0])
    for value in (Path(exe).parent if exe else None, defaults()[key], Path("/usr/local/bin"), Path("/opt/homebrew/bin")):
        found = resolve(key, value)
        if found:
            return str(found)
    return ""


def remember(key, folder):
    if saved_folder(key) == Path(folder):
        return
    path = config(key)
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_suffix("."+uuid.uuid4().hex)
    temp.write_text(json.dumps({"directory":str(folder)}), encoding="utf8")
    try:
        for delay in (0.02, 0.05, 0.1, 0.2, None):
            try:
                os.replace(temp, path)
                return
            except PermissionError:
                if saved_folder(key) == Path(folder):
                    return
                if delay is None:
                    raise
                time.sleep(delay)
    finally:
        temp.unlink(missing_ok=True)


def docker():
    folder = find("docker")
    return str(Path(folder)/("docker.exe" if os.name == "nt" else "docker")) if folder else "docker"
