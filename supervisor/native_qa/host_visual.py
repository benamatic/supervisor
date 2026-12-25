"""Observe a QEMU display from the coordinator, without executing guest code."""
import hashlib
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


def crop_bitmap(source, destination, box):
    raw = source.read_bytes()
    width, height = struct.unpack_from("<ii", raw, 18)
    x, y, right, bottom = box
    x, y, right, bottom = max(0, x), max(0, y), min(width, right), min(height, bottom)
    if right <= x or bottom <= y:
        raise ValueError("Invalid screenshot crop")
    old_stride = (width * 3 + 3) & ~3
    w, h = right - x, bottom - y
    stride = (w * 3 + 3) & ~3
    with destination.open("wb") as out:
        out.write(struct.pack("<2sIHHI", b"BM", 54 + stride * h, 0, 0, 54))
        out.write(struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, stride * h, 0, 0, 0, 0))
        for row in range(height - bottom, height - y):
            offset = 54 + row * old_stride + x * 3
            out.write(raw[offset:offset + w * 3])
            out.write(b"\xff" * (stride - w * 3))


def observe(state, timeout=30, expected=None):
    """Read only the owned QEMU framebuffer with the host's Windows OCR engine."""
    with tempfile.TemporaryDirectory(prefix="supervisor-display-") as temp:
        ppm, bmp = Path(temp) / "screen.ppm", Path(temp) / "screen.bmp"
        qemu.qmp(state["qmp_port"], state["name"], Path(state["disk"]),
                 query="screendump", arguments={"filename": str(ppm)})
        digest = ppm_bitmap(ppm, bmp)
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
        report = recognize(bmp)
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
        return dict(report, screenshot_sha256=digest, screenshot_path=str(target))


def execute(state, action, deadline=None):
    def capture(expected=None):
        remaining = 30 if deadline is None else deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Host visual observation deadline exceeded")
        return observe(state, remaining, expected)
    operation = action["operation"]
    if operation == "type":
        codes = key_codes(action["text"])
        clicked = execute(state, {"operation": "click", "selector": action["selector"]}, deadline)
        for keys in codes:
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("Host visual typing deadline exceeded")
            qemu.qmp(state["qmp_port"], state["name"], Path(state["disk"]), query="send-key",
                     arguments={"keys": [{"type": "qcode", "data": key} for key in keys], "hold-time": 30})
            time.sleep(0.04)
        return clicked
    if operation in ("assert", "state", "elements", "windows", "screenshot"):
        report = capture(action.get("expected") if operation == "assert" else None)
        if operation == "assert":
            if action["selector"] != "screen":
                raise ValueError("Host visual assertions require selector 'screen'")
            return {"actual": report["text"], "screenshot_sha256": report["screenshot_sha256"],
                    "screenshot_path": report["screenshot_path"]}
        return {"passed": True, "actual": report["text"], "screenshot_sha256": report["screenshot_sha256"],
                "screenshot_path": report["screenshot_path"]}
    if operation == "click":
        click_deadline = time.monotonic() + 15
        deadline = min(deadline, click_deadline) if deadline is not None else click_deadline
        while True:
            report = capture()
            words = [w for w in report["words"] if w["text"].casefold() == action["selector"].casefold()]
            if words or time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        if len(words) != 1:
            raise ValueError("Visible click text is missing or ambiguous")
        word = words[0]
        x = round((word["x"] + word["width"] / 2) * 32767 / report["width"])
        y = round((word["y"] + word["height"] / 2) * 32767 / report["height"])
        if not 0 <= x <= 32767 or not 0 <= y <= 32767:
            raise ValueError("Invalid visible click position")
        def send(events):
            qemu.qmp(state["qmp_port"], state["name"], Path(state["disk"]),
                     query="input-send-event", arguments={"events": events})
        send([{"type": "abs", "data": {"axis": "x", "value": x}},
              {"type": "abs", "data": {"axis": "y", "value": y}},
              {"type": "btn", "data": {"button": "left", "down": True}}])
        try:
            time.sleep(0.1)
        finally:
            send([{"type": "btn", "data": {"button": "left", "down": False}}])
        time.sleep(1)
        return {"passed": True, "screenshot_sha256": report["screenshot_sha256"],
                "screenshot_path": report["screenshot_path"]}
    raise ValueError("Host visual operation unavailable")
