"""Build the trusted Windows QA add-on offline using its pinned local Python."""
import base64
from importlib.metadata import distribution
import hashlib
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"supervisor"))
from native_qa import windows_source
from native_qa.build import sha

KIT = ROOT/"tools/windows_qa"
SCRIPTS = ("individual.py","toolkit.py","desktop_tools.py","media_tools.py","system_clip.py",
           "speech.ps1","probe.py","requirements-individual.txt","native_fixture.py","offline.py")


def pack(path):
    if sys.version_info[:2] != (3,13) or sys.prefix == sys.base_prefix:
        raise ValueError("Run with the toolkit CPython 3.13 virtual environment")
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name in SCRIPTS:
            bundle.write(KIT/name, name)
        root = Path(sys.base_prefix)
        for name in [*windows_source.runtime_files(), "python.exe"]:
            bundle.write(windows_source.checked(root,name), "runtime/"+name)
        for folder in ("tcl8.6","tk8.6"):
            rel="tcl/"+folder+"/tclIndex"
            bundle.write(windows_source.checked(root,rel), "runtime/"+rel)
        site = Path(sys.prefix)/"Lib/site-packages"
        for line in (KIT/"requirements-individual.txt").read_text().splitlines():
            name, version = line.split("==")
            if name == "coverage":
                continue
            dependency = distribution(name)
            if dependency.version != version:
                raise ValueError("Wrong installed version of "+name)
            for entry in dependency.files:
                rel = entry.as_posix()
                if ".." in entry.parts or "__pycache__" in entry.parts or not entry.hash:
                    continue
                # Only the existing Edge runtime is allowed. No browser installation,
                # SDK demos, dev shell scripts or dependency test suites in a guest.
                if (rel.startswith(("playwright/driver/package/bin/", "playwright/driver/package/lib/tools/skills/"))
                        or entry.suffix.lower() in (".cmd",".bat",".ps1",".sh")
                        or "tests" in entry.parts or "demos" in entry.parts):
                    continue
                source = windows_source.checked(site,rel)
                data = source.read_bytes()
                encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
                if entry.hash.mode != "sha256" or entry.hash.value != encoded:
                    raise ValueError("Changed wheel file "+rel)
                bundle.writestr("dependencies/"+rel,data)
    print(path,sha(path))


if __name__=="__main__":
    pack(Path(sys.argv[1]).resolve())
