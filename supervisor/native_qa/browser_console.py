"""Authenticated dashboard transport. No client-provided paths or QMP commands."""
import json
from pathlib import Path
import re
import struct
import tempfile
import time
import zlib
from . import console, qemu


def png(raw):
    header = re.match(rb'P6\s+(?:#[^\n]*\n\s*)?(\d+)\s+(\d+)\s+255\r?\n', raw)
    if not header:
        raise ValueError("Invalid QEMU frame")
    width, height = map(int, header.groups())
    stride = width * 3
    if not (0 < width <= 4096 and 0 < height <= 4096 and len(raw)-header.end() == height*stride):
        raise ValueError("Invalid frame size")

    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name+data))
    rows = b"".join(b"\0"+raw[i:i+stride] for i in range(header.end(), len(raw), stride))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b""))


def interact(root, request):
    identity = console._identity(request["instance"])
    with console._db(root) as db:
        row = db.execute("SELECT state FROM instances WHERE id=?", (identity,)).fetchone()
    if not row or row[0] not in ("ready", "booting"):
        raise ValueError("Start an owned manual VM first")
    folder = Path(root)/"manual"/identity
    return transport(folder, identity, request)


def pause_point(folder, deadline):
    """Only the owning visual worker can acknowledge a handoff. Never continue a touched test."""
    request = folder/"operator-request"
    if not request.exists():
        return
    held = folder/"operator-held"
    try:
        request.rename(held)
    except FileNotFoundError:
        return
    try:
        until = min(deadline, time.monotonic()+90)
        while held.exists() and time.monotonic() < until:
            time.sleep(.15)
    finally:
        held.unlink(missing_ok=True)
    raise RuntimeError("Operator took control. Discard this lease and replay the test on a clean VM.")


def agency_transport(folder, identity, request):
    if request["op"] in ("frame","metrics"):
        return transport(folder, identity, request)
    token = console._identity(request.get("session"))
    pending, held = folder/"operator-request", folder/"operator-held"
    if request["op"] == "takeover":
        if request.get("confirm") != identity or not (folder/"visual-running").is_file() or held.exists():
            raise ValueError("Takeover requires a running visual test")
        with pending.open("x") as stream:
            stream.write(token)
        until = time.monotonic()+16
        while time.monotonic() < until:
            if held.exists() and held.read_text() == token:
                return
            time.sleep(.1)
        pending.unlink(missing_ok=True)
        raise ValueError("The guest did not pause for takeover")
    if not held.is_file() or held.read_text() != token:
        raise ValueError("The QA worker has not paused for this console")
    if request["op"] == "release":
        held.unlink()
        return
    return transport(folder, identity, request)


def transport(folder, identity, request):
    state = json.loads((folder/"vm.json").read_text(encoding="utf-8"))
    disk = folder/"guest.qcow2"
    if (folder.resolve() != folder or state["name"] != "sqa-"+identity
            or Path(state["disk"]).resolve() != disk or disk.is_symlink()):
        raise ValueError("Wrong console owner")

    def send(command, **args):
        return qemu.qmp(state["qmp_port"], state["name"], disk, query=command, arguments=args)

    op = request["op"]
    if op == "metrics":
        disks = [device["stats"] for device in send("query-blockstats")]
        return {"power":send("query-status")["status"],"cpus":len(send("query-cpus-fast")),
                "memory":send("query-memory-size-summary")["base-memory"]//2**20,
                "read":sum(d["rd_bytes"] for d in disks)//2**20,
                "written":sum(d["wr_bytes"] for d in disks)//2**20}
    if op == "frame":
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            path = Path(tmp)/"screen.ppm"
            send("screendump", filename=str(path))
            with path.open("rb") as f:
                return png(f.read(4096*4096*3 + 1024))
    if op == "keys":
        codes = request["codes"]
        if not isinstance(codes, list) or not 1 <= len(codes) <= 5 or not all(
                re.fullmatch(r"[a-z0-9]|f(?:[1-9]|1[0-2])|ctrl|shift|alt|ret|tab|spc|backspace|delete|esc|up|down|left|right|home|end|dot|comma|slash|minus|equal|semicolon|apostrophe|backslash|bracket_left|bracket_right|grave", c)
                for c in codes):
            raise ValueError("Unsupported keyboard input")
        send("send-key", keys=[{"type":"qcode", "data":c} for c in codes], **{"hold-time":35})
    elif op == "pointer":
        events = []
        for axis in ("x", "y"):
            value = request[axis]
            if type(value) is not int or not 0 <= value <= 32767:
                raise ValueError("Invalid pointer")
            events.append({"type":"abs", "data":{"axis":axis, "value":value}})
        button = request.get("button")
        if button is not None:
            if button not in ("left", "middle", "right", "wheel-up", "wheel-down") or type(request["down"]) is not bool:
                raise ValueError("Invalid button")
            events.append({"type":"btn", "data":{"button":button, "down":request["down"]}})
        send("input-send-event", events=events)
    else:
        raise ValueError("Unsupported operation")
    return None
