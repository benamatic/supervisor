"""Bounded native desktop actions. Every input requires an owned foreground target."""

import ctypes as ct, os, subprocess, sys
import win32api as api, win32gui as gui, win32con as c, win32process as proc
from PIL import Image
import struct
import time
from toolkit import wait, check_stop, TargetError


def monitor_areas():
    return [api.GetMonitorInfo(m[0])["Work"] for m in api.EnumDisplayMonitors()]


def top(h):
    return gui.GetAncestor(h, 2)


def require(condition):
    if not condition:
        raise TargetError("ownership or foreground changed")


class Surface:
    def __init__(self, h, pump):
        self.h = top(h)
        self.pump = pump
        require(proc.GetWindowThreadProcessId(self.h)[1] == os.getpid())

    def owned(self):
        check_stop()
        if not gui.IsWindow(self.h):
            raise TargetError("test window destroyed")
        if proc.GetWindowThreadProcessId(self.h)[1] != os.getpid():
            raise TargetError("test window owner changed")

    def acquire(self, log):
        self.owned()
        log["initial_foreground"] = gui.GetForegroundWindow() == self.h
        if not log["initial_foreground"]:
            log["activation_accepted"] = bool(ct.windll.user32.SetForegroundWindow(self.h))
        def active():
            self.pump()
            self.owned()
            return gui.GetForegroundWindow() == self.h
        try:
            wait(active, 2)
        except TimeoutError as exc:
            raise TargetError("test window could not acquire foreground") from exc

    def guard(self, point=None):
        self.owned()
        if gui.GetForegroundWindow() != self.h:
            raise TargetError("test window lost foreground")
        if point is not None:
            require(top(gui.WindowFromPoint(point)) == self.h)

    def absolute(self, x, y):
        return gui.ClientToScreen(self.h, (x, y))

    def move(self, x, y):
        pt = self.absolute(x, y)
        self.guard(pt)
        api.SetCursorPos(pt)
        self.pump()
        self.guard(pt)
        require(api.GetCursorPos() == pt)

    def button(self, right=False, count=1):
        down, up = (8, 16) if right else (2, 4)
        point = api.GetCursorPos()
        for i in range(count):
            self.guard(point)
            require(point == api.GetCursorPos())
            try:
                api.mouse_event(down, 0, 0)
            finally:
                api.mouse_event(up, 0, 0)
            self.pump()

    def drag(self, x, y):
        start = api.GetCursorPos()
        end = self.absolute(x, y)
        self.guard(start)
        self.guard(end)
        try:
            api.mouse_event(2, 0, 0)
            self.pump()
            for i in range(1, 9):
                pt = tuple(a + (b - a) * i // 8 for a, b in zip(start, end))
                self.guard(pt)
                api.SetCursorPos(pt)
                self.pump()
                require(api.GetCursorPos() == pt)
            # Give the remote desktop a full input cycle before releasing capture.
            time.sleep(.09)
            self.pump()
            self.guard(end)
            require(api.GetCursorPos() == end)
        finally:
            api.mouse_event(4, 0, 0)
        self.pump()

    def scroll(self, steps):
        self.guard(api.GetCursorPos())
        api.mouse_event(0x800, 0, 0, 120 * steps)
        self.pump()

    def shortcut(self, modifier, key):
        self.guard()
        require(
            all(
                not api.GetAsyncKeyState(k) & 32768
                for k in (modifier, key, 16, 17, 18, 91, 92)
            )
        )
        try:
            api.keybd_event(modifier, 0, 0, 0)
            self.guard()
            try:
                api.keybd_event(key, 0, 0, 0)
            finally:
                api.keybd_event(key, 0, 2, 0)
        finally:
            api.keybd_event(modifier, 0, 2, 0)
        self.pump()

    def place(self, x, y, w, h):
        self.guard()
        gui.SetWindowPos(self.h, 0, x, y, w, h, c.SWP_NOZORDER | c.SWP_NOACTIVATE)
        self.pump()

    def capture(self):
        self.guard()
        left, up, right, bottom = gui.GetClientRect(self.h)
        a, b = self.absolute(left, up)
        for x, y in [
            (1, 1),
            (right - 2, 1),
            (1, bottom - 2),
            (right - 2, bottom - 2),
            (right // 2, bottom // 2),
        ]:
            self.guard(self.absolute(x, y))
        ct.windll.dwmapi.DwmFlush()
        dc = gui.GetDC(self.h)
        target = bmp = None
        try:
            target = gui.CreateCompatibleDC(dc)
            bmp = gui.CreateCompatibleBitmap(dc, right, bottom)
            old = gui.SelectObject(target, bmp)
            try:
                require(ct.windll.user32.PrintWindow(ct.c_void_p(self.h), ct.c_void_p(target), 3))
            finally:
                gui.SelectObject(target, old)
            # Top-down 32-bit BI_RGB DIB. GDI is present on the base guest;
            # PythonWin's optional MFC runtime is not required.
            info = ct.create_string_buffer(struct.pack("<IiiHH6I",40,right,-bottom,1,32,0,0,0,0,0,0))
            pixels = ct.create_string_buffer(right*bottom*4)
            lines = ct.windll.gdi32.GetDIBits(ct.c_void_p(dc),ct.c_void_p(int(bmp)),
                                               0,bottom,pixels,info,0)
            require(lines == bottom)
            return Image.frombytes("RGB",(right,bottom),pixels.raw,"raw","BGRX")
        finally:
            if bmp:
                gui.DeleteObject(bmp)
            if target:
                gui.DeleteDC(target)
            gui.ReleaseDC(self.h,dc)


def choose_file(mode, path, log=None):
    """Open an owned Windows common dialog in a private subprocess."""
    from toolkit import windows, pid

    script = 'import win32gui as g,sys;fn=g.GetOpenFileNameW if sys.argv[1]=="askopenfilename" else g.GetSaveFileNameW; print(fn(InitialDir=sys.argv[2],Flags=0x02000000|0x80000|8|0x800)[0])'
    script = (
        "import site;site.addsitedir("
        + repr(os.path.join(os.path.dirname(__file__), "dependencies") if os.path.isdir(os.path.join(os.path.dirname(__file__), "dependencies")) else os.path.join(sys.prefix,"Lib","site-packages"))
        + ");"
        + script
    )
    p = subprocess.Popen(
        [sys._base_executable, "-c", script, mode, str(path.parent)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:

        def dialog():
            found = [
                h
                for h in windows()
                if pid(h) == p.pid
                and gui.GetClassName(h) == "#32770"
                and gui.IsWindowVisible(h)
            ]
            if len(found) > 1:
                raise TargetError("multiple dialogs")
            if p.poll() != None:
                raise TargetError(p.stderr.read())
            return found[0] if found else None

        try:
            h = wait(dialog, 3)
        except TargetError:
            raise
        except Exception:
            raise RuntimeError(
                [
                    (gui.GetClassName(h), gui.IsWindowVisible(h))
                    for h in windows()
                    if pid(h) == p.pid
                ]
            )

        if log is not None:
            log.update(launcher_pid=p.pid, dialog_pid=pid(h), dialog_hwnd=h)

        def edit():
            edits = [
                e
                for e in windows(h)
                if gui.GetClassName(e) == "Edit"
                and gui.IsWindowVisible(e)
                and gui.GetDlgCtrlID(e) in (1001, 1148)
            ]
            return edits[0] if len(edits) == 1 else None

        try:
            field = wait(edit, 2)
        except Exception:
            raise RuntimeError(
                [
                    (gui.GetClassName(e), gui.GetDlgCtrlID(e))
                    for e in windows(h)
                    if gui.GetClassName(e) == "Edit"
                ]
            )

        def guard(e):
            require(
                p.poll() == None
                and pid(e) == p.pid
                and gui.IsChild(h, e)
                and gui.IsWindowVisible(e)
            )

        guard(field)
        if log is not None:
            log.update(filename_id=gui.GetDlgCtrlID(field))
        buf = ct.create_unicode_buffer(str(path))
        gui.SendMessageTimeout(field, 12, 0, ct.addressof(buf), 2, 2000)
        button = gui.GetDlgItem(h, 1)
        guard(button)
        gui.PostMessage(button, 0xF5, 0, 0)
        out, err = p.communicate(timeout=6)
        if p.returncode:
            raise RuntimeError(err)
        if log is not None:
            log.setdefault("cleanup", []).append("dialog process exited")
        return out.strip()
    finally:
        if p.poll() == None:
            p.kill()
            p.wait(3)
