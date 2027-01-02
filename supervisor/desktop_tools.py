"""Bounded guest desktop tools. No model, workflow knowledge or verdict authority."""
from contextlib import contextmanager
from pathlib import Path
import re
import secrets
import time

from supervisor import project_contract as cc


from contextvars import ContextVar
import hashlib

profile_capture = ContextVar("profile_capture",default=None)


def profile_key(name):
    """One simple app-owned text file, never a path on the diagnostic channel."""
    roaming = isinstance(name, str) and name.startswith("roaming:")
    if roaming:
        name = name[len("roaming:"):]
    if not isinstance(name,str) or not re.fullmatch(
            r"[A-Za-z0-9_-][A-Za-z0-9_ -]{0,62}[A-Za-z0-9_-]?/[A-Za-z0-9_-]{1,64}[.]txt",name):
        raise ValueError("Require one application directory and simple .txt basename under LocalAppData or roaming AppData")
    if any(part.endswith(" ") or re.fullmatch(r"(?i:con|nul|prn|aux|lpt[0-9]|com[0-9])",part.split(".")[0])
           for part in name.split("/")):
        raise ValueError("Invalid local text file")
    hashes = " ".join(hashlib.sha256(s.lower().encode("ascii")).hexdigest() for s in name.split("/"))
    return ("roaming " if roaming else "") + hashes


def _network_policy(argv,state):
    """Validate the observed process, including the specific guest and disk."""
    net=("user,id=net0,restrict=on,hostfwd=tcp:127.0.0.1:"+str(state["endpoint"]["port"])+
         "-:9443,guestfwd=tcp:10.0.2.100:9444-chardev:isolationsink")
    def values(flag):
        return [v for k,v in zip(argv,argv[1:]) if k==flag]
    interfaces=[d for d in values("-device") if "netdev=" in d]
    if (values("-name")!=[state["name"]] or values("-netdev")!=[net]
            or len(interfaces)!=1 or not interfaces[0].endswith(",netdev=net0")
            or not any(d.startswith("file="+state["disk"]+",") for d in values("-drive"))
            or any(a in argv for a in ("-nic","-net","-readconfig","-nodefconfig"))
            or "null,id=isolationsink" not in values("-chardev")):
        raise ValueError("Unrecognized QEMU network or disk binding")
    return dict(backend="qemu",process=state["pid"],interfaces=interfaces,netdev=net,
                digest=hashlib.sha256("\0".join(argv).encode()).hexdigest())


def _read_only_json(source, observe):
    """Retry a malformed read once. Never wrap a guest action or serial send."""
    import json
    from supervisor import qa_activity
    for attempt in range(2):
        try:
            return observe()
        except json.JSONDecodeError as exc:
            capture=profile_capture.get()
            if capture is not None and capture.runtime is not None:
                qa_activity.note(capture.runtime,"error",detail=f"{source} read {attempt+1}: {exc}")
            if attempt or not exc.msg.startswith("Invalid control character"):
                raise
            time.sleep(.15)


def _running_network(client):
    import ctypes,json,subprocess,os
    from ctypes import wintypes
    state=client.state
    vm=json.loads(client.lease["config"])["vm"]
    if state["name"]!="sqa-"+client.lease["id"] or vm["backend"]!="qemu":
        raise ValueError("Not an owned QEMU desktop")
    script=("$ErrorActionPreference='Stop'; $p=Get-CimInstance Win32_Process -Filter 'ProcessId="+
            str(int(state["pid"]))+"'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
            "$p|Select-Object ExecutablePath,CommandLine|ConvertTo-Json -Compress")
    result=subprocess.run([str(Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"),
        "-NoProfile","-NonInteractive","-Command",script],capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,timeout=12,check=True)
    proc=json.loads(result.stdout.decode("utf-8-sig"))
    exe=Path(vm["qemu"]["root"])/"qemu-system-x86_64.exe"
    if not proc or Path(proc["ExecutablePath"]).resolve(strict=True)!=exe.resolve(strict=True):
        raise ValueError("Unexpected launcher identity")
    count=ctypes.c_int()
    split=ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes=[wintypes.LPCWSTR,ctypes.POINTER(ctypes.c_int)]
    split.restype=ctypes.POINTER(wintypes.LPWSTR)
    parts=split(proc["CommandLine"],ctypes.byref(count))
    if not parts:
        raise ValueError("Unavailable guest process arguments")
    try:
        return _network_policy(parts[:count.value],state)
    finally:
        release=ctypes.windll.kernel32.LocalFree
        release.argtypes=[ctypes.c_void_p]
        release.restype=ctypes.c_void_p
        release(parts)


def is_launcher(step):
    return step["verb"] == "click" and step["label"] in ("point:1:1", "point:1:120")


EXIT_CLICK = ("The close verb cannot prove a launcher expectation. Use verb click on the "
              "application exit button immediately before expect launcher Relaunch.")


def launcher_readings(steps):
    """A launcher screen may end a session or the whole script."""
    readings = set()
    start = 0
    for i, step in enumerate(steps):
        if is_launcher(step):
            start = i+1
        if step["verb"] != "expect" or step["label"] != "launcher":
            continue
        if i and steps[i-1]["verb"] == "close":
            raise ValueError(EXIT_CLICK)
        if (i <= start or step["value"] != "Relaunch" or steps[i-1]["verb"] != "click"
                or i+1 < len(steps) and not is_launcher(steps[i+1])):
            raise ValueError("Expect Relaunch after the exit click, immediately before a launcher click or at the end")
        if not any(s["verb"] == "expect" and s["label"].startswith("readout:") for s in steps[start:i-1]):
            raise ValueError("Before the exit click this session needs a live readout:ROLE:N. "
                             "Qualify the control even for one display. Bare readout cannot bind the exit.")
        readings.add(i)
    return readings


class ProfileCapture:
    def __init__(self, name, steps=(), runtime=None):
        self.runtime=runtime
        self.clicks=iter((i,s["label"]) for i,s in enumerate(steps) if s["verb"]=="click")
        # Before a restart the launcher already samples exit. Only a final
        # closure needs a sample immediately after the application's click.
        self.exit_at = len(steps)-2 if len(steps)-1 in launcher_readings(steps) else None
        self.click_index = None
        self.origin=None
        self.points=[]
        self.key = profile_key(name) if name is not None else 'system'
        self.client = None
        self.records = []
        self.space_count = None
        self.network=None
        self.focus=None

    def locate(self,client,command):
        self.focus=None
        self.click_index,label=next(self.clicks,(None,None))
        if not label or not label.startswith("point:") or label in ("point:1:1","point:1:120"):
            return command
        x,y=map(int,label.split(":")[1:])
        if command!=f"click {x} {y}":
            raise ValueError("Desktop click lost its binding")
        left,top,right,bottom=map(int,client._exchange("bounds").split())
        rect=[left,top,right,bottom]
        if self.origin is None:
            self.origin=rect
            if self.runtime is not None:
                controls=self.runtime._desktop_catalogue["guest_ui"].get("untrusted_controls",[])
                windows=[c["bounds"] for c in controls if c["role"]=="Window"]
                if len(windows)==1:
                    x0,y0,w,h=windows[0]
                    self.origin=[x0,y0,x0+w,y0+h]
        a,b,c,d=self.origin
        if not (a<=x<c and b<=y<d and c-a==right-left and d-b==bottom-top):
            raise ValueError("Application geometry changed or point outside verified bounds")
        pos=[left+x-a,top+y-b]
        if min(pos)<0 or pos in ([1,1],[1,120]):
            raise ValueError("Point outside the desktop")
        binding=dict(action=self.click_index,origin=self.origin,window=rect,point=pos)
        if self.runtime is not None:
            from supervisor.desktop_readings import resolve_point
            self.focus=resolve_point(self.runtime,client,binding,[x,y])
            pos=binding["point"]
        self.points.append(binding)
        return "click %d %d"%tuple(pos)

    def sample(self, index, frame):
        client = self.client
        if client is None or "sandbox" in client.state:
            raise ValueError("QEMU guest measurement unavailable")
        if self.key == "system" and not client.discovery.get("profile_switch"):
            raise ValueError("System-only measurement requires the prepared guest")
        deadline=time.monotonic()+6
        while True:
            raw = client._exchange("facts "+self.key)
            if frame is not None or " exited none " in raw or time.monotonic()>=deadline:
                break
            time.sleep(0.2)
        if not re.fullmatch(r"[a-f0-9]{64} (standard|nonstandard|exited) (denied|connected|unknown|none) "
                            r"(unmeasured|absent|[a-f0-9]{64}:[a-f0-9]{64})", raw) or (
                raw.endswith(" unmeasured") != (self.key == "system")):
            raise ValueError("Guest profile measurement unavailable: "+raw[:48] if raw in
                             ("unavailable","unavailable UnauthorizedAccessException","unavailable ArgumentException",
                              "unavailable SecurityException","unavailable IOException") else "Invalid guest profile reading")
        user,role,network,file = raw.split()
        if (role=="exited") != (frame is None):
            raise ValueError("Guest process changed during observation")
        self.records.append(dict(lease=client.lease["id"], action=index, screenshot=frame, user_sha256=user,
                                 token=role, account_sink=network, storage=file))
        if self.runtime is not None and client.discovery.get("profile_switch"):
            if not self.records[:-1] or self.records[-2]["token"]=="exited":
                self.network=_read_only_json("QEMU process",lambda:_running_network(client))
            parts=client._exchange("environment").split()
            if (len(parts)!=8 or parts[0]!=user or parts[1] not in
                    ("disabled","limited","account_block","unverified","unknown")
                    or not all(re.fullmatch("-?[0-9]{1,12}",p) for p in parts[2:4])
                    or not all(re.fullmatch("unknown|[0-9a-f]{64}",p) for p in parts[4:])):
                raise ValueError("Unbound guest environment report")
            self.records[-1]["system"]=dict(network=self.network,firewall=parts[1],
                before_stage_event=int(parts[2]),installer_events=int(parts[3]),
                machine_uninstall_keys=[parts[4],parts[5]],user_uninstall_keys=[parts[6],parts[7]])
        if self.points:
            self.records[-1]["window_points"]=self.points
            self.points=[]
        if self.space_count is not None:
            self.records[-1]["copied_spaces"],self.records[-1]["copy_terminator"]=self.space_count
            self.space_count=None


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
        controls["type"] = "Replace only a unique nonempty visible editable value identified by exact text. Never use focus or point for type. For blank fields click the field then use key with label focus, one permitted key per step. Use digits where allowed. Only type supports letters. A single character or a caret-adjacent token is not a reliable OCR target. For arbitrary synthetic input use focus keys for the entire value, without switching to type. A value duplicated anywhere on screen is ambiguous. For duplicate values use a fresh verified point click in the editor and focus keys including ctrl+a when replacing contents."
    if build.get("provider") == "windows_python_source":
        controls["launch"] = ("Supervisor starts the pinned source on a fresh Windows overlay. "
                              "Use interface defaults for the initial attempt. After normal exit, "
                              "click Relaunch to restart the same candidate in this overlay.")
    return dict(controls=controls, max_steps=24, evidence="Visible guest screen only",
                restrictions="No installer, shell, external window fixtures or independent event capture.")


def normalize_step(step):
    if (step["verb"] == "click" and not step["label"]
            and re.fullmatch(r"point:[0-9]{1,4}:[0-9]{1,4}", step["value"])):
        return dict(step, label=step["value"], value="")
    # Older models put a single visible expectation in the selector field.
    if (step["verb"] == "expect" and not step["value"].strip()
            and not step["label"].startswith("readout:")):
        return dict(step, value=step["label"], label="")
    return step


def compile_steps(steps):
    from native_qa import guest_jobs
    launcher_readings(steps)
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
        channels=_read_only_json("QMP channels",lambda:qemu.qmp(
            self.state["qmp_port"],self.state["name"],Path(self.state["disk"]),query="query-chardev"))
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
            for attempt in range(4):
                try:
                    if self._exchange("ping")!="pong":
                        raise ValueError("Guest challenge response did not match")
                    break
                except TimeoutError:
                    if attempt==3 or "sandbox" in self.state:
                        raise
            capabilities=self._exchange("capabilities").split()
            tools=[name for name in capabilities if name in {"click","double","right","move","scroll","drag","type","key"}]
            diagnostics=[name for name in capabilities if name in {"health","collect","accessibility","kit","close","audio_inventory","audio_sample","inspect","fixture_ready","fixture_stop"}]
            self.discovery={"status":"available","input_transport":"sandbox_guest" if "sandbox" in self.state else "serial_challenge_verified",
                            "tools":tools,"diagnostics":diagnostics,"windows":windows[:40]}
            if "profile_switch" in capabilities:
                self.discovery["profile_switch"]=True
            if "collect" in diagnostics:
                until=time.monotonic()+6
                while True:
                    state=self.diagnostic("collect")
                    if (state not in ("blocked:process_exited","blocked:no_owned_window","blocked:foreground_mismatch")
                            or not self.discovery.get("profile_switch") or time.monotonic()>=until):
                        self.discovery["window"] = state
                        break
                    time.sleep(0.2)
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
        capture = profile_capture.get()
        if capture is not None and command=="collect":
            capture.client=self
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
        capture = profile_capture.get()
        if capture is not None and command in ("click 1 1", "click 1 120"):
            capture.client=self
            capture.sample(-1,None)
            capture.focus=None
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
        if capture is not None and command.startswith("click ") and self.discovery.get("profile_switch"):
            command=capture.locate(self,command)
        if capture is not None and command.startswith("key 0 0 ") and capture.focus:
            if capture.focus["role"] in ("Edit","Document"):
                from supervisor.desktop_readings import live_controls
                current=[c for c in live_controls(self) if c["focused"] and c["enabled"]]
                if not any(all(c[k]==capture.focus[k] for k in ("bounds","role","name")) for c in current):
                    raise ValueError("Intended editable control lacks verified keyboard focus")
            if command.endswith((" tab"," shift+tab")):
                capture.focus=None
        reply = self._exchange(command)
        if (capture is not None and reply=="sent" and command=="key 0 0 ctrl+c"
                and self.discovery.get("profile_switch")):
            raw=self._exchange("spaces")
            if re.fullmatch(r"(?:[1-9]|[12][0-9]|3[0-2]) (?:none|lf|crlf)",raw):
                count,terminator=raw.split()
                capture.space_count=(int(count),terminator)
        if (reply == "sent" and capture is not None and command.startswith("click ")
                and capture.exit_at is not None and capture.click_index == capture.exit_at):
            capture.client = self
            capture.sample(-1, None)
        if reply=="sent" and command in ("click 1 1","click 1 120") and capture is not None:
            deadline=time.monotonic()+12
            while not self.diagnostic("collect").startswith("ready:owned_foreground:"):
                if time.monotonic()>=deadline:
                    raise ValueError("No owned foreground after launcher click")
                time.sleep(0.25)
        return reply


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

    def wait_for_window(self):
        """Poll the owned QEMU launcher before the planning frame. Never send input."""
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            self.guard()
            try:
                status = self.launcher._exchange("collect")
                if status.startswith("blocked:child_exit:"):
                    raise ValueError("Guest source launch failed (untrusted diagnostic) " + status[:110])
                if status == "ready:owned_foreground:1":
                    return True
            except TimeoutError:
                pass
            time.sleep(.5)
        return False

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


def require_direct_exit(steps):
    """Only observation is allowed before closing the freshly launched window."""
    if (len(steps)-1 not in launcher_readings(steps)
            or any(s["verb"] not in ("expect", "wait") for s in steps[:-2])):
        raise ValueError("Direct exit needs live readout:ROLE:N, only the exit click, then expect launcher Relaunch")


def require_readout_change(steps):
    readings = [(i,s) for i,s in enumerate(steps) if s["verb"] == "expect"
                and s["label"].startswith("readout")]
    if any(":" in s["label"] for _,s in readings) and not any(
            a["label"] == b["label"] and a["value"] != b["value"]
            and any(s["verb"] not in ("expect","wait","move") for s in steps[i+1:j])
            for i,a in readings for j,b in readings if i < j):
        raise ValueError("Require changed readings on one identical desktop control across input")


def visual_action(step):
    verb, label, value = step["verb"], step["label"], step["value"]
    if verb == "expect":
        if value == "" and re.fullmatch(r"readout:editor:[1-9][0-9]?", label):
            return dict(operation="assert", selector="screen:readout", operator="equal", expected="")
        if value.strip().casefold() in ("", "ok", "success", "passed", "done", "true"):
            raise ValueError("Missing visible assertion")
        if label.startswith("readout:") and not re.fullmatch(
                r"readout:(caption|button|editor|display|message):[1-9][0-9]?", label):
            raise ValueError("Invalid readout role or ordinal")
        if label == "readout" or label.startswith("readout:"):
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
