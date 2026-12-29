"""Observe a QEMU display from the coordinator, without executing guest code."""
from contextvars import ContextVar
import hashlib
import re
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import time

from . import qemu


def key_codes(text):
    """Map a bounded US keyboard string to QEMU qcodes."""
    if not isinstance(text, str) or not 1 <= len(text) <= 128:
        raise ValueError("Host visual typing requires 1 to 128 characters")
    plain = {" ": "spc", "-": "minus", "=": "equal", ".": "dot", ",": "comma",
             "/": "slash", ";": "semicolon", "'": "apostrophe", "[": "bracket_left",
             "]": "bracket_right", "\\": "backslash", "`": "grave"}
    shifted = {"!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6",
               "&": "7", "*": "8", "(": "9", ")": "0", "_": "minus", "+": "equal",
               ":": "semicolon", '"': "apostrophe", "<": "comma", ">": "dot",
               "?": "slash", "{": "bracket_left", "}": "bracket_right",
               "|": "backslash", "~": "grave"}
    result = []
    for ch in text:
        if "a" <= ch <= "z" or "0" <= ch <= "9":
            result.append([ch])
        elif "A" <= ch <= "Z":
            result.append(["shift", ch.lower()])
        elif ch in plain:
            result.append([plain[ch]])
        elif ch in shifted:
            result.append(["shift", shifted[ch]])
        else:
            raise ValueError("Host visual typing supports US ASCII keyboard characters only")
    return result


def ppm_bitmap(source, destination):
    raw = source.read_bytes()
    if len(raw) > 64 * 1024 * 1024:
        raise ValueError("QEMU display exceeds capture limit")
    # QEMU emits a P6 header with whitespace-delimited dimensions.
    pos = 0
    def token():
        nonlocal pos
        while pos < len(raw):
            if raw[pos:pos+1] == b"#":
                pos = raw.index(b"\n", pos) + 1
            elif raw[pos:pos+1].isspace():
                pos += 1
            else:
                break
        start = pos
        while pos < len(raw) and not raw[pos:pos+1].isspace():
            pos += 1
        return raw[start:pos]
    if token() != b"P6":
        raise ValueError("Unexpected QEMU capture format")
    width, height, maximum = int(token()), int(token()), int(token())
    if maximum != 255 or not 1 <= width <= 4096 or not 1 <= height <= 4096:
        raise ValueError("Invalid QEMU display dimensions")
    pos += 1
    pixels = raw[pos:]
    if len(pixels) != width * height * 3:
        raise ValueError("Incomplete QEMU display")
    scale = 2 if width <= 2048 and height <= 2048 else 1
    border = 32
    out_width, out_height = width * scale + 2 * border, height * scale + 2 * border
    stride = (out_width * 3 + 3) & ~3
    size = stride * out_height
    with destination.open("wb") as out:
        out.write(struct.pack("<2sIHHI", b"BM", 54 + size, 0, 0, 54))
        out.write(struct.pack("<IiiHHIIiiII", 40, out_width, out_height, 1, 24, 0, size, 0, 0, 0, 0))
        blank = b"\xff" * stride
        for _ in range(border):
            out.write(blank)
        for row in range(height - 1, -1, -1):
            rgb = pixels[row * width * 3:(row + 1) * width * 3]
            bgr = bytearray(rgb)
            bgr[0::3], bgr[2::3] = rgb[2::3], rgb[0::3]
            if scale == 2:
                enlarged = bytearray(width * 6)
                for channel in range(3):
                    enlarged[channel::6] = bgr[channel::3]
                    enlarged[channel+3::6] = bgr[channel::3]
                bgr = enlarged
            line = b"\xff" * (border * 3) + bgr + b"\xff" * (border * 3)
            for _ in range(scale):
                out.write(line)
                out.write(b"\xff" * (stride - len(line)))
        for _ in range(border):
            out.write(blank)
    return hashlib.sha256(raw).hexdigest()


def crop_bitmap(source, destination, box, *, pad=0):
    raw = source.read_bytes()
    width, height = struct.unpack_from("<ii", raw, 18)
    x, y, right, bottom = box
    x, y, right, bottom = max(0, x), max(0, y), min(width, right), min(height, bottom)
    if right <= x or bottom <= y:
        raise ValueError("Invalid screenshot crop")
    old_stride = (width * 3 + 3) & ~3
    w, h = right - x, bottom - y
    stride = (w * 3 + 3) & ~3
    h += 2 * pad
    blank = b"\xff" * (stride * pad)
    with destination.open("wb") as out:
        out.write(struct.pack("<2sIHHI", b"BM", 54 + stride * h, 0, 0, 54))
        out.write(struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, stride * h, 0, 0, 0, 0))
        out.write(blank)
        for row in range(height - bottom, height - y):
            offset = 54 + row * old_stride + x * 3
            out.write(raw[offset:offset + w * 3])
            out.write(b"\xff" * (stride - w * 3))
        out.write(blank)


def read_regions(bitmap, folder, report, recognize):
    """Second OCR pass over overlapping bands of the same verified frame."""
    width,height = report["width"],report["height"]
    extra = []
    for y in range(0,height,360):
        if height-y < 60:
            break
        region = folder/"region.bmp"
        # Windows OCR can return translated boxes for strips wider than 4:1.
        # Supply the margins ourselves so coordinates map back to the frame.
        band_height = min(420, height-y)
        pad = max(0, ((width+3)//4 - band_height + 1)//2)
        crop_bitmap(bitmap,region,(0,y,width,y+band_height),pad=pad)
        for word in recognize(region)["words"]:
            if word["y"] < pad or word["y"]+word["height"] > pad+band_height:
                continue
            word["y"] += y-pad
            def overlaps(item):
                return all(min(item[k]+item[size], word[k]+word[size]) > max(item[k],word[k])
                           for k,size in (("x","width"),("y","height")))
            if word["text"].strip() and not any(overlaps(w) for w in report["words"]):
                report["words"].append(word)
                extra.append(word["text"])
    if extra:
        report["text"] += "\n" + " ".join(extra)


def _display(state, query, arguments):
    if "sandbox" not in state:
        return qemu.qmp(state["qmp_port"], state["name"], Path(state["disk"]),
                        query=query, arguments=arguments)
    from . import sandbox
    if query=="screendump":
        sandbox.flush(state)
        sandbox.capture(state["sandbox"], arguments["filename"])
    else:
        state.setdefault("sandbox_input", []).extend(sandbox.event_codes(query, arguments))


def observe(state, timeout=30, expected=None, *, selector=None, detail=False):
    """Read only the owned QEMU framebuffer with the host's Windows OCR engine."""
    with tempfile.TemporaryDirectory(prefix="supervisor-display-") as temp:
        ppm, bmp = Path(temp) / "screen.ppm", Path(temp) / "screen.bmp"
        _display(state, query="screendump", arguments={"filename": str(ppm)})
        digest = ppm_bitmap(ppm, bmp)
        # The OCR bitmap is enlarged for recognition. Guest input is in native
        # framebuffer pixels, while QMP uses normalized coordinates.
        from .browser_console import png
        frame_png = png(ppm.read_bytes())
        frame_width, frame_height = struct.unpack(">II", frame_png[16:24])
        evidence_root = Path(state["visual_evidence_root"])
        evidence_root.mkdir(parents=True, exist_ok=True)
        target = evidence_root / (digest + ".ppm")
        if target.exists():
            if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                raise ValueError("Retained host screenshot changed")
        else:
            with tempfile.NamedTemporaryFile(dir=evidence_root, delete=False) as output:
                pending = Path(output.name)
                output.write(ppm.read_bytes())
            os.replace(pending, target)
        deadline = time.monotonic() + timeout
        def recognize(image):
            result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                     "-File", str(Path(__file__).with_name("host_ocr.ps1")), "-Image", str(image)],
                                    capture_output=True, text=True,
                                    timeout=max(0.1, min(30, deadline - time.monotonic())))
            if result.returncode:
                raise RuntimeError("Host Windows OCR unavailable: " + result.stderr[-500:])
            return json.loads(result.stdout)
        try:
            report = recognize(bmp)
            if detail or (selector and not matches(report["words"],selector)):
                read_regions(bmp, Path(temp), report, recognize)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError("Desktop OCR did not finish within its budget") from exc
        if not isinstance(report.get("text"), str) or not isinstance(report.get("words"), list):
            raise ValueError("Invalid host OCR result")
        if expected and expected not in report["text"] and len(expected) >= 5:
            # Desktop icons can touch a window's text. Re-read a bounded crop
            # around a partial OCR word and accept only an exact OCR match.
            for word in report["words"]:
                text = word["text"]
                if len(text) < 4 or text not in expected:
                    continue
                x, y = int(word["x"]), int(word["y"])
                right = int(x + word["width"])
                bottom = int(y + word["height"])
                crop = Path(temp) / "crop.bmp"
                crop_bitmap(bmp, crop, (x - 32, y - 12, right + 32, bottom + 12))
                cropped = recognize(crop)["text"]
                if expected in cropped:
                    report["text"] += "\n" + cropped
                    break
        for word in report["words"]:
            word["x"] -= 32
            word["y"] -= 32
        report["width"] -= 64
        report["height"] -= 64
        return dict(report, frame_width=frame_width, frame_height=frame_height,
                    screenshot_sha256=digest, screenshot_path=str(target))


def field_right(report, word):
    """Locate a single light edit box on the same row as a unique caption."""
    raw = Path(report["screenshot_path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != report["screenshot_sha256"]:
        raise ValueError("Field frame changed")
    from .browser_console import png
    image = png(raw)
    width, height = (int.from_bytes(image[i:i+4], "big") for i in (16,20))
    scale = report["width"]/width
    y = round((word["y"]+word["height"]/2)/scale)
    left = round((word["x"]+word["width"])/scale)
    pixels = raw[-width*height*3:]
    def bright(x, dy):
        start = ((y+dy)*width+x)*3
        return min(pixels[start:start+3]) >= 248
    if not 15 <= y < height-15:
        raise ValueError("Caption out of range")
    # Require a bounded horizontal run with contrasting surfaces above and below.
    runs = []
    start = None
    for x in range(left+2,min(width,left+360)):
        light = bright(x,0) and bright(x,-4) and bright(x,4)
        if light and start is None:
            start = x
        if not light and start is not None:
            if x-start >= 48 and not bright((x+start)//2,-14) and not bright((x+start)//2,14):
                runs.append((x+start)/2)
            start = None
    if len(runs)!=1:
        raise ValueError("No unique adjacent editable region")
    return dict(x=runs[0]*scale, y=y*scale, width=0, height=0)


def matches(words, selector):
    """Require one complete, contiguous, same-line OCR phrase."""
    tokens = selector.casefold().split()
    if not tokens:
        raise ValueError("Empty visual selector")
    found = []
    for i, first in enumerate(words):
        group = words[i:i+len(tokens)]
        if [w["text"].casefold() for w in group] != tokens:
            continue
        if any(abs(a["y"] - b["y"]) > max(a["height"], b["height"])*.6
               or not -4 <= b["x"]-a["x"]-a["width"] <= 2*a["height"]
               for a,b in zip(group,group[1:])):
            continue
        found.append(dict(first, width=group[-1]["x"]+group[-1]["width"]-first["x"]))
    return found


def native_point(report, word):
    """Map OCR coordinates back to native framebuffer pixels."""
    width, height = report["frame_width"], report["frame_height"]
    if not report["width"] or not report["height"]:
        raise ValueError("Invalid OCR frame dimensions")
    x = round((word["x"] + word["width"]/2) * width / report["width"])
    y = round((word["y"] + word["height"]/2) * height / report["height"])
    if not 0 <= x < width or not 0 <= y < height-48:
        raise ValueError("Guest input target is outside the application area")
    return x, y


def selector_label(selector):
    selector = selector.removeprefix("replace:").removeprefix("right-of:")
    if selector.startswith("row:"):
        return selector[4:].split("|", 1)[-1]
    return selector


def resolve_selector(report, selector):
    """Resolve literal OCR selectors or an explicitly anchored row."""
    selector = selector.removeprefix("replace:")
    if selector.startswith("row:"):
        anchor, separator, label = selector[4:].partition("|")
        if not separator or not anchor or not label:
            raise ValueError("Row selector requires anchor and label")
        anchors = matches(report["words"], anchor)
        if len(anchors) != 1:
            raise ValueError("Row anchor missing or ambiguous")
        reference = anchors[0]
        center = reference["y"] + reference["height"]/2
        return [word for word in matches(report["words"],label)
                if abs(word["y"]+word["height"]/2-center) <= max(word["height"],reference["height"])]
    hits = matches(report["words"], selector_label(selector))
    if selector.startswith("right-of:") and len(hits)==1:
        return [field_right(report,hits[0])]
    return hits


def _check_deadline(deadline, until):
    if deadline is not None and until >= deadline:
        raise TimeoutError("Wait exceeds remaining desktop budget")


def _wait_for_screen(guard, deadline, state, keys):
    guard()
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("Host visual typing deadline exceeded")
    _display(state, query="send-key",
        arguments={"keys": [{"type": "qcode", "data": key} for key in keys], "hold-time": 30},
    )
    time.sleep(0.10)


def _dispatch_click(operation, action, guard, send):
    if operation in ("click", "double_click", "right_click", "scroll"):
        button = (
            "right"
            if operation == "right_click"
            else (
                "wheel-up"
                if operation == "scroll" and action["direction"] == "up"
                else "wheel-down"
                if operation == "scroll"
                else "left"
            )
        )
        repeats = 2 if operation == "double_click" else 1
        for _ in range(repeats):
            guard()
            send([{"type": "btn", "data": {"button": button, "down": True}}])
            try:
                time.sleep(0.08)
            finally:
                send([{"type": "btn", "data": {"button": button, "down": False}}])
            if operation == "double_click":
                time.sleep(0.08)


def _validate_drag(starts, ends, source, target):
    if len(starts) != 1 or len(ends) != 1:
        raise ValueError("Drag source or destination is missing or ambiguous")
    if source["width"] != target["width"] or source["height"] != target["height"]:
        raise ValueError("Guest display changed during drag setup")


def execute(state, action, deadline=None):
    try:
        result = _execute(state, action, deadline)
        if "sandbox" in state:
            from . import sandbox
            sandbox.flush(state)
            if result.get("input_backend")=="host_qmp":
                result["input_backend"]="sandbox"
        return result
    finally:
        state.pop("sandbox_input", None)


def _locate_control(capture, selector, deadline):
    scans = 0
    while True:
        try:
            report = capture(selector=selector_label(selector))
        except TimeoutError as exc:
            if str(exc) not in ("Desktop OCR did not finish within its budget",
                                "Host visual observation deadline exceeded"):
                raise
            raise TimeoutError(f"Control {selector[:100]!r} not located before timeout. "
                               f"Completed scans without a match: {scans}. {exc}") from exc
        words = resolve_selector(report, selector)
        if len(words) == 1:
            return report, words[0]
        if words:
            raise ValueError(f"Ambiguous visible control {selector[:100]!r} ({len(words)} matches)")
        scans += 1
        if time.monotonic() >= deadline:
            raise ValueError(f"Visible control {selector[:100]!r} absent in {scans} completed scans")
        time.sleep(.19)


readout_reader = ContextVar("readout_reader", default=None)


def _read_display(state, capture, guard):
    reader = readout_reader.get()
    collect = state.get("guest_lifecycle_call")
    if not reader or not collect:
        raise ValueError("Foreground display reader unavailable")
    def verify():
        guard()
        if not re.fullmatch(r"ready:owned_foreground:[1-9][0-9]*", collect("collect")):
            raise ValueError("No owned foreground display")
    verify()
    report = capture()
    verify()
    text = reader(report)
    guard()
    return dict(actual=text, screenshot_sha256=report["screenshot_sha256"],
                screenshot_path=report["screenshot_path"])


def _execute(state, action, deadline=None):
    guard = state.get("input_guard", lambda: None)
    def capture(expected=None,selector=None):
        guard()
        remaining = 30 if deadline is None else deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Host visual observation deadline exceeded")
        return observe(state, remaining, expected, selector=selector,
                       detail=state.get("region_scan",False))
    operation = action["operation"]
    guest_call = state.get("guest_tool_call")
    def guest_point(word, report):
        return native_point(report, word)
    def guest_result(command):
        guard()
        reply=guest_call(command)
        if reply != "sent":
            raise ValueError("Restricted launcher tool did not complete: "+reply)
        report=capture()
        return {"passed":True,"tool_reply":"sent","input_backend":"guest_launcher","screenshot_sha256":report["screenshot_sha256"],
                "screenshot_path":report["screenshot_path"]}
    if operation == "wait":
        until=time.monotonic()+int(action["seconds"])
        _check_deadline(deadline, until)
        while time.monotonic()<until:
            guard()
            time.sleep(min(.2,max(0,until-time.monotonic())))
        report=capture()
        return {"passed":True,"input_backend":"host_wait","screenshot_sha256":report["screenshot_sha256"],
                "screenshot_path":report["screenshot_path"]}
    if operation == "app_close":
        lifecycle=state.get("guest_lifecycle_call")
        if lifecycle is None:
            raise ValueError("Normal application close unavailable")
        guard()
        if lifecycle("close")!="close requested":
            raise ValueError("Normal close request was refused")
        report=capture()
        return {"passed":True,"input_backend":"guest_launcher","screenshot_sha256":report["screenshot_sha256"],
                "screenshot_path":report["screenshot_path"]}
    if operation == "type":
        if guest_call:
            selector=action["selector"].removeprefix("replace:")
            report=capture(selector=selector_label(selector))
            words=resolve_selector(report,selector)
            if len(words)!=1:
                raise ValueError("Visible edit control is missing or ambiguous")
            word=words[0]
            x,y=guest_point(word,report)
            return guest_result(f"type {x} {y} {action['text']}")
        codes = key_codes(action["text"])
        selector = action["selector"]
        replace = selector.startswith("replace:")
        clicked = execute(state, {"operation": "click", "selector": selector.removeprefix("replace:")}, deadline)
        if replace:
            codes.insert(0, ["ctrl", "a"])
        for keys in codes:
            _wait_for_screen(guard, deadline, state, keys)
        # Moving after the last key clears the text pointer in the guest.
        guard()
        _display(state, query="input-send-event", arguments={"events":[
                     {"type":"abs","data":{"axis":"x","value":31000}},
                     {"type":"abs","data":{"axis":"y","value":900}}]})
        time.sleep(.3)
        return clicked

    if operation == "assert" and action["selector"] == "screen:readout":
        return _read_display(state, capture, guard)
    if guest_call and operation == "key" and action["selector"] == "focus":
        return guest_result("key 0 0 "+action["key"])
    if guest_call and operation == "click" and re.fullmatch(r"point:[0-9]{1,4}:[0-9]{1,4}", action["selector"]):
        _, x, y = action["selector"].split(":")
        return guest_result(f"click {x} {y}")

    def capture_report(capture, operation):
        nonlocal report
        report = capture(action.get("expected") if operation == "assert" else None)
        if operation == "assert":
            if action["selector"] != "screen":
                raise ValueError("Host visual assertions require selector 'screen'")
            return {
                "actual": report["text"],
                "screenshot_sha256": report["screenshot_sha256"],
                "screenshot_path": report["screenshot_path"],
            }
        return {
            "passed": True,
            "actual": report["text"],
            "screenshot_sha256": report["screenshot_sha256"],
            "screenshot_path": report["screenshot_path"],
        }

    if operation in ("assert", "state", "elements", "windows", "screenshot"):
        return capture_report(capture, operation)

    def check_coordinates(x, y):
        if not 0 <= x <= 32767 or not 0 <= y < 32767 * (1 - 96 / report["height"]):
            raise ValueError("Invalid visible click position")

    def locate_point(guest_point, word, operation, guest_result):
        px, py = guest_point(word, report)
        if operation in ("click", "double_click", "right_click", "move"):
            verb = {"double_click": "double", "right_click": "right"}.get(operation, operation)
            return guest_result(f"{verb} {px} {py}")
        if operation == "scroll":
            return guest_result(f"scroll {px} {py} {action['direction']}")
        return guest_result(f"key {px} {py} {action['key']}")

    def resolve_keys(operation, guard):
        nonlocal keys
        if operation == "key":
            mapping = {
                "tab": ["tab"],
                "enter": ["ret"],
                "escape": ["esc"],
                "backspace": ["backspace"],
                "up": ["up"],
                "down": ["down"],
                "left": ["left"],
                "right": ["right"],
                "home": ["home"],
                "end": ["end"],
                "ctrl+a": ["ctrl", "a"],
                "ctrl+z": ["ctrl", "z"],
                "ctrl+y": ["ctrl", "y"],
                "shift+tab": ["shift", "tab"],
            }
            keys = mapping.get(action["key"])
            if not keys:
                raise ValueError("Replay key is unavailable")
            guard()
            _display(state, query="send-key",
                arguments={"keys": [{"type": "qcode", "data": key} for key in keys], "hold-time": 30},
            )

    if operation in ("click", "double_click", "right_click", "move", "scroll", "key"):
        click_deadline = time.monotonic() + 15
        deadline = min(deadline, click_deadline) if deadline is not None else click_deadline
        report, word = _locate_control(capture, action["selector"], deadline)
        x = round((word["x"] + word["width"] / 2) * 32767 / report["width"])
        y = round((word["y"] + word["height"] / 2) * 32767 / report["height"])
        check_coordinates(x, y)
        if guest_call:
            return locate_point(guest_point, word, operation, guest_result)
        def send(events):
            _display(state, query="input-send-event", arguments={"events": events})
        guard()
        send([{"type": "abs", "data": {"axis": "x", "value": x}},
              {"type": "abs", "data": {"axis": "y", "value": y}}])
        time.sleep(.25)
        guard()
        _dispatch_click(operation, action, guard, send)
        resolve_keys(operation, guard)
        if operation != "move":
            guard()
            send([{"type":"abs","data":{"axis":"x","value":32000}},
                  {"type":"abs","data":{"axis":"y","value":1050}}])
        time.sleep(.2)
        result=capture()
        return {"passed":True,"input_backend":"host_qmp","screenshot_sha256":result["screenshot_sha256"],
                "screenshot_path":result["screenshot_path"]}
    if operation == "drag":
        deadline = min(deadline, time.monotonic()+15) if deadline is not None else time.monotonic()+15
        source = capture(selector=selector_label(action["selector"]))
        target = source
        starts = resolve_selector(source, action["selector"])
        ends = resolve_selector(target, action["destination"])
        _validate_drag(starts, ends, source, target)
        def point(word):
            x = round((word["x"]+word["width"]/2)*32767/source["width"])
            y = round((word["y"]+word["height"]/2)*32767/source["height"])
            if not 0 <= x <= 32767 or not 0 <= y < 32767*(1-96/source["height"]):
                raise ValueError("Drag point is outside the application area")
            return x,y
        start, finish = point(starts[0]), point(ends[0])
        if guest_call:
            a=guest_point(starts[0],source); b=guest_point(ends[0],target)
            return guest_result(f"drag {a[0]} {a[1]} {b[0]} {b[1]}")
        def send(x,y,down=None):
            events=[{"type":"abs","data":{"axis":"x","value":x}},
                    {"type":"abs","data":{"axis":"y","value":y}}]
            if down is not None:
                events.append({"type":"btn","data":{"button":"left","down":down}})
            _display(state, query="input-send-event",arguments={"events":events})
        guard()
        send(*start)
        time.sleep(.25)
        guard()
        send(*start,True)
        try:
            for index in range(1,13):
                guard()
                x=start[0]+(finish[0]-start[0])*index//12
                y=start[1]+(finish[1]-start[1])*index//12
                send(x,y)
                time.sleep(.035)
        finally:
            send(*finish,False)
        guard()
        send(32000,1050)
        result=capture()
        return {"passed":True,"input_backend":"host_qmp","screenshot_sha256":result["screenshot_sha256"],
                "screenshot_path":result["screenshot_path"]}
    raise ValueError("Host visual operation unavailable")
