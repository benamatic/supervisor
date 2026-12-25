"""Create a credential-free Debian 12 NoCloud package seed using pinned PyCdlib."""
import argparse
import hashlib
import io
from pathlib import Path
import sys

WHEEL_SHA256 = "c45d8b18b49a9845e1548c697441632dbd87b29f20ecee819837577f11724a77"
IMAGE_URL = "https://cloud.debian.org/images/cloud/bookworm/20261217-2695/debian-12-generic-amd64-20261217-2695.qcow2"
IMAGE_SHA512 = ("f06282cbd7cff52406d93e1bf205ec41c0d841bbac9664fc32044b148bb96033f"
                "ff736655b5dff045f887927c41973ba7a697198af8ed6a6bca4ff38872f9ef9")
USER_DATA = """#cloud-config
apt:
  conf: |
    APT::Install-Recommends "false";
package_update: true
packages:
  - qemu-guest-agent
  - xserver-xorg
  - lightdm
  - lightdm-gtk-greeter
  - xfce4
  - xauth
  - dbus-x11
  - dbus-user-session
  - dbus
  - at-spi2-core
  - python3
  - python3-gi
  - python3-pyatspi
  - gir1.2-gtk-3.0
  - nftables
  - libfuse2
  - squashfs-tools
  - ca-certificates
  - fonts-dejavu-core
runcmd:
  - [systemctl, start, qemu-guest-agent]
  - [sh, -c, 'touch /var/lib/supervisor-packages-ready']
"""
META_DATA = "instance-id: supervisor-debian12-gold-20261217\nlocal-hostname: supervisor-gold\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if hashlib.sha256(args.wheel.read_bytes()).hexdigest() != WHEEL_SHA256:
        parser.error("PyCdlib wheel checksum differs")
    if args.output.exists():
        parser.error("output already exists")
    sys.path.insert(0, str(args.wheel.resolve()))
    import pycdlib
    iso = pycdlib.PyCdlib()
    iso.new(interchange_level=3, joliet=3, vol_ident="CIDATA")
    streams = []
    for name, content in (("user-data", USER_DATA), ("meta-data", META_DATA)):
        data = content.encode("utf-8")
        stream = io.BytesIO(data)
        streams.append(stream)
        iso.add_fp(stream, len(data), iso_path="/" + name.upper().replace("-", "_") + ".;1",
                   joliet_path="/" + name)
    try:
        iso.write(str(args.output))
    finally:
        iso.close()


if __name__ == "__main__":
    main()
