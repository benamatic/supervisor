"""Restricted AT-SPI operations in the Linux guest's desktop session."""
import base64
import json
import os
import sys
import time

import pyatspi


def main(request):
    action = request["action"]
    deadline = time.monotonic() + 10
    apps = []
    while time.monotonic() < deadline:
        desktop = pyatspi.Registry.getDesktop(0)
        def owned(app):
            try:
                return app and os.getpgid(app.get_process_id()) == request["pid"]
            except (ProcessLookupError, PermissionError, TypeError):
                return False
        apps = [app for app in desktop if owned(app)]
        if apps:
            break
        time.sleep(0.2)
    if len(apps) != 1:
        raise ValueError("Application accessibility root unavailable")
    app = apps[0]
    op = action["operation"]
    if op in ("windows", "elements"):
        return {"passed": True, "output": "\n".join(str(w.name) for w in app)}
    if op == "screenshot":
        import gi
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk
        window = Gdk.get_default_root_window()
        pix = Gdk.pixbuf_get_from_window(window, 0, 0, window.get_width(), window.get_height())
        ok, data = pix.save_to_bufferv("png", [], [])
        if not ok:
            raise ValueError("Screenshot failed")
        return {"passed": True, "png_base64": base64.b64encode(data).decode()}
    found = []
    pending = [app]
    for _ in range(5000):
        if not pending:
            break
        node = pending.pop()
        attrs = dict(a.split(":", 1) for a in node.getAttributes() if ":" in a)
        if attrs.get("id") == action["selector"] or node.name == action["selector"]:
            found.append(node)
        pending.extend(child for child in node if child)
    if len(found) != 1:
        raise ValueError("Selector must identify exactly one element")
    node = found[0]
    if op in ("state", "assert"):
        actual = str(node.name)
        if op == "state":
            return {"passed": True, "output": actual}
        expected = action["expected"]
        return {"passed": {"equal": actual == expected, "contains": expected in actual,
                           "not_equal": actual != expected}[action["operator"]], "actual": actual}
    if op == "type":
        node.queryEditableText().setTextContents(action["text"])
    elif op == "click":
        node.queryAction().doAction(0)
    elif op == "scroll":
        node.queryComponent().scrollTo({"up": pyatspi.SCROLL_TOP_EDGE, "down": pyatspi.SCROLL_BOTTOM_EDGE,
            "left": pyatspi.SCROLL_LEFT_EDGE, "right": pyatspi.SCROLL_RIGHT_EDGE}[action["direction"]])
    else:
        raise ValueError("Unsupported operation")
    return {"passed": True}


if __name__ == "__main__":
    print(json.dumps(main(json.load(sys.stdin))))
