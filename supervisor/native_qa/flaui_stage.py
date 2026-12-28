"""Optional private FlaUI dependency pins for the x64 CPython 3.15 guest."""
from pathlib import Path
import hashlib
import os
import zipfile

WHEELS = {
    "cffi-2.1.1-cp315-cp315-win_amd64.whl": "e6e8cff14d6fb0be70a09c0bdc58096f501952d04624ebf867e0e56da2df8960",
    "clr_loader-0.3.1-py3-none-any.whl": "cbad189de20d202a7d621956b0fc38049e13c9bf7ca2923441eff725cd121aa1",
    "execnet-2.1.2-py3-none-any.whl": "67fba928dd5a544b783f6056f449e5e3931a5c378b128bc18501f7ea79e296ec",
    "pycparser-3.12-py3-none-any.whl": "a076f3f489b39b43ed13563a1dafe42447445bec2e294154ec5c57fcdda4c85e",
    "pythonnet-3.2.1-cp311.cp312.cp313.cp314.cp315-none-any.whl": "dd5668b74b0c903d9a24e1ba86f728fc490f8e919d56b3c24bf06739b9ee2b7f",
    "robotframework-7.5.1-py3-none-any.whl": "a46196098d92a30cb8b68c426d8d9a35b048d7936fc2cd9959b8c5c6f57524c8",
    "robotframework_flaui-7.0.0-cp315-cp315-win_amd64.whl": "dad72d207fa55ab28ed198d3ea6e1720e4c55e4c677a1a441422eba082135543",
    "robotframework_pythonlibcore-4.6.0-py3-none-any.whl": "db8d707961a0b83a5497d9c02b8919805e47b73907d0a588c79593518dc133a7",
    "typing_extensions-4.16.0-py3-none-any.whl": "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8",
}


def selected():
    return bool(os.environ.get("SUPERVISOR_QA_FLAUI_WHEELHOUSE"))


def inventory():
    if not selected():
        return None
    probe = Path(__file__).with_name("flaui_probe.py")
    return {"wheels": WHEELS, "probe": hashlib.sha256(probe.read_bytes()).hexdigest()}


def stage(bundle):
    from .build import relative
    folder = Path(os.environ["SUPERVISOR_QA_FLAUI_WHEELHOUSE"]).resolve(strict=True)
    bundle.write(Path(__file__).with_name("flaui_probe.py"), "tools/flaui_probe.py")
    seen = set()
    for name, digest in WHEELS.items():
        path = folder / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("FlaUI wheel hash differs: " + name)
        with zipfile.ZipFile(path) as wheel:
            for entry in wheel.infolist():
                if entry.is_dir():
                    continue
                filename = relative(entry.filename)
                if filename.split("/")[0].endswith(".data"):
                    # Console launchers and metadata destinations are irrelevant to
                    # the fixed script's import path.
                    continue
                if filename.casefold() in seen:
                    raise ValueError("Duplicate FlaUI wheel path")
                seen.add(filename.casefold())
                bundle.writestr("tools/wheelhouse/" + filename, wheel.read(entry))
