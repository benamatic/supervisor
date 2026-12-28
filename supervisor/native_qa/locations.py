"""Passive tool lookup. Only an explicit operator action can persist a custom path."""
import json
import os
from pathlib import Path
import shutil
import sys
import uuid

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


def find(key):
    saved = config(key)
    try:
        custom = json.loads(saved.read_text(encoding="utf8"))["directory"]
    except (ValueError, KeyError, TypeError, OSError):
        custom = None
    exe = shutil.which(TOOLS[key][0])
    for value in (os.environ.get("SUPERVISOR_"+key.upper()+"_ROOT"), custom,
                  Path(exe).parent if exe else None, defaults()[key], Path("/usr/local/bin"), Path("/opt/homebrew/bin")):
        found = resolve(key, value)
        if found:
            return str(found)
    return ""


def remember(key, folder):
    path = config(key)
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_suffix("."+uuid.uuid4().hex)
    temp.write_text(json.dumps({"directory":str(folder)}), encoding="utf8")
    os.replace(temp, path)


def docker():
    folder = find("docker")
    return str(Path(folder)/("docker.exe" if os.name == "nt" else "docker")) if folder else "docker"
