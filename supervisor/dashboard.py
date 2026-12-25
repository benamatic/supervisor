"""Compatibility launcher for the canonical project service."""
import json
from pathlib import Path
import sys
import time
import webbrowser


def serve(profile, port=8765):
    import local_service as service
    config = service.read(profile, {})
    if not config.get("source_root"):
        raise ValueError("Profile has no source root")
    source = str((Path(profile).resolve().parent / config["source_root"]).resolve(strict=True))
    service.bind_profile(source, profile)
    root = service.control(source)
    endpoint = root / "local-endpoint.json"
    try:
        service.request(source, "ping", {})
    except (OSError, ValueError, Exception) as exc:
        # A stale endpoint is harmless; the service checks for an existing listener.
        service.detached([sys.executable, "-B", str(service.ENTRY), "serve", "--workspace", source, "--no-operator-link"],
                         root / "local-service.log")
    for _ in range(100):
        try:
            url = service.request(source, "operator-link", {})["url"]
            print("Supervisor dashboard:", url, flush=True)
            webbrowser.open(url)
            return
        except (OSError, ValueError, KeyError):
            time.sleep(.1)
        except __import__("http.client", fromlist=["HTTPException"]).HTTPException:
            time.sleep(.1)
    raise ValueError("Service did not start; inspect " + str(root / "local-service.log"))
