"""Managed native node enrollment and known-good Android fixture preparation."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import zipfile

from . import contracts as c
from .setup import HERE, host, run

ROOT = HERE.parents[1]


def validate_app(platform, app):
    fields = {"windows": {"extension", "executable", "install_args"},
              "linux": {"extension", "executable"}, "android": {"bundle", "activity"},
              "ios": {"bundle"}}[platform]
    if not isinstance(app, dict) or set(app) != fields:
        raise ValueError("Invalid native application metadata")
    if any(not isinstance(v, str) or not v or len(v) > 200
           for k, v in app.items() if k != "install_args"):
        raise ValueError("Invalid native application metadata")
    if platform in ("windows", "linux"):
        from .build import relative
        relative(app["executable"])
        if app["extension"] not in (("exe", "msi") if platform == "windows" else ("AppImage",)):
            raise ValueError("Invalid native application extension")
    if platform == "windows" and (not isinstance(app["install_args"], list)
            or len(app["install_args"]) > 16 or any(not isinstance(v, str) or len(v) > 200
                                                   for v in app["install_args"])):
        raise ValueError("Invalid installer arguments")
    return app


def save(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    temporary.replace(path)


def openssl():
    found = shutil.which("openssl")
    if not found and host() == "windows":
        git = shutil.which("git")
        if git:
            candidate = Path(git).resolve().parent.parent / "usr/bin/openssl.exe"
            found = str(candidate) if candidate.is_file() else None
    if not found:
        raise ValueError("OpenSSL is required for local certificate enrollment")
    return found


def private_directory(path):
    path.mkdir(parents=True, exist_ok=True)
    if host() == "windows":
        import csv
        sid = next(csv.reader([run(["whoami", "/user", "/fo", "csv", "/nh"])]))[1]
        run(["icacls", path, "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"])
    else:
        path.chmod(0o700)


def certificates(directory, name="localhost"):
    """Create once inside an operator-only directory. Never overwrite enrollment keys."""
    import re
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", name):
        raise ValueError("Invalid certificate DNS name")
    private_directory(directory)
    required = ["ca.crt", "ca.key", "server.crt", "server.key", "client.crt", "client.key"]
    if all((directory / f).is_file() for f in required):
        result = run([openssl(), "x509", "-in", directory / "server.crt", "-noout", "-checkhost", name])
        if "does match certificate" not in result:
            raise ValueError("Existing enrollment has a different TLS name")
        return
    if any((directory / f).exists() for f in required):
        raise ValueError("Incomplete enrollment; inspect and retain existing keys before repairing")
    import tempfile
    with tempfile.TemporaryDirectory(dir=directory.parent) as temporary:
        stage = Path(temporary) / "keys"
        private_directory(stage)
        tool = openssl()
        config = stage / "ca.cnf"
        config.write_text("[req]\ndistinguished_name=dn\n[dn]\n[ca_ext]\n"
                          "basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\n"
                          "subjectKeyIdentifier=hash\n", encoding="ascii")
        run([tool, "req", "-x509", "-newkey", "rsa:3072", "-nodes", "-keyout", stage / "ca.key",
             "-out", stage / "ca.crt", "-days", "3650", "-subj", "/CN=Supervisor Native QA CA",
             "-config", config, "-extensions", "ca_ext"])
        for role, usage in (("server", "serverAuth"), ("client", "clientAuth")):
            ext = stage / (role + ".ext")
            ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                           "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\nextendedKeyUsage=" + usage + "\n" +
                           ("subjectAltName=DNS:" + name + "\n" if role == "server" else ""), encoding="ascii")
            run([tool, "req", "-new", "-newkey", "rsa:3072", "-nodes", "-keyout", stage / (role + ".key"),
                 "-out", stage / (role + ".csr"), "-subj", "/CN=" + (name if role == "server" else "supervisor")])
            run([tool, "x509", "-req", "-in", stage / (role + ".csr"), "-CA", stage / "ca.crt",
                 "-CAkey", stage / "ca.key", "-CAcreateserial", "-out", stage / (role + ".crt"),
                 "-days", "365", "-extfile", ext])
        directory.rmdir()
        stage.replace(directory)


def fingerprint(cert):
    import ssl
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(Path(cert).read_text(encoding="ascii"))).hexdigest()


def android_fixture(root, sdk, jdk):
    """Build a tiny signed native app with an observable Cancel button."""
    root.mkdir(parents=True, exist_ok=True)
    artifact = root / "fixture.apk"
    source = '''package org.supervisor.smoke;
import android.app.Activity;
import android.os.Bundle;
import android.widget.*;
public class Main extends Activity {
 public void onCreate(Bundle state) {
  super.onCreate(state);
  LinearLayout layout = new LinearLayout(this); layout.setOrientation(1);
  TextView status = new TextView(this); status.setText("Playing"); status.setContentDescription("status");
  Button cancel = new Button(this); cancel.setText("Cancel"); cancel.setContentDescription("cancel");
  cancel.setOnClickListener(v -> status.setText("Cancelled"));
  layout.addView(status); layout.addView(cancel); setContentView(layout);
 }
}'''
    manifest = '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="org.supervisor.smoke"><uses-sdk android:minSdkVersion="23" android:targetSdkVersion="28"/><application android:label="Supervisor smoke" android:theme="@android:style/Theme.Material.Light"><activity android:name=".Main" android:exported="true"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity></application></manifest>'
    identity = c.digest([source, manifest, "android-35", "35.0.0"])
    receipt = root / "fixture.json"
    if artifact.exists() and receipt.exists():
        saved = json.loads(receipt.read_text(encoding="utf-8"))
        if saved == {"identity": identity, "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()}:
            return artifact
    suffix = ".exe" if host() == "windows" else ""
    bat = ".bat" if suffix else ""
    tools = sdk / "build-tools/35.0.0"
    jar = sdk / "platforms/android-35/android.jar"
    for path in (jar, tools / ("aapt2" + suffix), jdk / ("bin/javac" + suffix), jdk / ("bin/keytool" + suffix)):
        if not path.is_file():
            raise ValueError("Android fixture requires SDK build-tools 35 and a JDK: " + str(path))
    import tempfile
    with tempfile.TemporaryDirectory(dir=root) as td:
        td = Path(td)
        (td / "Main.java").write_text(source, encoding="utf-8")
        (td / "AndroidManifest.xml").write_text(manifest, encoding="utf-8")
        (td / "classes").mkdir()
        (td / "dex").mkdir()
        env = dict(os.environ, JAVA_HOME=str(jdk), PATH=str(jdk / "bin") + os.pathsep + os.environ.get("PATH", ""))
        run([jdk / ("bin/javac" + suffix), "-source", "8", "-target", "8", "-bootclasspath", jar,
             "-d", td / "classes", td / "Main.java"], env=env)
        run([tools / ("d8" + bat), "--lib", jar, "--output", td / "dex",
             *sorted((td / "classes").rglob("*.class"))], env=env)
        run([tools / ("aapt2" + suffix), "link", "-I", jar, "--manifest", td / "AndroidManifest.xml",
             "-o", td / "base.apk"], env=env)
        with zipfile.ZipFile(td / "base.apk", "a") as apk:
            apk.write(td / "dex/classes.dex", "classes.dex")
        key = root / "fixture.keystore"
        if not key.exists():
            run([jdk / ("bin/keytool" + suffix), "-genkeypair", "-keystore", key, "-storepass", "android",
                 "-keypass", "android", "-alias", "fixture", "-keyalg", "RSA", "-validity", "3650",
                 "-dname", "CN=Supervisor smoke"], env=env)
        run([tools / ("apksigner" + bat), "sign", "--ks", key, "--ks-key-alias", "fixture",
             "--ks-pass", "pass:android", "--key-pass", "pass:android", "--out", artifact, td / "base.apk"], env=env)
    save(receipt, {"identity": identity, "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()})
    return artifact


def android_node(root, sdk_info, jdk):
    from .remote import Node
    directory = root / "android-node"
    private_directory(directory)
    certs = directory / "certs"
    certificates(certs)
    sdk = Path(sdk_info["sdk"])
    avd = root / "mobile/avd/supervisor-api35.avd"
    if not avd.is_dir():
        raise ValueError("Android AVD was not created")
    artifact = android_fixture(directory, sdk, jdk)
    endpoint = {"host": "127.0.0.1", "port": 9444, "server_name": "localhost",
                "ca": str(certs / "ca.crt"), "cert": str(certs / "client.crt"), "key": str(certs / "client.key")}
    path = directory / "node.json"
    config = {"platform": "android", "bind": "127.0.0.1", "port": 9444, "max_active": 1,
              "max_memory_mb": 4096, "state_dir": str(directory / "leases"), "ca": endpoint["ca"],
              "catalog_path": str(path),
              "managed_apps": True,
              "cert": str(certs / "server.crt"), "key": str(certs / "server.key"),
              "client_sha256": [fingerprint(endpoint["cert"])], "sdk": str(sdk),
              "java_home": str(jdk), "node": sdk_info["node"], "appium_dir": sdk_info["appium"],
              "projects": {"setup": {"templates": {"base": {"avd": str(avd)}},
                  "apps": {"fixture": {"bundle": "org.supervisor.smoke", "activity": ".Main"}}}}}
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        config["projects"] = existing.get("projects", config["projects"])
    save(path, config)
    node = Node(endpoint, "android")
    try:
        node.request("health", {}, timeout=3)
    except (OSError, RuntimeError):
        stop = directory / "stop"
        stop.unlink(missing_ok=True)
        stop.with_suffix(".stopped").unlink(missing_ok=True)
        flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
        with (directory / "node.log").open("ab") as log:
            subprocess.Popen([sys.executable, "-B", str(ROOT / "tools/native_node.py"), "--config", str(path),
                              "--stop-file", str(stop)], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                             creationflags=flags, start_new_session=os.name != "nt")
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            try:
                node.request("health", {}, timeout=3)
                break
            except (OSError, RuntimeError):
                time.sleep(1)
        else:
            stop.touch()
            raise ValueError("Android node failed to start; inspect " + str(directory / "node.log"))
    actions = [{"operation": "launch", "app": "fixture"}, {"operation": "click", "selector": "cancel"},
               {"operation": "assert", "selector": "status", "operator": "equal", "expected": "Cancelled"}]
    sha = hashlib.sha256(artifact.read_bytes()).hexdigest()
    candidate = {"source_id": sha, "tree_id": sha, "candidate_id": "android-setup"}
    config = {"candidate": candidate, "build": sha, "artifact_sha256": sha,
              "artifact": {"path": str(artifact), "sha256": sha}, "template": "base", "app": "fixture"}
    return {"project": "setup", "endpoint": endpoint, "config": config, "actions": actions,
            "memory_mb": 4096, "managed_node": True}


def android_startup(root, remove=False):
    """Start the owned node at the operator's next login."""
    directory = root / "android-node"
    name = "Supervisor Native QA " + c.digest(str(root))[:12]
    argv = [sys.executable, "-B", str(ROOT / "tools/native_node.py"), "--config",
            str(directory / "node.json"), "--stop-file", str(directory / "stop")]
    if host() == "windows":
        if remove:
            subprocess.run(["schtasks", "/Delete", "/TN", name, "/F"], capture_output=True)
        else:
            run(["schtasks", "/Create", "/TN", name, "/SC", "ONLOGON", "/RU", run(["whoami"]), "/IT", "/TR",
                 subprocess.list2cmdline(argv), "/F"])
    else:
        path = Path.home() / ".config/autostart" / ("supervisor-native-" + c.digest(str(root))[:12] + ".desktop")
        if remove:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("[Desktop Entry]\nType=Application\nName=Supervisor Native QA\nExec=" +
                            " ".join('"' + v.replace('"', '\\"') + '"' for v in argv) + "\n", encoding="utf-8")


def stop_android(root):
    directory = root / "android-node"
    if not directory.exists():
        return
    leases = directory / "leases"
    if leases.exists() and any(p.is_dir() for p in leases.iterdir()):
        raise ValueError("Active Android leases remain; reconcile them before uninstalling")
    stop = directory / "stop"
    stop.touch()
    android_startup(root, remove=True)
    deadline = time.monotonic() + 30
    while not stop.with_suffix(".stopped").exists() and time.monotonic() < deadline:
        time.sleep(0.5)
    if not stop.with_suffix(".stopped").exists():
        raise ValueError("Android node shutdown is unconfirmed; retain its files and inspect node.log")


def apple_remote(root, args):
    """Install the existing companion bundle over an authorized SSH connection."""
    import re
    import shlex
    import tempfile
    target = args.ssh_target
    remote = args.remote_root
    if not target or not re.fullmatch(r"[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+", target):
        raise ValueError("Supply --ssh-target user@host with an authorized SSH key and known host")
    if not remote or not re.fullmatch(r"/[A-Za-z0-9_./-]+", remote) or ".." in remote or remote == "/":
        raise ValueError("Supply a dedicated absolute --remote-root on the authorized Mac")
    if not all((args.node_host, args.node_name, args.node_bind)):
        raise ValueError("Supply --node-host, --node-name and --node-bind for the Apple listener")
    run([sys.executable, "-B", ROOT / "tools/native_companion.py", "bundle", "--root", root,
         "--platform", "ios", "--host", args.node_host, "--name", args.node_name,
         "--bind", args.node_bind, "--port", str(args.node_port), "--authorize", "--accept-licenses"])
    bundle = root / "enrollment/ios/bundle"
    identity = c.digest({p.relative_to(bundle).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in sorted(bundle.rglob("*")) if p.is_file()})
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", target]
    destination = remote + "/bundle-" + identity
    # Only a dedicated directory bearing our marker can be reused.
    quoted = shlex.quote(remote)
    run([*ssh, "umask 077; if [ ! -e " + quoted + " ]; then mkdir -p " + quoted +
         " && printf supervisor-native > " + quoted + "/.supervisor-native; fi; "
         "test \"$(cat " + quoted + "/.supervisor-native)\" = supervisor-native"], timeout=60)
    exists = subprocess.run([*ssh, "test -f " + destination + "/.complete"], capture_output=True, timeout=30)
    if exists.returncode:
        with tempfile.TemporaryDirectory(dir=root) as temp:
            private_directory(Path(temp))
            archive = Path(temp) / "bundle.zip"
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
                for path in bundle.rglob("*"):
                    if path.is_file():
                        z.write(path, path.relative_to(bundle).as_posix())
            remote_archive = remote + "/upload-" + identity + ".zip"
            run([*ssh, "umask 077; : > " + remote_archive + " && chmod 600 " + remote_archive], timeout=30)
            run(["scp", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                 archive, target + ":" + remote_archive], timeout=180)
            checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
            check = "import hashlib,sys; sys.exit(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest()!=sys.argv[2])"
            run([*ssh, "python3 -c " + shlex.quote(check) + " " + remote_archive + " " + checksum +
                 " && umask 077 && mkdir -p " + destination + " && python3 -m zipfile -e " +
                 remote_archive + " " + destination + " && rm " + remote_archive +
                 " && touch " + destination + "/.complete"], timeout=180)
    run([*ssh, "python3 -B " + destination + "/tools/native_companion.py install --root " +
         remote + "/node --authorize --accept-licenses"], timeout=1800)


def apple_local(root, args):
    if host() != "macos":
        raise ValueError("Local iOS installation requires an Apple Silicon Mac; supply --ssh-target for a remote Mac")
    if not all((args.node_host, args.node_name, args.node_bind)):
        raise ValueError("Supply --node-host, --node-name and --node-bind for the Apple listener")
    run([sys.executable, "-B", ROOT / "tools/native_companion.py", "bundle", "--root", root,
         "--platform", "ios", "--host", args.node_host, "--name", args.node_name,
         "--bind", args.node_bind, "--port", str(args.node_port), "--authorize", "--accept-licenses"])
    bundle = root / "enrollment/ios/bundle"
    run([sys.executable, "-B", bundle / "tools/native_companion.py", "install", "--root",
         root / "apple-node", "--authorize", "--accept-licenses"], timeout=1800)

