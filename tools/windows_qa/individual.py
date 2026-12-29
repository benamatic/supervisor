"""Individual tool scoring. The on-disk ledger enforces a ten-start ceiling per tool."""

import ctypes as ct

ct.windll.user32.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
import os, time, json, hashlib, traceback, uuid, asyncio, wave, argparse
from pathlib import Path
import toolkit as t
import media_tools as m
import desktop_tools as d
import numpy as np

B = t.BASE
tools = {}
sandbox = False


def case(fn):
    tools[fn.__name__] = fn
    return fn


def equal(expected, observed):
    log.setdefault("checks", []).append([expected, observed])
    if expected != observed:
        raise AssertionError((expected, observed))


phrases = "red apple|green forest|blue ocean|yellow flower|purple mountain|orange juice|silver moon|golden sun|white snow|black coffee".split(
    "|"
)


def samples(path):
    with wave.open(str(path)) as f:
        equal(2, f.getsampwidth())
        return f.getframerate(), np.frombuffer(
            f.readframes(f.getnframes()), dtype="<i2"
        )[:: f.getnchannels()]


def tone(path, freq):
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 44100, 0, "NONE", ""))
        x = np.arange(13230) / 44100
        f.writeframes(
            (220 * np.sin(x * freq * 2 * np.pi) * np.sin(np.pi * x / 0.3) ** 2)
            .astype("<i2")
            .tobytes()
        )


@case
def clipboard(i):
    text = "Synthetic 0O1l ✓ " + str(i)
    equal(text, m.clipboard_roundtrip(text))
    log["cleanup"].append("original clipboard payloads restored and byte checked")


@case
def tts(i):
    path = folder / "voice.wav"
    log["phrase"] = phrases[i]
    m.speak(path, phrases[i], i % 3 - 1)
    rate, pcm = samples(path)
    log["duration"] = len(pcm) / rate
    equal(True, bool(0.25 < len(pcm) / rate < 6 and np.std(pcm) > 100))


@case
def stt(i):
    path = out / "tts" / str(i) / "voice.wav"
    if sandbox:
        import offline
        equal(phrases[i], offline.transcribe(path, phrases))
    else:
        equal(phrases[i], m.transcribe(path))


@case
def playback(i):
    path = folder / "tone.wav"
    tone(path, 380 + i * 30)
    start = time.perf_counter()
    m.play(path)
    log["elapsed"] = time.perf_counter() - start
    equal(True, 0.27 <= log["elapsed"] < 3)


@case
def capture_audio(i):
    path = folder / "input.wav"
    target = folder / "recording.wav"
    freq = 400 + i * 40
    tone(path, freq)
    if build=="guest":
        log["endpoint"]=m.capture_guest_output(path,target, sandbox=sandbox)
    else:
        asyncio.run(m.record_private(path, target))
    rate, pcm = samples(target)
    peak = int(round(np.argmax(abs(np.fft.rfft(pcm))) * rate / len(pcm)))
    log.update(peak=peak, frequency=freq)
    equal(True, abs(peak - freq) <= 4 and len(pcm) > 0.2 * rate)


@case
def open_dialog(i):
    path = folder / f"open {i}.txt"
    path.write_text("synthetic")
    equal(str(path), str(Path(d.choose_file("askopenfilename", path, log))))


@case
def save_dialog(i):
    path = folder / f"new {i}.txt"
    equal(str(path), str(Path(d.choose_file("asksaveasfilename", path, log))))
    equal(False, path.exists())


def native_fixture(*args):
    import sys
    return t.native(log, [sys.executable, "-I", "-S", "-B", str(B/"native_fixture.py"), *args],
                    "SupervisorNativeFixture")


def calc():
    if sandbox:
        return native_fixture()
    classic = Path(os.environ["WINDIR"])/"System32"/"win32calc.exe"
    if classic.is_file():
        return t.native(log,[str(classic)],("SciCalc","CalcFrame"))
    return t.native(log, ["calc.exe"], "ApplicationFrameWindow", "CalculatorApp.exe")


def note(path):
    if sandbox:
        return native_fixture(str(path))
    return t.native(
        log,
        [os.path.join(os.environ["WINDIR"], "System32", "notepad.exe"), str(path)],
        "Notepad",
    )


@case
def launch(i):
    with calc() as w:
        equal(True, w.process.is_running() and bool(d.gui.IsWindowVisible(w.h)))


@case
def identify(i):
    with calc() as w:
        if sandbox:
            handle = w.button(130+i)
            equal(130+i, d.gui.GetDlgCtrlID(handle))
            equal(w.process.pid, t.pid(handle))
            equal(str(i), d.gui.GetWindowText(handle))
            return
        if d.gui.GetClassName(w.h) in ("SciCalc","CalcFrame","SupervisorNativeFixture"):
            item=w.element(str(130+i))
            equal(str(130+i),item.CurrentAutomationId)
            equal(50000,item.CurrentControlType)
            equal(w.process.pid,item.CurrentProcessId)
            return
        aid = f"num{i}Button"
        item = w.element(aid)
        equal(aid, item.CurrentAutomationId)
        equal(w.process.pid, item.CurrentProcessId)


@case
def activate(i):
    with calc() as w:
        n = (i % 9) + 1
        if d.gui.GetClassName(w.h) in ("SciCalc","CalcFrame","SupervisorNativeFixture"):
            if sandbox:
                w.message(w.button(130+n), 0xF5)  # BM_CLICK
                buf=ct.create_unicode_buffer(64)
                t.wait(lambda: w.message(w.child("Static"),13,len(buf),ct.addressof(buf)) and buf.value == str(n))
                equal(str(n),buf.value)
                return
            w.invoke(str(130+n))
            display=w.element("150")
            from comtypes.client import GetModule
            pattern=GetModule("UIAutomationCore.dll").IUIAutomationLegacyIAccessiblePattern
            value=display.GetCurrentPattern(10018).QueryInterface(pattern).CurrentValue
            if not value:
                buf=ct.create_unicode_buffer(256)
                w.message(display.CurrentNativeWindowHandle,13,len(buf),ct.addressof(buf))
                value=buf.value
            equal(str(n),(value or "").strip().rstrip("."))
            return
        w.invoke(f"num{n}Button")
        equal("Display is " + str(n), w.element("CalculatorResults").CurrentName)


@case
def read_text(i):
    path = folder / "read.txt"
    text = "Read 0O1l " + str(i) + "  "
    path.write_text(text)
    with note(path) as w:
        t.wait(lambda: d.gui.GetWindowText(w.h).split(" - ")[0] in (path.stem,path.name))
        equal(text, t.Editor(w, "Edit").read())


@case
def multiline(i):
    path = folder / "type.txt"
    path.touch()
    with note(path) as w:
        t.wait(lambda: d.gui.GetWindowText(w.h).split(" - ")[0] in (path.stem,path.name))
        e = t.Editor(w, "Edit")
        lines = ["Sample " + str(i), " 0O1l  ", "end"]
        e.enter(lines)
        actual = e.read()
        w.save_command("Save")
        equal("\r\n".join(lines), actual)


@case
def save(i):
    path = folder / "saved.txt"
    path.touch()
    text = "Save " + str(i)
    with note(path) as w:
        t.wait(lambda: d.gui.GetWindowText(w.h).split(" - ")[0] in (path.stem,path.name))
        t.Editor(w, "Edit").enter([text])
        w.save_command("Save")
        t.wait(lambda: path.stat().st_size)
        equal(text, path.read_text(encoding="utf-8-sig"))


@case
def reopen(i):
    path = folder / "reopen.txt"
    path.write_text("Before")
    with note(path) as w:
        t.wait(lambda: d.gui.GetWindowText(w.h).split(" - ")[0] in (path.stem,path.name))
        equal("Before", t.Editor(w, "Edit").read())
    path.write_text("After " + str(i))
    with note(path) as w:
        t.wait(lambda: d.gui.GetWindowText(w.h).split(" - ")[0] in (path.stem,path.name))
        equal("After " + str(i), t.Editor(w, "Edit").read())


@case
def waits(i):
    start = time.perf_counter()
    limit = 0.03 + i * 0.008
    t.wait(lambda: time.perf_counter() - start >= limit, 1)
    equal(True, limit <= time.perf_counter() - start < 1)


@case
def timeout(i):
    start = time.perf_counter()
    try:
        t.wait(lambda: False, 0.01 + i * 0.005)
    except t.Deadline:
        equal(True, 0.01 + i * 0.005 <= time.perf_counter() - start < 1)
    else:
        raise AssertionError("no deadline")


@case
def error_detection(i):
    try:
        t.verify({}, "wrong", i, i + 1)
    except t.Mismatch:
        equal(True, True)
    else:
        raise AssertionError("false pass")


@case
def cleanup(i):
    path = folder / "empty.txt"
    path.touch()
    try:
        with note(path) as w:
            t.wait(lambda: d.gui.GetWindowText(w.h).split(" - ")[0] in (path.stem,path.name))
            raise t.Cancelled("synthetic")
    except t.Cancelled:
        equal(False, w.process.is_running())


@case
def cancel(i):
    old = t.STOP
    try:
        t.STOP = folder / "STOP"
        t.STOP.touch()
        try:
            t.wait(lambda: True)
        except t.Cancelled:
            equal(False, False)
        else:
            raise AssertionError("stop ignored")
    finally:
        t.STOP = old


def run(name, i):
    global folder, log
    folder = out / name / str(i)
    if folder.exists():
        return
    t.check_stop()
    folder.mkdir(parents=True)
    log = dict(
        tool=name,
        attempt=i + 1,
        build=build,
        start=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        cleanup=[],
        retries=0,
    )
    start = time.perf_counter()
    try:
        time.sleep(i % 3 * 0.013)
        tools[name](i)
        if not log.get("checks"):
            raise AssertionError("no observation")
        log["result"] = "pass"
    except Exception:
        log.update(result="fail", error=traceback.format_exc())
        print(log["error"][-650:], flush=True)
    finally:
        log.setdefault("result", "interrupted")
        log["seconds"] = round(time.perf_counter() - start, 3)
        (folder / "result.json").write_text(json.dumps(log, indent=2))
        with (out / "ledger.jsonl").open("a") as f:
            print(json.dumps(log), file=f)
        print(name, i + 1, log["result"], log["seconds"], flush=True)


import threading, html
from urllib.parse import parse_qs
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from contextlib import contextmanager


@contextmanager
def web(i, initial=True):
    token = uuid.uuid4().hex
    events = []
    log.update(token=token, events=events)

    class Site(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path != "/" + token:
                return self.send_error(404)
            fields = [
                '<label>Text<input name="value"></label>',
                '<label>Option<select name="color"><option>Choose</option><option>Red</option><option>Blue</option></select></label>',
            ]
            if i % 2:
                fields.reverse()
            self.reply(
                '<form method=post><input type=hidden name=token value="'
                + token
                + '">'
                + "<br>".join(fields)
                + "<button>Send</button></form><h1>"
                + token
                + "</h1>"
            )

        def do_POST(self):
            if self.path != "/" + token:
                return self.send_error(404)
            data = parse_qs(
                self.rfile.read(int(self.headers["Content-Length"])).decode(),
                keep_blank_values=True,
            )
            events.append(data)
            self.reply("<h1>Received " + html.escape(data["token"][0]) + "</h1>")

        def reply(self, text):
            self.send_response(200)
            self.send_header("Content-Type", "text/html;charset=utf-8")
            self.end_headers()
            self.wfile.write(text.encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Site) as server:
        log["origin"] = f"http://127.0.0.1:{server.server_port}"
        thread = threading.Thread(
            target=server.serve_forever, args=(0.05,), daemon=True
        )
        thread.start()
        try:
            with t.browser(log, folder) as p:
                p.set_viewport_size(dict(width=760 + i * 35, height=520))
                url = log["origin"] + "/" + token
                if initial:
                    p.goto(url)
                yield p, url
        finally:
            server.shutdown()
            thread.join()


@case
def navigate(i):
    with web(i, False) as (p, url):
        equal(200, p.goto(url).status)
        equal(url, p.url)
        equal(log["token"], p.locator("h1").inner_text())


@case
def fill(i):
    with web(i) as (p, url):
        text = f"0O1l & café {i}"
        t.control(log, p, "textbox", "Text").fill(text)
        equal(text, p.evaluate("document.querySelector('input[name=value]').value"))


@case
def select_option(i):
    with web(i) as (p, url):
        value = ["Red", "Blue"][i % 2]
        t.control(log, p, "combobox", "Option").select_option(label=value)
        equal(value, p.locator("option:checked").inner_text())


@case
def submit(i):
    with web(i) as (p, url):
        t.control(log, p, "button", "Send").click()
        p.wait_for_function("document.querySelector('h1').innerText.startsWith('Received ')")
        equal("Received " + log["token"], p.locator("h1").inner_text())
    equal([dict(token=[log["token"]], value=[""], color=["Choose"])], log["events"])


@case
def private_clipboard(i):
    text = f"Private 0O1l {i} ✓"
    equal(text, asyncio.run(m.private_transfer(text)))


import tkinter as tk
from PIL import Image, ImageDraw, ImageTk
from contextlib import contextmanager


@contextmanager
def fixture(i):
    root = tk.Tk()
    original = d.api.GetCursorPos()
    try:
        root.overrideredirect(True)
        root.geometry(f"640x360+{120 + i * 10}+{160 + i * 4}")
        root.attributes("-topmost", True)
        cv = tk.Canvas(
            root, width=640, height=360, background="#183863", highlightthickness=0
        )
        cv.pack(fill="both", expand=True)
        cv.create_text(
            320,
            28,
            text="Standalone input test   •   " + log["tool"],
            fill="white",
            font=("Segoe UI", 14),
        )

        def pump():
            root.update()
            time.sleep(0.023)
            root.update()

        root.update()
        root.focus_force()
        cv.focus_set()
        pump()
        s = d.Surface(root.winfo_id(), pump)
        log["hwnd"] = s.h
        s.acquire(log)
        s.guard()
        require_idle()
        yield s, cv
    finally:
        if (
            "s" in locals()
            and d.gui.GetForegroundWindow() == s.h
            and d.top(d.gui.WindowFromPoint(d.api.GetCursorPos())) == s.h
            and d.api.GetCursorPos() != original
        ):
            d.api.SetCursorPos(original)
        root.destroy()
        log["cleanup"].append("destroyed test surface")


def require_idle():
    if any(d.api.GetAsyncKeyState(k) & 32768 for k in (1, 2, 4, 16, 17, 18, 91, 92)):
        raise t.TargetError("active input")


def mouse_case(i, kind):
    with fixture(i) as (s, cv):
        x, y = 100 + i * 7, 130 + i * 4
        events = []
        cv.create_rectangle(x - 30, y - 30, x + 30, y + 30, fill="#88ccee", outline="")
        cv.bind("<Motion>", lambda e: events.append(["move", e.x, e.y]))
        cv.bind("<ButtonPress-1>", lambda e: events.append(["down", e.x, e.y]))
        cv.bind("<ButtonRelease-1>", lambda e: events.append(["up", e.x, e.y]))
        cv.bind("<Double-Button-1>", lambda e: events.append(["double", e.x, e.y]))
        cv.bind("<ButtonRelease-3>", lambda e: events.append(["right", e.x, e.y]))
        cv.bind("<MouseWheel>", lambda e: events.append(["wheel", e.delta]))
        s.pump()
        s.move(x, y)
        log["events"] = events
        if kind == "move":
            equal(list(s.absolute(x, y)), list(d.api.GetCursorPos()))
        elif kind == "hover":
            # Trigger a real item transition, separate from cursor coordinates.
            hits = []
            box = cv.create_rectangle(300, 130, 440, 240, fill="yellow")
            cv.tag_bind(box, "<Enter>", lambda e: hits.append("entered"))
            s.move(350 + i, 180)
            time.sleep(0.08 + i * 0.01)
            s.pump()
            equal(["entered"], hits)
            equal(True, box in cv.find_withtag("current"))
        elif kind == "drag":
            a, b = 410 + i * 6, 255
            obj = cv.create_oval(x - 10, y - 10, x + 10, y + 10, fill="red")
            cv.bind(
                "<B1-Motion>",
                lambda e: cv.coords(obj, e.x - 10, e.y - 10, e.x + 10, e.y + 10),
            )
            cv.create_rectangle(a - 30, b - 30, a + 30, b + 30, outline="white")
            s.drag(a, b)
            equal([a - 10, b - 10, a + 10, b + 10], cv.coords(obj))
            equal(
                [["down", x, y], ["up", a, b]],
                [v for v in events if v[0] in ("down", "up")],
            )
        elif kind == "scroll":
            steps = (1 + i % 3) * (-1 if i % 2 else 1)
            s.scroll(steps)
            equal(steps * 120, sum(e[1] for e in events if e[0] == "wheel"))
        else:
            double = kind == "double"
            s.button(right=kind == "right", count=2 if double else 1)
            expected = (
                ["down", "up", "double", "up"]
                if double
                else ["right"]
                if kind == "right"
                else ["down", "up"]
            )
            equal([[a, x, y] for a in expected], [v for v in events if v[0] != "move"])


for name in ["move", "hover", "click", "double", "right", "drag", "scroll"]:
    tools[name] = lambda i, n=name: mouse_case(i, n)


@case
def shortcut(i):
    with fixture(i) as (s, cv):
        entry = tk.Entry(cv)
        entry.place(x=80, y=120, width=350)
        text = "Owned text " + str(i)
        entry.insert(0, text)
        entry.focus_set()
        s.pump()
        equal(False, entry.selection_present())
        s.shortcut(17, 65)
        equal(True, entry.selection_present())
        equal([0, len(text)], [entry.index("sel.first"), entry.index("sel.last")])


@case
def key_combo(i):
    with fixture(i) as (s, cv):
        keys = []
        cv.bind("<Shift-KeyPress-F2>", lambda e: keys.append(e.keysym))
        cv.focus_set()
        s.pump()
        s.shortcut(16, 113)
        equal(["F2"], keys)


@case
def resize(i):
    with fixture(i) as (s, cv):
        x, y, *_ = d.gui.GetWindowRect(s.h)
        w, h = 550 + i * 8, 310 + i * 4
        s.place(x, y, w, h)
        equal([x, y, x + w, y + h], list(d.gui.GetWindowRect(s.h)))


@case
def position(i):
    with fixture(i) as (s, cv):
        x, y = 400 + i * 12, 270 + i * 8
        s.place(x, y, 640, 360)
        equal([x, y], list(d.gui.GetWindowRect(s.h)[:2]))


@case
def multi_monitor(i):
    with fixture(i) as (s, cv):
        areas = d.monitor_areas()
        equal(True, len(areas) >= 2)
        for area in [areas[1], areas[0]]:
            x, y = area[0] + 60 + i * 10, area[1] + 110
            s.place(x, y, 640, 360)
            equal(
                list(area),
                list(d.api.GetMonitorInfo(d.api.MonitorFromWindow(s.h))["Work"]),
            )
            equal([x, y], list(d.gui.GetWindowRect(s.h)[:2]))


@case
def screenshot(i):
    with fixture(i) as (s, cv):
        color = (120 + i * 9, 80, 60)
        cv.create_rectangle(
            150, 100, 400, 250, fill="#%02x%02x%02x" % color, outline=""
        )
        s.pump()
        im = s.capture()
        equal([640, 360], list(im.size))
        equal(list(color), list(im.getpixel((200, 160))))
        im.save(folder / "surface.png")


@case
def ocr(i):
    with fixture(i) as (s, cv):
        text = [
            "BLUE RIVER",
            "GREEN FIELD",
            "RED APPLE",
            "WHITE CLOUD",
            "YELLOW SUN",
            "DARK NIGHT",
            "SILVER MOON",
            "GOLD STAR",
            "FRESH WATER",
            "BLACK COFFEE",
        ][i]
        cv.create_rectangle(10, 85, 630, 240, fill="white", outline="")
        cv.create_text(320, 160, text=text, font=("Arial", 32), fill="black")
        s.pump()
        image = s.capture().crop((15, 90, 625, 235))
        image.save(folder / "ocr.png")
        if sandbox:
            import offline
            equal(text, offline.recognize(image))
        else:
            equal(text, asyncio.run(m.ocr(image)))


@case
def image_match(i):
    with fixture(i) as (s, cv):
        patch = Image.new("RGB", (42, 42), "#fe924a")
        draw = ImageDraw.Draw(patch)
        draw.polygon([(3, 5), (35, 20), (9, 37)], fill="#114045")
        photo = ImageTk.PhotoImage(patch)
        x, y = 50 + i * 42, 90 + i * 12
        cv.create_image(x, y, image=photo, anchor="nw")
        s.pump()
        equal([x, y], list(m.match(s.capture(), patch)))


def main():
    global out, build
    p = argparse.ArgumentParser()
    p.add_argument("batch")
    p.add_argument("--tools", nargs="+", default=list(tools), choices=list(tools))
    p.add_argument("--to", type=int, choices=range(1, 11), default=10)
    args = p.parse_args()
    if not args.batch.isalnum():
        raise ValueError("alphanumeric batch only")
    out = B / "individual-runs" / args.batch
    build = hashlib.sha256(
        b"".join(
            (B / n).read_bytes()
            for n in [
                "individual.py",
                "desktop_tools.py",
                "media_tools.py",
                "toolkit.py",
                "speech.ps1",
                "system_clip.py",
                "requirements-individual.txt",
            ]
        )
    ).hexdigest()
    for name in args.tools:
        for i in range(args.to):
            run(name, i)


if __name__ == "__main__":
    main()
