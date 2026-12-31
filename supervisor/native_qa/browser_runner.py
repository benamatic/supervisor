"""Trusted browser container entry point. No arbitrary scripts or URLs."""
import base64
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import sys
from urllib.request import Request, urlopen
from http.client import HTTPConnection
from urllib.parse import urlsplit


def parallel_http(origin, context, requests, default_auth=None):
    # Independent requests share a start barrier, with no redirects or proxies.
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler
    from urllib.error import HTTPError
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    barrier = Barrier(len(requests), timeout=5)
    def cookie_snapshot(item):
        cookies = context.cookies([origin + item["path"]])
        pairs = [(cookie["name"], cookie["value"]) for cookie in cookies]
        if len(pairs) > 64 or any(any(ch in name + value for ch in "\r\n;") for name, value in pairs):
            raise ValueError("Invalid browser cookie snapshot")
        header = "; ".join(name + "=" + value for name, value in pairs)
        if len(header) > 8192:
            raise ValueError("Browser cookie snapshot exceeds limit")
        return header
    jobs = [(item, "" if item.get("basic_auth") else cookie_snapshot(item)) for item in requests]
    def fetch(job):
        item, cookie_header = job
        opener = build_opener(ProxyHandler({}), NoRedirect())
        body = item.get("json_body")
        headers = {"Content-Type": "application/json"}
        auth = item.get("basic_auth") or default_auth
        if auth:
            encoded = base64.b64encode((auth["username"] + ":" + auth["password"]).encode()).decode()
            headers["Authorization"] = "Basic " + encoded
        if cookie_header:
            headers["Cookie"] = cookie_header
        req = Request(origin + item["path"], data=body.encode() if body is not None else None,
                      method=item.get("method", "GET"), headers=headers)
        barrier.wait()
        try:
            response = opener.open(req, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            raw = response.read(16001)
            result = {"status": response.status}
            if "expected_body" in item:
                result.update(body=raw[:16000].decode("utf-8", errors="replace"), body_complete=len(raw) <= 16000)
            return result
    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        return {"passed": True, "responses": list(pool.map(fetch, jobs))}


def grid_points(page, target, columns, rows):
    """Require a nonoverlapping rectangle of visible, enabled cells."""
    if not 1 <= columns <= 16 or not 1 <= rows <= 16 or target.count() != columns * rows:
        raise ValueError("Grid dimensions do not match")
    boxes = []
    for cell in target.all():
        box = cell.bounding_box()
        if not box or not cell.is_visible() or not cell.is_enabled():
            raise ValueError("Missing or disabled grid cell")
        boxes.append(box)
    boxes.sort(key=lambda item: item["y"])
    points, bottom = [], 0
    for i in range(0, len(boxes), columns):
        line = sorted(boxes[i:i+columns], key=lambda item: item["x"])
        right = 0
        for box in line:
            x, y = box["x"], box["y"]
            if y < bottom or x < right or abs(y - line[0]["y"]) > 1:
                raise ValueError("Grid cells overlap or are misaligned")
            right = x + box["width"]
            points.append([x + box["width"]/2, y + box["height"]/2])
        bottom = max(box["y"] + box["height"] for box in line)
    return page.screenshot(scale="css", timeout=5000), points


def sample_line(browser, page, locate, action):
    """Measure every rendered CSS pixel along an axis-aligned segment."""
    import hashlib
    fields = action["selector"].split(":", 5)
    if len(fields) != 6 or action["operator"] != "equal" or not all(
            v.isascii() and v.isdecimal() and len(v) <= 2 for v in fields[1:5]):
        raise ValueError("Expected exact line sample with percentage endpoints")
    x,y,u,v = map(int,fields[1:5])
    if (x == u) == (y == v):
        raise ValueError("Expected a horizontal or vertical segment")
    target = locate(fields[5])
    bounds = target.bounding_box()
    if not bounds or not all(0 < bounds[k] <= 4096 for k in ("width","height")):
        raise ValueError("Line target must be visible and bounded")
    png = target.screenshot(scale="css",timeout=5000)
    decoder = browser.new_page()
    try:
        reading = decoder.evaluate("""async ([data,x,y,u,v]) => {
            const img = new Image();
            img.src = "data:image/png;base64," + data;
            await img.decode();
            const ctx = new OffscreenCanvas(img.width,img.height).getContext("2d");
            ctx.drawImage(img,0,0);
            const a=Math.floor(img.width*Math.min(x,u)/100), b=Math.floor(img.height*Math.min(y,v)/100);
            const w=Math.floor(img.width*Math.max(x,u)/100)-a+1;
            const h=Math.floor(img.height*Math.max(y,v)/100)-b+1;
            const pixels=ctx.getImageData(a,b,w,h).data;
            let color="#"+Array.from(pixels.slice(0,3),n=>n.toString(16).padStart(2,"0")).join("");
            for(let i=4;i<pixels.length;i+=4){
                if(pixels[i]!==pixels[0]||pixels[i+1]!==pixels[1]||pixels[i+2]!==pixels[2]){
                    color="mixed"; break;
                }
            }
            return [color,w*h];
        }""",[base64.b64encode(png).decode("ascii"),x,y,u,v])
    finally:
        decoder.close()
    actual,count = reading
    if count < 2 or not action["expected"].startswith("#"):
        raise ValueError("Expected a measurable line and uniform RGB color")
    return dict(passed=actual == action["expected"],actual=actual,actual_complete=True,
                visible=True,sample_count=count,screenshot_sha256=hashlib.sha256(png).hexdigest())


def sample_pixel(browser, page, locate, action, exported):
    """Read rendered CSS pixels in an isolated decoder outside candidate scripts."""
    import hashlib
    kind, x, y, selector = action["selector"].split(":", 3)
    if not all(v.isascii() and v.isdecimal() and 0 <= int(v) < 100 for v in (x, y)):
        raise ValueError("Pixel position must be a percentage from 0 to 99")
    if action["operator"] != "equal":
        raise ValueError("Pixel assertions require exact RGB equality")
    target = locate(selector) if kind != "png" else None
    if kind == "png":
        if selector != "export" or not exported:
            raise ValueError("No measured PNG export for this page")
        png, points = exported, [[int(x), int(y)]]
    elif kind == "grid":
        png, points = grid_points(page, target, int(x), int(y))
    else:
        bounds = target.bounding_box()
        if not bounds or not all(0 < bounds[k] <= 4096 for k in ("width", "height")):
            raise ValueError("Pixel target must be visible and bounded")
        png = target.screenshot(scale="css", timeout=5000)
        points = [[int(x), int(y)]]
    decoder = browser.new_page()
    try:
        colors = decoder.evaluate("""async ([data, points, percentage]) => {
            const image = new Image();
            image.src = "data:image/png;base64," + data;
            await image.decode();
            const ctx = new OffscreenCanvas(image.width,image.height).getContext("2d");
            ctx.drawImage(image,0,0);
            return points.map(([x,y])=>{
                if(percentage){ x*=image.width/100; y*=image.height/100; }
                if(x<0||y<0||x>=image.width||y>=image.height) throw Error("Pixel outside viewport");
                return Array.from(ctx.getImageData(Math.floor(x),Math.floor(y),1,1).data.slice(0,3));
            });
        }""", [base64.b64encode(png).decode("ascii"), points, kind != "grid"])
    finally:
        decoder.close()
    values = ["#" + bytes(rgb).hex() for rgb in colors]
    actual = values[0] if len(set(values)) == 1 else ",".join(values)
    return dict(passed=actual == action["expected"], actual=actual, actual_complete=True,
                visible=True, screenshot_sha256=hashlib.sha256(png).hexdigest())


def png_fixture(browser):
    # A fixed non-user file. The plan cannot specify bytes or read a host path.
    maker = browser.new_page()
    try:
        data = maker.evaluate("""() => {
            const canvas = document.createElement("canvas");
            canvas.width = canvas.height = 32;
            const ctx = canvas.getContext("2d");
            ctx.fillStyle = "#ff0000"; ctx.fillRect(0,0,16,32);
            ctx.fillStyle = "#0000ff"; ctx.fillRect(16,0,16,32);
            return canvas.toDataURL().split(",")[1];
        }""")
        return dict(name="sample.png", mimeType="image/png", buffer=base64.b64decode(data))
    finally:
        maker.close()


def capture_export(page, control):
    import struct
    with page.expect_download(timeout=5000) as event:
        control.click()
    download = event.value
    try:
        path = download.path()
        if path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("Export exceeds measurement limit")
        data = path.read_bytes()
        if (len(data) < 33 or not data.startswith(bytes.fromhex("89504e470d0a1a0a0000000d49484452"))
                or not all(0 < n <= 4096 for n in struct.unpack(">II", data[16:24]))):
            raise ValueError("Expected a bounded PNG export")
        return data
    finally:
        download.delete()


def pointer_gesture(page, locate, selector):
    drag = selector.startswith("stroke:")
    fields = selector.split(":", 5 if drag else 3)
    coordinates = fields[1:-1]
    if len(coordinates) != (4 if drag else 2) or not all(
            n.isascii() and n.isdecimal() and len(n) <= 2 for n in coordinates):
        raise ValueError("Expected integer percentage coordinates")
    target = locate(fields[-1])
    target.scroll_into_view_if_needed()
    box = target.bounding_box()
    disabled_click = selector.startswith("attempt:")
    if not box or not target.is_visible() or disabled_click == target.is_enabled():
        raise ValueError("Missing pointer target or unexpected enabled state")
    if disabled_click and (coordinates != ["50","50"] or not target.evaluate("""el => {
        const r = el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
    }""")):
        raise ValueError("Disabled control is obscured or not centered")
    points = [(box["x"] + box["width"] * int(x)/100, box["y"] + box["height"] * int(y)/100)
              for x,y in zip(coordinates[::2], coordinates[1::2])]
    if not all(0 <= x < page.viewport_size["width"] and 0 <= y < page.viewport_size["height"]
               for x,y in points):
        raise ValueError("Pointer gesture outside viewport")
    page.mouse.move(*points[0])
    page.mouse.down()
    try:
        if drag:
            page.mouse.move(*points[1], steps=32)
    finally:
        page.mouse.up()


def rendered_hints(page):
    """Bounded initial text locations. Exclude editable content and form values."""
    return page.locator("body *").evaluate_all(r"""els => {
        const hints = [];
        function path(el) {
            const original = el, parts = [];
            while (el && el.localName !== 'body' && parts.length < 7) {
                const tag = el.localName;
                if (!/^[a-z][a-z0-9-]*$/.test(tag)) return null;
                if (/^[a-zA-Z_][\w-]{0,79}$/.test(el.id) &&
                    document.querySelectorAll('#' + el.id).length === 1) {
                    parts.unshift('#' + el.id);
                    break;
                }
                let i = 1;
                for (let p = el.previousElementSibling; p; p = p.previousElementSibling)
                    if (p.localName === tag) i++;
                parts.unshift(tag + ':nth-of-type(' + i + ')');
                el = el.parentElement;
            }
            const selector = parts.join(' > ');
            if (!selector || selector.length > 150 ||
                document.querySelectorAll(selector).length !== 1 ||
                document.querySelector(selector) !== original) return null;
            return selector.includes(':') ? 'css=' + selector : selector;
        }
        for (const el of els.slice(0, 300)) {
            if (hints.length === 40) break;
            if (!(el instanceof HTMLElement) || el.isContentEditable ||
                el.closest('input,textarea,select,script,style,template,[hidden]') ||
                el.querySelector('textarea,select,[contenteditable]') ||
                (el.childElementCount && !el.matches('label,button,output')) ||
                !el.getClientRects().length || getComputedStyle(el).visibility !== 'visible') continue;
            const text = el.innerText;
            if (!text.trim() || text.length > 96) continue;
            const selector = path(el);
            if (selector) hints.push({selector, text});
        }
        return hints;
    }""")
def displayed_text(page):
    """Optional bounded DOM readings around a click. Never assume absence from a miss."""
    from playwright.sync_api import Error as BrowserError
    try:
        return {row["selector"]:row["text"] for row in rendered_hints(page)}
    except BrowserError:
        return {}


def choice_hints(page):
    """Discover full native choice names. Hints neither assert state nor issue input."""
    choices = page.locator('input[type="checkbox"],input[type="radio"]')
    rows = choices.evaluate_all("""els => els.slice(0,24).map(el => ({
        role:el.type, names:[el.getAttribute('aria-label'),
        Array.from(el.labels || [], n => n.innerText).join(' ')]
    }))""")
    hints = []
    for index, row in enumerate(rows):
        role = row["role"]
        if role not in ("checkbox", "radio"):
            continue
        for value in row["names"]:
            name = " ".join((value or "").split())
            if not name or len(name) > 120:
                continue
            target = page.get_by_role(role, name=name, exact=True)
            if target.count() != 1 or not target.is_visible():
                continue
            original = choices.nth(index).element_handle(timeout=400)
            if target.evaluate("(el, original) => el === original", original, timeout=400):
                hints.append("role:" + role + ":" + name)
                break
    return hints


def _enabled_buttons(page):
    """Read native buttons by unique accessible name, without focusing or clicking."""
    states = {}
    buttons = page.locator('button,input[type="button"],input[type="submit"],input[type="reset"]')
    for i in range(min(12, buttons.count())):
        handle = buttons.nth(i).element_handle(timeout=400)
        try:
            names = handle.evaluate("""el => [el.getAttribute("aria-label"),
                el.tagName === "BUTTON" ? el.innerText : el.value]""")
            for text in names:
                name = " ".join((text or "").split())
                if not name or len(name) > 120:
                    continue
                selector = "role:button:" + name
                target = resolve_live(page, selector)
                if target.count() != 1 or not handle.is_visible():
                    continue
                value = handle.is_enabled()
                if target.evaluate("(el, previous) => el === previous", handle, timeout=400):
                    states[selector] = value
                    break
        finally:
            handle.dispose()
    return states

def read_choices(page, result):
    """Supplement static navigation and clicks with live visible native states."""
    from playwright.sync_api import Error as BrowserError
    try:
        result["enabled_buttons"] = _enabled_buttons(page)
    except BrowserError:
        pass
    try:
        names = choice_hints(page)
        states = {}
        for name in names:
            target = resolve_live(page, name)
            if (target.count() == 1 and target.is_visible()
                    and target.evaluate("""el => el.tagName === 'INPUT' &&
                        ['checkbox','radio'].includes(el.type) && !el.indeterminate""", timeout=400)):
                states[name] = target.is_checked(timeout=400)
    except BrowserError:
        return
    result["checked_choices"] = states
    if "choice_hints" in result:
        result["choice_hints"] = names


def resolve_live(page, selector):
    """Requery an exact identity on the current document, even for a prior hint."""
    if selector.startswith("role:"):
        _, role, name = selector.split(":", 2)
        return page.get_by_role(role, name=name, exact=True)
    if selector.startswith("label:"):
        import re
        name = selector[6:]
        named = page.get_by_label(name, exact=True)
        # A CSS label pseudo-class and the accessible label shorthand share a prefix.
        if re.match(r"(?:(?:nth-(?:last-)?(?:child|of-type)|is|has|not|where)\("
                    r"|(?:first|last|only)-(?:child|of-type)(?![\w-]))", name, re.I):
            if named.count():
                raise ValueError("Ambiguous label selector. Use explicit css= or a unique role.")
            return page.locator(selector)
        return named
    if selector.startswith("testid:"):
        return page.get_by_test_id(selector[7:])
    return page.locator(selector)


def literal_present(page, text):
    if not text.strip():
        raise ValueError("Require nonempty literal")
    locator = page.get_by_text(text, exact=True)
    count = locator.count()
    if count > 1:
        raise ValueError("Ambiguous literal")
    if not count or not locator.is_visible():
        return False
    if locator.inner_text() != text:
        raise ValueError("Literal differs from rendered text")
    return True


def label_reading(page, action, locator):
    """Only repair a missing direct label text node, never an input or broad XPath."""
    import re
    match = re.fullmatch(r"xpath=//label\[text\(\)\[normalize-space\(\.\)='([^'\r\n]+)'\]\]", action["selector"])
    if (not match or action["operator"] != "equal" or action["expected"] != match[1]
            or locator.count() != 0):
        return locator, None
    nested = page.locator("label").get_by_text(match[1], exact=True)
    if nested.count() != 1 or not nested.is_visible() or nested.inner_text() != match[1]:
        raise ValueError("No unique visible exact nested label")
    return nested, dict(strategy="nested-label", original_count=0, text=match[1])


def disabled_before_click(target):
    """Preserve time for delayed enabling. No trial click, scroll or focus change."""
    if target.count() != 1 or not target.is_visible() or not target.is_disabled():
        return False
    from playwright.sync_api import expect
    try:
        expect(target).to_be_enabled(timeout=10000)
    except AssertionError:
        return target.count() == 1 and target.is_visible() and target.is_disabled()
    return False


def locator_diagnostic(target):
    """Describe a failed locator without dispatching input or reading form values."""
    if target is None:
        return {}
    try:
        count = target.count()
        matches = []
        for i in range(min(count, 4)):
            node = target.nth(i)
            info = node.evaluate("""el => ({
                tag:el.localName.slice(0,24), id:el.id.slice(0,48),
                name:(el.getAttribute("aria-label") || (el.localName==="button" ? el.innerText : "") || "")
                    .trim().slice(0,48)
            })""", timeout=500)
            info.update(visible=node.is_visible(), enabled=node.is_enabled(timeout=500))
            matches.append(info)
        return dict(count=count, matches=matches)
    except Exception:
        # Invalid selectors and disappearing targets cannot replace the original error.
        return dict(unresolved=True)


def keyboard_input(page, selector):
    """Send bounded keyboard events to the current isolated page, preserving real focus."""
    named = {"Tab","Shift+Tab","Enter","Escape","Space","Backspace","Delete",
             "ArrowLeft","ArrowRight","ArrowUp","ArrowDown","Home","End"}
    mode, key = selector.split(":",1)
    if mode == "key" and key in named:
        page.keyboard.press(key)
        return
    if (mode not in ("key","keys") or not 1 <= len(key) <= (1 if mode=="key" else 32)
            or not key.isascii() or not key.isprintable()):
        raise ValueError("Use one supported page key or up to 32 printable ASCII characters")
    for char in key:
        if char == "+":
            page.keyboard.press("Shift+Equal")
        elif char == "*":
            page.keyboard.press("Shift+Digit8")
        else:
            page.keyboard.type(char)


CONTROL_READINGS = ("visible:", "value:", "enabled:", "exposed:", "focused:", "checked:")


def state_reading(selector, locate, offline):
    # Failure diagnostics use the same extended selector as the measured assertion.
    # Never send an observer instruction to the CSS parser or repeat an input.
    if offline and selector.startswith(CONTROL_READINGS):
        return dict(passed=True, output=control_reading(selector, locate)[1])
    if offline and selector.startswith(("line:", "pixel:", "grid:", "png:", "size:", "stroke:", "point:",
                                        "attempt:", "fixture:", "invalid:", "download:", "key:", "keys:")):
        return dict(passed=False, output="No DOM text for this observer operation")
    target = locate(selector)
    if offline:
        node = target.element_handle()
        output = node.inner_text()
        if target.count() != 1 or not target.evaluate("(el, previous) => el === previous", node):
            raise ValueError("Browser state target changed")
        return dict(passed=True, output=output[:16000], output_complete=len(output) <= 16000,
                    visible=node.is_visible())
    return {"passed": True, "output": target.inner_text()[:16000]}


def control_reading(instruction, locate):
    mode, selector = instruction.split(":",1)
    target = locate(selector)
    if mode == "visible":
        if target.count() != 1:
            raise ValueError("Expected one attached element for visibility")
        return target, "true" if target.is_visible() else "false"
    target.wait_for(state="visible", timeout=3000)
    if mode == "checked":
        if not target.evaluate("""el => el.tagName === 'INPUT' &&
                ['checkbox', 'radio'].includes(el.type) && !el.indeterminate"""):
            raise ValueError("Expected a visible native checkbox or radio with a definite state")
        return target, "true" if target.is_checked() else "false"
    if mode == "focused":
        return target, "true" if target.evaluate("el => el.matches(':focus')") else "false"
    if mode == "value":
        if not target.evaluate("""el => el.tagName === 'INPUT' &&
                (['number','range','color'].includes(el.type) || (el.readOnly && el.type==='text'))"""):
            raise ValueError("Expected a visible numeric, range, color or read-only text input")
        actual = target.input_value()
        if len(actual) > 100:
            raise ValueError("Control value too long")
        return target, actual
    value = target.is_enabled() if mode == "enabled" else center_exposed(target)
    return target, "true" if value else "false"


def control_state(action, locate):
    target, actual = control_reading(action["selector"], locate)
    if action["operator"] != "equal" or (not action["selector"].startswith("value:")
                                          and action["expected"] not in ("true","false")):
        raise ValueError("Expected exact control state")
    visible = not action["selector"].startswith("visible:") or actual == "true"
    result = dict(passed=actual == action["expected"],actual=actual,actual_complete=True,
                  visible=visible,enabled=target.is_enabled(),center_exposed=visible and center_exposed(target))
    if action["selector"].startswith("focused:"):
        result["active_element"] = target.evaluate("""el => {
            const active = el.ownerDocument.activeElement;
            return active ? {tag:active.localName.slice(0,24),id:active.id.slice(0,80)} : null;
        }""")
    return result


def text_geometry(locator, viewport):
    """Passive measurements only. A click trial changes the next Tab destination."""
    return dict(bounds=locator.bounding_box(), center_exposed=center_exposed(locator),
                viewport=viewport, font=locator.evaluate("(el) => getComputedStyle(el).fontSize")[:20])


def document_capture(page, reading, seen):
    """Supplement vertically clipped text with bounded pixels, without scrolling or focus."""
    box, view = reading["bounds"], reading["viewport"]
    if (not box or len(seen) >= 6 or not reading["passed"] or not reading["actual"]
            or 0 <= box["y"] and box["y"] + box["height"] <= view["height"]):
        return
    # Clip in document coordinates. Never request an unbounded full-page image.
    y = int(page.evaluate("window.scrollY") + box["y"])
    if not 0 <= y <= 100000:
        return
    clip = dict(x=0, y=max(0, y-160), width=view["width"], height=view["height"])
    data = page.screenshot(full_page=True, clip=clip, scale="css", timeout=3000)
    import hashlib, struct
    digest = hashlib.sha256(data).digest()
    if digest not in seen:
        # Chromium trims the capture at the edge of the rendered document.
        clip["width"], clip["height"] = struct.unpack(">II", data[16:24])
        seen.add(digest)
        reading.update(document_clip=clip, png_base64=base64.b64encode(data).decode())
def center_exposed(locator):
    return locator.evaluate("""el => {
        const b = el.getBoundingClientRect();
        const hit = document.elementFromPoint(b.x+b.width/2, b.y+b.height/2);
        return !!hit && el.contains(hit);
    }""")


def image_dimensions(action, locate, exported):
    import struct
    selector = action["selector"][5:]
    if selector == "export":
        if not exported:
            raise ValueError("No captured PNG")
        width, height = struct.unpack(">II", exported[16:24])
    else:
        width, height = locate(selector).evaluate("""el => {
            if (el.tagName !== "CANVAS") throw Error("Expected a canvas");
            return [el.width,el.height];
        }""")
    actual = f"{width}x{height}"
    if action["operator"] != "equal":
        raise ValueError("Image size requires exact equality")
    return dict(passed=action["expected"] == actual, actual=actual, actual_complete=True)


def serve(offline=None, standalone=False):
    from playwright.sync_api import sync_playwright
    import uuid
    origin = os.environ["SQA_ORIGIN"].rstrip("/")
    # Only archived resources beneath a fresh synthetic root are addressable.
    direct_root = "file:///supervisor-" + uuid.uuid4().hex + "/" if standalone and offline else None
    direct_url = direct_root + "index.html" if direct_root else None

    def local_request(url):
        return url.startswith(direct_root or origin + "/")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=os.environ.get("SQA_BROWSER_EXECUTABLE"),
                                     chromium_sandbox=os.environ.get("SQA_SANDBOX") == "1")
        def new_context(auth=None):
            options = {"service_workers": "block"}
            if auth:
                options["http_credentials"] = {**auth, "origin": origin}
            context = browser.new_context(**options)
            def observe_request(request):
                if local_request(request.url):
                    network["local"] += 1
                elif not request.url.startswith(("data:", "blob:", "about:")):
                    network["external"] += 1
                else:
                    return
                if len(request_events) < 128:
                    request_events.append({"sequence": len(request_events) + 1, "type": request.resource_type,
                                           "asset": (urlsplit(request.url).path[:180] or "/")
                                           if local_request(request.url) else None,
                                           "scope": "local" if local_request(request.url) else "external"})
            context.on("request", observe_request)
            def route_request(route):
                if not local_request(route.request.url):
                    route.abort()
                elif direct_url:
                    offline(route, direct=direct_root)
                elif offline:
                    offline(route)
                else:
                    route.continue_()
            context.route("**/*", route_request)
            if offline:
                context.set_offline(True)
            page = context.new_page()
            page.set_default_timeout(10000)
            page.on("console", lambda message: console.append(message.text[:1000]))
            page.on("pageerror", lambda error: console.append(str(error)[:1000]))
            return context, page

        network = {"local": 0, "external": 0}
        request_events = []
        console = deque(maxlen=20)
        context, page = new_context()
        active_auth = exported = None

        last_target = withheld = None

        def locate(selector):
            nonlocal last_target
            last_target = resolve_live(page, selector)
            return last_target

        def click(a):
            nonlocal exported, withheld
            selector = a["selector"]
            if offline and selector.startswith(("key:", "keys:")):
                keyboard_input(page, selector)
            elif offline and selector.startswith("fixture:"):
                locate(selector[8:]).set_input_files(png_fixture(browser))
            elif offline and selector.startswith("invalid:"):
                locate(selector[8:]).set_input_files(dict(name="invalid.png", mimeType="image/png",
                                                           buffer=b"Invalid image fixture"))
            elif offline and selector.startswith(("point:", "stroke:", "attempt:")):
                pointer_gesture(page, locate, selector)
            elif offline and selector.startswith("download:"):
                exported = capture_export(page, locate(selector[9:]))
            else:
                target = locate(selector)
                if offline and disabled_before_click(target):
                    withheld = selector
                    raise ValueError("Ordinary click withheld before dispatch on disabled control")
                target.click()

        def navigate(path):
            if direct_url and path not in ("/", "/index.html"):
                raise ValueError("Standalone page requires its root entry")
            response = page.goto(direct_url or origin + path)
            result = {"passed": response is not None and response.status < 400}
            if offline:
                result["archive_scan"] = globals().get("archive_scan")
                if result["passed"]:
                    from playwright.sync_api import Error as BrowserError
                    result["choice_hints"] = []
                    read_choices(page, result)
                    try:
                        result["rendered_hints"] = rendered_hints(page)
                    except BrowserError:
                        result["rendered_hints"] = []
            return result

        document_frames = set()
        def assertion(a):
            nonlocal last_target
            from playwright.sync_api import TimeoutError as BrowserTimeout
            if offline and a["selector"].startswith("present:"):
                if a["operator"] != "equal" or a["expected"] not in ("true", "false"):
                    raise ValueError("Use exact visible text presence")
                actual = "true" if literal_present(page, a["selector"][8:]) else "false"
                return dict(actual=actual, passed=actual == a["expected"], actual_complete=True)
            if offline and a["selector"].startswith(CONTROL_READINGS):
                return control_state(a, locate)
            if offline and a["selector"].startswith("size:"):
                return image_dimensions(a, locate, exported)
            if offline and a["selector"].startswith("line:"):
                return sample_line(browser,page,locate,a)
            if offline and a["selector"].startswith(("pixel:", "grid:", "png:")):
                return sample_pixel(browser, page, locate, a, exported)
            locator = locate(a["selector"])
            resolution = None
            if offline:
                locator, resolution = label_reading(page, a, locator)
                last_target = locator
            handle = locator.element_handle(timeout=10000)
            try:
                page.wait_for_function("""([el, op, expected]) => {
                    const text = el.innerText;
                    return op === 'equal' ? text === expected :
                        op === 'contains' ? text.includes(expected) : text !== expected;
                }""", arg=[handle, a["operator"], a["expected"]], timeout=10000)
            except BrowserTimeout:
                pass
            actual = locator.inner_text()
            expected = a["expected"]
            passed = {"equal": actual == expected, "contains": expected in actual,
                      "not_equal": actual != expected}[a["operator"]]
            result = {"passed": passed, "actual": actual[:16000], "actual_complete": len(actual) <= 16000,
                      "visible": locator.is_visible(), "enabled": locator.is_enabled()}
            if resolution:
                if (not result["visible"] or locator.count() != 1
                        or not locator.evaluate("(el, previous) => el === previous", handle)
                        or resolve_live(page, a["selector"]).count()):
                    raise ValueError("Nested label identity changed during observation")
                result["resolution"] = resolution
            if os.environ.get("SQA_READY_FILE") and result["visible"]:
                result.update(text_geometry(locator, page.viewport_size))
                if offline:
                    document_capture(page, result, document_frames)
            return result

        def perform(a):
            nonlocal context, page, active_auth, exported, last_target, withheld
            last_target = withheld = None
            op = a["operation"]
            if op == "authenticate":
                context.close()
                active_auth = {key: a[key] for key in ("username", "password")}
                context, page = new_context(active_auth)
                return {"passed": True}
            if op in ("http", "http_assert") and (a.get("basic_auth") or active_auth):
                result = parallel_http(origin, context, [a], active_auth)["responses"][0]
                if op == "http":
                    return {"passed": 200 <= result["status"] < 300, **result}
                return {"passed": True, **result}
            if op == "navigate":
                exported = None
                return navigate(a["path"])
            def request():
                return context.request.fetch(origin + a["path"], method=a.get("method", "GET"),
                    data=a.get("json_body"), headers={"Content-Type": "application/json"},
                    max_redirects=0, timeout=10000)
            if op == "http_parallel_assert":
                return parallel_http(origin, context, a["requests"], active_auth)
            if op == "http":
                response = request()
                return {"passed": response.ok, "status": response.status,
                        "output": response.text()[:16000]}
            if op == "http_assert":
                response = request()
                result = {"passed": True, "status": response.status}
                if "expected_body" in a:
                    body = response.text()
                    result.update(body=body[:16000], body_complete=len(body) <= 16000)
                return result
            if op == "click":
                if offline and a["selector"].startswith("viewport:"):
                    width = a["selector"][9:]
                    if not width.isascii() or not width.isdecimal() or not 320 <= int(width) <= 1920:
                        raise ValueError("Invalid browser viewport width")
                    page.set_viewport_size(dict(page.viewport_size, width=int(width)))
                    return {"passed": page.viewport_size["width"] == int(width),
                            "viewport_width": int(width)}
                before = displayed_text(page) if offline else {}
                click(a)
                if offline:
                    result = {"passed": True}
                    read_choices(page, result)
                    after = displayed_text(page)
                    result["displayed_text"] = [dict(selector=k, before=before.get(k), after=v)
                        for k,v in after.items() if before.get(k) != v][:12]
                    return result
            elif op == "type":
                locate(a["selector"]).fill(a["text"])
            elif op == "state":
                return state_reading(a["selector"], locate, offline)
            elif op == "screenshot":
                return {"passed": True, "png_base64": base64.b64encode(page.screenshot()).decode()}
            elif op == "logs":
                return {"passed": True, "output": "\n".join(console)[:16000]}
            elif op == "assert":
                return assertion(a)
            else:
                raise ValueError("Unsupported browser action")
            return {"passed": True}

        class Handler(BaseHTTPRequestHandler):
            def authorized(self):
                token = os.environ.get("SQA_TOKEN")
                return not token or self.headers.get("X-SQA-Token") == token

            def do_GET(self):
                if not self.authorized():
                    self.send_error(403)
                    return
                if self.path != "/ready":
                    self.send_error(404)
                    return
                address = urlsplit(origin)
                connection = HTTPConnection(address.hostname, address.port, timeout=2)
                try:
                    connection.request("GET", "/")
                    status = connection.getresponse().status
                    if status >= 400 and status != 401:
                        self.send_error(503)
                        return
                except OSError:
                    self.send_error(503)
                    return
                finally:
                    connection.close()
                self.send_response(200)
                self.end_headers()

            def do_POST(self):
                try:
                    if not self.authorized():
                        self.send_error(403)
                        return
                    length = int(self.headers.get("Content-Length", 0))
                    nonlocal context, page, active_auth, exported
                    if self.path == "/shutdown" and os.environ.get("SQA_TOKEN"):
                        import threading
                        threading.Thread(target=server.shutdown, daemon=True).start()
                        result = {"passed": True}
                    elif self.path == "/reset":
                        context.close()
                        console.clear()
                        document_frames.clear()
                        exported = None
                        network.update(local=0, external=0)
                        request_events.clear()
                        context, page = new_context()
                        active_auth = None
                        result = {"passed": True}
                    elif self.path == "/capture":
                        result = {"url": page.url[:1000], "console": list(console),
                                  "text": page.locator("body").inner_text(timeout=1500)[:8000]}
                        if offline and last_target is not None:
                            result["locator"] = locator_diagnostic(last_target)
                            if withheld is not None:
                                result["withheld_disabled_click"] = withheld
                    elif self.path != "/action" or not 0 < length <= 16384:
                        raise ValueError("Invalid request")
                    else:
                        result = perform(json.loads(self.rfile.read(length)))
                        if os.environ.get("SQA_READY_FILE"):
                            if result.get("passed") and page.url != "about:blank":
                                # Read live page dimensions after layout. Never infer fit from a requested width.
                                if page.viewport_size is not None:
                                    result["viewport"] = page.viewport_size
                                result["layout"] = page.evaluate("""() => ({
                                    client: document.documentElement.clientWidth,
                                    scroll: (document.scrollingElement || document.documentElement).scrollWidth
                                })""")
                            result["request_counts"] = dict(network)
                            result["request_events"] = list(request_events)
                            result["offline_assets"] = bool(offline)
                            result["direct_entry"] = bool(direct_url and page.url == direct_url)
                            result["routing"] = "same-origin only, other routes aborted, service workers blocked"
                except Exception as exc:
                    result = {"passed": False, "error": str(exc)[:1000]}
                body = json.dumps(result).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", runner_port()), Handler)
        ready = os.environ.get("SQA_READY_FILE")
        if ready:
            from pathlib import Path
            path = Path(ready)
            temporary = path.with_suffix(".tmp")
            import time
            temporary.write_text(json.dumps({"port": server.server_port,
                "deployment_seconds": round(time.monotonic() - float(os.environ["SQA_DEPLOY_STARTED"]), 3)}), encoding="utf-8")
            temporary.replace(path)
        try:
            server.serve_forever()
        finally:
            server.server_close()
            context.close()
            browser.close()


def runner_port():
    return int(os.environ.get("SQA_RUNNER_PORT", "8766"))


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        serve(globals().get("offline_asset"), globals().get("standalone", False))
    elif sys.argv[1] == "ping":
        with urlopen("http://127.0.0.1:" + str(runner_port()) + "/ready", timeout=4):
            pass
    elif sys.argv[1] in ("action", "reset", "capture"):
        request = Request("http://127.0.0.1:" + str(runner_port()) + "/" + sys.argv[1],
                          data=b"{}" if sys.argv[1] != "action" else sys.stdin.buffer.read(16385),
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=25) as response:
            sys.stdout.buffer.write(response.read(8 * 1024 * 1024))
