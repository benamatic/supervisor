"""Run the mutually authenticated companion on a dedicated testing node."""
import argparse
import json
from pathlib import Path
import sys
import os
import socket
import subprocess
import time
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "supervisor"))
from native_qa.node_server import serve

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--stop-file", type=Path, help="Managed node shutdown marker")
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    process = None
    try:
        if config["platform"] in ("android", "ios"):
            appium = Path(config["appium_dir"]).resolve()
            node = Path(config["node"]).resolve()
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 4723))
            env = dict(os.environ)
            env.pop("APPIUM_HOME", None)
            env["PATH"] = str(node.parent) + os.pathsep + env.get("PATH", "")
            if config.get("sdk"):
                env["ANDROID_HOME"] = config["sdk"]
                env["ANDROID_SDK_ROOT"] = config["sdk"]
                env["JAVA_HOME"] = config["java_home"]
                env["PATH"] = str(Path(config["java_home"]) / "bin") + os.pathsep + env["PATH"]
            process = subprocess.Popen([str(node), str(appium / "node_modules/appium/index.js"),
                                        "--address", "127.0.0.1", "--port", "4723"], cwd=appium, env=env)
            for _ in range(60):
                if process.poll() is not None:
                    raise RuntimeError("Appium exited during startup")
                try:
                    with urlopen("http://127.0.0.1:4723/status", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(1)
            else:
                raise RuntimeError("Appium startup timed out")
        serve(config, args.stop_file)
    finally:
        if process:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
        if args.stop_file:
            args.stop_file.with_suffix(".stopped").touch()
