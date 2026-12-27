#!/bin/sh
# Run as root only in the owned QEMU preparation guest.
set -eu
base=/var/lib/supervisor-native
bootstrap=/opt/supervisor-bootstrap
user=supervisorrunner
step=preflight
trap 'printf "failed: %s (exit %s)\n" "$step" "$?" > "$base/setup-result"' EXIT
install -d -m 700 "$base"
for command in python3 useradd nft lightdm systemctl; do
    command -v "$command" >/dev/null || { step="missing $command"; exit 1; }
done
python3 -c 'import gi; gi.require_version("Gtk","3.0"); from gi.repository import Gtk, Atspi' ||
    { step="install GTK3 and Python AT-SPI"; exit 1; }
step=tools
install -d -m 755 /opt/supervisor-tools
python3 - "$bootstrap/tools.zip" <<'PY'
import pathlib, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    data = z.read("appimagetool")
    p = pathlib.Path("/opt/supervisor-tools/appimagetool")
    p.write_bytes(data)
    p.chmod(0o755)
PY
step=account
if ! id "$user" >/dev/null 2>&1; then
    useradd -U -m -s /bin/bash "$user"
    python3 -c 'import secrets; print("supervisorrunner:" + secrets.token_urlsafe(48))' | chpasswd
fi
uid=$(id -u "$user")
observer=supervisorobserver
if ! id "$observer" >/dev/null 2>&1; then
    useradd -U -m -s /usr/sbin/nologin "$observer"
fi
observer_uid=$(id -u "$observer")
[ "$observer_uid" -ne 0 ] && [ "$observer_uid" -ne "$uid" ] && [ "$(id -Gn "$observer")" = "$observer" ] ||
    { step="observer must have a distinct private group"; exit 1; }
[ "$uid" -ne 0 ] && [ "$(id -Gn "$user")" = "$user" ] ||
    { step="runner must have only its private group"; exit 1; }
step=isolation
install -d -m 1777 /var/lib/supervisor-jobs
printf 'Supervisor protected sentinel' > "$base/sentinel"
chmod 600 "$base/sentinel"
cat > /etc/systemd/system/supervisor-isolation.service <<'EOF'
[Unit]
Description=Supervisor restricted guest network isolation
Before=supervisor-native.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/opt/supervisor-tools/isolate
[Install]
WantedBy=multi-user.target
EOF
cat > /opt/supervisor-tools/isolate <<EOF
#!/bin/sh
set -eu
nft delete table inet supervisor_native 2>/dev/null || true
nft -f - <<'RULES'
table inet supervisor_native {
 chain output {
  type filter hook output priority 0; policy accept;
  meta skuid $uid reject
  meta skuid $observer_uid reject
 }
}
RULES
EOF
chmod 755 /opt/supervisor-tools/isolate
/opt/supervisor-tools/isolate
step=session
install -d /etc/lightdm/lightdm.conf.d
[ -f /usr/share/xsessions/xfce.desktop ] || { step="missing Xfce session"; exit 1; }
printf '[Seat:*]\nautologin-user=%s\nautologin-user-timeout=0\nuser-session=xfce\nautologin-session=xfce\n' "$user" > /etc/lightdm/lightdm.conf.d/60-supervisor.conf
step=companion
export PATH="/opt/supervisor-tools:/usr/local/bin:/usr/bin:/bin"
export APPIMAGE_EXTRACT_AND_RUN=1
python3 - "$base/restricted.json" "$uid" <<'PY'
import json, pathlib
python = "/usr/bin/python3"
config = {"allow_approved_build_contracts": True, "allow_recovery_leases": True, "allow_hibernate_broker": True,
          "build_account": {"name": "supervisorrunner"},
          "observer_account": {"name": "supervisorobserver"},
          "build_sentinel": "/var/lib/supervisor-native/sentinel",
          "build_network_probe": ["10.0.2.100", 9444],
          "build_root": "/var/lib/supervisor-jobs", "build_python": python,
          "build_path": "/usr/local/bin:/usr/bin:/bin",
          "test_session_env": {"DISPLAY": ":0", "XAUTHORITY": "/home/supervisorrunner/.Xauthority",
                               "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/" + __import__("sys").argv[2] + "/bus"},
          "builds": {"setup-build": {
              "toolchain_command": [python, "-I", "-c", "print('supervisor-fixture-v1')"],
              "toolchain": "supervisor-fixture-v1",
              "command": [python, "-I", "-c", "from pathlib import Path; Path('artifact.txt').write_text('ready')"],
              "output": "artifact.txt", "timeout": 30}}}
pathlib.Path(__import__("sys").argv[1]).write_text(json.dumps(config))
PY
python3 -B "$bootstrap/bundle/tools/native_companion.py" install --root "$base/node" \
    --restricted-config "$base/restricted.json" --prepare-guest --authorize --accept-licenses \
    > "$base/companion.log" 2>&1
cp "$bootstrap/bundle/supervisor/native_qa/atspi.py" /opt/supervisor-tools/atspi.py
chmod 644 /opt/supervisor-tools/atspi.py
step=service
cat > /etc/systemd/system/supervisor-native.service <<EOF
[Unit]
Description=Supervisor authenticated native companion
Requires=supervisor-isolation.service
After=supervisor-isolation.service display-manager.service
[Service]
Environment=DISPLAY=:0
Environment=XAUTHORITY=/home/supervisorrunner/.Xauthority
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$uid/bus
ExecStart=/usr/bin/python3 -B $bootstrap/bundle/tools/native_node.py --config $base/node/node.json
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable lightdm supervisor-isolation.service supervisor-native.service
systemctl set-default graphical.target
chmod 711 "$base" "$base/node"
chmod 700 "$base/node/keys"
chmod 600 "$base/node/keys/"* "$base/node/node.json"
rm -f "$base/restricted.json" "$bootstrap/setup.zip" "$bootstrap/tools.zip"
trap - EXIT
printf ready > "$base/setup-result"
