"""Prepare an enrollment bundle on the coordinator or install it on a trusted native host."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "supervisor"))
from native_qa.enrollment import certificates, fingerprint, private_directory, save
from native_qa.setup import HERE, host, run


def publish_bundle(stage, out):
    """Retry transient Windows sharing violations without replacing an enrollment."""
    for delay in (0.05, 0.1, 0.25, 0.5, 1, 2, 3, None):
        if os.path.lexists(out):
            raise FileExistsError("Enrollment appeared during preparation")
        try:
            stage.rename(out)
            return
        except PermissionError as exc:
            if delay is None or getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)


def bundle(args):
    folder = args.root.resolve() / "enrollment" / args.platform
    private_directory(folder)
    keys = folder / "keys"
    certificates(keys, args.name)
    out = folder / "bundle"
    if out.exists():
        existing = json.loads((out / "enrollment.json").read_text(encoding="utf-8"))
        if any(existing[k] != v for k, v in {"platform": args.platform, "bind": args.bind, "port": args.port}.items()):
            raise ValueError("Existing bundle differs; retain it or choose a new installation root")
    else:
        with tempfile.TemporaryDirectory(dir=folder) as temporary:
            stage = Path(temporary) / "bundle"
            stage.mkdir()
            shutil.copytree(HERE, stage / "supervisor/native_qa", ignore=shutil.ignore_patterns("__pycache__"))
            (stage / "tools").mkdir()
            for name in ("native_node.py", "native_companion.py", "install_apple_node.py"):
                shutil.copyfile(ROOT / "tools" / name, stage / "tools" / name)
            (stage / "keys").mkdir()
            for name in ("ca.crt", "server.crt", "server.key"):
                shutil.copyfile(keys / name, stage / "keys" / name)
            save(stage / "enrollment.json", {"platform": args.platform, "bind": args.bind, "port": args.port,
                 "client_sha256": [fingerprint(keys / "client.crt")]})
            publish_bundle(stage, out)
    endpoint = {"host": args.host, "port": args.port, "server_name": args.name,
                "ca": str(keys / "ca.crt"), "cert": str(keys / "client.crt"), "key": str(keys / "client.key")}
    if (folder / "endpoint.json").exists() and json.loads((folder / "endpoint.json").read_text()) != endpoint:
        raise ValueError("Existing endpoint differs; review enrollment before changing it")
    save(folder / "endpoint.json", endpoint)
    print("Transfer the private bundle securely to the authorized host:", out)
    print("Keep coordinator keys and endpoint at", folder)


def windows_fixture(root):
    compiler = shutil.which("csc")
    if not compiler:
        framework = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        compiler = str(framework) if framework.is_file() else None
    if not compiler:
        raise ValueError(".NET Framework C# compiler is required")
    source = '''using System;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Automation;
class SmokeFixture {
    [STAThread] static void Main(string[] args) {
        if (args.Length == 2 && args[0] == "--install") {
            File.Copy(System.Reflection.Assembly.GetExecutingAssembly().Location,
                      Path.Combine(args[1], "fixture.exe"), true);
            return;
        }
        var window = new Window { Title="Supervisor Windows smoke", Width=640, Height=380,
                                  WindowStartupLocation=WindowStartupLocation.CenterScreen };
        var panel = new StackPanel { Margin=new Thickness(48), VerticalAlignment=VerticalAlignment.Center };
        var status = new TextBlock { Text="Playing", FontSize=32, Margin=new Thickness(16),
                                     HorizontalAlignment=HorizontalAlignment.Center };
        var cancel = new Button { Content="Cancel", FontSize=24, Padding=new Thickness(20,8,20,8),
                                  Margin=new Thickness(16) };
        AutomationProperties.SetAutomationId(status, "status");
        AutomationProperties.SetAutomationId(cancel, "cancel");
        AutomationProperties.SetName(status, "Playing");
        cancel.Click += (s,e) => {
            status.Text="Cancelled";
            AutomationProperties.SetName(status, "Cancelled");
        };
        panel.Children.Add(status); panel.Children.Add(cancel);
        window.Content=panel;
        new Application().Run(window);
    }
}'''
    path = root / "fixture.cs"
    path.write_text(source, encoding="utf-8")
    artifact = root / "fixture.exe"
    wpf = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/WPF"
    references = ["/reference:" + str(wpf / name)
                  for name in ("WindowsBase.dll", "PresentationCore.dll", "PresentationFramework.dll")]
    run([compiler, "/target:winexe", "/reference:System.Xaml.dll", *references, "/out:" + str(artifact), path])
    return artifact, {"extension": "exe", "executable": "fixture.exe", "install_args": ["--install", "{install}"]}


def linux_fixture(root):
    tool = shutil.which("appimagetool")
    if not tool:
        raise ValueError("Install a trusted appimagetool and GTK 3/Python AT-SPI before preparing the Linux template")
    app = root / "Fixture.AppDir"
    app.mkdir(exist_ok=True)
    (app / "AppRun").write_text('''#!/usr/bin/python3
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
w = Gtk.Window(title="Supervisor fixture"); w.set_default_size(480, 240)
w.set_position(Gtk.WindowPosition.CENTER)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
box.set_border_width(24)
status = Gtk.Label(); status.set_markup('<span size="24000">Playing</span>')
button = Gtk.Button(label="Cancel")
button.connect("clicked", lambda *_: status.set_markup('<span size="24000">Cancelled</span>'))
box.pack_start(status, True, True, 0); box.pack_start(button, True, True, 0)
w.add(box); w.connect("destroy", Gtk.main_quit); w.show_all(); Gtk.main()
''', encoding="utf-8")
    (app / "AppRun").chmod(0o755)
    (app / "fixture.desktop").write_text("[Desktop Entry]\nType=Application\nName=Supervisor fixture\nExec=AppRun\nIcon=fixture\nCategories=Utility;\n")
    # A minimal SVG is sufficient for appimagetool's desktop icon.
    (app / "fixture.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="blue"/></svg>')
    (app / ".DirIcon").write_bytes((app / "fixture.svg").read_bytes())
    # The authorized tool is itself a type-2 x86-64 AppImage. Its ELF
    # runtime can package the fixture without downloading a runtime in the guest.
    import struct
    image = Path(tool).read_bytes()
    if (image[:4] != b"\x7fELF" or image[4:6] != b"\x02\x01"
            or image[8:11] != b"AI\x02" or struct.unpack_from("<H", image, 18)[0] != 62):
        raise ValueError("appimagetool must be a type-2 x86-64 AppImage")
    section_offset = struct.unpack_from("<Q", image, 40)[0]
    section_size, section_count = struct.unpack_from("<HH", image, 58)
    offset = section_offset + section_size * section_count
    if not 0 < offset < len(image) or image[offset:offset + 4] != b"hsqs":
        raise ValueError("Cannot identify the AppImage runtime boundary")
    runtime = root / "fixture-runtime"
    runtime.write_bytes(image[:offset])
    artifact = root / "fixture.AppImage"
    run([tool, "--runtime-file", runtime, app, artifact],
        env=dict(os.environ, ARCH="x86_64", APPIMAGE_EXTRACT_AND_RUN="1"), timeout=180)
    return artifact, {"extension": "AppImage", "executable": "application"}


def ios_fixture(root):
    run(["xcodebuild", "-license", "check"])
    sdk = run(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"])
    runtimes = json.loads(run(["xcrun", "simctl", "list", "runtimes", "-j"]))["runtimes"]
    available = [r for r in runtimes if r.get("isAvailable") and ".iOS-" in r["identifier"]]
    if not available:
        raise ValueError("Install an iOS simulator runtime in Xcode")
    runtime = max(available, key=lambda r: tuple(int(v) for v in r["version"].split(".")))["identifier"]
    devices = json.loads(run(["xcrun", "simctl", "list", "devicetypes", "-j"]))["devicetypes"]
    phone = next((d["identifier"] for d in reversed(devices) if d["name"].startswith("iPhone")), None)
    if not phone:
        raise ValueError("Install an iPhone simulator device type")
    receipt = root / "simulator.json"
    if receipt.exists():
        device = json.loads(receipt.read_text())["device"]
    else:
        device = run(["xcrun", "simctl", "create", "Supervisor clean", phone, runtime])
        save(receipt, {"device": device, "runtime": runtime})
    app = root / "Fixture.app"
    app.mkdir(exist_ok=True)
    (root / "main.swift").write_text('''import UIKit
class Controller: UIViewController {
 let status = UILabel()
 override func viewDidLoad() {
  super.viewDidLoad(); view.backgroundColor = .white
  status.frame = CGRect(x:40,y:120,width:250,height:40); status.text = "Playing"
  status.accessibilityIdentifier = "status"; view.addSubview(status)
  let button = UIButton(type:.system); button.frame = CGRect(x:40,y:180,width:150,height:50)
  button.setTitle("Cancel",for:.normal); button.accessibilityIdentifier = "cancel"
  button.addTarget(self, action:#selector(cancel), for:.touchUpInside); view.addSubview(button)
 }
 @objc func cancel() { status.text = "Cancelled" }
}
class Delegate: UIResponder, UIApplicationDelegate {
 var window: UIWindow?
 func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey:Any]?) -> Bool {
  window = UIWindow(frame:UIScreen.main.bounds); window?.rootViewController = Controller()
  window?.makeKeyAndVisible(); return true
 }
}
UIApplicationMain(CommandLine.argc, CommandLine.unsafeArgv, nil, NSStringFromClass(Delegate.self))
''', encoding="utf-8")
    (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "org.supervisor.smoke",
        "CFBundleExecutable": "Fixture", "CFBundleName": "Fixture", "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1", "MinimumOSVersion": "15.0", "LSRequiresIPhoneOS": True,
        "UILaunchScreen": {}}))
    run(["xcrun", "swiftc", "-target", "arm64-apple-ios15.0-simulator", "-sdk", sdk, "-framework", "UIKit",
         root / "main.swift", "-o", app / "Fixture"], timeout=180)
    run(["codesign", "--force", "--sign", "-", app])
    artifact = root / "fixture.zip"
    artifact.unlink(missing_ok=True)
    run(["ditto", "-c", "-k", "--keepParent", app, artifact])
    return artifact, {"bundle": "org.supervisor.smoke"}, {"device": device}


def validate_restricted_config(restricted):
    flags = {"allow_approved_build_contracts", "allow_recovery_leases", "allow_hibernate_broker"}
    allowed = {"observer_account", "build_account", "build_sentinel", "build_network_probe", "build_root",
               "build_python", "build_path", "builds", "test_session_env"} | flags
    if not isinstance(restricted, dict) or not set(restricted) <= allowed:
        raise ValueError("Restricted configuration contains unsupported fields")
    for flag in flags:
        if flag in restricted and not isinstance(restricted[flag], bool):
            raise ValueError(flag + " must be a boolean")
    if restricted.get("allow_hibernate_broker") and not restricted.get("allow_recovery_leases"):
        raise ValueError("Hibernation broker requires reviewed recovery leases")
    account = restricted.get("build_account", {})
    if not isinstance(account, dict) or set(account) - {"name", "password_file"}:
        raise ValueError("Supply an existing restricted account and guest-local password_file reference")


def install(args):
    source = Path(__file__).resolve().parents[1]
    data = json.loads((source / "enrollment.json").read_text(encoding="utf-8"))
    platform = data["platform"]
    expected = {"windows": "windows", "linux": "linux", "ios": "macos"}[platform]
    if host() != expected:
        raise ValueError("Install on the corresponding native guest or Mac")
    root = args.root.resolve()
    private_directory(root)
    marker = root / ".supervisor-companion"
    if not marker.exists() and any(root.iterdir()):
        raise ValueError("Use an empty dedicated companion directory")
    marker.write_text(platform, encoding="utf-8")
    keys = root / "keys"
    if not keys.exists():
        shutil.copytree(source / "keys", keys)
    template = {"interactive": True}
    if platform == "windows":
        artifact, app = windows_fixture(root)
    elif platform == "linux":
        artifact, app = linux_fixture(root)
    else:
        artifact, app, template = ios_fixture(root)
    path = root / "node.json"
    existing = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if existing and any(existing.get(k) != data.get(k) for k in ("platform", "bind", "port", "client_sha256")):
        raise ValueError("Existing companion enrollment differs; preserve its configuration")
    config = dict(existing, **data, state_dir=str(root / "leases"), ca=str(keys / "ca.crt"),
                  cert=str(keys / "server.crt"), key=str(keys / "server.key"), fixture=str(artifact),
                  managed_apps=True, max_active=1, max_memory_mb=4096,
                  projects={**existing.get("projects", {}),
                            "setup": {"templates": {"base": template}, "apps": {"fixture": app}}})
    if platform in ("windows", "linux"):
        config["disposable_guest"] = True
    if platform == "linux":
        config["python"] = "/usr/bin/python3"
        if args.prepare_guest:
            config["desktop_observer"] = "/opt/supervisor-tools/atspi.py"
    if platform == "windows" and args.prepare_guest:
        config["interactive_runner"] = "C:/SupervisorRuntime"
    if getattr(args, "restricted_config", None):
        if platform not in ("windows", "linux"):
            raise ValueError("Restricted guest execution is available only on desktop guests")
        from native_qa.guest_test import isolation_prerequisites
        restricted = json.loads(args.restricted_config.read_text(encoding="utf-8"))
        validate_restricted_config(restricted)
        config.update(restricted)
        missing = isolation_prerequisites(config, interactive=True)
        if missing:
            raise ValueError("Guest test isolation is not configured: " + ", ".join(missing))
    save(path, config)
    if args.prepare_guest:
        return
    if platform == "ios":
        run([sys.executable, source / "tools/install_apple_node.py", "install", "--root", root / "apple",
             "--config", path, "--authorize", "--accept-licenses"], timeout=1800)
    else:
        argv = [sys.executable, "-B", str(source / "tools/native_node.py"), "--config", str(path)]
        if platform == "windows":
            task = "Supervisor Native QA"
            run(["schtasks", "/Create", "/TN", task, "/SC", "ONLOGON", "/RU", run(["whoami"]), "/IT", "/TR",
                 subprocess.list2cmdline(argv), "/F"])
            run(["schtasks", "/Run", "/TN", task])
        else:
            autostart = Path.home() / ".config/autostart/supervisor-native-qa.desktop"
            autostart.parent.mkdir(parents=True, exist_ok=True)
            autostart.write_text("[Desktop Entry]\nType=Application\nName=Supervisor Native QA\nExec=" +
                                 " ".join('"' + x.replace('"', '\\"') + '"' for x in argv) + "\n")
            with (root / "node.log").open("ab") as log:
                subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    print("Companion prepared. Restrict the listener to the coordinator and preserve the interactive session.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("bundle", "install"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--platform", choices=("windows", "linux", "ios"))
    parser.add_argument("--restricted-config", type=Path, help="Guest-local reviewed restricted execution configuration")
    parser.add_argument("--prepare-guest", action="store_true", help="Install files only; caller owns guest startup")
    parser.add_argument("--host")
    parser.add_argument("--name", help="TLS DNS name")
    parser.add_argument("--bind", help="Authorized node listener address")
    parser.add_argument("--port", type=int, default=9443)
    parser.add_argument("--authorize", action="store_true")
    parser.add_argument("--accept-licenses", action="store_true")
    args = parser.parse_args()
    if not args.authorize or not args.accept_licenses:
        parser.error("Review licenses and authorize with --authorize --accept-licenses")
    if args.command == "bundle":
        if not all((args.platform, args.host, args.name, args.bind)) or not 1 <= args.port <= 65535:
            parser.error("Bundle requires platform, host, TLS name, bind address and valid port")
        bundle(args)
    else:
        install(args)


if __name__ == "__main__":
    main()
