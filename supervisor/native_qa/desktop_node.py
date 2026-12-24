"""Desktop automation inside a disposable guest only."""
import base64
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess

from . import contracts as c
from .setup import run

HERE = Path(__file__).resolve().parent


class Desktop:
    def __init__(self, config, platform):
        self.config, self.platform = config, platform
        self.processes = {}

    def save(self, directory, state):
        tmp = directory / "state.tmp"
        tmp.write_text(json.dumps(state), encoding="utf-8")
        tmp.replace(directory / "state.json")

    def create(self, directory, state, template, app):
        artifact = directory / ("candidate." + app["extension"])
        install = directory / "app"
        install.mkdir()
        if self.platform == "linux" and app["extension"] == "AppImage":
            target = install / "application"
            shutil.copyfile(artifact, target)
            target.chmod(0o700)
        elif self.platform == "windows" and app["extension"] == "msi":
            run(["msiexec.exe", "/i", artifact, "/qn", "/norestart", "TARGETDIR=" + str(install)], timeout=120)
        elif self.platform == "windows" and app["extension"] == "exe":
            # Arguments are fixed by the operator's guest catalog.
            run([artifact, *[x.replace("{install}", str(install)) for x in app["install_args"]]], timeout=120)
        else:
            raise ValueError("Unsupported desktop artifact")

    def execute(self, directory, state, item, apps):
        c.action(self.platform, item)
        app = apps[state["app"]]
        op = item["operation"]
        if op == "launch":
            if item["app"] != state["app"]:
                raise ValueError("Application is outside the lease")
            executable = (directory / "app" / app["executable"]).resolve(strict=True)
            if not executable.is_relative_to((directory / "app").resolve()):
                raise ValueError("Invalid application executable")
            with (directory / "application.log").open("ab") as log:
                argv = [str(executable)]
                if self.platform == "linux":
                    argv.append("--appimage-extract-and-run")
                proc = subprocess.Popen(argv, cwd=executable.parent, stdout=log, stderr=subprocess.STDOUT,
                                        start_new_session=self.platform == "linux")
            self.processes[state["lease"]] = proc
            state["pid"] = proc.pid
            self.save(directory, state)
            return {"passed": True}
        if op == "logs":
            path = directory / "application.log"
            return {"passed": path.exists(), "output": path.read_text(errors="replace")[-16000:] if path.exists() else ""}
        proc = self.processes.get(state["lease"])
        if not proc or proc.poll() is not None:
            raise ValueError("Application process is not owned by this node session")
        payload = {"pid": proc.pid, "action": item}
        command = (["powershell", "-NoProfile", "-NonInteractive", "-File", str(HERE / "uia.ps1")]
                   if self.platform == "windows" else [self.config["python"], str(HERE / "atspi.py")])
        raw = subprocess.run(command, input=json.dumps(payload), text=True, capture_output=True, timeout=25)
        if raw.returncode:
            raise RuntimeError(raw.stderr[-1000:])
        return json.loads(raw.stdout)

    def ready(self, directory, state, apps):
        executable = (directory / "app" / apps[state["app"]]["executable"]).resolve()
        installed = executable.is_relative_to((directory / "app").resolve()) and executable.is_file()
        return {"passed": installed, "installed": installed}

    def destroy(self, directory, state):
        proc = self.processes.pop(state["lease"], None)
        if proc and proc.poll() is None:
            if self.platform == "linux":
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
        elif state.get("pid") and not proc:
            raise RuntimeError("Guest process ownership lost; destroy the disposable VM")
