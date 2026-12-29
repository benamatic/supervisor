"""Scoped Windows controls, waits, assertions and disposable browser sessions."""

import ctypes as ct
import time, subprocess, shutil
from pathlib import Path
from contextlib import contextmanager
import win32gui as gui, win32process, psutil

from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent
STOP = BASE / "STOP"


class Cancelled(Exception):
    pass


class TargetError(Exception):
    pass


class Mismatch(AssertionError):
    pass


class Deadline(TimeoutError):
    pass


def check_stop():
    if STOP.exists():
        raise Cancelled("STOP requested")


def wait(fn, seconds=6, cancel=True):
    end = time.monotonic() + seconds
    while True:
        if cancel:
            check_stop()
        result = fn()
        if result:
            return result
        if time.monotonic() >= end:
            raise Deadline(fn.__name__)
        time.sleep(0.04)


def pause(seconds):
    until = time.monotonic() + seconds
    wait(lambda: time.monotonic() >= until)


def verify(log, name, expected, actual):
    ok = expected == actual
    log.setdefault("checks", []).append(
        dict(name=name, expected=expected, actual=actual, passed=ok)
    )
    if not ok:
        raise Mismatch(name)


def unique(log, selector, matches):
    log.setdefault("matches", []).append([selector, len(matches)])
    if len(matches) > 1:
        raise TargetError("ambiguous " + selector)
    return matches[0] if matches else None


def pid(h):
    return win32process.GetWindowThreadProcessId(h)[1]


def windows(parent=None):
    found = []
    if parent:
        gui.EnumChildWindows(parent, lambda h, _: found.append(h), None)
    else:
        gui.EnumWindows(lambda h, _: found.append(h), None)
    return found


def version(path):
    import win32api

    info = win32api.GetFileVersionInfo(str(path), chr(92))
    return ".".join(
        str(n)
        for k in ("FileVersionMS", "FileVersionLS")
        for n in (info[k] >> 16, info[k] & 65535)
    )


class Window:
    def __init__(self, log, h, process):
        self.h, self.process, self.log = h, process, log
        self.frame = psutil.Process(pid(h))
        log.setdefault("windows", []).append(
            dict(hwnd=h, pid=process.pid, title=gui.GetWindowText(h))
        )
        log["version"] = version(process.exe())

    def guard(self):
        if not (
            self.process.is_running()
            and self.frame.is_running()
            and gui.IsWindow(self.h)
            and pid(self.h) == self.frame.pid
            and (
                self.frame == self.process
                or any(pid(c) == self.process.pid for c in windows(self.h))
            )
        ):
            raise TargetError("stale window")

    def element(self, aid):
        # Use the Windows automation COM interface directly. Minimal Windows
        # images may not have MFC, which pywinauto imports even for UIA.
        from comtypes.client import GetModule, CreateObject
        module = GetModule("UIAutomationCore.dll")
        client = CreateObject(module.CUIAutomation, interface=module.IUIAutomation)
        condition = client.CreatePropertyCondition(30011, aid)
        def resolve():
            self.guard()
            root = client.ElementFromHandle(self.h)
            matches = root.FindAll(4,condition)
            items = []
            for index in range(matches.Length):
                item = matches.GetElement(index)
                if item.CurrentProcessId == self.process.pid and not item.CurrentIsOffscreen:
                    items.append(item)
            return unique(self.log, aid, items)

        return wait(resolve)

    def invoke(self, aid):
        self.log["stage"] = "target resolution"
        item = self.element(aid)
        self.log["stage"] = "input delivery"
        check_stop()
        self.guard()
        from comtypes.client import GetModule
        method = GetModule("UIAutomationCore.dll").IUIAutomationInvokePattern
        item.GetCurrentPattern(10000).QueryInterface(method).Invoke()

    def button(self, control_id):
        self.guard()
        return unique(self.log, str(control_id), [
            c for c in windows(self.h)
            if pid(c) == self.process.pid and gui.GetClassName(c) == "Button"
            and gui.GetDlgCtrlID(c) == control_id and gui.IsWindowVisible(c)
            and gui.IsWindowEnabled(c)
        ])

    def child(self, cls):
        self.guard()
        return unique(
            self.log,
            cls,
            [
                c
                for c in windows(self.h)
                if gui.GetClassName(c) == cls
                and pid(c) == self.process.pid
                and gui.IsWindowVisible(c)
            ],
        )

    def message(self, target, msg, w=0, l=0):
        check_stop()
        self.guard()
        if target != self.h and not (
            gui.IsChild(self.h, target) and pid(target) == self.process.pid
        ):
            raise TargetError("wrong child")
        return gui.SendMessageTimeout(target, msg, w, l, 2, 2000)

    def save_command(self, label):
        import win32con

        menu = gui.GetSubMenu(gui.GetMenu(self.h), 0)

        def caption(i):
            s = ct.create_unicode_buffer(128)
            ct.windll.user32.GetMenuStringW(ct.c_void_p(menu), i, s, 128, 1024)
            return s.value.replace("&", "").split("\t")[0]

        index = unique(
            self.log,
            label,
            [i for i in range(gui.GetMenuItemCount(menu)) if caption(i) == label],
        )
        if index is None:
            raise TargetError(label)
        cmd = ct.windll.user32.GetMenuItemID(ct.c_void_p(menu), index)
        self.message(self.h, win32con.WM_COMMAND, cmd)

    def close(self):
        self.guard()
        gui.PostMessage(self.h, 16, 0, 0)
        wait(lambda: not gui.IsWindow(self.h), 4, False)
        self.log.setdefault("cleanup", []).append(f"closed {self.h}")


@contextmanager
def native(log, args, cls, packaged=None):
    check_stop()
    log["stage"] = "environment startup"
    old = set(windows())

    def candidates():
        return [p for p in psutil.process_iter(["name"]) if p.info["name"] == packaged]

    if packaged and candidates():
        raise TargetError("existing app process, refusing reuse")
    proc = subprocess.Popen(args)
    win = None
    try:

        def locate():
            if packaged:
                p = unique(log, packaged, candidates())
                if not p:
                    return
            else:
                if proc.poll() is not None:
                    raise TargetError("launch redirected")
                p = psutil.Process(proc.pid)
            hs = [
                h
                for h in windows()
                if h not in old
                and gui.IsWindowVisible(h)
                and gui.GetClassName(h) in (cls if isinstance(cls,tuple) else (cls,))
                and (
                    pid(h) == p.pid
                    or (packaged and any(pid(c) == p.pid for c in windows(h)))
                )
            ]
            h = unique(log, cls, hs)
            if h:
                return Window(log, h, p)

        win = wait(locate, cancel=False)
        check_stop()
        yield win
    finally:
        try:
            if win and gui.IsWindow(win.h):
                win.close()
        finally:
            if packaged and win:
                wait(lambda: not win.process.is_running(), 6, False)
                log["cleanup"].append("packaged process exited")
            if not packaged:
                try:
                    proc.wait(1)
                except subprocess.TimeoutExpired:
                    if not win:
                        raise TargetError("unbound process did not exit")
                    proc.kill()
                    proc.wait(3)
                    log.setdefault("cleanup", []).append("terminated private editor")
                    raise TargetError("private editor required forced cleanup")


class Editor:
    def __init__(self, win, cls):
        self.win, self.cls = win, cls
        self.h = wait(lambda: win.child(cls))

    def send(self, msg, w=0, l=0):
        if self.win.child(self.cls) != self.h:
            raise TargetError("stale editor")
        return self.win.message(self.h, msg, w, l)

    def enter(self, lines):
        for i, line in enumerate(lines):
            if i:
                self.send(0x102, 13)  # WM_CHAR Return
            buf = ct.create_unicode_buffer(line)
            self.send(0xC2, 1, ct.addressof(buf))  # EM_REPLACESEL

    def read(self):
        buf = ct.create_unicode_buffer(65536)
        self.send(13, len(buf), ct.addressof(buf))
        return buf.value


@contextmanager
def browser(log, folder):
    check_stop()
    profile = folder / "profile"
    profile.mkdir(exist_ok=False)
    log.setdefault("cleanup", [])
    log["profile"] = str(profile)
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(
                str(profile),
                channel="msedge",
                headless=False,
                timeout=15000,
                args=[
                    "--no-first-run",
                    "--disable-sync",
                    "--disable-background-networking",
                    "--no-default-browser-check",
                ],
            )
            try:
                log["version"] = ctx.browser.version
                ctx.set_default_timeout(5000)
                page = ctx.pages[0]
                page.route(
                    "**/*",
                    lambda route: (
                        route.continue_()
                        if route.request.url.startswith(log["origin"] + "/")
                        else route.abort()
                    ),
                )
                yield page
            finally:
                ctx.close()
                log["cleanup"].append("context closed")
    finally:

        def removed():
            if profile.exists():
                try:
                    shutil.rmtree(profile)
                except OSError:
                    return False
            return not profile.exists()

        wait(removed, 5, False)
        log["cleanup"].append("profile removed")


def legacy_edge(log):
    return int(log["version"].split(".")[0])<105


def control(log, page, role, name):
    check_stop()
    if page.is_closed() or not page.url.startswith(log["origin"] + "/"):
        raise TargetError("unexpected page")
    # Older Edge lacks Element.checkVisibility used by current ARIA queries.
    if legacy_edge(log):
        tag={"textbox":"input","combobox":"select","button":"button"}[role]
        selector=page.locator(tag)
        candidates=selector.evaluate_all("""(els, name) => els.map((e,i) =>
            (e.tagName==='BUTTON' ? e.innerText : e.labels && e.labels.length===1 ?
             e.labels[0].firstChild.textContent : '').trim()===name ? i : -1).filter(i=>i>=0)""",name)
        index=unique(log,name,candidates)
        if index is None:
            raise TargetError(name)
        selected=page.query_selector_all(tag)[index]
        if not selected.evaluate("""e => {
            const r=e.getBoundingClientRect(), style=getComputedStyle(e);
            return !e.disabled && !e.readOnly && r.width>0 && r.height>0 &&
                style.visibility==='visible' && e.contains(document.elementFromPoint(
                    r.x+r.width/2, r.y+r.height/2));
        }"""):
            raise TargetError("Unavailable legacy control")
        return LegacyControl(page,selected)
    loc = page.get_by_role(role, name=name, exact=True)
    if unique(log, name, loc.all()) is None:
        raise TargetError(name)
    return loc

class LegacyControl:
    """Use Playwright keyboard and mouse input for a visible owned Edge 86 element."""
    def __init__(self,page,element):
        self.page=page
        self.element=element

    def click(self):
        box=self.element.bounding_box()
        self.page.mouse.click(box["x"]+box["width"]/2,box["y"]+box["height"]/2)

    def focus(self):
        self.element.focus()
        if not self.element.evaluate("e => document.activeElement===e"):
            raise TargetError("Focus moved")

    def fill(self,text):
        self.focus()
        self.page.keyboard.press("Control+a")
        self.page.keyboard.insert_text(text)

    def select_option(self,label):
        self.focus()
        choices=self.element.evaluate("e => Array.from(e.options,o=>o.label)")
        if choices.count(label)!=1:
            raise TargetError(label)
        self.page.keyboard.press("Home")
        for _ in range(choices.index(label)):
            self.page.keyboard.press("ArrowDown")
