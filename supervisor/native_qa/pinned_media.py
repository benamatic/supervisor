"""Stage explicitly pinned host inputs for a restricted native media build."""
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile

from . import contracts as c
from .build import relative, sha

PREFIX = "__sqa_pinned"
MAX_INPUT_BYTES = 128 * 1024**2
MAX_INPUT_FILES = 2048
DEVICE_NAMES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
                *(f"lpt{i}" for i in range(1, 10))}


def _invalid_media_path(name, pin):
    return (
        relative(name) != name
        or name == "."
        or PurePosixPath(name).as_posix() != name
        or len(name) > 240
        or any(
            not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", part)
            or part.endswith(".")
            or part.split(".")[0].casefold() in DEVICE_NAMES
            for part in name.split("/")
        )
        or not isinstance(pin, dict)
        or set(pin) != {"path", "sha256"}
    )


def inputs(recipe):
    pins = recipe.get("pinned_inputs")
    if pins is None:
        return {}
    guest = recipe.get("guest_build")
    if (not isinstance(guest, dict) or guest.get("platform") not in ("windows", "linux")
            or not isinstance(guest.get("contract"), dict)):
        raise ValueError("Pinned media inputs require a restricted desktop guest build")
    if not isinstance(pins, dict) or not 1 <= len(pins) <= MAX_INPUT_FILES:
        raise ValueError("Invalid pinned media input inventory")
    result, seen = {}, set()
    total = 0
    for name, pin in sorted(pins.items()):
        if (_invalid_media_path(name, pin)):
            raise ValueError("Invalid pinned media input path")
        folded = name.casefold()
        if any(folded == old or folded.startswith(old + "/") or old.startswith(folded + "/") for old in seen):
            raise ValueError("Conflicting pinned media input paths")
        seen.add(folded)
        path = Path(pin["path"])
        if (not path.is_absolute() or path.resolve(strict=True) != path or not path.is_file()
                or path.is_symlink()):
            raise ValueError("Pinned media input must be a canonical regular file")
        expected = c.sha(pin["sha256"])
        total += path.stat().st_size
        if total > MAX_INPUT_BYTES or sha(path) != expected:
            raise ValueError("Pinned media input size or checksum differs")
        result[PREFIX + "/" + name] = (path, expected)
    return result


def resolve(builds, candidate, recipe, source=None, files=None, stop=lambda: False):
    """Keep pins in the approved recipe and out of the product candidate tree."""
    if "pinned_inputs" not in recipe:
        return builds.resolve(candidate, recipe, source, files, stop)
    pins = inputs(recipe)
    if source is None:
        if files is not None:
            raise ValueError("Pinned media source is missing")
        return builds.resolve(candidate, recipe, stop=stop)
    if not isinstance(files, dict) or any(
            name.split("/")[0].casefold() == PREFIX for name in files):
        raise ValueError("Candidate inventory overlaps pinned media inputs")
    inventory = dict(files, **{name: digest for name, (_, digest) in pins.items()})
    builds.root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pinned-media-", dir=builds.root.parent) as temporary:
        tree = Path(temporary)
        original = Path(source).resolve(strict=True)
        for name, expected in files.items():
            relative(name)
            if expected is None:
                continue
            path = original / name
            if path.is_symlink() or not path.resolve(strict=True).is_relative_to(original) or sha(path) != expected:
                raise ValueError("Pinned media candidate input changed")
            dest = tree / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
        for name, (path, expected) in pins.items():
            if stop():
                raise RuntimeError("Pinned media staging cancelled")
            dest = tree / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
            if sha(dest) != expected:
                raise ValueError("Pinned media input changed during staging")
        # Existing guest build isolation verifies this complete inventory before
        # invoking the candidate's build command under the restricted account.
        return builds.resolve(candidate, recipe, tree, inventory, stop)
