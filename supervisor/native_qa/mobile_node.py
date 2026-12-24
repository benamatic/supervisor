"""Trusted Android and iOS device operations for a dedicated testing node."""
import base64
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from urllib.request import Request, urlopen

from . import contracts as c
from .setup import run, unpack


def webdriver(path, data=None, method=None):
    # Appium is bound to loopback by the companion installer.
    req = Request("http://127.0.0.1:4723" + path,
                  data=json.dumps(data).encode() if data is not None else None,
                  headers={"Content-Type": "application/json"}, method=method)
    with urlopen(req, timeout=25) as response:
        value = json.load(response)
    if isinstance(value.get("value"), dict) and value["value"].get("error"):
        raise RuntimeError("Appium: " + str(value["value"]["error"]))
    return value["value"]


class Mobile:
    def __init__(self, config, platform):
        self.config, self.platform = config, platform
        self.sdk = Path(config.get("sdk", "."))
        self.processes = {}

    def adb(self, state, *args, timeout=60):
        exe = self.sdk / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
        return run([exe, "-s", state["device"], *args], timeout=timeout)

    def sim(self, *args, timeout=120):
        return run(["xcrun", "simctl", *args], timeout=timeout)

    def create(self, directory, state, template, app):
        artifact = directory / ("candidate.apk" if self.platform == "android" else "candidate.zip")
        if self.platform == "android":
            source = Path(template["avd"]).resolve(strict=True)
            if any(p.is_symlink() for p in source.rglob("*")):
                raise ValueError("Linked AVD templates are not supported")
            name = "sqa-" + state["lease"]
            avd = directory / (name + ".avd")
            shutil.copytree(source, avd)
            (directory / (name + ".ini")).write_text(
                f"avd.ini.encoding=UTF-8\npath={avd}\n", encoding="utf-8")
            port = state["port"]
            state["device"] = "emulator-" + str(port)
            state["avd_name"] = name
            self.save(directory, state)
            emulator = self.sdk / "emulator" / ("emulator.exe" if os.name == "nt" else "emulator")
            env = dict(os.environ, ANDROID_AVD_HOME=str(directory), ANDROID_HOME=str(self.sdk))
            with (directory / "emulator.log").open("ab") as log:
                snapshot = template.get("snapshot")
                boot = (["-snapshot", c.identifier(snapshot), "-no-snapshot-save"]
                        if snapshot else ["-no-snapshot", "-wipe-data"])
                process = subprocess.Popen([str(emulator), "-avd", name, "-port", str(port),
                    "-memory", str(state["memory"]), "-no-window", "-no-boot-anim", *boot],
                    env=env, stdout=log, stderr=subprocess.STDOUT)
            state["pid"] = process.pid
            self.processes[state["lease"]] = process
            self.save(directory, state)
            deadline = min(state["expires"], time.time() + 180)
            while time.time() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("Android emulator exited during boot")
                try:
                    if self.adb(state, "shell", "getprop", "sys.boot_completed", timeout=5) == "1":
                        break
                except (RuntimeError, subprocess.TimeoutExpired):
                    pass
                time.sleep(1)
            else:
                raise RuntimeError("Android boot timed out")
            if self.adb(state, "emu", "avd", "name").splitlines()[0] != name:
                raise ValueError("Android device ownership differs")
            self.adb(state, "install", "-r", artifact, timeout=120)
        else:
            device = self.sim("clone", "sqa-" + state["lease"], template["device"])
            state["device"] = device
            self.save(directory, state)
            self.sim("boot", device)
            self.sim("bootstatus", device, "-b", timeout=180)
            unpack(artifact, directory / "app")
            apps = list((directory / "app").glob("*.app"))
            if len(apps) != 1:
                raise ValueError("Expected one simulator .app at archive root")
            self.sim("install", device, apps[0])
        caps = {"platformName": "Android" if self.platform == "android" else "iOS",
                "appium:automationName": "UiAutomator2" if self.platform == "android" else "XCUITest",
                "appium:udid": state["device"], "appium:noReset": True,
                "appium:newCommandTimeout": 300}
        if self.platform == "android":
            caps.update({"appium:appPackage": app["bundle"], "appium:appActivity": app["activity"],
                         "appium:systemPort": 8200 + state["slot"]})
        else:
            caps.update({"appium:bundleId": app["bundle"], "appium:wdaLocalPort": 8100 + state["slot"],
                         "appium:derivedDataPath": str(directory / "wda")})
        result = webdriver("/session", {"capabilities": {"alwaysMatch": caps}})
        state["session"] = result["sessionId"]
        self.save(directory, state)

    @staticmethod
    def save(directory, state):
        tmp = directory / "state.tmp"
        tmp.write_text(json.dumps(state), encoding="utf-8")
        tmp.replace(directory / "state.json")

    def execute(self, directory, state, item, apps):
        c.action(self.platform, item)
        base = "/session/" + state["session"]
        op = item["operation"]
        if op == "launch":
            if item["app"] != state["app"]:
                raise ValueError("Application is outside the lease")
            webdriver(base + "/appium/device/activate_app", {"appId": apps[state["app"]]["bundle"]})
        elif op == "screenshot":
            return {"passed": True, "png_base64": webdriver(base + "/screenshot")}
        elif op == "logs":
            if self.platform == "android":
                output = self.adb(state, "logcat", "-d", "-t", "100")
            else:
                output = self.sim("spawn", state["device"], "log", "show", "--last", "1m", "--style", "compact")
            return {"passed": True, "output": output[-16000:]}
        elif op == "elements":
            return {"passed": True, "output": webdriver(base + "/source")[:16000]}
        else:
            element = webdriver(base + "/element", {"using": "accessibility id", "value": item["selector"]})
            eid = next(iter(element.values()))
            ep = base + "/element/" + eid
            if op == "click":
                webdriver(ep + "/click", {})
            elif op == "type":
                webdriver(ep + "/clear", {})
                webdriver(ep + "/value", {"text": item["text"]})
            elif op in ("state", "assert"):
                actual = webdriver(ep + "/text")
                if op == "state":
                    return {"passed": True, "output": actual[:16000]}
                expected = item["expected"]
                passed = {"equal": actual == expected, "contains": expected in actual,
                          "not_equal": actual != expected}[item["operator"]]
                return {"passed": passed, "actual": actual[:16000], "actual_complete": len(actual) <= 16000}
            elif op == "scroll":
                if self.platform == "android":
                    webdriver(base + "/execute/sync", {"script": "mobile: scrollGesture",
                              "args": [{"elementId": eid, "direction": item["direction"], "percent": 0.7}]})
                else:
                    webdriver(base + "/execute/sync", {"script": "mobile: scroll",
                              "args": [{"elementId": eid, "direction": item["direction"]}]})
            else:
                raise ValueError("Unsupported mobile action")
        return {"passed": True}

    def ready(self, directory, state, apps):
        app = apps[state["app"]]
        if self.platform == "android":
            booted = self.adb(state, "shell", "getprop", "sys.boot_completed", timeout=5) == "1"
            installed = self.adb(state, "shell", "pm", "path", app["bundle"], timeout=5).startswith("package:")
        else:
            booted = True  # bootstatus completed during creation.
            installed = bool(self.sim("get_app_container", state["device"], app["bundle"], "app", timeout=10))
        session = isinstance(webdriver("/session/" + state["session"] + "/timeouts"), dict)
        return {"passed": booted and installed and session, "booted": booted,
                "installed": installed, "session": session}

    def reset(self, directory, state, apps):
        """Reset app data only. Device settings and keychain require a fresh lease."""
        app = apps[state["app"]]
        if self.platform == "android":
            result = self.adb(state, "shell", "pm", "clear", app["bundle"], timeout=30)
            if result != "Success":
                raise RuntimeError("Android application data reset failed")
        else:
            self.sim("uninstall", state["device"], app["bundle"])
            candidates = list((directory / "app").glob("*.app"))
            if len(candidates) != 1:
                raise ValueError("Simulator application template is unavailable")
            self.sim("install", state["device"], candidates[0])
        return self.ready(directory, state, apps)

    def destroy(self, directory, state):
        errors = []
        if state.get("session"):
            try:
                webdriver("/session/" + state["session"], method="DELETE")
            except Exception as exc:
                errors.append(str(exc))
        if self.platform == "ios" and state.get("device"):
            try:
                self.sim("shutdown", state["device"])
            except RuntimeError:
                pass
            self.sim("delete", state["device"])
        if self.platform == "android" and state.get("device"):
            process = self.processes.pop(state["lease"], None)
            try:
                name = self.adb(state, "emu", "avd", "name").splitlines()[0]
                if name != state.get("avd_name"):
                    raise ValueError("Refusing to stop an unowned Android device")
                self.adb(state, "emu", "kill")
            except (RuntimeError, IndexError):
                if process is not None:
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=10)
                elif state.get("pid"):
                    raise RuntimeError("Android emulator ownership could not be confirmed; inspect node")
