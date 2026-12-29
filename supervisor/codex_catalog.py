"""Read the current Codex CLI's visible models without creating a thread or turn."""
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time

_lock = threading.Lock()
_cache = (0, ())


def _rpc(process, identity, method, params):
    request = dict(method=method, params=params)
    if identity is not None:
        request["id"] = identity
    process.stdin.write(json.dumps(request) + "\n")
    process.stdin.flush()
    if identity is None:
        return
    for line in process.stdout:
        message = json.loads(line)
        if message.get("id") == identity and "method" not in message:
            if not isinstance(message.get("result"), dict):
                raise ValueError("Codex model discovery unavailable")
            return message["result"]
    raise ValueError("Codex closed the catalog connection")


def _models(process):
    _rpc(process, 1, "initialize", dict(clientInfo=dict(name="supervisor", version="1")))
    _rpc(process, None, "initialized", {})
    models = {}
    params = dict(limit=100, includeHidden=False)
    for identity in range(2, 12):
        result = _rpc(process, identity, "model/list", params)
        for row in result["data"]:
            model = row.get("model")
            if (not row.get("hidden") and isinstance(model, str) and model.lower() != "auto"
                    and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,160}", model)):
                models[model] = None
        if not result.get("nextCursor"):
            break
        params["cursor"] = result["nextCursor"]
    return tuple(models)


def _discover():
    exe = shutil.which("codex")
    if not exe:
        return ()
    with tempfile.TemporaryDirectory(prefix="supervisor-models-") as folder:
        with subprocess.Popen([exe, "app-server"], cwd=folder, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, encoding="utf-8",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            timer = threading.Timer(8, process.kill)
            timer.start()
            try:
                return _models(process)
            finally:
                timer.cancel()
                process.kill()


def visible_models():
    global _cache
    with _lock:
        if time.monotonic() >= _cache[0]:
            try:
                models = _discover()
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                models = ()
            _cache = (time.monotonic() + (1800 if models else 120), models)
        return list(_cache[1])
