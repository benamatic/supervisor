"""Native controls for tool qualification where Windows inbox apps are absent."""
from pathlib import Path
import site
import sys

site.addsitedir(str(Path(__file__).parent / "dependencies"))
import win32gui as gui
import win32con as c
import win32api


def main(path):
    instance = win32api.GetModuleHandle(None)
    controls = {}

    def handler(hwnd, message, wparam, lparam):
        if message == c.WM_DESTROY:
            gui.PostQuitMessage(0)
            return 0
        if message == c.WM_COMMAND:
            key = wparam & 65535
            if key == 101:
                path.write_text(gui.GetWindowText(controls["editor"]), encoding="utf8")
            elif 130 <= key < 140:
                gui.SetWindowText(controls["display"], str(key-130))
            return 0
        return gui.DefWindowProc(hwnd, message, wparam, lparam)

    wc = gui.WNDCLASS()
    wc.hInstance = instance
    wc.lpfnWndProc = handler
    wc.lpszClassName = "SupervisorNativeFixture"
    wc.hbrBackground = c.COLOR_WINDOW + 1
    wc.hCursor = gui.LoadCursor(0, c.IDC_ARROW)
    gui.RegisterClass(wc)
    title = (path.name if path else "Digits") + " - Supervisor Tool Fixture"
    window = gui.CreateWindow(wc.lpszClassName, title, c.WS_OVERLAPPEDWINDOW, 50, 50, 600, 320,
                              0, 0, instance, None)

    def control(cls, label, key, x, y, width, height, style=0):
        return gui.CreateWindow(cls, label, c.WS_CHILD | c.WS_VISIBLE | style, x, y, width, height,
                                window, key, instance, None)

    if path:
        menu, file_menu = gui.CreateMenu(), gui.CreatePopupMenu()
        gui.AppendMenu(file_menu, c.MF_STRING, 101, "&Save")
        gui.AppendMenu(menu, c.MF_POPUP, file_menu, "&File")
        gui.SetMenu(window, menu)
        controls["editor"] = control("Edit", path.read_text(encoding="utf-8-sig"), 102, 5, 5, 540, 210,
                                     c.ES_MULTILINE | c.ES_WANTRETURN | c.WS_BORDER)
    else:
        controls["display"] = control("Static", "0", 150, 10, 10, 310, 36)
        for i in range(10):
            control("Button", str(i), 130+i, 10+50*i, 60, 45, 60)
    gui.ShowWindow(window, c.SW_SHOW)
    gui.UpdateWindow(window)
    gui.PumpMessages()


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
