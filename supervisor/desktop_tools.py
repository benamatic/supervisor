"""Bounded guest desktop tools. No model, workflow knowledge or verdict authority."""
from contextlib import contextmanager
from pathlib import Path
import re
import secrets
import time

from supervisor import project_contract as cc


def catalogue(build, platform=None):
    """Describe only controls available through this deployment."""
    controls = {
        "click": "Click a unique visible OCR word or phrase in label.",
        "type": ("Replace the current editable value identified by its exact visible text in label. "
                 "Use right-of:CAPTION for an edit box immediately right of a unique caption. "
                 "Supply synthetic US keyboard text in value."),
        "expect": "Read screen text with a bounded condition wait. Put exact case-sensitive expected text in value.",
        "wait": "Wait for 1 to 10 seconds in value before another observation.",
    }
    if platform == "windows" and build.get("provider") == "windows_python_source":
        controls["click"] = "Click a unique visible OCR phrase in label. For duplicate labels, row:ANCHOR|LABEL requires one visible anchor and one matching control aligned in its row."
        controls["double_click"] = "Double-click a unique visible OCR phrase in label."
        controls["right_click"] = "Right-click a unique visible OCR phrase in label."
        controls["move"] = "Move to a unique visible OCR phrase in label."
        controls["scroll"] = "Scroll at a unique visible phrase in label. Put up or down in value."
        controls["key"] = "Use label focus for the current foreground candidate without refocusing or moving the pointer. Alternatively use a unique visible phrase. Send one key in value: tab, enter, escape, backspace, up, down, left, right, home, end, ctrl+a, ctrl+c, ctrl+v, ctrl+z, ctrl+y, shift+tab, space, 0 through 9, + - * / . =."
        controls["drag"] = "Drag from a unique visible phrase in label to one in value."
        controls["type"] = "Replace a uniquely identified visible editable value with up to 80 letters, digits or spaces in value."
    if build.get("provider") == "windows_python_source":
        controls["launch"] = ("Supervisor starts the pinned source on a fresh Windows overlay. "
                              "Use interface defaults for the initial attempt. After normal exit, "
                              "click Relaunch to restart the same candidate in this overlay.")
    return dict(controls=controls, max_steps=20, evidence="Visible guest screen only",
                restrictions="No installer, shell, external window fixtures or independent event capture.")


def normalize_step(step):
    # Older models put a single visible expectation in the selector field.
    if step["verb"] == "expect" and not step["value"].strip():
        return dict(step, value=step["label"], label="")
    return step


def compile_steps(steps):
    from native_qa import guest_jobs
    actions = [visual_action(step) for step in steps]
    if not actions or actions[-1]["operation"] != "assert":
        raise ValueError("End with an observable expectation")
    return guest_jobs.validate(dict(mode="interactive", timeout=240 if any(a.get("selector") == "screen:readout" for a in actions) else 120, files=[], argv=[], visual_actions=actions,
        observation=dict(stream="stdout", operator=actions[-1]["operator"], expected=actions[-1]["expected"])))


@contextmanager
def fresh_desktop(assignment, runtime, row):
    """Launch only the pinned candidate and always release its disposable lease."""
    from native_qa import integration
    platform = row["target"]["platform"]
    policy = integration.policy(runtime.config)
    root = Path(runtime.config["state_dir"])
    candidate = {k:assignment["candidate"][k] for k in ("candidate_id","source_id","tree_id")}
    check = {"platform":platform}
    config = integration.environment(policy,check,candidate,root,runtime.stage,runtime.files,runtime.should_stop)
    manager = integration.manager(root,policy)
    lease = manager.acquire(policy["project"],platform,candidate,config,2048,600)
    try:
        provider = manager.providers[platform]
        owned = manager.lease(lease)
        state = cc.read_json(provider.directory(owned)/"vm.json")
        state["visual_evidence_root"] = str(runtime.cycle/"evidence"/"walk")
        if not provider.execute(owned,dict(operation="launch",app=config["app"])).get("passed"):
            raise ValueError("Application did not launch")
        yield manager, lease, state
    finally:
        try:
            if manager.lease(lease)['state'] == 'ready':
                manager.close(lease)
        finally:
            manager.unlock(lease)


class StaleFrame(ValueError):
    """The target changed before any input was sent."""


class AmbiguousSelector(ValueError):
    """The current frame contains multiple targets for a requested input."""


SERIAL_COMMAND = (r"(?:click|double|right|move) \d{1,5} \d{1,5}|scroll \d{1,5} \d{1,5} (?:up|down)|"
                 r"drag \d{1,5} \d{1,5} \d{1,5} \d{1,5}|type \d{1,5} \d{1,5} [A-Za-z0-9 ]{1,80}|"
                 r"key \d{1,5} \d{1,5} (?:tab|enter|escape|backspace|up|down|left|right|home|end|ctrl\+[acvzy]|shift\+tab|space|[0-9.+*/=-])")

class LauncherClient:
    """Nonce-bound serial channel to the fixed, candidate-scoped guest helper."""
    def __init__(self, node, lease, state):
        self.node, self.lease, self.state = node, lease, state
        self.discovery = None

    def _exchange(self, command):
        import socket
        from native_qa import qemu
        if "sandbox" in self.state:
            from native_qa.hidden_desktop import exchange
            if self.state["name"]!="sqa-"+self.lease["id"]:
                raise ValueError("Sandbox lease mismatch")
            return exchange(self.state["folder"],self.state["sandbox"],command)
        port=self.state.get("guest_tool_port")
        if type(port) is not int or self.state["name"]!="sqa-"+self.lease["id"]:
            raise ValueError("Owned guest serial endpoint unavailable")
        channels=qemu.qmp(self.state["qmp_port"],self.state["name"],Path(self.state["disk"]),query="query-chardev")
        if not any(channel["label"]=="sqatools" and f":{port}" in channel.get("filename","")
                   for channel in channels):
            raise ValueError("Guest serial endpoint identity differs")
        nonce=secrets.token_hex(8)
        timeout=510 if command in ("qualify","scout") else 120 if command=="kit" else 25 if command in ("inspect","audio_inventory","audio_sample") else 5
        deadline=time.monotonic()+timeout
        with socket.create_connection(("127.0.0.1",port),timeout=timeout) as connection:
            connection.sendall((nonce+" "+command+"\n").encode("ascii"))
            with connection.makefile("rb") as stream:
                while time.monotonic()<deadline:
                    connection.settimeout(max(.1,deadline-time.monotonic()))
                    line=stream.readline(25000)
                    if not line or len(line)>=25000:
                        raise ValueError("Missing or oversized guest tool reply")
                    prefix=(nonce+" ").encode("ascii")
                    if line.startswith(prefix) and line.endswith(b"\n"):
                        return line[len(prefix):].decode("utf8").rstrip("\r\n")
        raise TimeoutError("Guest tool produced no matching bounded response")

    def discover(self):
        try:
            report=self.node.execute(self.lease,{"operation":"windows"}) if self.node else {}
            windows=[line[:180] for line in report.get("output","").splitlines() if line.strip()]
        except (OSError,RuntimeError,ValueError) as exc:
            windows=[str(exc)[:180]]
        try:
            if self._exchange("ping")!="pong":
                raise ValueError("Guest challenge response did not match")
            capabilities=self._exchange("capabilities").split()
            tools=[name for name in capabilities if name in {"click","double","right","move","scroll","drag","type","key"}]
            diagnostics=[name for name in capabilities if name in {"health","collect","accessibility","kit","close","audio_inventory","audio_sample","inspect","fixture_ready","fixture_stop"}]
            self.discovery={"status":"available","input_transport":"sandbox_guest" if "sandbox" in self.state else "serial_challenge_verified",
                            "tools":tools,"diagnostics":diagnostics,"windows":windows[:40]}
            if "collect" in diagnostics:
                self.discovery["window"] = self.diagnostic("collect")
            if "inspect" in diagnostics:
                try:
                    self.discovery["flaui"]=self.inspect()
                except (OSError,RuntimeError,ValueError,TimeoutError) as exc:
                    self.discovery["flaui"]={"error":str(exc)[:400]}
        except (OSError,RuntimeError,ValueError,TimeoutError) as exc:
            self.discovery={"status":"unavailable","reason":str(exc)[:400],"tools":[],"windows":windows[:40]}
        return self.discovery

    def inspect(self):
        import json
        return json.loads(self.diagnostic("inspect"))

    def diagnostic(self, command):
        if command not in ("health","collect","accessibility","kit","close","audio_inventory","audio_sample","inspect"):
            raise ValueError("Unsupported launcher diagnostic")
        if self.discovery is None:
            self.discovery=self.discover()
        if self.discovery.get("status")!="available" or command not in self.discovery["diagnostics"]:
            raise ValueError("Guest diagnostic unavailable")
        return self._exchange(command)

    def fixture(self, action, port, nonce):
        if (action not in ("ready","stop") or type(port) is not int or not 1024<=port<=65535
                or not re.fullmatch(r"[0-9a-f]{32}",nonce)):
            raise ValueError("Invalid bounded fixture control")
        if not self.discovery or self.discovery.get("status")!="available":
            raise ValueError("Guest fixture control unavailable")
        return self._exchange(f"fixture_{action} {port} {nonce}")

    def call(self, command):
        if not re.fullmatch(SERIAL_COMMAND, command):
            raise ValueError("Unsupported bounded launcher tool command")
        if self.discovery is None:
            self.discovery=self.discover()
        if self.discovery.get("status")!="available" or command.split()[0] not in self.discovery["tools"]:
            raise ValueError("Guest launcher tool unavailable")
        if "collect" in self.discovery.get("diagnostics",[]) and command.split()[0] != "click":
            state = self.diagnostic("collect")
            if not re.fullmatch(r"ready:owned_foreground:[1-9][0-9]*", state):
                raise ValueError("No verified foreground before guest input: "+state[:120])
        return self._exchange(command)


class DesktopTools:
    """An interactive caller can read a frame and issue one constrained input."""
    def __init__(self, desktop, platform, stop, *, guest_tools=False):
        self.manager, self.lease, self.state = desktop
        self.platform = platform
        self.guest_tools = guest_tools
        self.discovery = None
        self.stop = stop
        self.owner = self.manager.lease(self.lease)
        self.folder = self.manager.providers[platform].directory(self.owner)
        if platform == "windows" and self.guest_tools:
            from native_qa.remote import Node
            self.node=None if "sandbox" in self.state else Node(self.state["endpoint"],platform)
            self.launcher=LauncherClient(self.node,self.owner,self.state)
        else:
            self.node=None
            self.launcher=None

    def interrupted(self):
        live = self.manager.lease(self.lease)
        return (self.stop() or live["state"] != "ready" or live["cancelled"] or live["expires"] <= time.time()
                or any(live[k] != self.owner[k] for k in ("project","candidate","config","expires")))

    def guard(self):
        from native_qa.browser_console import pause_point
        pause_point(self.folder, time.monotonic()+max(0,self.owner["expires"]-time.time()))
        if self.interrupted():
            raise TimeoutError("Desktop ownership interrupted")

    def __enter__(self):
        self.guard()
        (self.folder/"visual-running").touch()
        self.state["input_guard"] = self.guard
        return self

    def __exit__(self,*exc):
        (self.folder/"visual-running").unlink(missing_ok=True)
        self.state.pop("input_guard",None)
        self.state.pop("guest_lifecycle_call",None)

    def observe(self, typed=None, *, detail=False):
        from native_qa import host_visual
        self.guard()
        screen=host_visual.observe(self.state,15,detail=detail)
        if typed:
            for _ in range(4):
                if typed in screen["text"].split():
                    break
                self.guard()
                time.sleep(.35)
                screen=host_visual.observe(self.state,15,detail=detail)
        return screen

    def discover(self):
        """Read the fixed launcher tool endpoint through restricted UI Automation."""
        if self.platform != "windows" or not self.guest_tools:
            return {"status":"unavailable","reason":"Restricted UI Automation discovery is Windows-only."}
        try:
            self.guard()
            self.discovery=self.launcher.discover()
            if self.discovery["status"]=="available" and "close" in self.discovery.get("diagnostics",[]):
                self.state["guest_lifecycle_call"]=self.launcher.diagnostic
            if "accessibility" in self.discovery.get("diagnostics", []):
                from supervisor.desktop_readings import accessibility
                self.discovery["untrusted_controls"] = accessibility(self, 4096, 4096)
            return self.discovery
        except (OSError,RuntimeError,ValueError,KeyError) as exc:
            self.discovery={"status":"unavailable","reason":str(exc)[:400] or type(exc).__name__}
            return self.discovery

    def kit_inventory(self):
        """Verify shape only. Guest diagnostic data never authorizes a product pass."""
        import json
        self.guard()
        if not self.launcher or not self.discovery or "kit" not in self.discovery.get("diagnostics", []):
            raise ValueError("Pinned Windows toolkit did not answer the guest challenge")
        raw = self.launcher.diagnostic("kit")
        if raw.startswith("unavailable"):
            raise ValueError("Guest toolkit diagnostic: " + raw[:320])
        report = json.loads(raw)
        self.guard()
        checks = {"waits","timeout","error_detection","cancel","private_clipboard","tts","stt"}
        if (not isinstance(report,dict) or set(report) != {"tools","checks"}
                or not isinstance(report["tools"],list) or len(report["tools"]) != 39
                or not all(isinstance(name,str) and re.fullmatch("[a-z_]{1,32}",name) for name in report["tools"])
                or len(set(report["tools"])) != 39 or not checks.issubset(report["tools"])
                or not isinstance(report["checks"],dict) or set(report["checks"]) != checks
                or not all(v in ("pass","fail") for v in report["checks"].values())):
            raise ValueError("Invalid Windows toolkit diagnostic")
        return report

    def guest_call(self, command):
        if self.platform != "windows" or not self.guest_tools or not re.fullmatch(SERIAL_COMMAND,command):
            raise ValueError("Unsupported bounded launcher tool command")
        if self.discovery is None:
            self.discover()
        if self.discovery.get("status") != "available":
            raise ValueError("Guest launcher tools unavailable: "+self.discovery.get("reason","not discovered"))
        self.guard()
        try:
            result=self.launcher.call(command)
        except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
            # Delivery may have occurred before the observer failed. Discard this lease.
            raise TimeoutError("Guest input delivery is uncertain: "+str(exc)[:300]) from exc
        self.guard()
        return result

    def input(self, screen, step):
        from native_qa import host_visual
        live = self.observe(detail=True)
        if live["screenshot_sha256"] != screen["screenshot_sha256"]:
            raise StaleFrame("Guest screen changed before foreground input")
        screen = live
        action = visual_action(step)
        if action["operation"] in ("wait","app_close"):
            return host_visual.execute(self.state,action,time.monotonic()+15)
        if action["operation"] == "type" and self.platform != "windows":
            return host_visual.execute(self.state, action, time.monotonic()+15)
        if action["operation"] not in ("click", "double_click", "right_click", "move", "scroll", "drag", "type", "key"):
            raise ValueError("Expected an input tool")
        def locate(selector):
            if self.guest_tools and self.platform == "windows":
                if selector == "focus" and action["operation"] == "key":
                    return 0, 0
                point = re.fullmatch(r"point:([0-9]{1,4}):([0-9]{1,4})", selector)
                if point:
                    x, y = map(int, point.groups())
                    if x >= screen["frame_width"] or y >= screen["frame_height"] or not (x or y):
                        raise ValueError("Outside framebuffer")
                    return x, y
            hits = host_visual.resolve_selector(screen,selector)
            if len(hits) > 1:
                raise AmbiguousSelector(f"Cannot choose between {len(hits)} visible controls named {selector}")
            if not hits:
                raise ValueError("Selector missing: "+selector)
            return host_visual.native_point(screen,hits[0])
        x, y = locate(action["selector"])
        self.guard()
        if self.platform != "windows" or not self.guest_tools:
            return host_visual.execute(self.state, action, time.monotonic()+15)
        if self.discovery is None:
            self.discover()
        if self.discovery.get("status") != "available":
            return host_visual.execute(self.state, action, time.monotonic()+15)
        if action["operation"] in ("click","double_click","right_click","move"):
            operation={"double_click":"double","right_click":"right"}.get(action["operation"],action["operation"])
            reply=self.guest_call(f"{operation} {x} {y}")
        elif action["operation"] == "drag":
            end_x, end_y = locate(action["destination"])
            reply=self.guest_call(f"drag {x} {y} {end_x} {end_y}")
        elif action["operation"] == "scroll":
            reply=self.guest_call(f"scroll {x} {y} {action['direction']}")
        elif action["operation"] == "key":
            reply=self.guest_call(f"key {x} {y} {action['key']}")
        else:
            reply=self.guest_call(f"type {x} {y} {action['text']}")
        self.guard()
        if reply != "sent":
            raise TimeoutError("Restricted launcher tool did not complete: "+reply)
        return {"passed":True,"tool_reply":"sent"}


def visual_action(step):
    verb, label, value = step["verb"], step["label"], step["value"]
    if verb == "expect":
        if value.strip().casefold() in ("", "ok", "success", "passed", "done", "true"):
            raise ValueError("Missing visible assertion")
        if label == "readout":
            return dict(operation="assert", selector="screen:readout", operator="equal", expected=value)
        return dict(operation="assert", selector="screen", operator="contains", expected=value)
    if verb=="wait" and not label and value in {str(n) for n in range(1,11)}:
        return dict(operation="wait",seconds=value)
    if verb=="close" and not label and not value:
        return dict(operation="app_close")
    if verb == "click" and label.strip():
        return dict(operation="click", selector=label)
    if verb in ("double_click", "right_click", "move") and label.strip():
        return dict(operation=verb,selector=label)
    if verb == "scroll" and label.strip() and value in ("up","down"):
        return dict(operation="scroll",selector=label,direction=value)
    if verb == "key" and label.strip():
        return dict(operation="key",selector=label,key=value)
    if verb == "drag" and label.strip() and value.strip():
        return dict(operation="drag", selector=label, destination=value)
    if verb == "type" and label.strip():
        from native_qa.host_visual import key_codes
        key_codes(value)
        return dict(operation="type", selector="replace:"+label, text=value)
    raise ValueError("Unsupported interaction")


def position(point,width,height):
    x,y = point
    if type(x) is not int or type(y) is not int or not (0 <= x < width and 0 <= y < height-48):
        raise ValueError("Outside guest application area")
    return dict(x=round(x*32767/width), y=round(y*32767/height))


def gesture(move, folder, lease, size, guard):
    from native_qa.browser_console import transport
    action = move["action"]
    if action == "keys":
        if move["value"] not in ("tab","ret","esc","up","down","left","right","backspace","spc"):
            raise ValueError("Guest key unavailable")
        guard()
        transport(folder,lease,dict(op="keys",codes=[move["value"]]))
        return
    origin = position((move["x"],move["y"]),*size)
    dest = position((move["end_x"],move["end_y"]),*size) if action=="drag" else origin
    if action=="scroll" and move["value"] not in ("up","down"):
        raise ValueError("Invalid wheel direction")
    button = "wheel-"+move["value"] if action=="scroll" else "left"
    guard()
    transport(folder,lease,dict(op="pointer",**origin,button=button,down=True))
    try:
        if dest != origin:
            guard()
            transport(folder,lease,dict(op="pointer",**dest))
        time.sleep(.1)
    finally:
        transport(folder,lease,dict(op="pointer",**dest,button=button,down=False))
